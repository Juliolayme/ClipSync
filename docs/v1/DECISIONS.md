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
