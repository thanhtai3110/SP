from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from accounts.models import User
from accounts.services import log_audit, send_notification, user_can_manage_lot
from bookings.models import Booking
from lots.models import ParkingLot
from payments.models import PaymentTransaction, RefundRequest, WebhookEvent


@api_view(['POST'])
@permission_classes([AllowAny])
def api_demo_payment_webhook(request):
    """
    Cổng thanh toán thử nghiệm: xử lý giao dịch thất bại, thông báo đến chậm và thông báo lặp (idempotent theo event_id).
    """
    event_id = request.data.get('event_id', '').strip()
    payment_code = request.data.get('payment_code', '').strip()
    event_type = request.data.get('event_type', 'PAYMENT_SUCCEEDED')

    if not event_id or not payment_code:
        return Response({'detail': 'Thiếu event_id hoặc payment_code.'}, status=400)

    payment = get_object_or_404(PaymentTransaction, payment_code=payment_code)

    with transaction.atomic():
        existing = WebhookEvent.objects.filter(event_id=event_id).first()
        if existing:
            existing.is_duplicate = True
            existing.save(update_fields=['is_duplicate'])
            return Response({
                'is_duplicate': True,
                'payment_status': payment.status,
                'booking_status': payment.booking.status,
                'detail': 'Thông báo lặp đã được bỏ qua an toàn.',
            })

        ev = WebhookEvent.objects.create(
            event_id=event_id,
            payment=payment,
            event_type=event_type,
            payload=request.data,
            processed=True,
        )

        booking = payment.booking
        if event_type == 'PAYMENT_SUCCEEDED':
            payment.status = PaymentTransaction.Status.PAID
            payment.paid_amount = booking.final_fee
            payment.remaining_amount = Decimal('0')
            payment.gateway_ref = request.data.get('gateway_ref', event_id)
            payment.save()

            if booking.status == Booking.Status.PENDING_PAYMENT:
                booking.status = Booking.Status.CONFIRMED
                booking.save(update_fields=['status', 'updated_at'])

            if booking.user:
                send_notification(
                    booking.user,
                    f"Thanh toán thành công: {booking.booking_code}",
                    f"Đã nhận thanh toán {int(payment.paid_amount):,} đ cho vé {booking.booking_code}.".replace(',', '.'),
                    category='BOOKING',
                )
        elif event_type == 'PAYMENT_FAILED':
            if payment.status != PaymentTransaction.Status.PAID:
                payment.status = PaymentTransaction.Status.FAILED
                payment.save(update_fields=['status', 'updated_at'])
                if booking.user:
                    send_notification(
                        booking.user,
                        f"Thanh toán thất bại: {booking.booking_code}",
                        "Giao dịch chưa thành công. Vui lòng thử lại hoặc chọn trả tại bãi.",
                        category='BOOKING',
                    )

        return Response({
            'is_duplicate': False,
            'event_id': ev.event_id,
            'payment_status': payment.status,
            'booking_status': booking.status,
        })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_reconciliation(request):
    lot_id = request.GET.get('lot_id')
    if request.user.is_any_admin:
        lots = ParkingLot.objects.all()
    elif request.user.role == User.Role.PARTNER:
        lots = ParkingLot.objects.filter(owner=request.user)
    else:
        return Response({'detail': 'Không có quyền xem đối soát.'}, status=403)

    if lot_id:
        lots = lots.filter(id=lot_id)

    rows = []
    for lot in lots:
        txns = PaymentTransaction.objects.filter(booking__lot=lot).select_related('booking')
        cash = txns.filter(method=PaymentTransaction.Method.AT_LOT_CASH, status=PaymentTransaction.Status.PAID).aggregate(
            s=Sum('paid_amount')
        )['s'] or Decimal('0')
        online = txns.filter(
            method__in=[PaymentTransaction.Method.ONLINE_DEMO, PaymentTransaction.Method.ENTERPRISE_WALLET],
            status=PaymentTransaction.Status.PAID,
        ).aggregate(s=Sum('paid_amount'))['s'] or Decimal('0')
        refunds = RefundRequest.objects.filter(booking__lot=lot).aggregate(s=Sum('amount'))['s'] or Decimal('0')
        gross = cash + online
        platform_fee = (gross * Decimal('0.10')).quantize(Decimal('1'))
        net_payout = max(Decimal('0'), online - platform_fee - refunds)

        rows.append({
            'lot_id': lot.id,
            'lot_name': lot.name,
            'gross_revenue': int(gross),
            'cash_collected': int(cash),
            'online_collected': int(online),
            'platform_fee': int(platform_fee),
            'total_refunds': int(refunds),
            'net_payout': int(net_payout),
            'transactions': [
                {
                    'payment_code': t.payment_code,
                    'booking_code': t.booking.booking_code,
                    'method': t.get_method_display(),
                    'status': t.get_status_display(),
                    'paid_amount': int(t.paid_amount),
                    'created_at': t.created_at.isoformat(),
                }
                for t in txns[:25]
            ],
        })
    return Response(rows)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_refund_requests(request):
    if request.method == 'GET':
        if request.user.is_any_admin:
            qs = RefundRequest.objects.all()
        else:
            qs = RefundRequest.objects.filter(booking__user=request.user)
        qs = qs.select_related('booking', 'payment', 'booking__lot')
        return Response([
            {
                'id': r.id,
                'booking_code': r.booking.booking_code,
                'lot_name': r.booking.lot.name,
                'amount': int(r.amount),
                'reason': r.reason,
                'status': r.status,
                'status_display': r.get_status_display(),
                'created_at': r.created_at.isoformat(),
            }
            for r in qs
        ])

    refund_id = request.data.get('refund_id')
    if not (request.user.is_any_admin or request.user.role == User.Role.ADMIN_FINANCE):
        return Response({'detail': 'Chỉ Admin tài chính mới được duyệt hoàn tiền.'}, status=403)
    r = get_object_or_404(RefundRequest, id=refund_id)
    r.status = RefundRequest.Status.COMPLETED
    r.processed_by = request.user
    r.processed_at = timezone.now()
    r.save()
    r.payment.refunded_amount += r.amount
    r.payment.status = PaymentTransaction.Status.REFUNDED
    r.payment.save()
    log_audit(request.user, 'PROCESS_REFUND', 'RefundRequest', r.id, f'Hoàn {int(r.amount)} đ')
    return Response({'status': r.status})
