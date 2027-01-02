# Danh sách thử bản 3.16.0 trên máy thật

Danh sách này thay cho danh sách của bản 3.14.0. Nó gồm cả phần của bản 3.13.0 và 3.14.0 mà bạn chưa thử, nên chỉ cần cài bản 3.15.0 và dùng một danh sách này. Mục quan trọng đứng trước. Ghi Đạt hoặc điều bạn thấy.

"Ở khay" nghĩa là: bấm chuột phải vào biểu tượng ClipCascade cạnh đồng hồ của máy tính. Nếu không thấy biểu tượng, bấm mũi tên nhỏ cạnh đồng hồ.

## Thử trước (25 phút)

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 1 | Cập nhật theo phần đầu của `HUONG_DAN_CAI.md`: máy chủ, app Windows, rồi app Android | Không máy nào hỏi mật khẩu. Lịch sử, mục đã ghim và mẫu câu vẫn còn. Chép ở máy này dán được ở máy kia | |
| 2 | Mở Notepad, gõ vài chữ và để con trỏ ở đó. Nhấn Ctrl+Alt+H, chọn một mục bằng phím mũi tên rồi nhấn Enter. Làm lại với Ctrl+Enter | Với Enter, nội dung vào thẳng Notepad, đúng chỗ con trỏ. Với Ctrl+Enter thì app chỉ chép | |
| 3 | Trên máy tính chép câu "Mã OTP của bạn là 482913". Mở lịch sử trên cả hai máy. Trên máy tính, bấm chuột phải vào mục đó và chọn **Hiện**. Trên điện thoại, bấm hình con mắt | Dán trên điện thoại vẫn ra câu đó. Lịch sử hai máy chỉ ghi **Có thể là mã OTP**, dấu chấm, và còn mấy phút thì tự xóa. Bấm xem thì nội dung hiện ra | |
| 4 | Tắt Wi-Fi và 4G của điện thoại, chờ 3 phút. Trên máy tính mở **Gửi tệp…**, chọn điện thoại ở phần **Đang tắt, máy chủ giữ giúp tối đa 24 giờ**, chọn một ảnh rồi bấm **Gửi**. Sau đó bật lại Wi-Fi | Máy tính ghi đang chờ điện thoại bật lên. Có Wi-Fi thì ảnh tự về điện thoại, và máy tính báo đã nhận | |
| 5 | Ghim một câu trong lịch sử trên máy tính, rồi mở tab **Lịch sử** trên điện thoại | Vài giây sau câu đó có trên điện thoại, ghi **Đã ghim**. Dán thử trên điện thoại vẫn ra thứ bạn chép trước đó | |
| 6 | Nhấn Win+Shift+S chụp một đoạn có chữ tiếng Việt. Trong lịch sử trên máy tính, bấm chuột phải vào ảnh, chọn **Lấy chữ từ ảnh…**. Trên điện thoại, bấm dấu ba chấm cạnh chính ảnh đó, chọn **Lấy chữ từ ảnh**, sửa một chỗ rồi bấm **Sao chép chữ**. Sau đó tìm trong lịch sử một từ có trong ảnh, gõ không dấu | Hai máy đều đọc đúng gần hết, có đủ dấu. Chữ vừa sao chép dán được trên máy tính. Tìm thấy lại ảnh đó | |
| 7 | Trên máy tính đang chạy máy chủ: mở **Gửi tệp…**, chọn **Tạo link tải…**, chọn một tệp, bấm **Tiếp**, **Tạo link**, **Xem link**, **Sao chép link**. Mở link trong Chrome trên chính máy đó. Rồi ở khay chọn **Link của tôi…**, **Tạo link nhận tệp…**, mở link này trong Chrome và gửi một tệp | Link tải hiện đúng tên tệp, bấm **Tải về** thì tệp mở được. Với link nhận, app báo **Có người gửi tệp cho bạn**. Bấm **Nhận** rồi tệp mới về máy | |
| 8 | Đăng xuất trên điện thoại. Trên máy tính chọn **Thêm điện thoại…**, trên điện thoại bấm **Quét mã** | Hai máy hiện cùng số. Bấm **Cho vào** là điện thoại vào và đồng bộ chạy luôn | |

Bạn cần app trên máy tính đăng nhập vào `http://localhost:8080` để làm mục 7. Dùng link với người ở xa thì phải chờ máy chủ có `https://`, ví dụ trên Lightsail.

## Khi có thời gian

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 9 | Tắt màn hình điện thoại 30 phút, rồi chép trên máy tính. Lần khác, cho máy tính ngủ 10 phút rồi mở lại | Mở điện thoại là dán được. App trên máy tính tự kết nối lại | |
| 10 | Tắt bộ phát Wi-Fi một phút rồi bật lại | App trên điện thoại và máy tính tự nối lại trong khoảng một phút. Nếu máy chủ có địa chỉ mới thì app báo địa chỉ đó | |
| 11 | Trong lịch sử, bấm **Ảnh** ở hàng lọc rồi bấm **Tất cả**. Xóa một mục và bấm **Hoàn tác** ngay. Xóa lại và chờ 10 giây. Làm trên cả hai máy | Lọc chỉ còn ảnh. Hoàn tác đưa mục về đúng chỗ cũ. Sau 10 giây thì mục mất hẳn | |
| 12 | Chép lại câu ở mục 3 trên máy tính. Bấm chuột phải vào mục đó, chọn **Không phải nội dung nhạy cảm**. Chờ hơn 10 phút, không dùng mục đó | Trên máy tính, câu đó hiện rõ và vẫn còn. Trên điện thoại, mục bị che đã tự mất | |
| 13 | Ở khay vào **Nội dung tôi chép**, **Nội dung có thể nhạy cảm**, chọn **Không gửi, không lưu**. Chép câu ở mục 3, rồi mở menu ở khay và chọn **Vẫn gửi nội dung vừa chép**. Xong thì đổi lại như cũ | Lúc đầu điện thoại không nhận được, lịch sử không có mục mới, và app báo một lần. Sau khi chọn **Vẫn gửi nội dung vừa chép** thì dán được trên điện thoại | |
| 14 | Ở khay chọn **Phím tắt…**. Ở ô **Mở lịch sử sao chép**, nhấn Ctrl+C, rồi nhấn Ctrl+Alt+J. Bỏ chọn **Nhấn Enter trong lịch sử là dán luôn** và làm lại mục 2 | Ctrl+C bị từ chối và phím cũ giữ nguyên. Ctrl+Alt+J mở lịch sử ngay, không phải mở lại app. Enter giờ chỉ chép | |
| 15 | Trên máy tính, ở khay chọn **Thoát** nhưng vẫn giữ cửa sổ máy chủ, chờ 3 phút. Từ điện thoại gửi một thư mục cho máy tính, rồi gửi thêm một tệp và bấm **Hủy gửi** ở tệp đó. Mở lại app trên máy tính | Điện thoại ghi máy chủ đang giữ. Mở app là thư mục tự về, đủ tệp bên trong. Tệp đã hủy không về | |
| 16 | Chụp một tờ giấy in bằng điện thoại cầm dọc, bấm **Chia sẻ**, chọn ClipCascade rồi bấm **Mọi thiết bị của tôi, qua bảng nhớ tạm** nếu app hỏi. Ảnh nằm trong lịch sử của cả hai máy. Lấy chữ từ ảnh đó trên máy tính. Trên điện thoại cũng lấy chữ, lần đầu bấm **Dừng** khi app đang đọc, lần sau để app đọc xong | Ảnh đứng thẳng, đọc được phần lớn chữ. Ảnh mờ hoặc nghiêng nhiều thì sai nhiều hơn. Bấm **Dừng** thì app về lịch sử và đồng bộ vẫn chạy. Ghi lại điện thoại đọc mất mấy giây | |
| 17 | Ghim một ảnh trên điện thoại. Bỏ ghim câu ở mục 5, cũng trên điện thoại | Máy tính có ảnh đó, đã ghim và không bị xoay ngang. Câu kia bỏ ghim trên cả hai máy nhưng vẫn còn trong lịch sử | |
| 18 | Tắt Wi-Fi của điện thoại. Ghim một câu trên máy tính và một câu khác trên điện thoại, rồi bật Wi-Fi lại | Khi có mạng, cả hai máy có đủ hai câu đã ghim | |
| 19 | Chép mật khẩu từ trình quản lý mật khẩu thật của bạn | Không sang điện thoại, không thấy trong lịch sử | |
| 20 | Tạo một link tải chỉ cho 1 lượt, tải một lần rồi mở lại link. Tạo link khác rồi bấm **Xóa** ở **Link của tôi…** | Cả hai link đều báo không còn dùng được | |
| 21 | Trên điện thoại mở **Gửi tệp**, bấm **Link của tôi** | Màn hình vừa khổ, chữ không bị cắt. Với máy chủ ở nhà, app nói link cần máy chủ có HTTPS | |
| 22 | Ghép ở tab **Chia sẻ**, gửi một ảnh và một tệp lớn từ điện thoại sang Chrome. Trên Chrome tự tay bấm **Nhận** | Tệp về máy tính và mở được | |
| 23 | Ở khay chọn **Tạm dừng**, 5 phút, rồi chờ hết giờ mà không bấm gì | Đồng bộ tự chạy lại | |
| 24 | Làm lại mục 8, nhưng trên máy tính bấm **Không phải máy của tôi**. Sau đó quét một mã QR khác, ví dụ mã trên bao bì | Lần đầu điện thoại báo bị từ chối. Với mã lạ, app nói đây không phải mã của ClipCascade và quét tiếp | |
| 25 | Ở khay vào **Trợ giúp**, chọn **Tạo tệp báo lỗi…** rồi **Lưu…**. Trên điện thoại, ở cuối **Cài đặt** bấm **Tạo tệp báo lỗi** rồi **Lưu tệp**. Đọc hai tệp | Không tệp nào có thứ bạn đã chép, tên tài khoản, địa chỉ máy chủ hay tên tệp của bạn. Thấy có thì đừng gửi tệp cho ai và báo lại | |
| 26 | Xem các cửa sổ của app ở cỡ hiển thị Windows 125% hoặc 150%, nếu bạn dùng cỡ đó | Chữ nét, không bị cắt | |

## Để sau cùng

Đây là phần khóa mới. Không muốn thử thì bỏ qua, app vẫn chạy như cũ.

**Chú ý:** chỉ làm khi mọi máy của bạn đã có bản 3.15.0 và các mục trên đã ổn. Máy còn bản cũ hơn 3.13.0 sẽ báo sai mật khẩu dù bạn gõ đúng. Đọc phần "Khóa mới" trong `HUONG_DAN_CAI.md` và sao lưu trước.

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 27 | Sao lưu xong, ở khay chọn **Chuyển sang khóa mới…** và đặt mật khẩu mới | Máy tính báo tài khoản đã dùng khóa mới và vẫn đồng bộ. Điện thoại báo cần đăng nhập lại | |
| 28 | Trên điện thoại bấm **Đăng nhập lại**, quét mã hoặc gõ mật khẩu mới. Rồi chép hai chiều, gửi một tệp và ghim một câu | Tất cả chạy như trước. Lịch sử và mục đã ghim vẫn còn | |

## Nếu bạn có iPhone

Danh sách `THU_TREN_IPHONE.md` thử trang web trên iPhone. Không bắt buộc, và chỉ làm được sau khi máy chủ có địa chỉ `https://`.

Không cần thử lại những gì đã đạt trên máy thật ở bản 3.12.0: gửi tiếp khi rớt mạng, gửi cả thư mục, giữ riêng một lần chép, mẫu câu, làm sạch link, đăng xuất từ xa, tự tìm máy chủ, ghép hai máy để chia sẻ, hủy khi đang gửi, tự chạy lại sau khi cập nhật, nút gửi nhanh và tìm trong lịch sử.
