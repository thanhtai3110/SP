# Parkly — Nền tảng Bãi đỗ xe Thông minh Đa tỉnh thành

Parkly kết nối **Tài xế**, **Nhân viên vận hành cổng**, **Chủ bãi đối tác**, **Doanh nghiệp có đội xe** và **Admin hệ thống** trên cùng một nền tảng dữ liệu thống nhất.

---

## 1. Kiến trúc mô-đun (Django + DRF + PostgreSQL)

- `accounts`: Người dùng, phân quyền RBAC, phương tiện, bãi yêu thích, thông báo (In-app & Email).
- `lots`: Tỉnh/thành, hồ sơ bãi đỗ xe (tọa độ cổng vào & lối đi bộ ra), biểu giá theo phiên bản, đóng bãi/bảo trì, đánh giá & phản hồi.
- `capacity`: Khu vực/ô đỗ, sơ đồ trực quan (`AVAILABLE`, `RESERVED`, `OCCUPIED`, `MAINTENANCE`), khóa chống đặt trùng (`select_for_update`), dự báo mức độ đông.
- `bookings`: Đặt chỗ theo lượt/khung giờ/qua đêm, vé QR, lưu vị trí xe, gia hạn có kiểm tra xung đột, danh sách chờ (Waitlist), vé tháng & chuyển bãi khi đóng đột xuất.
- `sessions_ops`: Cổng Xe vào / Xe ra, chống quét QR trùng lặp, khách vãng lai (bảo vệ sức chứa đặt trước), kết ca & bàn giao, nhật ký ngoại lệ.
- `payments`: Hóa đơn chi tiết, mã ưu đãi, cổng thanh toán thử nghiệm (xử lý webhook trễ/lặp/thất bại), đối soát đối tác, hoàn tiền.
- `enterprise`: Tài khoản tổ chức, phòng ban, đội xe, hạn mức tháng (VD: 1.000.000 đ/xe), duyệt chi vượt hạn mức, bảng kê cuối tháng.
- `devices`: Trình mô phỏng Camera LPR, cảm biến ô đỗ, barrier & cảnh báo sai lệch dữ liệu.
- `support` & `admin_center`: Chăm sóc khách hàng, điều tra giao dịch theo dòng thời gian, cấu hình nền tảng & nhật ký kiểm toán.

---

## 2. Hướng dẫn chạy trên Windows

```powershell
# 1. Kích hoạt môi trường ảo
d:\1\.venv\Scripts\Activate.ps1

# 2. Chạy migration & khởi tạo dữ liệu mẫu (TP.HCM, Hà Nội, Đà Nẵng)
python manage.py migrate
python manage.py seed_parkly

# 3. Khởi động máy chủ
python manage.py runserver
```

Truy cập:
- App Tài xế: `http://127.0.0.1:8000/`
- Cổng Nhân viên: `http://127.0.0.1:8000/gate/`
- Cổng Chủ bãi: `http://127.0.0.1:8000/partner/`
- Cổng Doanh nghiệp: `http://127.0.0.1:8000/enterprise/`
- Trung tâm Admin: `http://127.0.0.1:8000/admin-center/`

### Cấu hình PostgreSQL (khuyến nghị khi triển khai)
Trong `.env`, đặt:
```env
DB_ENGINE=postgres
DB_NAME=parkly
DB_USER=parkly_user
DB_PASSWORD=your_password
DB_HOST=127.0.0.1
DB_PORT=5432
```

### Cấu hình Google Maps & Giới hạn khóa API
1. Tạo API Key tại Google Cloud Console, bật **Maps JavaScript API** (và **Places API** nếu cần autocomplete).
2. Trong phần **Application restrictions**, chọn **HTTP referrers (web sites)** và giới hạn theo tên miền (`http://127.0.0.1:8000/*`, `https://parkly.vn/*`).
3. Trong **API restrictions**, chỉ cấp quyền cho **Maps JavaScript API**.
4. Điền khóa vào `GOOGLE_MAPS_API_KEY=...` trong `.env`. Nếu để trống, Parkly tự động chuyển sang chế độ danh sách + liên kết mở chỉ đường trực tiếp trên Google Maps.

---

## 3. Tài khoản minh họa (Mật khẩu chung: `parkly123`)

| Vai trò | Tên đăng nhập | Cổng chính |
|---|---|---|
| Tài xế | `driver1`, `driver2` | `/` |
| Nhân viên cổng | `staff_hcm`, `staff_hn` | `/gate/` |
| Chủ bãi | `partner1` | `/partner/` |
| Quản trị Doanh nghiệp | `ent_admin` | `/enterprise/` |
| Admin hệ thống | `admin_sys` | `/admin-center/` |
| Admin khu vực (Hà Nội) | `admin_hn` | `/admin-center/` |

---

## 4. Phạm vi đã chạy hoàn chỉnh & Phần cần dịch vụ bên ngoài

- **Đã chạy hoàn chỉnh nội bộ**: Toàn bộ luồng tìm bãi, đặt chỗ chống trùng, vé QR PNG, quét cổng vào/ra chống trùng lặp, gia hạn kiểm tra xung đột, danh sách chờ, đóng bãi đột xuất, doanh nghiệp & hạn mức, đối soát, điều tra giao dịch, mô phỏng thiết bị & kiểm thử tự động.
- **Cần cấu hình dịch vụ bên ngoài khi lên Production**:
  - `GOOGLE_MAPS_API_KEY` cho bản đồ tương tác Google Maps JS.
  - Cổng thanh toán thật (VNPay/MoMo/ZaloPay) thay cho endpoint `/api/payments/demo-webhook/`.
  - SMTP server thật thay cho `console.EmailBackend`.
  - Phần cứng Camera LPR / Cảm biến thực tế kết nối qua `/api/devices/simulate/` hoặc MQTT/HTTP bridge.
