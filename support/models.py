from django.conf import settings
from django.db import models


class SupportTicket(models.Model):
    class Status(models.TextChoices):
        OPEN = 'OPEN', 'Mới tạo'
        IN_PROGRESS = 'IN_PROGRESS', 'Đang xử lý'
        WAITING_USER = 'WAITING_USER', 'Chờ phản hồi'
        RESOLVED = 'RESOLVED', 'Đã giải quyết'
        CLOSED = 'CLOSED', 'Đã đóng'

    ticket_code = models.CharField(max_length=20, unique=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='support_tickets')
    booking = models.ForeignKey('bookings.Booking', on_delete=models.SET_NULL, null=True, blank=True)
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.SET_NULL, null=True, blank=True)
    subject = models.CharField(max_length=200)
    category = models.CharField(max_length=50, default='BILLING')
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_tickets'
    )
    response_due_at = models.DateTimeField(null=True, blank=True)
    resolution_summary = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']


class TicketMessage(models.Model):
    ticket = models.ForeignKey(SupportTicket, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
