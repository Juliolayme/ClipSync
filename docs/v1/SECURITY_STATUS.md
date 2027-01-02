# Tình trạng an toàn

Cập nhật ngày 02/01/2027 cho bản dùng thử 3.16.0. So với bản 3.15.0, bản này đổi giao diện của trang web và app Android. "Đã sửa" nghĩa là có test chạy qua trên GitHub Actions. Phần nào đã thử tay thì có ghi.

| Mã | Vấn đề | Tình trạng |
|---|---|---|
| PRE-01 | Mật khẩu admin mặc định `admin123` | Đã sửa |
| PRE-02 | Thông tin đăng nhập nằm trong tệp không mã hóa trên máy tính | Đã sửa trên Windows. macOS và Linux dùng chung mã, chưa thử với kho mật khẩu thật |
| PRE-03 | Khóa mã hóa tính thẳng từ mật khẩu | Có cách sửa từ bản 3.13.0, nhưng từng tài khoản phải tự chuyển sang khóa mới. Chưa chuyển thì vẫn như cũ |
| PRE-06 | Đổi mật khẩu không hỏi mật khẩu cũ | Đã sửa |
| NET-01 | Người lạ gửi dữ liệu thật chậm làm máy chủ ngừng trả lời | Đã sửa từ bản 3.14.0. Bản 3.13.0 trở xuống không được mở ra Internet |
| WIN-07 | Chép ảnh nhiều lần từ Excel và Word | Đạt trên máy thật với bản 3.9.0 (29/12/2026): 5 trên 5 lần ở mỗi ứng dụng |
| BLK-01 | Giấy phép GPL-3.0 | Còn mở, cần luật sư |

## Đã sửa

**PRE-01.** Máy chủ mới tự tạo mật khẩu admin ngẫu nhiên. Máy chủ cũ còn dùng `admin123` thì đồng bộ vẫn chạy, nhưng mọi chức năng quản trị bị chặn cho tới khi đổi mật khẩu. Viết đường dẫn kiểu `/%61dmin/…` không còn vượt qua được. Thử sai quá nhiều lần thì phải chờ, và tên bịa nhận câu trả lời giống tên thật. Test: `Pre01DefaultAdminSecurityTests`, `SignInLockTests`.

**PRE-02.** Thông tin đăng nhập nằm trong kho mật khẩu của máy. Thông tin cũ được chuyển sang một lần và app báo cho bạn. Không có kho thì app hỏi trước khi lưu vào tệp. Test: `test_v1_credentials.py`, trên Windows dùng Credential Manager thật.

**PRE-03.** Khóa mới là một khóa ngẫu nhiên cho mỗi tài khoản, và dò mật khẩu chậm hơn hàng nghìn lần. App không tự chuyển, vì mọi máy phải đăng nhập lại và máy còn bản cũ hơn 3.13.0 sẽ báo sai mật khẩu. Bản thiết kế và phần mã đã được soát riêng thêm một lần. Xem `KEYS.md`. Test: `AccountKeyTests`, `scripts/v1/e2e/keys_check.py`. Chưa thử trên máy thật.

**PRE-06.** Phải nhập đúng mật khẩu cũ, sai 5 lần thì chờ 15 phút, đổi xong thì các phiên cũ bị đăng xuất. Test: `Pre06PasswordChangeSecurityTests`.

**NET-01.** Kết nối chậm chỉ được chiếm tối đa một nửa số chỗ của máy chủ, và mỗi địa chỉ chỉ được một phần trong đó, nên người khác vẫn vào được. Test: `SlowVisitorsTests`, với 600 kết nối chậm cùng lúc.

## Những phần mới có từ bản 3.11.0

| Phần | Điều cần biết |
|---|---|
| Tệp máy chủ giữ, link tải, link nhận | Mã hóa ngay trên máy gửi, máy chủ không đọc được. Khóa của link nằm sau dấu `#`, không gửi lên máy chủ. Ai có link đều dùng được link. Tệp người lạ gửi chỉ về máy khi bạn bấm **Nhận**. Phần này đã được thử tấn công riêng, và các lỗi tìm thấy đã sửa. Test: `HeldFilesServerTests`, `HeldLinksServerTests` |
| Chia sẻ bằng mã | Hai bên so một số trước khi gửi. Test: `ShareAttackTests` |
| Tự tìm máy chủ | Máy chủ phải chứng minh trước rồi app mới gửi phiên đăng nhập. Chỉ bật trong mạng nhà |
| Mã OTP, số thẻ, khóa | Bị che trong lịch sử và tự xóa sau 10 phút. Mặc định vẫn gửi sang máy khác, đổi được. App nhận ra qua cách viết nên có lúc bỏ sót. Mật khẩu đứng riêng thì không nhận ra |
| Lấy chữ từ ảnh | Đọc ngay trên máy, trong một tiến trình riêng. Trên Android, tiến trình này không có mạng và không mở được tệp của app. Chữ có thể nhạy cảm thì không lưu |
| Dán ngay | Chỉ sau khi bạn bấm Enter, và chỉ khi bảng nhớ tạm đúng là mục bạn chọn. App không theo dõi bàn phím |
| Tệp báo lỗi | Chỉ gồm những mục và từ có trong danh sách cho phép. App không gửi đi đâu. Test cài sẵn bí mật vào mọi chỗ rồi kiểm tra không cái nào lọt ra |
| Giao diện mới | Không thêm quyền, không thêm thư viện. Bộ chữ nằm sẵn trong app và máy chủ, không tải từ nơi khác. Trang đăng nhập nhớ tên vừa gõ khi bạn gõ sai mật khẩu, chỉ trong thẻ đang mở và chỉ đến khi vào được |
| Trang web trên iPhone | Không thêm quyền nào. Chia sẻ và link chỉ chạy trên HTTPS |

## Còn mở

- **Khóa mới chưa ai dùng trên máy thật.** Tài khoản chưa chuyển thì độ an toàn vẫn phụ thuộc vào mật khẩu. Tài khoản mới cũng theo cách cũ, cho tới khi bật `CC_NEW_ACCOUNTS_WITH_OWN_KEY`.
- **Máy chủ chưa từng chạy trên Internet thật.** Bộ cài Lightsail mới thử trên máy Ubuntu của GitHub.
- **Bản dùng thử ký bằng khóa công khai của mẫu dự án.** Trước khi phát hành phải có khóa ký riêng, xem `PHAT_HANH.md`.
- **Bản Android có quyền đọc nhật ký.** Tắt sẵn, chỉ ai tự thiết lập mới dùng. Giữ hay bỏ là lựa chọn của chủ dự án, xem `ANDROID_BACKGROUND.md`.
- **BLK-01.** Câu hỏi về giấy phép dành cho luật sư. Tài liệu này không đưa ý kiến pháp lý.

## Quay về bản cũ

- Về bản trước 3.15.0: bản cũ hiện rõ các mục đang bị che, nhưng vẫn tự xóa chúng sau 10 phút.
- Về bản trước 3.13.0: tài khoản đã chuyển sang khóa mới không đăng nhập được, trừ khi người quản lý đặt mật khẩu mới hoặc dùng bản sao lưu.
- Về bản chưa biết kho mật khẩu (trước v1): bản đó hỏi đăng nhập rồi lại lưu vào tệp không mã hóa. Cài lại bản mới thì app chuyển sang kho lần nữa.

## Giới hạn đã biết

- Dữ liệu cũ của tệp DATA có thể còn sót trên ổ đĩa hoặc trong bản sao lưu. Nếu lo người khác từng đọc tệp này, bạn đổi mật khẩu.
- Địa chỉ `http://` trong mạng nhà không chống được người đứng giữa hai máy. Muốn chống thì cần https.
- Máy chủ không đọc được nội dung, nhưng biết ai gửi, lúc nào và nặng bao nhiêu. Trang web do máy chủ đưa ra, nên gõ mật khẩu trên trang là tin máy chủ đó.
- Kho mật khẩu không chặn được chương trình độc hại chạy bằng chính tài khoản của bạn trên máy.
- Máy bị tắt đúng lúc đang lưu có thể để lại một mục thừa trong kho. Đăng nhập không bị ảnh hưởng.
- Đăng xuất từ xa không xóa được lịch sử và khóa cũ trên máy đó. Mất máy thì đổi mật khẩu.
- Máy chủ đếm số lần thử sai theo địa chỉ người gọi, và chỉ tin địa chỉ do proxy của chính nó ghi. Nhiều proxy nối nhau, hoặc proxy ở nơi khác, thì đặt `CC_TRUSTED_PROXIES`. Test: `IpAddressResolverTests`, `SignInAddressTests`.
