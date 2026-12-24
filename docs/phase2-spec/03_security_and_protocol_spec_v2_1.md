# PHẦN 3/5 (V2.1): SECURITY & CRYPTOGRAPHY SPECIFICATION VÀ NEW INDEPENDENT PROTOCOL SPECIFICATION

> **Phiên bản tài liệu:** `v2.1` (Hiệu chỉnh có mục tiêu từ `v2.0` theo Phase 2.2 Technical Corrections)  
> **Trạng thái:** Design-Only Clean-Room Specification — **NEEDS INDEPENDENT REVIEW** (Chưa triển khai, chưa kiểm thử, chưa đóng băng công thức mật mã trước khi có đánh giá độc lập).

---

## DELIVERABLE 4: AUTHORITATIVE SECURITY AND CRYPTOGRAPHY SPECIFICATION (V2.1)

### 4.1 Phân cấp Khóa & Ràng buộc `ARK` / `recovery_blob` khi Xoay khóa (Correction #1)
*(Giữ nguyên bảng 10 khóa chuẩn từ v2.0, bổ sung rõ quy tắc giữ `ARK` và cập nhật nguyên tử `recovery_blob`)*:
- **Trong quá trình ghép đôi (Pairing — Mục 4.2):** Khi thiết bị tin cậy $A$ bọc gói khóa cho thiết bị mới $B$ bằng `WrapKey` (từ X25519 3-DH + Transcript `T`), $A$ bọc đồng thời `SEK_e` **và** `ARK` (payload `PairingKeyBundle { key_epoch, sek, ark }`) để mọi thiết bị `ACTIVE` đều có khả năng cập nhật `recovery_blob` khi thực hiện xoay vòng khóa.
- **Định dạng `recovery_blob` (cập nhật bắt buộc ở MỌI lần xoay khóa):**
  ```text
  recovery_aad  = "sync-recovery-v1" (16B ASCII) || user_id (16B) || be32(new_epoch) (4B)
  recovery_blob = nonce (12B CSPRNG) || AES-256-GCM(key = ARK, nonce = nonce, plaintext = SEK_{new_epoch}, aad = recovery_aad)
  ```
- **Giao dịch Nguyên tử phía Server (`POST /api/v1/keys/rotate`):**
  1. Mở PostgreSQL transaction (`BEGIN`) và khóa dòng `users` bằng `SELECT current_key_epoch, rotation_state FROM users WHERE id = $1 FOR UPDATE`.
  2. Xác minh `expected_epoch == current_key_epoch`, `new_epoch == expected_epoch + 1`, danh sách `envelopes[]` phủ đủ 100% thiết bị `ACTIVE`, và `updated_recovery_blob` có mặt & hợp lệ về kích thước + chữ ký Ed25519 của thiết bị xoay khóa.
  3. Ghi nguyên tử: (a) `INSERT INTO device_key_envelopes (...)` cho toàn bộ thiết bị `ACTIVE`, (b) `UPDATE users SET current_key_epoch = new_epoch, recovery_blob = updated_recovery_blob, recovery_blob_epoch = new_epoch, rotation_state = 'CLEAN', updated_at = NOW()`.
  4. `COMMIT`.
- **Xử lý khi bất kỳ bước nào thất bại:** Thực hiện `ROLLBACK` toàn bộ transaction; `current_key_epoch`, `recovery_blob`, `recovery_blob_epoch`, `device_key_envelopes` và `rotation_state` giữ nguyên trạng thái cũ nhất quán. Server trả `409 Conflict` (nếu lệch `expected_epoch`), `400 Bad Request` (nếu thiếu envelope hoặc thiếu `updated_recovery_blob`), hoặc `500` để thiết bị thử lại sạch sẽ mà không bao giờ tạo ra trạng thái `recovery_blob` cũ hơn `current_key_epoch`.

### 4.2 Authenticated Secure Pairing (X25519 3-DH + Transcript Binding + SAS)
*(Giữ nguyên thiết kế 3-DH + Canonical Transcript Hash `T` + HKDF-SHA256 → `SAS` & `WrapKey` + zeroize khóa tạm + phân tích giới hạn Forward Secrecy từ v2.0, cập nhật gói bọc chứa `{key_epoch, sek, ark}` theo Correction #1).*

### 4.3 Tách bạch 5 tầng Device Revocation & `ROTATION_PENDING` State Machine
*(Giữ nguyên thiết kế 5 tầng tách bạch và máy trạng thái `ROTATION_PENDING` từ v2.0; khi commit xoay khóa chuyển về `CLEAN` bắt buộc đi qua giao dịch nguyên tử cập nhật cả `recovery_blob` ở Mục 4.1).*

### 4.4 Dẫn xuất Khóa Bản tin (`MEK`), Nonce & Chữ ký Ed25519 (Correction #2 — **NEEDS INDEPENDENT REVIEW**)

#### 1. Công thức dẫn xuất `MEK` gắn đầy đủ 6 tham số ngữ cảnh
Mọi `EncryptedEnvelope` dẫn xuất khóa mã hóa riêng `MEK` bằng **HKDF-SHA256** (RFC 5869) ràng buộc đủ 6 định danh:
1. `user_id` (16 bytes UUIDv7 — Account identity)
2. `key_epoch` (4 bytes big-endian)
3. `sender_device_id` (16 bytes UUIDv7)
4. `message_id` (16 bytes UUIDv7)
5. `content_type` (4 bytes big-endian)
6. `protocol_version` (4 bytes big-endian)

```text
mek_salt = SHA-256(
    "syncproto-v1-mek-salt" (21B ASCII)
    || user_id (16B)
    || be32(key_epoch) (4B)
    || sender_device_id (16B)
    || message_id (16B)
)
mek_info = "syncproto-v1-mek" (16B ASCII)
           || be32(protocol_version) (4B)
           || be32(content_type) (4B)
MEK      = HKDF-SHA256(salt = mek_salt, ikm = SEK_e, info = mek_info, L = 32)
```
> **[NEEDS INDEPENDENT REVIEW]:** Công thức dẫn xuất `MEK` trên phải được chuyên gia mật mã độc lập rà soát domain separation và entropy binding trước khi đóng băng vào Golden Test Vectors.

#### 2. Tính duy nhất của Nonce & Xử lý Va chạm `message_id` (Sửa lỗi diễn đạt v2.0)
- **Không tuyên bố xác suất va chạm bằng 0 tuyệt đối về mặt toán học:** `message_id` dùng UUIDv7 (chứa 74 bit ngẫu nhiên CSPRNG mỗi mili-giây) kết hợp `nonce` 96-bit ngẫu nhiên CSPRNG khiến xác suất va chạm cặp `(MEK, nonce)` là **không đáng kể về mặt mật mã (cryptographically negligible)** theo giới hạn chuẩn của AES-GCM (NIST SP 800-38D), nhưng **không phải bằng 0 toán học**.
- **Quy tắc xử lý va chạm & ngăn tái sử dụng:**
  - Thiết bị gửi **bắt buộc** sinh `message_id` mới bằng CSPRNG của OS cho mỗi bản tin, không bao giờ tái sử dụng `(sender_device_id, message_id)` hoặc `(sender_device_id, sender_seq)` kể cả khi retry mạng (khi retry gửi cùng 1 bản tin, phải gửi lại **nguyên bản** `EncryptedEnvelope` đã mã hóa trước đó, không mã hóa lại plaintext khác bằng cùng `message_id`).
  - Thiết bị nhận kiểm tra `ReplayWindow` và từ chối mọi bản tin có `message_id` trùng lặp (`ACK_REPLAY_REJECTED` hoặc `ACK_DUPLICATE`).

#### 3. Exact Signature Transcript (Ed25519) & AAD
*(Giữ nguyên từ v2.0)*: Mọi `EncryptedEnvelope` bắt buộc có chữ ký Ed25519 trên `"syncproto-v1-env-sig" || SHA-256(header_bytes) || nonce || SHA-256(ciphertext)`, xác minh **Verify-Before-Decrypt** trên exact raw `header_bytes`, và dùng chính xác `header_bytes` đó làm AAD của `AES-256-GCM`.

### 4.5 Lưu trữ Khóa trên iOS — Phân biệt Keychain vs Secure Enclave (Correction #4 — Hậu MVP, **NEEDS INDEPENDENT REVIEW**)
- **Phân biệt kỹ thuật chính xác:**
  - **Apple Keychain Services:** Kho lưu trữ bí mật cấp hệ điều hành, mã hóa bằng khóa phần cứng/mật mã thiết bị, hỗ trợ lưu mọi dữ liệu bí mật (bao gồm khóa `Ed25519`, `X25519`, `SEK_e`, `DB_KEY`) với thuộc tính `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`.
  - **Apple Secure Enclave (SE):** Bộ đồng xử lý phần cứng chuyên biệt chỉ hỗ trợ trực tiếp thao tác sinh khóa, ký ECDSA và ECDH trên đường cong **NIST P-256** (`kSecAttrKeyTypeECSECPrimeRandom`, 256-bit). **Không tồn tại cơ chế lưu và vận hành trực tiếp khóa Ed25519/X25519 bên trong Secure Enclave.**
- **Đánh giá 3 phương án cho iOS (ngoài phạm vi MVP):**
  1. *Keychain thuần:* Lưu trực tiếp khóa Curve25519 trong Keychain (`ThisDeviceOnly`). Đơn giản, tương thích tốt với `NotificationServiceExtension` và `ShareExtension`, nhưng không có lớp bọc phần cứng SE bổ sung.
  2. *Hardware-Backed Key Wrapping bằng Secure Enclave P-256 (Khuyến nghị đánh giá):* Sinh 1 khóa bọc **NIST P-256** trong Secure Enclave; dùng khóa SE này bọc (ECIES) các khóa `IK_priv` (Ed25519), `KX_priv` (X25519), `SEK_e` và `DB_KEY` lưu trong Keychain. Khóa Curve25519 chỉ được giải bọc vào RAM khi SE cho phép.
  3. *Giữ giao thức liên nền tảng bằng Ed25519/X25519:* Khuyến nghị **giữ nguyên Ed25519/X25519** cho `SyncProto v1` để tránh phức tạp hóa giao thức đa đường cong (dual-curve) trên toàn bộ hệ thống Windows/macOS/Android/Server.

### 4.6 Quick Share Streaming Security & Chunk Idempotency (Correction #9)
*(Giữ nguyên per-file `FEK`, per-chunk `CEK_i`, canonical 45B `chunk_aad`, SHA-256 toàn tệp và MotW/Quarantine từ v2.0; chuẩn hóa quy tắc Retry & Cancel)*:
- **Chunk Retry Idempotency (Nghiêm ngặt):**
  - Retry cùng `(file_id, chunk_index)` kèm **cùng `X-Chunk-SHA256`** → Server trả `200 OK` (idempotent success, tăng `retry_count`, không ghi đè dữ liệu).
  - Retry cùng `(file_id, chunk_index)` nhưng **khác `X-Chunk-SHA256`** → Server **từ chối ngay với `409 Conflict (CHUNK_DIGEST_MISMATCH)`**. **Tuyệt đối không bao giờ âm thầm ghi đè một chunk đã được chấp nhận.**
- **Phân quyền Hủy (Thống nhất 100% giữa REST `DELETE /api/v1/transfers/{id}` và WebSocket `CancelTransferFrame`):**
  - `sender_device_id`: Hủy toàn bộ phiên truyền (`status = 'CANCELLED'`), phát thông báo tới mọi recipient và kích hoạt xóa ngay toàn bộ chunk blobs.
  - Recipient hợp lệ (có trong `ephemeral_transfer_recipients`): Chỉ được đánh dấu trạng thái của chính mình là `DECLINED`. Phiên truyền chỉ chuyển sang `CANCELLED` và xóa blob khi **100% recipients** đều đã ở trạng thái `DECLINED` hoặc `COMPLETED`.

---

## DELIVERABLE 5: NEW INDEPENDENT PROTOCOL SPECIFICATION (`SyncProto v1` — V2.1)

### 5.1 Strict Canonical Protobuf Wire-Format Validation (Correction #3)
Để loại bỏ mọi sai khác parser giữa Rust (`prost`) và Go (`google.golang.org/protobuf`) cũng như tấn công parser differential trên `header_bytes`:
- Cả Rust Client và Go Server **bắt buộc** chạy một bộ **Strict Wire-Format Pre-Validator** trực tiếp trên mảng byte nhận được **trước** khi decode thành struct, cưỡng chế đồng thời 7 quy tắc sau:
  1. **Cấm Duplicate Singular Fields:** Xuất hiện cùng một field tag (không phải `repeated`) quá 1 lần → **TỪ CHỐI** (cấm hành vi "last-one-wins" mặc định của Protobuf).
  2. **Cấm Duplicate `oneof` Values:** Xuất hiện nhiều hơn 1 nhánh trong cùng 1 `oneof` (như `RelayFrame.payload`) → **TỪ CHỐI**.
  3. **Cấm Unknown Fields:** Bất kỳ field tag nào không nằm trong danh sách allowlist của `protocol_version = 1` → **TỪ CHỐI**.
  4. **Cấm Non-Minimal Varints:** Mọi varint có byte cao thừa (overlong encoding, ví dụ `0x81 0x00` thay cho `0x01`) hoặc vượt quá 10 bytes → **TỪ CHỐI**.
  5. **Kiểm tra UUID nghiêm ngặt:** Trường `bytes` UUID (`message_id`) bắt buộc dài đúng 16 bytes với version/variant bits hợp lệ (UUIDv7); trường `string` UUID (`device_id`, `transfer_id`, `file_id`) bắt buộc đúng 36 ký tự thường có dấu gạch ngang chuẩn RFC 9562.
  6. **Kiểm tra Chuỗi UTF-8:** Mọi trường `string` phải là UTF-8 hợp lệ, không chứa byte `NUL` (`0x00`).
  7. **Cấm Wire Type Sai / Truncated / Trailing Bytes:** Mọi tag không khớp wire type khai báo, chiều dài length-delimited vượt biên buffer, hoặc có byte thừa sau kết thúc message → **TỪ CHỐI**.
- **Exact Signed Bytes:** Sau khi pass Pre-Validator, tiếp tục dùng chính xác mảng `header_bytes` gốc đã nhận (không re-serialize) để xác minh `Ed25519` và làm AAD cho `AES-256-GCM`.

### 5.2 Cập nhật Protobuf Schema (4-State Presence — Correction #8)
Cập nhật enum `DevicePresenceState` trong `proto/syncproto/v1/common.proto` (toàn bộ các message khác từ v2.0 được giữ nguyên đầy đủ):

```protobuf
enum DevicePresenceState {
  PRESENCE_UNKNOWN = 0;           // Chưa từng kết nối hoặc trạng thái chưa xác minh
  PRESENCE_SOCKET_CONNECTED = 1;  // Đang mở WebSocket xác thực (Desktop / Android foreground)
  PRESENCE_PUSH_REACHABLE = 2;    // Không mở WS nhưng có push_token hợp lệ (trạng thái nền Android/iOS)
  PRESENCE_LAST_SEEN = 3;         // Ngoại tuyến, chỉ biết thời gian hoạt động gần nhất (last_active_at)
}
```

### 5.3 Bảng Phân quyền Khung Điều khiển WebSocket (Directional Control-Frame Authorization — Correction #7)

| Loại `RelayFrame.payload` | Chiều hợp lệ | Quy tắc Xác thực & Ủy quyền bắt buộc trên Server | Hành động khi vi phạm |
|---|---|---|---|
| `ClientHello` | `Client → Server` (chỉ 1 lần đầu phiên) | `client_hello.device_id == session.dev` (từ JWT claim). | Đóng WS (`4001`) |
| `ServerHello` | `Server → Client` ONLY | Client gửi khung này bị coi là giả mạo khung server. | Từ chối & đóng WS (`4008`) |
| `PingFrame` | `Client → Server` | Áp dụng rate limit keepalive. | Bỏ qua / đóng WS (`4008`) |
| `PongFrame` | `Server → Client` ONLY | Client không được gửi `PongFrame` (hoặc nếu server gửi ping, chỉ chấp nhận khi khớp `ping_id`). | Từ chối khung |
| `PresenceUpdate` | `Server → Client` ONLY | Client **tuyệt đối không** được tự phát `PresenceUpdate` giả mạo trạng thái thiết bị khác. | Từ chối & đóng WS (`4008`) |
| `KeyRotationNotice` | `Server → Client` ONLY | Chỉ Server phát sau khi commit transaction `/api/v1/keys/rotate`. | Từ chối & đóng WS (`4008`) |
| `EncryptedEnvelope` | `Client ↔ Server` | `header.sender_device_id == session.dev`; `rotation_state != 'ROTATION_PENDING'` (hoặc trả `ACK_KEY_ROTATION_REQUIRED`); mọi `target_device_ids` thuộc `session.sub`. | Trả `AckFrame` lỗi tương ứng |
| `AckFrame` | `Client ↔ Server` | Client chỉ gửi ACK cho `message_id` được gửi tới chính `session.dev`. | Bỏ qua / log cảnh báo |
| `CancelTransferFrame` | `Client ↔ Server` | `actor_device_id == session.dev`. Kiểm tra DB: chỉ `sender_device_id` được hủy toàn phiên; recipient chỉ được `DECLINED` trong phạm vi quyền (khớp 100% REST). | Trả lỗi phân quyền & không broadcast |
| `TransferStatusFrame` | `Client ↔ Server` | `device_id == session.dev` và `session.dev` là sender hoặc recipient hợp lệ của `transfer_id`. | Từ chối khung |

### 5.4 Bộ Golden & Negative Test Vectors (Mở rộng thành `TV-01` → `TV-12`)
*(Giữ nguyên `TV-01` → `TV-06` từ v2.0, cập nhật `TV-02` theo công thức `MEK` 6 tham số mới, và bổ sung 6 Negative Vectors cho Strict Protobuf Parsing — Correction #3)*:
- **TV-07 (Duplicate Singular Field):** `EnvelopeHeader` chứa 2 trường `sender_seq` → cả Rust và Go phải **TỪ CHỐI**.
- **TV-08 (Duplicate `oneof`):** `RelayFrame` chứa đồng thời `ping` và `envelope` → **TỪ CHỐI**.
- **TV-09 (Unknown Field Tag):** `EnvelopeHeader` chứa tag `99` không khai báo → **TỪ CHỐI**.
- **TV-10 (Non-Minimal Varint):** Trường `protocol_version` mã hóa overlong `0x81 0x00` → **TỪ CHỐI**.
- **TV-11 (Invalid UUID Encoding):** `message_id` dài 15 bytes hoặc `sender_device_id` chữ hoa / sai định dạng → **TỪ CHỐI**.
- **TV-12 (Malformed UTF-8 / Trailing Bytes):** Chuỗi `sanitized_name` chứa byte UTF-8 không hợp lệ hoặc khung có byte rác ở cuối → **TỪ CHỐI**.
