# Thử trang web trên iPhone

Không bắt buộc, và chỉ làm được sau khi máy chủ có địa chỉ `https://`. Chưa có thì bỏ qua danh sách này.

Mất khoảng 20 phút. Cần một iPhone, một máy tính có Chrome, và hai máy chung Wi-Fi. Ghi Đạt hoặc điều bạn thấy.

**Vì sao cần `https://`:** iPhone chỉ cho trang Chia sẻ mã hóa và nối hai máy trên địa chỉ đó. Mở bằng `http://192.168…` của máy chủ ở nhà thì trang chỉ hiện "Hãy mở trang này bằng https". Cách cài nằm trong `HUONG_DAN_LIGHTSAIL.md`, đi cùng gói máy chủ cho máy thuê. Máy chủ phải là bản 3.16.0, vì trang web có giao diện mới từ bản này.

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 1 | Mở `https://…/share` bằng Safari. Bấm nút Chia sẻ của Safari, chọn **Thêm vào MH chính**. Mở biểu tượng vừa có | Biểu tượng tên **Chia sẻ** và mở thẳng trang Chia sẻ, không đòi đăng nhập | |
| 2 | Mở trang Chia sẻ trên máy tính. Trên iPhone, mở app Camera, hướng vào mã QR rồi chạm link. Người ở máy tính bấm **Đồng ý** | Hai máy nối được. Ghi lại dòng dưới tên máy kia: "Đang nối thẳng" hay "Đang đi qua máy chủ" | |
| 3 | Từ máy tính gửi một ảnh, bấm **Nhận** trên iPhone | Safari hỏi có tải về không. Bấm xong, ảnh có trong app **Tệp**, mục **Tải về** | |
| 4 | Từ máy tính gửi ba ảnh một lượt. Trên iPhone bấm **Nhận**, rồi **Chọn chỗ lưu…** | Bảng của iPhone hiện ra. Lưu được cả ba vào **Tệp** hoặc app **Ảnh** | |
| 5 | Từ iPhone gửi một video chừng 200 MB và không chạm vào máy. Gửi lại lần nữa, giữa chừng sang app khác 20 giây rồi quay lại | Lần đầu màn hình không tự tắt. Lần sau tệp tự đi tiếp và mở được trên máy tính | |
| 6 | Gõ một tin nhắn, cầm dọc rồi cầm ngang. Bấm đúp nhanh vào một nút | Trang không tự phóng to, không có gì bị cắt | |
| 7 | Làm lại mục 2 và 3 từ biểu tượng ở màn hình chính, nối bằng 6 số. Rồi gửi link Chia sẻ qua Zalo và mở link đó ngay trong Zalo | Trang nói tệp chưa lưu, bấm **Chọn chỗ lưu…** thì lưu được và trang không bị mất | |
| 8 | Trên máy tính tạo một link tải và một link nhận, mở cả hai trên iPhone. Rồi chọn **Thêm điện thoại…** và quét mã bằng app Camera | Tải được, gửi được. Trang của mã nói chưa có app cho iPhone và chỉ sang Chia sẻ, không mời cài app Android | |

Quan trọng nhất là mục 2, 3, 4 và 7. Ghi thêm đời máy và bản iOS, ví dụ iPhone 13, iOS 18.
