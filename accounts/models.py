from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    class Role(models.TextChoices):
        DRIVER = 'DRIVER', 'Tài xế / Người gửi xe'
        STAFF = 'STAFF', 'Nhân viên vận hành bãi'
        PARTNER = 'PARTNER', 'Chủ bãi đối tác'
        ENTERPRISE_ADMIN = 'ENTERPRISE_ADMIN', 'Quản trị doanh nghiệp'
        ADMIN_SYS = 'ADMIN_SYS', 'Admin toàn hệ thống'
        ADMIN_REGIONAL = 'ADMIN_REGIONAL', 'Admin vận hành khu vực'
        ADMIN_FINANCE = 'ADMIN_FINANCE', 'Admin tài chính'
        ADMIN_CS = 'ADMIN_CS', 'Chăm sóc khách hàng'

    full_name = models.CharField('Họ và tên', max_length=150, blank=True)
    phone = models.CharField('Số điện thoại', max_length=20, blank=True)
    role = models.CharField('Vai trò', max_length=30, choices=Role.choices, default=Role.DRIVER)
    scoped_provinces = models.JSONField('Tỉnh thành phụ trách', default=list, blank=True)
    notify_in_app = models.BooleanField('Thông báo trong ứng dụng', default=True)
    notify_email = models.BooleanField('Thông báo qua email', default=True)

    @property
    def is_any_admin(self):
        return self.role in {
            self.Role.ADMIN_SYS,
            self.Role.ADMIN_REGIONAL,
            self.Role.ADMIN_FINANCE,
            self.Role.ADMIN_CS,
        } or self.is_superuser

    def __str__(self):
        return f"{self.full_name or self.username} ({self.get_role_display()})"


class Vehicle(models.Model):
    class VehicleType(models.TextChoices):
        MOTORBIKE = 'MOTORBIKE', 'Xe máy'
        CAR_4 = 'CAR_4', 'Ô tô 4-5 chỗ'
        CAR_7 = 'CAR_7', 'Ô tô 7 chỗ / SUV'
        EV_CAR = 'EV_CAR', 'Ô tô điện'

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name='vehicles')
    plate_number = models.CharField('Biển số xe', max_length=20)
    vehicle_type = models.CharField('Loại xe', max_length=20, choices=VehicleType.choices, default=VehicleType.CAR_4)
    brand_model = models.CharField('Hãng / Dòng xe', max_length=100, blank=True)
    height_cm = models.PositiveIntegerField('Chiều cao (cm)', default=155)
    is_ev = models.BooleanField('Xe điện', default=False)
    charger_type = models.CharField('Đầu sạc', max_length=30, blank=True)
    is_default = models.BooleanField('Mặc định', default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_default', '-created_at']

    def save(self, *args, **kwargs):
        self.plate_number = self.plate_number.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.plate_number} - {self.get_vehicle_type_display()}"


class FavoriteLot(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='favorite_lots')
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='favorited_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'lot')


class Notification(models.Model):
    class Category(models.TextChoices):
        BOOKING = 'BOOKING', 'Đặt chỗ & Vé'
        WAITLIST = 'WAITLIST', 'Danh sách chờ'
        CLOSURE = 'CLOSURE', 'Thay đổi bãi'
        SUPPORT = 'SUPPORT', 'Hỗ trợ'
        DEVICE = 'DEVICE', 'Thiết bị'
        SYSTEM = 'SYSTEM', 'Hệ thống'

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    title = models.CharField(max_length=200)
    message = models.TextField()
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.SYSTEM)
    is_read = models.BooleanField(default=False)
    email_sent = models.BooleanField(default=False)
    link_url = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class PasswordResetOTP(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='reset_otps')
    code = models.CharField(max_length=6)
    expires_at = models.DateTimeField()
    is_used = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
