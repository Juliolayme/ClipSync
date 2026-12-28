# ClipCascade bản dùng thử đầu tiên: tóm tắt sản phẩm

Ngày chốt: 28/12/2026. Người quyết: Claude, theo vai trò PM được chủ dự án giao. Mọi lựa chọn đều đổi lại được, xem `DECISIONS.md`.

## Dành cho ai

Người dùng cá nhân có một máy Windows và một điện thoại Android, muốn chép ở máy này và dán ở máy kia, và tìm lại được thứ đã chép lúc nãy. Họ không rành kỹ thuật. Một người trong nhà hoặc trong nhóm chạy sẵn server.

## Đã có và giữ nguyên

Mã nguồn hiện tại đã đồng bộ chữ, ảnh và tệp giữa Windows, macOS, Linux, Android và trang web, có mã hóa, có chế độ qua server và chế độ nối thẳng. Bản này xây tiếp trên đó, không viết lại.

## Bản đầu tiên có thêm

| Mã | Chức năng | Được coi là xong khi |
|---|---|---|
| F1 | **Lịch sử clipboard trên máy tính**: xem lại, tìm kiếm, ghim, chép lại, xóa từng mục, xóa hết | Chép 3 đoạn chữ và 1 ảnh, mở lịch sử thấy đủ 4 mục, tìm không dấu vẫn ra, bấm một mục là chép lại được. Tắt mở app vẫn còn. |
| F2 | **Lịch sử riêng tư**: dữ liệu trên đĩa được mã hóa, có công tắc tắt lịch sử, tự xóa mục cũ, không lưu nội dung được trình quản lý mật khẩu đánh dấu nhạy cảm | Mở tệp lịch sử bằng công cụ khác không đọc được nội dung. Máy không có kho khóa của hệ điều hành thì lịch sử chỉ nằm trong bộ nhớ. |
| F3 | **Lịch sử trên Android**, cùng cách dùng | Nhận 1 đoạn chữ từ máy tính thì thấy trong danh sách và chạm là chép. |
| F4 | **Giao diện mới, tiếng Việt và tiếng Anh**: cửa sổ đăng nhập, cửa sổ lịch sử, menu khay, màn hình Android, trang web | Ảnh chụp app đang chạy: không chữ bị cắt, đọc được ở cả nền sáng và nền tối. |
| F5 | **Đăng nhập dễ hơn**: chỉ hỏi địa chỉ server, tên, mật khẩu; phần nâng cao gập lại; lỗi viết bằng câu dễ hiểu và nói cách sửa | Sai mật khẩu, sai địa chỉ và mất mạng cho ra ba thông báo khác nhau. |
| F6 | **Gửi nhanh trên Android**: nút trong app và ô ở bảng cài đặt nhanh, đều do người dùng bấm | Bấm một lần là nội dung vừa chép sang máy tính. |
| F7 | **An toàn**: đóng PRE-01 (mật khẩu admin mặc định), PRE-02 (thông tin đăng nhập lưu trên máy); macOS và Android cũng bỏ qua nội dung nhạy cảm | Test tái hiện lỗi thất bại trên code cũ và đạt trên code mới. |
| F8 | **Bản cài dùng thử**: Windows, Android, server, kèm hướng dẫn tiếng Việt | Cài từ đầu theo đúng hướng dẫn, đăng nhập và đồng bộ được. |

## Bản đầu tiên không có

- Kiến trúc viết lại trong `docs/phase2-spec` (Rust, Go, ghép thiết bị bằng mã, đồng bộ lịch sử giữa các máy). Đó là một sản phẩm khác và còn các điểm chặn riêng.
- iPhone. Bản dựng thử cho macOS: mã vẫn giữ chạy được nhưng chưa có máy Mac để thử.
- Đưa lên Google Play. Cách tự gửi nền trên Android hiện dùng quyền đọc log, không hợp chính sách cửa hàng. Bản này giữ nguyên phần cũ, không mở rộng.
- Đổi cách tạo khóa mã hóa (PRE-03). Việc này buộc mọi thiết bị đăng nhập lại nên cần thiết kế riêng.

## Vẫn chờ chủ dự án

`main`, phát hành, đưa lên cửa hàng, khóa ký, tài khoản, chi phí, server thật, câu hỏi pháp lý về GPL-3.0 (BLK-01) và các bài thử trên máy thật (WIN-07 và danh sách sẽ gom vào một trang).

## Thứ tự làm

1. F1 và F2 trên máy tính.
2. F4 và F5 trên máy tính.
3. F7, ghép với phần agent khác đang làm trên `feat/gate2-credentials`.
4. F3, F4, F6 trên Android.
5. F4 trên trang web.
6. F8 và kiểm thử tổng.
