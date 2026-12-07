import json
import re
import urllib.request
from django.core.mail import send_mail
from django.conf import settings
from accounts.models import Notification, User
from admin_center.models import AuditLog
from lots.models import LotStaffAssignment


def validate_strong_password(password):
    """Kiểm tra mật khẩu >= 8 ký tự, có chữ hoa, chữ thường, chữ số và ký tự đặc biệt."""
    pw = password or ''
    if len(pw) < 8:
        return 'Mật khẩu phải có từ 8 ký tự trở lên.'
    if not re.search(r'[A-Z]', pw):
        return 'Mật khẩu phải có ít nhất 1 chữ cái in hoa (A–Z).'
    if not re.search(r'[a-z]', pw):
        return 'Mật khẩu phải có ít nhất 1 chữ cái in thường (a–z).'
    if not re.search(r'[0-9]', pw):
        return 'Mật khẩu phải có ít nhất 1 chữ số (0–9).'
    if not re.search(r'[!@#$%^&*()_\-+=]', pw):
        return 'Mật khẩu phải có ít nhất 1 ký tự đặc biệt (! @ # $ % ^ & * ( ) _ - + =).'
    return None


def send_sms_notification(phone, message):
    """Gửi SMS / Zalo ZNS qua webhook khi đã cấu hình SMS_WEBHOOK_URL."""
    if not phone or not getattr(settings, 'SMS_WEBHOOK_URL', ''):
        return False
    try:
        req = urllib.request.Request(
            settings.SMS_WEBHOOK_URL,
            data=json.dumps({'phone': phone, 'message': message}).encode('utf-8'),
            headers={
                'Content-Type': 'application/json',
                'Authorization': f"Bearer {getattr(settings, 'SMS_API_KEY', '')}",
            },
            method='POST',
        )
        with urllib.request.urlopen(req, timeout=4):
            return True
    except Exception:
        return False


def send_notification(user, title, message, category='SYSTEM', link_url=''):
    if not user:
        return None
    email_sent = False
    if user.notify_email and user.email:
        try:
            send_mail(
                subject=f"[Smart Parking] {title}",
                message=message,
                from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'noreply@smartparking.vn'),
                recipient_list=[user.email],
                fail_silently=True,
            )
            email_sent = True
        except Exception:
            email_sent = False

    if user.phone:
        send_sms_notification(user.phone, f"[Smart Parking] {title}: {message}")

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
