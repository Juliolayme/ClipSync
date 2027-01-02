# Đưa máy chủ ClipCascade lên máy thuê Lightsail

Làm xong, máy tính và điện thoại của bạn dùng được ở bất cứ đâu, không cần chung Wi-Fi. Bạn cần khoảng 30 phút và không cần biết trước về máy chủ.

**Chưa kiểm tra:** những gì viết về trang web, nút bấm, giá và lượng truyền của Amazon là theo mình nhớ. Tên nút có thể khác. Bộ cài đã chạy thử trên máy Ubuntu của GitHub, chưa chạy trên Lightsail thật.

**Hãy dùng gói máy chủ của bản 3.16.0.** Máy chủ đến hết bản 3.13.0 có lỗi: người lạ gửi dữ liệu thật chậm, không cần tài khoản, cũng làm máy chủ ngừng trả lời mọi người. Ở nhà thì ít khi gặp, còn trên Internet thì phải chặn. Lỗi này đã được chặn từ bản 3.14.0. Từ bản 3.15.0, việc sao lưu mỗi đêm cũng đã được sửa: Docker từ chối bật lại máy chủ thì bộ sao lưu tự thử lại, trước đây máy chủ có thể tắt tới sáng. Xem số bản ở trang web: đăng nhập bằng `admin`, vào tab **Máy chủ**, xem phần **Bản mới**.

**Chưa cần cài ngay.** Bước 1 đến bước 4 chỉ chuẩn bị và xem máy, không cài gì. Làm tới đó rồi dán kết quả vào chat. Khi bạn đồng ý cài thì mới làm tiếp bước 5.

## 1. Chuẩn bị

- Máy Lightsail chạy **Ubuntu 22.04 hoặc 24.04**, 4 GB bộ nhớ.
- Tệp `clipcascade-may-chu.tar.gz`.
- Một tên miền, nếu có. Chưa có thì bộ cài đề nghị một tên miễn phí tạo từ địa chỉ IP. Tên đó đủ để thử, nhưng đổi địa chỉ IP là mọi app phải đăng nhập lại. Định cho nhiều người dùng thì nên có tên miền riêng ngay từ đầu.

Nếu máy đang chạy thứ khác, hãy tạo một bản chụp (**snapshot**) trên trang Lightsail trước. Có gì sai thì quay lại được.

## 2. Hai việc trên trang Lightsail

Chỉ bạn làm được hai việc này. Mở máy của bạn, chọn thẻ **Networking**:

1. **Địa chỉ cố định:** bấm **Attach static IP**. Không có bước này thì tắt rồi bật máy là đổi địa chỉ. Theo mình nhớ thì miễn phí khi đang gắn vào máy.
2. **Tường lửa (IPv4 Firewall):** thêm **HTTP (TCP 80)** và **HTTPS (TCP 443)**. Giữ nguyên SSH (22) để còn vào được máy. **Không mở 8080.**

Có tên miền thì vào nơi quản lý tên miền, tạo bản ghi **A** trỏ về địa chỉ cố định. Đừng tạo bản ghi AAAA.

## 3. Chép gói lên máy

1. Trên trang Lightsail, tải khóa SSH của máy về, là một tệp `.pem`.
2. Trên Windows, mở **PowerShell** trong thư mục chứa cả hai tệp, rồi chạy lệnh dưới đây. Thay tên khóa và địa chỉ của bạn vào:

```
scp -i khoa-cua-ban.pem clipcascade-may-chu.tar.gz ubuntu@DIA-CHI-IP:
```

3. Vào máy bằng nút **Connect using SSH** trên trang Lightsail, hoặc bằng lệnh:

```
ssh -i khoa-cua-ban.pem ubuntu@DIA-CHI-IP
```

Đừng gửi tệp `.pem` cho ai và đừng dán nội dung của nó vào khung chat.

## 4. Kiểm tra máy

```
tar -xzf clipcascade-may-chu.tar.gz
cd clipcascade-may-chu
sudo ./kiem-tra.sh
```

Lệnh này chỉ xem, không đổi gì. Kết quả không có mật khẩu nên bạn dán vào chat hỏi được. Trong đó có địa chỉ IP và tên các chương trình đang chạy. Cuối cùng là một câu kết luận:

| Kết luận | Làm gì tiếp |
|---|---|
| Cài được ngay | Dán kết quả vào chat. Khi đã quyết định cài thì sang bước 5 |
| Phải đi chung với máy chủ web đang có | Xem mục "Máy đã có website" ở dưới |
| Chưa cài được | Xem lý do ngay bên dưới câu đó |

## 5. Cài đặt

```
sudo ./cai-dat.sh
```

1. Gõ tên miền, hoặc nhấn Enter để dùng tên miễn phí.
2. Đọc những việc bộ cài sắp làm, gõ `có` rồi Enter.
3. Chờ vài phút. Cuối cùng màn hình hiện địa chỉ, tên `admin` và mật khẩu đầu tiên. Chép lại ngay, vì mật khẩu chỉ hiện một lần.

Lỡ mất mật khẩu thì xem lại bằng `sudo cat /opt/clipcascade/du-lieu/initial_admin_password.txt`. Tệp này tự xóa khi bạn đổi mật khẩu. Quên mật khẩu đã đổi thì xem mục **Khi gặp trục trặc**.

## 6. Đăng nhập lần đầu

1. Mở địa chỉ `https://…` vừa hiện, đăng nhập bằng `admin`.
2. Bấm tên của bạn ở góc trên bên phải (trên điện thoại chỉ có hình người), chọn **Đổi mật khẩu**. Đặt mật khẩu dài và riêng: mật khẩu này cũng tạo ra khóa mã hóa.
3. Muốn cho người khác dùng thì vào tab **Người dùng**, bấm **Thêm người dùng**. Người lạ không tự đăng ký được.

Mở trang web trên điện thoại thì các tab **Thiết bị**, **Người dùng** và **Máy chủ** nằm ở cuối màn hình.

## 7. Nối máy tính và điện thoại

1. **Windows:** mở app, điền địa chỉ `https://…`, tên và mật khẩu. Đang đăng nhập máy chủ ở nhà thì bấm biểu tượng ở khay, chọn **Đăng xuất và thoát**, rồi mở lại app.
2. **Điện thoại:** trên máy tính, bấm biểu tượng ở khay, chọn **Thêm điện thoại…**. Trên điện thoại, mở ClipCascade, bấm **Quét mã**. Thấy hai máy hiện cùng một số thì bấm **Cho vào** trên máy tính.

Mọi máy phải để mục mã hóa giống nhau.

## 8. Chuyển từ máy chủ ở nhà

Chỉ có một mình bạn thì không cần chuyển: cứ đăng nhập lại như bước 7. Muốn giữ nguyên các tài khoản thì:

1. Đóng cửa sổ máy chủ ở nhà.
2. Chép tệp dữ liệu lên máy thuê:

```
scp -i khoa-cua-ban.pem "May chu\database\clipcascade.mv.db" ubuntu@DIA-CHI-IP:
```

3. Trên máy thuê:

```
sudo /opt/clipcascade/khoi-phuc.sh ~/clipcascade.mv.db
rm ~/clipcascade.mv.db
```

Tên và mật khẩu ở nhà giờ dùng được trên máy thuê, thay cho mật khẩu đầu tiên ở bước 5. Mỗi thiết bị phải đăng nhập lại một lần với địa chỉ mới. Lịch sử sao chép nằm trên từng máy nên không bị ảnh hưởng. Nếu máy chủ ở nhà còn dùng mật khẩu mặc định cũ `admin123`, hãy đổi trước khi chuyển.

## 9. Sao lưu

| Muốn gì | Lệnh |
|---|---|
| Sao lưu ngay | `sudo /opt/clipcascade/sao-luu.sh` |
| Tự sao lưu mỗi đêm | `sudo /opt/clipcascade/sao-luu.sh --moi-dem` |
| Xem các bản đang có và khôi phục | `sudo /opt/clipcascade/khoi-phuc.sh` |

Máy chủ dừng khoảng nửa phút trong lúc sao lưu rồi tự chạy lại. Máy giữ 7 bản mới nhất.

Docker có lúc từ chối bật lại máy chủ. Khi đó bộ sao lưu tự thử tới 6 lần, mỗi lần cách nhau 5 giây. Xem kết quả của đêm gần nhất bằng `sudo cat /opt/clipcascade/sao-luu/lan-cuoi.txt`. Nếu ở đó ghi "Máy chủ đang TẮT" thì chạy `sudo /opt/clipcascade/cai-dat.sh`.

Sau khi khôi phục, mọi thiết bị phải đăng nhập lại, bằng mật khẩu của lúc sao lưu. Mật khẩu đặt sau lúc đó không còn đúng. Nếu có máy bị mất hoặc đã bỏ sau lúc sao lưu, hãy đổi mật khẩu thêm một lần.

Bản sao lưu không có tệp đang chờ máy tắt, vì sau khi khôi phục không máy nào nhận được nữa.

Bản sao lưu nằm trên chính máy đó, nên mất máy là mất luôn. Thỉnh thoảng hãy tạo snapshot trên trang Lightsail. **Bản sao lưu chứa tài khoản và phiên đăng nhập của mọi người, đừng gửi cho ai.**

## 10. Cập nhật

Chép gói mới lên như bước 3 rồi chạy:

```
rm -rf clipcascade-may-chu
tar -xzf clipcascade-may-chu.tar.gz
cd clipcascade-may-chu
sudo ./cap-nhat.sh
```

Lệnh này tự sao lưu trước. Bản mới không chạy được thì máy tự quay lại bản cũ cùng dữ liệu cũ.

## Máy đã có website

Khi cổng 80 hoặc 443 đang bận, bộ cài dừng lại và không đổi gì. ClipCascade khi đó phải đứng sau máy chủ web đang có:

1. Chạy `sudo ./cai-dat.sh --sau-proxy --ten-mien clip.ten-mien-cua-ban.com`.
2. Thêm đoạn mà bộ cài in ra vào nginx, Caddy hoặc Traefik. Hãy giữ đủ các dòng trong đoạn đó. Đoạn này dành cho máy chủ web nhận khách trực tiếp. Nếu phía trước còn một lớp nữa như Cloudflare thì hãy hỏi trước, vì khi đó mọi người bị tính là một địa chỉ và một người thử sai mật khẩu có thể làm người khác bị khóa theo.

Sửa nhầm máy chủ web có thể làm website đang chạy bị ngừng. Chưa chắc thì dán kết quả của `kiem-tra.sh` vào chat để hỏi trước. Chưa có mẫu cho Apache.

## Đổi cấu hình

Mở `sudo nano /opt/clipcascade/cau-hinh.env`. Mỗi mục có ghi chú tiếng Việt. Sửa xong thì chạy `sudo /opt/clipcascade/cai-dat.sh`.

| Mục | Đang đặt | Vì sao |
|---|---|---|
| Mỗi lần chép và dán | 10 MB | Mỗi lần chép được gửi tới mọi máy của bạn, tốn lượng truyền hằng tháng |
| Mỗi lần gửi tệp qua máy chủ | 200 MB | Chỉ dùng khi hai máy không nối thẳng được. 200 MB tốn khoảng 400 MB của tháng |
| Mỗi tài khoản trong một ngày qua máy chủ | 2 GB, tính cả vào lẫn ra | Khoảng 1 GB tệp. Một người không dùng hết phần của mọi người |
| Cả máy chủ trong một tháng | 1.000 GB, tính cả vào lẫn ra | Hết mức thì tệp chỉ đi thẳng giữa hai máy cho đến tháng sau |
| Tệp máy chủ giữ giúp cho máy đang tắt | 1 GB mỗi tài khoản, 10 GB cả máy chủ | Tệp đã mã hóa, giữ tối đa 24 giờ rồi xóa. Tính vào mức của ngày và tháng một lần lúc vào, một lần lúc ra |
| Link tải tệp và link nhận tệp | bật | Người có link tải hoặc gửi tệp bằng trình duyệt, không cần tài khoản. Tệp của link giữ tối đa 7 ngày, nằm trong mức 1 GB và 10 GB ở trên, và tính vào lượng truyền của tài khoản đã tạo link. Đặt `CC_LINKS_ENABLED=false` là tắt |
| Tệp của người không có tài khoản qua máy chủ | tắt | Người lạ không nhờ máy chủ của bạn chuyển tệp ở trang Chia sẻ được. Xem thêm phần "Người lạ và lượng truyền" ở dưới |
| Ngày và tháng tính theo giờ | Việt Nam | Mức của ngày và tháng bắt đầu lại lúc 0 giờ ở đây |
| Tự đăng ký | tắt | Chỉ bạn tạo tài khoản |

**Xem đã dùng bao nhiêu:** đăng nhập bằng `admin`, vào tab **Máy chủ**, kéo xuống phần **Chuyển giúp giữa các máy**. Mức tháng là `CC_RELAY_MONTHLY_GiB` trong cấu hình. Hãy so mức đó với gói của bạn trên trang Lightsail rồi sửa cho hợp, vì vượt gói có thể bị tính thêm tiền. Mức này chỉ tính tệp và tin nhắn đi qua máy chủ, chưa tính chép và dán, nên thỉnh thoảng vẫn nên xem lượng truyền trên trang Lightsail.

Bộ cài giữ nguyên cấu hình cũ khi cập nhật. Nếu tệp cấu hình của bạn chưa có `CC_RELAY_MONTHLY_GiB` thì chưa có mức tháng, hãy tự thêm dòng `CC_RELAY_MONTHLY_GiB=1000`. Chưa có `CC_TIME_ZONE` thì thêm `CC_TIME_ZONE=Asia/Ho_Chi_Minh`, không thì ngày mới bắt đầu lúc 7 giờ sáng. Chưa có `CC_HELD_FILES_ACCOUNT_MiB` và `CC_HELD_FILES_TOTAL_GiB` thì máy chủ giữ giúp tới 2 GB mỗi tài khoản và 20 GB tất cả. Muốn ít hơn thì thêm hai dòng đó, ví dụ `CC_HELD_FILES_ACCOUNT_MiB=1024` và `CC_HELD_FILES_TOTAL_GiB=10`. Chưa có `CC_LINKS_ENABLED` thì link đang tắt, muốn dùng thì thêm dòng `CC_LINKS_ENABLED=true`.

### Người lạ và lượng truyền

Trang đăng nhập, trang Chia sẻ và hai trang của link mở được từ mọi nơi trên Internet, nên người lạ cũng làm tốn một ít lượng truyền. Máy chủ giới hạn cho **mỗi địa chỉ mạng**:

- Tải trang và hình: 72 MB, cứ 2 giờ đầy lại.
- Ghép máy ở trang Chia sẻ: 4 MB, cứ 10 phút đầy lại. Quá 128 MB trong một ngày thì chậm đi 4 lần.
- Bắt đầu tải hoặc gửi bằng link: 60 lần, cứ 10 phút đầy lại. Không có link thì không tải và không gửi được gì.
- Mở kết nối: 120 lần một phút, và 40 kết nối cùng lúc.

Các mức này chặn một người nghịch từ một mạng. Chúng **không chặn được** người cố tình tấn công bằng nhiều địa chỉ, hoặc chỉ gửi dữ liệu dồn dập tới máy mà không cần trả lời. Kiểu đó vẫn tốn lượng truyền, và mức tháng ở trên không dừng được nó.

Vì vậy hãy đặt **cảnh báo** cho lượng truyền hoặc cho tiền trên trang của Amazon. Theo mình nhớ, chưa kiểm tra lại: trong Lightsail, mở máy, thẻ **Metrics**, chọn lượng truyền ra rồi thêm cảnh báo qua email. Trang thanh toán của AWS có mục **Budgets** để báo khi tiền trong tháng vượt mức bạn đặt. Có cảnh báo mà không phải bạn dùng nhiều thì tắt máy tạm thời trên trang Lightsail là ngừng tốn thêm.

## Khi gặp trục trặc

| Chuyện gì xảy ra | Thử cách này |
|---|---|
| Báo đã chạy nhưng chưa có HTTPS | Mở cổng 80 và 443 trên trang Lightsail, kiểm tra tên miền trỏ đúng địa chỉ. Chờ vài phút, máy chủ tự thử lại |
| Dùng tên miễn phí mà mãi không có HTTPS | Nơi cấp chứng chỉ có thể đã hết lượt cho tên này. Chờ vài giờ hoặc dùng tên miền riêng |
| Trang báo 502 | Máy chủ đang khởi động. Chờ một phút |
| Không mở được trang, trước đó vẫn được | Chạy `sudo /opt/clipcascade/cai-dat.sh`. Lệnh này không làm mất dữ liệu |
| Đổi địa chỉ hoặc tên miền | Sửa `CLIPCASCADE_TEN_MIEN` trong cấu hình rồi chạy lại `cai-dat.sh`. Mọi app đăng nhập lại với địa chỉ mới |
| Quên mật khẩu của `admin` | Chạy `sudo /opt/clipcascade/dat-lai-mat-khau.sh`. Mật khẩu mới chỉ hiện một lần. Mọi thiết bị phải đăng nhập lại |
| Bị khóa vì sai mật khẩu nhiều lần | Chờ số phút ghi trên màn hình |
| Cần gửi nhật ký để hỏi | Xem mục "Gửi nhật ký để hỏi" ngay dưới đây |

### Gửi nhật ký để hỏi

Lệnh này lấy những dòng đáng xem trong một giờ gần nhất và che địa chỉ mạng:

```
sudo docker logs --since 1h clipcascade-clipcascade-1 2>&1 | grep -E 'WARN|ERROR|Caused by|Started' | sed -E 's/[0-9]{1,3}(\.[0-9]{1,3}){3}/[IP]/g; s/([0-9a-fA-F]{0,4}:){3,}[0-9a-fA-F]{0,4}/[IP]/g' | tail -n 60
```

Lỗi xảy ra lâu hơn thì đổi `1h` thành `6h` hoặc `24h`. Lệnh chưa biết tên của bạn, nên trước khi dán vào đâu hãy đọc qua và xóa:

- tên đăng nhập và tên thiết bị,
- tên miền của bạn,
- địa chỉ email, nếu có.

Đừng gửi: kết quả của lệnh `docker inspect`, tệp `cau-hinh.env`, tệp `.pem`, bản sao lưu và mọi thứ trong `/opt/clipcascade/du-lieu`. Mật khẩu đầu tiên hiện trên màn hình lúc cài cũng không được dán vào đâu. Lỗi ở app thì app tự tạo được tệp báo lỗi đã lọc: trên máy tính ở khay, vào **Trợ giúp**, chọn **Tạo tệp báo lỗi…**; trên điện thoại mở **Cài đặt**, ở phần **Giới thiệu** cuối trang bấm **Tạo tệp báo lỗi**.

## Gỡ bỏ

`sudo /opt/clipcascade/go-bo.sh` gỡ chương trình và giữ lại dữ liệu. Lệnh hỏi riêng nếu bạn muốn xóa cả dữ liệu. Máy thuê vẫn tính tiền cho đến khi bạn xóa máy trên trang Lightsail.

## Máy chủ thấy gì và không thấy gì

Khi bật mã hóa đầu cuối trong app:

| Máy chủ thấy | Máy chủ không thấy |
|---|---|
| Tên đăng nhập, địa chỉ IP, tên thiết bị | Chữ, ảnh và tệp bạn chép |
| Ai gửi, lúc nào, nặng bao nhiêu | Tên và nội dung của tệp gửi bằng **Gửi tệp** |
| Dạng đã băm của mật khẩu | Mật khẩu nguyên chữ của bạn |

- **Tắt mã hóa** thì ai điều khiển được máy chủ cũng đọc được nội dung đi qua.
- Khóa mã hóa được tạo từ mật khẩu. Mật khẩu ngắn hoặc dễ đoán thì người lấy được dữ liệu máy chủ có thể dò ra.
- Trang web do máy chủ gửi xuống. Ai chiếm được máy chủ có thể sửa trang để lấy mật khẩu bạn gõ vào đó.
- Tệp gửi cho máy đang tắt nằm trên ổ đĩa của máy chủ, đã mã hóa, tối đa 24 giờ. Tệp của link cũng vậy, tối đa 7 ngày. Khóa nằm trong phần sau dấu `#` của link, trình duyệt không gửi phần đó cho máy chủ. Vì vậy ai có link là mở được. Tệp khác chỉ đi qua, không được ghi xuống ổ đĩa.
- Cơ sở dữ liệu dùng khóa có sẵn trong mã nguồn công khai, nên hãy coi như không mã hóa. An toàn dựa vào việc không ai khác vào được máy này.
