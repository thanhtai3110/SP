from datetime import timedelta
from decimal import Decimal
from django.db import transaction
from django.db.models import Avg, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.text import slugify
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from accounts.models import User
from accounts.services import log_audit, send_notification, user_can_manage_lot
from bookings.models import Booking, ClosureResolution
from capacity.services import get_lot_capacity_snapshot
from lots.models import LotClosure, LotReview, LotStaffAssignment, ParkingLot, PricingVersion, Province
from lots.services import attach_smart_recommendations, estimate_parking_fee, haversine_km


def _parse_time_window(request):
    now = timezone.now()
    start_str = request.GET.get('start_at') or (request.data.get('start_at') if hasattr(request, 'data') else None)
    end_str = request.GET.get('end_at') or (request.data.get('end_at') if hasattr(request, 'data') else None)
    start_at = parse_datetime(start_str) if start_str else None
    end_at = parse_datetime(end_str) if end_str else None
    if start_at and timezone.is_naive(start_at):
        start_at = timezone.make_aware(start_at)
    if end_at and timezone.is_naive(end_at):
        end_at = timezone.make_aware(end_at)
    if not start_at:
        start_at = now + timedelta(minutes=15)
    if not end_at or end_at <= start_at:
        end_at = start_at + timedelta(hours=2)
    return start_at, end_at


def _build_lot_card(lot, dest_lat, dest_lng, vehicle_type, start_at, end_at, booking_type='PREBOOK'):
    straight_km = haversine_km(dest_lat, dest_lng, lot.entry_lat, lot.entry_lng)
    # Ước lượng quãng đường lái xe (~1.28x đường chim bay trong đô thị) và thời gian lái
    est_drive_km = round(straight_km * 1.28, 2)
    est_drive_min = max(2, int(round(est_drive_km * 2.8)))

    walk_lat = lot.walk_exit_lat or lot.entry_lat
    walk_lng = lot.walk_exit_lng or lot.entry_lng
    walk_km = haversine_km(dest_lat, dest_lng, walk_lat, walk_lng)
    walk_m = max(40, int(round(walk_km * 1000)))
    walk_min = max(1, int(round(walk_m / 75)))

    snap = get_lot_capacity_snapshot(lot, vehicle_type, start_at, end_at)
    fee, pv, breakdown = estimate_parking_fee(lot, vehicle_type, start_at, end_at, booking_type=booking_type)
    avg_rating = lot.reviews.filter(moderation_status=LotReview.ModerationStatus.VISIBLE).aggregate(a=Avg('rating'))['a']

    return {
        'id': lot.id,
        'name': lot.name,
        'slug': lot.slug,
        'address': lot.address,
        'province_code': lot.province.code,
        'province_name': lot.province.name,
        'landmark_tags': lot.landmark_tags,
        'entry_lat': lot.entry_lat,
        'entry_lng': lot.entry_lng,
        'walk_exit_lat': lot.walk_exit_lat,
        'walk_exit_lng': lot.walk_exit_lng,
        'straight_distance_km': straight_km,
        'drive_distance_km': est_drive_km,
        'drive_minutes': est_drive_min,
        'walk_distance_m': walk_m,
        'walk_minutes': walk_min,
        'estimated_fee': int(fee),
        'pricing_breakdown': breakdown,
        'available_spots': snap['available_for_prebook'],
        'total_capacity': snap['total_capacity'],
        'has_closure': snap['has_closure'],
        'is_accepting_bookings': lot.is_accepting_bookings,
        'forecast': snap['forecast'],
        'open_time': lot.open_time.strftime('%H:%M'),
        'close_time': '24/7' if lot.is_24_7 else lot.close_time.strftime('%H:%M'),
        'is_24_7': lot.is_24_7,
        'max_height_cm': lot.max_height_cm,
        'amenities': lot.amenities,  # Chỉ hiển thị tiện ích chủ bãi đã khai báo
        'ev_charger_types': lot.ev_charger_types,
        'supported_vehicle_types': lot.supported_vehicle_types,
        'cancellation_policy': lot.cancellation_policy,
        'free_cancel_minutes_before': lot.free_cancel_minutes_before,
        'grace_hold_minutes': lot.grace_hold_minutes,
        'management_mode': lot.management_mode,
        'avg_rating': round(avg_rating, 1) if avg_rating else None,
        'updated_at': lot.updated_at.isoformat(),
    }


@api_view(['GET'])
@permission_classes([AllowAny])
def api_provinces(request):
    return Response([
        {
            'code': p.code,
            'name': p.name,
            'center_lat': p.center_lat,
            'center_lng': p.center_lng,
        }
        for p in Province.objects.filter(is_active=True)
    ])


@api_view(['GET'])
@permission_classes([AllowAny])
def api_lots_search(request):
    q = request.GET.get('q', '').strip().lower()
    province_code = request.GET.get('province', '').strip()
    vehicle_type = request.GET.get('vehicle_type', 'CAR_4')
    booking_type = request.GET.get('booking_type', 'PREBOOK')
    preference = request.GET.get('preference', '')
    min_height = request.GET.get('min_height_cm')
    charger_type = request.GET.get('charger_type', '').strip()
    amenities_req = [a.strip() for a in request.GET.get('amenities', '').split(',') if a.strip()]

    start_at, end_at = _parse_time_window(request)

    qs = ParkingLot.objects.filter(status=ParkingLot.Status.APPROVED).select_related('province')
    if province_code:
        qs = qs.filter(province__code=province_code)
    if min_height:
        try:
            qs = qs.filter(max_height_cm__gte=int(min_height))
        except ValueError:
            pass

    # Xác định tọa độ điểm đến
    dest_lat = request.GET.get('lat')
    dest_lng = request.GET.get('lng')
    if dest_lat and dest_lng:
        dest_lat, dest_lng = float(dest_lat), float(dest_lng)
    else:
        prov = Province.objects.filter(code=province_code).first() if province_code else Province.objects.first()
        dest_lat = prov.center_lat if prov else 10.7769
        dest_lng = prov.center_lng if prov else 106.7009

    results = []
    for lot in qs:
        if q:
            haystack = f"{lot.name} {lot.address} {' '.join(lot.landmark_tags)}".lower()
            if q not in haystack:
                continue
        if lot.supported_vehicle_types and vehicle_type not in lot.supported_vehicle_types:
            continue
        if amenities_req and not all(a in (lot.amenities or []) for a in amenities_req):
            continue
        if charger_type and charger_type not in (lot.ev_charger_types or []):
            continue
        results.append(_build_lot_card(lot, dest_lat, dest_lng, vehicle_type, start_at, end_at, booking_type))

    results.sort(key=lambda x: (x['available_spots'] == 0, x['straight_distance_km']))
    results = attach_smart_recommendations(results, preference=preference)

    return Response({
        'destination': {'lat': dest_lat, 'lng': dest_lng, 'query': q},
        'start_at': start_at.isoformat(),
        'end_at': end_at.isoformat(),
        'count': len(results),
        'results': results,
    })


@api_view(['GET'])
@permission_classes([AllowAny])
def api_lots_compare(request):
    ids_raw = [i.strip() for i in request.GET.get('ids', '').split(',') if i.strip().isdigit()][:3]
    if not ids_raw:
        return Response({'detail': 'Vui lòng chọn tối đa 3 bãi để so sánh.'}, status=400)
    vehicle_type = request.GET.get('vehicle_type', 'CAR_4')
    start_at, end_at = _parse_time_window(request)
    dest_lat = float(request.GET.get('lat', 10.7769))
    dest_lng = float(request.GET.get('lng', 106.7009))
    lots = ParkingLot.objects.filter(id__in=ids_raw, status=ParkingLot.Status.APPROVED).select_related('province')
    return Response([_build_lot_card(l, dest_lat, dest_lng, vehicle_type, start_at, end_at) for l in lots])


@api_view(['GET'])
@permission_classes([AllowAny])
def api_lot_detail(request, pk):
    lot = get_object_or_404(ParkingLot, id=pk)
    vehicle_type = request.GET.get('vehicle_type', 'CAR_4')
    start_at, end_at = _parse_time_window(request)
    card = _build_lot_card(lot, lot.entry_lat, lot.entry_lng, vehicle_type, start_at, end_at)
    reviews = lot.reviews.filter(moderation_status=LotReview.ModerationStatus.VISIBLE).select_related('user')[:20]
    card['reviews'] = [
        {
            'id': r.id,
            'user_name': r.user.full_name or r.user.username,
            'rating': r.rating,
            'comment': r.comment,
            'partner_reply': r.partner_reply,
            'created_at': r.created_at.isoformat(),
        }
        for r in reviews
    ]
    return Response(card)


@api_view(['POST'])
@permission_classes([AllowAny])
def api_pricing_simulate(request):
    """Công cụ nhập thử một lượt gửi để xem cách tính trước khi áp dụng giá mới."""
    first_hr = Decimal(str(request.data.get('first_hour_fee', 25000)))
    next_hr = Decimal(str(request.data.get('next_hour_fee', 15000)))
    overnight = Decimal(str(request.data.get('overnight_fee', 120000)))
    weekend_mult = Decimal(str(request.data.get('weekend_multiplier', '1.00')))
    hours = max(1, int(request.data.get('hours', 3)))
    is_overnight = bool(request.data.get('is_overnight', False))
    is_weekend = bool(request.data.get('is_weekend', False))

    base = overnight if is_overnight else (first_hr + max(0, hours - 1) * next_hr)
    total = (base * weekend_mult).quantize(Decimal('1')) if (is_weekend and not is_overnight) else base
    return Response({
        'hours': hours,
        'is_overnight': is_overnight,
        'is_weekend': is_weekend,
        'base_fee': int(base),
        'total_fee': int(total),
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_partner_lots(request):
    if request.user.role not in {User.Role.PARTNER, User.Role.ADMIN_SYS} and not request.user.is_superuser:
        return Response({'detail': 'Chỉ chủ bãi hoặc admin mới có quyền truy cập.'}, status=403)

    if request.method == 'GET':
        qs = ParkingLot.objects.all() if request.user.is_any_admin else ParkingLot.objects.filter(owner=request.user)
        qs = qs.select_related('province')
        data = []
        for lot in qs:
            active_sessions = Booking.objects.filter(lot=lot, status=Booking.Status.ACTIVE).count()
            upcoming = Booking.objects.filter(lot=lot, status=Booking.Status.CONFIRMED).count()
            revenue = (
                Booking.objects.filter(lot=lot, status=Booking.Status.COMPLETED)
                .aggregate(s=Sum('final_fee'))['s'] or 0
            )
            data.append({
                'id': lot.id,
                'name': lot.name,
                'province': lot.province.name,
                'province_code': lot.province.code,
                'address': lot.address,
                'status': lot.status,
                'status_display': lot.get_status_display(),
                'review_notes': lot.review_notes,
                'is_accepting_bookings': lot.is_accepting_bookings,
                'management_mode': lot.management_mode,
                'total_capacity_car': lot.total_capacity_car,
                'total_capacity_motorbike': lot.total_capacity_motorbike,
                'active_sessions': active_sessions,
                'upcoming_bookings': upcoming,
                'total_revenue': int(revenue),
                'entry_lat': lot.entry_lat,
                'entry_lng': lot.entry_lng,
            })
        return Response(data)

    # Tạo hồ sơ đăng ký bãi mới (chờ Admin duyệt)
    prov = get_object_or_404(Province, code=request.data.get('province_code', 'HCM'))
    name = request.data.get('name', '').strip()
    if not name:
        return Response({'detail': 'Vui lòng nhập tên bãi xe.'}, status=400)
    slug_base = slugify(name) or 'bai-xe'
    slug = f"{slug_base}-{timezone.now().strftime('%H%M%S')}"
    lot = ParkingLot.objects.create(
        owner=request.user,
        province=prov,
        name=name,
        slug=slug,
        address=request.data.get('address', ''),
        landmark_tags=request.data.get('landmark_tags', []),
        entry_lat=float(request.data.get('entry_lat', prov.center_lat)),
        entry_lng=float(request.data.get('entry_lng', prov.center_lng)),
        walk_exit_lat=request.data.get('walk_exit_lat'),
        walk_exit_lng=request.data.get('walk_exit_lng'),
        status=ParkingLot.Status.PENDING_REVIEW,
        max_height_cm=int(request.data.get('max_height_cm', 220)),
        amenities=request.data.get('amenities', ['covered', 'cctv']),
        supported_vehicle_types=request.data.get('supported_vehicle_types', ['MOTORBIKE', 'CAR_4', 'CAR_7']),
        total_capacity_car=int(request.data.get('total_capacity_car', 30)),
        total_capacity_motorbike=int(request.data.get('total_capacity_motorbike', 50)),
        reserved_quota_car=int(request.data.get('reserved_quota_car', 15)),
        reserved_quota_motorbike=int(request.data.get('reserved_quota_motorbike', 20)),
        contact_phone=request.data.get('contact_phone', request.user.phone),
    )
    PricingVersion.objects.create(
        lot=lot,
        version_number=1,
        vehicle_type='CAR_4',
        first_hour_fee=Decimal(str(request.data.get('first_hour_fee', 25000))),
        next_hour_fee=Decimal(str(request.data.get('next_hour_fee', 15000))),
        overnight_fee=Decimal(str(request.data.get('overnight_fee', 120000))),
        effective_from=timezone.now(),
        created_by=request.user,
    )
    log_audit(request.user, 'CREATE_LOT_APPLICATION', 'ParkingLot', lot.id, 'Đăng ký bãi mới chờ duyệt')
    return Response({'id': lot.id, 'status': lot.status, 'name': lot.name}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_partner_pricing(request, pk):
    lot = get_object_or_404(ParkingLot, id=pk)
    if not user_can_manage_lot(request.user, lot):
        return Response({'detail': 'Không có quyền cấu hình giá bãi này.'}, status=403)
    vtype = request.data.get('vehicle_type', 'CAR_4')
    last = PricingVersion.objects.filter(lot=lot, vehicle_type=vtype).first()
    next_ver = (last.version_number + 1) if last else 1
    PricingVersion.objects.filter(lot=lot, vehicle_type=vtype, is_active=True).update(is_active=False)
    pv = PricingVersion.objects.create(
        lot=lot,
        version_number=next_ver,
        vehicle_type=vtype,
        first_hour_fee=Decimal(str(request.data.get('first_hour_fee', 25000))),
        next_hour_fee=Decimal(str(request.data.get('next_hour_fee', 15000))),
        overnight_fee=Decimal(str(request.data.get('overnight_fee', 120000))),
        weekend_multiplier=Decimal(str(request.data.get('weekend_multiplier', '1.00'))),
        monthly_fee=Decimal(str(request.data.get('monthly_fee', 1500000))),
        overstay_fee_per_hour=Decimal(str(request.data.get('overstay_fee_per_hour', 25000))),
        effective_from=timezone.now(),
        is_active=True,
        created_by=request.user,
    )
    log_audit(request.user, 'UPDATE_PRICING', 'PricingVersion', pv.id, f'Cập nhật biểu giá v{next_ver} cho {lot.name}')
    return Response({'id': pv.id, 'version_number': pv.version_number}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_partner_toggle_accepting(request, pk):
    lot = get_object_or_404(ParkingLot, id=pk)
    if not user_can_manage_lot(request.user, lot):
        return Response({'detail': 'Không có quyền thao tác bãi này.'}, status=403)
    lot.is_accepting_bookings = not lot.is_accepting_bookings
    lot.save(update_fields=['is_accepting_bookings', 'updated_at'])
    log_audit(
        request.user,
        'TOGGLE_ACCEPTING_BOOKINGS',
        'ParkingLot',
        lot.id,
        f"Đặt mới: {'Mở' if lot.is_accepting_bookings else 'Tạm dừng'}",
    )
    return Response({'is_accepting_bookings': lot.is_accepting_bookings})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_partner_emergency_close(request, pk):
    """Đóng bãi đột xuất: liệt kê đơn bị ảnh hưởng, thông báo khách, hỗ trợ chuyển bãi hoặc hoàn tiền."""
    lot = get_object_or_404(ParkingLot, id=pk)
    if not user_can_manage_lot(request.user, lot):
        return Response({'detail': 'Không có quyền đóng bãi này.'}, status=403)

    reason = request.data.get('reason', 'Sự cố kỹ thuật đột xuất tại bãi')
    hours = int(request.data.get('duration_hours', 24))
    target_lot_id = request.data.get('target_lot_id')
    target_lot = ParkingLot.objects.filter(id=target_lot_id, status=ParkingLot.Status.APPROVED).first() if target_lot_id else None

    now = timezone.now()
    end_at = now + timedelta(hours=hours)

    with transaction.atomic():
        closure = LotClosure.objects.create(
            lot=lot,
            closure_type=LotClosure.ClosureType.EMERGENCY,
            start_at=now,
            end_at=end_at,
            reason=reason,
            created_by=request.user,
        )
        lot.status = ParkingLot.Status.CLOSED_TEMP
        lot.is_accepting_bookings = False
        lot.save(update_fields=['status', 'is_accepting_bookings', 'updated_at'])

        affected = Booking.objects.filter(
            lot=lot,
            status__in=[Booking.Status.CONFIRMED, Booking.Status.PENDING_PAYMENT],
            end_at__gt=now,
            start_at__lt=end_at,
        ).select_related('user')

        resolutions = []
        for b in affected:
            res_type = ClosureResolution.ResolutionType.TRANSFER if target_lot else ClosureResolution.ResolutionType.REFUND
            fee_diff = Decimal('0')
            if target_lot:
                new_fee, _, _ = estimate_parking_fee(target_lot, b.vehicle_type, b.start_at, b.end_at, b.booking_type)
                fee_diff = max(Decimal('0'), new_fee - b.final_fee)

            # Nếu đổi địa điểm hoặc tăng phí, yêu cầu khách xác nhận
            requires_confirm = bool(target_lot)
            if requires_confirm:
                b.status = Booking.Status.AWAITING_CLOSURE_CONFIRM
                b.save(update_fields=['status', 'updated_at'])

            res = ClosureResolution.objects.create(
                closure=closure,
                booking=b,
                resolution_type=res_type,
                target_lot=target_lot,
                fee_difference=fee_diff,
                requires_customer_confirm=requires_confirm,
                status='PENDING',
            )
            resolutions.append({
                'resolution_id': res.id,
                'booking_code': b.booking_code,
                'resolution_type': res_type,
                'target_lot_name': target_lot.name if target_lot else None,
                'fee_difference': int(fee_diff),
                'requires_customer_confirm': requires_confirm,
            })
            if b.user:
                msg = (
                    f"Bãi {lot.name} tạm đóng đột xuất ({reason}). "
                    + (
                        f"Đề xuất chuyển sang {target_lot.name} (phụ thu {int(fee_diff):,} đ). Vui lòng xác nhận."
                        if target_lot
                        else "Đơn của bạn đủ điều kiện hoàn tiền 100%."
                    )
                )
                send_notification(b.user, f"Cảnh báo đóng bãi: {lot.name}", msg, category='CLOSURE', link_url='/driver/')

        log_audit(request.user, 'EMERGENCY_CLOSE_LOT', 'ParkingLot', lot.id, reason, {'affected_count': len(resolutions)})

    return Response({
        'closure_id': closure.id,
        'lot_status': lot.status,
        'affected_count': len(resolutions),
        'resolutions': resolutions,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_lot_review(request, pk):
    lot = get_object_or_404(ParkingLot, id=pk)
    booking = get_object_or_404(Booking, id=request.data.get('booking_id'), user=request.user, lot=lot)
    if booking.status != Booking.Status.COMPLETED:
        return Response({'detail': 'Chỉ khách đã hoàn thành lượt gửi mới được đánh giá.'}, status=400)
    review, _ = LotReview.objects.update_or_create(
        booking=booking,
        defaults={
            'lot': lot,
            'user': request.user,
            'rating': min(5, max(1, int(request.data.get('rating', 5)))),
            'comment': request.data.get('comment', ''),
        },
    )
    return Response({'id': review.id, 'rating': review.rating}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_review_reply(request, review_id):
    review = get_object_or_404(LotReview, id=review_id)
    if not user_can_manage_lot(request.user, review.lot):
        return Response({'detail': 'Không có quyền phản hồi đánh giá này.'}, status=403)
    review.partner_reply = request.data.get('reply', '')
    review.partner_replied_at = timezone.now()
    review.save(update_fields=['partner_reply', 'partner_replied_at'])
    return Response({'detail': 'Đã gửi phản hồi.'})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_partner_lot_staff(request, pk):
    lot = get_object_or_404(ParkingLot, id=pk)
    if not user_can_manage_lot(request.user, lot):
        return Response({'detail': 'Không có quyền quản lý nhân viên bãi này.'}, status=403)
    if request.method == 'GET':
        qs = LotStaffAssignment.objects.filter(lot=lot).select_related('user')
        return Response([
            {
                'id': a.id,
                'username': a.user.username,
                'full_name': a.user.full_name,
                'staff_role': a.staff_role,
                'staff_role_display': a.get_staff_role_display(),
                'shift_name': a.shift_name,
                'is_active': a.is_active,
            }
            for a in qs
        ])
    username = request.data.get('username', '').strip()
    staff_user = get_object_or_404(User, username=username)
    a, _ = LotStaffAssignment.objects.update_or_create(
        lot=lot,
        user=staff_user,
        defaults={
            'staff_role': request.data.get('staff_role', LotStaffAssignment.StaffRole.GATE),
            'shift_name': request.data.get('shift_name', 'Ca sáng (06:00 - 14:00)'),
            'is_active': True,
        },
    )
    log_audit(request.user, 'ASSIGN_LOT_STAFF', 'LotStaffAssignment', a.id, f'Phân công {username} tại {lot.name}')
    return Response({'id': a.id, 'username': staff_user.username}, status=201)
