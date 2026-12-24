# PHẦN 3/5 (V2): SECURITY & CRYPTOGRAPHY SPECIFICATION VÀ NEW INDEPENDENT PROTOCOL SPECIFICATION

> **Phiên bản tài liệu:** `v2.0` (Đã hiệu chỉnh toàn diện sau Phase 2.1 Consistency Review)  
> **Trạng thái:** Design-Only Clean-Room Specification (Chưa triển khai, chưa kiểm thử thực tế)  
> **Nguyên tắc:** Chỉ sử dụng các chuẩn mật mã quốc tế đã qua kiểm toán (NIST SP 800-38D, RFC 5869, RFC 7748, RFC 8032, RFC 9106). Tuyệt đối không tự thiết kế thuật toán mật mã mới.

---

## DELIVERABLE 4: AUTHORITATIVE SECURITY AND CRYPTOGRAPHY SPECIFICATION

### 4.1 Bảng Phân cấp Khóa Chuẩn (Authoritative Key Hierarchy)

Mọi tài liệu trong hệ thống chỉ sử dụng **duy nhất** tên gọi, kích thước và vai trò khóa trong bảng dưới đây:

| Tên khóa | Ký hiệu | Thuật toán / Kích thước | Nơi sinh & Lưu trữ | Vai trò & Vòng đời |
|---|---|---|---|---|
| **Account Root Key** | `ARK` | 256-bit CSPRNG | Sinh trên thiết bị đầu tiên; bọc lưu trên server hoặc khôi phục từ Recovery Key | Khóa gốc tài khoản dùng duy nhất để bọc/giải mã bản sao lưu `SEK_e` (`recovery_blob`). Không dùng trực tiếp để mã hóa clipboard. |
| **Recovery Key** | `RK` | 24 từ BIP-39 (256-bit entropy + checksum) | Mã hóa trực tiếp từ `ARK`; người dùng lưu ngoại tuyến | Khôi phục quyền truy cập `ARK` khi mất toàn bộ thiết bị. Server không bao giờ nhìn thấy. |
| **Sync Epoch Key** | `SEK_e` | 256-bit CSPRNG, gắn `key_epoch = e` | Sinh trên thiết bị tin cậy; lưu trong OS Secret Store; phân phối qua `device_key_envelopes` | Khóa gốc dẫn xuất khóa bản tin trong chu kỳ `e`. Bắt buộc xoay vòng sang `e + 1` khi thu hồi thiết bị hoặc định kỳ 90 ngày. |
| **Per-Message Encryption Key** | `MEK` | 256-bit via `HKDF-SHA256` | Dẫn xuất tạm trong RAM, xóa ngay (`zeroize`) sau khi dùng | Mã hóa duy nhất 1 `EncryptedEnvelope` bằng `AES-256-GCM`. |
| **File Encryption Key** | `FEK` | 256-bit CSPRNG (riêng cho từng tệp `file_id`) | Sinh tại thiết bị gửi; truyền bên trong `FileManifest` đã mã hóa bằng `MEK` | Khóa gốc riêng cho từng tệp trong phiên Quick Share. |
| **Per-Chunk Encryption Key** | `CEK_i` | 256-bit via `HKDF-SHA256` | Dẫn xuất tạm từ `FEK` cho từng `chunk_index = i`, xóa ngay sau khi dùng | Mã hóa duy nhất 1 chunk tệp bằng `AES-256-GCM`. Đảm bảo không bao giờ lặp `(key, nonce)` trên mọi kích thước tệp. |
| **Device Identity Key** | `IK_pub`, `IK_priv` | Ed25519 (RFC 8032) | Sinh 1 lần trên mỗi thiết bị; `IK_priv` khóa cứng trong OS Secret Store | Ký xác thực **mọi** `EncryptedEnvelope`, `device_key_envelopes`, và yêu cầu ghép đôi/xoay khóa. |
| **Device Key Agreement Key** | `KX_pub`, `KX_priv` | X25519 (RFC 7748) | Sinh 1 lần trên mỗi thiết bị; `KX_priv` khóa cứng trong OS Secret Store | Tham gia X25519 ECDH khi ghép đôi thiết bị và nhận bản bọc `SEK_e` khi xoay khóa. |
| **Pairing Ephemeral Key** | `eph_A`, `eph_B` | X25519 (RFC 7748) | Sinh mới cho mỗi phiên ghép đôi trong RAM; **zeroize ngay lập tức** sau khi xong/hết hạn | Tạo forward secrecy cho quá trình bọc `SEK_e` khi ghép đôi và ràng buộc vào SAS. |
| **Local Database Key** | `DB_KEY` | 256-bit CSPRNG | Sinh 1 lần trên mỗi thiết bị; lưu trong OS Secret Store | Khóa mã hóa SQLCipher 4 và tệp cache cục bộ. Không đồng bộ lên server. |

---

### 4.2 Giao thức Ghép đôi Thiết bị Xác thực (Authenticated Secure Pairing — X25519 + Transcript Binding + SAS)

Thiết kế ghép đôi giữa thiết bị tin cậy hiện có $A$ (Approver) và thiết bị mới $B$ (Requester) chống lại **MITM, Relay Server bị xâm nhập, Replay Pairing Request và Device Key Substitution**:

#### Bước 1: Khởi tạo & Trao đổi Ephemeral Public Keys
1. $A$ sinh cặp khóa tạm X25519 `(eph_priv_A, eph_pub_A)` và gọi `POST /api/v1/pairing/initiate` gửi `eph_pub_A` (có ký `IK_priv_A`). Server tạo `pairing_id` (UUIDv7), `pairing_code` ngẫu nhiên 6 ký tự (TTL **120 giây**, dùng 1 lần) và trả về cho $A$.
2. $B$ đăng nhập tài khoản (nhận token phạm vi `PENDING`), sinh `device_id_B`, `(IK_B, KX_B)` và cặp khóa tạm `(eph_priv_B, eph_pub_B)`.
3. $B$ nhập `pairing_code` (hoặc quét QR từ $A$ chứa `pairing_id + pairing_code + SHA256(IK_pub_A || eph_pub_A)`) và gọi `POST /api/v1/pairing/claim` gửi `IK_pub_B`, `KX_pub_B`, `eph_pub_B` kèm chữ ký `IK_priv_B` trên `(pairing_id || device_id_B || KX_pub_B || eph_pub_B)`.

#### Bước 2: Thỏa thuận khóa 3-DH & Ràng buộc Transcript (Transcript Binding)
Cả $A$ và $B$ đều nhận đủ bộ khóa công khai của phía kia từ Server và tự tính độc lập:
1. **3-DH Shared Secret (`SS`):**
   - Trên $A$: `SS = X25519(eph_priv_A, eph_pub_B) || X25519(KX_priv_A, eph_pub_B) || X25519(eph_priv_A, KX_pub_B)`
   - Trên $B$: `SS = X25519(eph_priv_B, eph_pub_A) || X25519(eph_priv_B, KX_pub_A) || X25519(KX_priv_B, eph_pub_A)`
   *(Nếu bất kỳ phép X25519 nào trả về điểm toàn 0 — all-zero output — bắt buộc hủy phiên ngay lập tức).*
2. **Canonical Transcript Hash (`T`):**
   ```text
   T = SHA-256(
       "sync-pairing-v1" ||
       pairing_id (16B) || user_id (16B) ||
       device_id_A (16B) || IK_pub_A (32B) || KX_pub_A (32B) || eph_pub_A (32B) ||
       device_id_B (16B) || IK_pub_B (32B) || KX_pub_B (32B) || eph_pub_B (32B)
   )
   ```
3. **Dẫn xuất khóa & SAS bằng HKDF-SHA256:**
   - `PRK = HKDF-Extract(salt = T, IKM = SS)`
   - `SAS_bytes = HKDF-Expand(PRK, info = "sync-pairing-sas-v1", L = 4)` → Chuyển đổi unbiased sang **mã SAS 6 chữ số** (`000000`–`999999`, hiển thị dạng `XXX-XXX`).
   - `WrapKey = HKDF-Expand(PRK, info = "sync-pairing-wrap-v1", L = 32)` (256-bit).

#### Bước 3: Xác minh SAS & Bọc Khóa `SEK_e`
- **Thủ tục xác minh:** Cả hai màn hình $A$ và $B$ hiển thị mã `SAS` 6 chữ số. Người dùng **bắt buộc** đối chiếu trực quan 2 màn hình giống hệt nhau rồi mới bấm **Approve** trên $A$ (hoặc quét QR trực tiếp có nhúng fingerprint `IK_pub_A || eph_pub_A`, tự động xác minh out-of-band).
- **Bọc khóa:** $A$ mã hóa `SEK_e` (kèm `key_epoch`) bằng `AES-256-GCM(key = WrapKey, nonce = random_96bit, aad = T || be32(key_epoch))`, ký toàn bộ gói bằng `IK_priv_A`, gửi qua `POST /api/v1/pairing/{id}/approve`.
- **Xử lý vòng đời khóa tạm & Giới hạn Forward Secrecy:**
  - `eph_priv_A` và `eph_priv_B` chỉ tồn tại trong RAM và bị **zeroize ngay lập tức** sau khi bọc/mở khóa hoặc khi phiên hết hạn 120s.
  - **Giới hạn Forward Secrecy (nêu rõ):** 3-DH với khóa tạm bảo vệ quá trình truyền `SEK_e` không bị giải mã hồi tố nếu `KX_priv_A`/`KX_priv_B` bị lộ về sau. Tuy nhiên, bản thân `SEK_e` vẫn là khóa đối xứng tồn tại cho đến chu kỳ xoay khóa tiếp theo (`e + 1`) — tức là nếu kẻ tấn công đánh cắp `SEK_e` trực tiếp từ RAM/Keychain của một thiết bị đang hoạt động, chúng có thể giải mã các bản tin cùng chu kỳ `e` đã thu thập trước đó.

#### Phân tích phòng thủ các kịch bản tấn công Pairing
- **MITM / Compromised Relay Server:** Nếu Server cố thay thế `eph_pub` hoặc `KX_pub` bằng khóa của chính mình để đọc `WrapKey`, `SS` và `T` trên $A$ và $B$ sẽ hoàn toàn khác nhau → xác suất trùng mã SAS 6 chữ số chỉ là $10^{-6}$ (giới hạn tối đa 1 lần thử cho mỗi `pairing_id`, sai là hủy).
- **Replayed Pairing Request:** `pairing_id` là duy nhất, hết hạn sau 120s, server đánh dấu tiêu thụ nguyên tử (`WAITING` → `CLAIMED` → `APPROVED`/`REJECTED`) và `eph_pub` sinh mới hoàn toàn mỗi phiên.
- **Device Key Substitution:** Cả `IK_pub` và `KX_pub` của cả hai thiết bị đều bị ràng buộc trực tiếp trong `T` (salt của HKDF) và trong AAD của gói bọc `SEK_e`.

---

### 4.3 Tách bạch Thu hồi Thiết bị (Device Revocation) & Máy trạng thái Xoay vòng Khóa

Hệ thống tách bạch nghiêm ngặt **5 tầng độc lập** của quá trình thu hồi thiết bị $R$:

| Tầng | Cơ chế thực hiện | Thời điểm có hiệu lực | Giới hạn cần minh bạch |
|---|---|---|---|
| **1. Server Session Revocation** | Đánh dấu `devices.status = 'REVOKED'`, thu hồi mọi `device_sessions` & `token_family_id` của $R$ trong PostgreSQL. | Ngay lập tức khi `POST /api/v1/devices/{id}/revoke` trả `200 OK`. | Không ngăn được $R$ giải mã gói tin nếu $R$ nghe lén mạng ở `key_epoch` cũ. |
| **2. Immediate WebSocket Disconnect** | Server phát tín hiệu qua Pub/Sub buộc mọi node Relay đóng socket của $R$ với mã `4003 DEVICE_REVOKED`. | < 2 giây (best-effort theo độ trễ mạng). | Ngắt kênh nhận chủ động, **KHÔNG** đồng nghĩa thu hồi mật mã. |
| **3. Cryptographic Key Rotation** | Một thiết bị `ACTIVE` còn lại sinh `SEK_{e+1}`, bọc cho tất cả thiết bị `ACTIVE` khác (trừ $R$), commit `POST /api/v1/keys/rotate` với `expected_epoch = e`. | Khi server commit `users.current_key_epoch = e + 1` và `rotation_state = 'CLEAN'`. | Cần ít nhất 1 thiết bị `ACTIVE` online để thực hiện xoay khóa (vì server zero-knowledge không thể tự sinh `SEK_{e+1}`). |
| **4. Future-Message Exclusion** | Mọi thiết bị `ACTIVE` nhận `KeyRotationNotice`, tải `SEK_{e+1}` và chỉ mã hóa bản tin mới bằng `key_epoch = e + 1`. | Ngay sau khi thiết bị gửi cập nhật lên `e + 1`. | **Đây mới là thời điểm thu hồi có hiệu lực mật mã thực sự.** |
| **5. Historical Data** | Dữ liệu clipboard/tệp mà $R$ đã nhận và giải mã trước thời điểm thu hồi nằm trong bộ nhớ/SQLCipher cục bộ của $R$. | **KHÔNG THỂ thu hồi hồi tố bằng mật mã.** | Ứng dụng trên $R$ sẽ xóa DB cục bộ khi nhận `4003` (best-effort), nhưng không thể đảm bảo nếu thiết bị $R$ đã bị kẻ tấn công kiểm soát offline. |

#### Xử lý khi TẤT CẢ thiết bị tin cậy còn lại đều đang Offline (`ROTATION_PENDING` State Machine)
```mermaid
stateDiagram-v2
    [*] --> CLEAN: Tài khoản khởi tạo (epoch = 1)
    CLEAN --> ROTATION_PENDING: Revoke thiết bị R\n(users.rotation_state = ROTATION_PENDING)
    ROTATION_PENDING --> ROTATION_PENDING: Server TỪ CHỐI mọi EncryptedEnvelope mới ở epoch cũ\n(trả ACK_KEY_ROTATION_REQUIRED)
    ROTATION_PENDING --> CLEAN: Thiết bị ACTIVE đầu tiên kết nối lại\n-> Sinh SEK_{e+1}, bọc cho các thiết bị ACTIVE\n-> POST /api/v1/keys/rotate (expected_epoch = e) thành công
    ROTATION_PENDING --> CLEAN: Nếu không còn thiết bị ACTIVE nào:\nNgười dùng dùng Recovery Key trên thiết bị mới để tạo epoch mới
```
- **Quy tắc cưỡng chế trên Server:** Khi `users.rotation_state = 'ROTATION_PENDING'`, Relay Server **từ chối chuyển tiếp** mọi `EncryptedEnvelope` có `key_epoch <= current_key_epoch` và trả `AckFrame(ACK_KEY_ROTATION_REQUIRED)`. Điều này đảm bảo không thiết bị nào vô tình gửi dữ liệu mới bằng khóa mà thiết bị bị thu hồi vẫn biết.

---

### 4.4 Đặc tả Dẫn xuất Khóa, AAD, Nonce & Chữ ký Ed25519 (Single Source of Truth)

#### 1. Dẫn xuất khóa bản tin (`MEK`) & Nonce
- Với mỗi `EncryptedEnvelope` (chứa `message_id` 16-byte UUIDv7 duy nhất và `content_type`):
  - `MEK = HKDF-SHA256(salt = message_id, ikm = SEK_e, info = "syncproto-v1-mek" || be32(content_type), L = 32)`
  - `nonce`: **12 bytes (96-bit)** sinh ngẫu nhiên bằng CSPRNG cho mỗi gói tin. Vì `MEK` là duy nhất cho mỗi `message_id`, xác suất va chạm `(MEK, nonce)` bằng 0 tuyệt đối.

#### 2. Quy tắc AAD duy nhất (Authoritative AAD Schema)
- **Đối với `EncryptedEnvelope`:** `AAD = header_bytes` (chính xác mảng byte Protobuf của `EnvelopeHeader` trước khi gửi và ngay khi nhận, **không** deserialize rồi re-serialize lại). Toàn bộ các trường an ninh trọng yếu (`protocol_version`, `message_id`, `sender_device_id`, `target_device_ids`, `sender_seq`, `key_epoch`, `content_type`, `compression`, `sent_at_ms`, `expires_at_ms`, `plaintext_size`, `transfer_id`) đều nằm trong `EnvelopeHeader` nên được bảo vệ toàn vẹn tuyệt đối bởi GCM tag.
- **Đối với từng Chunk của Quick Share:** Xem Mục 4.6 bên dưới.

#### 3. Quy tắc Chữ ký Ed25519 (Bắt buộc trên MỌI bản tin)
- **Chính sách:** **MỌI** `EncryptedEnvelope` (cả clipboard text/image, `FileManifest` lẫn bản tin điều khiển) **BẮT BUỘC** có chữ ký `Ed25519` (`sender_signature`, 64 bytes) tạo bởi `IK_priv` của `sender_device_id`.
- **Transcript chữ ký duy nhất (Exact Signature Transcript):**
  ```text
  sig_input = "syncproto-v1-env-sig" (20B ASCII)
              || SHA-256(header_bytes) (32B)
              || nonce (12B)
              || SHA-256(ciphertext) (32B)
  sender_signature = Ed25519_Sign(IK_priv_sender, sig_input)
  ```
- **Thứ tự xác minh phía nhận (Verify-Before-Decrypt):**
  1. Kiểm tra giới hạn kích thước khung.
  2. Parse sơ bộ `header_bytes` chỉ để lấy `sender_device_id` và tra cứu `IK_pub` trong danh sách thiết bị `ACTIVE` (nếu không tìm thấy hoặc thiết bị đã `REVOKED` → loại bỏ ngay).
  3. Xác minh `Ed25519_Verify(IK_pub, sig_input, sender_signature)` trên **chính xác `header_bytes` gốc đã nhận**. Nếu sai → từ chối (`ACK_AUTH_FAILED`).
  4. Kiểm tra `expires_at_ms`, cửa sổ lệch đồng hồ (±5 phút), và `ReplayWindow(sender_device_id, sender_seq, message_id)`.
  5. Kiểm tra `key_epoch` khớp `SEK_e` cục bộ (nếu lệch → tải envelope mới hoặc báo `ACK_KEY_EPOCH_MISMATCH`).
  6. Dẫn xuất `MEK` và giải mã `AES-256-GCM(MEK, nonce, ciphertext, aad = header_bytes)`.
  7. Giải nén nếu `compression == COMPRESSION_ZSTD` với giới hạn cứng `max_decompressed_size == plaintext_size` (chống zip-bomb).

---

### 4.5 Bảo vệ Lưu trữ Cục bộ, Token, Nội dung Nhạy cảm, Log & Khôi phục
- **Local DB:** SQLCipher 4 (`DB_KEY` 256-bit lưu trong OS Secret Store: Windows DPAPI `CURRENT_USER`, macOS Keychain `AfterFirstUnlockThisDeviceOnly`, Android Keystore hardware-backed). Không có fallback lưu plaintext trên đĩa.
- **Session & Token:** Access Token JWT/PASETO ngắn hạn (15 phút, chỉ giữ trong RAM); Refresh Token gắn `device_id` + `token_family_id` (30 ngày, bắt buộc rotation + phát hiện reuse).
- **Lọc nội dung nhạy cảm:** Tuân thủ cờ OS (`ExcludeClipboardContentFromMonitorProcessing`, `CanIncludeInClipboardHistory`, `org.nspasteboard.ConcealedType`/`TransientType`/`AutoGeneratedType`, Android `EXTRA_IS_SENSITIVE`), danh sách ứng dụng loại trừ cấu hình được, tùy chọn phát hiện OTP/private key, Auto-clear clipboard và khóa PIN/Biometric.
- **Chính sách Log:** Structured JSON logging với bộ redaction bắt buộc ở tầng logger; cấm tuyệt đối ghi nội dung clipboard, tên tệp nhạy cảm, khóa, token, hoặc `recovery_blob`.
- **Khôi phục tài khoản:** Nhập 24-word `Recovery Key` để tái tạo `ARK` → giải mã `recovery_blob` lấy `SEK_e` hiện tại; hoặc chọn "Reset Encryption Keys" (sinh `ARK`/`SEK` mới, chấp nhận không đọc được dữ liệu cũ).

---

### 4.6 Bảo mật Truyền tệp Streaming (Quick Share Streaming Security)

Toàn bộ dữ liệu lưu trên Server/Object Storage chỉ là **encrypted chunk blobs**.

1. **Định danh & Khóa theo từng tệp:**
   - Phiên truyền có `transfer_id` (UUIDv7). Mỗi tệp trong phiên có `file_id` (UUIDv7 riêng), `total_chunks` (mỗi chunk tối đa **1 MiB = 1,048,576 bytes** plaintext), `file_size_bytes`, `file_sha256` (digest toàn tệp gốc) và **khóa tệp riêng `FEK` (256-bit CSPRNG)**.
   - Toàn bộ danh sách `FileEntry` (chứa `file_id`, `sanitized_name`, `mime_type`, `file_size_bytes`, `total_chunks`, `file_sha256`, `fek`) được đặt trong `FileManifest` và gửi qua Relay dưới dạng `EncryptedEnvelope` (mã hóa bằng `MEK`, ký Ed25519).
2. **Dẫn xuất khóa theo từng Chunk (`CEK_i`) & Authenticated Chunk Metadata:**
   - Với mỗi chunk `i` (`0 <= i < total_chunks`) của tệp `file_id`:
     - `CEK_i = HKDF-SHA256(salt = file_id (16B) || be32(i), ikm = FEK, info = "syncproto-v1-chunk-key", L = 32)`
     - `chunk_nonce`: 12 bytes CSPRNG duy nhất.
     - **Canonical Chunk AAD (45 bytes cố định):**
       ```text
       chunk_aad = transfer_id (16B) || file_id (16B) || be32(chunk_index) (4B)
                   || be32(total_chunks) (4B) || is_final (1B: 0x00|0x01)
                   || be32(chunk_plaintext_size) (4B)
       ```
     - **Định dạng Chunk Blob gửi lên Server:** `chunk_nonce (12B) || AES-256-GCM(CEK_i, chunk_nonce, chunk_plaintext, aad = chunk_aad)`.
3. **Toàn vẹn & Chống tráo/cắt Chunk:**
   - Khi tải chunk `i`, thiết bị nhận tự dựng lại `chunk_aad` kỳ vọng từ `FileManifest` và giải mã bằng `CEK_i` → mọi hành vi hoán đổi thứ tự chunk, thay chunk từ tệp khác hoặc cắt bỏ chunk cuối đều làm hỏng GCM tag.
   - Sau khi ghi đủ `0..total_chunks-1` xuống tệp tạm cục bộ, thiết bị nhận tính lại **SHA-256 toàn tệp** và so sánh với `file_sha256` trong `FileManifest` (đã được ký Ed25519). Chỉ khi khớp 100% mới gắn cờ MotW (`Zone.Identifier` Win) / `com.apple.quarantine` (macOS) và di chuyển vào thư mục đích.
4. **Ủy quyền, Idempotency, Hủy & Dọn dẹp:**
   - **Upload Idempotency:** `PUT /api/v1/transfers/{transfer_id}/files/{file_id}/chunks/{chunk_index}` chỉ cho phép `sender_device_id`, kèm header `X-Chunk-SHA256` (digest ciphertext); server ghi nguyên tử vào storage, retry cùng chunk trả `200 OK` an toàn.
   - **Download Authorization:** `GET .../chunks/{chunk_index}` chỉ cấp phép cho thiết bị `ACTIVE` có trong bảng `ephemeral_transfer_recipients` và chỉ khi `now() < expires_at` và `status == 'READY'`.
   - **Cancellation Authorization:** `DELETE /api/v1/transfers/{transfer_id}` chỉ cho phép `sender_device_id` (hủy toàn phiên cho mọi người nhận) hoặc 1 recipient hợp lệ (đánh dấu từ chối riêng hoặc hủy phiên nếu chỉ có 1 người nhận).
   - **Storage Cleanup:** Khi hủy, tất cả người nhận đã xác nhận tải xong, hoặc quá `expires_at` (mặc định 15 phút), worker dọn dẹp xóa ngay toàn bộ chunk blobs khỏi Object Storage/FS (kèm S3 Lifecycle Policy 1 giờ làm lưới an toàn thứ hai).

---

### 4.7 Hạng mục BẮT BUỘC cần Independent Security Review
1. Chứng minh hình thức (formal/manual review) cho giao thức Pairing 3-DH + Transcript Binding + SAS.
2. Kiểm toán máy trạng thái `ROTATION_PENDING` và điều kiện tranh chấp (race condition) khi xoay khóa đồng thời.
3. Kiểm toán mã nguồn `sync-crypto` (zeroize, constant-time compare, memory bounds, fuzzing Protobuf).
4. Kiểm toán tích hợp OS Secret Store (DPAPI/Keychain/Android Keystore) và biên FFI UniFFI.
5. Kiểm toán cấu hình bảo mật Ephemeral Transfer Store và phân quyền REST/WS trên Go Server.

---

## DELIVERABLE 5: NEW INDEPENDENT PROTOCOL SPECIFICATION (`SyncProto v1`)

### 5.1 Quy tắc Phân tích Chuẩn & Ký Byte (Canonical Parsing & Signed-Byte Rules)
1. **Length-Safe Framing:** Mỗi WebSocket Binary Frame chứa đúng 1 `RelayFrame` đã serialize theo Protobuf v3, kích thước tối đa mặc định **4 MiB** (từ chối ngay ở tầng socket trước khi parse nếu vượt ngưỡng).
2. **Exact Raw Bytes Rule:** `EncryptedEnvelope.header_bytes` là trường `bytes` chứa `EnvelopeHeader` đã serialize. Phía nhận **tuyệt đối không** re-serialize `EnvelopeHeader` để kiểm tra chữ ký hay làm AAD; phải truyền nguyên bản `header_bytes` đã nhận vào hàm `Ed25519_Verify` và `AES-256-GCM`.
3. **Strict Bounds & Rejection:** Từ chối mọi `EnvelopeHeader` có `protocol_version != 1`, `message_id.len() != 16`, `nonce.len() != 12`, `sender_signature.len() != 64`, hoặc `plaintext_size > max_allowed_bytes`.

### 5.2 Định nghĩa Protobuf v3 Đầy đủ (Self-Contained — Không thiếu kiểu nào)

```protobuf
syntax = "proto3";
package syncproto.v1;

// ---------------- COMMON ENUMS ----------------

enum ContentType {
  CONTENT_TYPE_UNSPECIFIED = 0;
  CONTENT_TYPE_TEXT_PLAIN = 1;
  CONTENT_TYPE_IMAGE_PNG = 2;
  CONTENT_TYPE_IMAGE_JPEG = 3;
  CONTENT_TYPE_FILE_MANIFEST = 4;
  CONTENT_TYPE_CONTROL_KEY_ROTATION = 10;
}

enum Compression {
  COMPRESSION_NONE = 0;
  COMPRESSION_ZSTD = 1;
}

enum DevicePresenceState {
  PRESENCE_UNSPECIFIED = 0;
  PRESENCE_ONLINE = 1;
  PRESENCE_OFFLINE = 2;
}

enum TransferLifecycleStatus {
  TRANSFER_STATUS_UNSPECIFIED = 0;
  TRANSFER_STATUS_UPLOADING = 1;
  TRANSFER_STATUS_READY = 2;
  TRANSFER_STATUS_DOWNLOADING = 3;
  TRANSFER_STATUS_COMPLETED = 4;
  TRANSFER_STATUS_CANCELLED = 5;
  TRANSFER_STATUS_EXPIRED = 6;
  TRANSFER_STATUS_FAILED = 7;
}

// ---------------- HANDSHAKE & KEEPALIVE ----------------

message ClientCapabilities {
  uint64 max_inline_bytes = 1;
  bool supports_chunked_transfer = 2;
  repeated Compression supported_compressions = 3;
}

message ClientHello {
  repeated uint32 supported_versions = 1; // e.g. [1]
  string device_id = 2;                   // UUIDv7 string
  uint32 current_key_epoch = 3;
  ClientCapabilities capabilities = 4;
}

message ServerHello {
  uint32 negotiated_version = 1;
  string session_id = 2;                  // Ephemeral WS session UUIDv7
  int64 server_time_ms = 3;               // UTC epoch ms (dùng kiểm tra clock skew)
  uint32 heartbeat_interval_ms = 4;       // e.g. 25000
  uint64 max_frame_bytes = 5;             // e.g. 4194304 (4 MiB)
  uint32 current_key_epoch = 6;
  bool rotation_pending = 7;              // True nếu tài khoản đang chờ xoay khóa sau thu hồi
  repeated string online_device_ids = 8;
}

message PingFrame {
  uint64 ping_id = 1;
  int64 sent_at_ms = 2;
}

message PongFrame {
  uint64 ping_id = 1;
  int64 server_time_ms = 2;
}

message PresenceUpdate {
  string device_id = 1;
  DevicePresenceState state = 2;
  int64 observed_at_ms = 3;
}

// ---------------- CORE ENCRYPTED ENVELOPE ----------------

// Raw serialized bytes của EnvelopeHeader = AAD của AES-256-GCM
message EnvelopeHeader {
  uint32 protocol_version = 1;            // Bắt buộc = 1
  bytes message_id = 2;                   // 16 bytes UUIDv7
  string sender_device_id = 3;            // UUIDv7 string
  repeated string target_device_ids = 4;  // Rỗng = mọi thiết bị ACTIVE trừ sender
  uint64 sender_seq = 5;                  // Bộ đếm đơn điệu tăng dần theo sender
  uint32 key_epoch = 6;                   // Phiên bản SEK_e
  ContentType content_type = 7;
  Compression compression = 8;
  int64 sent_at_ms = 9;                   // UTC epoch ms
  int64 expires_at_ms = 10;               // UTC epoch ms (TTL)
  uint64 plaintext_size = 11;             // Kích thước plaintext trước nén/mã hóa
  string transfer_id = 12;                // UUIDv7 nếu content_type == FILE_MANIFEST
}

message EncryptedEnvelope {
  bytes header_bytes = 1;                 // Exact serialized EnvelopeHeader (AAD)
  bytes nonce = 2;                        // 12 bytes (96-bit) AES-GCM nonce
  bytes ciphertext = 3;                   // Ciphertext + 16 bytes GCM tag
  bytes sender_signature = 4;             // 64 bytes Ed25519 signature over Exact Signature Transcript
}

// ---------------- QUICK SHARE MANIFEST (Nằm BÊN TRONG plaintext của EncryptedEnvelope) ----------------

message FileEntry {
  string file_id = 1;                     // UUIDv7 riêng cho từng tệp
  string sanitized_name = 2;              // Tên tệp đã chuẩn hóa an toàn
  string mime_type = 3;
  uint64 file_size_bytes = 4;
  uint32 chunk_size_bytes = 5;            // Mặc định 1048576 (1 MiB)
  uint32 total_chunks = 6;
  bytes file_sha256 = 7;                  // 32 bytes SHA-256 toàn tệp gốc
  bytes fek = 8;                          // 32 bytes File Encryption Key riêng cho tệp này
}

message FileManifest {
  string transfer_id = 1;                 // Khớp EnvelopeHeader.transfer_id
  repeated FileEntry files = 2;
  int64 expires_at_ms = 3;
  string optional_note = 4;               // Ghi chú ngắn kèm tệp (tùy chọn)
}

// ---------------- ACKS, TRANSFER CONTROL & KEY ROTATION ----------------

message AckFrame {
  bytes message_id = 1;
  enum Status {
    ACK_OK = 0;
    ACK_DUPLICATE = 1;
    ACK_KEY_EPOCH_MISMATCH = 2;
    ACK_KEY_ROTATION_REQUIRED = 3;
    ACK_SIZE_LIMIT_EXCEEDED = 4;
    ACK_EXPIRED = 5;
    ACK_AUTH_FAILED = 6;
    ACK_REPLAY_REJECTED = 7;
  }
  Status status = 2;
  uint32 expected_key_epoch = 3;
}

message CancelTransferFrame {
  string transfer_id = 1;
  string actor_device_id = 2;
  string reason = 3;                      // "USER_CANCELLED" | "STORAGE_FULL" | "ERROR"
}

message TransferStatusFrame {
  string transfer_id = 1;
  string device_id = 2;
  TransferLifecycleStatus status = 3;
  uint32 completed_chunks = 4;
  uint32 total_chunks = 5;
  int64 updated_at_ms = 6;
}

message KeyRotationNotice {
  uint32 new_key_epoch = 1;
  string rotated_by_device_id = 2;
  bool rotation_pending = 3;
}

// ---------------- TOP-LEVEL WEBSOCKET FRAME ----------------

message RelayFrame {
  oneof payload {
    ClientHello client_hello = 1;
    ServerHello server_hello = 2;
    PingFrame ping = 3;
    PongFrame pong = 4;
    PresenceUpdate presence = 5;
    EncryptedEnvelope envelope = 6;
    AckFrame ack = 7;
    CancelTransferFrame cancel_transfer = 8;
    TransferStatusFrame transfer_status = 9;
    KeyRotationNotice key_rotation_notice = 10;
  }
}
```

### 5.3 Sơ đồ Tuần tự Luồng Desktop → Android (Pending-Receive Flow)

```mermaid
sequenceDiagram
    participant Desk as Desktop (Windows/macOS)
    participant Relay as Go Relay + Push Gateway
    participant FCM as Firebase Cloud Messaging
    participant And as Android (WorkManager + SQLCipher)

    Desk->>Relay: RelayFrame.envelope (Signed Ed25519 + AES-GCM)
    Relay->>Relay: Phát hiện Android device không mở WS -> Gửi push đánh thức (chỉ chứa wake signal, KHÔNG chứa clipboard)
    Relay->>FCM: High-priority data wake (event_type="PENDING_SYNC")
    FCM->>And: Đánh thức app -> Lên lịch WorkManager ngắn hạn
    And->>Relay: Kết nối ngắn hạn / kéo bản tin chờ đã mã hóa
    Relay-->>And: EncryptedEnvelope
    And->>And: Verify Ed25519 -> Kiểm tra Replay -> Giải mã AES-GCM
    And->>And: Lưu vào SQLCipher (is_pending = 1) -> Hiện Local Notification
    Note over And: Không tự ý ghi OS Clipboard khi đang ở nền!
    Note over And: Người dùng chạm thông báo -> Mở App -> Bấm nút "Copy"
    And->>And: Ghi OS Clipboard ở Foreground & cập nhật is_pending = 0
```

### 5.4 Bộ Golden Test Vectors Bắt buộc (Cross-Platform Compatibility)
Mọi thay đổi trên `sync-crypto`, `sync-protocol` và Go Server phải vượt qua 6 bộ vector chuẩn hóa trong `core/test-vectors/`:
1. **TV-01 (3-DH Pairing & SAS):** Khóa cố định `(IK_A, KX_A, eph_A, IK_B, KX_B, eph_B)` → xác minh `T`, `SAS` (6 chữ số) và `WrapKey` khớp tuyệt đối; thay 1 byte bất kỳ ở `KX_pub_B` phải cho ra `SAS` khác.
2. **TV-02 (Envelope AAD & Ed25519 Verify-Before-Decrypt):** Kiểm tra giải mã thành công với `header_bytes` gốc và từ chối khi sửa 1 bit ở `header_bytes`, `nonce`, `ciphertext` hoặc `sender_signature`.
3. **TV-03 (Replay & Expiration):** Kiểm tra từ chối đúng mã `ACK_REPLAY_REJECTED` (trùng `message_id` / `sender_seq` cũ) và `ACK_EXPIRED` (`expires_at_ms` quá hạn).
4. **TV-04 (Per-File `FEK` & Per-Chunk `CEK_i` Streaming):** Tệp mẫu 3.5 MiB (4 chunks) → xác minh từ chối khi tráo chunk 1↔2, sửa `is_final`, hoặc sai `file_sha256`.
5. **TV-05 (ZSTD Decompression Bomb Guard):** Khung nén cố ý khai báo `plaintext_size` nhỏ hơn thực tế bị từ chối trước khi cấp phát bộ nhớ lớn.
6. **TV-06 (Protobuf Interop Rust ↔ Go):** `RelayFrame` chứa đầy đủ mọi `oneof` được encode bằng Rust `prost` và decode chuẩn xác bằng Go `protobuf` (và ngược lại).
