# Android: giữ hay bỏ phần tự gửi khi chạy nền

Ngày viết: 30/12/2026. Phần (nhớ) là từ trí nhớ, chưa đối chiếu với trang của Google. Phần còn lại đọc từ mã.

**Đề xuất:** giữ trong bản APK tải trực tiếp như hiện nay, không làm thêm gì. Khi bạn quyết định lên Google Play thì làm một bản riêng không có phần này.

**Câu hỏi duy nhất cho bạn:** bạn có đồng ý giữ như vậy không, hay muốn bỏ hẳn ngay bây giờ?

## Hiện nay người dùng có gì

- Từ Android 10, app chạy nền không đọc được thứ bạn vừa chép ở app khác. Android 8 và 9 vẫn đọc được, không cần thiết lập.
- Muốn tự gửi từ Android 10, người dùng phải tự bật một lần trong Cài đặt nâng cao: ba lệnh từ máy tính (ADB), hoặc qua app Shizuku. Mặc định là tắt.
- Cách chạy: app theo dõi nhật ký của điện thoại (`READ_LOGS`). Khi thấy Android vừa từ chối cho đọc, app mở một cửa sổ trong suốt trong chốc lát (quyền hiện trên ứng dụng khác), đọc nội dung rồi gửi.
- Cái giá: quyền này mở nhật ký của cả điện thoại, dù mã chỉ lọc dòng về bảng nhớ tạm. Android hỏi lại mỗi lần bật đồng bộ, nên app không tự chạy trọn vẹn sau khi khởi động lại máy hay cập nhật. Hai lần chép cách nhau dưới một giây có thể sót lần sau. Bài thử tự động chưa kiểm phần này.

## Bỏ đi thì mất gì, còn gì

- **Mất,** chỉ với người đã thiết lập và dùng Android 10 trở lên: tự gửi khi chép ở app khác, và những lần chép đó tự vào lịch sử trên điện thoại.
- **Còn nguyên:** nhận từ máy khác khi chạy nền, tự gửi khi ClipCascade đang mở trên màn hình, nút gửi trong app, ô ở bảng cài đặt nhanh, menu Chia sẻ, menu khi bôi đen chữ, gửi tệp, tab Chia sẻ.

## Google Play (nhớ)

- App thường không được cấp quyền đọc nhật ký, và Google có thể từ chối app khai quyền này hoặc hướng dẫn người dùng vượt giới hạn của Android.
- Bỏ phần này chưa đủ để lên Google Play. Còn phải giải trình việc luôn chạy nền và xin bỏ qua tiết kiệm pin, ký bằng khóa thật, và hỏi luật sư về GPL-3.0.

## Hai lựa chọn

| | 1. Giữ, tách bản cho Google Play sau | 2. Bỏ hẳn ngay |
|---|---|---|
| Người dùng | Không ai mất gì | Người đã thiết lập mất tự gửi khi cập nhật |
| Việc bây giờ | Không có | Bỏ khoảng 480 dòng mã, 2 quyền, 2 thư viện Shizuku, màn hướng dẫn và lời trong README |
| Việc sau này | Dựng và thử hai bản Android mỗi lần phát hành | Chỉ một bản |
| Rủi ro | App vẫn khai quyền nhạy cảm, dễ bị nghi ngờ khi cài | Mất điểm khác biệt với các app không tự gửi được |

Chọn 1 vì chưa có ngày lên Google Play, phần này đã có sẵn và tắt mặc định. Quyết định D6 (không mở rộng) giữ nguyên. Bạn thấy không ai dùng thì chọn 2, app gọn và dễ tin hơn.
