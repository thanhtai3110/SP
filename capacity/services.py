from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from bookings.models import Booking
from capacity.models import OccupancyForecast, ParkingSpot
from lots.models import LotClosure, ParkingLot
from lots.services import normalize_vehicle_group


def get_lot_capacity_snapshot(lot, vehicle_type, start_at, end_at):
    """
    Tính toán sức chứa xác nhận được (confirmed bookable) tách biệt với dự báo (forecast).
    Bảo vệ sức chứa đã cam kết cho khách đặt trước khi nhận khách vãng lai.
    """
    group = normalize_vehicle_group(vehicle_type)
    if group == 'MOTORBIKE':
        total = lot.total_capacity_motorbike
        monthly_quota = lot.monthly_quota_motorbike
        reserved_quota = lot.reserved_quota_motorbike
    else:
        total = lot.total_capacity_car
        monthly_quota = lot.monthly_quota_car
        reserved_quota = lot.reserved_quota_car

    # Kiểm tra đóng bãi trong khoảng thời gian yêu cầu
    has_closure = LotClosure.objects.filter(
        lot=lot,
        is_active=True,
        start_at__lt=end_at,
        end_at__gt=start_at,
    ).exists()

    vehicle_filter = Q(vehicle_type='MOTORBIKE') if group == 'MOTORBIKE' else ~Q(vehicle_type='MOTORBIKE')

    overlapping_bookings = Booking.objects.filter(
        lot=lot,
        status__in=[Booking.Status.PENDING_PAYMENT, Booking.Status.CONFIRMED, Booking.Status.ACTIVE],
        start_at__lt=end_at,
        end_at__gt=start_at,
    ).filter(vehicle_filter)

    prebooked_count = overlapping_bookings.exclude(booking_type=Booking.BookingType.WALKIN).count()
    walkin_count = overlapping_bookings.filter(booking_type=Booking.BookingType.WALKIN).count()

    # Sức chứa khả dụng cho đặt trước = min(reserved_quota, total - monthly_quota) - prebooked_count
    bookable_cap = max(0, min(reserved_quota, total - monthly_quota))
    if lot.management_mode == ParkingLot.ManagementMode.PER_SPOT:
        maint_count = ParkingSpot.objects.filter(lot=lot, status=ParkingSpot.Status.MAINTENANCE).count()
        bookable_cap = max(0, bookable_cap - maint_count)

    available_prebook = 0 if (has_closure or not lot.is_accepting_bookings) else max(0, bookable_cap - prebooked_count)
    # Khách vãng lai chỉ được dùng phần sức chứa ngoài reserved_quota (hoặc phần còn trống không ảnh hưởng đơn đặt trước)
    walkin_cap = max(0, total - monthly_quota - max(reserved_quota, prebooked_count))
    available_walkin = 0 if has_closure else max(0, walkin_cap - walkin_count)

    local_start = timezone.localtime(start_at)
    forecast = OccupancyForecast.objects.filter(
        lot=lot, day_of_week=local_start.weekday(), hour=local_start.hour
    ).first()

    return {
        'total_capacity': total,
        'monthly_quota': monthly_quota,
        'reserved_quota': reserved_quota,
        'prebooked_count': prebooked_count,
        'walkin_count': walkin_count,
        'available_for_prebook': available_prebook,
        'available_for_walkin': available_walkin,
        'has_closure': has_closure,
        'forecast': {
            'is_forecast': True,
            'label': forecast.label if forecast else 'Trung bình',
            'predicted_pct': forecast.predicted_occupancy_pct if forecast else 55,
            'updated_at': (forecast.updated_at if forecast else lot.updated_at).isoformat(),
        },
    }


def lock_and_allocate_spot(lot_id, vehicle_type, start_at, end_at, is_walkin=False):
    """
    Dùng giao dịch CSDL + select_for_update để ngăn đặt trùng chỗ cuối cùng.
    Trả về (lot, assigned_spot_or_None, snapshot) hoặc raise ValueError nếu hết chỗ.
    """
    with transaction.atomic():
        lot = ParkingLot.objects.select_for_update().get(id=lot_id)
        if lot.status != ParkingLot.Status.APPROVED:
            raise ValueError('Bãi đỗ xe hiện không ở trạng thái hoạt động.')

        snap = get_lot_capacity_snapshot(lot, vehicle_type, start_at, end_at)
        if snap['has_closure']:
            raise ValueError('Bãi đỗ xe có lịch đóng cửa hoặc bảo trì trong khung giờ này.')

        if is_walkin:
            if snap['available_for_walkin'] <= 0:
                raise ValueError('Đã hết chỗ cho khách vãng lai (đang bảo vệ chỗ cho khách đặt trước).')
        else:
            if not lot.is_accepting_bookings:
                raise ValueError('Bãi đỗ xe tạm dừng nhận đơn đặt mới.')
            if snap['available_for_prebook'] <= 0:
                raise ValueError('Bãi đã hết chỗ trong khung giờ này. Bạn có thể tham gia danh sách chờ.')

        assigned_spot = None
        if lot.management_mode == ParkingLot.ManagementMode.PER_SPOT:
            busy_spot_ids = Booking.objects.filter(
                lot=lot,
                assigned_spot__isnull=False,
                status__in=[Booking.Status.PENDING_PAYMENT, Booking.Status.CONFIRMED, Booking.Status.ACTIVE],
                start_at__lt=end_at,
                end_at__gt=start_at,
            ).values_list('assigned_spot_id', flat=True)

            spot_qs = ParkingSpot.objects.select_for_update().filter(
                lot=lot,
                status__in=[ParkingSpot.Status.AVAILABLE],
            ).exclude(id__in=busy_spot_ids)

            if vehicle_type == 'EV_CAR':
                ev_spot = spot_qs.filter(has_ev_charger=True).first()
                assigned_spot = ev_spot or spot_qs.first()
            else:
                assigned_spot = spot_qs.first()

            if assigned_spot:
                assigned_spot.status = ParkingSpot.Status.RESERVED
                assigned_spot.save(update_fields=['status', 'updated_at'])

        return lot, assigned_spot, snap


def check_extension_conflict(booking, new_end_at):
    """Kiểm tra ảnh hưởng của việc gia hạn đến các đơn kế tiếp."""
    if new_end_at <= booking.end_at:
        return True, 'Giờ kết thúc mới phải lớn hơn giờ kết thúc hiện tại.'

    # 1. Kiểm tra nếu có ô cố định bị trùng với đơn kế tiếp
    if booking.assigned_spot:
        conflict_next = (
            Booking.objects.filter(
                lot=booking.lot,
                assigned_spot=booking.assigned_spot,
                status__in=[Booking.Status.PENDING_PAYMENT, Booking.Status.CONFIRMED, Booking.Status.ACTIVE],
                start_at__lt=new_end_at,
                end_at__gt=booking.end_at,
            )
            .exclude(id=booking.id)
            .order_by('start_at')
            .first()
        )
        if conflict_next:
            local_t = timezone.localtime(conflict_next.start_at).strftime('%H:%M %d/%m')
            return True, f"Ô {booking.assigned_spot.spot_code} đã có đơn kế tiếp ({conflict_next.booking_code}) lúc {local_t}."

    # 2. Kiểm tra sức chứa tổng thể trong khoảng gia hạn [booking.end_at, new_end_at]
    snap = get_lot_capacity_snapshot(booking.lot, booking.vehicle_type, booking.end_at, new_end_at)
    if snap['available_for_prebook'] <= 0:
        return True, 'Bãi đã đầy trong khung giờ gia hạn do các đơn đặt trước kế tiếp.'

    return False, ''
