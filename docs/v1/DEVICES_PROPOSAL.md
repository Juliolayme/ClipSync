# Đề xuất: danh sách "Thiết bị đang đăng nhập"

Ngày viết: 30/12/2026. **Đã làm** theo đúng T1 đến T6, thêm danh sách trong app máy tính và app Android. Quyết định khi làm: D140 đến D148. Cách dùng địa chỉ mới: `ClipCascade_Server/API.md`, mục "Signed-in devices".

Lúc viết đề xuất, người đăng nhập bằng mã QR hiện chỉ có "Đăng xuất khỏi mọi thiết bị", không bỏ riêng được một máy, ví dụ khi mất điện thoại.

**Máy chủ đang biết:** mỗi lần đăng nhập là một dòng trong cơ sở dữ liệu, có lúc đăng nhập, lúc dùng gần nhất và chủ tài khoản. Nó cũng biết máy nào đang kết nối, và đã có sẵn cách ngắt riêng một lần đăng nhập (`LiveWebSocketService.disconnectLogin`).
**Chưa biết:** tên và loại máy. Lúc quét mã QR và lúc nối phần gửi tệp, máy có báo tên, nhưng máy chủ không giữ lại cùng lần đăng nhập.

| # | Đề xuất | Lý do | Cách khác |
|---|---|---|---|
| T1 | Trang web có mục "Thiết bị đang đăng nhập": tên, loại máy, đăng nhập lúc nào, dùng gần nhất, đang kết nối hay không. Máy đang xem ghi "Máy này" và đứng đầu | Đủ để nhận ra máy lạ | Đặt trong app: phải làm hai lần, để sau |
| T2 | Lưu tên và loại máy vào phiên đăng nhập khi quét mã QR, và cập nhật mỗi khi máy nối phần gửi tệp. Trình duyệt thì ghi loại ngắn gọn như "Chrome trên Windows" | Không cần sửa app hay thêm bảng. Máy cũ tự có tên ở lần kết nối sau | Chưa có tên thì ghi "Thiết bị chưa rõ tên" |
| T3 | Nút "Đăng xuất máy này" hỏi lại một lần, xóa phiên đó và ngắt mọi kết nối của nó ngay. Mã QR mà máy đó đang mở cũng hết dùng | Máy kia thấy "Cần đăng nhập lại" như khi đổi mật khẩu | Không đề xuất đổi |
| T4 | Danh sách dùng mã riêng cho từng dòng, không bao giờ đưa ra mã phiên. Chỉ thấy và bỏ được máy của chính mình | Ai có mã phiên là vào được tài khoản | Không đề xuất đổi |
| T5 | Không hiện địa chỉ IP ở bản đầu | Phần lớn người dùng không đọc được, lại là dữ liệu riêng tư | Hiện khi bấm "Chi tiết" |
| T6 | Câu hỏi lại nói rõ: máy bị đăng xuất vẫn giữ lịch sử và khóa mã hóa cũ. Mất máy thì nên đổi mật khẩu nữa | Đăng xuất từ xa không xóa được dữ liệu trên máy kia | Xóa từ xa: phải sửa app, và không chắc khi máy tắt mạng |

**Địa chỉ mới:** `GET /my-devices`, `DELETE /my-devices/{mã}` (kèm mã CSRF như các yêu cầu khác). Không đổi giao thức đồng bộ, không thêm thư viện.
**Khối lượng:** máy chủ và trang web, kèm test. Hai chế độ lưu phiên (trong cơ sở dữ liệu, trong bộ nhớ) đều phải chạy.
**Bạn đã chọn:** làm cả, và T5 không hiện địa chỉ IP.
