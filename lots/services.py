import math
from decimal import Decimal
from django.utils import timezone
from lots.models import PricingVersion


def haversine_km(lat1, lng1, lat2, lng2):
    """Khoảng cách đường chim bay (km) giữa hai tọa độ."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 2)


def normalize_vehicle_group(vehicle_type):
    return 'MOTORBIKE' if vehicle_type == 'MOTORBIKE' else 'CAR'


def get_active_pricing(lot, vehicle_type, at_time=None):
    at_time = at_time or timezone.now()
    pv = (
        PricingVersion.objects.filter(
            lot=lot,
            vehicle_type=vehicle_type,
            is_active=True,
            effective_from__lte=at_time,
        )
        .order_by('-version_number', '-created_at')
        .first()
    )
    if not pv and vehicle_type != 'MOTORBIKE':
        pv = (
            PricingVersion.objects.filter(
                lot=lot,
                vehicle_type='CAR_4',
                is_active=True,
                effective_from__lte=at_time,
            )
            .order_by('-version_number', '-created_at')
            .first()
        )
    return pv


def estimate_parking_fee(lot, vehicle_type, start_at, end_at, booking_type='PREBOOK', pricing_version=None):
    pv = pricing_version or get_active_pricing(lot, vehicle_type, start_at)
    if not pv:
        # Fallback mặc định nếu chưa cấu hình biểu giá riêng
        first_hr = Decimal('10000') if vehicle_type == 'MOTORBIKE' else Decimal('25000')
        next_hr = Decimal('5000') if vehicle_type == 'MOTORBIKE' else Decimal('15000')
        overnight = Decimal('40000') if vehicle_type == 'MOTORBIKE' else Decimal('120000')
        weekend_mult = Decimal('1.00')
        monthly_fee = Decimal('200000') if vehicle_type == 'MOTORBIKE' else Decimal('1500000')
        overstay_hr = Decimal('10000') if vehicle_type == 'MOTORBIKE' else Decimal('25000')
    else:
        first_hr = pv.first_hour_fee
        next_hr = pv.next_hour_fee
        overnight = pv.overnight_fee
        weekend_mult = pv.weekend_multiplier
        monthly_fee = pv.monthly_fee
        overstay_hr = pv.overstay_fee_per_hour

    duration_seconds = max(0, (end_at - start_at).total_seconds())
    hours = max(1, math.ceil(duration_seconds / 3600))

    if booking_type == 'MONTHLY':
        fee = monthly_fee
        breakdown = {'mode': 'Vé tháng', 'hours': hours, 'base_fee': int(fee)}
    elif booking_type == 'OVERNIGHT':
        nights = max(1, math.ceil(hours / 12))
        fee = overnight * nights
        breakdown = {'mode': 'Gửi qua đêm', 'nights': nights, 'overnight_fee': int(overnight), 'base_fee': int(fee)}
    else:
        fee = first_hr + max(0, hours - 1) * next_hr
        breakdown = {
            'mode': 'Theo giờ',
            'hours': hours,
            'first_hour_fee': int(first_hr),
            'next_hour_fee': int(next_hr),
            'base_fee': int(fee),
        }

    is_weekend = start_at.weekday() >= 5
    if is_weekend and weekend_mult != Decimal('1.00') and booking_type != 'MONTHLY':
        fee = (fee * weekend_mult).quantize(Decimal('1'))
        breakdown['weekend_multiplier'] = float(weekend_mult)

    breakdown['total_estimated'] = int(fee)
    breakdown['overstay_fee_per_hour'] = int(overstay_hr)
    breakdown['pricing_version'] = pv.version_number if pv else 0
    return fee, pv, breakdown


def attach_smart_recommendations(lot_cards, preference=''):
    if not lot_cards:
        return lot_cards

    cheapest = min(lot_cards, key=lambda x: x['estimated_fee'])
    least_walk = min(lot_cards, key=lambda x: x['walk_distance_m'])
    overnight_candidates = [x for x in lot_cards if 'overnight' in x.get('amenities', [])]

    for item in lot_cards:
        reasons = []
        if item['id'] == cheapest['id']:
            reasons.append(f"Tiết kiệm nhất ({item['estimated_fee']:,} đ/lượt)".replace(',', '.'))
        if item['id'] == least_walk['id']:
            reasons.append(f"Đi bộ ít nhất (~{item['walk_distance_m']}m tới điểm đến)")
        if overnight_candidates and item['id'] == overnight_candidates[0]['id']:
            reasons.append("Phù hợp gửi qua đêm, có bảo vệ")
        if preference == 'CHEAPEST' and item['id'] == cheapest['id']:
            item['is_recommended'] = True
        elif preference == 'LEAST_WALKING' and item['id'] == least_walk['id']:
            item['is_recommended'] = True
        elif preference == 'OVERNIGHT' and 'overnight' in item.get('amenities', []):
            item['is_recommended'] = True
        else:
            item['is_recommended'] = bool(reasons)
        item['recommendation_reasons'] = reasons
    return lot_cards
