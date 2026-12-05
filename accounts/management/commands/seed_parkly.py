from datetime import timedelta
from decimal import Decimal
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import User, Vehicle
from admin_center.models import PlatformConfig
from bookings.models import MonthlyPlan
from capacity.models import OccupancyForecast, ParkingSpot, ParkingZone
from devices.models import Device
from enterprise.models import Department, Organization, OrgMember, OrgVehicle
from lots.models import LotStaffAssignment, ParkingLot, PricingVersion, Province
from payments.models import PromoCode


class Command(BaseCommand):
    help = 'Khởi tạo dữ liệu mẫu đa thành phố cho Parkly'

    def handle(self, *args, **options):
        now = timezone.now()

        # 1. Tỉnh thành
        hcm, _ = Province.objects.get_or_create(
            code='HCM', defaults={'name': 'TP. Hồ Chí Minh', 'center_lat': 10.7769, 'center_lng': 106.7009}
        )
        hn, _ = Province.objects.get_or_create(
            code='HN', defaults={'name': 'Hà Nội', 'center_lat': 21.0285, 'center_lng': 105.8542}
        )
        dn, _ = Province.objects.get_or_create(
            code='DN', defaults={'name': 'Đà Nẵng', 'center_lat': 16.0544, 'center_lng': 108.2022}
        )
        ct, _ = Province.objects.get_or_create(
            code='CT', defaults={'name': 'Cần Thơ', 'center_lat': 10.0452, 'center_lng': 105.7469}
        )
        hp, _ = Province.objects.get_or_create(
            code='HP', defaults={'name': 'Hải Phòng', 'center_lat': 20.8449, 'center_lng': 106.6881}
        )
        kh, _ = Province.objects.get_or_create(
            code='KH', defaults={'name': 'Khánh Hòa (Nha Trang)', 'center_lat': 12.2388, 'center_lng': 109.1967}
        )
        vt, _ = Province.objects.get_or_create(
            code='VT', defaults={'name': 'Bà Rịa - Vũng Tàu', 'center_lat': 10.3460, 'center_lng': 107.0843}
        )
        bd, _ = Province.objects.get_or_create(
            code='BD', defaults={'name': 'Bình Dương', 'center_lat': 10.9804, 'center_lng': 106.6519}
        )

        # 2. Tài khoản theo vai trò
        def mk_user(username, full_name, role, phone='0901234567', scoped=None):
            u, created = User.objects.get_or_create(
                username=username,
                defaults={
                    'full_name': full_name,
                    'role': role,
                    'phone': phone,
                    'email': f'{username}@parkly.vn',
                    'scoped_provinces': scoped or [],
                },
            )
            u.set_password('parkly123')
            if role == User.Role.ADMIN_SYS:
                u.is_staff = True
                u.is_superuser = True
            u.save()
            return u

        driver1 = mk_user('driver1', 'Nguyễn Văn An', User.Role.DRIVER, '0901112223')
        driver2 = mk_user('driver2', 'Trần Thị Bình', User.Role.DRIVER, '0902223334')
        staff_hcm = mk_user('staff_hcm', 'Lê Minh Cổng (HCM)', User.Role.STAFF, '0903334445')
        staff_hn = mk_user('staff_hn', 'Phạm Quốc Cổng (HN)', User.Role.STAFF, '0904445556')
        partner1 = mk_user('partner1', 'Công ty Bãi Xe Thành Đạt', User.Role.PARTNER, '0905556667')
        ent_admin = mk_user('ent_admin', 'Quản trị Vận Tải Việt', User.Role.ENTERPRISE_ADMIN, '0906667778')
        admin_sys = mk_user('admin_sys', 'Admin Hệ Thống', User.Role.ADMIN_SYS, '0909999999')
        mk_user('admin_hn', 'Admin Khu Vực Hà Nội', User.Role.ADMIN_REGIONAL, '0908888888', scoped=['HN'])

        Vehicle.objects.get_or_create(
            owner=driver1, plate_number='51H-12345',
            defaults={'vehicle_type': 'CAR_4', 'brand_model': 'Toyota Vios', 'is_default': True}
        )
        Vehicle.objects.get_or_create(
            owner=driver1, plate_number='59A-88888',
            defaults={'vehicle_type': 'MOTORBIKE', 'brand_model': 'Honda SH'}
        )

        # 3. Bãi đỗ xe ở 3 thành phố
        lot_cho_ray, _ = ParkingLot.objects.get_or_create(
            slug='bai-xe-benh-vien-cho-ray',
            defaults={
                'owner': partner1,
                'province': hcm,
                'name': 'Bãi xe Bệnh viện Chợ Rẫy',
                'address': '201B Nguyễn Chí Thanh, Quận 5, TP.HCM',
                'landmark_tags': ['Bệnh viện', 'Chợ Rẫy', 'Quận 5'],
                'entry_lat': 10.7575,
                'entry_lng': 106.6598,
                'walk_exit_lat': 10.7579,
                'walk_exit_lng': 106.6602,
                'status': ParkingLot.Status.APPROVED,
                'is_24_7': True,
                'max_height_cm': 230,
                'amenities': ['covered', 'overnight', 'ev_charging', 'accessible', 'cctv'],
                'ev_charger_types': ['TYPE2', 'CCS2'],
                'supported_vehicle_types': ['MOTORBIKE', 'CAR_4', 'CAR_7', 'EV_CAR'],
                'management_mode': ParkingLot.ManagementMode.PER_SPOT,
                'total_capacity_car': 24,
                'reserved_quota_car': 15,
                'monthly_quota_car': 4,
            },
        )

        lot_tsn, _ = ParkingLot.objects.get_or_create(
            slug='bai-xe-san-bay-tan-son-nhat',
            defaults={
                'owner': partner1,
                'province': hcm,
                'name': 'Bãi xe Sân bay Tân Sơn Nhất',
                'address': 'Trường Sơn, Tân Bình, TP.HCM',
                'landmark_tags': ['Sân bay', 'Tân Sơn Nhất', 'Tân Bình'],
                'entry_lat': 10.8185,
                'entry_lng': 106.6588,
                'walk_exit_lat': 10.8180,
                'walk_exit_lng': 106.6595,
                'status': ParkingLot.Status.APPROVED,
                'is_24_7': True,
                'max_height_cm': 240,
                'amenities': ['covered', 'overnight', 'cctv'],
                'supported_vehicle_types': ['MOTORBIKE', 'CAR_4', 'CAR_7', 'EV_CAR'],
                'management_mode': ParkingLot.ManagementMode.TOTAL_CAPACITY,
                'total_capacity_car': 50,
                'reserved_quota_car': 30,
                'monthly_quota_car': 5,
            },
        )

        lot_vincom_hn, _ = ParkingLot.objects.get_or_create(
            slug='bai-xe-vincom-ba-trieu',
            defaults={
                'owner': partner1,
                'province': hn,
                'name': 'Bãi xe Vincom Bà Triệu',
                'address': '191 Bà Triệu, Hai Bà Trưng, Hà Nội',
                'landmark_tags': ['Trung tâm thương mại', 'Vincom', 'Bà Triệu'],
                'entry_lat': 21.0118,
                'entry_lng': 105.8492,
                'walk_exit_lat': 21.0121,
                'walk_exit_lng': 105.8495,
                'status': ParkingLot.Status.APPROVED,
                'is_24_7': False,
                'max_height_cm': 210,
                'amenities': ['covered', 'ev_charging', 'accessible', 'cctv'],
                'ev_charger_types': ['TYPE2'],
                'supported_vehicle_types': ['MOTORBIKE', 'CAR_4', 'CAR_7', 'EV_CAR'],
                'management_mode': ParkingLot.ManagementMode.PER_SPOT,
                'total_capacity_car': 20,
                'reserved_quota_car': 12,
                'monthly_quota_car': 3,
            },
        )

        lot_dn, _ = ParkingLot.objects.get_or_create(
            slug='bai-xe-san-bay-da-nang',
            defaults={
                'owner': partner1,
                'province': dn,
                'name': 'Bãi xe Sân bay Đà Nẵng',
                'address': 'Đường Duy Tân, Hải Châu, Đà Nẵng',
                'landmark_tags': ['Sân bay', 'Đà Nẵng'],
                'entry_lat': 16.0539,
                'entry_lng': 108.2028,
                'status': ParkingLot.Status.APPROVED,
                'is_24_7': True,
                'amenities': ['overnight', 'cctv'],
                'supported_vehicle_types': ['MOTORBIKE', 'CAR_4', 'CAR_7'],
                'total_capacity_car': 40,
                'reserved_quota_car': 25,
            },
        )

        ParkingLot.objects.get_or_create(
            slug='bai-xe-dh-bach-khoa-pending',
            defaults={
                'owner': partner1,
                'province': hcm,
                'name': 'Bãi xe Đại học Bách Khoa (Chờ duyệt)',
                'address': '268 Lý Thường Kiệt, Quận 10, TP.HCM',
                'landmark_tags': ['Trường học', 'Đại học'],
                'entry_lat': 10.7721,
                'entry_lng': 106.6579,
                'status': ParkingLot.Status.PENDING_REVIEW,
            },
        )

        # Thêm nhiều bãi dữ liệu ảo đa điểm đến để test bản đồ & lọc
        extra_lots_spec = [
            ('bai-xe-vincom-dong-khoi', hcm, 'Bãi xe Vincom Đồng Khởi', '72 Lê Thánh Tôn, Quận 1, TP.HCM', ['Trung tâm thương mại', 'Quận 1'], 10.7781, 106.7019, 10.7784, 106.7022, ['covered', 'ev_charging', 'accessible', 'cctv'], ['TYPE2', 'CCS2'], 210, 45, 25000, 15000),
            ('bai-xe-benh-vien-tu-du', hcm, 'Bãi xe Bệnh viện Từ Dũ', '284 Cống Quỳnh, Quận 1, TP.HCM', ['Bệnh viện', 'Từ Dũ'], 10.7686, 106.6838, 10.7689, 106.6841, ['overnight', 'accessible', 'cctv'], [], 220, 35, 20000, 12000),
            ('bai-xe-ben-thanh-central', hcm, 'Bãi xe Chợ Bến Thành', 'Lê Lợi, Quận 1, TP.HCM', ['Trung tâm thương mại', 'Chợ Bến Thành'], 10.7725, 106.6980, 10.7728, 106.6983, ['covered', 'cctv'], [], 200, 30, 30000, 20000),
            ('bai-xe-landmark-81', hcm, 'Bãi xe Vinhomes Landmark 81', '720A Điện Biên Phủ, Bình Thạnh, TP.HCM', ['Trung tâm thương mại', 'Landmark 81'], 10.7950, 106.7218, 10.7953, 106.7221, ['covered', 'overnight', 'ev_charging', 'accessible', 'cctv'], ['TYPE2', 'CCS2'], 230, 60, 25000, 15000),
            ('bai-xe-aeon-tan-phu', hcm, 'Bãi xe AEON Mall Tân Phú', '30 Bờ Bao Tân Thắng, Tân Phú, TP.HCM', ['Trung tâm thương mại', 'AEON'], 10.8016, 106.6174, 10.8019, 106.6178, ['covered', 'ev_charging', 'accessible', 'cctv'], ['TYPE2'], 240, 80, 15000, 10000),
            ('bai-xe-dh-quoc-gia-thu-duc', hcm, 'Bãi xe ĐH Quốc Gia Thủ Đức', 'Linh Trung, TP. Thủ Đức, TP.HCM', ['Trường học', 'Đại học'], 10.8700, 106.8031, 10.8703, 106.8035, ['overnight', 'cctv'], [], 250, 50, 12000, 8000),
            ('bai-xe-benh-vien-bach-mai', hn, 'Bãi xe Bệnh viện Bạch Mai', '78 Giải Phóng, Đống Đa, Hà Nội', ['Bệnh viện', 'Bạch Mai'], 21.0024, 105.8407, 21.0027, 105.8410, ['overnight', 'accessible', 'cctv'], [], 220, 40, 20000, 12000),
            ('bai-xe-san-bay-noi-bai', hn, 'Bãi xe Sân bay Nội Bài', 'Phú Minh, Sóc Sơn, Hà Nội', ['Sân bay', 'Nội Bài'], 21.2187, 105.8042, 21.2190, 105.8046, ['covered', 'overnight', 'cctv'], [], 240, 90, 25000, 15000),
            ('bai-xe-ho-guom-trang-tien', hn, 'Bãi xe Tràng Tiền Plaza', '24 Hai Bà Trưng, Hoàn Kiếm, Hà Nội', ['Trung tâm thương mại', 'Hồ Gươm'], 21.0245, 105.8532, 21.0248, 105.8536, ['covered', 'ev_charging', 'cctv'], ['TYPE2'], 210, 35, 30000, 20000),
            ('bai-xe-royal-city-hn', hn, 'Bãi xe Royal City Nguyễn Trãi', '72A Nguyễn Trãi, Thanh Xuân, Hà Nội', ['Trung tâm thương mại', 'Royal City'], 21.0031, 105.8154, 21.0034, 105.8158, ['covered', 'overnight', 'ev_charging', 'accessible', 'cctv'], ['TYPE2', 'CCS2'], 220, 70, 22000, 12000),
            ('bai-xe-dh-bach-khoa-hn', hn, 'Bãi xe ĐH Bách Khoa Hà Nội', '1 Đại Cồ Việt, Hai Bà Trưng, Hà Nội', ['Trường học', 'Đại học'], 21.0073, 105.8431, 21.0076, 105.8434, ['cctv'], [], 220, 45, 15000, 10000),
            ('bai-xe-cau-rong-dn', dn, 'Bãi xe Cầu Rồng - Bạch Đằng', 'Bạch Đằng, Hải Châu, Đà Nẵng', ['Trung tâm thương mại', 'Cầu Rồng'], 16.0611, 108.2275, 16.0614, 108.2279, ['covered', 'ev_charging', 'cctv'], ['TYPE2'], 220, 40, 18000, 10000),
            ('bai-xe-bv-da-nang', dn, 'Bãi xe Bệnh viện Đà Nẵng', '124 Hải Phòng, Hải Châu, Đà Nẵng', ['Bệnh viện', 'Đà Nẵng'], 16.0721, 108.2156, 16.0724, 108.2159, ['overnight', 'accessible', 'cctv'], [], 220, 35, 15000, 10000),
            ('bai-xe-vincom-ngo-quyen-dn', dn, 'Bãi xe Vincom Plaza Đà Nẵng', '910A Ngô Quyền, Sơn Trà, Đà Nẵng', ['Trung tâm thương mại', 'Vincom'], 16.0715, 108.2332, 16.0718, 108.2335, ['covered', 'overnight', 'ev_charging', 'cctv'], ['TYPE2'], 220, 50, 20000, 12000),
            ('bai-xe-ben-ninh-kieu-ct', ct, 'Bãi xe Bến Ninh Kiều', 'Hai Bà Trưng, Ninh Kiều, Cần Thơ', ['Trung tâm thương mại', 'Ninh Kiều'], 10.0329, 105.7875, 10.0332, 105.7878, ['overnight', 'ev_charging', 'cctv'], ['TYPE2'], 230, 45, 15000, 10000),
            ('bai-xe-san-bay-can-tho', ct, 'Bãi xe Sân bay Cần Thơ', '179B Lê Hồng Phong, Bình Thủy, Cần Thơ', ['Sân bay', 'Cần Thơ'], 10.0851, 105.7119, 10.0854, 105.7122, ['covered', 'overnight', 'cctv'], [], 240, 60, 18000, 10000),
            ('bai-xe-aeon-hai-phong', hp, 'Bãi xe AEON Mall Hải Phòng', '10 Võ Nguyên Giáp, Lê Chân, Hải Phòng', ['Trung tâm thương mại', 'AEON'], 20.8315, 106.6836, 20.8318, 106.6840, ['covered', 'ev_charging', 'accessible', 'cctv'], ['TYPE2', 'CCS2'], 230, 80, 15000, 10000),
            ('bai-xe-san-bay-cat-bi-hp', hp, 'Bãi xe Sân bay Cát Bi', 'Lê Hồng Phong, Hải An, Hải Phòng', ['Sân bay', 'Cát Bi'], 20.8194, 106.7249, 20.8197, 106.7252, ['overnight', 'cctv'], [], 240, 55, 20000, 12000),
            ('bai-xe-thap-tram-huong-nt', kh, 'Bãi xe Quảng trường 2/4 Nha Trang', 'Trần Phú, Lộc Thọ, Nha Trang', ['Biển', 'Trung tâm thương mại'], 12.2389, 109.1965, 12.2392, 109.1968, ['overnight', 'ev_charging', 'cctv'], ['TYPE2'], 220, 50, 20000, 12000),
            ('bai-xe-bv-khanh-hoa', kh, 'Bãi xe Bệnh viện Đa khoa Khánh Hòa', '19 Yersin, Lộc Thọ, Nha Trang', ['Bệnh viện', 'Nha Trang'], 12.2485, 109.1905, 12.2488, 109.1908, ['accessible', 'overnight', 'cctv'], [], 220, 35, 15000, 10000),
            ('bai-xe-bai-sau-vung-tau', vt, 'Bãi xe Bãi Sau Thùy Vân', 'Thùy Vân, Thắng Tam, Vũng Tàu', ['Biển', 'Du lịch'], 10.3358, 107.0915, 10.3361, 107.0918, ['overnight', 'ev_charging', 'cctv'], ['TYPE2'], 230, 70, 20000, 15000),
            ('bai-xe-aeon-canary-bd', bd, 'Bãi xe AEON Mall Bình Dương', '01 Đại lộ Bình Dương, Thuận An', ['Trung tâm thương mại', 'AEON'], 10.9325, 106.7115, 10.9328, 106.7118, ['covered', 'ev_charging', 'accessible', 'cctv'], ['TYPE2', 'CCS2'], 230, 80, 15000, 10000),
        ]
        created_extra = []
        for slug, prov, name, addr, tags, elat, elng, wlat, wlng, amen, ev_types, max_h, cap, h1, hn_fee in extra_lots_spec:
            l_obj, _ = ParkingLot.objects.get_or_create(
                slug=slug,
                defaults={
                    'owner': partner1,
                    'province': prov,
                    'name': name,
                    'address': addr,
                    'landmark_tags': tags,
                    'entry_lat': elat,
                    'entry_lng': elng,
                    'walk_exit_lat': wlat,
                    'walk_exit_lng': wlng,
                    'status': ParkingLot.Status.APPROVED,
                    'is_24_7': ('overnight' in amen),
                    'max_height_cm': max_h,
                    'amenities': amen,
                    'ev_charger_types': ev_types,
                    'supported_vehicle_types': ['MOTORBIKE', 'CAR_4', 'CAR_7', 'EV_CAR'],
                    'total_capacity_car': cap,
                    'reserved_quota_car': max(10, int(cap * 0.6)),
                    'monthly_quota_car': 5,
                },
            )
            created_extra.append((l_obj, h1, hn_fee))

        # 4. Biểu giá & Phân công nhân viên
        all_price_specs = [
            (lot_cho_ray, 20000, 12000),
            (lot_tsn, 30000, 15000),
            (lot_vincom_hn, 25000, 15000),
            (lot_dn, 18000, 10000),
        ] + created_extra
        for lot, h1, hn_fee in all_price_specs:
            PricingVersion.objects.get_or_create(
                lot=lot, version_number=1, vehicle_type='CAR_4',
                defaults={
                    'first_hour_fee': Decimal(h1),
                    'next_hour_fee': Decimal(hn_fee),
                    'overnight_fee': Decimal('110000'),
                    'effective_from': now - timedelta(days=1),
                    'created_by': partner1,
                },
            )
            OccupancyForecast.objects.get_or_create(
                lot=lot, day_of_week=timezone.localtime(now).weekday(), hour=timezone.localtime(now).hour,
                defaults={'predicted_occupancy_pct': 65, 'label': 'Khá đông (dự báo)'},
            )

        LotStaffAssignment.objects.get_or_create(lot=lot_cho_ray, user=staff_hcm, defaults={'staff_role': LotStaffAssignment.StaffRole.GATE})
        LotStaffAssignment.objects.get_or_create(lot=lot_tsn, user=staff_hcm, defaults={'staff_role': LotStaffAssignment.StaffRole.MANAGER})
        LotStaffAssignment.objects.get_or_create(lot=lot_vincom_hn, user=staff_hn, defaults={'staff_role': LotStaffAssignment.StaffRole.GATE})

        # 5. Ô đỗ chi tiết & Thiết bị cho bãi PER_SPOT
        for lot in [lot_cho_ray, lot_vincom_hn]:
            zone, _ = ParkingZone.objects.get_or_create(lot=lot, floor_name='Tầng B1', zone_code='A')
            for i in range(1, 9):
                spot, _ = ParkingSpot.objects.get_or_create(
                    lot=lot, zone=zone, spot_code=f'B1-A0{i}',
                    defaults={'has_ev_charger': (i <= 2), 'is_accessible': (i == 3)},
                )
                if i == 1:
                    Device.objects.get_or_create(
                        device_code=f'SENSOR-{lot.id}-A01',
                        defaults={'lot': lot, 'name': 'Cảm biến ô B1-A01', 'device_type': Device.DeviceType.BAY_SENSOR, 'linked_spot': spot},
                    )
            Device.objects.get_or_create(
                device_code=f'LPR-{lot.id}-GATE1',
                defaults={'lot': lot, 'name': 'Camera LPR Cổng Vào 1', 'device_type': Device.DeviceType.LPR_CAMERA},
            )

        # 6. Gói vé tháng & Mã ưu đãi
        MonthlyPlan.objects.get_or_create(
            lot=lot_cho_ray, name='Vé tháng Tiêu chuẩn Ô tô (24/7)',
            defaults={'price': Decimal('1400000'), 'is_guaranteed_spot': True},
        )
        PromoCode.objects.get_or_create(
            code='PARKLY20',
            defaults={
                'description': 'Giảm 20% cho đơn từ 20.000 đ',
                'discount_percent': 20,
                'min_order_amount': Decimal('20000'),
                'valid_from': now - timedelta(days=1),
                'valid_to': now + timedelta(days=60),
            },
        )

        # 7. Doanh nghiệp
        org, _ = Organization.objects.get_or_create(
            name='Công ty Vận Tải Việt',
            defaults={'tax_code': '0312345678', 'admin_user': ent_admin, 'default_monthly_limit_per_vehicle': Decimal('1000000')},
        )
        dept, _ = Department.objects.get_or_create(organization=org, name='Phòng Kinh Doanh', defaults={'approver': ent_admin})
        OrgMember.objects.get_or_create(organization=org, user=ent_admin, defaults={'department': dept, 'is_approver': True})
        OrgMember.objects.get_or_create(organization=org, user=driver1, defaults={'department': dept, 'is_approver': False})
        OrgVehicle.objects.get_or_create(
            organization=org, plate_number='51H-12345',
            defaults={'department': dept, 'assigned_driver': driver1, 'monthly_limit': Decimal('1000000')},
        )

        PlatformConfig.objects.get_or_create(
            platform_fee_rate=Decimal('0.1000'),
            defaults={'effective_from': now, 'updated_by': admin_sys},
        )

        self.stdout.write(self.style.SUCCESS('Đã khởi tạo dữ liệu mẫu Parkly thành công!'))
