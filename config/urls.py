from django.contrib import admin
from django.urls import path

from accounts import views as acc_views
from admin_center import portal_views
from admin_center import views as adm_views
from bookings import views as bk_views
from devices import views as dev_views
from enterprise import views as ent_views
from lots import views as lot_views
from payments import views as pay_views
from sessions_ops import views as ops_views
from support import views as sup_views

urlpatterns = [
    path('django-admin/', admin.site.urls),

    # 4 Cổng giao diện + Trang chủ
    path('', portal_views.home_page, name='home_page'),
    path('driver/', portal_views.driver_portal, name='driver_portal'),
    path('login/', portal_views.login_page, name='login_page'),
    path('settings/', portal_views.settings_page, name='settings_page'),
    path('gate/', portal_views.gate_portal, name='gate_portal'),
    path('partner/', portal_views.partner_portal, name='partner_portal'),
    path('enterprise/', portal_views.enterprise_portal, name='enterprise_portal'),
    path('admin-center/', portal_views.admin_portal, name='admin_portal'),

    # Auth & Accounts
    path('api/auth/login/', acc_views.api_login),
    path('api/auth/register/', acc_views.api_register),
    path('api/auth/logout/', acc_views.api_logout),
    path('api/auth/forgot-password/', acc_views.api_forgot_password),
    path('api/auth/reset-password/', acc_views.api_reset_password),
    path('api/auth/change-password/', acc_views.api_change_password),
    path('api/auth/me/', acc_views.api_me),
    path('api/vehicles/', acc_views.api_vehicles),
    path('api/vehicles/<int:pk>/', acc_views.api_vehicle_detail),
    path('api/favorites/', acc_views.api_favorites),
    path('api/notifications/', acc_views.api_notifications),

    # Lots & Discovery & Partner
    path('api/provinces/', lot_views.api_provinces),
    path('api/lots/search/', lot_views.api_lots_search),
    path('api/lots/compare/', lot_views.api_lots_compare),
    path('api/lots/<int:pk>/', lot_views.api_lot_detail),
    path('api/lots/<int:pk>/reviews/', lot_views.api_lot_review),
    path('api/reviews/<int:review_id>/reply/', lot_views.api_review_reply),
    path('api/lots/pricing/simulate/', lot_views.api_pricing_simulate),
    path('api/partner/lots/', lot_views.api_partner_lots),
    path('api/partner/lots/<int:pk>/pricing/', lot_views.api_partner_pricing),
    path('api/partner/lots/<int:pk>/toggle-accepting/', lot_views.api_partner_toggle_accepting),
    path('api/partner/lots/<int:pk>/emergency-close/', lot_views.api_partner_emergency_close),
    path('api/partner/lots/<int:pk>/staff/', lot_views.api_partner_lot_staff),

    # Bookings, Waitlist & Monthly
    path('api/bookings/quote/', bk_views.api_booking_quote),
    path('api/bookings/', bk_views.api_bookings),
    path('api/bookings/<str:booking_code>/qr/', bk_views.api_booking_qr),
    path('api/bookings/<int:pk>/spot-memory/', bk_views.api_booking_spot_memory),
    path('api/bookings/<int:pk>/extend/', bk_views.api_booking_extend),
    path('api/bookings/<int:pk>/cancel/', bk_views.api_booking_cancel),
    path('api/bookings/closure-confirm/<int:res_id>/', bk_views.api_closure_confirm),
    path('api/waitlist/', bk_views.api_waitlist),
    path('api/waitlist/<int:pk>/confirm/', bk_views.api_waitlist_confirm),
    path('api/monthly-plans/', bk_views.api_monthly_plans),
    path('api/monthly-subscriptions/', bk_views.api_monthly_subscriptions),

    # Gate & Sessions Operations
    path('api/gate/lots/', ops_views.api_gate_assigned_lots),
    path('api/gate/lots/<int:lot_id>/queue/', ops_views.api_gate_queue),
    path('api/gate/entry/', ops_views.api_gate_entry),
    path('api/gate/exit/', ops_views.api_gate_exit),
    path('api/gate/walkin/', ops_views.api_gate_walkin),
    path('api/gate/lots/<int:lot_id>/spots/', ops_views.api_gate_spots),
    path('api/gate/spots/move/', ops_views.api_gate_spot_move),
    path('api/gate/shifts/handover/', ops_views.api_gate_shift_handover),
    path('api/gate/exceptions/', ops_views.api_gate_exception),

    # Payments & Reconciliation (Demo + Production VNPay/MoMo/VietQR)
    path('api/payments/checkout/', pay_views.api_payment_checkout),
    path('api/payments/vnpay/return/', pay_views.api_vnpay_return),
    path('api/payments/vnpay/ipn/', pay_views.api_vnpay_ipn),
    path('api/payments/momo/ipn/', pay_views.api_momo_ipn),
    path('api/payments/demo-webhook/', pay_views.api_demo_payment_webhook),
    path('api/payments/reconciliation/', pay_views.api_reconciliation),
    path('api/payments/refunds/', pay_views.api_refund_requests),

    # Enterprise
    path('api/enterprise/dashboard/', ent_views.api_enterprise_dashboard),
    path('api/enterprise/approvals/', ent_views.api_enterprise_request_approval),
    path('api/enterprise/approvals/<int:pk>/review/', ent_views.api_enterprise_review_approval),
    path('api/enterprise/members/<int:member_id>/remove/', ent_views.api_enterprise_remove_driver),
    path('api/enterprise/vehicles/', ent_views.api_enterprise_add_vehicle),

    # Devices Simulator & Hardware Webhook
    path('api/devices/', dev_views.api_devices_list),
    path('api/devices/simulate/', dev_views.api_device_simulate),
    path('api/devices/webhook/', dev_views.api_device_hardware_webhook),
    path('api/devices/discrepancies/<int:pk>/resolve/', dev_views.api_resolve_discrepancy),

    # Support & AI Assistant
    path('api/support/tickets/', sup_views.api_support_tickets),
    path('api/support/tickets/<int:pk>/update/', sup_views.api_support_ticket_update),
    path('api/ai-assistant/', sup_views.api_ai_assistant),

    # Admin Center
    path('api/admin/overview/', adm_views.api_admin_overview),
    path('api/admin/lots/<int:pk>/review/', adm_views.api_admin_review_lot),
    path('api/admin/investigate/', adm_views.api_admin_investigate),
    path('api/admin/reviews/<int:pk>/moderate/', adm_views.api_admin_moderate_review),
    path('api/admin/config/', adm_views.api_admin_config),
    path('api/admin/audit-logs/', adm_views.api_admin_audit_logs),
    path('api/admin/users/', adm_views.api_admin_users),
    path('api/admin/users/<int:pk>/', adm_views.api_admin_user_detail),
]
