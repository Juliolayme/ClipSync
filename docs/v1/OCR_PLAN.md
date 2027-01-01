# Lấy chữ từ ảnh: chọn cách nào

Ngày viết: 30/12/2026. Phần này dành cho bạn, chi tiết ở dưới.

**Cập nhật 31/12/2026:** bạn đã đồng ý thêm Tesseract. Đọc thử 40 ảnh đạt, phần Windows đã làm trên nhánh `feat/ocr-windows`. Kết quả ở mục 8.

**Cập nhật 01/01/2027:** phần Android đã làm trên nhánh `feat/ocr-android`, đọc ra cùng kết quả với bản Windows. Chi tiết ở mục 9. Chưa thử trên điện thoại thật.

## Tóm tắt cho bạn

**Bạn sẽ có gì.** Trong lịch sử, bấm chuột phải vào một ảnh (điện thoại: nút trên mục ảnh) rồi chọn **Lấy chữ từ ảnh**. App hiện chữ đọc được để bạn xem và sửa, rồi bấm **Chép**. Từ đó tìm trong lịch sử bằng chữ trong ảnh cũng ra ảnh đó.

**Riêng tư.**

- App chỉ đọc ảnh khi bạn bấm, không tự đọc ảnh nào.
- Việc đọc diễn ra trên máy của bạn. Ảnh không gửi đi đâu để đọc.
- Chữ đọc được cất trong lịch sử đã mã hóa, xóa ảnh là mất theo.
- Bấm **Chép** thì chữ được đồng bộ sang máy khác như mọi lần chép.
- Nội dung bị đánh dấu nhạy cảm không vào lịch sử nên không bị đọc. Có một ngoại lệ hiếm, ghi ở mục 6.

**Các cách đã xem.**

| Cách | Tiếng Việt | Vướng gì |
|---|---|---|
| Có sẵn trong Windows | Không có. Đã thử: "Hóa đơn" ra "H6a ddn" | Miễn phí, không nặng thêm, nhưng chỉ dùng được cho tiếng Anh |
| **Tesseract** (Windows và Android) | Có dữ liệu tiếng Việt riêng | App Windows nặng thêm khoảng 28 MB. Ảnh chụp nghiêng hoặc mờ thường đọc kém |
| ML Kit của Google (Android) | Có, theo mình nhớ | Không phải mã mở. Đi cùng giấy phép GPL-3.0 của app được không thì phải hỏi luật sư |
| PaddleOCR | Bản nhỏ mới nhất thiếu 88 trong 104 chữ có dấu đã kiểm | Nặng hơn Tesseract, nhiều việc hơn |

**Đề xuất: Tesseract cho cả hai app, làm Windows trước.** Miễn phí, mã mở, giấy phép Apache-2.0 thường được coi là đi cùng GPL-3.0 được.

Mình chưa đo Tesseract đọc tiếng Việt đúng bao nhiêu, vì phải cài mới thử được. Nên việc đầu tiên sau khi bạn đồng ý là đọc thử khoảng 40 ảnh tiếng Việt tự tạo. Kết quả kém thì mình dừng, báo bạn, và không đưa vào app.

**Câu hỏi duy nhất cho bạn:** bạn có đồng ý thêm thư viện Tesseract cùng dữ liệu tiếng Việt và tiếng Anh vào app không? App Windows nặng thêm khoảng 28 MB. App Android cũng nặng thêm, số chính xác có sau khi dựng thử.

Nếu không đồng ý: có thể làm riêng tiếng Anh trên Windows, không thêm gì. Mình không khuyên, vì chữ Việt sẽ ra sai.

---

## Chi tiết

Ký hiệu: **[đã kiểm]** là tự chạy hoặc tự đọc ngày 30/12/2026. **[nhớ]** là từ trí nhớ, chưa đối chiếu, vì không tìm kiếm được trên web và không mở được trang tài liệu của Microsoft và Google từ đây.

### 1. Bộ nhận chữ có sẵn trong Windows (Windows.Media.Ocr)

Thử trên máy ảo Windows Server 2022 và 2025 của GitHub, không cài gì. Mã thử: [ocr_trial](ocr_trial). Lần chạy: Actions 52712195251, quy trình nằm ở commit `8ffa403` và đã gỡ khỏi nhánh.

- **[đã kiểm]** Windows liệt kê 35 gói nhận chữ (`Language.OCR~~~…`) và không có `vi-VN`. Tiếng Việt chỉ có gói cơ bản và đọc thành tiếng, bản 2025 thêm chữ viết tay. `IsLanguageSupported("vi")` trả lời không. Chưa kiểm trên Windows 10 và 11 của người dùng.
- **[đã kiểm]** Bộ tiếng Anh đọc ảnh chữ rõ, phông Segoe UI 24:

| Trong ảnh | Đọc ra |
|---|---|
| Lấy chữ từ ảnh: Hóa đơn tiền điện tháng 12 | Läy Chü tlr ånh: H6a ddn tién dién thång 12 |
| Người nhận: Nguyễn Thị Hồng Phượng, Đà Nẵng | Ngddi nhän: Nguyén Thi Hbng Phugng, Då Näng |
| Số tiền: 1.250.000 đồng, hạn cuối 31/12/2026 | Sö tién: 1.250.000 dbng, han cu6i 31/12/2026 |
| Please read this English line as well. | Please read this English line as well. |

- **[đã kiểm]** Gọi được không cần thư viện mới, bằng hai cách:
  - `ctypes` trong chính app: 56 đến 91 ms cả khởi động. Khoảng 90 dòng mã.
  - Qua PowerShell: 803 đến 842 ms, chưa kể lúc mở PowerShell.
- **[nhớ]** Một app chưa ký mà mở PowerShell ngầm là dấu hiệu phần mềm diệt virus hay chặn, và nhiều công ty khóa PowerShell. `ctypes` không mở chương trình nào khác nên ít đáng ngờ hơn. Chưa thử với phần mềm diệt virus nào.
- **[đã kiểm]** Có gói `winrt-*` trên PyPI (MIT) làm cùng việc, nhưng vẫn là thư viện mới mà không giúp gì cho tiếng Việt.
- Gói `oneocr` dùng tệp lấy ra từ Snipping Tool của Windows 11. **[đã kiểm]** Hướng dẫn của gói bảo chép ba tệp của Microsoft. Mình không thấy quyền phát lại các tệp đó, nên loại.

### 2. Tesseract

- **Giấy phép:** Apache-2.0. **[đã kiểm]** Tệp giấy phép có trong gói `tesserocr`. **[nhớ]** Dữ liệu ngôn ngữ cũng Apache-2.0, và FSF coi Apache-2.0 hợp với GPL-3.0. Đưa vào danh sách ở câu 11 của [LICENSE_NOTE.md](LICENSE_NOTE.md).
- **Windows:** `tesserocr` 2.13.0 (MIT) có bản cho Python 3.12, đúng bản app đang dùng. **[đã kiểm]**
  - Tải 23,2 MB, mở ra 58,6 MB. Hơn một nửa là bảng ký tự ICU (33 MB).
  - Bên trong là khoảng 30 tệp DLL và nhiều giấy phép: phần lớn thoáng, `libiconv` là LGPL, kèm thư viện chạy của Visual C++. Phải kèm đủ lời ghi giấy phép.
  - Có `libcurl` và OpenSSL. App không gọi tới mạng qua chúng, nhưng tệp vẫn nằm trong gói và phải cập nhật khi có lỗ hổng.
  - Tự dựng DLL gọn hơn được, đổi lại phải tự duy trì. Để sau.
  - `pytesseract` thì cần người dùng tự cài Tesseract, nên loại.
- **Dữ liệu:** **[đã kiểm]** Bản `best_int`: tiếng Việt 1,7 MB (nén 1,4), tiếng Anh 5,2 MB (nén 3,0). Bản `fast` tiếng Việt 0,53 MB. Bản tiếng Việt `best_int` có đủ 132 trong 134 chữ có dấu, chỉ thiếu "ỵ" và "Ỵ" (như trong "đố kỵ").
- **Android:** **[nhớ]** thư viện thường dùng là Tesseract4Android (Apache-2.0), lấy từ JitPack, khoảng vài MB cho mỗi loại chip. Chưa kiểm vì không vào được kho đó. Bản dùng thử dựng cho hai loại chip. JitPack là một nguồn tải mới, nên cân nhắc tự dựng từ mã nguồn. Hai gói React Native đã xem không cần thiết: viết một lớp Kotlin nhỏ là đủ.
- **Chất lượng:** **[nhớ]** tốt với ảnh chụp màn hình và trang quét thẳng, kém với ảnh chụp nghiêng, nền rối, chữ nhỏ. Phóng to ảnh nhỏ và đổi sang trắng đen giúp nhiều. Chưa đo tiếng Việt.

### 3. ML Kit của Google (chỉ Android)

- **[đã kiểm]** Gói React Native đang có dùng `com.google.mlkit:text-recognition:16.0.1` (kèm trong app) hoặc `play-services-mlkit-text-recognition:19.0.2` (tải qua Google Play). Giấy phép MIT của các gói đó chỉ dành cho lớp bọc, không phải cho bộ nhận chữ.
- **[nhớ]** Có tiếng Việt trong nhóm chữ Latin, đọc ảnh chụp tốt hơn Tesseract. Kèm trong app thì thêm khoảng 4 MB cho mỗi loại chip. Qua Google Play thì nhẹ hơn nhiều, nhưng máy không có dịch vụ Google không dùng được.
- **[nhớ]** Bộ nhận chữ là phần đóng, theo điều khoản của Google. Mục 5c và 10 của GPL-3.0 yêu cầu cả sản phẩm cùng giấy phép và không thêm điều cấm. Có tác giả gốc giữ bản quyền một phần, nên bạn không tự miễn điều này được. Đây là câu cho luật sư.
- **[nhớ]** Ảnh không rời máy, nhưng thư viện gửi số liệu sử dụng về Google. Điều đó trái với lời hứa "không gửi gì đi".

### 4. Các bộ khác

| Bộ | Đã xem | Kết luận |
|---|---|---|
| PaddleOCR qua RapidOCR 3.10.1 | **[đã kiểm]** Apache-2.0, cả mô hình. Gói 27,3 MB, thêm ONNX Runtime 16,7 MB và OpenCV 47,8 MB. Bảng chữ của mô hình nhỏ kèm sẵn (PP-OCRv6 small) thiếu 88 trong 104 chữ có dấu thử tìm | Có mô hình Latin riêng (PP-OCRv5), chưa xem được có đủ dấu không. Là phương án hai nếu Tesseract đọc kém |
| EasyOCR | **[đã kiểm]** Apache-2.0, cần PyTorch | Quá nặng |
| VietOCR | **[đã kiểm]** Theo thông tin gói, cần tải mô hình riêng và nhiều thư viện cũ. **[nhớ]** Đọc tiếng Việt tốt, dùng PyTorch, không tự tìm dòng chữ | Quá nặng cho app |
| tesseract.js | **[đã kiểm]** Apache-2.0 | Chỉ hợp cho trang web. Trang web không có lịch sử ảnh |
| Vision của Apple | **[nhớ]** Có sẵn trên iPhone và Mac, các bản mới đọc được tiếng Việt | Dùng khi làm app iPhone, không cần thư viện |

### 5. So sánh

| | Nặng thêm | Công sức | Bạn phải đồng ý |
|---|---|---|---|
| Windows có sẵn | 0 | Nhỏ | Không |
| Tesseract, Windows | Khoảng 28 MB nén, ước tính | Vừa | Thư viện mới |
| Tesseract, Android | Vài MB mỗi loại chip [nhớ] | Vừa | Thư viện mới, có thể thêm nguồn tải |
| ML Kit | Khoảng 4 MB mỗi loại chip [nhớ] | Nhỏ | Thư viện đóng, sau khi hỏi luật sư |
| PaddleOCR, Windows | Khoảng 92 MB nén, ít hơn nếu bỏ được OpenCV | Lớn | Nhiều thư viện mới |

### 6. Cách dùng, cho người viết mã

- **Chỗ bấm.** Máy tính: menu của một ảnh trong cửa sổ lịch sử (menu này do nhóm 1 làm). Android: nút trong mục ảnh. Không có trong khay, không có thiết lập tự chạy.
- **Đang đọc:** "Đang đọc chữ trong ảnh…" và nút **Dừng**. Quá 30 giây thì dừng và nói rõ.
- **Xem trước:** ảnh thu nhỏ, chữ trong ô sửa được, nút **Chép**, **Đóng**. Dòng nhỏ: "Chữ đọc từ ảnh có thể sai. Hãy kiểm tra số tiền, số điện thoại và tên."
- **Không thấy chữ:** "Không thấy chữ nào trong ảnh này."
- **Ngôn ngữ:** đọc tiếng Việt và tiếng Anh cùng lúc, không hỏi.
- **Chép** tạo một mục chữ mới, đi qua đúng đường của một lần chép thường. Khi đang tạm dừng hoặc chỉ giữ trên máy này thì theo luật của các chức năng đó.
- **Lưu và tìm:**
  - Máy tính: cột `search` của ảnh đang là chuỗi rỗng đã mã hóa (`add_image` trong `history/store.py`). Ghi chữ đã bỏ dấu vào đó, chữ nguyên vẹn vào `preview`. Không phải đổi phiên bản tệp, `list()` tìm được ngay.
  - Android: thêm trường `found` vào mục ảnh trong danh sách đã mã hóa. `searchEntries` trong `HistoryRules.js` đang bỏ qua ảnh, cần sửa. Tối đa 10.000 ký tự.
  - Nếu ảnh bị xóa trong lúc đọc thì bỏ kết quả. Không ghi chữ hay ảnh vào nhật ký hoặc tệp tạm.
- **Nhạy cảm:** lịch sử không nhận nội dung có nhãn nhạy cảm (`clipboard_monitor_win.py`, `canRecord`). Một chỗ hở có sẵn: người dùng Android chủ động gửi nội dung nhạy cảm thì máy nhận không được báo nhãn đó, nên có thể lưu và đọc được. Muốn kín hơn phải gửi kèm nhãn trong giao thức, là việc riêng.
- **Cách chạy trên Windows:** một tiến trình riêng như các cửa sổ hiện nay (`utils/window_process.py`), đọc xong thì thoát. Thư viện C lỗi vì một ảnh hỏng sẽ không kéo cả app theo.

### 7. Thứ tự làm sau khi bạn đồng ý

1. Đọc thử 40 ảnh tự tạo, không dùng ảnh của ai: ảnh chụp màn hình, tin nhắn nền tối, hóa đơn, trang quét, ảnh nghiêng. Tính tỷ lệ chữ sai, kể cả dấu.
2. Đi tiếp khi ảnh chụp màn hình sai không quá 3% và trang quét không quá 5%. Không đạt thì báo bạn, rồi mới xem PaddleOCR.
3. Windows, đo dung lượng và quét thử bằng Defender trên máy của GitHub.
4. Android.
5. Trang ghi giấy phép các thư viện trong app, vì hiện chưa có.

### 8. Kết quả đọc thử và phần Windows (31/12/2026)

**Cách đo.** 40 ảnh tự vẽ, chữ tự viết, không có ảnh hay thông tin của ai: [ocr_trial/texts.py](ocr_trial/texts.py), [ocr_trial/pictures.py](ocr_trial/pictures.py). Con số là phần trăm chữ phải sửa tay, tính cả dấu và chữ hoa, không tính xuống dòng. Cách làm rõ ảnh được chọn trên một bộ chữ tập riêng, rồi mới đọc 40 ảnh. Chạy lại: `python docs/v1/ocr_trial/read_trial.py thư-mục`.

| Nhóm | Số ảnh | Lần đọc đầu | Sau khi sửa | Trên Windows, phông Windows | Mức phải đạt |
|---|---|---|---|---|---|
| Ảnh chụp màn hình và tin nhắn | 22 | 0,42% | 0,45% | 0,9% | 3% |
| Trang quét | 7 | 0,19% | 0,16% | 1,7% | 5% |
| Hóa đơn | 6 | 8,8% | 2,5% | 3,4% | |
| Ảnh chụp nghiêng, ánh sáng lệch | 5 | 43% | 4,0% | 5,5% | |
| Tất cả | 40 | 4,6% | 0,9% | 1,8% | |

Hai cột đầu đọc trên Ubuntu với phông mở. Cột Windows vẽ bằng Segoe UI, Arial, Times New Roman, Consolas và Tahoma, đo trên máy của GitHub (Actions 52936129549), nên gần với ảnh thật hơn. Cột "sau khi sửa" đo trên cùng 40 ảnh đã thấy lỗi, nên không còn khách quan như cột đầu. Với ảnh nghiêng, bộ chữ khác cho số xấu hơn: khoảng 12% trên 20 ảnh nghiêng 3 đến 13 độ và mờ dần.

**Đọc kém ở đâu.**

- Ảnh chụp nghiêng quá 10 độ và mờ: có tấm sai quá nửa. Nghiêng quá 15 độ, chữ viết tay và ảnh lật ngược thì chưa hỗ trợ.
- Số 0 có chấm hoặc gạch bên trong, như phông của phiếu in kim và phông lập trình, dễ thành 9. App luôn nhắc kiểm tra số tiền.
- Chữ cực nhỏ và ảnh chỉ có vệt nhiễu: đọc lâu hơn, có thể ra vài ký tự lạ.

- Lần đầu đọc trên Windows, một bảng mất cả cột số lượng vì Tesseract coi cột hẹp là hình vẽ. Giờ app nhìn lại phần còn tối sau khi đọc, và số khó đọc nằm cạnh chữ vẫn được giữ, vì thiếu số mà không báo thì tệ hơn số cần sửa.

**Dung lượng:** gói tải của app Windows từ 62,0 lên 86,3 MB, thêm khoảng 24 MB. Defender trên máy của GitHub không báo gì.

**Khác với kế hoạch ở trên.**

- Chỉ kèm dữ liệu tiếng Việt (1,7 MB). Nó đọc tiếng Anh đúng như bộ tiếng Anh, còn thêm bộ tiếng Anh thì chữ Việt hay mất dấu hơn.
- Thứ tự đọc do app tự xếp ([ocr/layout.py](../../ClipCascade_Desktop/src/ocr/layout.py)): Tesseract hay đọc ngang qua danh sách bên trái và trang bên phải. Giá tiền vẫn nằm cùng dòng với món hàng.
- Chữ đã đọc được cất cùng ảnh, nên lần sau mở ra ngay, không đọc lại. Không thấy chữ thì không cất gì, để bản sau đọc lại được.
- Ảnh "Chỉ trên máy này" thì chữ chép ra từ ảnh đó cũng chỉ ở trên máy này.
- Chưa có trên Linux và macOS: hai bản đó không kèm Tesseract nên không hiện mục này.

**Còn lại:** trang ghi giấy phép các thư viện trong app (gói dùng thử đã có các tệp giấy phép của Tesseract, tesserocr, dữ liệu tiếng Việt và thư viện đi cùng, trong thư mục `Giay phep`).

### 9. Phần Android (01/01/2027)

**Kết quả.** Cùng 40 ảnh, cùng cách tính như mục 8.

| Chạy ở đâu | Phông | Máy tính | Android | Số ảnh ra chữ giống hệt |
|---|---|---|---|---|
| Mã trong app đã cài, Android 8, 9, 14 và 16 ảo | Mở | 0,89% | 0,89% | 40 trên 40 |
| Mã của app, máy x64 và ARM của GitHub | Windows | 1,80% | 1,80% | 38 trên 40 |

Ảnh chậm nhất mất 1,9 đến 2,9 giây trên máy ảo và 1,2 giây trên máy ARM. Điện thoại thật chưa đo.

**Cách làm.**

- Tesseract 5.5.4 và Leptonica 1.87.0, cùng phiên bản với app máy tính, dựng thẳng từ mã nguồn chính thức theo đúng mã commit. Không dùng JitPack, không dùng Tesseract4Android hay gói React Native nào.
- Dữ liệu tiếng Việt được Gradle chép từ thư mục của app máy tính, nên hai app không lệch nhau.
- Phần làm rõ ảnh và xếp thứ tự đọc là bản Kotlin của `picture.py`, `layout.py` và `reading.py`. Sửa một bên thì phải sửa bên kia; `v1-reading.yml` so hai bên trên 40 ảnh.
- Ảnh được đọc trong một tiến trình cô lập: không có mạng, không có quyền, không mở được tệp của app. Ảnh hỏng làm tiến trình đó chết thì app vẫn chạy, và Android không ghi lại bộ nhớ có chữ của ảnh. Quá 30 giây thì dừng.
- Ảnh HEIC và AVIF được hệ thống giải nén trong tiến trình của app trước, vì tiến trình cô lập không gọi được bộ giải nén đó. Đã thử AVIF trên Android 14 và 16 ảo.
- Chữ đọc được nằm trong trường `found` của mục ảnh, đã mã hóa cùng lịch sử và tìm được. Xóa ảnh là mất theo.

**Dung lượng.** Gói dùng thử nặng thêm 5,5 MB: thư viện 2,4 MB cho chip 64-bit và 1,6 MB cho chip 32-bit, dữ liệu tiếng Việt 1,4 MB.

**Giấy phép.** Tesseract và dữ liệu tiếng Việt: Apache-2.0. Leptonica: giấy phép riêng kiểu BSD 2 điều khoản. Các tệp nằm sẵn trong gói cài ở `assets/reading/licences`, xem [LICENSE_NOTE.md](LICENSE_NOTE.md).

**Giới hạn.** Như bản Windows: ảnh nghiêng quá 10 độ và mờ thì đọc kém, chữ viết tay thì chưa. Dựng app lần đầu cần tải mã nguồn từ GitHub, và `gradlew clean` xóa phần đã tải.

**Chưa kiểm:** điện thoại thật, ảnh chụp bằng camera thật, ảnh HEIC.

**Thử trên máy thật.**

1. Sao chép một ảnh chụp màn hình có chữ Việt. Mở **Lịch sử**, bấm dấu ba chấm ở ảnh đó, chọn **Lấy chữ từ ảnh**. Xem chữ có đúng dấu không, sửa một chỗ, bấm **Sao chép chữ**, rồi dán trên máy tính.
2. Quay lại **Lịch sử**, tìm bằng một từ nằm trong ảnh, gõ không dấu. Ảnh đó phải hiện ra.
3. Chụp một tờ giấy in bằng camera, cầm máy dọc, rồi làm như mục 1. Ghi lại khoảng mấy giây thì xong.
4. Chọn một ảnh nhiều chữ, bấm **Dừng** khi app đang đọc. App quay lại bình thường và việc đồng bộ vẫn chạy.
