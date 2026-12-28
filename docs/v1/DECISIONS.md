# Nhật ký quyết định

Mỗi dòng là một lựa chọn PM đã chốt thay chủ dự án, lý do và cách đổi lại.

| # | Ngày | Quyết định | Lý do | Muốn đổi lại thì |
|---|---|---|---|---|
| D1 | 28/12/2026 | Xây tiếp trên mã ClipCascade đang chạy, không viết lại theo bộ đặc tả v2.2 | Phần đồng bộ đã chạy trên máy thật. Bộ v2.2 tự ghi là chưa được bắt đầu code sản phẩm khi còn điểm chặn pháp lý và mã hóa. | Bộ v2.2 vẫn nguyên trong `docs/phase2-spec` |
| D2 | 28/12/2026 | Tính năng mới chính là lịch sử clipboard | Đây là khoảng trống lớn nhất so với nhu cầu hằng ngày, và chính bảng đối chiếu của dự án ghi là còn thiếu | Tắt bằng công tắc trong app |
| D3 | 28/12/2026 | Lịch sử chỉ nằm trên từng máy, không gửi lên server | Riêng tư hơn và không phải đổi giao thức | Để dành cho bản sau |
| D4 | 28/12/2026 | Chỉ dùng thư viện dự án đã có, chưa thêm thư viện mới | Chủ dự án từng dặn hỏi trước khi thêm hoặc đổi thư viện | Có đề xuất nào sẽ gom lại hỏi một lần |
| D5 | 28/12/2026 | Làm trên nhánh `feat/v1-app`, tách từ `feat/gate2-credentials` tại `3f4d9bf` | Agent khác vẫn có thể đang đẩy code lên nhánh kia. Nhánh riêng tránh ghi đè. | Xóa nhánh là hết, các nhánh khác không đổi |
| D6 | 28/12/2026 | Không mở rộng cách đọc clipboard nền trên Android bằng quyền đọc log, Shizuku hoặc cửa sổ ẩn | Trái chính sách Google Play và trái dặn dò trước đây | Không đề xuất đổi |
| D7 | 28/12/2026 | Khi admin còn dùng mật khẩu `admin123`, máy chủ chặn trang quản trị theo đúng đường dẫn mà nó dùng để chọn chức năng, không so chuỗi địa chỉ | So chuỗi thì chỉ cần viết `/%61dmin/...` là lọt. Cách mới không phải liệt kê từng kiểu viết | Không đề xuất đổi |
| D8 | 28/12/2026 | Máy chủ dừng khởi động nếu thư mục không giữ riêng được tệp mật khẩu admin đầu tiên | Thà dừng và nói rõ còn hơn để người khác đọc được mật khẩu. Có thể gặp khi gắn thư mục từ ổ không hỗ trợ phân quyền | Đặt `CC_ADMIN_INITIAL_PASSWORD`, hoặc trỏ `CC_ADMIN_BOOTSTRAP_PASSWORD_FILE` sang thư mục khác |
| D9 | 28/12/2026 | Khi tạm khóa đăng nhập, máy chủ nói rõ còn bao nhiêu phút, kể cả với tên không tồn tại | Người dùng khỏi phải đoán. Tên có thật và tên bịa được đếm, khóa và trả lời như nhau nên không lộ ai có tài khoản. App cũ vẫn hiểu | Bỏ `SignInFailureHandler`, trang trở lại câu báo sai mật khẩu |
| D10 | 28/12/2026 | Trên máy tính, thông tin đăng nhập nằm trong kho mật khẩu của máy theo mặc định. Thông tin cũ trong tệp được chuyển sang một lần và app báo cho bạn | Tệp cũ không mã hóa. Bản cũ luôn ghi là không dùng kho, nên ghi chú đó không phải lựa chọn của bạn | Tắt trong Cài đặt nâng cao rồi đăng nhập lại |
| D11 | 28/12/2026 | Bạn từ chối mở kho thì app giữ tệp cũ, báo một lần và không hỏi lại mỗi lần mở | Tránh làm phiền, đăng nhập vẫn dùng được | Bật lại mục kho mật khẩu trong Cài đặt nâng cao |
| D12 | 28/12/2026 | Máy mới cài mà không có kho mật khẩu thì app hỏi trước khi lưu vào tệp. Không chọn thì không lưu | Không ghi thông tin đăng nhập ra tệp khi bạn chưa đồng ý | Không đề xuất đổi |
| D13 | 28/12/2026 | Trên Windows, thông tin đăng nhập dài được chia thành nhiều mục trong kho | Mỗi mục của Windows chỉ chứa khoảng 1.280 ký tự, cookie dài sẽ không vừa | Không đề xuất đổi |
| D14 | 28/12/2026 | Trên Windows, chỉ tài khoản đang dùng máy mở được tệp DATA. Ổ USB kiểu FAT không có phân quyền thì app vẫn lưu và ghi vào nhật ký | Người khác dùng chung máy không đọc được. Chặn hẳn ổ FAT sẽ làm hỏng bản chạy từ USB | Không đề xuất đổi |
| D40 | 28/12/2026 | Trên Android, địa chỉ không ghi `http://` hay `https://` chỉ tự dùng http khi máy chủ nằm trong mạng nhà, mạng riêng hoặc Tailscale. Địa chỉ công khai thử https trước. Muốn dùng http ở đó thì bạn phải đồng ý, app hỏi một lần cho mỗi địa chỉ. Chứng chỉ sai thì không bao giờ đề nghị http | Thông tin gửi khi đăng nhập đủ để người khác vào tài khoản của bạn. Đuôi `.lan`, `.home`, `.internal` cũng tính là mạng nhà vì không tồn tại trên Internet | Sửa `isLocalHost` trong `ServerAddress.js` |
| D41 | 28/12/2026 | Điện thoại mất khóa mở thông tin đăng nhập, ví dụ sau khi chuyển máy, thì app quên thông tin cũ và mời đăng nhập lại. Android không sao chép dữ liệu của app lên đám mây hay sang máy mới | Khóa không rời khỏi máy cũ nên dữ liệu chuyển sang cũng không đọc được. Trước đây app kẹt ở màn hình khởi động | Không đề xuất đổi |
| D42 | 28/12/2026 | Tắt "Gửi ảnh" hoặc "Gửi tệp" có hiệu lực ngay, không cần bật lại đồng bộ | Người dùng tắt là muốn dừng gửi ngay | Không đề xuất đổi |
| D43 | 28/12/2026 | Ảnh nhận về hoặc chép lại từ lịch sử giữ nguyên định dạng PNG, JPEG, WebP, GIF. Định dạng khác vẫn đổi sang PNG | Đổi sang PNG làm ảnh chụp nặng lên nhiều lần và có thể làm app hết bộ nhớ | Sửa `pasteableImages` trong `NativeBridgeModule.kt` |
| D44 | 28/12/2026 | "Xóa tất cả" xóa luôn ảnh đang nằm trong bảng nhớ tạm nếu ảnh đó do app đưa vào | Ảnh để dán nằm ở dạng đọc được, bạn đã bấm xóa thì không nên còn lại | Bỏ `forgetClipboardImage` trong `ClipboardHistory.js` |
| D45 | 28/12/2026 | Tìm kiếm trên Android tìm trong toàn bộ đoạn chữ dài. Kết quả ở phần sau 10.000 ký tự hiện chậm hơn một chút | Không để sót mà không báo | Không đề xuất đổi |
