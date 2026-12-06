from decimal import Decimal
from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import User
from accounts.services import log_audit, send_notification
from bookings.models import Booking
from enterprise.models import ApprovalRequest, Department, Organization, OrgMember, OrgVehicle
from lots.models import ParkingLot


def _get_user_org(user):
    org = Organization.objects.filter(admin_user=user).first()
    if org:
        return org, True
    member = OrgMember.objects.filter(user=user, is_active=True).select_related('organization').first()
    if member:
        return member.organization, member.is_approver
    return None, False


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_enterprise_dashboard(request):
    org, is_admin_or_approver = _get_user_org(request.user)
    if not org:
        return Response({'detail': 'Tài khoản chưa thuộc doanh nghiệp nào hoặc đã bị gỡ quyền.'}, status=403)

    now = timezone.localtime(timezone.now())
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    if is_admin_or_approver or request.user.is_any_admin:
        vehicles = OrgVehicle.objects.filter(organization=org, is_active=True).select_related('department', 'assigned_driver')
        members = OrgMember.objects.filter(organization=org).select_related('user', 'department')
        bookings = Booking.objects.filter(organization=org, is_business_trip=True, created_at__gte=month_start)
        approvals = ApprovalRequest.objects.filter(organization=org).select_related('driver', 'org_vehicle', 'lot')
    else:
        # Tài xế chỉ xem xe và quyền lợi được giao
        vehicles = OrgVehicle.objects.filter(organization=org, assigned_driver=request.user, is_active=True).select_related('department', 'assigned_driver')
        members = OrgMember.objects.none()
        bookings = Booking.objects.filter(organization=org, user=request.user, is_business_trip=True, created_at__gte=month_start)
        approvals = ApprovalRequest.objects.filter(organization=org, driver=request.user).select_related('driver', 'org_vehicle', 'lot')

    vehicle_list = []
    for v in vehicles:
        spent = (
            Booking.objects.filter(
                organization=org, plate_number=v.plate_number, is_business_trip=True, created_at__gte=month_start
            )
            .exclude(status__in=[Booking.Status.CANCELLED, Booking.Status.EXPIRED])
            .aggregate(s=Sum('final_fee'))['s']
            or Decimal('0')
        )
        vehicle_list.append({
            'id': v.id,
            'plate_number': v.plate_number,
            'vehicle_type': v.vehicle_type,
            'department': v.department.name if v.department else '-',
            'driver_name': v.assigned_driver.full_name if v.assigned_driver else '-',
            'monthly_limit': int(v.monthly_limit),
            'month_spent': int(spent),
        })

    return Response({
        'organization': {
            'id': org.id,
            'name': org.name,
            'tax_code': org.tax_code,
            'default_monthly_limit_per_vehicle': int(org.default_monthly_limit_per_vehicle),
        },
        'is_admin_or_approver': is_admin_or_approver,
        'vehicles': vehicle_list,
        'members': [
            {
                'id': m.id,
                'user_id': m.user_id,
                'username': m.user.username,
                'full_name': m.user.full_name,
                'department': m.department.name if m.department else '-',
                'is_approver': m.is_approver,
                'is_active': m.is_active,
            }
            for m in members
        ],
        'approvals': [
            {
                'id': a.id,
                'driver_name': a.driver.full_name or a.driver.username,
                'plate_number': a.org_vehicle.plate_number,
                'lot_name': a.lot.name,
                'requested_amount': int(a.requested_amount),
                'current_month_spent': int(a.current_month_spent),
                'reason': a.reason,
                'status': a.status,
                'status_display': a.get_status_display(),
            }
            for a in approvals
        ],
        'statement_sessions': [
            {
                'booking_code': b.booking_code,
                'plate_number': b.plate_number,
                'driver_name': b.user.full_name if b.user else '-',
                'department': b.department.name if b.department else '-',
                'lot_name': b.lot.name,
                'final_fee': int(b.final_fee),
                'status': b.get_status_display(),
                'created_at': b.created_at.isoformat(),
            }
            for b in bookings.select_related('user', 'department', 'lot')[:50]
        ],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_enterprise_request_approval(request):
    org_vehicle = get_object_or_404(OrgVehicle, id=request.data.get('org_vehicle_id'), assigned_driver=request.user, is_active=True)
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    req = ApprovalRequest.objects.create(
        organization=org_vehicle.organization,
        driver=request.user,
        org_vehicle=org_vehicle,
        lot=lot,
        requested_amount=Decimal(str(request.data.get('requested_amount', 0))),
        current_month_spent=Decimal(str(request.data.get('current_month_spent', 0))),
        reason=request.data.get('reason', 'Công tác đột xuất vượt hạn mức tháng'),
    )
    send_notification(
        org_vehicle.organization.admin_user,
        f"Yêu cầu duyệt chi vượt hạn mức: {org_vehicle.plate_number}",
        f"{request.user.full_name} xin duyệt {int(req.requested_amount):,} đ tại {lot.name}.".replace(',', '.'),
        category='SYSTEM',
        link_url='/enterprise/',
    )
    return Response({'id': req.id, 'status': req.status}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_enterprise_review_approval(request, pk):
    req = get_object_or_404(ApprovalRequest, id=pk)
    org, is_approver = _get_user_org(request.user)
    if not org or org.id != req.organization_id or not is_approver:
        return Response({'detail': 'Không có quyền duyệt yêu cầu này.'}, status=403)
    decision = request.data.get('decision', 'APPROVED')
    req.status = ApprovalRequest.Status.APPROVED if decision == 'APPROVED' else ApprovalRequest.Status.REJECTED
    req.reviewed_by = request.user
    req.review_note = request.data.get('note', '')
    req.reviewed_at = timezone.now()
    req.save()
    send_notification(
        req.driver,
        f"Kết quả duyệt chi: {req.get_status_display()}",
        f"Yêu cầu cho xe {req.org_vehicle.plate_number} đã {req.get_status_display().lower()}.",
        category='SYSTEM',
    )
    return Response({'id': req.id, 'status': req.status})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_enterprise_remove_driver(request, member_id):
    member = get_object_or_404(OrgMember, id=member_id)
    org, is_approver = _get_user_org(request.user)
    if not org or org.id != member.organization_id or not is_approver:
        return Response({'detail': 'Không có quyền quản lý thành viên.'}, status=403)
    member.is_active = False
    member.removed_at = timezone.now()
    member.save()
    OrgVehicle.objects.filter(organization=org, assigned_driver=member.user).update(assigned_driver=None)
    log_audit(request.user, 'REMOVE_ORG_DRIVER', 'OrgMember', member.id, 'Thu hồi quyền sử dụng ngân sách, giữ lịch sử giao dịch')
    return Response({'detail': 'Đã thu hồi quyền sử dụng ngân sách cho lần đặt tiếp theo.'})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_enterprise_add_vehicle(request):
    org, is_approver = _get_user_org(request.user)
    if not org or not is_approver:
        return Response({'detail': 'Chỉ quản trị viên doanh nghiệp mới được thêm xe.'}, status=403)
    plate = request.data.get('plate_number', '').strip().upper()
    if not plate:
        return Response({'detail': 'Vui lòng nhập biển số xe.'}, status=400)
    driver_username = request.data.get('driver_username', '').strip()
    driver = User.objects.filter(username=driver_username).first() if driver_username else None
    dept = Department.objects.filter(organization=org).first()
    v = OrgVehicle.objects.create(
        organization=org,
        department=dept,
        assigned_driver=driver,
        plate_number=plate,
        vehicle_type=request.data.get('vehicle_type', 'CAR_4'),
        monthly_limit=Decimal(str(request.data.get('monthly_limit', org.default_monthly_limit_per_vehicle))),
    )
    return Response({'id': v.id, 'plate_number': v.plate_number}, status=201)
