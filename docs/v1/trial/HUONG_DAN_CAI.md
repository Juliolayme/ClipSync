# Cài ClipCascade bản dùng thử 3.9.0

Bạn cần một máy Windows 10 hoặc 11 và một điện thoại Android 8 trở lên, dùng chung mạng Wi-Fi. Đây là bản thử, chưa ký số, nên Windows và Android sẽ cảnh báo khi cài.

Trong gói có:

| Mục | Dùng cho |
|---|---|
| `May chu` | Phần trung chuyển, chạy trên máy Windows |
| `ClipCascade.exe` | App trên máy Windows |
| `ClipCascade.apk` | App trên điện thoại Android |

## 1. Chạy máy chủ

1. Giải nén cả gói vào một thư mục riêng, ví dụ `D:\ClipCascade`.
2. Mở thư mục `May chu`, bấm đúp **start-server.bat**. Nếu Windows hiện cảnh báo, bấm **More info** rồi **Run anyway**.
3. Khi tường lửa hỏi, chọn mạng **Private** rồi **Allow access**.
4. Giữ cửa sổ màu đen mở. Cửa sổ này ghi các địa chỉ để dùng ở bước sau.

## 2. Đổi mật khẩu lần đầu

1. Mở tệp `May chu\database\initial_admin_password.txt` và chép mật khẩu trong đó.
2. Trên máy tính, mở http://localhost:8080 rồi đăng nhập với tên `admin` và mật khẩu vừa chép.
3. Bấm tên của bạn ở góc phải, chọn **Đổi mật khẩu** và đặt mật khẩu của riêng bạn.

Mật khẩu này cũng dùng để mã hóa nội dung, nên hãy đặt dài và nhớ kỹ.

## 3. Cài trên Windows

1. Chuyển `ClipCascade.exe` vào một thư mục riêng, ví dụ `D:\ClipCascade\App`, rồi bấm đúp để mở. Bấm **More info**, **Run anyway** nếu được hỏi.
2. Điền địa chỉ máy chủ `http://localhost:8080`, tên `admin` và mật khẩu bạn vừa đặt, rồi bấm **Đăng nhập**.
3. App nằm ở khay hệ thống, cạnh đồng hồ. Bấm đúp vào biểu tượng, hoặc nhấn **Ctrl+Alt+H**, để mở lịch sử sao chép.

## 4. Cài trên Android

1. Chép `ClipCascade.apk` sang điện thoại rồi mở. Cho phép cài ứng dụng từ nguồn này khi được hỏi.
2. Nếu máy báo xung đột với bản đã cài, hãy gỡ bản ClipCascade cũ trước.
3. Điền địa chỉ có dạng `http://192.168.…:8080` ghi trong cửa sổ máy chủ. Không dùng `localhost` trên điện thoại.
4. Đăng nhập cùng tên và mật khẩu như trên máy tính, bấm **Bật đồng bộ** và cho phép thông báo.

## 5. Dùng hằng ngày

- **Từ máy tính sang điện thoại:** chép như bình thường, điện thoại tự nhận.
- **Từ điện thoại sang máy tính:** chép xong thì mở app và bấm **Gửi nội dung vừa chép**, hoặc thêm ô ClipCascade vào bảng cài đặt nhanh. Bạn cũng có thể bấm **Chia sẻ** trong app bất kỳ rồi chọn ClipCascade. Android không cho app tự đọc nội dung chép khi chạy nền.

## Khi gặp trục trặc

| Chuyện gì xảy ra | Thử cách này |
|---|---|
| Điện thoại báo không tìm thấy máy chủ | Kiểm tra hai máy cùng Wi-Fi, cửa sổ máy chủ còn mở và tường lửa đã cho phép mạng Private |
| Đăng nhập được nhưng không nhận gì | Mục Mã hóa phải giống nhau trên mọi thiết bị, và mật khẩu phải là mật khẩu mới |
| Ảnh hoặc tệp không sang | Bản này nhận tối đa 20 MB mỗi lần chép |
| Muốn làm lại từ đầu | Đóng máy chủ rồi xóa thư mục `May chu\database`. Mọi tài khoản trên máy chủ sẽ mất |

## Cần biết

- Địa chỉ `http://` chỉ nên dùng trong mạng nhà bạn. Muốn dùng ngoài Internet thì cần HTTPS.
- Mỗi lần bật lại máy tính, bấm đúp **start-server.bat** trước. App nào đang mở sẽ tự nối lại, không phải nhập lại mật khẩu.
- App không tự báo bản mới.
- ClipCascade dựa trên dự án mã mở của Sathvik Rao, giấy phép GPL-3.0. Bản sao giấy phép nằm trong gói.
