# App iPhone: làm được gì, cần gì, bắt đầu từ đâu

Ngày viết: 30/12/2026. Phần về mã đã đối chiếu với kho. Phần về luật của Apple có dấu (nhớ) là từ trí nhớ, chưa đối chiếu được. Chưa thử gì trên iPhone thật.

**Đề xuất:** chưa làm app. Trước hết dùng trang web trên iPhone, và hỏi luật sư một câu về App Store.

**Câu hỏi duy nhất cho bạn:** bạn có một iPhone để thử trang `/share` trong vài phút không? Kết quả đó cho biết có cần app hay không.

## App iPhone làm được và không làm được

| Việc | Được không |
|---|---|
| Tự gửi khi bạn chép ở app khác | Không. iPhone không cho app chạy nền đọc bảng nhớ tạm (nhớ) |
| Tự nhận và đặt sẵn để dán khi app đang đóng | Gần như không. iPhone cho app ngủ sau ít giây. Muốn đánh thức phải gửi thông báo qua Apple, và bạn vẫn phải chạm vào (nhớ) |
| Mở app rồi bấm **Dán và gửi** | Được. Nút dán của Apple không hiện câu hỏi xin phép, từ iOS 16 (nhớ) |
| Gửi từ menu Chia sẻ của app khác | Được, cho chữ, ảnh, link và tệp. Phần này ít bộ nhớ nên tệp lớn phải xử lý riêng (nhớ) |
| Phím tắt (Shortcuts), chạm mặt lưng máy | Được: "gửi thứ vừa chép" và "lấy thứ mới nhất" (nhớ) |
| Ô nhỏ ở màn hình chính (widget) | Được: hiện mục mới, bấm là mở app. Không tự đọc bảng nhớ tạm (nhớ) |
| Gửi tệp thẳng trong Wi-Fi | Được khi app đang mở. iPhone hỏi quyền mạng nội bộ một lần. Tự tìm máy chủ kiểu nhóm 3 có thể cần Apple duyệt thêm (nhớ) |
| Lịch sử mã hóa, tìm không dấu, lấy chữ từ ảnh | Được. iPhone có sẵn bộ nhận chữ (nhớ) |

Nói gọn: trên iPhone, mỗi lần gửi hoặc nhận đều cần bạn chạm một cái. Không có app nào làm được như bản Windows.

## Dùng lại được gì từ mã hiện nay

- **Dùng lại:** máy chủ, cách mã hóa, luật lịch sử, luật chia sẻ, mã QR, chữ hai ngôn ngữ và phần lớn màn hình. Các phần này là JavaScript (React Native), chạy được trên iPhone sau khi sửa. Thư viện mã hóa, WebRTC và chọn tệp đều có phần cho iPhone trong gói.
- **Phải làm mới:** mọi thứ nằm trong khoảng 8.900 dòng Kotlin và Java của Android: khóa và kho lịch sử, gửi tệp, chứng chỉ máy chủ, camera quét mã, đăng nhập bằng mã, menu Chia sẻ. Phần giữ kết nối nền phải nghĩ lại từ đầu.
- **Thư mục `ios` hiện có** chỉ là khung mẫu, còn mang tên mẫu `org.reactjs.native.example`. Chưa có chức năng nào.

## Bạn cần có

- Tài khoản nhà phát triển của Apple, 99 USD mỗi năm (nhớ). Đăng ký và trả tiền là việc của bạn.
- Một máy Mac để dựng app. Có thể thuê, hoặc dùng máy Mac của GitHub (kho công khai thì miễn phí theo mình nhớ).
- Ít nhất một iPhone thật để thử. Máy giả lập không thử được camera và việc chạy nền.

## GPL-3.0 và App Store: phải hỏi luật sư

GPL-3.0 không cho thêm điều cấm (mục 10), còn điều khoản App Store giới hạn cách người dùng cài và dùng app (nhớ). Từng có app GPL bị gỡ vì một người giữ bản quyền phản đối (nhớ). Một phần mã thuộc tác giả gốc Sathvik Rao, nên bạn không tự cho phép thay được.

Câu cho luật sư: đưa app này lên App Store và TestFlight thì có cần tác giả gốc đồng ý bằng văn bản không, và viết lại phần nào thì khỏi cần? Đây là câu 6 và 13 trong [LICENSE_NOTE.md](LICENSE_NOTE.md).

## Bước đầu rẻ: trang web trên iPhone

| Trang | Theo mã hiện nay |
|---|---|
| `/share`, cần HTTPS | Gửi và nhận tệp, link, tin nhắn. Khách không cần tài khoản. Nhận tối đa 300 MB mỗi lần, thư mục thành tệp zip. Nút **Quét** chỉ hiện khi trình duyệt tự đọc được mã. Safari không có (nhớ), nên quét bằng app Camera của iPhone hoặc gõ 6 số |
| Trang chính sau khi đăng nhập | Gửi được chữ, nhưng chỉ tới máy đã **tắt** mã hóa. App bật mã hóa sẵn, nên phần lớn người dùng không gửi được. Không nhận được gì về để dán |
| Quét mã "Thêm điện thoại" | Không dùng được: trang mời cài app Android |

- Thêm vào màn hình chính đã có sẵn tên và biểu tượng. Biểu tượng mở trang chính, không mở thẳng `/share`.
- Phải để trang mở trong lúc gửi. Rời Safari thì kết nối ngắt, quay lại trong 2 phút thì gửi tiếp.
- Sửa nhỏ, chưa cần app: biểu tượng mở thẳng Chia sẻ, câu hướng dẫn riêng cho iPhone, thay lời mời cài app Android.

## Thứ tự làm

1. Bạn thử `/share` trên iPhone. Mình sửa những chỗ nhỏ ở trên.
2. Luật sư trả lời câu App Store. Chưa có câu trả lời thì dừng ở bước 1.
3. Bản app tối thiểu: đăng nhập bằng mã QR, nút dán và gửi, xem mục mới nhất, menu Chia sẻ, lịch sử.
4. Phím tắt, widget, gửi tệp, lấy chữ từ ảnh.
5. Thông báo đẩy: cần thêm phần ở máy chủ và đi qua Apple, nên quyết riêng.
