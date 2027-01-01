# Phát hành bản đầu tiên

Viết ngày 30/12/2026. App báo có bản mới dựa vào tệp `version.json` trên nhánh `main`. Tệp đó chỉ đổi sau khi trang tải đã có bản mới, nên hiện giờ chưa ai được báo gì. Quy trình nằm trong `.github/workflows/release.yml`. **Mình mới đọc, sửa và chạy thử từng phần bằng dữ liệu giả. Cả quy trình chưa chạy thật lần nào.**

## Điều quan trọng nhất: khóa ký của app Android

- Android chỉ cho cài đè khi bản mới ký cùng khóa với bản đang có.
- Bản dùng thử ký bằng khóa thử, ai cũng tải được khóa này trên trang mã nguồn. Bản phát hành phải ký bằng khóa riêng của bạn.
- Vì vậy ai đang dùng bản thử phải **gỡ app ra một lần** rồi mới cài được bản phát hành. Lịch sử và cài đặt trong điện thoại sẽ mất, và phải đăng nhập lại. Từ lần sau thì cài đè bình thường.
- Khóa do bạn tạo và giữ. **Mất khóa hoặc quên mật khẩu thì không ai cập nhật được nữa**, mọi người lại phải gỡ ra cài lại. Lộ khóa thì người khác làm được bản giả cài đè lên app của bạn.

## Bạn cần quyết

| Việc | Đề nghị của mình |
|---|---|
| Khi nào phát hành | Sau khi bạn thử xong bản mới nhất trên máy thật |
| Có macOS và Linux không | Chưa. Lần đầu chỉ cần Windows, Android và máy chủ |
| Có đưa máy chủ lên Docker Hub không | Chưa. Để trống ba mục Docker ở dưới là quy trình tự bỏ qua |
| Có mua chứng chỉ ký cho Windows không | Chưa. Không mua thì Windows cảnh báo, người dùng bấm **More info** rồi **Run anyway** |
| Giấy phép | Phát hành là phân phối phần mềm theo GPL-3.0, xem `LICENSE_NOTE.md` |

## Làm từng bước

**1. Tạo khóa.** Mở PowerShell trong một thư mục riêng, ngoài thư mục mã nguồn. Gói dùng thử có sẵn công cụ `keytool`, bạn sửa đường dẫn cho đúng máy mình:

```
& "D:\ClipCascade\May chu\runtime\bin\keytool.exe" -genkeypair -keystore clipcascade-phat-hanh.jks -alias clipcascade -keyalg RSA -keysize 4096 -validity 10000 -dname "CN=ClipCascade"
```

Lệnh hỏi mật khẩu hai lần. Đặt mật khẩu dài, chỉ dùng chữ không dấu và số. Đừng ghi tên thật vào `-dname`, vì ai có app cũng xem được.

**2. Cất khóa.** Chép tệp `.jks` ra hai nơi khác nhau, ví dụ USB và kho lưu trữ riêng, và cất mật khẩu trong trình quản lý mật khẩu. GitHub không cho xem lại những gì bạn nhập vào ở bước 3, nên đó không phải bản sao. Đừng gửi khóa hay mật khẩu cho ai, kể cả vào khung chat.

**3. Đưa khóa cho GitHub.** Trên trang dự án, vào **Settings > Secrets and variables > Actions**. Lệnh này chép nội dung khóa vào bộ nhớ tạm. Tắt đồng bộ ClipCascade và lịch sử sao chép trước khi chạy:

```
[Convert]::ToBase64String([IO.File]::ReadAllBytes("$PWD\clipcascade-phat-hanh.jks")) | Set-Clipboard
```

| Loại | Tên, gõ đúng từng chữ | Giá trị |
|---|---|---|
| Secret | `ANDROID_KEYSTORE_BASE64` | Đoạn vừa chép |
| Secret | `ANDROID_KEYSTORE_PASSWORD` | Mật khẩu ở bước 1 |
| Secret | `ANDROID_KEY_PASSWORD` | Cũng mật khẩu đó |
| Variable | `ANDROID_KEYSTORE_FILENAME` | `clipcascade-phat-hanh.jks` |
| Variable | `ANDROID_KEY_ALIAS` | `clipcascade` |
| Để trống | `DOCKER_IMAGE_NAME`, `DOCKERHUB_USERNAME` (variable), `DOCKERHUB_TOKEN` (secret) | Chỉ cần khi dùng Docker Hub |

`GITHUB_TOKEN` thì GitHub tự có.

**4. Gộp vào `main`.** Đây là lúc phát hành: tiêu đề của yêu cầu gộp (pull request) bắt đầu bằng `feat`, `fix` hay `perf` là quy trình chạy ngay. Lần đầu dùng `feat(windows,android,server): bản đầu tiên`. Muốn đưa mã vào `main` mà chưa phát hành thì đặt tiêu đề `chore: gộp mã`, và phát hành sau bằng một yêu cầu gộp khác có tiêu đề `feat`. Trong phần mô tả, viết một hai câu vào mục **Notice (vi)** và **Notice (en)**, mỗi mục tối đa 300 ký tự. App sẽ hiện câu đó.

**5. Chờ rồi kiểm tra.** Xem thẻ **Actions**. Xong thì trang **Releases** có bản mới, gồm `ClipCascade.exe`, `ClipCascade.msi`, `ClipCascade.apk`, `ClipCascade-May-chu-Windows.zip` (máy chủ kèm Java), `clipcascade-may-chu.tar.gz` (cho máy thuê) và `ClipCascade-Server-JRE_21.jar` kèm tệp giấy phép `ClipCascade-Server-licences.txt`. Tự cài thử một lần. Người dùng được báo trong khoảng một ngày.

Số phiên bản tự tính và luôn cao hơn bản thử. Bản thử cuối là 3.15.0 thì bản đầu tiên là **3.16.0**.

## Khi có gì sai

| Chuyện gì xảy ra | Cách xử lý |
|---|---|
| Thiếu khóa hoặc gõ sai tên | Quy trình dừng ngay ở bước đầu và ghi tên còn thiếu. Bổ sung rồi bấm **Re-run** |
| Một phần làm hỏng | Không có gì được phát hành, `version.json` giữ nguyên, không ai được báo. Sửa rồi chạy lại |
| Trang tải có bản mới nhưng app không báo | Bước cuối không ghi được vào `main`, thường vì nhánh bị khóa. Cho `github-actions[bot]` quyền ghi rồi chạy lại phần `release` |
| Bản vừa phát hành có lỗi nặng | Sửa rồi phát hành bản `fix(...)` tiếp theo. Đừng xóa bản cũ khi chưa có bản mới, vì nút **Mở trang tải** sẽ dẫn tới bản khác |

## Mình biết từ đâu

- **Đọc trong mã nguồn hoặc đã chạy thử:** tên các mục ở bước 3, số phiên bản, tên tệp, thứ tự các bước, khóa của bản thử, `keytool` có trong gói máy chủ.
- **Theo trí nhớ, chưa thử:** quy định cài đè của Android, cảnh báo của Windows, tên nút trên GitHub.
