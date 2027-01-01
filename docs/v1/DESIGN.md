# Quy ước giao diện dùng chung

Ba nơi (máy tính, Android, web) dùng chung bảng màu, cách gọi tên và giọng văn dưới đây.

## Màu

| Tên | Nền sáng | Nền tối | Dùng cho |
|---|---|---|---|
| bg | `#f4f6f9` | `#11151c` | nền trang |
| surface | `#ffffff` | `#1a202a` | thẻ, ô |
| inset | `#f7f9fc` | `#151b24` | ô nhập |
| hover | `#edf2f8` | `#242e3c` | dòng đang trỏ |
| text | `#263244` | `#e2e8f2` | chữ chính |
| muted | `#5b6a7f` | `#9caac0` | chữ phụ |
| border | `#dce3ed` | `#303c4e` | viền |
| accent | `#2866c4` | `#3472d0` | nút chính, chữ trên nút màu trắng |
| link | `#2563b8` | `#91baff` | liên kết |
| ok | `#1a7f4b` | `#4cc38a` | đã kết nối |
| warn | `#9a5b00` | `#f0b429` | đang kết nối lại |
| danger | `#b42318` | `#ff8a80` | lỗi, xóa |

Bo góc 10, khoảng cách theo bội số của 4. Chữ thường 14, chữ phụ 12, tiêu đề 20. Vùng chạm trên điện thoại cao ít nhất 48dp. Mỗi màn hình chỉ có một nút màu accent. Không dùng emoji thay cho biểu tượng.

## Ngôn ngữ

Tự chọn theo ngôn ngữ của máy: tiếng Việt nếu máy dùng tiếng Việt, còn lại tiếng Anh. Có chỗ đổi trong cài đặt. Mọi chuỗi nằm trong một tệp cho mỗi nền tảng, và có test bắt lỗi thiếu khóa giữa hai ngôn ngữ.

| English | Tiếng Việt |
|---|---|
| Clipboard | Bảng nhớ tạm |
| Clipboard history | Lịch sử sao chép |
| Sync | Đồng bộ |
| Sign in / Sign out | Đăng nhập / Đăng xuất |
| Server address | Địa chỉ máy chủ |
| Username / Password | Tên đăng nhập / Mật khẩu |
| Encryption | Mã hóa |
| Connected / Reconnecting / Stopped | Đã kết nối / Đang kết nối lại / Đã dừng |
| Copy / Pin / Unpin / Delete / Clear all | Sao chép / Ghim / Bỏ ghim / Xóa / Xóa tất cả |
| From this device / From another device | Từ máy này / Từ thiết bị khác |
| Send clipboard | Gửi nội dung vừa chép |
| Advanced settings | Cài đặt nâng cao |
| Settings | Cài đặt |
| Search | Tìm kiếm |
| New version / Check now | Bản mới / Kiểm tra ngay |
| Later / Skip this version | Để sau / Bỏ qua bản này |
| Open download page | Mở trang tải |
| Pause / Resume sync (starting it after a stop is "Start sync") | Tạm dừng / Tiếp tục đồng bộ (sau khi dừng hẳn là "Bật đồng bộ") |
| Only on this device / Arrived while paused | Chỉ trên máy này / Nhận khi tạm dừng |
| Snippets / Save as snippet | Mẫu câu / Lưu thành mẫu câu |
| Clean link / Copy clean link | Làm sạch link / Chép link sạch |
| All / Text / Links / Images / Pinned (the filter) | Tất cả / Chữ / Link / Ảnh / Đã ghim |
| Deleted. Undo | Đã xóa. Hoàn tác |
| May be a one-time code / card number / secret key | Có thể là mã OTP / số thẻ / khóa bí mật |
| Show / Hide again / Not sensitive | Hiện / Ẩn lại / Không phải nội dung nhạy cảm |

Giọng văn: câu ngắn, xưng hô "bạn", không từ chuyên môn. Câu báo lỗi nói chuyện gì xảy ra rồi nói cách sửa, ví dụ "Sai tên đăng nhập hoặc mật khẩu. Kiểm tra lại rồi thử lần nữa."

## Lịch sử sao chép

- Mục mới nhất ở trên, mục ghim luôn nằm trên cùng. Chép lại nội dung đã có thì mục cũ lên đầu, không tạo mục trùng.
- Tìm kiếm bỏ qua hoa thường và dấu tiếng Việt, `đ` khớp `d`.
- Giữ tối đa 1.000 mục chưa ghim trên máy tính, 500 trên điện thoại, và 30 ngày. Mục ghim không tự xóa.
- Nội dung có thể nhạy cảm chỉ hiện tên loại và dấu chấm, tự xóa sau 10 phút nếu không ghim.
- Xóa một mục thì có 8 giây để hoàn tác. Xóa tất cả thì hỏi trước, không hoàn tác được.
- Lưu chữ và ảnh. Tệp nhận về vẫn tải như cũ, chưa vào lịch sử.
- Bấm một mục là chép lại, và nội dung đó được đồng bộ như khi bạn vừa chép.
- Có công tắc tắt lịch sử. Tắt thì hỏi có xóa luôn mục cũ không.
