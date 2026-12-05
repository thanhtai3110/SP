from decimal import Decimal
from django.conf import settings
from django.db import models


class Organization(models.Model):
    name = models.CharField('Tên doanh nghiệp', max_length=200)
    tax_code = models.CharField('Mã số thuế', max_length=30, blank=True)
    admin_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='managed_orgs')
    default_monthly_limit_per_vehicle = models.DecimalField(
        max_digits=12, decimal_places=0, default=Decimal('1000000')
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Department(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='departments')
    name = models.CharField(max_length=120)
    approver = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='approving_depts'
    )

    def __str__(self):
        return f"{self.organization.name} - {self.name}"


class OrgMember(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='members')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='org_memberships')
    department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True)
    is_approver = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    joined_at = models.DateTimeField(auto_now_add=True)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('organization', 'user')


class OrgVehicle(models.Model):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='vehicles')
    department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True)
    assigned_driver = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_org_vehicles'
    )
    plate_number = models.CharField(max_length=20)
    vehicle_type = models.CharField(max_length=20, default='CAR_4')
    monthly_limit = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('1000000'))
    is_active = models.BooleanField(default=True)

    def save(self, *args, **kwargs):
        self.plate_number = self.plate_number.strip().upper()
        super().save(*args, **kwargs)


class ApprovalRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = 'PENDING', 'Chờ duyệt'
        APPROVED = 'APPROVED', 'Đã duyệt'
        REJECTED = 'REJECTED', 'Từ chối'

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='approval_requests')
    driver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='budget_approvals')
    org_vehicle = models.ForeignKey(OrgVehicle, on_delete=models.CASCADE, related_name='approval_requests')
    lot = models.ForeignKey('lots.ParkingLot', on_delete=models.CASCADE)
    requested_amount = models.DecimalField(max_digits=12, decimal_places=0)
    current_month_spent = models.DecimalField(max_digits=12, decimal_places=0, default=Decimal('0'))
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_org_approvals'
    )
    review_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
