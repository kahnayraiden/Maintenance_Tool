# Thêm một loại thiết bị mới (Firewall, NAS, Controller…)

Lõi của tool (GUI, chạy batch, trình duyệt, báo cáo, an toàn) **không phụ thuộc thiết bị**. Mỗi dòng thiết bị là một
**driver** gồm hai file:

```text
drivers\<ten_driver>\driver.py        # class kế thừa WebDriverBase: tên, trang cần chụp, cách backup
drivers\<ten_driver>\selectors.yaml   # cách tìm ô đăng nhập, menu, nút… (sửa được mà không đụng code)
```

Đặt thư mục này cạnh `MaintenanceTool.exe` rồi chọn *Công cụ → Nạp lại drivers*. Không cần build lại exe.

## Quy trình

1. **Thu thập giao diện**: *Công cụ → Discovery…*, chọn *Chưa có driver – tôi sẽ tự đăng nhập*. Đăng nhập trong cửa sổ
   trình duyệt rồi bấm *Tiếp tục*. Mở lần lượt từng trang cần thiết (dashboard, system info, trang backup…) và bấm
   *Chụp trang hiện tại* ở mỗi trang, cuối cùng bấm *Kết thúc*. Kết quả là `Discovery_<ip>_<thời gian>.zip`, gồm:
   - `pages\NN_*\page.json`: danh sách menu/link (text, href) và các ô form (name, id, label) của từng frame
   - `pages\NN_*\frames\*.html`: HTML từng frame (đã xoá mật khẩu); `aria_*.yaml`: cây accessibility
   - `network.jsonl`: các request (URL không kèm giá trị query, không body, không cookie). Rất hữu ích để tìm API backup
2. **Tạo driver**: chép `drivers\_template` thành `drivers\<ten>` rồi sửa `id`, `display_name`, `category`,
   `default_port`, `evidence_pages`, `backup_options` trong `driver.py`.
3. **Viết selectors.yaml** dựa trên pack. Đánh dấu `confirmed: false` cho những gì chưa chắc.
4. **Chạy thử**: thêm thiết bị với *Loại* = driver mới, bật *Debug*, bấm *Chạy thử 1 thiết bị*. Nếu lỗi, xem `debug\*.html`
   và `run.log` (dòng `found by …` / `UNCONFIRMED`). Sửa rồi chạy lại.
5. Chạy ổn trên thiết bị thật thì đổi `confirmed: false` thành `true` (hoặc xoá dòng đó). Driver có thể được đưa vào
   bản build chính thức (`src/maintenance_tool/drivers/<ten>/` + thêm vào `BUILTIN_MODULES` trong `drivers/registry.py`).

## Cú pháp selectors.yaml

Mỗi key là một **danh sách chiến lược**. Tool thử lần lượt từ trên xuống, trong **mọi frame**, và dùng phần tử
*hiển thị* đầu tiên khớp.

| `by` | Ví dụ | Ghi chú |
|---|---|---|
| `css` | `{by: css, value: "input[name='username']"}` | CSS selector |
| `label` | `{by: label, value: 'User Name'}` | ô input theo nhãn `<label>` |
| `text` | `{by: text, value: '/log ?out/i'}` | chữ hiển thị |
| `role` | `{by: role, role: button, name: '/^\s*login\s*$/i'}` | theo vai trò accessibility |
| `menu` | `{by: menu, path: ['System', 'Config', 'Backup']}` | bấm lần lượt các mục menu (chỉ điều hướng) |
| `url` | `{by: url, value: '/ng/system/config/backup'}` | mở URL tương đối theo địa chỉ thiết bị |
| `xpath`, `placeholder`, `title`, `alt` | | ít dùng |

- Giá trị dạng `'/regex/flags'` là biểu thức chính quy (`i` = không phân biệt hoa/thường). Dùng **nháy đơn** để `\s` giữ nguyên.
- `frame: <tên hoặc một phần URL>` giới hạn chiến lược vào một frame.
- Chỉ cần viết những key bạn thay đổi: file override **gộp** vào file gốc.

Các key mà `WebDriverBase` dùng sẵn:

| Key | Dùng cho |
|---|---|
| `detect.title`, `detect.text`, `detect.url` | tự nhận dạng loại thiết bị (Loại = Tự nhận dạng) |
| `login.username`, `login.password`, `login.submit` | đăng nhập |
| `login.success` / `login.failure` / `login.mfa` / `login.password_change` | nhận biết kết quả đăng nhập |
| `popups.dismiss` | đóng banner/popup sau đăng nhập (chỉ nút vô hại: Later, Close…) |
| `nav.<page_id>` + `ready.<page_id>` | mở trang cần chụp và chờ nội dung tải xong |
| `nav.logout` | đăng xuất |
| `identity_fields.model/firmware/hostname/serial/mac/hardware/uptime` | nhãn trên trang system info |
| `backup.validate` | file backup tải về phải khớp một trong các mẫu này |

## API của driver (`WebDriverBase`)

| Thuộc tính / hàm | Ý nghĩa |
|---|---|
| `id`, `display_name`, `vendor`, `category`, `default_port`, `aliases` | mô tả driver |
| `evidence_pages` | các trang cần chụp. `dashboard` và `system_info` vào cột chuẩn của báo cáo, id khác là *ảnh bổ sung* |
| `backup_options` | nguồn backup (`running`, `startup`…), tên file, đuôi file, tham số phụ nếu có |
| `supports_inventory` + `collect_inventory()` | controller (Omada/UniFi): danh sách AP/switch/gateway được quản lý |
| `login(creds)`, `logout()`, `dismiss_popups()` | mặc định chạy theo YAML; override khi cần logic riêng (vd login 2 bước) |
| `plan_evidence(selected, extras)` | override để nhân trang theo từng site (controller nhiều site) |
| `open_evidence(target)`, `capture(target, path)` | mở trang và chụp (mặc định: `navigate` + `ready`, chụp viewport) |
| `identify()` | model/firmware/serial…, mặc định đọc bảng label/giá trị trên trang system info |
| `backup(option, dest_dir)` | viết riêng cho từng thiết bị (xem template) |
| Hàm tiện ích | `find`, `try_find`, `fill`, `click(…, allow=…)`, `navigate`, `download`, `validate_backup`, `read_kv_table`, `api_get`, `settle` |

### Quy tắc an toàn khi viết driver

- Chỉ bấm qua `self.click(...)`. Bộ lọc sẽ chặn nhãn *Apply/Save/Reboot/Delete/Restore/Upgrade/Update/Reset…*.
  Muốn bấm nút có nhãn "nguy hiểm" (vd **Apply** ở trang backup) thì phải truyền `allow=` khớp **chính xác** nhãn đó,
  và phải **kiểm tra form** (radio/checkbox) ngay trước khi bấm (xem `drivers/cisco_sb/adapters.py`).
- Không điền, không bấm bất cứ thứ gì làm thay đổi cấu hình thiết bị. Nếu trang backup có tuỳ chọn *restore/upload*,
  hãy kiểm tra để chắc chắn nó **không** được chọn.
- Không ghi log giá trị mật khẩu; `fill(..., secret=True)` cho ô mật khẩu.
- Gặp OTP/CAPTCHA thì raise `MfaRequired`, không tìm cách vượt qua.

## Ghi chú cho các thiết bị dự kiến

Các ghi chú dưới đây chỉ là định hướng; menu và selector thật phải lấy từ Discovery pack.

| Driver | Loại | Port | Chụp | Backup | Lưu ý |
|---|---|---|---|---|---|
| `fortigate` | firewall | 443 (hay đổi 8443/10443) | Dashboard Status, System Information, HA, FortiGuard/License | Admin menu → Configuration → Backup → Local PC (`.conf`); dự phòng REST API qua phiên đăng nhập | disclaimer trước/sau login, wizard lần đầu, FortiToken, VDOM (scope global) |
| `synology_dsm` | nas | 5001 | Storage Manager, Info Center, HDD/SSD | Control Panel → Update & Restore → Configuration Backup (`.dss`) | login 2 bước, 2FA, popup cập nhật DSM |
| `qnap_qts` | nas | 443 / 8080 | Dashboard, System Status, Storage & Snapshots | Control Panel → System → Backup/Restore → Backup System Settings (`.bin`) | giao diện dạng cửa sổ/iframe, 2-step verification |
| `omada` | controller | 8043 (software) / 443 (OC200/OC300) | Global dashboard, Site dashboard, Devices theo site | Settings → Maintenance → Backup & Restore (`.cfg`) | nhiều site (`plan_evidence`), API cần CSRF token, nên dùng tài khoản local |
| `unifi` | controller | 443 (UniFi OS) / 8443 (self-hosted) | Dashboard, System info, UniFi Devices theo site | Settings → System → Backups → Download (`.unf`) | giao diện đổi theo phiên bản Network app; SSO UI.com có MFA nên dùng tài khoản local |
