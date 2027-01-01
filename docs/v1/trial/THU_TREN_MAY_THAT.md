# Danh sách thử bản 3.14.0 trên máy thật

Danh sách này gồm cả phần của bản 3.13.0 mà bạn chưa thử, nên chỉ cần dùng một danh sách. Mục quan trọng đứng trước. Ghi Đạt hoặc điều bạn thấy.

"Ở khay" nghĩa là: bấm chuột phải vào biểu tượng ClipCascade cạnh đồng hồ của máy tính. Nếu không thấy biểu tượng, bấm mũi tên nhỏ cạnh đồng hồ.

## Thử trước (20 phút)

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 1 | Cập nhật theo phần đầu của `HUONG_DAN_CAI.md`: máy chủ, app Windows, rồi app Android | Không máy nào hỏi mật khẩu. Lịch sử, mục đã ghim và mẫu câu vẫn còn. Chép ở máy này dán được ở máy kia | |
| 2 | Tắt Wi-Fi và 4G của điện thoại, chờ 3 phút. Trên máy tính mở **Gửi tệp…**, chọn điện thoại ở phần **Đang tắt, máy chủ giữ giúp tối đa 24 giờ**, chọn một ảnh rồi bấm **Gửi**. Sau đó bật lại Wi-Fi | Máy tính ghi đang chờ điện thoại bật lên. Có Wi-Fi thì ảnh tự về điện thoại, và máy tính báo đã nhận | |
| 3 | Trên máy tính đang chạy máy chủ: mở **Gửi tệp…**, chọn **Tạo link tải…**, chọn một tệp, bấm **Tiếp** rồi **Tạo link**. Xong thì bấm **Xem link**, **Sao chép link** và mở link trong Chrome trên chính máy đó | Trang hiện đúng tên tệp và dung lượng. Bấm **Tải về** thì tệp mở được. App ghi rõ link này chỉ mở được trên máy này | |
| 4 | Ở khay chọn **Link của tôi…**, bấm **Tạo link nhận tệp…** rồi **Tạo link**. Mở link đó trong Chrome trên cùng máy, chọn một tệp, bấm **Gửi** | App báo **Có người gửi tệp cho bạn**. Chưa bấm **Nhận** thì chưa có gì trong thư mục tải xuống. Bấm **Nhận** thì tệp về và mở được | |
| 5 | Ghim một câu trong lịch sử trên máy tính, rồi mở tab **Lịch sử** trên điện thoại | Vài giây sau câu đó có trên điện thoại, ghi **Đã ghim**. Dán thử trên điện thoại vẫn ra thứ bạn chép trước đó | |
| 6 | Nhấn Win+Shift+S chụp một đoạn có chữ tiếng Việt. Mở lịch sử, bấm chuột phải vào ảnh, chọn **Lấy chữ từ ảnh…** rồi **Sao chép**. Sau đó tìm trong lịch sử một từ có trong ảnh, gõ không dấu | Chữ đúng gần hết và dán được trên điện thoại. Tìm thấy lại ảnh đó | |
| 7 | Đăng xuất trên điện thoại. Trên máy tính chọn **Thêm điện thoại…**, trên điện thoại bấm **Quét mã** | Hai máy hiện cùng số. Bấm **Cho vào** là điện thoại vào và đồng bộ chạy luôn | |

Bạn cần app trên máy tính đăng nhập vào `http://localhost:8080` để làm mục 3 và 4. Dùng link với người ở xa thì phải chờ máy chủ có `https://`, ví dụ trên Lightsail.

## Khi có thời gian

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 8 | Trên máy tính, ở khay chọn **Thoát** nhưng vẫn giữ cửa sổ máy chủ. Từ điện thoại gửi một thư mục cho máy tính, rồi mở lại app trên máy tính | Điện thoại ghi máy chủ đang giữ tệp. Mở app là thư mục tự về, đủ tệp bên trong | |
| 9 | Làm lại mục 2, nhưng bấm **Hủy gửi** trước khi bật Wi-Fi | Điện thoại có mạng lại cũng không nhận được tệp đó | |
| 10 | Tạo một link tải chỉ cho 1 lượt, tải một lần rồi mở lại link. Tạo link khác rồi bấm **Xóa** ở **Link của tôi…** | Cả hai link đều báo không còn dùng được | |
| 11 | Trên điện thoại mở **Gửi tệp**, bấm **Link của tôi** | Màn hình vừa khổ, chữ không bị cắt. Với máy chủ ở nhà, app nói link cần máy chủ có HTTPS | |
| 12 | Ghim một ảnh trên điện thoại | Ảnh có trong lịch sử trên máy tính, đã ghim và không bị xoay ngang | |
| 13 | Bỏ ghim câu ở mục 5 trên điện thoại | Máy tính cũng bỏ ghim. Câu đó vẫn còn trong lịch sử của cả hai máy | |
| 14 | Tắt Wi-Fi của điện thoại. Ghim một câu trên máy tính và một câu khác trên điện thoại, rồi bật Wi-Fi lại | Khi có mạng, cả hai máy có đủ hai câu đã ghim | |
| 15 | Chụp một tờ giấy in bằng điện thoại cầm dọc, bấm **Chia sẻ**, chọn ClipCascade để gửi sang máy tính. Trên máy tính, lấy chữ từ ảnh đó | Ảnh đứng thẳng, đọc được phần lớn chữ. Ảnh mờ hoặc nghiêng nhiều thì sai nhiều hơn | |
| 16 | Ở khay chọn **Tạm dừng**, 5 phút, rồi chờ hết giờ mà không bấm gì | Đồng bộ tự chạy lại | |
| 17 | Tắt bộ phát Wi-Fi một phút rồi bật lại | App trên điện thoại và máy tính tự nối lại trong khoảng một phút. Nếu máy chủ có địa chỉ mới thì app báo địa chỉ đó | |
| 18 | Làm lại mục 7, nhưng trên máy tính bấm **Không phải máy của tôi**. Sau đó quét một mã QR khác, ví dụ mã trên bao bì | Lần đầu điện thoại báo bị từ chối. Với mã lạ, app nói đây không phải mã của ClipCascade và quét tiếp | |
| 19 | Ghép ở tab **Chia sẻ**, gửi một ảnh và một tệp lớn từ điện thoại sang Chrome. Trên Chrome tự tay bấm **Nhận** | Tệp về máy tính và mở được | |
| 20 | Tắt màn hình điện thoại 30 phút rồi chép trên máy tính | Mở điện thoại là dán được | |
| 21 | Cho máy tính ngủ 10 phút rồi mở lại | App tự kết nối lại | |
| 22 | Chép mật khẩu từ trình quản lý mật khẩu thật của bạn | Không sang điện thoại, không thấy trong lịch sử | |
| 23 | Xem app ở cỡ hiển thị Windows 125% hoặc 150%, nếu bạn dùng cỡ đó | Chữ nét, không bị cắt | |

## Để sau cùng

Đây là phần khóa mới. Không muốn thử thì bỏ qua, app vẫn chạy như cũ.

**Chú ý:** chỉ làm khi mọi máy của bạn đã có bản 3.14.0 và các mục trên đã ổn. Máy còn bản cũ hơn 3.13.0 sẽ báo sai mật khẩu dù bạn gõ đúng. Đọc phần "Khóa mới" trong `HUONG_DAN_CAI.md` và sao lưu trước.

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 24 | Sao lưu xong, ở khay chọn **Chuyển sang khóa mới…** và đặt mật khẩu mới | Máy tính báo tài khoản đã dùng khóa mới và vẫn đồng bộ. Điện thoại báo cần đăng nhập lại | |
| 25 | Trên điện thoại bấm **Đăng nhập lại**, quét mã hoặc gõ mật khẩu mới. Rồi chép hai chiều, gửi một tệp và ghim một câu | Tất cả chạy như trước. Lịch sử và mục đã ghim vẫn còn | |

Không cần thử lại những gì đã đạt trên máy thật ở bản 3.12.0: gửi tiếp khi rớt mạng, gửi cả thư mục, giữ riêng một lần chép, mẫu câu, làm sạch link, đăng xuất từ xa, tự tìm máy chủ, ghép hai máy để chia sẻ, hủy khi đang gửi, tự chạy lại sau khi cập nhật, nút gửi nhanh và tìm trong lịch sử.
