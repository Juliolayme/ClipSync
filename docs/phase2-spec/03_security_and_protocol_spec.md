# PHẦN 3/5: SECURITY & CRYPTOGRAPHY SPECIFICATION VÀ NEW INDEPENDENT PROTOCOL SPECIFICATION

> **Trạng thái:** Design-Only Clean-Room Specification  
> **Nguyên tắc mật mã:** Chỉ sử dụng các thuật toán và thư viện mật mã chuẩn quốc tế đã qua kiểm toán (NIST / IETF RFC). **Tuyệt đối không tự thiết kế thuật toán mật mã mới (no custom crypto).**

---

## DELIVERABLE 4: SECURITY AND CRYPTOGRAPHY SPECIFICATION

### 4.1 Kiến trúc Định danh Thiết bị (Device Identity)
Mỗi thiết bị cài đặt ứng dụng sinh ngẫu nhiên 1 lần duy nhất tại thiết bị (bằng CSPRNG của OS):
- `device_id`: **UUIDv7** (128-bit) định danh thiết bị bền vững.
- **Identity Signing Keypair (`IK_pub`, `IK_priv`):** Thuật toán **Ed25519** (RFC 8032). Dùng để ký xác thực nguồn gốc các bản tin giao thức, yêu cầu xoay khóa và đăng ký thiết bị.
- **Key Agreement Keypair (`KX_pub`, `KX_priv`):** Thuật toán **X25519** (RFC 7748). Dùng để nhận bản bọc (wrapped) của khóa đồng bộ từ các thiết bị tin cậy khác.
- Khóa riêng (`IK_priv`, `KX_priv`) **không bao giờ rời khỏi thiết bị** và được bảo vệ bởi kho bí mật của hệ điều hành.

### 4.2 Phân cấp Khóa & Dẫn xuất Khóa (Key Hierarchy & Key Derivation)
Hệ thống tách biệt hoàn toàn **Khóa xác thực tài khoản (Authentication)** với **Khóa mã hóa dữ liệu (Data Encryption)** để Server không thể suy luận khóa dữ liệu từ thông tin đăng nhập:

1. **Xác thực người dùng (Authentication):**
   - Client gửi mật khẩu (qua TLS 1.3) hoặc sử dụng giao thức SRP/PAKE (tùy chọn nâng cao sau kiểm toán); Server lưu hash mật khẩu bằng **Argon2id** (RFC 9106, cấu hình khuyến nghị OWASP: `m=65536 KiB`, `t=3`, `p=1`, salt ngẫu nhiên 16 bytes riêng cho từng user).
2. **Account Root Key (`ARK`, 256-bit):**
   - Sinh hoàn toàn ngẫu nhiên bằng CSPRNG trên thiết bị đầu tiên khi khởi tạo tài khoản (không dẫn xuất trực tiếp từ mật khẩu đăng nhập yếu).
   - Dùng để sinh **Recovery Key** (định dạng 24 từ BIP-39 hoặc chuỗi Base32 có checksum) hiển thị 1 lần để người dùng sao lưu ngoại tuyến.
3. **Sync Epoch Key (`SEK_e`, 256-bit, gắn số phiên bản `key_epoch = e`):**
   - Khóa đối xứng ngẫu nhiên 256-bit dùng để mã hóa dữ liệu clipboard và tệp của user trong chu kỳ `e`.
   - Khi cần mã hóa từng bản tin hoặc từng tệp, dẫn xuất khóa riêng cho mỗi bản tin (**Per-Message Encryption Key `MEK`**) bằng **HKDF-SHA256** (RFC 5869):
     $$\text{MEK} = \text{HKDF-Expand}\big(\text{HKDF-Extract}(\text{salt}=\text{message\_id}, \text{IKM}=\text{SEK}_e), \text{info}=\text{"sync-msg-v1"} \parallel \text{content\_type}, L=32\big)$$
   - *Lợi ích:* Giảm thiểu rủi ro cạn kiệt không gian nonce AES-GCM và giới hạn phạm vi ảnh hưởng nếu lộ khóa phiên.

### 4.3 Trao đổi Khóa & Ghép đôi Thiết bị (Key Exchange & Secure Pairing)
Quy trình ghép đôi thiết bị mới $B$ từ thiết bị tin cậy hiện có $A$:
1. Thiết bị $B$ đăng nhập tài khoản (hoặc quét QR ghép đôi từ $A$), sinh `device_id_B`, `IK_B`, `KX_B` và gửi yêu cầu `PENDING_APPROVAL` lên Server kèm `IK_pub_B`, `KX_pub_B`.
2. Thiết bị $A$ và $B$ cùng tính **Short Authentication String (SAS — 6 chữ số)** bằng `HKDF-SHA256(IK_pub_A || IK_pub_B || pairing_nonce)` để người dùng đối chiếu trực quan (hoặc quét QR chứa trực tiếp fingerprint `SHA-256(KX_pub_B)` để chống MITM từ Server bị xâm nhập).
3. Khi người dùng bấm **Approve** trên $A$:
   - $A$ thực hiện **X25519 ECDH** với `KX_pub_B` (dùng cặp khóa tạm `eph_pub_A` để đảm bảo forward secrecy cho bước wrap) → dẫn xuất `WrapKey` qua `HKDF-SHA256`.
   - $A$ mã hóa `SEK_e` (và `ARK` nếu bật tùy chọn đồng bộ recovery) bằng **AES-256-GCM** với `WrapKey`, kèm AAD = `device_id_A || device_id_B || key_epoch`, rồi ký bằng `IK_priv_A`.
   - Server lưu bản ghi `device_key_envelopes` dạng ciphertext mờ và chuyển cho $B$.
   - $B$ xác minh chữ ký `IK_pub_A`, giải mã để nhận `SEK_e` và chuyển trạng thái thành `ACTIVE`.

### 4.4 Mã hóa Đầu cuối (E2EE) & Xác thực Bản tin (Message Authentication)
- **Thuật toán AEAD:** **AES-256-GCM** (NIST SP 800-38D) với **96-bit (12-byte) random nonce** sinh mới bằng CSPRNG cho mỗi bản tin/chunk, và **128-bit (16-byte) authentication tag**. *(Lựa chọn tương đương nếu muốn không gian nonce 192-bit: `XChaCha20-Poly1305` — khuyến nghị chọn 1 chuẩn thống nhất duy nhất trong `sync-crypto`, ưu tiên `AES-256-GCM` vì có tăng tốc phần cứng AES-NI/ARMv8 Crypto trên mọi nền tảng và sử dụng Per-Message Key `MEK`).*
- **Authenticated Associated Data (AAD):** Toàn bộ raw serialized bytes của `EnvelopeHeader` (`protocol_version`, `message_id`, `sender_device_id`, `key_epoch`, `content_type`, `sent_at_ms`, `expires_at_ms`, `payload_size`, `chunk_index`, `total_chunks`) được đưa vào AAD của AES-256-GCM. Mọi hành vi sửa đổi metadata trên đường truyền hoặc tại Server đều làm giải mã thất bại ngay lập tức.
- **Chữ ký nguồn gốc (Sender Authenticity):** Đối với bản tin điều khiển nhạy cảm (key rotation, device approval) và tùy chọn cho mọi gói tin clipboard, `EnvelopeHeader || ciphertext_hash` được ký bằng `IK_priv` (Ed25519) của thiết bị gửi, ngăn chặn thiết bị này giả mạo là thiết bị khác trong cùng tài khoản.

### 4.5 Xoay vòng Khóa (Key Rotation) & Thu hồi Thiết bị (Device Revocation)
- **Thu hồi tức thì:** Khi người dùng thu hồi thiết bị $R$:
  1. Server đánh dấu `devices.status = 'REVOKED'`, thu hồi toàn bộ Refresh Token của $R$, và gửi tín hiệu đóng WebSocket tới mọi node Relay đang giữ kết nối của $R$ (qua Redis Pub/Sub) trong < 2 giây.
  2. Thiết bị tin cậy $A$ nhận sự kiện `DEVICE_REVOKED`, tự động sinh khóa mới `SEK_{e+1}` (tăng `key_epoch`), bọc `SEK_{e+1}` bằng `KX_pub` của **tất cả thiết bị `ACTIVE` còn lại** (loại trừ $R$), ký bằng `IK_priv_A` và đẩy lên Server với điều kiện nguyên tử (`expected_epoch = e`).
  3. Mọi gói tin clipboard mới dùng `key_epoch = e+1` → $R$ hoàn toàn không có khả năng giải mã ngay cả khi chặn bắt lưu lượng mạng.
- **Xoay vòng định kỳ:** Hỗ trợ tự động xoay `SEK` sau mỗi 90 ngày hoặc khi đạt ngưỡng số bản tin cấu hình.

### 4.6 Chống Tấn công Phát lại (Replay Protection)
Kết hợp 3 lớp bảo vệ độc lập:
1. **Timestamp Window:** Mỗi `EnvelopeHeader` chứa `sent_at_ms` (UTC). Thiết bị nhận từ chối bản tin lệch quá ±5 phút (chấp nhận sai lệch đồng hồ hợp lý, cấu hình được).
2. **Per-Sender Monotonic Counter & Sliding Window:** Mỗi thiết bị gửi duy trì bộ đếm đơn điệu `sender_seq` (lưu bền vững trong local DB) kết hợp `message_id` (UUIDv7). Phía nhận lưu trạng thái `(sender_device_id -> highest_seq, seen_ids_window)` để từ chối mọi gói tin trùng `message_id` hoặc `sender_seq` đã xử lý.
3. **Binding trong AAD:** Cả `message_id`, `sender_seq`, `sent_at_ms` và `key_epoch` đều nằm trong AAD của AES-256-GCM nên không thể bị sửa đổi để lách kiểm tra.

### 4.7 Bảo vệ Lưu trữ Cục bộ & Token (Local DB Encryption & Secure Token Storage)
- **Local Database:** Mã hóa toàn bộ tệp bằng **SQLCipher 4** (AES-256-CBC, HMAC-SHA512, 256-bit random raw key `DB_KEY`). Tệp ảnh/tệp đính kèm lưu cache cục bộ cũng được mã hóa bằng khóa dẫn xuất từ `DB_KEY`.
- **OS Secret Store (BẮT BUỘC, không có fallback plaintext):**
  - *Windows:* Windows Credential Manager / DPAPI (`CryptProtectData` với scope `CRYPTPROTECT_LOCAL_MACHINE` tắt, chỉ `CURRENT_USER`).
  - *macOS:* Keychain Services với `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`.
  - *Android:* Android Keystore System (hardware-backed AES-256-GCM master key bọc `DB_KEY`, `IK_priv`, `KX_priv`, `SEK_e` và Refresh Token).
  - *iOS (tương lai):* iOS Keychain + Secure Enclave (`ThisDeviceOnly`).
- **Session & Token Management:** Access Token ngắn hạn (JWT/PASETO, TTL 15 phút) chỉ giữ trong RAM; Refresh Token gắn chặt `device_id` (TTL 30 ngày, bắt buộc **Refresh Token Rotation** kèm phát hiện tái sử dụng — nếu Refresh Token cũ bị dùng lại, tự động thu hồi cả chuỗi phiên của thiết bị đó).

### 4.8 Xác thực Truyền tệp, Lọc Nội dung Nhạy cảm, Chính sách Log & Khôi phục Tài khoản
- **File Transfer Validation:**
  - Chuẩn hóa tên tệp (loại bỏ ký tự điều khiển, cấm `/`, `\`, `..`, tên thiết bị đặc biệt Windows như `CON`, `NUL`, `AUX`, giới hạn độ dài 255 byte).
  - Không bao giờ tự động mở/thực thi tệp vừa nhận; cảnh báo rõ với phần mở rộng thực thi (`.exe`, `.msi`, `.bat`, `.ps1`, `.app`, `.dmg`, `.sh`, `.apk`).
  - Tự động gắn cờ nguồn Internet: Windows Alternate Data Stream `Zone.Identifier` (`ZoneId=3`), macOS extended attribute `com.apple.quarantine`.
- **Sensitive Clipboard Exclusions:**
  - *Windows:* Bỏ qua nếu clipboard chứa `ExcludeClipboardContentFromMonitorProcessing` hoặc `CanIncludeInClipboardHistory = 0`, hoặc cửa sổ foreground thuộc danh sách ứng dụng loại trừ (mặc định: 1Password, Bitwarden, KeePass, KeePassXC, LastPass, Dashlane).
  - *macOS:* Bỏ qua nếu pasteboard có `org.nspasteboard.ConcealedType`, `org.nspasteboard.TransientType`, `org.nspasteboard.AutoGeneratedType`, hoặc `frontmostApplication.bundleIdentifier` thuộc danh sách loại trừ.
  - *Android:* Kiểm tra `ClipDescription.extras?.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE)` (API 33+).
  - *Heuristic tùy chọn (opt-in):* Phát hiện chuỗi giống mã OTP 6 chữ số hoặc định dạng private key (`-----BEGIN ... PRIVATE KEY-----`) để hỏi hoặc tự động chặn đồng bộ; tùy chọn Auto-clear clipboard sau $N$ giây.
- **Logging Policy (Cấm tuyệt đối lộ dữ liệu):**
  - Cấm log nội dung clipboard, ciphertext, khóa mật mã, token, tên tệp người dùng hoặc email không ẩn danh.
  - Áp dụng cấu trúc Structured Logging (JSON) với bộ lọc redaction bắt buộc ở tầng logger cho mọi trường nhạy cảm.
- **Account Recovery:**
  - Vì hệ thống là Zero-Knowledge, **Server không thể khôi phục dữ liệu đã mã hóa nếu người dùng mất toàn bộ thiết bị và mất Recovery Key**.
  - Cơ chế khôi phục chính thức: Người dùng nhập **24-word Recovery Key** (đã sao lưu khi đăng ký) để tái tạo `ARK`, giải mã bản sao lưu `SEK_e` (được bọc bằng `ARK` lưu trên Server), hoặc chọn **"Reset Encryption Keys"** (tạo `ARK`/`SEK` mới, bỏ qua dữ liệu mã hóa cũ).

### 4.9 Các quyết định bảo mật BẮT BUỘC cần Independent Security Review (Kiểm toán độc lập)
1. Giao thức trao đổi khóa & đối chiếu SAS khi ghép đôi thiết bị (chống MITM từ Relay Server bị xâm nhập).
2. Máy trạng thái Key Rotation đồng thời (concurrent rotation) khi 2 thiết bị cùng thu hồi thiết bị khác lúc offline/online.
3. Triển khai `sync-crypto` (xử lý xóa bộ nhớ `zeroize`, không lộ timing side-channel, kiểm tra giới hạn kích thước chunk/padding).
4. Cơ chế lưu trữ khóa trong OS Keychain/DPAPI/Android Keystore và tương tác với tính năng PIN/Biometric Lock.
5. Thiết kế Ephemeral Blob Storage (ngăn chặn SSRF, path traversal, và truy cập trái phép presigned URL).

---

## DELIVERABLE 5: NEW INDEPENDENT PROTOCOL SPECIFICATION (V1)

> **Tên mã giao thức (tạm thời):** `SyncProto v1` — Định nghĩa hoàn toàn độc lập bằng **Protocol Buffers v3 (`proto3`)**, vận hành trên WebSocket Binary Frames (qua TLS 1.3) cho gói tin nhỏ và HTTPS Streaming cho tệp lớn.

### 5.1 Đàm phán phiên bản (Version Negotiation)
Ngay sau khi WebSocket kết nối tới `/v1/relay/ws` (xác thực qua `Authorization: Bearer <access_token>`), Client gửi khung `ClientHello` và Server phản hồi `ServerHello`:
- Client khai báo `supported_versions: [1]`, `device_id`, `capabilities` (`max_inline_bytes`, `supports_chunked_transfer`, `compression_algos: ["zstd", "none"]`), và `current_key_epoch`.
- Server chọn `negotiated_version` cao nhất mà cả hai hỗ trợ, trả về `session_id`, `server_time_ms` (để client phát hiện lệch đồng hồ), `heartbeat_interval_ms`, `max_frame_bytes` và danh sách `online_device_ids`. Nếu không có phiên bản chung, Server đóng kết nối với mã lỗi `4002 UNSUPPORTED_PROTOCOL_VERSION`.

### 5.2 Lược đồ bản tin (Protobuf v3 Schema)

```protobuf
syntax = "proto3";
package syncproto.v1;

enum ContentType {
  CONTENT_TYPE_UNSPECIFIED = 0;
  CONTENT_TYPE_TEXT_PLAIN = 1;
  CONTENT_TYPE_IMAGE = 2;
  CONTENT_TYPE_FILE_MANIFEST = 3;   // Metadata danh sách tệp Quick Share (tệp tải qua streaming)
  CONTENT_TYPE_CONTROL_KEY_UPDATE = 10;
}

enum Compression {
  COMPRESSION_NONE = 0;
  COMPRESSION_ZSTD = 1;
}

// Toàn bộ serialized bytes của EnvelopeHeader được dùng trực tiếp làm AAD cho AES-256-GCM
message EnvelopeHeader {
  uint32 protocol_version = 1;      // = 1
  bytes message_id = 2;             // 16 bytes UUIDv7
  string sender_device_id = 3;      // UUIDv7 string
  repeated string target_device_ids = 4; // Rỗng = gửi tất cả thiết bị ACTIVE trừ sender
  uint64 sender_seq = 5;            // Bộ đếm đơn điệu tăng dần theo từng thiết bị gửi
  uint32 key_epoch = 6;             // Phiên bản Sync Epoch Key (SEK_e)
  ContentType content_type = 7;
  Compression compression = 8;
  int64 sent_at_ms = 9;             // UTC epoch milliseconds
  int64 expires_at_ms = 10;         // Hạn sử dụng của gói tin (TTL)
  uint64 plaintext_size = 11;       // Kích thước dữ liệu gốc (bytes)
  uint32 chunk_index = 12;          // 0 nếu gửi 1 mảnh
  uint32 total_chunks = 13;         // 1 nếu gửi 1 mảnh
  string transfer_id = 14;          // Gắn kết các chunk của cùng 1 phiên Quick Share
}

message EncryptedEnvelope {
  bytes header_bytes = 1;           // Raw serialized EnvelopeHeader (dùng trực tiếp làm AAD)
  bytes nonce = 2;                  // 12 bytes (96-bit) AES-GCM nonce
  bytes ciphertext = 3;             // Ciphertext + 16 bytes GCM auth tag
  bytes sender_signature = 4;       // 64 bytes Ed25519 signature over SHA-256(header_bytes || nonce || ciphertext)
}

message AckFrame {
  bytes message_id = 1;
  enum Status {
    ACK_OK = 0;
    ACK_DUPLICATE = 1;
    ACK_KEY_EPOCH_MISMATCH = 2;
    ACK_SIZE_LIMIT_EXCEEDED = 3;
    ACK_EXPIRED = 4;
    ACK_AUTH_FAILED = 5;
  }
  Status status = 2;
  uint32 expected_key_epoch = 3;    // Gửi kèm nếu KEY_EPOCH_MISMATCH
}

message CancelTransferFrame {
  string transfer_id = 1;
  string reason = 2;                // "USER_CANCELLED" | "STORAGE_FULL" | "ERROR"
}

message RelayFrame {
  oneof payload {
    ClientHello client_hello = 1;
    ServerHello server_hello = 2;
    EncryptedEnvelope envelope = 3;
    AckFrame ack = 4;
    CancelTransferFrame cancel_transfer = 5;
    PingFrame ping = 6;
    PongFrame pong = 7;
    PresenceUpdate presence = 8;
  }
}
```

### 5.3 Truyền tải phân mảnh & Streaming (Chunked Transfer, Integrity, Retry, Cancel, Expiration)
- **Inline Clipboard (Text/Ảnh nhỏ ≤ 2 MB):** Gửi trực tiếp qua WebSocket bằng `EncryptedEnvelope` (1 mảnh duy nhất `total_chunks = 1`, nén `ZSTD` tùy chọn trước khi mã hóa nếu có lợi về dung lượng).
- **Quick Share / Tệp lớn (> 2 MB):**
  1. Thiết bị gửi yêu cầu cấp phiên truyền tải (`POST /v1/transfers`) kèm kích thước tổng, `expires_at` (mặc định 15 phút) và danh sách `target_device_ids`.
  2. Thiết bị gửi chia tệp thành các **Chunk kích thước cố định 1 MiB** (đọc streaming từ ổ đĩa, không nạp toàn bộ tệp vào RAM).
  3. Mỗi chunk $i$ được mã hóa độc lập bằng AES-256-GCM với khóa tệp ngẫu nhiên `FileKey` (256-bit), nonce duy nhất và AAD = `transfer_id || chunk_index || is_final_chunk` (chống hoán đổi thứ tự hoặc cắt bớt chunk cuối). Đồng thời tính **SHA-256** toàn tệp gốc.
  4. Upload song song có giới hạn (tối đa 3 chunk cùng lúc) lên Ephemeral Blob Endpoint kèm cơ chế **Retry** (tối đa 3 lần với exponential backoff cho chunk lỗi mạng).
  5. Gửi 1 bản tin `CONTENT_TYPE_FILE_MANIFEST` (được mã hóa bằng `SEK_e` qua WebSocket) chứa `transfer_id`, `FileKey`, danh sách tệp, kích thước và `file_sha256`.
  6. **Cancellation:** Bất kỳ phía nào gửi `CancelTransferFrame` (hoặc gọi `DELETE /v1/transfers/{id}`) sẽ dừng ngay upload/download và xóa blob tạm trên server.
  7. **Expiration:** Server tự động xóa blob hết hạn theo `expires_at_ms`; Client bỏ qua manifest đã quá hạn.

### 5.4 Sơ đồ Tuần tự (Sequence Diagrams)

#### Luồng 1: Đồng bộ Clipboard thời gian thực kèm ACK & chống Replay
```mermaid
sequenceDiagram
    participant DevA as Device A (sync-core)
    participant Relay as Go Relay Server
    participant DevB as Device B (sync-core)

    DevA->>DevA: Bắt sự kiện Copy -> Lọc Privacy -> Tính BLAKE3 digest (mới)
    DevA->>DevA: Tạo EnvelopeHeader (UUIDv7, sender_seq++, key_epoch=e)
    DevA->>DevA: Dẫn xuất MEK -> AES-256-GCM(plaintext, AAD=header_bytes) -> Ký Ed25519
    DevA->>Relay: RelayFrame.envelope (WebSocket Binary)
    Relay->>Relay: Kiểm tra session hợp lệ & kích thước <= max_frame_bytes
    Relay-->>DevA: RelayFrame.ack (Relay accepted)
    Relay->>DevB: Forward RelayFrame.envelope (chỉ gửi thiết bị ACTIVE khác sender)
    DevB->>DevB: Kiểm tra expires_at, Replay Window (sender_seq, message_id), Ed25519 sig
    DevB->>DevB: Giải mã AES-256-GCM với AAD=header_bytes
    DevB->>DevB: Lưu SQLCipher History -> Ghi OS Clipboard (đánh dấu echo token)
    DevB->>Relay: RelayFrame.ack (ACK_OK)
```

#### Luồng 2: Quick Share Streaming đa tệp kèm Hủy (Cancel)
```mermaid
sequenceDiagram
    participant DevA as Device A
    participant API as Transfer Service (Go)
    participant Blob as Ephemeral Encrypted Store
    participant DevB as Device B

    DevA->>API: POST /v1/transfers (total_bytes, chunk_count, target_device_ids)
    API-->>DevA: 201 Created (transfer_id, upload_urls, expires_at)
    loop Streaming từng chunk 1 MiB từ đĩa
        DevA->>DevA: Mã hóa chunk i (AES-GCM, FileKey, AAD=transfer_id||i||is_final)
        DevA->>Blob: PUT chunk i (có retry nếu rớt mạng)
    end
    DevA->>DevB: [Qua Relay WS] EncryptedEnvelope (CONTENT_TYPE_FILE_MANIFEST chứa FileKey + SHA256)
    DevB->>DevB: Hiện thông báo nhận tệp + tiến trình
    alt Người dùng chấp nhận
        loop Streaming từng chunk 1 MiB xuống đĩa tạm
            DevB->>Blob: GET chunk i
            DevB->>DevB: Giải mã & xác thực AAD -> Ghi stream xuống đĩa
        end
        DevB->>DevB: Xác minh SHA-256 toàn tệp -> Gắn MotW/Quarantine -> Di chuyển vào thư mục đích
    else Người dùng bấm Hủy (Cancel)
        DevB->>API: DELETE /v1/transfers/{transfer_id}
        DevB->>DevA: [Qua Relay WS] CancelTransferFrame
        API->>Blob: Xóa ngay toàn bộ chunks tạm
    end
```

### 5.5 Yêu cầu Kiểm thử Tương thích Chéo Nền tảng (Cross-Platform Compatibility Tests)
Thư mục `core/test-vectors/` phải duy trì bộ **Golden Test Vectors** bất biến (có versioning) để chạy tự động trên CI cho Windows, macOS, Android và Go Server:
1. **Vector 1 (Protobuf Canonical Framing):** Byte array cố định của `EnvelopeHeader` → đảm bảo Rust và Go parse ra cùng giá trị trường.
2. **Vector 2 (KDF & AEAD Decryption):** Cho trước `SEK_e`, `message_id`, `header_bytes`, `nonce`, `ciphertext` → mọi nền tảng phải giải mã ra đúng plaintext (UTF-8 tiếng Việt, emoji, binary ảnh) và **từ chối** khi sửa đổi 1 bit bất kỳ trong `header_bytes` (AAD) hoặc `ciphertext`.
3. **Vector 3 (Ed25519 Signature & X25519 Key Wrap):** Kiểm tra tạo/giải mã gói `device_key_envelopes` giữa Rust Core và kiểm thử mô phỏng.
4. **Vector 4 (Chunked Streaming Integrity):** Tệp thử nghiệm 3.5 MiB (4 chunks) → xác minh từ chối nếu hoán đổi chunk 1 và chunk 2 hoặc cắt mất chunk cuối.
5. **Vector 5 (Replay & Expiration Rejection):** Xác minh gói tin lặp `message_id`, `sender_seq` cũ, hoặc `expires_at_ms` trong quá khứ đều bị loại bỏ với đúng mã `AckFrame.Status`.
