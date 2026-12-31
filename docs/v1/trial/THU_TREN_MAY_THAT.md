# Danh sách thử bản 3.12.0 trên máy thật

Mất khoảng 35 phút, chưa tính hai mục phải chờ. Ghi Đạt hoặc điều bạn thấy. Kết quả nào bạn đã thử ở bản trước thì vẫn tính. Ít thời gian thì thử mục 1 đến 3 và mục 12.

"Ở khay" nghĩa là: bấm chuột phải vào biểu tượng ClipCascade cạnh đồng hồ của máy tính. Nếu không thấy biểu tượng, bấm mũi tên nhỏ cạnh đồng hồ.

## Mới trong bản này

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 1 | Đang gửi một tệp lớn giữa hai máy, tắt Wi-Fi của điện thoại 20 giây rồi bật lại | Hai máy hiện đang chờ mạng rồi tự gửi tiếp, tệp mở được | |
| 2 | Gửi một thư mục có thư mục con và tên tiếng Việt, cả hai chiều | Máy nhận có đúng thư mục đó | |
| 3 | Ở khay chọn **Tạm dừng**, 5 phút, rồi chép một câu. Sau đó làm vậy trên điện thoại với **Tạm dừng đồng bộ** | Máy kia không nhận câu đó. Hết 5 phút thì đồng bộ chạy lại | |
| 4 | Đang tạm dừng ở máy tính thì chép và gửi từ điện thoại | Câu đó nằm trong lịch sử của máy tính, thứ bạn đang chép không bị thay | |
| 5 | Ở khay vào **Nội dung tôi chép**, chọn **Không gửi lần chép tới** rồi chép hai lần | Lần đầu không sang điện thoại, lần sau có sang | |
| 6 | Cũng ở đó, mở **Chương trình không đồng bộ…**, thêm một chương trình rồi chép từ đó | Không sang điện thoại | |
| 7 | Mở lịch sử, chọn **Mẫu câu**, lưu một mẫu có `{ngày}` và `{tên}` rồi chép | App hỏi tên, cho xem trước, chép ra đúng | |
| 8 | Chép một link Facebook, YouTube hoặc Shopee rồi chọn **Làm sạch link** trong lịch sử | Link mới ngắn hơn và vẫn mở đúng trang | |
| 9 | Mở **Thiết bị đang đăng nhập…** ở khay, đăng xuất điện thoại | Khoảng 10 giây sau điện thoại báo **Đã bị đăng xuất**, lịch sử vẫn còn | |
| 10 | Mở máy chủ bằng **start-server.bat**. Đăng xuất trên điện thoại, đứng cùng Wi-Fi với máy chủ, chờ 10 giây | Màn hình đăng nhập hiện tên máy và địa chỉ. Địa chỉ đã có trong ô thì dòng đó ghi **đã điền sẵn**. Chưa có thì bấm vào là điền xong | |
| 11 | Tắt bộ phát Wi-Fi một phút rồi bật lại | Khi có mạng, app trên điện thoại và máy tính khác tự nối lại trong khoảng một phút. Nếu máy chủ nhận địa chỉ mới thì có một dòng báo địa chỉ đó | |

## Mã QR và tab Chia sẻ, có từ bản 3.11.0

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 12 | Đăng xuất trên điện thoại. Trên máy tính chọn **Thêm điện thoại…**, trên điện thoại bấm **Quét mã** | Hai máy hiện cùng số. Bấm **Cho vào** là điện thoại vào và đồng bộ chạy luôn | |
| 13 | Làm lại, nhưng trên máy tính bấm **Không phải máy của tôi** | Điện thoại báo bị từ chối, không vào được | |
| 14 | Quét một mã QR khác, ví dụ mã trên bao bì | App nói đây không phải mã của ClipCascade và quét tiếp | |
| 15 | Mở tab **Chia sẻ** trên điện thoại và **Chia sẻ với người khác…** trên máy tính, ghép bằng mã | Hai máy hiện cùng số, bấm đồng ý là nối được | |
| 16 | Trong lúc đang ghép: gửi một ảnh, một tệp lớn và một đoạn chữ, cả hai chiều | Người nhận bấm **Nhận** rồi tệp mới về, mở được | |
| 17 | Ghép lại bằng cách gõ 6 số thay vì quét | Máy gõ số cũng hỏi "Máy kia có hiện số này không?". Bấm **Đồng ý** ở máy thứ nhất và **Có** ở máy gõ số thì mới nối | |

## Còn lại từ các bản trước

| # | Việc thử | Mong đợi | Kết quả |
|---|---|---|---|
| 18 | Máy tính gửi tệp lớn sang điện thoại, đang gửi thì bấm **Hủy** trên điện thoại | Hai máy đều báo đã hủy, không còn tệp dở | |
| 19 | Cập nhật app khi đồng bộ đang bật | Đồng bộ tự chạy lại. Nếu điện thoại không cho, khoảng nửa phút sau có thông báo để bạn bấm | |
| 20 | Chép trên điện thoại rồi bấm **Gửi nội dung vừa chép** | Máy tính nhận đúng | |
| 21 | Trong **Cài đặt** của app trên điện thoại, bấm **Thêm nút**. Chép một câu, vuốt từ mép trên màn hình xuống rồi bấm nút đó | Báo đã gửi, máy tính nhận được | |
| 22 | Nhấn Ctrl+Alt+H trên bàn phím, gõ tìm không dấu, Enter | Mở nhanh, chép đúng mục | |
| 23 | Tắt màn hình điện thoại 30 phút rồi chép trên máy tính | Mở điện thoại là dán được | |
| 24 | Cho máy tính ngủ 10 phút rồi mở lại | App tự kết nối lại | |
| 25 | Chép mật khẩu từ trình quản lý mật khẩu thật của bạn | Không sang điện thoại, không thấy trong lịch sử | |
| 26 | Xem app ở cỡ hiển thị Windows 125% hoặc 150%, nếu bạn dùng cỡ đó | Chữ nét, không bị cắt | |

Đã đạt trên máy thật ở bản 3.10.0: chép ô Excel, gửi tệp hai chiều tới 1,5 GB, menu ở khay khi đang gửi.
