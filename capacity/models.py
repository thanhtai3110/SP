from django.conf import settings
from django.db import models


class ParkingZone(models.Model):
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='zones')
    floor_name = models.CharField('Tầng', max_length=50, default='Tầng 1')
    zone_code = models.CharField('Khu', max_length=20, default='A')
    vehicle_type = models.CharField(max_length=20, default='CAR_4')

    class Meta:
        unique_together = ('lot', 'floor_name', 'zone_code')

    def __str__(self):
        return f"{self.lot.name} - {self.floor_name} Khu {self.zone_code}"


class ParkingSpot(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = 'AVAILABLE', 'Trống'
        RESERVED = 'RESERVED', 'Đã giữ'
        OCCUPIED = 'OCCUPIED', 'Đang sử dụng'
        MAINTENANCE = 'MAINTENANCE', 'Bảo trì'

    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='spots')
    zone = models.ForeignKey(ParkingZone, on_delete=models.CASCADE, related_name='spots')
    spot_code = models.CharField('Mã ô', max_length=30)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.AVAILABLE)
    is_accessible = models.BooleanField(default=False)
    has_ev_charger = models.BooleanField(default=False)
    charger_type = models.CharField(max_length=30, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('lot', 'spot_code')
        ordering = ['spot_code']

    def __str__(self):
        return f"{self.lot.name} [{self.spot_code}]"


class SpotMoveLog(models.Model):
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='spot_moves')
    booking = models.ForeignKey('bookings.Booking', on_delete=models.SET_NULL, null=True, blank=True)
    from_spot = models.ForeignKey(ParkingSpot, on_delete=models.SET_NULL, null=True, related_name='moved_from_logs')
    to_spot = models.ForeignKey(ParkingSpot, on_delete=models.SET_NULL, null=True, related_name='moved_to_logs')
    moved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    reason = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)


class OccupancyForecast(models.Model):
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='forecasts')
    day_of_week = models.PositiveSmallIntegerField()  # 0=Mon .. 6=Sun
    hour = models.PositiveSmallIntegerField()  # 0..23
    predicted_occupancy_pct = models.PositiveSmallIntegerField(default=50)
    label = models.CharField(max_length=40, default='Trung bình')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('lot', 'day_of_week', 'hour')
