from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.services import log_audit, user_can_manage_lot, user_can_operate_lot
from bookings.models import Booking
from capacity.models import ParkingSpot, SpotMoveLog
from capacity.services import lock_and_allocate_spot
from lots.models import LotStaffAssignment, ParkingLot
from lots.services import estimate_parking_fee
from payments.models import PaymentTransaction
from sessions_ops.models import GateScanLog, IncidentLog, ParkingSession, Shift, ShiftHandover


def _find_booking_for_lot(lot, code_or_plate):
    token = code_or_plate.strip()
    return (
        Booking.objects.filter(lot=lot)
        .filter(
            Q(qr_token=token) | Q(booking_code__iexact=token) | Q(plate_number__iexact=token)
        )
        .order_by('-created_at')
        .first()
    )


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_gate_assigned_lots(request):
    if request.user.is_any_admin:
        lots = ParkingLot.objects.filter(status=ParkingLot.Status.APPROVED)
    else:
        assigned_ids = LotStaffAssignment.objects.filter(user=request.user, is_active=True).values_list('lot_id', flat=True)
        lots = ParkingLot.objects.filter(Q(owner=request.user) | Q(id__in=assigned_ids)).distinct()
    return Response([
        {
            'id': l.id,
            'name': l.name,
            'address': l.address,
            'management_mode': l.management_mode,
        }
        for l in lots
    ])


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_gate_queue(request, lot_id):
    lot = get_object_or_404(ParkingLot, id=lot_id)
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Không có quyền xem danh sách xe tại bãi này.'}, status=403)
    bookings = Booking.objects.filter(
        lot=lot,
        status__in=[Booking.Status.CONFIRMED, Booking.Status.PENDING_PAYMENT, Booking.Status.ACTIVE],
    ).select_related('assigned_spot').order_by('-updated_at')[:30]
    return Response([
        {
            'id': b.id,
            'booking_code': b.booking_code,
            'plate_number': b.plate_number,
            'booking_type_display': b.get_booking_type_display(),
            'status': b.status,
            'status_display': b.get_status_display(),
            'spot': b.assigned_spot.spot_code if b.assigned_spot else 'Tự do',
            'start_at': b.start_at.isoformat(),
        }
        for b in bookings
    ])


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_gate_entry(request):
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Bạn không có quyền vận hành tại bãi xe này.'}, status=403)

    code = request.data.get('code', '').strip()
    if not code:
        return Response({'detail': 'Vui lòng quét QR, nhập mã vé hoặc biển số.'}, status=400)

    # Kiểm tra vé có tồn tại ở bãi khác để báo lỗi rõ ràng
    booking = _find_booking_for_lot(lot, code)
    if not booking:
        other = Booking.objects.filter(Q(qr_token=code) | Q(booking_code__iexact=code)).first()
        if other:
            return Response({'detail': f'Vé thuộc bãi {other.lot.name}, không phải bãi này.'}, status=400)
        return Response({'detail': 'Không tìm thấy vé phù hợp trong phạm vi bãi.'}, status=404)

    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(id=booking.id)
        # Chống quét hai lần
        if booking.status == Booking.Status.ACTIVE or hasattr(booking, 'session'):
            GateScanLog.objects.create(
                lot=lot,
                booking=booking,
                staff=request.user,
                action=GateScanLog.Action.ENTRY,
                scanned_code=code,
                is_duplicate=True,
                result_message='Quét trùng lặp lúc vào - giữ nguyên lượt gửi hiện tại',
            )
            return Response({
                'is_duplicate': True,
                'detail': 'Vé đã được check-in trước đó. Không tạo lượt trùng lặp.',
                'booking_code': booking.booking_code,
                'plate_number': booking.plate_number,
            })

        if booking.status not in [Booking.Status.CONFIRMED, Booking.Status.PENDING_PAYMENT]:
            return Response({'detail': f'Trạng thái vé không hợp lệ để vào bãi ({booking.get_status_display()}).'}, status=400)

        now = timezone.now()
        session = ParkingSession.objects.create(
            booking=booking,
            lot=lot,
            plate_number=booking.plate_number,
            vehicle_type=booking.vehicle_type,
            entry_time=now,
            entry_staff=request.user,
            status=ParkingSession.Status.ACTIVE,
        )
        booking.status = Booking.Status.ACTIVE
        booking.save(update_fields=['status', 'updated_at'])

        if booking.assigned_spot:
            booking.assigned_spot.status = ParkingSpot.Status.OCCUPIED
            booking.assigned_spot.save(update_fields=['status', 'updated_at'])

        GateScanLog.objects.create(
            lot=lot,
            booking=booking,
            staff=request.user,
            action=GateScanLog.Action.ENTRY,
            scanned_code=code,
            is_duplicate=False,
            result_message='Cho xe vào bãi thành công',
        )
        return Response({
            'is_duplicate': False,
            'session_id': session.id,
            'booking_code': booking.booking_code,
            'plate_number': booking.plate_number,
            'spot': booking.assigned_spot.spot_code if booking.assigned_spot else 'Tự do',
            'entry_time': now.isoformat(),
        })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_gate_exit(request):
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Bạn không có quyền vận hành tại bãi xe này.'}, status=403)

    code = request.data.get('code', '').strip()
    booking = _find_booking_for_lot(lot, code)
    if not booking:
        return Response({'detail': 'Không tìm thấy vé hoặc xe đang gửi trong bãi.'}, status=404)

    with transaction.atomic():
        booking = Booking.objects.select_for_update().get(id=booking.id)
        session = getattr(booking, 'session', None)
        if not session:
            return Response({'detail': 'Xe chưa có lượt vào bãi.'}, status=400)

        # Chống quét hai lần lúc ra
        if session.status == ParkingSession.Status.COMPLETED:
            GateScanLog.objects.create(
                lot=lot,
                booking=booking,
                staff=request.user,
                action=GateScanLog.Action.EXIT,
                scanned_code=code,
                is_duplicate=True,
                result_message='Quét trùng lặp lúc ra - không thu tiền lần 2',
            )
            return Response({
                'is_duplicate': True,
                'detail': 'Xe đã hoàn tất check-out trước đó. Không thu tiền hai lần.',
                'booking_code': booking.booking_code,
                'final_fee': int(booking.final_fee),
            })

        now = timezone.now()
        calc_fee, _, breakdown = estimate_parking_fee(
            lot, booking.vehicle_type, session.entry_time, now, booking.booking_type, booking.pricing_version
        )
        overstay = Decimal('0')
        if now > booking.end_at:
            over_hours = max(1, int((now - booking.end_at).total_seconds() // 3600) + 1)
            overstay = Decimal(over_hours) * Decimal(str(breakdown.get('overstay_fee_per_hour', 25000)))

        final_total = max(Decimal('0'), calc_fee - booking.discount_amount)
        session.exit_time = now
        session.exit_staff = request.user
        session.calculated_fee = calc_fee
        session.overstay_fee = overstay
        session.status = ParkingSession.Status.COMPLETED
        session.save()

        booking.final_fee = final_total
        booking.overstay_fee = overstay
        booking.status = Booking.Status.COMPLETED
        booking.save(update_fields=['final_fee', 'overstay_fee', 'status', 'updated_at'])

        if booking.assigned_spot:
            booking.assigned_spot.status = ParkingSpot.Status.AVAILABLE
            booking.assigned_spot.save(update_fields=['status', 'updated_at'])

        pay = booking.payments.first()
        if pay:
            already_paid = pay.paid_amount
            due = max(Decimal('0'), final_total - already_paid)
            if request.data.get('collect_cash', True):
                pay.paid_amount += due
                pay.remaining_amount = Decimal('0')
                pay.status = PaymentTransaction.Status.PAID
            else:
                pay.remaining_amount = due
            pay.surcharge_amount = overstay
            pay.save()

        GateScanLog.objects.create(
            lot=lot,
            booking=booking,
            staff=request.user,
            action=GateScanLog.Action.EXIT,
            scanned_code=code,
            is_duplicate=False,
            result_message='Cho xe ra bãi và tất toán thành công',
        )

        return Response({
            'is_duplicate': False,
            'booking_code': booking.booking_code,
            'plate_number': booking.plate_number,
            'entry_time': session.entry_time.isoformat(),
            'exit_time': now.isoformat(),
            'calculated_fee': int(calc_fee),
            'overstay_fee': int(overstay),
            'final_fee': int(final_total),
        })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_gate_walkin(request):
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Không có quyền vận hành bãi này.'}, status=403)

    plate = request.data.get('plate_number', '').strip().upper()
    vehicle_type = request.data.get('vehicle_type', 'CAR_4')
    if not plate:
        return Response({'detail': 'Vui lòng nhập biển số xe.'}, status=400)

    now = timezone.now()
    est_end = now + timedelta(hours=2)
    try:
        with transaction.atomic():
            _, spot, _ = lock_and_allocate_spot(lot.id, vehicle_type, now, est_end, is_walkin=True)
            fee, pv, _ = estimate_parking_fee(lot, vehicle_type, now, est_end, 'WALKIN')
            booking = Booking.objects.create(
                user=None,
                lot=lot,
                plate_number=plate,
                vehicle_type=vehicle_type,
                booking_type=Booking.BookingType.WALKIN,
                start_at=now,
                end_at=est_end,
                status=Booking.Status.ACTIVE,
                assigned_spot=spot,
                pricing_version=pv,
                estimated_fee=fee,
                final_fee=fee,
            )
            if spot:
                spot.status = ParkingSpot.Status.OCCUPIED
                spot.save(update_fields=['status', 'updated_at'])
            ParkingSession.objects.create(
                booking=booking,
                lot=lot,
                plate_number=plate,
                vehicle_type=vehicle_type,
                entry_time=now,
                entry_staff=request.user,
                status=ParkingSession.Status.ACTIVE,
            )
            PaymentTransaction.objects.create(
                booking=booking,
                method=PaymentTransaction.Method.AT_LOT_CASH,
                status=PaymentTransaction.Status.PENDING,
                base_fee=fee,
                remaining_amount=fee,
            )
            return Response({
                'booking_code': booking.booking_code,
                'plate_number': plate,
                'spot': spot.spot_code if spot else 'Tự do',
            }, status=201)
    except ValueError as e:
        return Response({'detail': str(e)}, status=409)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_gate_spots(request, lot_id):
    lot = get_object_or_404(ParkingLot, id=lot_id)
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Không có quyền xem sơ đồ bãi này.'}, status=403)
    spots = ParkingSpot.objects.filter(lot=lot).select_related('zone')
    return Response([
        {
            'id': s.id,
            'spot_code': s.spot_code,
            'floor_name': s.zone.floor_name,
            'zone_code': s.zone.zone_code,
            'status': s.status,
            'status_display': s.get_status_display(),
            'is_accessible': s.is_accessible,
            'has_ev_charger': s.has_ev_charger,
        }
        for s in spots
    ])


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_gate_spot_move(request):
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Không có quyền điều phối ô tại bãi này.'}, status=403)
    booking = get_object_or_404(Booking, id=request.data.get('booking_id'), lot=lot)
    to_spot = get_object_or_404(ParkingSpot, id=request.data.get('to_spot_id'), lot=lot)
    if to_spot.status != ParkingSpot.Status.AVAILABLE:
        return Response({'detail': 'Ô đích hiện không trống.'}, status=400)
    from_spot = booking.assigned_spot
    if from_spot:
        from_spot.status = ParkingSpot.Status.AVAILABLE
        from_spot.save(update_fields=['status', 'updated_at'])
    to_spot.status = ParkingSpot.Status.OCCUPIED if booking.status == Booking.Status.ACTIVE else ParkingSpot.Status.RESERVED
    to_spot.save(update_fields=['status', 'updated_at'])
    booking.assigned_spot = to_spot
    booking.save(update_fields=['assigned_spot', 'updated_at'])
    SpotMoveLog.objects.create(
        lot=lot,
        booking=booking,
        from_spot=from_spot,
        to_spot=to_spot,
        moved_by=request.user,
        reason=request.data.get('reason', 'Điều phối lại ô đỗ'),
    )
    return Response({'detail': f'Đã chuyển xe sang ô {to_spot.spot_code}.'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_gate_shift_handover(request):
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Không có quyền kết ca tại bãi này.'}, status=403)
    shift = Shift.objects.filter(lot=lot, staff=request.user, is_open=True).first()
    if not shift:
        shift = Shift.objects.create(lot=lot, staff=request.user)
    shift.is_open = False
    shift.ended_at = timezone.now()
    shift.save()

    vehicles_rem = ParkingSession.objects.filter(lot=lot, status=ParkingSession.Status.ACTIVE).count()
    cash = (
        PaymentTransaction.objects.filter(
            booking__lot=lot,
            method=PaymentTransaction.Method.AT_LOT_CASH,
            status=PaymentTransaction.Status.PAID,
            created_at__gte=shift.started_at,
        ).aggregate(s=Sum('paid_amount'))['s']
        or 0
    )
    open_inc = IncidentLog.objects.filter(lot=lot, status=IncidentLog.Status.OPEN).count()
    handover = ShiftHandover.objects.create(
        shift=shift,
        lot=lot,
        staff=request.user,
        vehicles_remaining=vehicles_rem,
        cash_collected=cash,
        discrepancy_count=int(request.data.get('discrepancy_count', 0)),
        open_incidents_count=open_inc,
        handover_notes=request.data.get('notes', ''),
    )
    return Response({
        'handover_id': handover.id,
        'vehicles_remaining': vehicles_rem,
        'cash_collected': int(cash),
        'open_incidents_count': open_inc,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_gate_exception(request):
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Không có quyền thao tác bãi này.'}, status=403)
    inc_type = request.data.get('incident_type', IncidentLog.IncidentType.OTHER)
    reason = request.data.get('reason', '').strip()
    if not reason:
        return Response({'detail': 'Thao tác ngoại lệ bắt buộc phải ghi lý do.'}, status=400)

    booking = None
    if request.data.get('booking_code'):
        booking = Booking.objects.filter(lot=lot, booking_code=request.data.get('booking_code')).first()

    if inc_type == IncidentLog.IncidentType.FEE_ADJUSTMENT and not user_can_manage_lot(request.user, lot):
        return Response({'detail': 'Chỉ quản lý bãi hoặc chủ bãi mới được phép điều chỉnh tiền.'}, status=403)

    inc = IncidentLog.objects.create(
        lot=lot,
        booking=booking,
        incident_type=inc_type,
        description=reason,
        reported_by=request.user,
    )
    log_audit(request.user, f'GATE_EXCEPTION_{inc_type}', 'IncidentLog', inc.id, reason)
    return Response({'id': inc.id, 'incident_type': inc_type}, status=201)
