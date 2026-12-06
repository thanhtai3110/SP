from datetime import timedelta
import uuid
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from accounts.services import send_notification
from bookings.models import Booking
from capacity.services import get_lot_capacity_snapshot
from lots.models import ParkingLot
from lots.services import estimate_parking_fee
from payments.models import PromoCode
from support.models import SupportTicket, TicketMessage


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_support_tickets(request):
    if request.method == 'GET':
        if request.user.is_any_admin:
            qs = SupportTicket.objects.all()
        else:
            qs = SupportTicket.objects.filter(user=request.user)
        qs = qs.select_related('booking', 'lot', 'assigned_to').prefetch_related('messages')
        return Response([
            {
                'id': t.id,
                'ticket_code': t.ticket_code,
                'subject': t.subject,
                'category': t.category,
                'booking_code': t.booking.booking_code if t.booking else None,
                'lot_name': t.lot.name if t.lot else None,
                'status': t.status,
                'status_display': t.get_status_display(),
                'assigned_to': t.assigned_to.full_name if t.assigned_to else 'Chưa phân công',
                'response_due_at': t.response_due_at.isoformat() if t.response_due_at else None,
                'resolution_summary': t.resolution_summary,
                'messages': [
                    {'sender': m.sender.full_name or m.sender.username, 'message': m.message, 'created_at': m.created_at.isoformat()}
                    for m in t.messages.all()
                ],
                'created_at': t.created_at.isoformat(),
            }
            for t in qs
        ])

    booking = None
    if request.data.get('booking_code'):
        booking = Booking.objects.filter(booking_code=request.data.get('booking_code')).first()
    ticket = SupportTicket.objects.create(
        ticket_code=f"TK{uuid.uuid4().hex[:6].upper()}",
        user=request.user,
        booking=booking,
        lot=booking.lot if booking else None,
        subject=request.data.get('subject', 'Yêu cầu hỗ trợ'),
        category=request.data.get('category', 'BILLING'),
        response_due_at=timezone.now() + timedelta(hours=4),
    )
    TicketMessage.objects.create(
        ticket=ticket,
        sender=request.user,
        message=request.data.get('message', ''),
    )
    return Response({'id': ticket.id, 'ticket_code': ticket.ticket_code}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def api_support_ticket_update(request, pk):
    ticket = get_object_or_404(SupportTicket, id=pk)
    if not (request.user.is_any_admin or ticket.user_id == request.user.id):
        return Response({'detail': 'Không có quyền cập nhật yêu cầu này.'}, status=403)
    if request.data.get('message'):
        TicketMessage.objects.create(ticket=ticket, sender=request.user, message=request.data['message'])
    if request.user.is_any_admin:
        if request.data.get('status'):
            ticket.status = request.data['status']
        if request.data.get('resolution_summary'):
            ticket.resolution_summary = request.data['resolution_summary']
        if not ticket.assigned_to:
            ticket.assigned_to = request.user
        ticket.save()
        send_notification(
            ticket.user,
            f"Cập nhật hỗ trợ {ticket.ticket_code}",
            f"Trạng thái: {ticket.get_status_display()}. {ticket.resolution_summary}",
            category='SUPPORT',
            link_url='/driver/',
        )
    return Response({'status': ticket.status})


@api_view(['POST'])
@permission_classes([AllowAny])
def api_ai_assistant(request):
    """Trợ lý AI hỗ trợ khách hàng Parkly: truy vấn dữ liệu bãi, vé, chính sách và tạo phiếu hỗ trợ."""
    msg = request.data.get('message', '').strip()
    if not msg:
        return Response({'detail': 'Vui lòng nhập nội dung câu hỏi.'}, status=400)

    q = msg.lower()
    now = timezone.now()
    start_at = now + timedelta(minutes=15)
    end_at = start_at + timedelta(hours=2)

    # 1. CSKH tự động trong AI: kiểm tra phiếu hỗ trợ, giải thích hóa đơn, khiếu nại, tạo phiếu
    if any(k in q for k in ['trạng thái hỗ trợ', 'phiếu hỗ trợ', 'tiến độ hỗ trợ', 'tk']):
        if not request.user.is_authenticated:
            return Response({
                'reply': 'Vui lòng đăng nhập để kiểm tra tiến độ các phiếu CSKH của bạn.',
                'actions': [{'label': 'Đăng nhập ngay', 'url': '/login/'}],
            })
        tickets = SupportTicket.objects.filter(user=request.user)[:5]
        if not tickets:
            return Response({
                'reply': 'Bạn chưa có phiếu hỗ trợ nào. Nếu gặp vấn đề về vé hoặc hóa đơn, bạn cứ nhắn trực tiếp tại đây, mình sẽ xử lý ngay!',
                'actions': [],
            })
        lines = [
            f"• **{t.ticket_code}**: {t.subject} — **{t.get_status_display()}**"
            + (f" (KQ: {t.resolution_summary})" if t.resolution_summary else "")
            for t in tickets
        ]
        return Response({'reply': "Tiến độ hỗ trợ của bạn:\n" + "\n".join(lines), 'actions': []})

    if any(k in q for k in ['khiếu nại', 'sai tiền', 'sai hóa đơn', 'tạo phiếu', 'gặp nhân viên', 'cskh', 'hỗ trợ trực tiếp']):
        if not request.user.is_authenticated:
            return Response({
                'reply': 'Để kiểm tra hóa đơn và xử lý CSKH gắn với tài khoản của bạn, vui lòng đăng nhập trước nhé.',
                'actions': [{'label': 'Đăng nhập ngay', 'url': '/login/'}],
            })
        latest_b = Booking.objects.filter(user=request.user).select_related('lot').first()
        invoice_note = ''
        if latest_b:
            invoice_note = (
                f"\n\n**Đối chiếu nhanh đơn gần nhất ({latest_b.booking_code} - {latest_b.lot.name})**:\n"
                f"• Phí ước tính: {int(latest_b.estimated_fee):,} đ | Giảm giá: -{int(latest_b.discount_amount):,} đ\n"
                f"• Phụ phí quá giờ: {int(latest_b.overstay_fee):,} đ | **Tổng cuối: {int(latest_b.final_fee):,} đ**"
            ).replace(',', '.')

        ticket = SupportTicket.objects.create(
            ticket_code=f"TK{uuid.uuid4().hex[:6].upper()}",
            user=request.user,
            booking=latest_b,
            lot=latest_b.lot if latest_b else None,
            subject=f"CSKH qua AI: {msg[:60]}",
            category='BILLING' if latest_b else 'GENERAL',
            status=SupportTicket.Status.IN_PROGRESS,
            response_due_at=now + timedelta(hours=2),
            resolution_summary='AI đã tiếp nhận, đối chiếu hóa đơn và chuyển Admin kiểm tra bổ sung nếu cần.',
        )
        TicketMessage.objects.create(ticket=ticket, sender=request.user, message=msg)
        return Response({
            'reply': f"Mình đã tiếp nhận yêu cầu CSKH mã **{ticket.ticket_code}** (trạng thái: *Đang xử lý*, hạn phản hồi 2 giờ).{invoice_note}",
            'actions': [{'label': 'Xem vé & hóa đơn', 'url': '/driver/'}],
        })

    # 2. Tra cứu vé của khách
    if any(k in q for k in ['vé của tôi', 'kiểm tra vé', 'mã vé', 'lượt gửi', 'pk']):
        if not request.user.is_authenticated:
            return Response({
                'reply': 'Bạn chưa đăng nhập nên mình chưa xem được vé của bạn. Hãy đăng nhập để kiểm tra vé điện tử nhé.',
                'actions': [{'label': 'Đăng nhập', 'url': '/login/'}],
            })
        bookings = Booking.objects.filter(user=request.user).select_related('lot')[:3]
        if not bookings:
            return Response({
                'reply': 'Bạn chưa có vé đặt chỗ nào. Bạn có thể tìm bãi và đặt chỗ ngay trên bản đồ!',
                'actions': [{'label': 'Tìm bãi ngay', 'url': '/driver/'}],
            })
        lines = [
            f"• **{b.booking_code}** ({b.plate_number}) tại {b.lot.name} — {b.get_status_display()} ({int(b.final_fee):,} đ)".replace(',', '.')
            for b in bookings
        ]
        return Response({
            'reply': "Đây là các vé gần nhất của bạn:\n" + "\n".join(lines),
            'actions': [{'label': 'Mở mục Vé của tôi', 'url': '/driver/'}],
        })

    # 3. Chính sách hủy / hoàn tiền / gia hạn / vé tháng
    if any(k in q for k in ['hủy', 'hoàn tiền', 'chính sách']):
        return Response({
            'reply': 'Chính sách hủy tiêu chuẩn của Parkly: **Miễn phí hủy (hoàn 100%)** trước giờ đến từ 60 phút trở lên; hủy muộn hơn hoàn 50%. Thời gian xử lý hoàn tiền dự kiến trong **24 giờ**.',
            'actions': [{'label': 'Xem vé của tôi', 'url': '/driver/'}],
        })
    if any(k in q for k in ['gia hạn', 'quá giờ', 'thêm giờ']):
        return Response({
            'reply': 'Bạn có thể vào mục **Vé của tôi** → bấm **Gia hạn +1h**. Hệ thống sẽ kiểm tra xung đột với đơn kế tiếp và báo rõ phí phát sinh trước khi bạn xác nhận.',
            'actions': [{'label': 'Mở Vé của tôi', 'url': '/driver/'}],
        })
    if any(k in q for k in ['vé tháng', 'doanh nghiệp', 'hạn mức']):
        return Response({
            'reply': 'Smart Parking hỗ trợ gói **Vé tháng** (bảo đảm 1 chỗ cố định hoặc vào khi còn chỗ) và **Tài khoản Doanh nghiệp** đặt hạn mức theo xe (VD: 1.000.000 đ/tháng) kèm quy trình duyệt chi khi vượt hạn mức.',
            'actions': [{'label': 'Tìm bãi & Gói tháng', 'url': '/driver/'}],
        })

    # 3b. Mã ưu đãi & Thanh toán
    if any(k in q for k in ['ưu đãi', 'khuyến mãi', 'giảm giá', 'promo', 'mã giảm', 'thanh toán', 'trả tiền']):
        promos = PromoCode.objects.filter(is_active=True, valid_to__gte=now)[:3]
        promo_txt = (
            '\n• Mã đang mở: ' + ', '.join([f"**{p.code}** ({p.description})" for p in promos])
            if promos
            else ''
        )
        return Response({
            'reply': 'Bạn có thể thanh toán **Trực tuyến**, **Tiền mặt tại bãi** hoặc qua **Ngân sách Doanh nghiệp**. Trước khi xác nhận đặt chỗ luôn hiển thị rõ phí ước tính, giảm giá và phụ phí quá giờ.' + promo_txt,
            'actions': [{'label': 'Đặt chỗ ngay', 'url': '/driver/'}],
        })

    # 3c. Hướng dẫn quét QR vào/ra bãi, mất vé, lưu vị trí xe
    if any(k in q for k in ['qr', 'vào bãi', 'ra bãi', 'mất vé', 'vị trí xe', 'tìm xe']):
        return Response({
            'reply': '• **Vào/ra bãi**: Mở mục **Vé của tôi** để lấy mã QR (hoặc đọc mã `PK...` / biển số) cho nhân viên cổng quét. Quét trùng lặp 2 lần sẽ không tạo 2 lượt hay thu tiền 2 lần.\n• **Lưu vị trí xe**: Trong lúc đang gửi, bấm **Lưu vị trí xe** để ghi chú tầng, khu, số ô.\n• **Mất vé**: Liên hệ nhân viên tại cổng để lập biên bản đối chiếu giấy tờ và xử lý ngoại lệ.',
            'actions': [{'label': 'Mở Vé của tôi', 'url': '/driver/'}],
        })

    # 3d. Danh sách chờ (Waitlist) khi bãi đầy
    if any(k in q for k in ['hết chỗ', 'đầy', 'danh sách chờ', 'waitlist']):
        return Response({
            'reply': 'Khi bãi đã hết chỗ trong khung giờ bạn chọn, hãy bấm **Vào DS chờ** trong hộp thoại đặt chỗ. Khi có người hủy vé, hệ thống sẽ gửi **lời mời giữ chỗ trong 15 phút** qua thông báo để bạn xác nhận.',
            'actions': [{'label': 'Tìm bãi trên bản đồ', 'url': '/driver/'}],
        })

    # 3e. Đóng bãi đột xuất & Đổi bãi
    if any(k in q for k in ['đóng bãi', 'đột xuất', 'chuyển bãi', 'đổi bãi']):
        return Response({
            'reply': 'Nếu bãi gặp sự cố phải đóng đột xuất, Smart Parking sẽ gửi thông báo ngay cho bạn kèm phương án **chuyển sang bãi lân cận** (bạn có quyền xác nhận nếu đổi địa điểm/tăng phí) hoặc **hoàn tiền 100%**.',
            'actions': [{'label': 'Kiểm tra vé của tôi', 'url': '/driver/'}],
        })

    # 3f. Hướng dẫn vai trò (Nhân viên, Chủ bãi, Doanh nghiệp, Admin)
    if any(k in q for k in ['vai trò', 'nhân viên', 'chủ bãi', 'admin', 'cổng']):
        return Response({
            'reply': 'Smart Parking có 4 cổng dùng chung dữ liệu:\n• **Tài xế**: Tìm bãi trên bản đồ, đặt chỗ, nhận QR.\n• **Nhân viên cổng**: Xác nhận xe vào/ra, vãng lai, sơ đồ ô đỗ, kết ca.\n• **Chủ bãi**: Quản lý chuỗi bãi, biểu giá, đóng đột xuất & đối soát.\n• **Doanh nghiệp & Admin**: Hạn mức đội xe, duyệt bãi, điều tra giao dịch.',
            'actions': [{'label': 'Đăng nhập / Đổi vai trò', 'url': '/login/'}],
        })

    # 3g. Đánh giá & Hóa đơn
    if any(k in q for k in ['đánh giá', 'review', 'hóa đơn', 'biên nhận']):
        return Response({
            'reply': 'Chỉ khách hàng đã **hoàn thành lượt gửi xe** mới có quyền gửi đánh giá bãi, và chủ bãi có thể phản hồi trực tiếp. Hóa đơn chi tiết (phí gốc, giảm giá, phụ phí quá giờ, khoản hoàn) được lưu trong mục **Vé của tôi**.',
            'actions': [{'label': 'Xem lịch sử vé', 'url': '/driver/'}],
        })

    # 4. Tìm bãi thông minh theo từ khóa tỉnh thành / điểm đến / tiện ích
    qs = ParkingLot.objects.filter(status=ParkingLot.Status.APPROVED).select_related('province')
    if any(k in q for k in ['hà nội', 'hn', 'bạch mai', 'nội bài', 'vincom bà triệu', 'royal']):
        qs = qs.filter(province__code='HN')
    elif any(k in q for k in ['đà nẵng', 'dn', 'cầu rồng']):
        qs = qs.filter(province__code='DN')
    elif any(k in q for k in ['cần thơ', 'ct', 'ninh kiều']):
        qs = qs.filter(province__code='CT')
    elif any(k in q for k in ['hải phòng', 'hp', 'cát bi']):
        qs = qs.filter(province__code='HP')
    elif any(k in q for k in ['nha trang', 'khánh hòa', 'kh']):
        qs = qs.filter(province__code='KH')
    elif any(k in q for k in ['vũng tàu', 'vt', 'bãi sau']):
        qs = qs.filter(province__code='VT')
    elif any(k in q for k in ['bình dương', 'bd', 'thuận an']):
        qs = qs.filter(province__code='BD')
    elif any(k in q for k in ['hcm', 'sài gòn', 'chợ rẫy', 'tân sơn nhất', 'bến thành', 'landmark', 'từ dũ', 'tân phú']):
        qs = qs.filter(province__code='HCM')

    lots = list(qs)
    if any(k in q for k in ['sạc', 'xe điện', 'ev']):
        lots = [l for l in lots if 'ev_charging' in (l.amenities or [])]
    if any(k in q for k in ['qua đêm', 'đêm']):
        lots = [l for l in lots if 'overnight' in (l.amenities or [])]
    if any(k in q for k in ['mái che', 'che']):
        lots = [l for l in lots if 'covered' in (l.amenities or [])]

    # Lọc theo từ khóa địa danh cụ thể nếu có
    keywords = [w for w in ['chợ rẫy', 'tân sơn nhất', 'nội bài', 'bạch mai', 'bến thành', 'landmark', 'từ dũ', 'cầu rồng', 'vincom', 'royal', 'aeon', 'bệnh viện', 'sân bay', 'đại học'] if w in q]
    if keywords:
        matched = [l for l in lots if any(kw in f"{l.name} {l.address} {' '.join(l.landmark_tags)}".lower() for kw in keywords)]
        if matched:
            lots = matched

    # Tính giá & chỗ trống cho top 3 bãi
    scored = []
    for l in lots:
        snap = get_lot_capacity_snapshot(l, 'CAR_4', start_at, end_at)
        fee, _, _ = estimate_parking_fee(l, 'CAR_4', start_at, end_at)
        scored.append((int(fee), -snap['available_for_prebook'], l, snap['available_for_prebook']))

    if any(k in q for k in ['rẻ', 'tiết kiệm']):
        scored.sort(key=lambda x: x[0])
    else:
        scored.sort(key=lambda x: (x[3] == 0, x[0]))

    top = scored[:3]
    if top:
        lines = [
            f"• **{l.name}** ({l.province.name}) — {fee:,} đ/2h • Còn **{avail}** chỗ".replace(',', '.')
            for fee, _, l, avail in top
        ]
        return Response({
            'reply': "Mình gợi ý các bãi phù hợp nhất ngay lúc này:\n" + "\n".join(lines),
            'actions': [{'label': 'Xem trên bản đồ & Đặt chỗ', 'url': '/driver/'}],
        })

    return Response({
        'reply': 'Xin chào! Mình là **Trợ lý AI Smart Parking**. Bạn có thể hỏi mình:\n• *"Tìm bãi có sạc EV ở TP.HCM"*\n• *"Tìm bãi gần sân bay Tân Sơn Nhất"*\n• *"Chính sách hủy và hoàn tiền"*\n• *"Kiểm tra vé của tôi"*\n• *"Tạo phiếu hỗ trợ CSKH"*',
        'actions': [{'label': 'Mở bản đồ tìm bãi', 'url': '/driver/'}],
    })
