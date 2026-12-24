# GATE 1 — REPOSITORY AUDIT (`ClipCascade`)

> **Repository:** `https://github.com/Sathvik-Rao/ClipCascade`  
> **Local clone:** `c:\Users\ADMIN\Documents\ClipSync\ClipCascade`  
> **Base commit:** `2f027d88b2a6b4f77d2b100840072df17343d3d8` (`main`, v3.5.1)  
> **Gate 1 Feature Branch:** `feat/gate1-security-hardening`  
> **Upstream License:** **GNU General Public License v3.0 (`GPL-3.0`)** — Toàn bộ tệp `LICENSE`, bản quyền tác giả gốc (`Sathvik Rao Poladi`) và attribution được giữ nguyên tuyệt đối. **`BLK-01` (Legal Blocker) VẪN MỞ.**

---

## 1. Cấu trúc & Công nghệ thực tế của Repository

| Thành phần | Thư mục | Ngôn ngữ & Framework (Xác minh từ manifest) | Phiên bản hiện hành | Trạng thái Test Baseline |
|---|---|---|---|---|
| **Server** | `ClipCascade_Server/ClipCascade_Backend` | Java `21`, Spring Boot `3.4.8`, Maven Wrapper (`mvnw`), H2 (AES file mode) / PostgreSQL, Spring Security, Spring WebSocket (STOMP + Raw P2P Signaling), Thymeleaf | `3.5.0` | 1 test rỗng (`ClipCascadeApplicationTests.contextLoads()`); chưa chạy local do máy thiếu JDK 21. |
| **Desktop** | `ClipCascade_Desktop/src` | Python `>=3.8` (CI `3.12.10`), Tkinter + `pystray`, `pycryptodome 3.20.0`, `aiortc 1.10.0`, `websocket_client 1.8.0`, `pywin32 306`, `pasteboard 0.4.0`, `keyring`, `xxhash`, `Pillow 13.0.0`, PyInstaller + WiX v3 | `3.5.0` | `pytest` thu thập **0 tests** (exit code 5). |
| **Mobile** | `ClipCascade_Mobile/src` | React Native `0.80.2`, React `19.1.0`, Kotlin `2.1.20`, Gradle (`minSdk 26`, `targetSdk 35`), `@stomp/stompjs 7.1.1`, `react-native-webrtc 124.0.6`, `react-native-aes-gcm-crypto 0.2.2`, `@notifee/react-native 9.1.8`, `dev.rikka.shizuku 13.1.5` | `3.5.1` | 1 template smoke test (`App.test.tsx`); `ios/` chỉ là template RN mặc định chưa implement. |

## 2. Cơ chế Đồng bộ & Giao thức hiện có
- **Server-based (P2S — `app.p2p.enabled=false`, mặc định):** STOMP over WebSocket (`/clipsocket`), hỗ trợ đồng thời JSON legacy (`/app/cliptext`) và giao thức nhị phân **`CCB1`** (`/app/clipbinary`, magic `0x43434231`, 4B big-endian JSON header length + JSON header + payload). Chống echo bằng `x-clipcascade-no-self-echo: true`, `ClipboardEchoes` và `xxhash`.
- **Peer-to-Peer (P2P — `app.p2p.enabled=true`, loại trừ lẫn nhau với P2S):** WebSocket signaling (`/p2psignaling`) trao đổi `ASSIGNED_ID`, `PEER_LIST`, `OFFER`, `ANSWER`, `ICE_CANDIDATE` cho WebRTC DataChannel (STUN-only, cắt mảnh 15 KiB).
- **Truyền tệp & ảnh:** Hỗ trợ Text, Image và Multi-file trên Desktop (nạp vào RAM, tải qua Tray) và Android (Share Sheet / DocumentPicker → SAF Download Directory).

## 3. Rủi ro Đồng bộ & Nền tảng đã xác định
1. **Race condition / Concurrency:** Trên Windows, `_block_image_once` (`clipboard_monitor_win.py`) là cờ boolean global đơn lẻ; có độ trễ cứng `time.sleep(0.5)` trong Win32 message loop.
2. **Offline devices & Ordering:** Server không có offline queue; thiết bị offline mất sự kiện clipboard; không có HLC hay conflict resolution ngoài last-write-wins + hủy tác vụ chuẩn bị (`_transfer_generation`).
3. **Android Clipboard Restrictions (CRITICAL cho Google Play):** `ClipboardListenerModule.kt` và `ClipboardFloatingActivity.kt` hiện dùng `READ_LOGS` (Shizuku/ADB) + `SYSTEM_ALERT_WINDOW` overlay để đọc clipboard nền trên Android 10+. **Không được** mở rộng hay duy trì cơ chế này cho bản thương mại Google Play; cần lộ trình chuyển sang Share Sheet / Quick Tile / Pending Inbox ở các Gate sau.
4. **Quyết định không thay thế Protobuf ở Gate 1:** Giao thức `CCB1` hiện tại gọn nhẹ và đã hoạt động đồng nhất giữa Java, Python, JS (Mobile & Web). Việc thay sang Protocol Buffers đòi hỏi viết lại tầng codec trên cả 4 client và phá vỡ tương thích ngược; do đó Gate 1 chọn **tăng cường kiểm tra đầu vào trực tiếp trên `CCB1`** và giữ Protobuf là quyết định kiến trúc cần cân nhắc riêng.
