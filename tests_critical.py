from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from bookings.models import Booking
from capacity.models import ParkingSpot, ParkingZone
from enterprise.models import ApprovalRequest, Department, Organization, OrgMember, OrgVehicle
from lots.models import LotStaffAssignment, ParkingLot, PricingVersion, Province
from payments.models import PaymentTransaction


class ParklyCriticalScenariosTests(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.hcm = Province.objects.create(code='HCM', name='TP.HCM', center_lat=10.77, center_lng=106.70)
        self.hn = Province.objects.create(code='HN', name='Hà Nội', center_lat=21.02, center_lng=105.85)

        self.driver1 = User.objects.create_user('d1', password='pw', full_name='Tài xế 1', role=User.Role.DRIVER)
        self.driver2 = User.objects.create_user('d2', password='pw', full_name='Tài xế 2', role=User.Role.DRIVER)
        self.staff_hcm = User.objects.create_user('s_hcm', password='pw', full_name='NV HCM', role=User.Role.STAFF)
        self.partner = User.objects.create_user('p1', password='pw', full_name='Chủ bãi', role=User.Role.PARTNER)
        self.ent_admin = User.objects.create_user('e1', password='pw', full_name='DN Admin', role=User.Role.ENTERPRISE_ADMIN)
        self.admin_sys = User.objects.create_user('a1', password='pw', full_name='Admin', role=User.Role.ADMIN_SYS)

        self.lot_hcm = ParkingLot.objects.create(
            owner=self.partner,
            province=self.hcm,
            name='Bãi HCM Test',
            slug='bai-hcm-test',
            address='Q1, TP.HCM',
            entry_lat=10.77,
            entry_lng=106.70,
            status=ParkingLot.Status.APPROVED,
            management_mode=ParkingLot.ManagementMode.PER_SPOT,
            total_capacity_car=1,
            monthly_quota_car=0,
            reserved_quota_car=1,
        )
        self.zone = ParkingZone.objects.create(lot=self.lot_hcm, floor_name='B1', zone_code='A')
        self.spot1 = ParkingSpot.objects.create(lot=self.lot_hcm, zone=self.zone, spot_code='B1-A01')

        self.lot_backup = ParkingLot.objects.create(
            owner=self.partner,
            province=self.hcm,
            name='Bãi Dự Phòng HCM',
            slug='bai-du-phong-hcm',
            address='Q3, TP.HCM',
            entry_lat=10.78,
            entry_lng=106.69,
            status=ParkingLot.Status.APPROVED,
            total_capacity_car=10,
            monthly_quota_car=0,
            reserved_quota_car=10,
        )

        self.lot_hn = ParkingLot.objects.create(
            owner=self.partner,
            province=self.hn,
            name='Bãi HN Test',
            slug='bai-hn-test',
            address='Hai Bà Trưng, Hà Nội',
            entry_lat=21.01,
            entry_lng=105.84,
            status=ParkingLot.Status.APPROVED,
            total_capacity_car=10,
            monthly_quota_car=0,
            reserved_quota_car=10,
        )

        PricingVersion.objects.create(
            lot=self.lot_hcm, version_number=1, vehicle_type='CAR_4',
            first_hour_fee=Decimal('25000'), next_hour_fee=Decimal('15000'),
            effective_from=self.now - timedelta(days=1), created_by=self.partner,
        )
        LotStaffAssignment.objects.create(lot=self.lot_hcm, user=self.staff_hcm)

    def test_1_last_spot_prevents_double_booking(self):
        c1, c2 = APIClient(), APIClient()
        c1.force_authenticate(user=self.driver1)
        c2.force_authenticate(user=self.driver2)

        payload = {
            'lot_id': self.lot_hcm.id,
            'plate_number': '51H-11111',
            'vehicle_type': 'CAR_4',
            'start_at': (self.now + timedelta(minutes=15)).isoformat(),
            'end_at': (self.now + timedelta(hours=2)).isoformat(),
        }
        r1 = c1.post('/api/bookings/', payload, format='json')
        self.assertEqual(r1.status_code, 201)

        payload['plate_number'] = '51H-22222'
        r2 = c2.post('/api/bookings/', payload, format='json')
        self.assertEqual(r2.status_code, 409)

    def test_2_delayed_and_duplicate_payment_webhook(self):
        c = APIClient()
        c.force_authenticate(user=self.driver1)
        r = c.post('/api/bookings/', {
            'lot_id': self.lot_hcm.id,
            'plate_number': '51H-33333',
            'vehicle_type': 'CAR_4',
            'defer_payment': True,
            'payment_method': 'ONLINE_DEMO',
            'start_at': (self.now + timedelta(minutes=15)).isoformat(),
            'end_at': (self.now + timedelta(hours=2)).isoformat(),
        }, format='json')
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data['status'], Booking.Status.PENDING_PAYMENT)

        pay = PaymentTransaction.objects.get(booking__booking_code=r.data['booking_code'])
        wh_payload = {'event_id': 'EVT-DELAY-01', 'payment_code': pay.payment_code, 'event_type': 'PAYMENT_SUCCEEDED'}
        w1 = APIClient().post('/api/payments/demo-webhook/', wh_payload, format='json')
        self.assertEqual(w1.status_code, 200)
        self.assertFalse(w1.data['is_duplicate'])
        self.assertEqual(w1.data['booking_status'], Booking.Status.CONFIRMED)

        # Gửi lặp lại cùng event_id
        w2 = APIClient().post('/api/payments/demo-webhook/', wh_payload, format='json')
        self.assertEqual(w2.status_code, 200)
        self.assertTrue(w2.data['is_duplicate'])

    def test_3_double_qr_scan_entry_and_exit_idempotent(self):
        c = APIClient()
        c.force_authenticate(user=self.driver1)
        r = c.post('/api/bookings/', {
            'lot_id': self.lot_hcm.id,
            'plate_number': '51H-44444',
            'vehicle_type': 'CAR_4',
            'start_at': (self.now + timedelta(minutes=5)).isoformat(),
            'end_at': (self.now + timedelta(hours=2)).isoformat(),
        }, format='json')
        qr = r.data['qr_token']

        staff_cli = APIClient()
        staff_cli.force_authenticate(user=self.staff_hcm)

        e1 = staff_cli.post('/api/gate/entry/', {'lot_id': self.lot_hcm.id, 'code': qr}, format='json')
        self.assertEqual(e1.status_code, 200)
        self.assertFalse(e1.data['is_duplicate'])

        e2 = staff_cli.post('/api/gate/entry/', {'lot_id': self.lot_hcm.id, 'code': qr}, format='json')
        self.assertEqual(e2.status_code, 200)
        self.assertTrue(e2.data['is_duplicate'])

        x1 = staff_cli.post('/api/gate/exit/', {'lot_id': self.lot_hcm.id, 'code': qr}, format='json')
        self.assertEqual(x1.status_code, 200)
        self.assertFalse(x1.data['is_duplicate'])

        x2 = staff_cli.post('/api/gate/exit/', {'lot_id': self.lot_hcm.id, 'code': qr}, format='json')
        self.assertEqual(x2.status_code, 200)
        self.assertTrue(x2.data['is_duplicate'])

    def test_4_staff_accessing_wrong_lot_forbidden(self):
        staff_cli = APIClient()
        staff_cli.force_authenticate(user=self.staff_hcm)
        res = staff_cli.post('/api/gate/entry/', {'lot_id': self.lot_hn.id, 'code': 'PK123456'}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_5_extension_blocked_when_next_booking_conflicts(self):
        c1, c2 = APIClient(), APIClient()
        c1.force_authenticate(user=self.driver1)
        c2.force_authenticate(user=self.driver2)

        t0 = self.now + timedelta(hours=1)
        t1 = t0 + timedelta(hours=2)
        t2 = t1 + timedelta(hours=2)

        b1 = c1.post('/api/bookings/', {
            'lot_id': self.lot_hcm.id, 'plate_number': '51H-55555',
            'start_at': t0.isoformat(), 'end_at': t1.isoformat(),
        }, format='json')
        self.assertEqual(b1.status_code, 201)

        # Giải phóng trạng thái ô để đặt khung giờ kế tiếp [t1, t2] trên cùng ô
        self.spot1.status = ParkingSpot.Status.AVAILABLE
        self.spot1.save()
        b2 = c2.post('/api/bookings/', {
            'lot_id': self.lot_hcm.id, 'plate_number': '51H-66666',
            'start_at': t1.isoformat(), 'end_at': t2.isoformat(),
        }, format='json')
        self.assertEqual(b2.status_code, 201)

        # Đơn 1 xin gia hạn 1h -> đụng đơn 2
        ext = c1.post(f"/api/bookings/{b1.data['id']}/extend/", {'extra_hours': 1, 'confirm': True}, format='json')
        self.assertEqual(ext.status_code, 409)
        self.assertFalse(ext.data['can_extend'])

    def test_6_emergency_lot_closure_and_customer_confirmation(self):
        c = APIClient()
        c.force_authenticate(user=self.driver1)
        b = c.post('/api/bookings/', {
            'lot_id': self.lot_hcm.id, 'plate_number': '51H-77777',
            'start_at': (self.now + timedelta(hours=1)).isoformat(),
            'end_at': (self.now + timedelta(hours=3)).isoformat(),
        }, format='json')
        self.assertEqual(b.status_code, 201)

        p_cli = APIClient()
        p_cli.force_authenticate(user=self.partner)
        cl = p_cli.post(f'/api/partner/lots/{self.lot_hcm.id}/emergency-close/', {
            'reason': 'Mất điện toàn khu',
            'target_lot_id': self.lot_backup.id,
        }, format='json')
        self.assertEqual(cl.status_code, 200)
        self.assertEqual(cl.data['affected_count'], 1)
        res_id = cl.data['resolutions'][0]['resolution_id']

        conf = c.post(f'/api/bookings/closure-confirm/{res_id}/', {'action': 'CONFIRM'}, format='json')
        self.assertEqual(conf.status_code, 200)
        updated = Booking.objects.get(id=b.data['id'])
        self.assertEqual(updated.lot_id, self.lot_backup.id)
        self.assertEqual(updated.status, Booking.Status.CONFIRMED)

    def test_7_enterprise_budget_limit_and_approval_flow(self):
        org = Organization.objects.create(
            name='DN Test', admin_user=self.ent_admin, default_monthly_limit_per_vehicle=Decimal('30000')
        )
        dept = Department.objects.create(organization=org, name='Sale', approver=self.ent_admin)
        OrgMember.objects.create(organization=org, user=self.driver1, department=dept)
        ov = OrgVehicle.objects.create(
            organization=org, department=dept, assigned_driver=self.driver1,
            plate_number='51H-88888', monthly_limit=Decimal('30000'),
        )

        c = APIClient()
        c.force_authenticate(user=self.driver1)
        # Đặt 3 giờ (25k + 15k + 15k = 55k > 30k limit) -> bị chặn
        r1 = c.post('/api/bookings/', {
            'lot_id': self.lot_hcm.id, 'plate_number': '51H-88888',
            'is_business_trip': True, 'payment_method': 'ENTERPRISE_WALLET',
            'start_at': (self.now + timedelta(minutes=15)).isoformat(),
            'end_at': (self.now + timedelta(hours=3, minutes=15)).isoformat(),
        }, format='json')
        self.assertEqual(r1.status_code, 400)
        self.assertTrue(r1.data['budget_exceeded'])

        # Gửi yêu cầu duyệt & DN duyệt
        req = c.post('/api/enterprise/approvals/', {
            'org_vehicle_id': ov.id, 'lot_id': self.lot_hcm.id,
            'requested_amount': 55000, 'reason': 'Gặp khách hàng gấp',
        }, format='json')
        self.assertEqual(req.status_code, 201)

        e_cli = APIClient()
        e_cli.force_authenticate(user=self.ent_admin)
        rev = e_cli.post(f"/api/enterprise/approvals/{req.data['id']}/review/", {'decision': 'APPROVED'}, format='json')
        self.assertEqual(rev.status_code, 200)

        # Đặt lại kèm approval_request_id -> thành công
        r2 = c.post('/api/bookings/', {
            'lot_id': self.lot_hcm.id, 'plate_number': '51H-88888',
            'is_business_trip': True, 'payment_method': 'ENTERPRISE_WALLET',
            'approval_request_id': req.data['id'],
            'start_at': (self.now + timedelta(minutes=15)).isoformat(),
            'end_at': (self.now + timedelta(hours=3, minutes=15)).isoformat(),
        }, format='json')
        self.assertEqual(r2.status_code, 201)

    def test_8_admin_investigates_full_dispute_timeline(self):
        c = APIClient()
        c.force_authenticate(user=self.driver1)
        b = c.post('/api/bookings/', {
            'lot_id': self.lot_hcm.id, 'plate_number': '51H-99999',
            'start_at': (self.now + timedelta(minutes=5)).isoformat(),
            'end_at': (self.now + timedelta(hours=2)).isoformat(),
        }, format='json')
        bcode = b.data['booking_code']

        staff_cli = APIClient()
        staff_cli.force_authenticate(user=self.staff_hcm)
        staff_cli.post('/api/gate/entry/', {'lot_id': self.lot_hcm.id, 'code': bcode}, format='json')
        staff_cli.post('/api/gate/exit/', {'lot_id': self.lot_hcm.id, 'code': bcode}, format='json')

        adm_cli = APIClient()
        adm_cli.force_authenticate(user=self.admin_sys)
        inv = adm_cli.get(f'/api/admin/investigate/?q={bcode}')
        self.assertEqual(inv.status_code, 200)
        self.assertEqual(len(inv.data['results']), 1)
        events = [e['event'] for e in inv.data['results'][0]['timeline']]
        self.assertIn('Đặt chỗ', events)
        self.assertIn('Thanh toán', events)
        self.assertTrue(any('Quét cổng' in e for e in events))
