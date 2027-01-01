# Dùng ClipCascade khi các máy ở xa nhau

Ngày viết: 29/12/2026. Sửa lại 30/12/2026.

**Đã chốt:** dùng máy Lightsail bạn đang có, 4 GB bộ nhớ, trước mắt để thử. Khi nhiều người dùng thì bạn nâng gói. Cách cài nằm trong `docs/v1/server/HUONG_DAN_LIGHTSAIL.md`. Chưa ai cài gì lên máy đó, và chỉ cài khi bạn đồng ý.

## Máy chủ cần gì

- 1 nhân, 2 GB RAM, 25 GB ổ đĩa trở lên, Ubuntu LTS, có địa chỉ IPv4 riêng. 1 GB RAM có thể chạy được nhưng chưa thử.
- Dung lượng truyền mỗi tháng: một tệp 1 GB đi qua máy chủ tốn khoảng 2 GB (1 GB vào, 1 GB ra). Gói 1 TB mỗi tháng tương đương khoảng 500 GB tệp.
- Một tên để có HTTPS: tên miền của bạn, hoặc tên miễn phí gắn với địa chỉ IP. Dùng tên miễn phí thì đổi máy chủ là đổi địa chỉ.

## Các cách đã so sánh trước khi chọn Lightsail

Chưa tra được giá và cấu hình hiện tại vì tài khoản này tắt tìm kiếm web. Cột giá chỉ là mức mình nhớ, bạn cần xem lại trên trang của nơi thuê.

| Cách | Giá mỗi tháng (chưa kiểm tra) | Được gì | Đổi lại |
|---|---|---|---|
| VPS đặt ở Việt Nam | khoảng 100.000 đến 250.000 đ | Gần nhất khi mọi người ở Việt Nam, trả bằng tiền Việt, không phụ thuộc cáp quốc tế | Chất lượng khác nhau nhiều giữa các nơi, người dùng ở nước ngoài chậm hơn |
| VPS đặt ở Singapore | khoảng 6 đến 12 USD | Dễ tạo, dễ hủy, thường tính theo giờ | Chậm hơn khi cáp quốc tế gặp sự cố, cần thẻ thanh toán quốc tế |
| VPS châu Âu giá rẻ | khoảng 4 đến 6 EUR | Nhiều dung lượng truyền | Xa Việt Nam nên bấm gì cũng trễ hơn, tệp lớn qua 4G chậm |
| Gói miễn phí của các hãng lớn | 0 | Không tốn tiền | Khó đăng ký, có thể bị thu hồi, không nên dựa vào |
| Tailscale, không thuê gì | 0 cho cá nhân, theo mình nhớ | Máy nối thẳng với nhau, không giới hạn tệp, không có gì mở ra Internet | Mỗi máy phải cài và đăng nhập thêm một app, không tạo được link cho người ngoài, máy tính ở nhà phải bật |

Máy chủ thuê hơn Tailscale ở hai điểm: luôn bật nên hai máy không cần cùng lúc có mặt ở nhà, và tạo được link cho người chưa cài app.


## An toàn khi máy chủ mở ra Internet

| Việc | Cách làm |
|---|---|
| Đường truyền | Chỉ HTTPS, chứng chỉ tự gia hạn. Cổng 8080 không mở ra ngoài |
| Tài khoản | Tắt tự đăng ký. Chỉ quản trị viên tạo tài khoản |
| Thử mật khẩu | Đã có khóa tạm khi sai nhiều lần. Phía sau proxy, máy chủ chỉ tin địa chỉ IP do chính proxy đó gửi |
| Nội dung | Bật mã hóa đầu cuối thì máy chủ không đọc được chữ, ảnh, tên tệp và nội dung tệp. Máy chủ vẫn biết ai gửi, lúc nào, nặng bao nhiêu |
| Tệp đi qua | Tệp gửi giữa hai máy không ghi xuống ổ đĩa của máy chủ |
| Tệp trong link | Mã hóa ngay trên máy gửi, khóa nằm trong link và không gửi lên máy chủ. Tự xóa khi hết hạn hoặc đủ lượt tải |
| Lạm dụng | Chỉ người có tài khoản mới tạo được link. Có giới hạn dung lượng mỗi tệp, mỗi tài khoản và cả ổ đĩa. Có nút xóa mọi link |
| Cập nhật | Hệ điều hành tự cài bản vá. App cập nhật bằng một lệnh, sao lưu cơ sở dữ liệu trước |

Mật khẩu phải dài và riêng: tài khoản chưa chuyển sang khóa mới thì khóa mã hóa vẫn tính từ mật khẩu (PRE-03).

## Chức năng nên thêm, theo thứ tự

Danh sách này là đề xuất của mình. Tab Chia sẻ đã làm lại theo ba ảnh bạn gửi: ghép hai máy trực tiếp bằng mã.

| # | Chức năng | Vì sao |
|---|---|---|
| 1 | Đăng nhập điện thoại bằng mã QR | Bước khó nhất lúc bắt đầu là gõ địa chỉ và mật khẩu. Đã có trong 3.11.0 |
| 2 | Gửi khi máy kia đang tắt: máy chủ giữ tệp đã mã hóa tối đa 24 giờ | Ở xa thì hai máy ít khi cùng bật |
| 3 | Link tải có hạn cho tệp hoặc đoạn chữ, thêm vào tab Chia sẻ (tab ghép hai máy bằng mã đã có trong 3.11.0) | Người nhận mở lúc nào cũng được, không cần hai máy cùng bật |
| 4 | Gửi tiếp khi mạng đứt giữa chừng | Mạng 4G hay ngắt, tệp lớn không phải gửi lại từ đầu |
| 5 | Link nhận tệp: người khác gửi tệp cho bạn qua trình duyệt | Nhận ảnh, tài liệu mà không cần nhắn qua app khác |
| 6 | Gửi cả thư mục | Hiện phải nén trước |
| 7 | Báo có bản mới | Ai cũng dùng cùng bản, ít lỗi lệch bản |

Việc 2, 3 và 5 cần máy chủ luôn bật. Việc 1, 4, 6, 7 làm được ngay.
