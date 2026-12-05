from django.core.mail import send_mail
from django.conf import settings
from accounts.models import Notification, User
from admin_center.models import AuditLog
from lots.models import LotStaffAssignment


def send_notification(user, title, message, category='SYSTEM', link_url=''):
    if not user:
        return None
    email_sent = False
    if user.notify_email and user.email:
        try:
            send_mail(
                subject=f"[Parkly] {title}",
                message=message,
                from_email='noreply@parkly.vn',
                recipient_list=[user.email],
                fail_silently=True,
            )
            email_sent = True
        except Exception:
            email_sent = False

    if user.notify_in_app:
        return Notification.objects.create(
            user=user,
            title=title,
            message=message,
            category=category,
            email_sent=email_sent,
            link_url=link_url,
        )
    return None


def log_audit(actor, action, target_model, target_id, reason='', details=None):
    return AuditLog.objects.create(
        actor=actor if (actor and getattr(actor, 'is_authenticated', False)) else None,
        action=action,
        target_model=target_model,
        target_id=str(target_id),
        reason=reason,
        details=details or {},
    )


def user_can_operate_lot(user, lot):
    """Kiểm tra nhân viên hoặc chủ bãi có quyền thao tác trên bãi xe này không."""
    if not user or not user.is_authenticated:
        return False
    if user.role == User.Role.ADMIN_SYS or user.is_superuser:
        return True
    if lot.owner_id == user.id:
        return True
    return LotStaffAssignment.objects.filter(lot=lot, user=user, is_active=True).exists()


def user_can_manage_lot(user, lot):
    """Kiểm tra quyền quản lý bãi (chủ bãi, quản lý bãi hoặc admin hệ thống)."""
    if not user or not user.is_authenticated:
        return False
    if user.role == User.Role.ADMIN_SYS or user.is_superuser:
        return True
    if lot.owner_id == user.id:
        return True
    return LotStaffAssignment.objects.filter(
        lot=lot, user=user, is_active=True, staff_role=LotStaffAssignment.StaffRole.MANAGER
    ).exists()


def user_can_access_province(user, province_code):
    if not user or not user.is_authenticated:
        return False
    if user.role == User.Role.ADMIN_SYS or user.is_superuser:
        return True
    if user.role in {User.Role.ADMIN_REGIONAL, User.Role.ADMIN_FINANCE, User.Role.ADMIN_CS}:
        if not user.scoped_provinces:
            return True
        return province_code in user.scoped_provinces
    return False


def mask_phone(phone, viewer):
    if not phone:
        return ''
    if viewer and (viewer.role in {User.Role.ADMIN_SYS, User.Role.ADMIN_CS} or viewer.is_superuser):
        return phone
    if len(phone) >= 7:
        return f"{phone[:3]}****{phone[-3:]}"
    return '***'
