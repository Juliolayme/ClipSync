# Cài ClipCascade bản dùng thử 3.16.0

Bạn cần một máy Windows 10 hoặc 11 và một điện thoại Android 8 trở lên, dùng chung mạng Wi-Fi. Đây là bản thử nên Windows và Android sẽ cảnh báo khi cài. Các bước dưới đây nói rõ bấm gì lúc đó.

Đang dùng bản 3.10.0 đến 3.15.0 thì đọc phần "Cập nhật" ngay dưới đây. Cài lần đầu thì đi thẳng tới bước 1.

## Giao diện mới, và chỗ chưa có

App trên điện thoại và trang web có giao diện mới, kiểu kính mờ màu biển. App trên Windows vẫn giữ giao diện cũ, và sẽ đổi ở một bản sau. Vì vậy hai máy trông khác nhau là đúng, không phải cài sót.

Không có chức năng nào bị bỏ. Trên điện thoại, vài thứ nằm ở chỗ mới:

- Bốn tab **Đồng bộ**, **Lịch sử**, **Chia sẻ**, **Cài đặt** nổi ở cuối màn hình.
- Bấm dấu ba chấm cạnh một mục, hoặc bấm **Tạm dừng đồng bộ**, thì các lựa chọn hiện trong một bảng trượt lên từ dưới. Bấm ra ngoài bảng hoặc bấm nút Quay lại của điện thoại để đóng.
- Tab **Đồng bộ** có thêm các máy đang kết nối và hai thứ vừa chép gần nhất. Bấm vào một thứ là chép lại.

**Điện thoại chạy chậm hoặc giật?** Mở **Cài đặt**, ở phần "Hiển thị" bật "Giảm hiệu ứng". Kính mờ và nền nhiều màu thành nền trơn, không còn chuyển động, còn mọi nút vẫn ở chỗ cũ. Trên máy yếu app có thể tự bật mục này, bạn vẫn tắt được. Khi điện thoại đang tiết kiệm pin, app cũng tự bỏ kính mờ.

## Cập nhật từ bản 3.10.0 đến 3.15.0

Cần thay cả ba: máy chủ trước, rồi app Windows, rồi app Android. Lịch sử, mẫu câu, cài đặt và lần đăng nhập vẫn còn, không máy nào phải đăng nhập lại.

1. Đóng cửa sổ máy chủ. Đổi tên thư mục `May chu` cũ thành `May chu cu` và giữ lại. Đây là bản sao lưu của bạn.
2. Giải nén gói mới. Chép thư mục `database` từ `May chu cu` vào thư mục `May chu` mới. Nếu bạn từng chạy thẳng tệp `.jar`, `database` có thể nằm ở thư mục khác. Hãy lấy thư mục có ngày sửa mới nhất.
3. Bấm đúp **start-server.bat** trong thư mục `May chu` mới. Tường lửa có thể hỏi lại, bạn chọn mạng **Private** rồi **Allow access**.
4. Ở máy tính, bấm chuột phải vào biểu tượng ClipCascade cạnh đồng hồ, chọn **Thoát**. Đổi tên `ClipCascade.exe` cũ thành `ClipCascade cu.exe`, chép tệp mới vào đúng thư mục đó rồi mở lên.
5. Mở `ClipCascade.apk` mới trên điện thoại và bấm cập nhật.

Chưa kịp thay hết cũng không sao: bản cũ và bản mới vẫn chép dán và gửi tệp cho nhau được. Gửi cho máy đang tắt và link cần máy chủ và các máy liên quan có bản 3.14.0 trở lên. Việc che mã OTP, bộ lọc và nút hoàn tác của bản 3.15.0 chạy riêng trên từng máy đã cập nhật. Trang web đổi giao diện khi bạn thay máy chủ, app trên điện thoại đổi khi bạn cài tệp mới.

Từ bản 3.12.0 trở xuống: mục bạn đã ghim trên từng máy sẽ có trên mọi máy sau khi cập nhật. Mục nào không muốn vậy thì bỏ ghim trước.

**Muốn quay lại bản cũ:**

1. Quay về bản 3.13.0 trở xuống thì hủy những tệp đang chờ máy tắt và xóa các link trước, vì máy chủ cũ không biết giữ chúng.
2. Đóng cửa sổ máy chủ mới, rồi chạy **start-server.bat** trong `May chu cu`. Mật khẩu là mật khẩu lúc bạn cập nhật.
3. Trên máy tính, thoát app, xóa `ClipCascade.exe` mới và đổi tên tệp cũ về như trước. Lịch sử vẫn còn. Bản 3.14.0 trở xuống không biết che mã OTP, số thẻ và khóa, nên những mục đó hiện rõ cho tới khi tự xóa.
4. Trên điện thoại cứ để bản mới, nó vẫn dùng được với máy chủ cũ. Muốn về bản cũ thì phải gỡ app, và lịch sử, mẫu câu trên điện thoại sẽ mất.

Đã chuyển sang khóa mới thì đọc thêm phần "Khóa mới" trước khi quay lại.

## Trong gói có gì

| Mục | Dùng cho |
|---|---|
| `May chu` | Phần trung chuyển, chạy trên máy Windows |
| `ClipCascade.exe` | App trên máy Windows |
| `ClipCascade.apk` | App trên điện thoại Android |
| `Giay phep` | Mỗi phần có gì bên trong và giấy phép của chúng. Trong hai app cũng đọc được, ở mục **Giấy phép** |
| `THU_TREN_MAY_THAT.md` | Danh sách để thử |
| `THU_TREN_IPHONE.md` | Thử trang web trên iPhone, chỉ khi máy chủ đã có địa chỉ `https://` |

## 1. Chạy máy chủ

1. Giải nén cả gói vào một thư mục riêng, ví dụ `D:\ClipCascade`.
2. Mở thư mục `May chu`, bấm đúp **start-server.bat**. Nếu Windows hiện cảnh báo, bấm **More info** rồi **Run anyway**.
3. Khi tường lửa hỏi, chọn mạng **Private** rồi **Allow access**. Một lần này là đủ, kể cả cho việc app tự tìm máy chủ.
4. Giữ cửa sổ màu đen mở. Cửa sổ này ghi các địa chỉ để dùng ở bước sau.

Luôn mở máy chủ bằng **start-server.bat**, đừng chạy thẳng tệp `.jar`. Tệp `.bat` bật thêm tab **Chia sẻ**, link tải và link nhận tệp, việc app tự tìm máy chủ, và cho chép ảnh tới 20 MB. Chạy thẳng tệp `.jar` thì thiếu các phần đó, và bạn có thể không thấy tài khoản cũ.

## 2. Đổi mật khẩu lần đầu

1. Mở tệp `May chu\database\initial_admin_password.txt` và chép mật khẩu trong đó.
2. Trên máy tính, mở http://localhost:8080 rồi đăng nhập với tên `admin` và mật khẩu vừa chép.
3. Bấm tên của bạn ở góc trên bên phải, chọn **Đổi mật khẩu** và đặt mật khẩu của riêng bạn. Cửa sổ hẹp thì chỗ đó chỉ có hình người.

Mật khẩu cần ít nhất 10 ký tự. Nó cũng dùng để mã hóa nội dung, nên hãy nhớ kỹ.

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

Không quét được thì tự đăng nhập. Nếu máy chủ được mở bằng **start-server.bat** và hai máy cùng Wi-Fi thì app hiện **Tìm thấy máy chủ trong mạng này**. Bấm vào tên máy là điền xong địa chỉ. Dòng nào ghi "đã điền sẵn" thì địa chỉ đó đã có trong ô rồi. Trước khi bấm, so địa chỉ đó với các địa chỉ ghi trong cửa sổ máy chủ. Không thấy thì gõ tay địa chỉ có dạng `http://192.168.…:8080` ghi trong cửa sổ đó (không dùng `localhost`). Tên và mật khẩu như trên máy tính, rồi bấm **Bật đồng bộ**.

App có thể hỏi **Đăng nhập theo cách cũ?** khi bạn dùng tên này lần đầu trên điện thoại. Chưa chuyển sang khóa mới thì bấm **Vẫn đăng nhập**.

## 5. Dùng hằng ngày

- **Từ máy tính sang điện thoại:** chép như bình thường, điện thoại tự nhận.
- **Từ điện thoại sang máy tính:** chép xong thì mở app, ở tab **Đồng bộ** bấm **Gửi nội dung vừa chép**, hoặc vuốt từ mép trên màn hình xuống rồi bấm nút ClipCascade. Muốn có nút này thì vào **Cài đặt** trong app và bấm **Thêm nút** (điện thoại cũ hơn thì có lời chỉ dẫn ở đó). Bạn cũng có thể bấm **Chia sẻ** trong app bất kỳ rồi chọn ClipCascade. Android không cho app tự đọc nội dung chép khi chạy nền.

## Dán ngay từ lịch sử, và đổi phím tắt (máy tính Windows)

- **Dán ngay:** đang gõ ở đâu đó, nhấn **Ctrl+Alt+H**, chọn một mục bằng phím mũi tên rồi nhấn Enter. Mục đó được chép và dán luôn vào chỗ bạn đang gõ. Muốn chỉ chép thì nhấn Ctrl+Enter.
- Mở lịch sử từ biểu tượng ở khay, hoặc bấm chuột vào một mục, thì app chỉ chép. Dòng dưới cùng của cửa sổ luôn nói Enter sẽ làm gì.
- App không dán được vào chương trình chạy bằng quyền quản trị. Khi đó app báo "Đã chép", và bạn bấm Ctrl+V.
- Cửa sổ lệnh có thể chạy luôn từng dòng được dán vào. Vì vậy nội dung nhiều dòng thì app chỉ chép và nhắc bạn.
- **Tắt việc dán ngay:** ở khay, chọn **Phím tắt…** rồi bỏ chọn **Nhấn Enter trong lịch sử là dán luôn**. Khi đó Enter chỉ chép.
- **Đổi phím tắt:** cũng ở **Phím tắt…**, chọn ô rồi nhấn tổ hợp mới, ví dụ Ctrl+Alt+J. Phím mới chạy ngay. Nhấn Backspace để tắt, Esc để giữ như cũ. Chương trình khác đang dùng tổ hợp đó thì app báo và giữ phím cũ.

## Lọc và hoàn tác trong lịch sử

- **Lọc:** trên danh sách có **Tất cả**, **Chữ**, **Link**, **Ảnh** và **Đã ghim**. Bộ lọc dùng được cùng ô tìm kiếm. Trên máy tính, Alt+← và Alt+→ đổi bộ lọc.
- **Hoàn tác:** xóa một mục thì có 8 giây để bấm **Hoàn tác** ở cuối màn hình. Trên máy tính, nhấn Ctrl+Z cũng được. Đóng lịch sử trên máy tính hoặc rời app trên điện thoại là xóa hẳn. **Xóa tất cả** thì không hoàn tác được.

## Mã OTP, số thẻ và khóa bí mật

App nhận ra ba loại này qua cách viết. Ví dụ, mã OTP phải có chữ như "mã xác nhận" ở gần. Trong lịch sử, mục đó chỉ hiện **Có thể là mã OTP**, **Có thể là số thẻ** hoặc **Có thể là khóa bí mật** và các dấu chấm. Mục tự xóa khỏi lịch sử 10 phút sau lần dùng cuối. Ghim thì không tự xóa, nhưng vẫn bị che. Bạn vẫn chép, dán và gửi sang máy khác như thường.

- **Xem lại:** trên máy tính, bấm chuột phải vào mục đó và chọn **Hiện**. Trên điện thoại, bấm hình con mắt.
- **App nhầm:** trên máy tính, bấm chuột phải và chọn **Không phải nội dung nhạy cảm**. Trên điện thoại, bấm dấu ba chấm rồi chọn câu đó. Từ đó mục này như mọi mục khác, cả khi bạn chép lại. Lựa chọn này chỉ có trên máy đang dùng.
- **Không muốn gửi những thứ này:** trên máy tính, ở khay vào **Nội dung tôi chép**, **Nội dung có thể nhạy cảm**, rồi chọn **Không gửi, không lưu**. Trên điện thoại, mục **Nội dung có thể nhạy cảm** nằm trong **Cài đặt**. Mỗi máy chọn riêng.
- Đã chọn vậy mà một lần vẫn muốn gửi: trên máy tính, mở menu ở khay và chọn **Vẫn gửi nội dung vừa chép**. Trên điện thoại, bấm **Gửi đi** ở tab **Đồng bộ**.
- Muốn tắt hẳn việc này thì chọn **Như nội dung khác**.

App có lúc bỏ sót hoặc nhầm. Mật khẩu, mã PIN và số tài khoản đứng riêng thì app không nhận ra. Mục có từ trước khi cập nhật không bị xét. Thứ đã sang máy khác hoặc đã dán ở nơi khác thì app không xóa được.

## Mục đã ghim có trên mọi máy

- Ghim một câu hoặc một ảnh trong lịch sử thì các máy khác của bạn cũng có mục đó. Thứ bạn đang chép trên các máy đó không bị thay.
- Bỏ ghim ở một máy thì các máy khác bỏ ghim theo. Mục đó vẫn nằm trong lịch sử thêm 30 ngày.
- **Xóa** một mục đã ghim thì máy đang dùng xóa hẳn, máy khác chỉ bỏ ghim. **Xóa tất cả** chỉ xóa trên máy đang dùng.
- Máy đang tắt sẽ nhận sau, khi nó và một máy có mục đó cùng có mạng.
- Mục ghi **Chỉ trên máy này** không bao giờ được gửi đi. Chữ dài hơn khoảng 1 MB và ảnh lớn hơn 10 MB cũng chỉ ghim được trên máy đó.
- Muốn tắt: trên máy tính, bỏ chọn **Đồng bộ mục đã ghim** ở khay. Trên điện thoại, mục này nằm ở phần **Lịch sử sao chép** trong **Cài đặt**.
- Mọi máy cần bản 3.13.0 trở lên. Tài khoản đang tắt mã hóa thì không đồng bộ mục ghim.

## Lấy chữ từ ảnh, trên máy tính Windows và điện thoại

1. Trên máy tính: mở lịch sử, bấm chuột phải vào một ảnh rồi chọn **Lấy chữ từ ảnh…**. Trên điện thoại: mở tab **Lịch sử**, bấm dấu ba chấm cạnh ảnh rồi chọn **Lấy chữ từ ảnh**. Trong lúc đọc, bấm **Dừng** để thôi.
2. Xem lại chữ, sửa chỗ sai rồi bấm **Sao chép** (trên điện thoại là **Sao chép chữ**). Chữ đó cũng sang các máy khác như mọi lần chép.

- **Đọc tốt:** ảnh chụp màn hình, tin nhắn, trang quét thẳng, chữ in tiếng Việt và tiếng Anh.
- **Hay sai:** ảnh mờ, chụp nghiêng, hóa đơn in mờ, số 0 có gạch bên trong.
- **Không đọc được:** chữ viết tay, ảnh lật ngược.

Luôn kiểm tra lại số tiền, số điện thoại và tên. Ảnh được đọc ngay trên máy, không gửi đi đâu, và chỉ khi bạn bấm. Sau đó bạn tìm được ảnh bằng chữ có trong ảnh. Chữ có thể là mã OTP, số thẻ hoặc khóa thì không được lưu lại để tìm.

## Gửi tệp

- **Trên máy tính:** bấm chuột phải vào biểu tượng ở khay, chọn **Gửi tệp…**, chọn máy nhận, chọn tệp rồi bấm **Gửi**.
- **Trên điện thoại:** ở tab **Đồng bộ**, bấm **Gửi tệp**, chọn tệp, rồi bấm **Gửi đến** kèm tên máy nhận. Bạn cũng có thể bấm **Chia sẻ** trong app khác rồi chọn ClipCascade.
- Tệp tự lưu vào thư mục `ClipCascade` trong thư mục tải xuống của máy nhận.
- **Cả thư mục:** bấm **Chọn thư mục**. Máy nhận có đúng thư mục đó, không cần nén. Hai máy đều phải dùng bản 3.12.0 trở lên.
- **Mạng đứt giữa chừng:** hai máy chờ tối đa 10 phút rồi tự gửi tiếp từ chỗ dừng. Tắt app thì phải gửi lại.
- Cùng Wi-Fi thì tệp đi thẳng, không giới hạn dung lượng. Khác mạng thì tệp đi qua máy chủ, tối đa 100 MB mỗi lần gửi.
- Gửi giữa hai máy Windows, tường lửa có thể hỏi một lần. Chọn mạng **Private** rồi **Allow access**.

## Gửi khi máy kia đang tắt

Mở **Gửi tệp…** như bình thường. Dưới các máy đang bật có thêm phần **Đang tắt, máy chủ giữ giúp tối đa 24 giờ**. Trên máy tính, chọn một máy ở đó, chọn tệp rồi bấm **Gửi**. Trên điện thoại, chọn tệp trước, rồi bấm **Gửi đến** kèm tên máy ở phần đó.

- Tệp được mã hóa trên máy bạn rồi mới gửi lên. Máy chủ không đọc được, và xóa ngay khi máy kia nhận xong.
- Máy kia bật lên và có mạng thì tệp tự về. Sau 24 giờ mà chưa bật thì máy chủ xóa tệp và báo cho bạn.
- Đổi ý thì bấm **Hủy gửi** ở dòng đang chờ.
- Máy vừa mất mạng có thể mất tới 3 phút mới hiện là đang tắt.
- Máy nhận phải có bản 3.14.0 trở lên, đang bật mã hóa, và đã mở app ít nhất một lần sau khi cập nhật.
- Máy chủ cũng phải đang chạy. Máy chủ nằm trên máy tính ở nhà mà máy tính đó tắt hẳn thì không có gì giữ tệp giúp bạn.
- Mỗi tài khoản gửi chờ được tối đa 2 GB. Tệp nằm trong `May chu\held-files`.

## Link cho người không cài app

**Chú ý:** người khác chỉ mở được link khi máy chủ có địa chỉ `https://`, ví dụ trên Lightsail. Với máy chủ ở nhà, bạn chỉ thử được ngay trên máy tính đang chạy máy chủ, khi app trên đó đăng nhập vào `http://localhost:8080`. Trên điện thoại, app sẽ nói rõ lý do chưa tạo được link.

**Link tải, để đưa tệp cho người khác:**

1. Mở **Gửi tệp…**, chọn **Tạo link tải…**, chọn tệp hoặc thư mục rồi bấm **Tiếp**. Trên điện thoại thì chọn tệp trước, rồi bấm **Tạo link tải…**.
2. Chọn link dùng được bao lâu và tải được mấy lần, rồi bấm **Tạo link**.
3. Khi link sẵn sàng, bấm **Xem link**, rồi **Sao chép link** (trên điện thoại là **Sao chép**) và gửi cho người kia. Họ mở bằng trình duyệt và bấm **Tải về**.

**Link nhận, để người khác gửi tệp cho bạn:**

1. Ở khay chọn **Link của tôi…** (trên điện thoại: **Gửi tệp**, rồi **Link của tôi**), rồi bấm **Tạo link nhận tệp…**.
2. Chọn thời hạn và dung lượng, bấm **Tạo link** rồi gửi link đó đi.
3. Khi có người gửi, app báo **Có người gửi tệp cho bạn**. Mở **Gửi tệp…**, xem tên và dung lượng, rồi bấm **Nhận** hoặc **Không nhận**. Chưa bấm thì chưa có gì về máy.

- Ai có link đều dùng được, nên chỉ gửi cho đúng người. Muốn dừng sớm thì mở **Link của tôi…** và bấm **Xóa**. Trên điện thoại, bấm dấu ba chấm cạnh link rồi chọn **Xóa**.
- Trên điện thoại, **Link của tôi** nằm ở màn hình **Gửi tệp** và ở tab **Chia sẻ**.
- Đừng mở tệp lạ từ người bạn không biết.

## Tạm dừng, mẫu câu và làm sạch link

- **Tạm dừng:** trên máy tính, bấm chuột phải vào biểu tượng ở khay rồi chọn **Tạm dừng**. Trên điện thoại, khi đồng bộ đang chạy, bấm **Tạm dừng đồng bộ** ở tab **Đồng bộ**. Chọn 5, 15, 30 phút hoặc đến khi bật lại. Trong lúc đó app không tự đọc và không tự gửi gì. Thứ bạn tự bấm gửi và tệp đang gửi vẫn đi. Nội dung từ máy khác tới nằm trong lịch sử. Bấm **Tiếp tục đồng bộ** để bật lại sớm.
- **Giữ riêng trên máy tính:** ở khay, vào **Nội dung tôi chép** rồi chọn **Không gửi lần chép tới**. Có chương trình không bao giờ muốn gửi thì cũng ở đó, chọn **Chương trình không đồng bộ…** rồi thêm vào.
- **Bỏ phông và màu:** ở khay, vào **Nội dung tôi chép** rồi chọn **Bỏ định dạng nội dung vừa chép**.
- **Link gọn hơn:** trong lịch sử, bấm **Khác** ở dòng có link (trên điện thoại là nút ba chấm), chọn **Làm sạch link**, xem link mới rồi bấm **Chép link sạch**.
- **Đoạn hay dùng:** mở lịch sử rồi chọn **Mẫu câu**. Viết `{ngày}`, `{giờ}` để tự điền, hoặc `{tên}` để app hỏi khi chép.

## Thiết bị đang đăng nhập

Trên máy tính, chọn **Thiết bị đang đăng nhập…** ở khay. Trên điện thoại, mở **Cài đặt** và bấm **Thiết bị đang đăng nhập**, hoặc bấm **Xem tất cả** cạnh **Thiết bị của bạn** ở tab **Đồng bộ**. Trên trang web, bấm tên của bạn ở góc trên bên phải rồi chọn **Thiết bị đang đăng nhập**. Bấm **Đăng xuất máy này** để cắt một máy ngay. Mất máy thì hãy đổi mật khẩu nữa, vì lịch sử, mẫu câu và khóa mã hóa cũ vẫn còn trên máy đó.

Đăng xuất không xóa lịch sử và mẫu câu. Trước khi đưa máy cho người khác dùng, bạn hãy tự xóa hai phần đó. Trên máy tính, mở lịch sử rồi bấm **Xóa tất cả**, sau đó chọn **Mẫu câu** và bấm **Xóa tất cả** lần nữa. Trên điện thoại, vào tab **Lịch sử**, bấm **Xóa tất cả**, rồi chọn **Mẫu câu**, kéo xuống cuối và bấm **Xóa mọi mẫu câu**.

## Khi gặp trục trặc

| Chuyện gì xảy ra | Thử cách này |
|---|---|
| Điện thoại báo không tìm thấy máy chủ | Kiểm tra hai máy cùng Wi-Fi, cửa sổ máy chủ còn mở và tường lửa đã cho phép mạng Private |
| App không tự thấy máy chủ | Máy chủ phải được mở bằng **start-server.bat**, vì tệp này mới bật việc tự tìm. Vài bộ phát Wi-Fi và Wi-Fi dành cho khách không cho các máy tìm nhau. Gõ tay địa chỉ là được |
| App báo **Máy chủ này đang tắt Chia sẻ** | Đóng cửa sổ máy chủ, bấm đúp **start-server.bat** trong thư mục `May chu`, rồi bấm **Kiểm tra lại**. Máy chủ mở bằng cách khác thì cần đặt `CC_SHARE_ENABLED=true` |
| App báo máy chủ chưa bật link | Cũng làm như dòng trên. Máy chủ mở bằng cách khác thì cần đặt `CC_LINKS_ENABLED=true` |
| App báo link cần máy chủ có HTTPS | Máy chủ ở nhà chưa có địa chỉ `https://`. Xem phần "Link cho người không cài app" |
| Máy đang tắt có trong danh sách nhưng không chọn được | Mở máy đó, cập nhật app lên 3.16.0, bật mã hóa rồi để app kết nối một lần |
| Gửi cho máy đang tắt mà tệp không tới | Máy kia đã đăng xuất hoặc đổi mật khẩu thì máy chủ xóa tệp, app của bạn có báo. Gửi lại |
| Bấm **Nhận** trên trình duyệt mà chưa thấy tệp | Trình duyệt đang hỏi chỗ lưu. Chọn chỗ lưu trong cửa sổ đó. Nếu lỡ đóng cửa sổ, bấm **Nhận** lần nữa hoặc bấm **Lưu vào mục tải xuống** |
| App báo sai mật khẩu dù gõ đúng | Tài khoản có thể đã chuyển sang khóa mới mà máy này còn bản cũ. Cập nhật app lên 3.16.0, đừng gõ lại nhiều lần |
| Điện thoại báo **Đã bị đăng xuất** | Bấm **Đăng nhập lại**, đăng nhập rồi bấm **Bật đồng bộ**. Đăng nhập bằng cách quét mã thì đồng bộ tự chạy |
| App báo một thiết bị khác đang trả lời ở địa chỉ máy chủ | Bộ phát Wi-Fi đã đưa địa chỉ cũ cho máy khác. App tự tìm tiếp. Nếu bạn vừa cài lại máy chủ từ đầu, hoặc vừa tắt việc tự tìm máy chủ, thì đăng xuất rồi đăng nhập lại |
| Đăng nhập được nhưng không nhận gì | Đăng xuất rồi đăng nhập lại trên máy đó. Tài khoản chưa chuyển sang khóa mới thì mục Mã hóa cũng phải giống nhau trên mọi máy |
| App trên điện thoại cuộn bị giật | Mở **Cài đặt**, ở phần "Hiển thị" bật "Giảm hiệu ứng" |
| Một mục trong lịch sử chỉ có dấu chấm, hoặc tự mất | App cho rằng đó có thể là mã OTP, số thẻ hoặc khóa. Xem phần "Mã OTP, số thẻ và khóa bí mật" |
| Nhấn Ctrl+Alt+H không mở lịch sử | Chương trình khác có thể đang dùng phím này. Ở khay, chọn **Phím tắt…** rồi chọn tổ hợp khác |
| Ảnh hoặc tệp chép không sang | Chép và dán nhận tối đa 20 MB mỗi lần. Tệp lớn hơn thì dùng **Gửi tệp** |
| Không thấy máy kia trong danh sách gửi | Máy kia cần bản 3.10.0 trở lên, đang mở app và đăng nhập cùng tài khoản |
| Quên mật khẩu của `admin` | Đóng cửa sổ máy chủ, bấm đúp **dat-lai-mat-khau.bat** trong thư mục `May chu`, gõ `CO` rồi Enter. Ghi lại mật khẩu mới, bật lại máy chủ. Mọi thiết bị phải đăng nhập lại |
| Người khác quên mật khẩu | Đăng nhập trang web bằng `admin`, mở tab **Người dùng**, bấm **Sửa** ở dòng của họ và đặt mật khẩu mới cho họ |
| Muốn làm lại từ đầu | Đóng máy chủ rồi xóa thư mục `May chu\database`. Mọi tài khoản trên máy chủ sẽ mất |

## Cần người khác giúp: gửi gì, bỏ gì

**App trên máy tính:** bấm chuột phải vào biểu tượng ở khay, vào **Trợ giúp**, chọn **Tạo tệp báo lỗi…**. Chưa đăng nhập được thì nút này nằm cuối **Cài đặt nâng cao** ở cửa sổ đăng nhập. App cho bạn xem hết nội dung trước, rồi bạn bấm **Lưu…** và tự gửi tệp đi. Làm ngay sau khi gặp lỗi, vì mỗi lần mở app là nhật ký bắt đầu lại.

**App trên điện thoại:** vào **Cài đặt**, kéo xuống phần cuối tên là **Giới thiệu** và bấm **Tạo tệp báo lỗi**. Chưa đăng nhập được thì nút này nằm cuối màn hình đăng nhập. Xem nội dung tệp, rồi bấm **Lưu tệp** hoặc **Chia sẻ tệp**.

Hai tệp đó không có nội dung bạn chép, tên tệp, tên tài khoản, mật khẩu hay địa chỉ máy chủ.

Đừng gửi thẳng tệp `clipcascade_log.log` hay tệp `DATA` trong thư mục của app. Hai tệp đó chưa được lọc.

**Máy chủ:** nhật ký nằm trong tệp `May chu\logs\clipcascade.log`. Mở bằng Notepad và chỉ chép những dòng sau:

- Dòng có chữ `WARN` hoặc `ERROR` quanh lúc xảy ra lỗi.
- Các dòng bắt đầu bằng khoảng trắng hoặc `Caused by` ngay bên dưới dòng `ERROR`.
- Dòng có chữ `Started`, để biết lần khởi động gần nhất.

Trước khi gửi, hãy xóa tên đăng nhập, địa chỉ IP, tên miền, tên máy và đường dẫn có tên của bạn. Thay bằng dấu `…` là được. Không gửi tệp nào trong thư mục `database`, và đừng chụp cả màn hình có mật khẩu đầu tiên.

## Khóa mới: không bắt buộc, làm sau cùng

**Được gì:** nội dung bạn chép được bảo vệ tốt hơn. Hiện nay khóa mã hóa tính thẳng từ mật khẩu, nên ai nghe được mạng hoặc điều khiển máy chủ có thể dò mật khẩu ngắn rồi đọc nội dung. Khóa mới là một khóa ngẫu nhiên, và dò mật khẩu chậm hơn rất nhiều.

**Đổi lại:**

- Bạn phải đặt mật khẩu mới và đăng nhập lại một lần trên mọi máy.
- Máy còn bản cũ sẽ báo sai mật khẩu dù bạn gõ đúng.
- Trang web không còn ô gửi chữ, và không tắt mã hóa được nữa. Hai điều này chỉ áp dụng cho tài khoản đã chuyển.

App không bao giờ tự chuyển. Bạn chưa bấm thì mọi thứ như cũ.

**Cách làm:**

1. Kiểm tra mọi máy đã có bản 3.13.0 trở lên. Trên máy tính, số bản nằm ở khay, trong **Trợ giúp**. Trên điện thoại, nó nằm trong **Cài đặt**, phần **Giới thiệu** ở cuối.
2. Sao lưu: đóng cửa sổ máy chủ, chép thư mục `May chu\database` sang chỗ khác, ví dụ `D:\ClipCascade\database truoc khoa moi`. Ghi lại mật khẩu đang dùng. Rồi chạy lại **start-server.bat**.
3. Trên máy tính, chọn **Chuyển sang khóa mới…** ở khay. Gõ mật khẩu hiện tại và mật khẩu mới, hoặc bấm **Tạo mật khẩu giúp mình**. Ghi mật khẩu mới ra giấy rồi bấm **Chuyển ngay**.
4. Trên điện thoại, ở tab **Đồng bộ**, bấm **Đăng nhập lại**. Dễ nhất là quét mã: trên máy tính chọn **Thêm điện thoại…**, trên điện thoại bấm **Quét mã**.
5. Trên các máy tính khác, chọn **Đăng nhập lại…** ở khay rồi gõ mật khẩu mới.

Lỡ gõ mật khẩu mới vào một app bản cũ thì cập nhật app đó, rồi đổi mật khẩu thêm một lần trên trang web.

**Muốn quay lại cách cũ:**

1. Đóng cửa sổ máy chủ. Đổi tên thư mục `May chu\database` thành `database moi`, chép bản sao lưu ở bước 2 vào chỗ đó và đặt tên là `database`.
2. Chạy **start-server.bat**. Mật khẩu là mật khẩu cũ.
3. Đăng nhập lại trên từng máy bằng mật khẩu cũ. App sẽ hỏi có đăng nhập theo cách cũ không, bạn bấm **Vẫn đăng nhập**.

Muốn quay hẳn về bản cũ thì làm theo phần "Muốn quay lại bản cũ" ở đầu trang. Thư mục `May chu cu` còn tài khoản với mật khẩu cũ, và mọi máy phải đăng nhập lại bằng mật khẩu đó.

Đã chuyển rồi mà mất một máy thì hãy đổi mật khẩu trên trang web. Mọi máy phải đăng nhập lại và tài khoản có khóa mới, nên máy bị mất không đọc được gì thêm.

## Cần biết

- Địa chỉ `http://` chỉ nên dùng trong mạng nhà bạn. Muốn dùng ngoài Internet thì cần một máy chủ có địa chỉ `https://`, ví dụ máy thuê trên Lightsail.
- Địa chỉ của máy chủ trong Wi-Fi đôi khi đổi, hay gặp sau khi khởi động lại bộ phát. App đã đăng nhập sẽ tự tìm lại đúng máy chủ đó, thường trong vòng một phút, không phải làm gì.
- Đừng mở máy chủ bản 3.13.0 trở xuống ra Internet, vì người lạ làm treo được. Từ bản 3.14.0 lỗi này đã được chặn. Khi có người giúp bạn mở máy chủ ra Internet, nhắc họ tắt việc tự tìm máy chủ: đặt `CC_DISCOVERY_ENABLED=false` trước khi chạy **start-server.bat**.
- Tệp `May chu\database\server_key.pem` là chìa khóa để các app nhận ra máy chủ của bạn. Giữ nó cùng thư mục `database`, đừng gửi cho ai.
- Mỗi lần bật lại máy tính, bấm đúp **start-server.bat** trước. App nào đang mở sẽ tự nối lại, không phải nhập lại mật khẩu.
- Muốn giữ một bản sao lưu thì đóng cửa sổ máy chủ rồi chép thư mục `May chu\database`. Thư mục `May chu\held-files` chỉ chứa tệp đang chờ máy tắt, không cần chép. Khi dùng lại bản đó, mật khẩu cũng quay về lúc sao lưu. Máy bị mất sau lúc đó lại vào được, nên hãy đổi mật khẩu thêm một lần.
- Sau khi cập nhật app trên điện thoại, đồng bộ tự chạy lại. Với Android 11 trở xuống, bạn bấm vào thông báo **Đồng bộ đã dừng** để bật lại.
- App báo khi có bản mới, nhưng không tự tải hay tự cài. Muốn tắt thì bỏ chọn **Báo khi có bản mới**: trên điện thoại ở **Cài đặt**, phần **Thông báo**, trên máy tính ở khay, vào **Trợ giúp** rồi chọn **Kiểm tra bản mới…**.
- ClipCascade dựa trên dự án mã mở của Sathvik Rao, giấy phép GPL-3.0. Bản sao giấy phép nằm trong gói.

## Chia sẻ với người khác

Dùng khi muốn gửi cho máy không đăng nhập tài khoản của bạn. Hai bên gửi được tệp, link và tin nhắn ngắn.

1. Máy chủ phải được mở bằng **start-server.bat**. Máy thứ nhất mở **Chia sẻ**: trên điện thoại là tab **Chia sẻ**, trên máy tính là mục **Chia sẻ với người khác…** ở khay.
2. Máy thứ hai quét mã hoặc gõ 6 số.
3. Xem hai máy có hiện cùng một số không, rồi bấm **Đồng ý** trên máy thứ nhất. Nếu gõ 6 số thì máy thứ hai cũng bấm **Có**.

Trong lúc so số bạn có thể chuyển sang app khác để nhắn cho người kia, hai máy giữ kết nối thêm tối đa 2 phút.

Máy chủ trên máy tính ở nhà chưa có địa chỉ `https://`, nên lúc này chỉ thử được giữa app trên điện thoại và trình duyệt trên chính máy tính chạy máy chủ, hoặc giữa hai điện thoại có app. Khi máy chủ nằm trên Lightsail thì người kia chỉ cần trình duyệt, ở đâu cũng được.
