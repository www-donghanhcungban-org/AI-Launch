# AI-Launch

Ứng dụng Windows để mở dự án trong Ubuntu/WSL và chạy lệnh AI coding hoặc lệnh phát triển do bạn tự đặt.

## Tải về cho Windows

| Tệp | Cách dùng |
| --- | --- |
| **[AI-Launch-Windows.zip](downloads/AI-Launch-Windows.zip)** | Tải về, chọn **Extract All**, mở thư mục `AI-Launch`, rồi chạy `AI-Launch.exe`. Có hướng dẫn tiếng Việt đi kèm. |
| **[AI-Launch.exe](downloads/AI-Launch.exe)** | File chạy trực tiếp cho Windows 10/11 x64. |

Trên trang tệp của GitHub, dùng nút **Download raw file** hoặc **View raw** để tải.

## Bắt đầu

1. Đặt file `.exe` ở một thư mục cố định và nhấp đúp để mở.
2. Bấm **Mở lối tắt** ở giữa để bung cụm tổ ong, rồi chọn ô **Cài đặt**. Thêm hoặc chỉnh sửa dự án và nhập đường dẫn thật trong Ubuntu.
3. Chọn bản WSL, hoặc để trống để ưu tiên Ubuntu chạy trên WSL 2. Nếu không tìm thấy Ubuntu WSL 2, ứng dụng dùng bản WSL mặc định.
4. Bật **Hiện trên màn hình chính** và chọn cách mở. Mặc định lối tắt mở terminal trong repo. Bạn cũng có thể chọn lệnh mặc định, VS Code hoặc thư mục.
5. Lưu dự án và dùng **Kiểm tra** để xác nhận đường dẫn. Bấm **Màn hình chính** hoặc Esc để trở về các lối tắt.

Mỗi trang hiển thị tối đa năm repo và ô Cài đặt. Cụm tự thu lại sau 10 giây hoặc khi bạn bấm ô giữa lần nữa hay nhấn Esc. Nếu đang dùng bàn phím để chọn một ô, cụm đợi đến khi bạn rời lối tắt. Dùng Tab để chọn, Enter hoặc Space để mở. Từ màn hình chính, Ctrl+K mở tìm kiếm và N mở form thêm dự án.

Ba dự án ban đầu **X-Templates**, **X-Working** và **Agent Desktop** là mẫu. Trong Ubuntu, chạy `pwd` tại thư mục dự án để lấy đường dẫn chính xác.

## Clone repo vào WSL

1. Mở tổ ong, chọn **Cài đặt → Clone repo** và dán URL Git HTTPS hoặc SSH.
2. Chọn bản WSL và kiểm tra đường dẫn đích. AI-Launch gợi ý tên thư mục theo URL và thư mục bạn đặt trong Cài đặt. Hãy chọn đường dẫn chưa tồn tại.
3. Bấm **Clone repo**. Sau khi tải xong, kiểm tra thông tin đã điền rồi bấm **Lưu dự án** nếu muốn thêm lối tắt tổ ong.

Cài Git trong bản WSL đã chọn. Với repo riêng tư, kết nối cần dùng thông tin xác thực HTTPS hoặc khóa SSH đã thiết lập trong bản WSL đó. Hãy dán URL Git thông thường, không kèm mã truy cập.

Với repo dùng Git LFS, chạy `git lfs pull` trong thư mục đã clone để tải nội dung của các tệp LFS.

## 12 theme trong bản 1.1.0

Bấm nút bảng màu trên thanh trên cùng, hoặc vào **Cài đặt → Giao diện**. Chọn một ô để xem trước toàn bộ không gian ngay, rồi bấm **Lưu cài đặt**. Nút **Hủy**, phím Escape hoặc đóng cửa sổ cài đặt trả về theme đã lưu.

| Nhóm | Theme |
| --- | --- |
| Tối | Mint, Midnight, Ocean, Forest, Violet, Rose, Ember, Graphite |
| Sáng | Cloud, Pearl, Sakura, Sand |

Theme được lưu cùng cấu hình, giữ nguyên khi mở lại ứng dụng và đi theo file xuất/nhập JSON. Cấu hình cũ tiếp tục dùng Mint. Lựa chọn này thay đổi giao diện AI-Launch; cửa sổ Windows Terminal dùng theme riêng của Terminal.

## Chức năng

- Giao diện tiếng Việt với 12 theme sáng/tối, thẻ xem trước và màu/biểu tượng riêng cho dự án.
- Thêm, sửa, nhân bản, xóa, tìm kiếm và ghim dự án yêu thích.
- Nhiều lệnh tùy chỉnh cho mỗi dự án; lựa chọn lệnh mặc định.
- Mở Windows Terminal/console, thư mục WSL hoặc VS Code.
- Tạo shortcut Desktop, giữ terminal mở sau khi lệnh kết thúc.
- Kiểm tra môi trường, xuất/nhập cấu hình JSON và sao lưu cấu hình trước khi sửa.

Danh sách dự án hiển thị dạng bảng: mỗi hàng là một dự án, mỗi cột là một lệnh. Bấm biểu tượng để khởi chạy đúng lệnh; dùng dấu sao hoặc menu ở cuối hàng để quản lý dự án. Khi bảng rộng hơn cửa sổ, cuộn ngang để xem các lệnh còn lại.

Trong **Cài đặt**, chọn thư mục mặc định cho dự án mới, ví dụ `~`, `~/projects` hoặc `/home/liend`. Ứng dụng điền sẵn đường dẫn này khi thêm dự án; các dự án đã lưu không bị thay đổi. `~` là thư mục home của người dùng trong bản WSL được chọn.

Các CLI được sử dụng phải được cài và thiết lập trong bản WSL bạn chọn. Kết quả thật của lệnh hiển thị trong terminal; phần terminal trong giao diện là bản xem trước.

## Yêu cầu và cơ chế chạy

- Windows 10/11 x64, Ubuntu/WSL và Bash.
- .NET Framework 4.x cùng `csc.exe` của Framework trên Windows.
- Edge được ưu tiên để mở cửa sổ app; có phương án dự phòng cho Chrome hoặc trình duyệt mặc định.
- Windows Terminal được ưu tiên; chế độ Tự động có thể dùng console.

File portable chứa bootstrap Windows native cùng mã C# và giao diện. Lần đầu mở, bootstrap trích xuất thành phần vào `%LOCALAPPDATA%\AI-Launch`, biên dịch backend bằng .NET Framework trên máy, rồi mở ứng dụng. Những lần sau dùng bản đã biên dịch. Không tải runtime hoặc yêu cầu quyền quản trị.

Cấu hình nằm tại `%APPDATA%\AI-Launch\config.json`; bản sao trước lần chỉnh sửa nằm tại `config.backup.json`. Các terminal đã mở tiếp tục chạy khi đóng AI-Launch.

## Mã nguồn và build

| Thư mục | Nội dung |
| --- | --- |
| `backend/` | C#/.NET Framework: cấu hình, HTTP cục bộ, WSL và shortcut |
| `ui/` | HTML/CSS/JavaScript, không dùng CDN |
| `bootstrap/` | Bootstrap native Windows x64 |
| `scripts/` | Build và kiểm tra native/Windows |
| `tests/` | Kiểm thử hành vi Bash trích từ nguồn C# |
| `downloads/` | File `.exe` và `.zip` để tải ngay |
| `docs/` | Hướng dẫn tiếng Việt và thông tin kiểm chứng |

Build file portable trên Linux có Python 3, GCC và GNU binutils:

```bash
python3 scripts/build_native.py --output dist/AI-Launch.exe
python3 scripts/test_native.py
python3 -m unittest discover -s tests -p 'test_shell_templates.py' -v
```

Build trực tiếp backend trên Windows:

```bat
scripts\build-windows.cmd
```

Kết quả là `dist/windows/AILaunch.App.exe` và thư mục `ui` đi kèm. Bộ kiểm thử tích hợp dùng PowerShell 7:

```powershell
./scripts/test-windows.ps1
```

Workflow **Build and verify** kiểm tra bản portable trên Linux và biên dịch/kiểm tra API ứng dụng trên Windows. Workflow không thực thi lệnh dự án, không tạo shortcut và không cần WSL hoạt động.

## Tình trạng kiểm chứng

Bản **1.1.0** đã vượt qua [quy trình kiểm tra trên GitHub Actions](https://github.com/www-donghanhcungban-org/AI-Launch/actions/runs/46544055148): cấu trúc PE và tệp nhúng, 5 tình huống khởi động với WinAPI mô phỏng, 9 kiểm thử Bash và kiểm tra cú pháp JavaScript. Trên Windows, backend đã biên dịch thành công và vượt qua **13 kiểm tra**; chính file EXE tải về vượt qua **15 kiểm tra**, gồm lần mở đầu, mở lại từ bộ nhớ đệm và giữ theme sau khi khởi động lại. Giao diện trình duyệt và luồng WSL với dự án thật vẫn cần kiểm tra trên môi trường Windows tương ứng. Bản này chưa có chữ ký số Authenticode.

Xem [hướng dẫn đầy đủ](docs/HUONG-DAN.html) và [thông tin kiểm chứng](docs/VERIFICATION.json).

## Giấy phép

[MIT](LICENSE.txt).
