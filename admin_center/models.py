from decimal import Decimal
from django.conf import settings
from django.db import models


class PlatformConfig(models.Model):
    platform_fee_rate = models.DecimalField(max_digits=5, decimal_places=4, default=Decimal('0.1000'))
    default_grace_hold_minutes = models.PositiveIntegerField(default=15)
    vehicle_types_config = models.JSONField(default=list)
    amenities_catalog = models.JSONField(default=list)
    notification_templates = models.JSONField(default=dict)
    general_policy = models.TextField(default='Chính sách chung nền tảng Parkly.')
    effective_from = models.DateTimeField()
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=100)
    target_model = models.CharField(max_length=80)
    target_id = models.CharField(max_length=60)
    reason = models.TextField(blank=True)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
