# ClipCascade: tóm tắt sản phẩm

Viết ngày 28/12/2026, cập nhật ngày 02/01/2027 cho bản dùng thử 3.16.0. Người quyết: Claude, theo vai trò PM được chủ dự án giao. Mọi lựa chọn đều đổi lại được, xem `DECISIONS.md`.

## Dành cho ai

Người dùng cá nhân có một máy Windows và một điện thoại Android, muốn chép ở máy này và dán ở máy kia, và tìm lại được thứ đã chép lúc nãy. Họ không rành kỹ thuật. Một người trong nhà hoặc trong nhóm chạy sẵn máy chủ.

## Đã có trong bản 3.16.0

"Tự động" nghĩa là test và máy ảo trên GitHub. "Máy thật" là chủ dự án đã thử.

| Phần | Có gì | Đã kiểm tới đâu |
|---|---|---|
| Chép và dán giữa các máy | Chữ, ảnh, tệp nhỏ. Mã hóa sẵn. Tạm dừng, giữ riêng một lần chép, bỏ qua chương trình đã chọn | Máy thật, bản 3.12.0 |
| Lịch sử | Tìm không dấu, ghim, mẫu câu, làm sạch link. Dữ liệu trên máy được mã hóa | Máy thật, bản 3.12.0 |
| Đăng nhập | Quét mã QR, tự tìm máy chủ trong Wi-Fi, danh sách thiết bị và đăng xuất từ xa | Máy thật, bản 3.12.0, trừ phần quét mã QR trong danh sách thử |
| Gửi tệp | Tệp và thư mục, gửi tiếp khi rớt mạng, đi thẳng khi cùng Wi-Fi | Máy thật, bản 3.12.0 |
| Chia sẻ với người khác | Ghép hai máy bằng mã QR hoặc 6 số, người kia chỉ cần trình duyệt | Máy thật từ Windows sang Android. Từ Android sang Chrome chưa xác nhận |
| Mục ghim có trên mọi máy | Từ bản 3.13.0 | Tự động |
| Lấy chữ từ ảnh | Windows từ bản 3.13.0, Android từ bản 3.15.0 | Tự động, 40 ảnh, sai 1,8% trên cả hai |
| Gửi khi máy kia tắt, link tải, link nhận | Từ bản 3.14.0. Link cho người ở xa cần máy chủ có HTTPS | Tự động |
| Che mã OTP, số thẻ, khóa; lọc; hoàn tác | Từ bản 3.15.0, cả hai app | Tự động |
| Dán ngay bằng Enter, đổi phím tắt | Từ bản 3.15.0, chỉ Windows | Tự động, có Windows thật của GitHub |
| Tệp báo lỗi | Từ bản 3.15.0, cả hai app | Tự động |
| Giao diện mới, kính mờ màu biển | Từ bản 3.16.0, app Android và trang web. App Windows vẫn giao diện cũ. Máy yếu hoặc đang tiết kiệm pin thì tự bỏ hiệu ứng mờ | Tự động. Chưa biết có mượt trên điện thoại thật không, vì trên máy ảo thì chậm hơn trước |
| Khóa mới cho tài khoản | Từ bản 3.13.0, không bắt buộc | Tự động |
| Trang web trên iPhone | Từ bản 3.15.0: Chia sẻ, link tải, link nhận | Chỉ trình duyệt giả làm iPhone |
| Bộ cài máy chủ cho máy thuê | Cài, cập nhật, sao lưu mỗi đêm, khôi phục | Máy Ubuntu của GitHub, chưa chạy trên Lightsail thật |

Mọi màn hình có tiếng Việt và tiếng Anh, nền sáng và nền tối.

## Chưa có, và vì sao

| Việc | Vì sao |
|---|---|
| App iPhone | Cần luật sư trả lời về GPL-3.0 và App Store, cần tài khoản Apple. Trước mắt dùng trang web. Xem `IPHONE_PLAN.md` |
| Google Play | Phần tự gửi khi chạy nền dùng quyền đọc nhật ký. Chờ chủ dự án chọn. Xem `ANDROID_BACKGROUND.md` |
| Ghép máy không cần máy chủ | Đã chốt chỉ tự tìm máy chủ trong nhà |
| Đồng bộ cả lịch sử | Chỉ mục ghim đi sang máy khác. Thứ khác ở lại máy đã chép hoặc nhận |
| Giữ phông, màu của chữ khi dán | Phải đổi ở mọi máy và phải lọc HTML. Để sau |
| Ghim chia nhóm | Mẫu câu và ghim đồng bộ đã lo phần lớn. Làm khi có người cần |
| macOS, Linux | Mã vẫn chạy test, chưa có ai thử trên máy Mac. Không có trong gói dùng thử |
| Bản viết lại trong `docs/phase2-spec` | Đó là một sản phẩm khác |

Các điểm khác biệt với đặc tả V3.0 nằm trong `GROUP5.md`.

## Đang làm

Giao diện mới cho app Windows. Chưa bắt đầu viết, vì phải chọn cách vẽ trước: thêm một thư viện hay giữ cách hiện nay.

## Chờ chủ dự án

- Thử bản 3.16.0 trên máy thật, theo `trial/THU_TREN_MAY_THAT.md`. Các bản 3.13.0 đến 3.15.0 chưa được thử trên máy thật.
- Chọn cách làm giao diện mới cho app Windows.
- Cho phép cài lên Lightsail, rồi thử link và iPhone ở xa.
- Cho phép gộp vào `main`, phát hành, khóa ký.
- Giữ hay bỏ phần tự gửi khi chạy nền trên Android.
- Câu hỏi cho luật sư về GPL-3.0 (BLK-01), tên và biểu tượng. Xem `LICENSE_NOTE.md`.
- Tài khoản, chi phí, cửa hàng ứng dụng.
