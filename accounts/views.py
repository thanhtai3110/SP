from django.contrib.auth import authenticate, login, logout
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from accounts.models import FavoriteLot, Notification, User, Vehicle
from lots.models import ParkingLot


@api_view(['POST'])
@permission_classes([AllowAny])
def api_login(request):
    username = request.data.get('username', '').strip()
    password = request.data.get('password', '')
    user = authenticate(request, username=username, password=password)
    if not user:
        return Response({'detail': 'Tên đăng nhập hoặc mật khẩu không đúng.'}, status=status.HTTP_401_UNAUTHORIZED)
    login(request, user)
    return Response({
        'id': user.id,
        'username': user.username,
        'full_name': user.full_name,
        'role': user.role,
        'role_display': user.get_role_display(),
    })


@api_view(['POST'])
@permission_classes([AllowAny])
def api_register(request):
    username = request.data.get('username', '').strip()
    password = request.data.get('password', '')
    full_name = request.data.get('full_name', '').strip()
    phone = request.data.get('phone', '').strip()
    email = request.data.get('email', '').strip()
    if not username or not password:
        return Response({'detail': 'Vui lòng nhập tên đăng nhập và mật khẩu.'}, status=400)
    if User.objects.filter(username=username).exists():
        return Response({'detail': 'Tên đăng nhập đã tồn tại.'}, status=400)
    user = User.objects.create_user(
        username=username,
        password=password,
        full_name=full_name or username,
        phone=phone,
        email=email,
        role=User.Role.DRIVER,
    )
    login(request, user)
    return Response({'id': user.id, 'username': user.username, 'role': user.role}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_logout(request):
    logout(request)
    return Response({'detail': 'Đã đăng xuất.'})


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def api_me(request):
    user = request.user
    if request.method == 'PATCH':
        user.full_name = request.data.get('full_name', user.full_name)
        user.phone = request.data.get('phone', user.phone)
        user.email = request.data.get('email', user.email)
        if 'notify_in_app' in request.data:
            user.notify_in_app = bool(request.data['notify_in_app'])
        if 'notify_email' in request.data:
            user.notify_email = bool(request.data['notify_email'])
        user.save()
    return Response({
        'id': user.id,
        'username': user.username,
        'full_name': user.full_name,
        'phone': user.phone,
        'email': user.email,
        'role': user.role,
        'role_display': user.get_role_display(),
        'scoped_provinces': user.scoped_provinces,
        'notify_in_app': user.notify_in_app,
        'notify_email': user.notify_email,
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_vehicles(request):
    if request.method == 'GET':
        qs = Vehicle.objects.filter(owner=request.user)
        return Response([
            {
                'id': v.id,
                'plate_number': v.plate_number,
                'vehicle_type': v.vehicle_type,
                'vehicle_type_display': v.get_vehicle_type_display(),
                'brand_model': v.brand_model,
                'height_cm': v.height_cm,
                'is_ev': v.is_ev,
                'charger_type': v.charger_type,
                'is_default': v.is_default,
            }
            for v in qs
        ])

    plate = request.data.get('plate_number', '').strip().upper()
    if not plate:
        return Response({'detail': 'Vui lòng nhập biển số xe.'}, status=400)
    is_default = bool(request.data.get('is_default', False))
    if is_default:
        Vehicle.objects.filter(owner=request.user).update(is_default=False)
    v = Vehicle.objects.create(
        owner=request.user,
        plate_number=plate,
        vehicle_type=request.data.get('vehicle_type', Vehicle.VehicleType.CAR_4),
        brand_model=request.data.get('brand_model', ''),
        height_cm=int(request.data.get('height_cm', 155)),
        is_ev=bool(request.data.get('is_ev', False)),
        charger_type=request.data.get('charger_type', ''),
        is_default=is_default,
    )
    return Response({'id': v.id, 'plate_number': v.plate_number}, status=201)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated])
def api_vehicle_detail(request, pk):
    v = get_object_or_404(Vehicle, id=pk, owner=request.user)
    v.delete()
    return Response({'detail': 'Đã xóa phương tiện.'})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_favorites(request):
    if request.method == 'GET':
        favs = FavoriteLot.objects.filter(user=request.user).select_related('lot', 'lot__province')
        return Response([
            {
                'id': f.id,
                'lot_id': f.lot_id,
                'lot_name': f.lot.name,
                'address': f.lot.address,
                'province': f.lot.province.name,
            }
            for f in favs
        ])
    lot = get_object_or_404(ParkingLot, id=request.data.get('lot_id'))
    fav, created = FavoriteLot.objects.get_or_create(user=request.user, lot=lot)
    if not created:
        fav.delete()
        return Response({'favorited': False})
    return Response({'favorited': True}, status=201)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_notifications(request):
    if request.method == 'POST':
        notif_id = request.data.get('id')
        if notif_id:
            Notification.objects.filter(id=notif_id, user=request.user).update(is_read=True)
        else:
            Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
        return Response({'detail': 'Đã đánh dấu đã đọc.'})
    qs = Notification.objects.filter(user=request.user)[:30]
    return Response([
        {
            'id': n.id,
            'title': n.title,
            'message': n.message,
            'category': n.category,
            'is_read': n.is_read,
            'email_sent': n.email_sent,
            'link_url': n.link_url,
            'created_at': n.created_at.isoformat(),
        }
        for n in qs
    ])
