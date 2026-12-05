from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.services import log_audit, user_can_operate_lot
from bookings.models import Booking
from devices.models import Device, DeviceEvent, DiscrepancyAlert
from lots.models import ParkingLot


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def api_devices_list(request):
    lot_id = request.GET.get('lot_id')
    qs = Device.objects.select_related('lot', 'linked_spot')
    if lot_id:
        qs = qs.filter(lot_id=lot_id)
    alerts = DiscrepancyAlert.objects.select_related('lot', 'device', 'booking').order_by('-created_at')[:30]
    if lot_id:
        alerts = alerts.filter(lot_id=lot_id)

    return Response({
        'devices': [
            {
                'id': d.id,
                'device_code': d.device_code,
                'name': d.name,
                'lot_id': d.lot_id,
                'lot_name': d.lot.name,
                'device_type': d.device_type,
                'device_type_display': d.get_device_type_display(),
                'status': d.status,
                'linked_spot': d.linked_spot.spot_code if d.linked_spot else None,
                'last_sync_at': d.last_sync_at.isoformat(),
            }
            for d in qs
        ],
        'alerts': [
            {
                'id': a.id,
                'lot_name': a.lot.name,
                'device_code': a.device.device_code if a.device else '-',
                'booking_code': a.booking.booking_code if a.booking else '-',
                'alert_type': a.alert_type,
                'message': a.message,
                'status': a.status,
                'status_display': a.get_status_display(),
                'resolution_reason': a.resolution_reason,
                'created_at': a.created_at.isoformat(),
            }
            for a in alerts
        ],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_device_simulate(request):
    """Trình mô phỏng thiết bị: LPR đọc biển số vào/ra, cảm biến mất kết nối hoặc đọc sai biển số."""
    device = get_object_or_404(Device, id=request.data.get('device_id'))
    lot = device.lot
    if not user_can_operate_lot(request.user, lot):
        return Response({'detail': 'Không có quyền mô phỏng thiết bị bãi này.'}, status=403)

    event_type = request.data.get('event_type', 'LPR_ENTRY')
    detected_plate = request.data.get('detected_plate', '').strip().upper()
    booking_code = request.data.get('booking_code', '').strip()
    booking = Booking.objects.filter(lot=lot, booking_code=booking_code).first() if booking_code else None

    if event_type == 'OFFLINE':
        device.status = Device.Status.OFFLINE
        device.save()
        alert = DiscrepancyAlert.objects.create(
            lot=lot,
            device=device,
            alert_type='DEVICE_OFFLINE',
            message=f"Thiết bị {device.name} ({device.device_code}) mất kết nối.",
        )
        DeviceEvent.objects.create(device=device, lot=lot, event_type='OFFLINE', payload=request.data)
        return Response({'device_status': device.status, 'alert_id': alert.id})

    device.status = Device.Status.ONLINE
    device.save()
    ev = DeviceEvent.objects.create(
        device=device, lot=lot, event_type=event_type, detected_plate=detected_plate, payload=request.data
    )

    alert = None
    if booking and detected_plate and booking.plate_number != detected_plate:
        alert = DiscrepancyAlert.objects.create(
            lot=lot,
            device=device,
            booking=booking,
            alert_type='PLATE_MISMATCH',
            message=f"Camera đọc biển {detected_plate} khác với vé {booking.booking_code} ({booking.plate_number}).",
        )
    elif event_type == 'SENSOR_OCCUPIED' and device.linked_spot and device.linked_spot.status == 'AVAILABLE':
        alert = DiscrepancyAlert.objects.create(
            lot=lot,
            device=device,
            alert_type='SENSOR_MISMATCH',
            message=f"Cảm biến ô {device.linked_spot.spot_code} báo có xe nhưng hệ thống vé đang báo trống.",
        )

    return Response({'event_id': ev.id, 'alert_created': alert.id if alert else None})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_resolve_discrepancy(request, pk):
    alert = get_object_or_404(DiscrepancyAlert, id=pk)
    if not user_can_operate_lot(request.user, alert.lot):
        return Response({'detail': 'Không có quyền xử lý cảnh báo này.'}, status=403)
    reason = request.data.get('reason', '').strip()
    if not reason:
        return Response({'detail': 'Vui lòng nhập lý do xác nhận hoặc sửa.'}, status=400)
    action = request.data.get('action', 'CONFIRMED')  # CONFIRMED or CORRECTED
    alert.status = DiscrepancyAlert.Status.CORRECTED if action == 'CORRECTED' else DiscrepancyAlert.Status.CONFIRMED
    alert.resolution_reason = reason
    alert.resolved_by = request.user
    alert.resolved_at = timezone.now()
    alert.save()
    log_audit(request.user, f'RESOLVE_DISCREPANCY_{action}', 'DiscrepancyAlert', alert.id, reason)
    return Response({'status': alert.status})
