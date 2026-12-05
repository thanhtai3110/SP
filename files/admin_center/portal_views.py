from django.shortcuts import redirect, render
from accounts.models import User
from lots.models import ParkingLot, Province


def home_page(request):
    lots = ParkingLot.objects.filter(status=ParkingLot.Status.APPROVED, province__is_active=True).select_related('province').order_by('province__name', 'name')
    return render(request, 'portals/home.html', {
        'provinces': Province.objects.filter(is_active=True).order_by('name'),
        'featured_lots': lots[:4],
    })


def driver_portal(request):
    return render(request, 'portals/driver.html', {'provinces': Province.objects.filter(is_active=True).order_by('name')})


def login_page(request):
    return render(request, 'portals/login.html')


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
