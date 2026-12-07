import io
from datetime import timedelta
from decimal import Decimal
import qrcode
from django.db import transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from accounts.models import Vehicle
from accounts.services import log_audit, send_notification
from bookings.models import (
    Booking,
    BookingExtension,
    ClosureResolution,
    MonthlyPlan,
    MonthlySubscription,
    WaitlistEntry,
)
from capacity.models import ParkingSpot
from capacity.services import check_extension_conflict, lock_and_allocate_spot
from enterprise.models import ApprovalRequest, OrgMember, OrgVehicle
from lots.models import ParkingLot
from lots.services import estimate_parking_fee
from payments.models import PaymentTransaction, PromoCode, RefundRequest


def _parse_dt(val, fallback):
    dt = parse_datetime(val) if val else None
    if dt and timezone.is_naive(dt):
        dt = timezone.make_aware(dt)
    return dt or fallback


def _get_enterprise_spend(org_vehicle):
    now = timezone.localtime(timezone.now())
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    spent = (
        Booking.objects.filter(
            organization=org_vehicle.organization,
            plate_number=org_vehicle.plate_number,
            is_business_trip=True,
            created_at__gte=month_start,
        )
        .exclude(status__in=[Booking.Status.CANCELLED, Booking.Status.EXPIRED])
        .aggregate(s=Sum('final_fee'))['s']
        or Decimal('0')
    )
    return spent


def _serialize_booking(b):
    payments = list(b.payments.all())
    latest_pay = payments[0] if payments else None
    refund = b.refund_requests.first()
    closure_res = b.closure_resolutions.filter(status='PENDING').first()
    return {
        'id': b.id,
        'booking_code': b.booking_code,
        'qr_token': str(b.qr_token),
        'lot_id': b.lot_id,
        'lot_name': b.lot.name,
        'lot_address': b.lot.address,
        'entry_lat': b.lot.entry_lat,
        'entry_lng': b.lot.entry_lng,
        'plate_number': b.plate_number,
        'vehicle_type': b.vehicle_type,
        'booking_type': b.booking_type,
        'booking_type_display': b.get_booking_type_display(),
        'start_at': b.start_at.isoformat(),
        'end_at': b.end_at.isoformat(),
        'status': b.status,
        'status_display': b.get_status_display(),
        'assigned_spot': b.assigned_spot.spot_code if b.assigned_spot else None,
        'saved_floor': b.saved_floor,
        'saved_zone': b.saved_zone,
        'saved_spot_note': b.saved_spot_note,
        'estimated_fee': int(b.estimated_fee),
        'discount_amount': int(b.discount_amount),
        'promo_code_str': b.promo_code_str,
        'final_fee': int(b.final_fee),
        'overstay_fee': int(b.overstay_fee),
        'is_business_trip': b.is_business_trip,
        'payment_code': latest_pay.payment_code if latest_pay else None,
        'payment_status': latest_pay.status if latest_pay else 'NONE',
        'payment_status_display': latest_pay.get_status_display() if latest_pay else 'Chưa tạo',
        'payment_method': latest_pay.method if latest_pay else None,
        'paid_amount': int(latest_pay.paid_amount) if latest_pay else 0,
        'remaining_amount': int(latest_pay.remaining_amount) if latest_pay else int(b.final_fee),
        'refund_status': refund.get_status_display() if refund else None,
        'refund_amount': int(refund.amount) if refund else 0,
        'closure_resolution': {
            'id': closure_res.id,
            'resolution_type': closure_res.resolution_type,
            'target_lot_name': closure_res.target_lot.name if closure_res.target_lot else None,
            'fee_difference': int(closure_res.fee_difference),
            'requires_customer_confirm': closure_res.requires_customer_confirm,
        } if closure_res else None,
        'created_at': b.created_at.isoformat(),
    }


@api_view(['POST'])
@permission_classes([AllowAny])
def api_booking_quote(request):
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    now = timezone.now()
    start_at = _parse_dt(request.data.get('start_at'), now + timedelta(minutes=15))
    end_at = _parse_dt(request.data.get('end_at'), start_at + timedelta(hours=2))
    vehicle_type = request.data.get('vehicle_type', 'CAR_4')
    booking_type = request.data.get('booking_type', Booking.BookingType.PREBOOK)
    promo_str = request.data.get('promo_code', '').strip().upper()

    fee, pv, breakdown = estimate_parking_fee(lot, vehicle_type, start_at, end_at, booking_type=booking_type)
    discount = Decimal('0')
    promo_note = ''
    if promo_str:
        promo = PromoCode.objects.filter(
            code=promo_str, is_active=True, valid_from__lte=now, valid_to__gte=now
        ).first()
        if promo and promo.used_count < promo.max_uses and (promo.lot_id is None or promo.lot_id == lot.id):
            if fee >= promo.min_order_amount:
                if promo.discount_percent > 0:
                    discount = (fee * Decimal(promo.discount_percent) / Decimal('100')).quantize(Decimal('1'))
                else:
                    discount = min(fee, promo.discount_fixed)
                promo_note = f"Áp dụng mã {promo.code}: -{int(discount):,} đ".replace(',', '.')
            else:
                promo_note = f"Đơn tối thiểu {int(promo.min_order_amount):,} đ".replace(',', '.')
        else:
            promo_note = 'Mã ưu đãi không hợp lệ hoặc đã hết lượt.'

    final_fee = max(Decimal('0'), fee - discount)
    return Response({
        'estimated_fee': int(fee),
        'discount_amount': int(discount),
        'final_fee': int(final_fee),
        'promo_note': promo_note,
        'grace_hold_minutes': lot.grace_hold_minutes,
        'overstay_fee_per_hour': breakdown.get('overstay_fee_per_hour', 25000),
        'cancellation_policy': lot.cancellation_policy,
        'breakdown': breakdown,
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_bookings(request):
    if request.method == 'GET':
        qs = Booking.objects.filter(user=request.user).select_related(
            'lot', 'assigned_spot'
        ).prefetch_related('payments', 'refund_requests', 'closure_resolutions')
        return Response([_serialize_booking(b) for b in qs])

    lot_id = request.data.get('lot_id')
    now = timezone.now()
    start_at = _parse_dt(request.data.get('start_at'), now + timedelta(minutes=15))
    end_at = _parse_dt(request.data.get('end_at'), start_at + timedelta(hours=2))
    vehicle_type = request.data.get('vehicle_type', 'CAR_4')
    booking_type = request.data.get('booking_type', Booking.BookingType.PREBOOK)
    plate = request.data.get('plate_number', '').strip().upper()
    raw_method = request.data.get('payment_method', PaymentTransaction.Method.ONLINE_DEMO)
    is_external_gateway = raw_method in {'VNPAY', 'VIETQR'}
    payment_method = PaymentTransaction.Method.ONLINE_DEMO if is_external_gateway else raw_method
    pay_later = bool(request.data.get('defer_payment', False)) or is_external_gateway
    promo_str = request.data.get('promo_code', '').strip().upper()
    is_business_trip = bool(request.data.get('is_business_trip', False))
    approval_id = request.data.get('approval_request_id')

    if not plate:
        default_v = Vehicle.objects.filter(owner=request.user, is_default=True).first()
        if default_v:
            plate = default_v.plate_number
            vehicle_type = default_v.vehicle_type
        else:
            return Response({'detail': 'Vui lòng nhập biển số xe.'}, status=400)

    lot_obj = get_object_or_404(ParkingLot, id=lot_id)
    fee, pv, _ = estimate_parking_fee(lot_obj, vehicle_type, start_at, end_at, booking_type=booking_type)

    discount = Decimal('0')
    applied_promo = None
    if promo_str:
        promo = PromoCode.objects.filter(
            code=promo_str, is_active=True, valid_from__lte=now, valid_to__gte=now
        ).first()
        if promo and promo.used_count < promo.max_uses and (promo.lot_id is None or promo.lot_id == lot_obj.id):
            if fee >= promo.min_order_amount:
                discount = (
                    (fee * Decimal(promo.discount_percent) / Decimal('100')).quantize(Decimal('1'))
                    if promo.discount_percent > 0
                    else min(fee, promo.discount_fixed)
                )
                applied_promo = promo

    final_fee = max(Decimal('0'), fee - discount)

    # Kiểm tra hạn mức doanh nghiệp nếu là chuyến công việc
    org = None
    dept = None
    if is_business_trip:
        org_vehicle = OrgVehicle.objects.filter(
            plate_number=plate, assigned_driver=request.user, is_active=True
        ).select_related('organization', 'department').first()
        if not org_vehicle:
            member = OrgMember.objects.filter(user=request.user, is_active=True).select_related('organization', 'department').first()
            if not member:
                return Response({'detail': 'Bạn không còn quyền sử dụng ngân sách doanh nghiệp.'}, status=403)
            org = member.organization
            dept = member.department
            limit = org.default_monthly_limit_per_vehicle
            spent = Decimal('0')
        else:
            org = org_vehicle.organization
            dept = org_vehicle.department
            limit = org_vehicle.monthly_limit
            spent = _get_enterprise_spend(org_vehicle)

        if spent + final_fee > limit:
            approved_req = (
                ApprovalRequest.objects.filter(
                    id=approval_id, driver=request.user, status=ApprovalRequest.Status.APPROVED
                ).first()
                if approval_id
                else None
            )
            if not approved_req:
                return Response(
                    {
                        'detail': f'Vượt hạn mức tháng ({int(spent + final_fee):,} / {int(limit):,} đ). Vui lòng gửi yêu cầu duyệt chi.',
                        'budget_exceeded': True,
                        'current_spent': int(spent),
                        'monthly_limit': int(limit),
                        'requested_amount': int(final_fee),
                        'org_vehicle_id': org_vehicle.id if org_vehicle else None,
                    },
                    status=400,
                )

    try:
        with transaction.atomic():
            lot, assigned_spot, _ = lock_and_allocate_spot(lot_id, vehicle_type, start_at, end_at, is_walkin=False)
            initial_status = (
                Booking.Status.PENDING_PAYMENT
                if (payment_method == PaymentTransaction.Method.ONLINE_DEMO and pay_later)
                else Booking.Status.CONFIRMED
            )
            booking = Booking.objects.create(
                user=request.user,
                lot=lot,
                plate_number=plate,
                vehicle_type=vehicle_type,
                booking_type=booking_type,
                start_at=start_at,
                end_at=end_at,
                status=initial_status,
                assigned_spot=assigned_spot,
                pricing_version=pv,
                estimated_fee=fee,
                discount_amount=discount,
                promo_code_str=applied_promo.code if applied_promo else '',
                final_fee=final_fee,
                is_business_trip=is_business_trip,
                organization=org,
                department=dept,
            )
            if applied_promo:
                applied_promo.used_count += 1
                applied_promo.save(update_fields=['used_count'])

            if payment_method == PaymentTransaction.Method.ONLINE_DEMO and not pay_later:
                pay_status = PaymentTransaction.Status.PAID
                paid_amt = final_fee
                rem_amt = Decimal('0')
            elif payment_method == PaymentTransaction.Method.ENTERPRISE_WALLET:
                pay_status = PaymentTransaction.Status.PAID
                paid_amt = final_fee
                rem_amt = Decimal('0')
            else:
                pay_status = PaymentTransaction.Status.PENDING
                paid_amt = Decimal('0')
                rem_amt = final_fee

            pay_txn = PaymentTransaction.objects.create(
                booking=booking,
                user=request.user,
                method=payment_method,
                status=pay_status,
                base_fee=fee,
                discount_amount=discount,
                paid_amount=paid_amt,
                remaining_amount=rem_amt,
                platform_fee=(final_fee * Decimal('0.10')).quantize(Decimal('1')),
            )
            send_notification(
                request.user,
                f"Đặt chỗ thành công: {booking.booking_code}",
                f"Vé {booking.booking_code} tại {lot.name} cho xe {plate}.",
                category='BOOKING',
                link_url='/driver/',
            )
            log_audit(request.user, 'CREATE_BOOKING', 'Booking', booking.id, f"Đặt chỗ tại {lot.name}")
            data = _serialize_booking(booking)
            data['payment_code'] = pay_txn.payment_code
            return Response(data, status=201)
    except ValueError as e:
        return Response({'detail': str(e), 'full_capacity': True}, status=409)


@api_view(['GET'])
@permission_classes([AllowAny])
def api_booking_qr(request, booking_code):
    booking = get_object_or_404(Booking, booking_code=booking_code)
    img = qrcode.make(str(booking.qr_token))
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return HttpResponse(buf.getvalue(), content_type='image/png')


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_booking_spot_memory(request, pk):
    booking = get_object_or_404(Booking, id=pk, user=request.user)
    booking.saved_floor = request.data.get('saved_floor', booking.saved_floor)
    booking.saved_zone = request.data.get('saved_zone', booking.saved_zone)
    booking.saved_spot_note = request.data.get('saved_spot_note', booking.saved_spot_note)
    booking.save(update_fields=['saved_floor', 'saved_zone', 'saved_spot_note', 'updated_at'])
    return Response(_serialize_booking(booking))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_booking_extend(request, pk):
    booking = get_object_or_404(Booking, id=pk, user=request.user)
    extra_hours = max(1, int(request.data.get('extra_hours', 1)))
    new_end_at = booking.end_at + timedelta(hours=extra_hours)
    confirm = bool(request.data.get('confirm', False))

    has_conflict, detail = check_extension_conflict(booking, new_end_at)
    new_total, _, _ = estimate_parking_fee(
        booking.lot, booking.vehicle_type, booking.start_at, new_end_at, booking.booking_type, booking.pricing_version
    )
    extra_fee = max(Decimal('0'), new_total - booking.estimated_fee)

    if has_conflict:
        BookingExtension.objects.create(
            booking=booking,
            old_end_at=booking.end_at,
            new_end_at=new_end_at,
            extra_fee=extra_fee,
            has_conflict=True,
            conflict_detail=detail,
            status=BookingExtension.Status.REJECTED,
        )
        return Response({'can_extend': False, 'conflict_detail': detail, 'extra_fee': int(extra_fee)}, status=409)

    if not confirm:
        return Response({'can_extend': True, 'new_end_at': new_end_at.isoformat(), 'extra_fee': int(extra_fee)})

    booking.end_at = new_end_at
    booking.estimated_fee = new_total
    booking.final_fee = max(Decimal('0'), new_total - booking.discount_amount)
    booking.save(update_fields=['end_at', 'estimated_fee', 'final_fee', 'updated_at'])
    BookingExtension.objects.create(
        booking=booking,
        old_end_at=booking.end_at - timedelta(hours=extra_hours),
        new_end_at=new_end_at,
        extra_fee=extra_fee,
        has_conflict=False,
        status=BookingExtension.Status.APPROVED,
    )
    pay = booking.payments.first()
    if pay:
        pay.remaining_amount += extra_fee
        pay.save(update_fields=['remaining_amount', 'updated_at'])
    return Response({'can_extend': True, 'extra_fee': int(extra_fee), 'booking': _serialize_booking(booking)})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_booking_cancel(request, pk):
    booking = get_object_or_404(Booking, id=pk, user=request.user)
    if booking.status in [Booking.Status.COMPLETED, Booking.Status.CANCELLED]:
        return Response({'detail': 'Đơn không thể hủy ở trạng thái hiện tại.'}, status=400)

    now = timezone.now()
    minutes_before = (booking.start_at - now).total_seconds() / 60
    pay = booking.payments.filter(status=PaymentTransaction.Status.PAID).first()
    paid = pay.paid_amount if pay else Decimal('0')
    refund_rate = Decimal('1.0') if minutes_before >= booking.lot.free_cancel_minutes_before else Decimal('0.5')
    refund_amount = (paid * refund_rate).quantize(Decimal('1'))

    if not bool(request.data.get('confirm', True)):
        return Response({
            'refund_amount': int(refund_amount),
            'refund_rate_pct': int(refund_rate * 100),
            'estimated_hours': 24,
            'policy': booking.lot.cancellation_policy,
        })

    with transaction.atomic():
        booking.status = Booking.Status.CANCELLED
        booking.save(update_fields=['status', 'updated_at'])
        if booking.assigned_spot:
            booking.assigned_spot.status = ParkingSpot.Status.AVAILABLE
            booking.assigned_spot.save(update_fields=['status', 'updated_at'])

        if pay and refund_amount > 0:
            RefundRequest.objects.create(
                booking=booking,
                payment=pay,
                amount=refund_amount,
                reason=request.data.get('reason', 'Khách hủy đặt chỗ'),
                status=RefundRequest.Status.PROCESSING,
            )

        # Gửi lời mời có thời hạn cho người kế tiếp trong danh sách chờ
        next_wait = WaitlistEntry.objects.filter(
            lot=booking.lot,
            vehicle_type=booking.vehicle_type,
            status=WaitlistEntry.Status.WAITING,
            desired_start_at__lt=booking.end_at,
            desired_end_at__gt=booking.start_at,
        ).first()
        if next_wait:
            next_wait.status = WaitlistEntry.Status.OFFERED
            next_wait.offer_expires_at = now + timedelta(minutes=15)
            next_wait.save(update_fields=['status', 'offer_expires_at'])
            send_notification(
                next_wait.user,
                f"Có chỗ trống tại {booking.lot.name}!",
                "Có người vừa hủy chỗ. Bạn có 15 phút để xác nhận giữ vé.",
                category='WAITLIST',
                link_url='/driver/',
            )

    return Response({
        'status': booking.status,
        'refund_amount': int(refund_amount),
        'estimated_processing_hours': 24,
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_waitlist(request):
    if request.method == 'GET':
        qs = WaitlistEntry.objects.filter(user=request.user).select_related('lot')
        return Response([
            {
                'id': w.id,
                'lot_id': w.lot_id,
                'lot_name': w.lot.name,
                'vehicle_type': w.vehicle_type,
                'plate_number': w.plate_number,
                'desired_start_at': w.desired_start_at.isoformat(),
                'desired_end_at': w.desired_end_at.isoformat(),
                'status': w.status,
                'status_display': w.get_status_display(),
                'offer_expires_at': w.offer_expires_at.isoformat() if w.offer_expires_at else None,
            }
            for w in qs
        ])

    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    now = timezone.now()
    start_at = _parse_dt(request.data.get('start_at'), now + timedelta(minutes=15))
    end_at = _parse_dt(request.data.get('end_at'), start_at + timedelta(hours=2))
    w = WaitlistEntry.objects.create(
        user=request.user,
        lot=lot,
        vehicle_type=request.data.get('vehicle_type', 'CAR_4'),
        plate_number=request.data.get('plate_number', '').strip().upper(),
        desired_start_at=start_at,
        desired_end_at=end_at,
    )
    return Response({'id': w.id, 'status': w.status}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_waitlist_confirm(request, pk):
    w = get_object_or_404(WaitlistEntry, id=pk, user=request.user)
    if w.status != WaitlistEntry.Status.OFFERED:
        return Response({'detail': 'Lời mời không hợp lệ hoặc chưa đến lượt.'}, status=400)
    if w.offer_expires_at and timezone.now() > w.offer_expires_at:
        w.status = WaitlistEntry.Status.EXPIRED
        w.save(update_fields=['status'])
        return Response({'detail': 'Lời mời đã hết hạn.'}, status=400)

    lot, spot, _ = lock_and_allocate_spot(w.lot_id, w.vehicle_type, w.desired_start_at, w.desired_end_at)
    fee, pv, _ = estimate_parking_fee(lot, w.vehicle_type, w.desired_start_at, w.desired_end_at)
    booking = Booking.objects.create(
        user=request.user,
        lot=lot,
        plate_number=w.plate_number or '51A-00000',
        vehicle_type=w.vehicle_type,
        start_at=w.desired_start_at,
        end_at=w.desired_end_at,
        status=Booking.Status.CONFIRMED,
        assigned_spot=spot,
        pricing_version=pv,
        estimated_fee=fee,
        final_fee=fee,
    )
    w.status = WaitlistEntry.Status.CONFIRMED
    w.save(update_fields=['status'])
    return Response(_serialize_booking(booking), status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_closure_confirm(request, res_id):
    res = get_object_or_404(ClosureResolution, id=res_id, booking__user=request.user)
    action = request.data.get('action', 'CONFIRM')  # CONFIRM or REFUND
    booking = res.booking
    if action == 'CONFIRM' and res.target_lot:
        booking.lot = res.target_lot
        booking.final_fee += res.fee_difference
        booking.status = Booking.Status.CONFIRMED
        booking.save(update_fields=['lot', 'final_fee', 'status', 'updated_at'])
        res.customer_confirmed = True
        res.status = 'CONFIRMED'
        res.save(update_fields=['customer_confirmed', 'status'])
        return Response({'detail': f'Đã chuyển sang bãi {res.target_lot.name}.'})

    booking.status = Booking.Status.CANCELLED
    booking.save(update_fields=['status', 'updated_at'])
    res.status = 'REFUNDED'
    res.save(update_fields=['status'])
    pay = booking.payments.filter(status=PaymentTransaction.Status.PAID).first()
    if pay:
        RefundRequest.objects.create(
            booking=booking,
            payment=pay,
            amount=pay.paid_amount,
            reason='Hoàn tiền do bãi đóng đột xuất',
            status=RefundRequest.Status.PROCESSING,
        )
    return Response({'detail': 'Đã xác nhận hủy và tạo yêu cầu hoàn tiền.'})


@api_view(['GET'])
@permission_classes([AllowAny])
def api_monthly_plans(request):
    plans = MonthlyPlan.objects.filter(is_active=True).select_related('lot')
    return Response([
        {
            'id': p.id,
            'lot_id': p.lot_id,
            'lot_name': p.lot.name if p.lot else p.lot_group_name,
            'name': p.name,
            'vehicle_type': p.vehicle_type,
            'time_window_desc': p.time_window_desc,
            'is_guaranteed_spot': p.is_guaranteed_spot,
            'price': int(p.price),
            'duration_days': p.duration_days,
        }
        for p in plans
    ])


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_monthly_subscriptions(request):
    if request.method == 'GET':
        subs = MonthlySubscription.objects.filter(user=request.user).select_related('plan', 'vehicle', 'plan__lot')
        return Response([
            {
                'id': s.id,
                'plan_name': s.plan.name,
                'lot_name': s.plan.lot.name if s.plan.lot else s.plan.lot_group_name,
                'plate_number': s.vehicle.plate_number,
                'is_guaranteed_spot': s.plan.is_guaranteed_spot,
                'start_date': s.start_date.isoformat(),
                'end_date': s.end_date.isoformat(),
                'status': s.status,
                'status_display': s.get_status_display(),
                'auto_renew': s.auto_renew,
            }
            for s in subs
        ])

    plan = get_object_or_404(MonthlyPlan, id=request.data.get('plan_id'))
    vehicle = get_object_or_404(Vehicle, id=request.data.get('vehicle_id'), owner=request.user)
    start_d = timezone.localdate()
    end_d = start_d + timedelta(days=plan.duration_days)
    sub = MonthlySubscription.objects.create(
        user=request.user,
        plan=plan,
        vehicle=vehicle,
        start_date=start_d,
        end_date=end_d,
        auto_renew=bool(request.data.get('auto_renew', False)),
    )
    return Response({'id': sub.id, 'end_date': sub.end_date.isoformat()}, status=201)
