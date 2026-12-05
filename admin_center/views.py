from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.models import User
from accounts.services import log_audit, mask_phone, send_notification, user_can_access_province
from admin_center.models import AuditLog, PlatformConfig
from bookings.models import Booking
from lots.models import LotReview, ParkingLot
from payments.models import PaymentTransaction, RefundRequest, WebhookEvent
from sessions_ops.models import GateScanLog, IncidentLog


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_admin_overview(request):
    if not request.user.is_any_admin:
        return Response({'detail': 'Chỉ dành cho quản trị viên.'}, status=403)

    lots = ParkingLot.objects.select_related('province', 'owner')
    if request.user.scoped_provinces and request.user.role != User.Role.ADMIN_SYS and not request.user.is_superuser:
        lots = lots.filter(province__code__in=request.user.scoped_provinces)

    active_lots = lots.filter(status=ParkingLot.Status.APPROVED)
    closed_lots = lots.filter(status__in=[ParkingLot.Status.CLOSED_TEMP, ParkingLot.Status.SUSPENDED])
    pending_lots = lots.filter(status__in=[ParkingLot.Status.PENDING_REVIEW, ParkingLot.Status.NEEDS_INFO])
    affected_bookings = Booking.objects.filter(lot__in=lots, status=Booking.Status.AWAITING_CLOSURE_CONFIRM)
    open_incidents = IncidentLog.objects.filter(lot__in=lots, status=IncidentLog.Status.OPEN)

    return Response({
        'kpis': {
            'active_lots': active_lots.count(),
            'closed_lots': closed_lots.count(),
            'pending_lots': pending_lots.count(),
            'affected_bookings': affected_bookings.count(),
            'open_incidents': open_incidents.count(),
        },
        'lots': [
            {
                'id': l.id,
                'name': l.name,
                'province_code': l.province.code,
                'province_name': l.province.name,
                'owner_name': l.owner.full_name or l.owner.username,
                'address': l.address,
                'entry_lat': l.entry_lat,
                'entry_lng': l.entry_lng,
                'status': l.status,
                'status_display': l.get_status_display(),
                'review_notes': l.review_notes,
            }
            for l in lots
        ],
        'open_incidents': [
            {
                'id': i.id,
                'lot_name': i.lot.name,
                'incident_type': i.get_incident_type_display(),
                'description': i.description,
                'created_at': i.created_at.isoformat(),
            }
            for i in open_incidents.select_related('lot')[:20]
        ],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_admin_review_lot(request, pk):
    if not request.user.is_any_admin:
        return Response({'detail': 'Không có quyền duyệt bãi.'}, status=403)
    lot = get_object_or_404(ParkingLot, id=pk)
    if not user_can_access_province(request.user, lot.province.code):
        return Response({'detail': 'Ngoài phạm vi tỉnh thành được phân công.'}, status=403)

    decision = request.data.get('status', ParkingLot.Status.APPROVED)
    reason = request.data.get('reason', '').strip()
    if decision not in ParkingLot.Status.values:
        return Response({'detail': 'Trạng thái bãi không hợp lệ.'}, status=400)
    lot.status = decision
    lot.review_notes = reason
    if decision == ParkingLot.Status.APPROVED:
        lot.is_accepting_bookings = True
    lot.save()

    send_notification(
        lot.owner,
        f"Kết quả xét duyệt bãi: {lot.name}",
        f"Trạng thái mới: {lot.get_status_display()}. Ghi chú: {reason}",
        category='SYSTEM',
        link_url='/partner/',
    )
    log_audit(request.user, f'ADMIN_LOT_{decision}', 'ParkingLot', lot.id, reason)
    return Response({'id': lot.id, 'status': lot.status, 'status_display': lot.get_status_display()})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_admin_investigate(request):
    """Điều tra giao dịch: tìm theo mã vé, mã thanh toán, bãi hoặc biển số -> hiển thị dòng thời gian đầy đủ."""
    if not request.user.is_any_admin:
        return Response({'detail': 'Không có quyền điều tra giao dịch.'}, status=403)

    q = request.GET.get('q', '').strip()
    if not q:
        return Response({'results': []})

    bookings = Booking.objects.filter(
        Q(booking_code__iexact=q)
        | Q(plate_number__iexact=q)
        | Q(payments__payment_code__iexact=q)
        | Q(lot__name__icontains=q)
    ).distinct().select_related('lot', 'user', 'pricing_version')[:10]

    results = []
    for b in bookings:
        timeline = [
            {'time': b.created_at.isoformat(), 'event': 'Đặt chỗ', 'detail': f"Tạo vé {b.booking_code} ({b.get_booking_type_display()}) - Phí dự kiến {int(b.estimated_fee):,} đ".replace(',', '.')},
        ]
        for p in b.payments.all():
            timeline.append({
                'time': p.created_at.isoformat(),
                'event': 'Thanh toán',
                'detail': f"{p.payment_code} ({p.get_method_display()}) - {p.get_status_display()} - Đã trả {int(p.paid_amount):,} đ".replace(',', '.'),
            })
            for w in p.webhook_events.all():
                timeline.append({
                    'time': w.received_at.isoformat(),
                    'event': 'Webhook cổng TT',
                    'detail': f"{w.event_type} ({w.event_id})" + (" [LẶP]" if w.is_duplicate else ""),
                })
        for scan in GateScanLog.objects.filter(booking=b).order_by('created_at'):
            timeline.append({
                'time': scan.created_at.isoformat(),
                'event': f"Quét cổng ({scan.get_action_display()})",
                'detail': scan.result_message + (" [QUÉT LẶP]" if scan.is_duplicate else ""),
            })
        for inc in IncidentLog.objects.filter(booking=b).order_by('created_at'):
            timeline.append({
                'time': inc.created_at.isoformat(),
                'event': f"Sự cố / Điều chỉnh ({inc.get_incident_type_display()})",
                'detail': inc.description,
            })
        for r in b.refund_requests.all():
            timeline.append({
                'time': r.created_at.isoformat(),
                'event': 'Hoàn tiền',
                'detail': f"{int(r.amount):,} đ - {r.get_status_display()} ({r.reason})".replace(',', '.'),
            })

        timeline.sort(key=lambda x: x['time'])
        results.append({
            'booking_code': b.booking_code,
            'plate_number': b.plate_number,
            'customer_name': b.user.full_name if b.user else 'Khách vãng lai',
            'customer_phone': mask_phone(b.user.phone, request.user) if b.user else '',
            'lot_name': b.lot.name,
            'status': b.get_status_display(),
            'final_fee': int(b.final_fee),
            'timeline': timeline,
        })
    return Response({'results': results})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_admin_moderate_review(request, pk):
    if not request.user.is_any_admin:
        return Response({'detail': 'Không có quyền kiểm duyệt.'}, status=403)
    review = get_object_or_404(LotReview, id=pk)
    review.moderation_status = request.data.get('status', LotReview.ModerationStatus.HIDDEN)
    review.moderation_reason = request.data.get('reason', 'Vi phạm quy chuẩn cộng đồng')
    review.moderated_by = request.user
    review.save()
    log_audit(request.user, 'MODERATE_REVIEW', 'LotReview', review.id, review.moderation_reason)
    return Response({'status': review.moderation_status})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_admin_config(request):
    if not request.user.is_any_admin:
        return Response({'detail': 'Không có quyền cấu hình nền tảng.'}, status=403)
    if request.method == 'GET':
        cfg = PlatformConfig.objects.first()
        if not cfg:
            return Response({'platform_fee_rate': 0.10, 'default_grace_hold_minutes': 15, 'general_policy': 'Mặc định'})
        return Response({
            'platform_fee_rate': float(cfg.platform_fee_rate),
            'default_grace_hold_minutes': cfg.default_grace_hold_minutes,
            'general_policy': cfg.general_policy,
            'effective_from': cfg.effective_from.isoformat(),
            'updated_by': cfg.updated_by.username if cfg.updated_by else None,
        })

    cfg = PlatformConfig.objects.create(
        platform_fee_rate=request.data.get('platform_fee_rate', 0.10),
        default_grace_hold_minutes=int(request.data.get('default_grace_hold_minutes', 15)),
        general_policy=request.data.get('general_policy', ''),
        effective_from=timezone.now(),
        updated_by=request.user,
    )
    log_audit(request.user, 'UPDATE_PLATFORM_CONFIG', 'PlatformConfig', cfg.id, 'Cập nhật cấu hình nền tảng')
    return Response({'id': cfg.id}, status=201)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_admin_audit_logs(request):
    if not request.user.is_any_admin:
        return Response({'detail': 'Không có quyền xem nhật ký kiểm toán.'}, status=403)
    logs = AuditLog.objects.select_related('actor')[:50]
    return Response([
        {
            'id': l.id,
            'actor': l.actor.username if l.actor else 'Hệ thống',
            'action': l.action,
            'target_model': l.target_model,
            'target_id': l.target_id,
            'reason': l.reason,
            'created_at': l.created_at.isoformat(),
        }
        for l in logs
    ])


def _is_sys_admin(user):
    return user.is_authenticated and (user.role == User.Role.ADMIN_SYS or user.is_superuser)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_admin_users(request):
    if not _is_sys_admin(request.user):
        return Response({'detail': 'Chỉ Admin toàn hệ thống mới có quyền quản lý tài khoản.'}, status=403)

    if request.method == 'GET':
        users = User.objects.all().order_by('-date_joined')
        return Response([
            {
                'id': u.id,
                'username': u.username,
                'full_name': u.full_name,
                'email': u.email,
                'phone': u.phone,
                'role': u.role,
                'role_display': u.get_role_display(),
                'scoped_provinces': u.scoped_provinces,
                'is_active': u.is_active,
            }
            for u in users
        ])

    username = request.data.get('username', '').strip()
    password = request.data.get('password', '').strip() or 'parkly123'
    if not username:
        return Response({'detail': 'Vui lòng nhập tên đăng nhập.'}, status=400)
    if User.objects.filter(username=username).exists():
        return Response({'detail': 'Tên đăng nhập đã tồn tại.'}, status=400)

    role = request.data.get('role', User.Role.DRIVER)
    u = User.objects.create_user(
        username=username,
        password=password,
        full_name=request.data.get('full_name', username),
        phone=request.data.get('phone', ''),
        email=request.data.get('email', ''),
        role=role,
        scoped_provinces=request.data.get('scoped_provinces', []),
    )
    if role == User.Role.ADMIN_SYS:
        u.is_staff = True
        u.is_superuser = True
        u.save(update_fields=['is_staff', 'is_superuser'])
    log_audit(request.user, 'ADMIN_CREATE_USER', 'User', u.id, f'Tạo tài khoản {u.username} ({role})')
    return Response({'id': u.id, 'username': u.username}, status=201)


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def api_admin_user_detail(request, pk):
    if not _is_sys_admin(request.user):
        return Response({'detail': 'Chỉ Admin toàn hệ thống mới có quyền quản lý tài khoản.'}, status=403)

    target = get_object_or_404(User, id=pk)
    if request.method == 'DELETE':
        if target.id == request.user.id:
            return Response({'detail': 'Không thể tự xóa tài khoản đang đăng nhập.'}, status=400)
        uname = target.username
        target.delete()
        log_audit(request.user, 'ADMIN_DELETE_USER', 'User', pk, f'Xóa tài khoản {uname}')
        return Response({'detail': f'Đã xóa tài khoản {uname}.'})

    if 'role' in request.data:
        new_role = request.data['role']
        if target.id == request.user.id and new_role != User.Role.ADMIN_SYS:
            return Response({'detail': 'Không thể tự hạ quyền tài khoản đang đăng nhập.'}, status=400)
        target.role = new_role
        target.is_staff = new_role == User.Role.ADMIN_SYS
        target.is_superuser = new_role == User.Role.ADMIN_SYS
    if 'is_active' in request.data:
        if target.id == request.user.id and not request.data['is_active']:
            return Response({'detail': 'Không thể tự khóa tài khoản đang đăng nhập.'}, status=400)
        target.is_active = bool(request.data['is_active'])
    if 'scoped_provinces' in request.data:
        target.scoped_provinces = request.data['scoped_provinces']
    if 'full_name' in request.data:
        target.full_name = request.data['full_name']
    if request.data.get('new_password'):
        target.set_password(request.data['new_password'])
    target.save()
    log_audit(request.user, 'ADMIN_UPDATE_USER', 'User', target.id, f'Cập nhật tài khoản {target.username}')
    return Response({'detail': f'Đã cập nhật tài khoản {target.username}.'})
