import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models


def generate_booking_code():
    return f"PK{uuid.uuid4().hex[:8].upper()}"


class MonthlyPlan(models.Model):
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, null=True, blank=True, related_name='monthly_plans')
    lot_group_name = models.CharField('Nhóm địa điểm', max_length=150, blank=True)
    name = models.CharField('Tên gói', max_length=150)
    vehicle_type = models.CharField(max_length=20, default='CAR_4')
    time_window_desc = models.CharField('Khung giờ áp dụng', max_length=150, default='Toàn thời gian (24/7)')
    is_guaranteed_spot = models.BooleanField('Bảo đảm 1 chỗ cố định', default=True)
    price = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('1500000'))
    duration_days = models.PositiveIntegerField(default=30)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.name} ({self.price} VNĐ)"


class MonthlySubscription(models.Model):
    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', 'Đang hiệu lực'
        EXPIRED = 'EXPIRED', 'Hết hạn'
        CANCELLED = 'CANCELLED', 'Đã hủy'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='monthly_subscriptions')
    plan = models.ForeignKey(MonthlyPlan, on_delete=models.PROTECT, related_name='subscriptions')
    vehicle = models.ForeignKey('accounts.Vehicle', on_delete=models.PROTECT, related_name='subscriptions')
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    auto_renew = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class Booking(models.Model):
    class BookingType(models.TextChoices):
        HOURLY = 'HOURLY', 'Gửi theo lượt'
        PREBOOK = 'PREBOOK', 'Đặt trước khung giờ'
        OVERNIGHT = 'OVERNIGHT', 'Gửi qua đêm'
        MONTHLY = 'MONTHLY', 'Vé tháng'
        WALKIN = 'WALKIN', 'Khách vãng lai'

    class Status(models.TextChoices):
        PENDING_PAYMENT = 'PENDING_PAYMENT', 'Chờ thanh toán'
        CONFIRMED = 'CONFIRMED', 'Đã xác nhận'
        ACTIVE = 'ACTIVE', 'Đang gửi trong bãi'
        COMPLETED = 'COMPLETED', 'Đã hoàn thành'
        CANCELLED = 'CANCELLED', 'Đã hủy'
        EXPIRED = 'EXPIRED', 'Hết hạn giữ chỗ'
        AWAITING_CLOSURE_CONFIRM = 'AWAITING_CLOSURE_CONFIRM', 'Chờ xác nhận đổi bãi'

    booking_code = models.CharField(max_length=20, unique=True, default=generate_booking_code)
    qr_token = models.CharField(max_length=64, unique=True, default=uuid.uuid4)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='bookings'
    )
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.PROTECT, related_name='bookings')
    vehicle = models.ForeignKey('accounts.Vehicle', on_delete=models.SET_NULL, null=True, blank=True)
    plate_number = models.CharField(max_length=20)
    vehicle_type = models.CharField(max_length=20, default='CAR_4')

    booking_type = models.CharField(max_length=20, choices=BookingType.choices, default=BookingType.PREBOOK)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.CONFIRMED)

    assigned_spot = models.ForeignKey(
        'capacity.ParkingSpot', on_delete=models.SET_NULL, null=True, blank=True, related_name='bookings'
    )
    saved_floor = models.CharField(max_length=50, blank=True)
    saved_zone = models.CharField(max_length=30, blank=True)
    saved_spot_note = models.CharField(max_length=200, blank=True)

    pricing_version = models.ForeignKey('lots.PricingVersion', on_delete=models.SET_NULL, null=True, blank=True)
    estimated_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    discount_amount = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    promo_code_str = models.CharField(max_length=50, blank=True)
    final_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    overstay_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))

    is_business_trip = models.BooleanField(default=False)
    organization = models.ForeignKey(
        'enterprise.Organization', on_delete=models.SET_NULL, null=True, blank=True, related_name='bookings'
    )
    department = models.ForeignKey(
        'enterprise.Department', on_delete=models.SET_NULL, null=True, blank=True, related_name='bookings'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.booking_code} - {self.plate_number} ({self.get_status_display()})"


class BookingExtension(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Chờ xác nhận'
        APPROVED = 'APPROVED', 'Đã gia hạn'
        REJECTED = 'REJECTED', 'Từ chối do xung đột'

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='extensions')
    old_end_at = models.DateTimeField()
    new_end_at = models.DateTimeField()
    extra_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    has_conflict = models.BooleanField(default=False)
    conflict_detail = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.APPROVED)
    created_at = models.DateTimeField(auto_now_add=True)


class WaitlistEntry(models.Model):
    class Status(models.TextChoices):
        WAITING = 'WAITING', 'Đang chờ'
        OFFERED = 'OFFERED', 'Đã gửi lời mời'
        CONFIRMED = 'CONFIRMED', 'Đã xác nhận'
        EXPIRED = 'EXPIRED', 'Hết hạn mời'
        CANCELLED = 'CANCELLED', 'Đã hủy'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='waitlist_entries')
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='waitlist_entries')
    vehicle_type = models.CharField(max_length=20, default='CAR_4')
    plate_number = models.CharField(max_length=20, blank=True)
    desired_start_at = models.DateTimeField()
    desired_end_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.WAITING)
    offer_expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class ClosureResolution(models.Model):
    class ResolutionType(models.TextChoices):
        TRANSFER = 'TRANSFER', 'Chuyển bãi khác'
        REFUND = 'REFUND', 'Hoàn tiền'
        KEEP = 'KEEP', 'Giữ nguyên'

    closure = models.ForeignKey('lots.LotClosure', on_delete=models.CASCADE, related_name='resolutions')
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name='closure_resolutions')
    resolution_type = models.CharField(max_length=20, choices=ResolutionType.choices, default=ResolutionType.REFUND)
    target_lot = models.ForeignKey(
        'lots.ParkingLot', on_delete=models.SET_NULL, null=True, blank=True, related_name='incoming_transfers'
    )
    fee_difference = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    requires_customer_confirm = models.BooleanField(default=False)
    customer_confirmed = models.BooleanField(default=False)
    status = models.CharField(max_length=20, default='PENDING')
    created_at = models.DateTimeField(auto_now_add=True)
