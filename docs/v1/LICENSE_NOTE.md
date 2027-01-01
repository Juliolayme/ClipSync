# Giấy phép: những gì đang có và những gì cần hỏi luật sư

Ngày viết: 29/12/2026. Đây không phải ý kiến pháp lý. Tài liệu ghi lại sự thật trong kho mã, trích câu chữ của giấy phép và gom câu hỏi. Chỗ nào chưa rõ thì để luật sư trả lời, tài liệu không kết luận thay.

## 1. Sự thật trong kho mã này

- Tệp `LICENSE` ở thư mục gốc và `ClipCascade_Server/ClipCascade_Backend/LICENSE` giống nhau: GNU General Public License, bản 3 (GPL-3.0).
- `README.md`, `metadata.json`, `pom.xml` của máy chủ, `pyproject.toml` và `main.py` của app máy tính, `index.js` của app Android đều ghi GPL-3.0. Không thấy chỗ nào ghi "or any later version".
- Dự án gốc là ClipCascade, https://github.com/Sathvik-Rao/ClipCascade. `pom.xml` ghi tác giả là Sathvik Rao Poladi. Lịch sử git bắt đầu ngày 01/09/2024 và có hơn 140 lần ghi dưới tên tác giả này, dưới hai cách viết tên.
- Kho này có thêm nhiều phần sửa đổi, phần lớn do Claude viết theo yêu cầu của chủ dự án. Kho đang để công khai.
- Tên "ClipCascade" và biểu tượng đến từ dự án gốc. Không thấy tài liệu nào trong kho cho phép hoặc cấm dùng tên và biểu tượng.
- Chân trang web ghi "Dựa trên ClipCascade của Sathvik Rao", có liên kết tới dự án gốc và tới GPL-3.0. Trang chưa có liên kết tới mã nguồn của bản đã sửa này. Gói máy chủ thuê có tệp `PHIEN_BAN.txt` ghi đúng địa chỉ mã nguồn của bản đó.
- Không thấy bản thỏa thuận nào với tác giả gốc hoặc người đóng góp, ngoài GPL-3.0.

## 2. Thư viện đi kèm

Danh sách chính, không phải toàn bộ. Giấy phép lấy từ thông tin mà thư viện tự khai, ngày 29/12/2026.

**Máy chủ (tệp jar).** Danh sách đầy đủ có trong nhật ký bước "Licenses" của `v1-server-kit.yml`.

| Thư viện | Giấy phép tự khai |
|---|---|
| Spring, Tomcat, Jackson, Netty, Ehcache, Thymeleaf, SnakeYAML, SimpleCaptcha | Apache-2.0 |
| Logback | EPL-1.0 hoặc LGPL-2.1 |
| JNA | Apache-2.0 hoặc LGPL-2.1 |
| AspectJ | EPL-2.0, kèm phần BSD-3-Clause và Apache-1.1 |
| Jakarta Annotations, Persistence, Transactions | EPL-2.0, có thêm lựa chọn khác ghi trong tệp của chúng |
| JAXB, Jakarta Activation | BSD (EDL-1.0) |
| PostgreSQL JDBC | BSD-2-Clause |
| OSHI, SLF4J | MIT |
| H2 | Tệp chỉ ghi địa chỉ https://h2database.com/html/license.html, cần mở xem |
| Hibernate ORM, Reactor, Spring Security, Spring Session | Tệp jar không tự khai, cần xem trang của dự án. Theo mình nhớ, Hibernate ORM 6 là LGPL-2.1 |

**Trang web.** `sha3.min.js` tự ghi MIT. `stomp.umd.min.js` không có dòng giấy phép trong tệp, cần bổ sung sau khi xem dự án StompJS. Phông Roboto Mono theo SIL OFL 1.1, có tệp `OFL.txt` đi kèm.

**App Android, phần đọc chữ trên ảnh.** Tesseract và dữ liệu tiếng Việt theo Apache-2.0, Leptonica theo giấy phép riêng kiểu BSD-2-Clause. Cả ba giữ nguyên, không sửa. Lời ghi nằm trong app (`assets/reading/licences`) và trong thư mục `Giay phep` của gói dùng thử.

**App máy tính.**

| Thư viện | Giấy phép tự khai trên PyPI |
|---|---|
| Pillow | MIT-CMU |
| pystray | LGPL-3.0 |
| pycryptodome | BSD và phạm vi công cộng |
| requests, websocket-client | Apache-2.0 |
| aiortc, PyAV | BSD-3-Clause. Gói PyAV còn chứa thư viện FFmpeg, giấy phép của phần đó chưa xem |
| plyer, beautifulsoup4, keyring | MIT |
| pyperclip, xxhash | BSD |
| pywin32 | PSF |
| PyInstaller, dùng để đóng gói | GPL-2.0 trở lên, có ngoại lệ riêng cho chương trình được đóng gói |

**App Android.** Theo `package-lock.json`, phần lớn là MIT, còn lại chủ yếu là ISC, BSD và Apache-2.0. Hai gói cần xem kỹ: `react-native-html-parser` khai cả MIT lẫn LGPL, và `react-native-webrtc` khai MIT nhưng chứa thư viện WebRTC của Google. ZXing (`com.google.zxing:core`), dùng để quét và vẽ mã QR, theo Apache-2.0 theo mình biết.

**Không nằm trong gói máy chủ.** Bộ cài tải Java (Eclipse Temurin) và Caddy từ Docker Hub về máy thuê. Gói dùng thử cho Windows thì có kèm sẵn Java. Giấy phép của Java cần được xem cùng gói đó.

Chưa thấy trong app một trang liệt kê các thư viện và lời ghi bản quyền của chúng. Vài giấy phép ở trên yêu cầu kèm lời ghi này.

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
11. Có thư viện mang LGPL hoặc EPL trong máy chủ và app, gói thành một tệp. Cần làm thêm gì khi giao cho người khác, và có thư viện nào không đi cùng GPL-3.0 được?

**Trang web**
12. Mã JavaScript mà trình duyệt tải về có phải là đưa một bản cho người dùng không? Bản đã rút gọn (`.min.js`) có cần kèm mã đầy đủ không? Đặt lời ghi giấy phép ở đâu trên trang?

**Người đóng góp**
13. Có thể xin tác giả gốc cấp thêm một giấy phép khác để bán không, và những ai phải đồng ý?
14. Người sau này gửi mã vào kho cần ký gì?
15. Phần do AI viết có bản quyền không, ai giữ, và ghi thế nào cho đúng?

**Dữ liệu người dùng**
16. Dịch vụ giữ tên đăng nhập, địa chỉ IP, tên thiết bị và chuyển nội dung người dùng chép. Theo luật Việt Nam về bảo vệ dữ liệu cá nhân thì cần thông báo, xin đồng ý, đăng ký hoặc lập hồ sơ gì?
17. Máy chủ đặt ở nước ngoài thì có thủ tục chuyển dữ liệu ra nước ngoài không? Có yêu cầu lưu dữ liệu trong nước không?
18. Có người dùng ở châu Âu hoặc nơi khác thì áp dụng thêm luật nào, ví dụ GDPR?
19. Khi cơ quan nhà nước hoặc một người yêu cầu cung cấp hay xóa dữ liệu thì phải làm gì, trong bao lâu?
20. Người dùng chia sẻ nội dung vi phạm qua dịch vụ thì trách nhiệm của mình đến đâu?

**Kinh doanh**
21. Cần loại đăng ký kinh doanh, hóa đơn và thuế nào khi bán dịch vụ này ở Việt Nam và cho người nước ngoài?
22. GPL-3.0 nói không bảo hành ở mục 15 và 16. Luật bảo vệ người tiêu dùng có cho phép áp dụng như vậy với khách trả tiền không?

## 5. Mang gì cho luật sư

- Tài liệu này, tệp `LICENSE` và địa chỉ kho mã.
- Cách dự định thu tiền: thu của ai, cho phần nào, bán ở đâu.
- Mẫu lời ghi công và giấy phép đang có trong app và trang web.
