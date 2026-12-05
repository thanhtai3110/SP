from django.conf import settings
from django.db import models


class Device(models.Model):
    class DeviceType(models.TextChoices):
        LPR_CAMERA = 'LPR_CAMERA', 'Camera đọc biển số (LPR)'
        BAY_SENSOR = 'BAY_SENSOR', 'Cảm biến ô đỗ'
        BARRIER = 'BARRIER', 'Barrier tự động'

    class Status(models.TextChoices):
        ONLINE = 'ONLINE', 'Đang kết nối'
        OFFLINE = 'OFFLINE', 'Mất kết nối'

    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='devices')
    device_code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=120)
    device_type = models.CharField(max_length=20, choices=DeviceType.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ONLINE)
    linked_spot = models.ForeignKey('capacity.ParkingSpot', on_delete=models.SET_NULL, null=True, blank=True)
    last_sync_at = models.DateTimeField(auto_now=True)


class DeviceEvent(models.Model):
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name='events')
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='device_events')
    event_type = models.CharField(max_length=40)  # LPR_ENTRY, LPR_EXIT, SENSOR_OCCUPIED, SENSOR_FREE, OFFLINE
    detected_plate = models.CharField(max_length=20, blank=True)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class DiscrepancyAlert(models.Model):
    class Status(models.TextChoices):
        OPEN = 'OPEN', 'Cần kiểm tra'
        CONFIRMED = 'CONFIRMED', 'Đã xác nhận'
        CORRECTED = 'CORRECTED', 'Đã sửa dữ liệu'

    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='discrepancies')
    device = models.ForeignKey(Device, on_delete=models.SET_NULL, null=True, blank=True)
    booking = models.ForeignKey('bookings.Booking', on_delete=models.SET_NULL, null=True, blank=True)
    alert_type = models.CharField(max_length=40)  # PLATE_MISMATCH, SENSOR_MISMATCH, DEVICE_OFFLINE
    message = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    resolution_reason = models.TextField(blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
