# Tình trạng an toàn của bản v1

Ngày ghi: 29/12/2026, nhánh `feat/v1-app` (phần sửa làm trên `feat/v1-security` rồi gộp vào). "Đã sửa" nghĩa là có test chạy qua trên GitHub Actions. Chưa ai thử tay trên máy thật.

| Mã | Vấn đề | Tình trạng |
|---|---|---|
| PRE-01 | Mật khẩu admin mặc định `admin123` | Đã sửa |
| PRE-02 | Thông tin đăng nhập nằm trong tệp không mã hóa trên máy tính | Đã sửa trên Windows. macOS và Linux dùng chung mã nhưng chưa thử với kho mật khẩu thật |
| PRE-06 | Đổi mật khẩu không hỏi mật khẩu cũ | Đã sửa từ trước, test vẫn qua |
| PRE-03 | Cách tạo khóa mã hóa từ mật khẩu | Còn mở |
| WIN-07 | Chép ảnh nhiều lần từ Excel và Word | Còn mở, cần thử tay |
| BLK-01 | Giấy phép GPL-3.0 | Còn mở, cần luật sư |

## Đã sửa

**PRE-01.** Máy chủ mới tự tạo mật khẩu admin ngẫu nhiên. Máy chủ cũ còn dùng `admin123` thì đồng bộ vẫn chạy, nhưng mọi chức năng quản trị bị chặn cho tới khi đổi mật khẩu.

- Lỗ hổng vừa đóng: viết đường dẫn kiểu `/%61dmin/register-user` từng vượt qua lớp chặn và tạo được tài khoản. Test tái hiện lỗi trên mã cũ ở lần chạy 52366352865 và qua trên mã mới ở lần chạy 52367810270 (`Pre01DefaultAdminSecurityTests`, Linux và Windows).
- Tệp chứa mật khẩu đầu tiên được khóa quyền khi còn trống rồi mới ghi, không đi theo liên kết tượng trưng. Thư mục không hỗ trợ phân quyền thì máy chủ dừng và nói cách xử lý.
- Thử sai quá nhiều lần thì trang web và các app báo còn bao nhiêu phút. Tên bịa nhận câu trả lời giống tên thật (`SignInLockTests`).

**PRE-02.** Thông tin đăng nhập nằm trong kho mật khẩu của máy theo mặc định. Thông tin cũ được chuyển sang một lần và app báo cho bạn. Lỗi giữa chừng thì tệp cũ còn nguyên. Không có kho thì app hỏi trước khi lưu vào tệp.

- Bằng chứng: `test_v1_credentials.py`, lần chạy 52367810243. Trên Windows, test dùng Credential Manager thật, có thông tin dài và có lỗi giữa chừng. Bản `ClipCascade.exe` cũng tự kiểm tra việc lưu và đọc lại.

**PRE-06.** Phải nhập đúng mật khẩu cũ, sai 5 lần thì chờ 15 phút, đổi xong thì các phiên cũ bị đăng xuất. Bằng chứng: `Pre06PasswordChangeSecurityTests`, 6 test, lần chạy 52367810270.

## Quay về bản app cũ

- Bản ngay trước v1 đọc được thông tin trong kho. Nếu thông tin quá dài nên đã chia nhiều mục, bản đó báo không đọc được và bạn đăng nhập lại.
- Bản cũ hơn, chưa biết dùng kho, sẽ hỏi đăng nhập rồi lại lưu vào tệp không mã hóa. Khi bạn cài lại v1, app chuyển sang kho lần nữa.
- Muốn đưa thông tin về tệp trước khi quay lại: tắt mục kho mật khẩu trong Cài đặt nâng cao rồi đăng nhập một lần.

## Còn mở

- **PRE-03.** Khóa mã hóa được tạo từ tên đăng nhập và mật khẩu, nên độ an toàn phụ thuộc vào mật khẩu. Đổi cách tạo khóa thì mọi thiết bị phải đổi cùng lúc, vì vậy cần một bản thiết kế riêng. Bản thiết kế nằm trong [KEYS.md](KEYS.md), đã có hai người phản biện. Máy chủ và trang web đã làm, app máy tính và Android chưa, nên hiện chưa tài khoản nào chuyển được.
- **WIN-07.** Cần một máy Windows có Excel và Word: chép ảnh hoặc biểu đồ 5 lần liên tiếp ở mỗi ứng dụng và xem máy kia nhận đủ không.
- **BLK-01.** Câu hỏi về giấy phép dành cho luật sư. Tài liệu này không đưa ý kiến pháp lý.

## Giới hạn đã biết

- Dữ liệu cũ của tệp DATA có thể còn sót trên ổ đĩa hoặc trong bản sao lưu. Nếu lo người khác từng đọc tệp này, bạn đổi mật khẩu.
- Địa chỉ `http://` trong mạng nhà không chống được người đứng giữa hai máy. App có hỏi máy chủ chứng minh trước khi gửi phiên đăng nhập (`GROUP3.md`), nhưng việc đó chỉ loại máy ở địa chỉ khác. Muốn chống cả người đứng giữa thì cần https.
- Kho mật khẩu không chặn được chương trình độc hại chạy bằng chính tài khoản của bạn trên máy.
- Máy bị tắt đúng lúc đang lưu có thể để lại một mục thừa trong kho. Đăng nhập không bị ảnh hưởng.
- Máy chủ đếm số lần thử sai theo địa chỉ người gọi. Địa chỉ ghi trong `X-Forwarded-For` chỉ được tin khi yêu cầu đi qua proxy trên chính máy đó, hoặc trong mạng riêng khi máy chủ đã được báo là đứng sau proxy. Máy chủ chỉ lấy phần mà proxy đó tự ghi. Nhiều proxy nối nhau, hoặc proxy ở nơi khác, thì đặt `CC_TRUSTED_PROXIES`. Bằng chứng: `IpAddressResolverTests`, `SignInAddressTests`.
