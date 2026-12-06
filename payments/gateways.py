import hashlib
import hmac
import urllib.parse
from django.conf import settings
from django.utils import timezone


def build_vnpay_payment_url(payment, return_url, client_ip='127.0.0.1'):
    """Tạo URL thanh toán VNPay chuẩn HMAC-SHA512."""
    if not settings.VNPAY_TMN_CODE or not settings.VNPAY_HASH_SECRET:
        return None
    now_str = timezone.localtime(timezone.now()).strftime('%Y%m%d%H%M%S')
    params = {
        'vnp_Version': '2.1.0',
        'vnp_Command': 'pay',
        'vnp_TmnCode': settings.VNPAY_TMN_CODE,
        'vnp_Amount': str(int(payment.booking.final_fee) * 100),
        'vnp_CurrCode': 'VND',
        'vnp_TxnRef': payment.payment_code,
        'vnp_OrderInfo': f"Thanh toan ve do xe {payment.booking.booking_code}",
        'vnp_OrderType': 'other',
        'vnp_Locale': 'vn',
        'vnp_ReturnUrl': return_url,
        'vnp_IpAddr': client_ip,
        'vnp_CreateDate': now_str,
    }
    sorted_items = sorted(params.items())
    query_str = '&'.join(f"{k}={urllib.parse.quote_plus(str(v))}" for k, v in sorted_items)
    secure_hash = hmac.new(
        settings.VNPAY_HASH_SECRET.encode('utf-8'),
        query_str.encode('utf-8'),
        hashlib.sha512,
    ).hexdigest()
    return f"{settings.VNPAY_URL}?{query_str}&vnp_SecureHash={secure_hash}"


def verify_vnpay_signature(query_params):
    """Kiểm tra chữ ký HMAC-SHA512 từ VNPay IPN."""
    if not settings.VNPAY_HASH_SECRET:
        return False
    params = {k: v for k, v in query_params.items() if k.startswith('vnp_') and k not in {'vnp_SecureHash', 'vnp_SecureHashType'}}
    received_hash = query_params.get('vnp_SecureHash', '')
    sorted_items = sorted(params.items())
    hash_data = '&'.join(f"{k}={urllib.parse.quote_plus(str(v))}" for k, v in sorted_items)
    expected = hmac.new(
        settings.VNPAY_HASH_SECRET.encode('utf-8'),
        hash_data.encode('utf-8'),
        hashlib.sha512,
    ).hexdigest()
    return hmac.compare_digest(expected.lower(), str(received_hash).lower())


def verify_momo_signature(data):
    """Kiểm tra chữ ký HMAC-SHA256 từ MoMo IPN."""
    if not settings.MOMO_SECRET_KEY:
        return False
    raw = (
        f"accessKey={settings.MOMO_ACCESS_KEY}"
        f"&amount={data.get('amount', '')}"
        f"&extraData={data.get('extraData', '')}"
        f"&message={data.get('message', '')}"
        f"&orderId={data.get('orderId', '')}"
        f"&orderInfo={data.get('orderInfo', '')}"
        f"&orderType={data.get('orderType', '')}"
        f"&partnerCode={data.get('partnerCode', '')}"
        f"&payType={data.get('payType', '')}"
        f"&requestId={data.get('requestId', '')}"
        f"&responseTime={data.get('responseTime', '')}"
        f"&resultCode={data.get('resultCode', '')}"
        f"&transId={data.get('transId', '')}"
    )
    expected = hmac.new(
        settings.MOMO_SECRET_KEY.encode('utf-8'),
        raw.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, str(data.get('signature', '')))


def build_vietqr_url(payment):
    """Tạo ảnh QR chuyển khoản VietQR theo chuẩn Napas 247."""
    if not settings.VIETQR_ACCOUNT_NO:
        return None
    amount = int(payment.booking.final_fee)
    add_info = urllib.parse.quote(f"SP {payment.booking.booking_code}")
    acc_name = urllib.parse.quote(settings.VIETQR_ACCOUNT_NAME)
    return (
        f"https://img.vietqr.io/image/{settings.VIETQR_BANK_ID}-{settings.VIETQR_ACCOUNT_NO}-compact2.png"
        f"?amount={amount}&addInfo={add_info}&accountName={acc_name}"
    )
