from django.shortcuts import redirect, render
from accounts.models import User


def home_page(request):
    if request.user.is_authenticated:
        if request.user.role == User.Role.STAFF:
            return redirect('/gate/')
        if request.user.role == User.Role.PARTNER:
            return redirect('/partner/')
        if request.user.role == User.Role.ENTERPRISE_ADMIN:
            return redirect('/enterprise/')
        if request.user.is_any_admin:
            return redirect('/admin-center/')
    return render(request, 'portals/home.html')


def driver_portal(request):
    if request.user.is_authenticated and request.user.role != User.Role.DRIVER:
        return _deny(request, 'Tài xế / Người gửi xe')
    return render(request, 'portals/driver.html')


def login_page(request):
    return render(request, 'portals/login.html')


def settings_page(request):
    if not request.user.is_authenticated:
        return redirect('/login/?next=/settings/')
    return render(request, 'portals/settings.html')


def _deny(request, required_role_label):
    return render(request, 'portals/forbidden.html', {'required_role': required_role_label}, status=403)


def gate_portal(request):
    if not request.user.is_authenticated:
        return redirect('/login/?next=/gate/')
    if request.user.role not in {User.Role.STAFF, User.Role.PARTNER} and not request.user.is_any_admin:
        return _deny(request, 'Nhân viên vận hành bãi hoặc Chủ bãi')
    return render(request, 'portals/gate.html')


def partner_portal(request):
    if not request.user.is_authenticated:
        return redirect('/login/?next=/partner/')
    if request.user.role != User.Role.PARTNER and not request.user.is_any_admin:
        return _deny(request, 'Chủ bãi đối tác')
    return render(request, 'portals/partner.html')


def enterprise_portal(request):
    if not request.user.is_authenticated:
        return redirect('/login/?next=/enterprise/')
    if request.user.role != User.Role.ENTERPRISE_ADMIN and not request.user.is_any_admin:
        return _deny(request, 'Quản trị Doanh nghiệp')
    return render(request, 'portals/enterprise.html')


def admin_portal(request):
    if not request.user.is_authenticated:
        return redirect('/login/?next=/admin-center/')
    if not request.user.is_any_admin:
        return _deny(request, 'Quản trị viên Hệ thống (Admin)')
    return render(request, 'portals/admin.html')
