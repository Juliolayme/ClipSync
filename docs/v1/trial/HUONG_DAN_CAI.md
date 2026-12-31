# Cài ClipCascade bản dùng thử 3.13.0

Bạn cần một máy Windows 10 hoặc 11 và một điện thoại Android 8 trở lên, dùng chung mạng Wi-Fi. Đây là bản thử nên Windows và Android sẽ cảnh báo khi cài. Các bước dưới đây nói rõ bấm gì lúc đó.

**Đang dùng bản cũ hơn?** Bản này thay cả máy chủ, app Windows và app Android. Làm ba bước này là đủ, không phải đăng nhập lại:

1. Đóng cửa sổ máy chủ cũ. Chép thư mục `May chu\database` cũ vào thư mục `May chu` mới, rồi bấm đúp **start-server.bat** mới.
2. Bấm chuột phải vào biểu tượng ClipCascade cạnh đồng hồ, chọn **Thoát**. Chép `ClipCascade.exe` mới đè lên tệp cũ rồi mở lại.
3. Mở `ClipCascade.apk` mới trên điện thoại và bấm cập nhật.

Lịch sử, cài đặt và lần đăng nhập vẫn còn. Muốn quay lại bản 3.11.0 thì chép tệp `ClipCascade.exe` và thư mục `May chu` cũ về chỗ cũ, dữ liệu vẫn dùng được, nhưng bản cũ chỉ giữ 200 mục lịch sử mới nhất. Trên điện thoại phải gỡ app rồi cài lại, nên lịch sử và mẫu câu trên điện thoại sẽ mất.

Trong gói có:

| Mục | Dùng cho |
|---|---|
| `May chu` | Phần trung chuyển, chạy trên máy Windows |
| `ClipCascade.exe` | App trên máy Windows |
| `ClipCascade.apk` | App trên điện thoại Android |

## 1. Chạy máy chủ

1. Giải nén cả gói vào một thư mục riêng, ví dụ `D:\ClipCascade`.
2. Mở thư mục `May chu`, bấm đúp **start-server.bat**. Nếu Windows hiện cảnh báo, bấm **More info** rồi **Run anyway**.
3. Khi tường lửa hỏi, chọn mạng **Private** rồi **Allow access**. Một lần này là đủ, kể cả cho việc app tự tìm máy chủ.
4. Giữ cửa sổ màu đen mở. Cửa sổ này ghi các địa chỉ để dùng ở bước sau.

## 2. Đổi mật khẩu lần đầu

1. Mở tệp `May chu\database\initial_admin_password.txt` và chép mật khẩu trong đó.
2. Trên máy tính, mở http://localhost:8080 rồi đăng nhập với tên `admin` và mật khẩu vừa chép.
3. Bấm tên của bạn ở góc phải, chọn **Đổi mật khẩu** và đặt mật khẩu của riêng bạn.

Mật khẩu này cũng dùng để mã hóa nội dung, nên hãy đặt dài và nhớ kỹ.

## 3. Cài trên Windows

1. Chuyển `ClipCascade.exe` vào một thư mục riêng, ví dụ `D:\ClipCascade\App`, rồi bấm đúp để mở. Bấm **More info**, **Run anyway** nếu được hỏi.
2. Địa chỉ máy chủ là `http://localhost:8080`, thường đã điền sẵn. Điền tên `admin` và mật khẩu bạn vừa đặt, rồi bấm **Đăng nhập**.
3. App nằm ở khay hệ thống, cạnh đồng hồ. Không thấy biểu tượng thì bấm mũi tên nhỏ ở đó. Bấm đúp vào biểu tượng, hoặc nhấn **Ctrl+Alt+H**, để mở lịch sử sao chép.

## 4. Cài trên Android

1. Chép `ClipCascade.apk` sang điện thoại rồi mở. Cho phép cài ứng dụng từ nguồn này khi được hỏi.
2. Nếu máy báo xung đột với bản đã cài, hãy gỡ bản ClipCascade cũ trước.
3. Trên máy tính, bấm chuột phải vào biểu tượng ClipCascade ở khay, chọn **Thêm điện thoại…**. Một mã QR hiện ra.
4. Trên điện thoại, mở ClipCascade, bấm **Quét mã** rồi đưa camera vào mã đó.
5. Hai máy hiện cùng một số. Trên máy tính, bấm **Cho vào**. Điện thoại đăng nhập và tự bật đồng bộ.

Không quét được thì tự đăng nhập. Nếu máy chủ được mở bằng **start-server.bat** và hai máy cùng Wi-Fi thì app hiện **Tìm thấy máy chủ trong mạng này**. Bấm vào tên máy là điền xong địa chỉ. Dòng nào ghi **đã điền sẵn** thì địa chỉ đó đã có trong ô rồi. Trước khi bấm, so địa chỉ đó với các địa chỉ ghi trong cửa sổ máy chủ. Không thấy thì gõ tay địa chỉ có dạng `http://192.168.…:8080` ghi trong cửa sổ đó (không dùng `localhost`). Tên và mật khẩu như trên máy tính, rồi bấm **Bật đồng bộ**.

## 5. Dùng hằng ngày

- **Từ máy tính sang điện thoại:** chép như bình thường, điện thoại tự nhận.
- **Từ điện thoại sang máy tính:** chép xong thì mở app và bấm **Gửi nội dung vừa chép**, hoặc vuốt từ mép trên màn hình xuống rồi bấm nút ClipCascade. Muốn có nút này thì vào **Cài đặt** trong app và bấm **Thêm nút** (điện thoại cũ hơn thì có lời chỉ dẫn ở đó). Bạn cũng có thể bấm **Chia sẻ** trong app bất kỳ rồi chọn ClipCascade. Android không cho app tự đọc nội dung chép khi chạy nền.

## Gửi tệp

- **Trên máy tính:** bấm chuột phải vào biểu tượng ở khay, chọn **Gửi tệp…**, chọn máy nhận, chọn tệp rồi bấm **Gửi**.
- **Trên điện thoại:** ở màn hình chính, bấm **Gửi tệp**. Bạn cũng có thể bấm **Chia sẻ** trong app khác rồi chọn ClipCascade.
- Tệp tự lưu vào thư mục `ClipCascade` trong thư mục tải xuống của máy nhận.
- **Cả thư mục:** bấm **Chọn thư mục**. Máy nhận có đúng thư mục đó, không cần nén. Hai máy đều phải dùng bản 3.12.0 trở lên.
- **Mạng đứt giữa chừng:** hai máy chờ tối đa 10 phút rồi tự gửi tiếp từ chỗ dừng. Tắt app thì phải gửi lại.
- Cùng Wi-Fi thì tệp đi thẳng, không giới hạn dung lượng. Khác mạng thì tệp đi qua máy chủ, tối đa 100 MB mỗi lần gửi.
- Gửi giữa hai máy Windows, tường lửa có thể hỏi một lần. Chọn mạng **Private** rồi **Allow access**.

## Tạm dừng, mẫu câu và làm sạch link

- **Tạm dừng:** trên máy tính, bấm chuột phải vào biểu tượng ở khay rồi chọn **Tạm dừng**. Trên điện thoại, khi đồng bộ đang chạy, bấm **Tạm dừng đồng bộ** ở màn hình chính. Chọn 5, 15, 30 phút hoặc đến khi bật lại. Trong lúc đó app không tự đọc và không tự gửi gì. Thứ bạn tự bấm gửi và tệp đang gửi vẫn đi. Nội dung từ máy khác tới nằm trong lịch sử. Bấm **Tiếp tục đồng bộ** để bật lại sớm.
- **Giữ riêng trên máy tính:** ở khay, vào **Nội dung tôi chép** rồi chọn **Không gửi lần chép tới**. Có chương trình không bao giờ muốn gửi thì cũng ở đó, chọn **Chương trình không đồng bộ…** rồi thêm vào.
- **Bỏ phông và màu:** ở khay, vào **Nội dung tôi chép** rồi chọn **Bỏ định dạng nội dung vừa chép**.
- **Link gọn hơn:** trong lịch sử, bấm **Khác** ở dòng có link (trên điện thoại là nút ba chấm), chọn **Làm sạch link**, xem link mới rồi bấm **Chép link sạch**.
- **Đoạn hay dùng:** mở lịch sử rồi chọn **Mẫu câu**. Viết `{ngày}`, `{giờ}` để tự điền, hoặc `{tên}` để app hỏi khi chép.

## Thiết bị đang đăng nhập

Trên máy tính, chọn **Thiết bị đang đăng nhập…** ở khay. Trên điện thoại, mục **Thiết bị đang đăng nhập** nằm trong **Cài đặt**. Trang web cũng có danh sách này. Bấm **Đăng xuất máy này** để cắt một máy ngay. Mất máy thì hãy đổi mật khẩu nữa, vì lịch sử, mẫu câu và khóa mã hóa cũ vẫn còn trên máy đó.

Đăng xuất không xóa lịch sử và mẫu câu. Trước khi đưa máy cho người khác dùng, bạn hãy tự xóa hai phần đó. Trên máy tính, mở lịch sử rồi bấm **Xóa tất cả**, sau đó chọn **Mẫu câu** và bấm **Xóa tất cả** lần nữa. Trên điện thoại, vào tab **Lịch sử**, bấm **Xóa tất cả**, rồi chọn **Mẫu câu** và bấm **Xóa mọi mẫu câu**.

## Khi gặp trục trặc

| Chuyện gì xảy ra | Thử cách này |
|---|---|
| Điện thoại báo không tìm thấy máy chủ | Kiểm tra hai máy cùng Wi-Fi, cửa sổ máy chủ còn mở và tường lửa đã cho phép mạng Private |
| App không tự thấy máy chủ | Máy chủ phải được mở bằng **start-server.bat**, vì tệp này mới bật việc tự tìm. Vài bộ phát Wi-Fi và Wi-Fi dành cho khách không cho các máy tìm nhau. Gõ tay địa chỉ là được |
| App báo **Máy chủ này đang tắt Chia sẻ** | Đóng cửa sổ máy chủ, bấm đúp **start-server.bat** trong thư mục `May chu`, rồi bấm **Kiểm tra lại**. Máy chủ mở bằng cách khác thì cần đặt `CC_SHARE_ENABLED=true` |
| Bấm **Nhận** trên trình duyệt mà chưa thấy tệp | Trình duyệt đang hỏi chỗ lưu. Chọn chỗ lưu trong cửa sổ đó. Nếu lỡ đóng cửa sổ, bấm **Nhận** lần nữa hoặc bấm **Lưu vào mục tải xuống** |
| Điện thoại báo **Đã bị đăng xuất** | Bấm **Đăng nhập lại**, đăng nhập rồi bấm **Bật đồng bộ**. Đăng nhập bằng cách quét mã thì đồng bộ tự chạy |
| App báo một thiết bị khác đang trả lời ở địa chỉ máy chủ | Bộ phát Wi-Fi đã đưa địa chỉ cũ cho máy khác. App tự tìm tiếp. Nếu bạn vừa cài lại máy chủ từ đầu, hoặc vừa tắt việc tự tìm máy chủ, thì đăng xuất rồi đăng nhập lại |
| Đăng nhập được nhưng không nhận gì | Mục Mã hóa phải giống nhau trên mọi thiết bị, và mật khẩu phải là mật khẩu mới |
| Ảnh hoặc tệp chép không sang | Chép và dán nhận tối đa 20 MB mỗi lần. Tệp lớn hơn thì dùng **Gửi tệp** |
| Không thấy máy kia trong danh sách gửi | Máy kia cần bản 3.10.0 trở lên, đang mở app và đăng nhập cùng tài khoản |
| Quên mật khẩu của `admin` | Đóng cửa sổ máy chủ, bấm đúp **dat-lai-mat-khau.bat** trong thư mục `May chu`, gõ `CO` rồi Enter. Ghi lại mật khẩu mới, bật lại máy chủ. Mọi thiết bị phải đăng nhập lại |
| Người khác quên mật khẩu | Đăng nhập trang web bằng `admin`, mở mục **Người dùng**, bấm **Sửa** và đặt mật khẩu mới cho họ |
| Muốn làm lại từ đầu | Đóng máy chủ rồi xóa thư mục `May chu\database`. Mọi tài khoản trên máy chủ sẽ mất |

## Cần biết

- Địa chỉ `http://` chỉ nên dùng trong mạng nhà bạn. Muốn dùng ngoài Internet thì cần một máy chủ có địa chỉ `https://`, ví dụ máy thuê trên Lightsail.
- Địa chỉ của máy chủ trong Wi-Fi đôi khi đổi, hay gặp sau khi khởi động lại bộ phát. App đã đăng nhập sẽ tự tìm lại đúng máy chủ đó, thường trong vòng một phút, không phải làm gì.
- Nếu có người giúp bạn mở máy chủ này ra Internet, nhắc họ tắt việc tự tìm máy chủ: đặt `CC_DISCOVERY_ENABLED=false` trước khi chạy **start-server.bat**.
- Tệp `May chu\database\server_key.pem` là chìa khóa để các app nhận ra máy chủ của bạn. Giữ nó cùng thư mục `database`, đừng gửi cho ai.
- Mỗi lần bật lại máy tính, bấm đúp **start-server.bat** trước. App nào đang mở sẽ tự nối lại, không phải nhập lại mật khẩu.
- Muốn giữ một bản sao lưu thì đóng cửa sổ máy chủ rồi chép thư mục `May chu\database`. Khi dùng lại bản đó, mật khẩu cũng quay về lúc sao lưu. Máy bị mất sau lúc đó lại vào được, nên hãy đổi mật khẩu thêm một lần.
- Sau khi cập nhật app trên điện thoại, đồng bộ tự chạy lại. Với Android 11 trở xuống, bạn bấm vào thông báo **Đồng bộ đã dừng** để bật lại.
- App báo khi có bản mới, nhưng không tự tải hay tự cài. Muốn tắt thì bỏ chọn **Báo khi có bản mới**: trên điện thoại ở **Cài đặt**, trên máy tính ở khay, vào **Trợ giúp** rồi chọn **Kiểm tra bản mới…**.
- ClipCascade dựa trên dự án mã mở của Sathvik Rao, giấy phép GPL-3.0. Bản sao giấy phép nằm trong gói.

## Chia sẻ với người khác

Dùng khi muốn gửi cho máy không đăng nhập tài khoản của bạn. Hai bên gửi được tệp, link và tin nhắn ngắn.

1. Máy chủ phải được mở bằng **start-server.bat**. Máy thứ nhất mở **Chia sẻ**: trên điện thoại là tab **Chia sẻ**, trên máy tính là mục **Chia sẻ với người khác…** ở khay.
2. Máy thứ hai quét mã hoặc gõ 6 số.
3. Xem hai máy có hiện cùng một số không, rồi bấm **Đồng ý** trên máy thứ nhất. Nếu gõ 6 số thì máy thứ hai cũng bấm **Có**.

Trong lúc so số bạn có thể chuyển sang app khác để nhắn cho người kia, hai máy giữ kết nối thêm tối đa 2 phút.

Máy chủ trên máy tính ở nhà chưa có địa chỉ `https://`, nên lúc này chỉ thử được giữa app trên điện thoại và trình duyệt trên chính máy tính chạy máy chủ, hoặc giữa hai điện thoại có app. Khi máy chủ nằm trên Lightsail thì người kia chỉ cần trình duyệt, ở đâu cũng được.
