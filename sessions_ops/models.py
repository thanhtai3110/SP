from decimal import Decimal
from django.conf import settings
from django.db import models


class ParkingSession(models.Model):
    class Status(models.TextChoices):
        ACTIVE = 'ACTIVE', 'Đang trong bãi'
        COMPLETED = 'COMPLETED', 'Đã ra bãi'
        EXCEPTION = 'EXCEPTION', 'Ngoại lệ'

    booking = models.OneToOneField('bookings.Booking', on_delete=models.CASCADE, related_name='session')
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.PROTECT, related_name='sessions')
    plate_number = models.CharField(max_length=20)
    vehicle_type = models.CharField(max_length=20, default='CAR_4')
    entry_time = models.DateTimeField()
    exit_time = models.DateTimeField(null=True, blank=True)
    entry_staff = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='entry_sessions'
    )
    exit_staff = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='exit_sessions'
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    calculated_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    overstay_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    adjustment_amount = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    adjustment_reason = models.TextField(blank=True)
    is_lost_ticket = models.BooleanField(default=False)
    is_wrong_plate_resolved = models.BooleanField(default=False)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-entry_time']

    def __str__(self):
        return f"Session {self.booking.booking_code} - {self.plate_number}"


class GateScanLog(models.Model):
    class Action(models.TextChoices):
        ENTRY = 'ENTRY', 'Xe vào'
        EXIT = 'EXIT', 'Xe ra'

    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='gate_scans')
    booking = models.ForeignKey('bookings.Booking', on_delete=models.SET_NULL, null=True, blank=True)
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=10, choices=Action.choices)
    scanned_code = models.CharField(max_length=100)
    is_duplicate = models.BooleanField(default=False)
    result_message = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)


class Shift(models.Model):
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='shifts')
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='shifts')
    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    is_open = models.BooleanField(default=True)


class ShiftHandover(models.Model):
    shift = models.OneToOneField(Shift, on_delete=models.CASCADE, related_name='handover')
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='shift_handovers')
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    vehicles_remaining = models.PositiveIntegerField(default=0)
    cash_collected = models.DecimalField(max_digits=14, decimal_places=0, default=Decimal('0'))
    discrepancy_count = models.PositiveIntegerField(default=0)
    open_incidents_count = models.PositiveIntegerField(default=0)
    handover_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class IncidentLog(models.Model):
    class IncidentType(models.TextChoices):
        LOST_TICKET = 'LOST_TICKET', 'Mất vé'
        WRONG_PLATE = 'WRONG_PLATE', 'Sai biển số'
        OVERSTAY = 'OVERSTAY', 'Quá giờ'
        GATE_CLOSED = 'GATE_CLOSED', 'Cổng tạm đóng'
        FEE_ADJUSTMENT = 'FEE_ADJUSTMENT', 'Điều chỉnh tiền'
        OTHER = 'OTHER', 'Khác'

    class Status(models.TextChoices):
        OPEN = 'OPEN', 'Chưa xử lý'
        RESOLVED = 'RESOLVED', 'Đã xử lý'

    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='incidents')
    booking = models.ForeignKey('bookings.Booking', on_delete=models.SET_NULL, null=True, blank=True)
    incident_type = models.CharField(max_length=30, choices=IncidentType.choices)
    description = models.TextField()
    resolution_notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    reported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='reported_incidents'
    )
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='resolved_incidents'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
