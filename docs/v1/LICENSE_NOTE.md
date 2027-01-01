# Giấy phép: những gì đang có và những gì cần hỏi luật sư

Ngày viết: 29/12/2026, cập nhật 01/01/2027. Đây không phải ý kiến pháp lý. Tài liệu ghi lại sự thật trong kho mã, trích câu chữ của giấy phép và gom câu hỏi. Chỗ nào chưa rõ thì để luật sư trả lời, tài liệu không kết luận thay.

## 1. Sự thật trong kho mã này

- Tệp `LICENSE` ở thư mục gốc và `ClipCascade_Server/ClipCascade_Backend/LICENSE` giống nhau: GNU General Public License, bản 3 (GPL-3.0).
- `README.md`, `metadata.json`, `pom.xml` của máy chủ, `pyproject.toml` và `main.py` của app máy tính, `index.js` của app Android đều ghi GPL-3.0. Không thấy chỗ nào ghi "or any later version".
- Dự án gốc là ClipCascade, https://github.com/Sathvik-Rao/ClipCascade. `pom.xml` ghi tác giả là Sathvik Rao Poladi. Lịch sử git bắt đầu ngày 01/09/2024 và có hơn 140 lần ghi dưới tên tác giả này, dưới hai cách viết tên.
- Kho này có thêm nhiều phần sửa đổi, phần lớn do Claude viết theo yêu cầu của chủ dự án. Kho đang để công khai.
- Tên "ClipCascade" và biểu tượng đến từ dự án gốc. Không thấy tài liệu nào trong kho cho phép hoặc cấm dùng tên và biểu tượng.
- Chân trang web ghi "Dựa trên ClipCascade của Sathvik Rao", có liên kết tới dự án gốc và tới GPL-3.0. Trang web chưa có liên kết tới mã nguồn của bản đã sửa này. Gói máy chủ thuê có tệp `PHIEN_BAN.txt` ghi đúng địa chỉ mã nguồn của bản đó.
- App Windows, app Android và tệp giấy phép của máy chủ nói rõ: GPL-3.0, dự án gốc là gì, bản này đã bị sửa và ngày sửa cuối, địa chỉ mã nguồn của đúng bản đó, rồi tới toàn văn GPL-3.0. Xem mục **Giấy phép** trong app.
- Không thấy bản thỏa thuận nào với tác giả gốc hoặc người đóng góp, ngoài GPL-3.0.

## 2. Thư viện đi kèm

Từ 01/01/2027, mỗi lần dựng gói thì máy tự liệt kê mọi phần nằm trong gói và chép nguyên văn giấy phép của chúng (D295). Thiếu một giấy phép thì gói không dựng được. Danh sách đầy đủ nằm ở:

- App: **Trợ giúp**, **Giấy phép…** trên máy tính. **Cài đặt**, **Giới thiệu**, **Giấy phép** trên điện thoại.
- Gói dùng thử: thư mục `Giay phep`. Gói máy thuê: `GIAY_PHEP_THU_VIEN.txt`.

| Gói | Số phần | Số giấy phép khác nhau về câu chữ | Dung lượng chữ |
|---|---|---|---|
| App Windows | 155 | 109 | 811 KB |
| App Android | 219 | 102 | 312 KB |
| Máy chủ | 114 | 59 | 343 KB |

Số đo ngày 01/01/2027, sẽ đổi theo từng bản.

Phần lớn là MIT, BSD, ISC, Apache-2.0 và những giấy phép cùng loại, chỉ yêu cầu kèm lời ghi bản quyền. Bảng dưới đây chỉ gồm những phần **không** thuộc loại đó.

### App máy tính (`ClipCascade.exe`)

Mọi thứ được gói thành một tệp `.exe`. Khi chạy, tệp này bung ra thư mục tạm rồi mới nạp từng thư viện. App cho macOS cũng có FFmpeg, x264, x265, LAME, TwoLAME và GMP như vậy.

| Thành phần | Giấy phép | Nằm trong app thế nào | Điều cần để ý |
|---|---|---|---|
| FFmpeg, trong gói PyAV mà aiortc cần | GPL-3.0 trở lên | Nhiều tệp DLL riêng, không sửa | Gói PyAV dựng FFmpeg với `--enable-gpl --enable-version3 --enable-libx264 --enable-libx265`, và FFmpeg tự ghi "GPL version 3 or later". Không phải bản LGPL hay gặp |
| x264, x265 | GPL-2.0 trở lên | Mỗi cái một tệp DLL, FFmpeg gọi tới | Là bộ nén video H.264 và H.265. App không dùng tới video, nhưng hai tệp vẫn nằm trong gói |
| LAME, TwoLAME, libiconv | LGPL (2.0 hoặc 2.1 trở lên) | Mỗi cái một tệp DLL, đi cùng FFmpeg | Không sửa |
| GMP | LGPL-3.0 trở lên hoặc GPL-2.0 trở lên | Một tệp DLL, đi cùng FFmpeg | Được chọn một trong hai |
| libgcc, libstdc++ | GPL-3.0 trở lên, có GCC Runtime Library Exception 3.1 | Hai tệp DLL, đi cùng FFmpeg | Ngoại lệ dành cho chương trình dựng bằng GCC |
| libiconv của phần đọc chữ | LGPL-2.1 trở lên | Tệp DLL riêng, đi cùng Tesseract | Không sửa |
| pystray | LGPL-3.0 | Mã Python, gói chung vào `.exe` | Không sửa. Người dùng không tự thay được phần này trong tệp `.exe`, nhưng có thể dựng lại app từ mã nguồn |
| certifi | MPL-2.0 | Mã Python và danh sách chứng chỉ, không sửa | MPL áp dụng cho từng tệp |
| PyInstaller | GPL-2.0 trở lên, có ngoại lệ | Phần khởi động nằm trong `.exe` | Ngoại lệ cho phép đi cùng chương trình theo giấy phép khác |
| FreeType, trong Pillow | FTL hoặc GPL-2.0 trở lên | Dựng liền vào Pillow | Được chọn một trong hai |
| Thư viện chạy của Microsoft Visual C++ | Điều khoản riêng của Microsoft, không phải mã mở | Vài tệp DLL, đi cùng Python và Tesseract | Có phải là "System Libraries" theo mục 1 của GPL-3.0 không |

### App điện thoại (`ClipCascade.apk`)

| Thành phần | Giấy phép | Nằm trong app thế nào | Điều cần để ý |
|---|---|---|---|
| react-native-html-parser | Tự khai cả MIT lẫn LGPL | Mã JavaScript, gói chung | Tệp `LICENSE` của gói là LGPL-2.1, tệp `LICENSE 2` viết "You can choose any one of those" và có MIT |
| WebRTC của Google, bản dựng sẵn của Jitsi | BSD-3-Clause, kèm khoảng 25 phần khác | Một thư viện dựng sẵn, dự án này không tự dựng | Tệp tải về không kèm danh sách giấy phép. Danh sách trong app được lập theo công cụ của chính dự án WebRTC |
| Notifee, phần lõi | Apache-2.0 theo dự án | Thư viện dựng sẵn trong gói npm | Bản thân tệp dựng sẵn không ghi giấy phép |
| bolts-tasks, React Native dùng | BSD-3-Clause, kèm "Additional Grant of Patent Rights Version 2" của Facebook | Thư viện Java, gói chung | Quyền về bằng sáng chế trong văn bản kèm theo có điều kiện chấm dứt. Các bản sau của Bolts đã đổi sang MIT |

### Máy chủ (tệp `.jar`)

Mỗi thư viện là một tệp `.jar` nguyên vẹn nằm trong tệp `.jar` lớn.

| Thành phần | Giấy phép | Nằm trong máy chủ thế nào | Điều cần để ý |
|---|---|---|---|
| Hibernate ORM | LGPL-2.1 trở lên | Tệp `.jar` riêng, không sửa | Gọi qua Spring Data |
| H2, cơ sở dữ liệu | MPL-2.0 hoặc EPL-1.0 | Tệp `.jar` riêng, không sửa | Được chọn một trong hai |
| Logback | EPL-1.0 hoặc LGPL-2.1 | Hai tệp `.jar` riêng, không sửa | Được chọn một trong hai |
| AspectJ | EPL-2.0, có phần BSD-3-Clause và Apache-1.1 | Tệp `.jar` riêng, không sửa | Tệp giấy phép đi kèm không nêu lựa chọn nào khác ngoài EPL-2.0. Phần BCEL bên trong theo Apache-1.1 |
| Jakarta Annotations, Jakarta Transactions | EPL-2.0 hoặc GPL-2.0 kèm Classpath Exception | Tệp `.jar` riêng, không sửa | Được chọn một trong hai |
| Jakarta Persistence | EPL-2.0 hoặc BSD-3-Clause | Tệp `.jar` riêng, không sửa | Được chọn một trong hai |
| JNA | Apache-2.0 hoặc LGPL-2.1 trở lên | Hai tệp `.jar` riêng, không sửa | Được chọn một trong hai |
| Java (Eclipse Temurin), chỉ trong gói Windows | GPL-2.0 kèm Classpath Exception | Thư mục `May chu/runtime`, chương trình riêng | Giấy phép nằm trong `runtime/legal`. Bộ cài cho máy thuê thì tải Java và Caddy từ Docker Hub, không kèm trong gói |

**Trang web.** Trình duyệt tải về `sha3.min.js` (MIT, có ghi trong tệp) và `stomp.umd.min.js` (Apache-2.0, trong tệp không có dòng nào về giấy phép). Cả hai có trong tệp giấy phép của máy chủ.

**Bản cho Linux** chỉ có mã nguồn của ClipCascade. Các gói Python do người dùng tự cài bằng `pip`.

**Chỗ máy không tự thấy.** Thứ đã dựng liền vào một thư viện thì máy không nhận ra. Những phần đó được ghi tay trong `scripts/licences/known.py`, theo mã nguồn của từng dự án.

## 3. GPL-3.0 viết gì

Trích từ tệp `LICENSE` trong kho. Phần tiếng Việt chỉ giúp dễ đọc, câu tiếng Anh mới là bản gốc.

| Chủ đề | Nguyên văn | Mục |
|---|---|---|
| Lấy tiền khi đưa bản chương trình | "You may charge any price or no price for each copy that you convey, and you may offer support or warranty protection for a fee." | 4 |
| Không thu phí cho quyền mà giấy phép đã cho | "you may not impose a license fee, royalty, or other charge for exercise of rights granted under this License" | 10 |
| Thế nào là đưa chương trình cho người khác ("convey") | "any kind of propagation that enables other parties to make or receive copies" | 0 |
| Người khác dùng qua mạng | "Mere interaction with a user through a computer network, with no transfer of a copy, is not conveying." | 0 |
| Tự chạy, không đưa cho ai | "You may make, run and propagate covered works that you do not convey, without conditions so long as your license otherwise remains in force." | 2 |
| Nhờ nơi khác chạy hộ | "provide you with facilities for running those works", kèm điều kiện họ chỉ làm "exclusively on your behalf" | 2 |
| Đưa bản đã sửa | "The work must carry prominent notices stating that you modified it, and giving a relevant date." | 5a |
| Cả sản phẩm cùng giấy phép | "You must license the entire work, as a whole, under this License to anyone who comes into possession of a copy." | 5c |
| Đưa bản cài đặt thì kèm mã nguồn | "offer equivalent access to the Corresponding Source in the same way through the same place at no further charge" | 6d |
| Mã nguồn gồm những gì | "all the source code needed to generate, install, and (for an executable work) run the object code and to modify the work" | 1 |
| Kèm bản giấy phép | "give all recipients a copy of this License along with the Program" | 4 |
| Thêm điều cấm | "You may not impose any further restrictions on the exercise of the rights granted or affirmed under this License." | 10 |
| Tên và nhãn hiệu | Người giữ bản quyền được thêm điều khoản "Declining to grant rights under trademark law for use of some trade names, trademarks, or service marks" | 7e |
| Làm sai điều kiện | "will automatically terminate your rights under this License", và có cách được cấp lại khi sửa xong | 8 |
| Không bảo hành | "THERE IS NO WARRANTY FOR THE PROGRAM, TO THE EXTENT PERMITTED BY APPLICABLE LAW." | 15 |

Mục 13 nói về AGPL-3.0, một giấy phép khác có yêu cầu riêng cho việc dùng qua mạng. Kho này ghi GPL-3.0, không phải AGPL-3.0. Thư viện thêm sau này có thể mang giấy phép khác, nên cần xem lại mỗi lần thêm.

Trong câu chữ trên có ba việc khác nhau: cho người khác **dùng máy chủ**, **đưa app** cho họ cài, và gửi **trang web** vào trình duyệt của họ. Mỗi việc ứng với điều nào thì luật sư trả lời.

## 4. Câu hỏi cho luật sư

**Thu tiền**
1. Thu phí hằng tháng để dùng máy chủ, còn app tải miễn phí: cần làm gì để đúng GPL-3.0?
2. Khóa một số chức năng của app cho người trả tiền có phải là "further restrictions" ở mục 10 không, khi ai cũng có thể sửa mã và bỏ khóa?
3. Điều khoản sử dụng dịch vụ viết thế nào để không trái quyền mà GPL đã cho người dùng?

**Tên và biểu tượng**
4. Có được bán dịch vụ dưới tên ClipCascade và biểu tượng hiện tại không? Có cần xin phép tác giả gốc bằng văn bản không?
5. Nếu đổi tên thì phải ghi công dự án gốc ở đâu và ghi thế nào?

**Cửa hàng ứng dụng**
6. Điều khoản của Google Play, Microsoft Store và App Store có đi cùng GPL-3.0 được không? Khi trong mã có phần của người khác thì ai có quyền đưa lên?
7. Mã nguồn phải để ở đâu, và cần giữ bản nào cho từng phiên bản app đã phát hành?

**Phần đóng**
8. Phần làm thêm không muốn công khai, ví dụ thanh toán hoặc trang quản lý khách hàng, phải tách ra thế nào để không thuộc cùng một "work"?
9. Phần sửa trong máy chủ mà chỉ chạy trên máy của mình thì có phải công khai không? Nếu giao máy chủ cho khách tự chạy thì khác gì?
10. Thuê Amazon chạy máy chủ có phải là đưa bản chương trình cho Amazon theo mục 2 không?

**Thư viện**
11. Có thư viện mang LGPL, MPL hoặc EPL trong máy chủ và app, gói thành một tệp (bảng ở mục 2). Cần làm thêm gì khi giao cho người khác, và có thư viện nào không đi cùng GPL-3.0 được? Nhất là AspectJ (EPL-2.0, có phần theo Apache-1.1) và thư viện chạy của Microsoft.
12. FFmpeg, x264 và x265 trong app Windows là GPL. Chỉ ghi địa chỉ mã nguồn của dự án PyAV thì đã đủ "Corresponding Source" ở mục 6 chưa, hay phải tự giữ một bản mã nguồn?
13. Nếu sau này có một bản app Windows theo giấy phép khác GPL, thì có được giữ bộ FFmpeg này không, hay phải thay bằng bản dựng khác hoặc bỏ hẳn?
14. Hai bộ nén H.264 và H.265 có liên quan tới bằng sáng chế video. Kèm chúng trong gói mà không dùng tới thì có phải xin phép ai không?

**Trang web**
15. Mã JavaScript mà trình duyệt tải về có phải là đưa một bản cho người dùng không? Bản đã rút gọn (`.min.js`) có cần kèm mã đầy đủ không? Đặt lời ghi giấy phép ở đâu trên trang?

**Người đóng góp**
16. Có thể xin tác giả gốc cấp thêm một giấy phép khác để bán không, và những ai phải đồng ý?
17. Người sau này gửi mã vào kho cần ký gì?
18. Phần do AI viết có bản quyền không, ai giữ, và ghi thế nào cho đúng?

**Dữ liệu người dùng**
19. Dịch vụ giữ tên đăng nhập, địa chỉ IP, tên thiết bị và chuyển nội dung người dùng chép. Theo luật Việt Nam về bảo vệ dữ liệu cá nhân thì cần thông báo, xin đồng ý, đăng ký hoặc lập hồ sơ gì?
20. Máy chủ đặt ở nước ngoài thì có thủ tục chuyển dữ liệu ra nước ngoài không? Có yêu cầu lưu dữ liệu trong nước không?
21. Có người dùng ở châu Âu hoặc nơi khác thì áp dụng thêm luật nào, ví dụ GDPR?
22. Khi cơ quan nhà nước hoặc một người yêu cầu cung cấp hay xóa dữ liệu thì phải làm gì, trong bao lâu?
23. Người dùng chia sẻ nội dung vi phạm qua dịch vụ thì trách nhiệm của mình đến đâu?

**Kinh doanh**
24. Cần loại đăng ký kinh doanh, hóa đơn và thuế nào khi bán dịch vụ này ở Việt Nam và cho người nước ngoài?
25. GPL-3.0 nói không bảo hành ở mục 15 và 16. Luật bảo vệ người tiêu dùng có cho phép áp dụng như vậy với khách trả tiền không?

## 5. Mang gì cho luật sư

- Tài liệu này, tệp `LICENSE` và địa chỉ kho mã.
- Cách dự định thu tiền: thu của ai, cho phần nào, bán ở đâu.
- Mẫu lời ghi công và giấy phép đang có trong app và trang web.
