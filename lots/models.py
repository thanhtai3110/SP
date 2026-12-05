from decimal import Decimal
from django.conf import settings
from django.db import models


class Province(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    center_lat = models.FloatField(default=10.7769)
    center_lng = models.FloatField(default=106.7009)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class ParkingLot(models.Model):
    class Status(models.TextChoices):
        PENDING_REVIEW = 'PENDING_REVIEW', 'Chờ duyệt'
        NEEDS_INFO = 'NEEDS_INFO', 'Cần bổ sung'
        APPROVED = 'APPROVED', 'Đang hoạt động'
        REJECTED = 'REJECTED', 'Từ chối'
        SUSPENDED = 'SUSPENDED', 'Tạm đình chỉ'
        CLOSED_TEMP = 'CLOSED_TEMP', 'Tạm đóng'

    class ManagementMode(models.TextChoices):
        TOTAL_CAPACITY = 'TOTAL_CAPACITY', 'Theo tổng sức chứa'
        PER_SPOT = 'PER_SPOT', 'Chi tiết đến từng ô'

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='owned_lots')
    province = models.ForeignKey(Province, on_delete=models.PROTECT, related_name='lots')
    name = models.CharField('Tên bãi xe', max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    address = models.CharField('Địa chỉ', max_length=300)
    landmark_tags = models.JSONField('Điểm đến lân cận', default=list, blank=True)

    # Tọa độ cổng xe vào và lối đi bộ ra
    entry_lat = models.FloatField('Vĩ độ cổng vào')
    entry_lng = models.FloatField('Kinh độ cổng vào')
    walk_exit_lat = models.FloatField('Vĩ độ lối đi bộ ra', null=True, blank=True)
    walk_exit_lng = models.FloatField('Kinh độ lối đi bộ ra', null=True, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_REVIEW)
    review_notes = models.TextField('Ghi chú xét duyệt', blank=True)
    is_accepting_bookings = models.BooleanField('Đang nhận đặt mới', default=True)

    open_time = models.TimeField('Giờ mở cửa', default='06:00')
    close_time = models.TimeField('Giờ đóng cửa', default='23:00')
    is_24_7 = models.BooleanField('Mở 24/7', default=False)
    max_height_cm = models.PositiveIntegerField('Chiều cao tối đa (cm)', default=220)

    amenities = models.JSONField('Tiện ích đã khai báo', default=list, blank=True)
    ev_charger_types = models.JSONField('Loại đầu sạc EV', default=list, blank=True)
    supported_vehicle_types = models.JSONField('Loại xe tiếp nhận', default=list, blank=True)

    cancellation_policy = models.TextField(
        'Chính sách hủy',
        default='Miễn phí hủy trước giờ đến 60 phút. Hủy muộn hơn hoàn 50%.'
    )
    free_cancel_minutes_before = models.PositiveIntegerField(default=60)
    grace_hold_minutes = models.PositiveIntegerField('Thời gian giữ chỗ (phút)', default=15)

    management_mode = models.CharField(
        max_length=20, choices=ManagementMode.choices, default=ManagementMode.TOTAL_CAPACITY
    )
    total_capacity_car = models.PositiveIntegerField(default=30)
    total_capacity_motorbike = models.PositiveIntegerField(default=50)
    monthly_quota_car = models.PositiveIntegerField(default=5)
    monthly_quota_motorbike = models.PositiveIntegerField(default=10)
    reserved_quota_car = models.PositiveIntegerField(default=15)
    reserved_quota_motorbike = models.PositiveIntegerField(default=20)

    image_url = models.CharField(max_length=400, blank=True)
    contact_phone = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.name} ({self.province.name})"


class LotStaffAssignment(models.Model):
    class StaffRole(models.TextChoices):
        GATE = 'GATE', 'Nhân viên trực cổng'
        CASHIER = 'CASHIER', 'Thu ngân'
        MANAGER = 'MANAGER', 'Quản lý bãi'

    lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name='staff_assignments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lot_assignments')
    staff_role = models.CharField(max_length=20, choices=StaffRole.choices, default=StaffRole.GATE)
    shift_name = models.CharField(max_length=50, default='Ca sáng (06:00 - 14:00)')
    is_active = models.BooleanField(default=True)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('lot', 'user')


class PricingVersion(models.Model):
    lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name='pricing_versions')
    version_number = models.PositiveIntegerField(default=1)
    vehicle_type = models.CharField(max_length=20, default='CAR_4')
    first_hour_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('25000'))
    next_hour_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('15000'))
    overnight_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('120000'))
    weekend_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal('1.00'))
    monthly_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('1500000'))
    overstay_fee_per_hour = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('25000'))
    effective_from = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-version_number', '-created_at']


class LotClosure(models.Model):
    class ClosureType(models.TextChoices):
        HOLIDAY = 'HOLIDAY', 'Nghỉ lễ'
        MAINTENANCE = 'MAINTENANCE', 'Bảo trì'
        EMERGENCY = 'EMERGENCY', 'Đóng bãi đột xuất'

    lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name='closures')
    closure_type = models.CharField(max_length=20, choices=ClosureType.choices, default=ClosureType.MAINTENANCE)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    reason = models.TextField()
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)


class LotReview(models.Model):
    class ModerationStatus(models.TextChoices):
        VISIBLE = 'VISIBLE', 'Hiển thị'
        REPORTED = 'REPORTED', 'Bị báo cáo'
        HIDDEN = 'HIDDEN', 'Đã ẩn'

    lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name='reviews')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='lot_reviews')
    booking = models.OneToOneField('bookings.Booking', on_delete=models.CASCADE, related_name='review')
    rating = models.PositiveSmallIntegerField(default=5)
    comment = models.TextField()
    partner_reply = models.TextField(blank=True)
    partner_replied_at = models.DateTimeField(null=True, blank=True)
    moderation_status = models.CharField(
        max_length=20, choices=ModerationStatus.choices, default=ModerationStatus.VISIBLE
    )
    moderation_reason = models.TextField(blank=True)
    moderated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='moderated_reviews'
    )
    created_at = models.DateTimeField(auto_now_add=True)
