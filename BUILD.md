# Build – MaintenanceTool.exe

Build trên máy dev. Máy chạy tool (máy công ty) **không cần** Python, Node.js hay quyền Administrator.

## Yêu cầu máy build

- Windows 10/11 64-bit
- Python 3.14 (cài từ python.org hoặc Python install manager, cài cho riêng user là đủ, không cần admin)
- Internet để `pip` tải thư viện lần đầu
- Edge hoặc Chrome (để chạy integration test)

## Build

```powershell
powershell -ExecutionPolicy Bypass -File .\build.ps1              # build cả hai kiểu
powershell -ExecutionPolicy Bypass -File .\build.ps1 -Mode onedir # chỉ bản thư mục
```

`build.ps1` lần lượt: tạo `.venv` (nếu chưa có) → cài `requirements*.txt` → chạy unit test → tạo icon → PyInstaller
→ chép README, docs, examples và `drivers\_template` vào bản phát hành.

| Kết quả | Dùng khi |
|---|---|
| `dist\onefile\MaintenanceTool.exe` | cần một file duy nhất (spec §22). Mỗi lần chạy giải nén vào `%TEMP%`, nên khởi động chậm hơn |
| `dist\onedir\MaintenanceTool\MaintenanceTool.exe` | khởi động nhanh, ít bị antivirus/AppLocker chặn. Chép **cả thư mục** |

Chỉ dùng file trong `dist\`. Thư mục `build\` là file tạm của PyInstaller; exe nằm trong đó không chạy độc lập được.

Cả hai bản dùng Edge/Chrome có sẵn trên máy, không kèm trình duyệt. Playwright driver (`node.exe`) đã nằm sẵn trong bản build.

## Kiểm tra sau khi build

1. Chạy với quyền user thường (token đã bỏ quyền admin), kể cả khi bạn đang là admin trên máy build:

   ```powershell
   runas /trustlevel:0x20000 "dist\onedir\MaintenanceTool\MaintenanceTool.exe"
   ```

2. Chạy chế độ dòng lệnh với switch mô phỏng (mật khẩu thử truyền qua biến môi trường, không qua tham số):

   ```powershell
   $env:MT_PASSWORD = "<mật-khẩu-thử>"
   .\.venv\Scripts\python tests\mock_devices\cisco_sb\server.py --variant sg350 --port 8443 --password $env:MT_PASSWORD
   # ở cửa sổ khác:
   Start-Process -Wait -NoNewWindow dist\onedir\MaintenanceTool\MaintenanceTool.exe -ArgumentList "--cli --devices 127.0.0.1:8443 --type cisco_sb --username admin --headless --output out"
   ```

   Mã thoát `0` = tất cả thành công.

## Ghi chú

- UPX không được dùng: exe nén bằng UPX dễ bị antivirus báo nhầm hơn.
- File exe có version info (Product/File version lấy từ `src/maintenance_tool/__init__.py`).
- Nếu chính sách công ty chặn điều khiển Edge/Chrome (`RemoteDebuggingAllowed`), đặt một bản Chromium portable
  vào `browser\` cạnh exe. Ở chế độ *Tự động*, tool sẽ thử bản này sau Edge và Chrome.
- Đổi tên sản phẩm/exe: sửa `name=` trong `MaintenanceTool.spec`.
