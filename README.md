# Network Maintenance Tool (MaintenanceTool)

Công cụ portable cho Windows để tự động hoá bảo trì định kỳ thiết bị mạng qua giao diện web: **đăng nhập →
chụp màn hình Dashboard / System Information → sao lưu cấu hình → lưu theo thư mục → xuất CSV, HTML, Excel**.
Tool chạy lần lượt qua nhiều thiết bị; thiết bị nào lỗi thì ghi lỗi rồi chạy tiếp thiết bị sau.

> **No Administrator privileges are required.** Tool không cần cài đặt, không cần quyền Administrator,
> không sửa registry, không cần Python hay Node.js trên máy chạy.

Thiết bị: **Cisco SG300 / SG350** (driver có sẵn). FortiGate, Synology, QNAP, TP-Link Omada và Ubiquiti UniFi
sẽ được thêm dưới dạng driver (xem [Mở rộng](#mở-rộng-thêm-thiết-bị)).

---

## 1. Yêu cầu

| Thành phần | Ghi chú |
|---|---|
| Windows 10/11 | tài khoản user thường là đủ |
| Microsoft Edge hoặc Google Chrome đã cài sẵn | tool dùng trình duyệt có sẵn với một profile tạm riêng, không đụng tới tab hay profile của bạn |
| Truy cập HTTPS tới thiết bị | port 443 hoặc port khai báo trong danh sách |

Firefox **không** được hỗ trợ (Playwright cần bản Firefox riêng).

## 2. Bắt đầu nhanh

1. Chép thư mục tool (hoặc chỉ `MaintenanceTool.exe`) vào ổ D:, Desktop… rồi chạy.
2. **Tài khoản đăng nhập**: nhập Username / Password. Mật khẩu chỉ giữ trong bộ nhớ, **không bao giờ được lưu**.
3. **Danh sách thiết bị** → *Thêm / Dán…*: dán IP, mỗi dòng một thiết bị (hoặc *Nhập file…* TXT/CSV).
4. Chọn tác vụ, thư mục lưu (mặc định `Documents\Maintenance`).
5. Lần đầu với một loại thiết bị, bấm **Chạy thử 1 thiết bị**. Chạy ổn rồi mới bấm **BẮT ĐẦU BẢO TRÌ**.

Chạy xong, tool hiện bảng tổng kết kèm các nút mở thư mục, `Report.html` và `Report.xlsx`.

## 3. Danh sách thiết bị

```text
192.168.1.10
192.168.1.11:8443                          # port khác 443
https://10.0.0.1:10443
10.10.20.2, cisco_sb, Core-SW-01, HQ, Default   # IP, loại, tên, site, hồ sơ tài khoản
```

- IPv4 được kiểm tra hợp lệ; dòng trùng (cùng IP và port) tự bỏ qua; dòng bắt đầu bằng `#` là ghi chú.
- **Loại** có thể là `auto` (tự nhận dạng từ trang đăng nhập), `cisco_sb`, hoặc tên/alias của driver (`sg350`, `cisco`…).
- File CSV có dòng tiêu đề `host,port,type,name,site,credential` (xem `examples\devices.csv`).
- Danh sách được tự lưu khi đóng tool (không có mật khẩu) và tự mở lại lần sau.

**Hồ sơ tài khoản**: nút `+` tạo thêm hồ sơ (vd *Firewall*, *NAS*). Mỗi thiết bị chọn một hồ sơ ở cột *Tài khoản*.

## 4. Kết quả

```text
Documents\Maintenance\Maintenance_2026-09-28_21-30\
├── 192.168.1.10_Core-SW-01\
│   ├── 01_Dashboard.png
│   ├── 02_System_Information.png
│   ├── 03_Running-Config.cfg        (Startup: 04_Startup-Config.cfg)
│   ├── result.json                   chi tiết từng bước, model/firmware/serial, selector đã dùng
│   └── debug\                        chỉ khi bật Debug hoặc Chạy thử: ảnh + HTML của trang lỗi
├── Maintenance_Log.csv               1 dòng / thiết bị (UTF-8, mở được bằng Excel)
├── Report.html                       báo cáo có ảnh thu nhỏ
├── Report.xlsx                       sheet Tổng hợp · Chi tiết bước · Thiết bị được quản lý
└── run.log                           nhật ký kỹ thuật (tiếng Anh)
```

Trạng thái thiết bị: `WAITING` · `PROCESSING` · `SUCCESS` · `FAILED` · `SKIPPED` · `STOPPED`.
Cột CSV theo spec: Login, Dashboard Screenshot, System Information Screenshot, Configuration Backup, Overall Status,
Error Message; có thêm Model, Firmware, Serial, Hostname.

Tool sao lưu **Running Configuration** (mặc định), **Startup Configuration** hoặc **cả hai**, tuỳ lựa chọn ở mục
*Sao lưu cấu hình*.

## 5. Các nút điều khiển

| Nút | Tác dụng |
|---|---|
| **BẮT ĐẦU BẢO TRÌ** | chạy toàn bộ danh sách |
| **DỪNG** | bấm lần 1: làm xong bước đang chạy, đăng xuất, bỏ qua các thiết bị còn lại. Bấm lần 2 (**DỪNG NGAY**): dừng ngay khi có thể |
| **Chạy thử 1 thiết bị** | thiết bị đang chọn; luôn hiện trình duyệt, chạy chậm, lưu HTML/ảnh sau mỗi bước vào `debug\` |
| **Discovery…** | thu thập cấu trúc giao diện của một thiết bị vào file ZIP để viết/sửa selector (không bấm nút hành động nào) |

**Kiểu ảnh chụp** (mục *Thư mục kết quả & trình duyệt*):
- **Toàn màn hình (có taskbar và giờ)** — mặc định. Trình duyệt được phóng to và đưa lên trước, tool chụp cả màn
  hình chứa nó, nên ảnh có taskbar Windows với đồng hồ để chứng minh thời điểm chụp. Trong lúc chạy, tool tự thu nhỏ;
  **không dùng chuột/bàn phím, không khoá máy** (máy đang khoá hoặc bật screensaver sẽ cho ảnh đen và tool báo lỗi).
  Taskbar phải đang hiện (không bật *Automatically hide the taskbar*). Không dùng được với *Ẩn cửa sổ trình duyệt*.
- **Chỉ nội dung trang web** — chụp riêng phần trang, có thể ẩn trình duyệt và dùng máy bình thường trong lúc chạy.

**Chờ trước khi chụp** (mục *Tác vụ*): thời gian chờ thêm sau khi trang đã tải, trước khi chụp màn hình. Tăng lên
nếu ảnh bị trống hoặc widget chưa vẽ xong. Riêng Dashboard của Cisco tự cộng thêm 3 giây (`settle.dashboard`
trong `selectors.yaml`).

Cài đặt (*Công cụ → Cài đặt*): ngôn ngữ Việt/Anh, thời gian chờ tải trang, số lần thử lại, kích thước cửa sổ trình duyệt.

## 6. An toàn: tool chỉ đọc và tải về

- Tool **không** đổi IP/VLAN, không Apply/Save cấu hình, không reboot, không reset, không đổi mật khẩu, không nâng firmware.
- Mọi cú bấm đều qua bộ lọc an toàn: nút có chữ *Apply, Save, Reboot, Delete, Restore, Upgrade…* bị chặn, trừ đúng
  nút **Apply** ở trang backup, và chỉ sau khi tool đã kiểm tra form đang ở chế độ *sao lưu*:
  - SG350: `Operation Type = Backup File`, nguồn Running/Startup, phương thức HTTP/HTTPS.
  - SG300: `Save Action = Backup`. **Trên SG300, "Download" nghĩa là nạp file VÀO switch**, nên tool không bao giờ chọn nó.
- Hộp thoại xác nhận của trang web bị từ chối, trừ hộp thoại khi đăng xuất.
- Sai mật khẩu thì không thử lại. Khi thiết bị hỏi OTP/MFA, CAPTCHA hoặc bắt đổi mật khẩu, tool **không tự vượt qua**.
  Với OTP, bạn có vài phút để tự nhập trong cửa sổ trình duyệt.
- `run.log` ghi lại mọi request không phải GET (`AUDIT POST …`) để bạn kiểm chứng tool chỉ gửi đăng nhập, backup và đăng xuất.

## 7. Bảo mật

- Mật khẩu không nằm trong settings, log, CSV, báo cáo hay file debug (tool tự che bằng `***`).
- Settings nằm ở `data\settings.json` cạnh exe. Nếu thư mục đó không ghi được thì dùng `%LOCALAPPDATA%\MaintenanceTool`.
- ⚠️ **File backup cấu hình chứa thông tin nhạy cảm** (hash mật khẩu, SNMP community, khoá VPN…). Hãy cất thư mục
  kết quả ở nơi an toàn.
- Chỉ bỏ vào thư mục `drivers\` những file bạn tin tưởng, vì driver là mã Python chạy trong tool.

## 8. Trạng thái xác nhận trên thiết bị thật

Driver Cisco SG300/SG350 đã được kiểm thử tự động với **mô phỏng** giao diện (mock HTTPS). Các selector cho thiết bị thật
vẫn là **dự đoán** (đánh dấu `confirmed: false`). Khi tool dùng tới, `run.log` và báo cáo sẽ cảnh báo *UNCONFIRMED*.
Quy trình xác nhận trên SG350/SG300 thật: [docs/TESTING_SG300_SG350.md](docs/TESTING_SG300_SG350.md).

## 9. Mở rộng thêm thiết bị

Mỗi loại thiết bị là một **driver**, gồm `driver.py` và `selectors.yaml`. Bạn không cần build lại exe:

- Firmware đổi giao diện → đặt `drivers\cisco_sb\selectors.yaml` cạnh exe, chỉ chứa các key cần sửa.
- Thiết bị mới (FortiGate, Synology, QNAP, Omada, UniFi…) → chạy **Discovery** trên thiết bị thật, viết driver từ
  `drivers\_template`, đặt vào `drivers\<ten>\`, rồi chọn *Công cụ → Nạp lại drivers*.

Hướng dẫn chi tiết: [docs/ADDING_A_DEVICE.md](docs/ADDING_A_DEVICE.md).

## 10. Giới hạn & xử lý sự cố

| Hiện tượng | Nguyên nhân / cách xử lý |
|---|---|
| `Không khởi động được Edge/Chrome` | Chính sách công ty có thể tắt remote debugging (`RemoteDebuggingAllowed`). Thử chọn trình duyệt khác. Nếu vẫn không được, chép Chromium portable vào thư mục `browser\` cạnh exe |
| Antivirus chặn / exe khởi động chậm | Bản 1 file giải nén vào `%TEMP%` mỗi lần chạy. Hãy dùng bản thư mục (`onedir`) hoặc nhờ IT whitelist |
| `Thiết bị offline / port đóng` | kiểm tra IP/port, VPN, firewall |
| `Không tìm thấy trang` / `Không tìm thấy phần tử` | firmware khác giao diện: bật Debug, xem `debug\*.html`, chạy Discovery, sửa `selectors.yaml` |
| `File backup tải về không hợp lệ` | thiết bị trả về trang HTML thay cho file cấu hình; file được đổi tên `*.invalid` để kiểm tra |
| `Thiết bị yêu cầu mã OTP (MFA)` | nên dùng tài khoản local không có MFA cho bảo trì, hoặc tự nhập mã trong cửa sổ trình duyệt |

## 11. Dành cho developer

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt
$env:PYTHONPATH = "src"
.\.venv\Scripts\python -m maintenance_tool              # chạy GUI từ mã nguồn
.\.venv\Scripts\python -m pytest                        # unit + integration (mock HTTPS + Edge headless) + GUI
.\.venv\Scripts\python tools\demo_run.py --output out   # chạy thử toàn bộ với 2 switch mô phỏng
```

Mock switch để thử GUI: `.\.venv\Scripts\python tests\mock_devices\cisco_sb\server.py --variant sg350 --port 8443 --password <mật-khẩu-thử>`.
Đóng gói exe: xem [BUILD.md](BUILD.md). Kiến trúc: `src/maintenance_tool/core` (lõi, không phụ thuộc thiết bị),
`drivers/` (mỗi loại thiết bị một driver), `gui/` (PySide6), `reports/` (CSV/HTML/Excel), `i18n/` (Việt/Anh).
