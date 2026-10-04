# Kiểm thử trên Cisco SG350 / SG300 thật

Driver `cisco_sb` đã qua kiểm thử tự động với giao diện **mô phỏng**. Các selector cho thiết bị thật vẫn là dự đoán
(`confirmed: false` trong `selectors.yaml`), nên cần xác nhận theo thứ tự dưới đây trước khi chạy hàng loạt.
Mỗi bước đều chỉ đọc hoặc tải file về. Bạn tự nhập mật khẩu trong tool.

## Chuẩn bị

- Một SG350 (và sau đó một SG300) đang truy cập được qua HTTPS từ máy chạy tool.
- Tài khoản quản trị web (level 15), **không** có phiên đăng nhập web nào khác đang mở (thiết bị giới hạn số phiên).
- Bật *Debug mode* trong tool.

## Bước 1 – Discovery (không đăng nhập bằng driver)

*Công cụ → Discovery…* → nhập IP → Loại: **Chưa có driver – tôi sẽ tự đăng nhập** → *Bắt đầu*.
Đăng nhập trong cửa sổ trình duyệt → *Tiếp tục* → mở và bấm *Chụp trang hiện tại* ở từng trang:

1. Dashboard (hoặc Getting Started trên SG300)
2. Status and Statistics → System Summary
3. SG350: Administration → File Management → **File Operations**. SG300: Administration → File Management → **Download/Backup Configuration/Log**
   (chỉ mở trang để chụp, **không bấm Apply**)

*Kết thúc & lưu ZIP*, sau đó tự đăng xuất trên thiết bị nếu cần. Gửi file ZIP (sau khi đã xem lại nội dung) để đối chiếu
và sửa `selectors.yaml`.

## Bước 2 – Đăng nhập + Dashboard

Chỉ chọn tác vụ *Chụp màn hình Dashboard* (bỏ các tác vụ khác) → chọn thiết bị → **Chạy thử 1 thiết bị**.
Kiểm tra: đăng nhập thành công, `01_Dashboard.png` đúng trang, đăng xuất thành công (xem `run.log`).

## Bước 3 – System Information + thông tin thiết bị

Bật thêm *System Information* và *Thu thập thông tin*. Kiểm tra `02_System_Information.png`, và model / firmware /
serial / hostname trong `result.json`.

## Bước 4 – Sao lưu Running Configuration

Bật *Sao lưu cấu hình: Running*. Kiểm tra `03_Running-Config.cfg` mở được bằng Notepad và là file cấu hình thật.
Trong `run.log`, các dòng `AUDIT POST` chỉ được là đăng nhập, lệnh backup và đăng xuất.
Nếu cần, làm tiếp với *Startup* / *Cả hai*.

## Bước 5 – Batch nhỏ, rồi làm lại với SG300

Chạy 2–3 switch bằng **BẮT ĐẦU BẢO TRÌ**. Sau đó lặp lại bước 1–5 với một SG300.

## Selector cần xác nhận

| Key | Dự đoán hiện tại |
|---|---|
| `login.username` | `input[name='userName']` hoặc nhãn *User Name* |
| `login.submit` | nút *Log In* |
| `login.success` / `nav.logout` | link *Logout* ở header |
| `login.failure` | thông báo *Authentication failed / invalid user name or password* |
| `nav.dashboard` | menu *Dashboard* (SG300: *Getting Started*) |
| `nav.system_info` | *Status and Statistics › System Summary* |
| `nav.backup_sg350` | *Administration › File Management › File Operations* |
| `nav.backup_sg300` | *Administration › File Management › Download/Backup Configuration/Log* |
| `backup.sg350.*` | radio *Backup File*, *Running/Startup Configuration*, *HTTP/HTTPS*, nút *Apply* |
| `backup.sg300.*` | radio *via HTTP/HTTPS*, Save Action *Backup* (không phải *Download*), nút *Apply* |
| `identity_fields.*` | *System Description*, *Software/Firmware Version*, *Serial Number*, *Host Name*, *System Uptime* |

Sửa nhanh không cần build lại: tạo `drivers\cisco_sb\selectors.yaml` cạnh exe, chỉ ghi các key cần đổi.
Ví dụ, nếu ô đăng nhập có `name="username"`:

```yaml
login:
  username:
    - {by: css, value: "input[name='username']"}
```

## Gửi lại khi có lỗi

- File ZIP của Discovery
- `run.log` và thư mục `debug\` của thiết bị lỗi (đã được xoá mật khẩu; hãy xem lại vì có thể chứa hostname/IP)
- **Không** gửi file backup cấu hình
