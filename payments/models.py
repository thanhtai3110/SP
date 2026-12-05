import uuid
from decimal import Decimal
from django.conf import settings
from django.db import models


class PromoCode(models.Model):
    code = models.CharField(max_length=40, unique=True)
    description = models.CharField(max_length=200, blank=True)
    discount_percent = models.PositiveSmallIntegerField(default=0)
    discount_fixed = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    min_order_amount = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, null=True, blank=True)
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField()
    max_uses = models.PositiveIntegerField(default=100)
    used_count = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.code


def generate_payment_code():
    return f"PAY{uuid.uuid4().hex[:8].upper()}"


class PaymentTransaction(models.Model):
    class Method(models.TextChoices):
        AT_LOT_CASH = 'AT_LOT_CASH', 'Tiền mặt tại bãi'
        ONLINE_DEMO = 'ONLINE_DEMO', 'Trực tuyến (Demo Gateway)'
        ENTERPRISE_WALLET = 'ENTERPRISE_WALLET', 'Ngân sách doanh nghiệp'

    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Chờ xác nhận'
        PAID = 'PAID', 'Đã thanh toán'
        FAILED = 'FAILED', 'Thất bại'
        PARTIAL_REFUND = 'PARTIAL_REFUND', 'Hoàn một phần'
        REFUNDED = 'REFUNDED', 'Đã hoàn tiền'

    payment_code = models.CharField(max_length=32, unique=True, default=generate_payment_code)
    booking = models.ForeignKey('bookings.Booking', on_delete=models.CASCADE, related_name='payments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    method = models.CharField(max_length=30, choices=Method.choices, default=Method.ONLINE_DEMO)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)

    base_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    discount_amount = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    surcharge_amount = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    paid_amount = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    remaining_amount = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    refunded_amount = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    platform_fee = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))

    gateway_ref = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']


class WebhookEvent(models.Model):
    event_id = models.CharField(max_length=100, unique=True)
    payment = models.ForeignKey(PaymentTransaction, on_delete=models.CASCADE, related_name='webhook_events')
    event_type = models.CharField(max_length=50)  # PAYMENT_SUCCEEDED, PAYMENT_FAILED
    payload = models.JSONField(default=dict)
    processed = models.BooleanField(default=False)
    is_duplicate = models.BooleanField(default=False)
    received_at = models.DateTimeField(auto_now_add=True)


class RefundRequest(models.Model):
    class Status(models.TextChoices):
        PROCESSING = 'PROCESSING', 'Đang xử lý hoàn tiền'
        COMPLETED = 'COMPLETED', 'Đã hoàn tiền'
        REJECTED = 'REJECTED', 'Từ chối'

    booking = models.ForeignKey('bookings.Booking', on_delete=models.CASCADE, related_name='refund_requests')
    payment = models.ForeignKey(PaymentTransaction, on_delete=models.CASCADE, related_name='refund_requests')
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROCESSING)
    estimated_processing_hours = models.PositiveSmallIntegerField(default=24)
    processed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)


class SettlementPeriod(models.Model):
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE, related_name='settlements')
    period_label = models.CharField(max_length=50)
    start_date = models.DateField()
    end_date = models.DateField()
    gross_revenue = models.DecimalField(max_digits=14, decimal_places=0, default=Decimal('0'))
    cash_collected = models.DecimalField(max_digits=14, decimal_places=0, default=Decimal('0'))
    online_collected = models.DecimalField(max_digits=14, decimal_places=0, default=Decimal('0'))
    platform_fee = models.DecimalField(max_digits=14, decimal_places=0, default=Decimal('0'))
    total_refunds = models.DecimalField(max_digits=14, decimal_places=0, default=Decimal('0'))
    net_payout = models.DecimalField(max_digits=14, decimal_places=0, default=Decimal('0'))
    status = models.CharField(max_length=20, default='DRAFT')  # DRAFT, SETTLED
    created_at = models.DateTimeField(auto_now_add=True)
