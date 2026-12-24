# PHẦN 4/5 (V2.1): DATABASE SCHEMA & API SPECIFICATION

> **Phiên bản tài liệu:** `v2.1` (Hiệu chỉnh có mục tiêu từ `v2.0` theo Phase 2.2 Technical Corrections)  
> **Trạng thái:** Design-Only Clean-Room Specification (Chưa triển khai, chưa kiểm thử thực tế)

---

## DELIVERABLE 6: DATABASE SCHEMA (V2.1)

### 6.1 Server Database Schema (PostgreSQL 16+ Only — Cập nhật `recovery_blob_epoch`)
*(Giữ nguyên toàn bộ 10 bảng PostgreSQL 16+ từ v2.0, bổ sung cột `recovery_blob_epoch` vào bảng `users` để kiểm soát đồng bộ nguyên tử với `current_key_epoch` — Correction #1)*:

```sql
-- Cập nhật bảng users (thêm recovery_blob_epoch và ràng buộc nhất quán)
CREATE TABLE users (
    id                  UUID PRIMARY KEY,                     -- UUIDv7
    email               VARCHAR(320) NOT NULL UNIQUE,
    password_hash       TEXT NOT NULL,                        -- Argon2id PHC string
    status              VARCHAR(32) NOT NULL DEFAULT 'ACTIVE'
                        CHECK (status IN ('ACTIVE', 'SUSPENDED', 'DELETED')),
    current_key_epoch   INTEGER NOT NULL DEFAULT 1 CHECK (current_key_epoch >= 1),
    recovery_blob_epoch INTEGER NOT NULL DEFAULT 1
                        CHECK (recovery_blob_epoch = current_key_epoch), -- Cưỡng chế đồng bộ epoch ở tầng DB!
    rotation_state      VARCHAR(32) NOT NULL DEFAULT 'CLEAN'
                        CHECK (rotation_state IN ('CLEAN', 'ROTATION_PENDING')),
    recovery_blob       BYTEA NOT NULL,                       -- Opaque ciphertext (SEK_e bọc bằng ARK)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```
*(Các bảng `devices`, `device_sessions`, `pairing_requests`, `device_key_envelopes`, `ephemeral_transfers`, `ephemeral_transfer_recipients`, `ephemeral_transfer_files`, `ephemeral_transfer_chunks`, `pending_envelopes` giữ nguyên như v2.0).*

### 6.2 Client Local-First Database Schema (SQLCipher 4 + Bắt buộc `PRAGMA foreign_keys = ON` + Triggers Đổi tên Tag + Offline Outbox — Corrections #6 & #8)

```sql
-- BẮT BUỘC thực thi trên MỌI kết nối mở SQLite/SQLCipher ngay sau PRAGMA key:
PRAGMA foreign_keys = ON;
-- Ứng dụng PHẢI kiểm tra kết quả SELECT PRAGMA foreign_keys == 1; nếu != 1 thì fail-closed.
```

*(Giữ nguyên các bảng `categories`, `tags`, `clipboard_items`, `item_tags`, `clipboard_items_fts`, `peer_replay_state`, `local_settings` và các triggers `trg_items_ai/ad/au`, `trg_item_tags_ai/ad` từ v2.0; bổ sung trigger đổi tên tag và bảng `offline_outbox`)*:

```sql
-- Trigger bổ sung (Correction #6): Cập nhật tags_text (và tự động cascade sang FTS5) khi đổi tên tag
CREATE TRIGGER trg_tags_au AFTER UPDATE OF name ON tags BEGIN
    UPDATE clipboard_items
    SET tags_text = COALESCE((
        SELECT group_concat(t.name, ' ')
        FROM item_tags it JOIN tags t ON t.id = it.tag_id
        WHERE it.item_id = clipboard_items.id
    ), '')
    WHERE id IN (SELECT item_id FROM item_tags WHERE tag_id = new.id);
END;

-- Ghi chú về xóa tag (DELETE FROM tags):
-- Khi PRAGMA foreign_keys = ON, DELETE FROM tags kích hoạt ON DELETE CASCADE trên item_tags,
-- từ đó tự động kích hoạt trg_item_tags_ad -> cập nhật clipboard_items.tags_text -> kích hoạt trg_items_au cập nhật FTS5.

-- Bảng Offline Outbox cho Desktop (Correction #8)
CREATE TABLE offline_outbox (
    id                  TEXT PRIMARY KEY,                     -- message_id (UUIDv7)
    sender_seq          INTEGER NOT NULL UNIQUE,              -- Thứ tự gửi FIFO đơn điệu
    envelope_bytes      BLOB NOT NULL,                        -- Serialized EncryptedEnvelope đã mã hóa & ký sẵn
    byte_size           INTEGER NOT NULL,
    created_at_ms       INTEGER NOT NULL,
    expires_at_ms       INTEGER NOT NULL,                     -- Mặc định created_at_ms + 15 phút
    retry_count         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_outbox_seq ON offline_outbox(sender_seq ASC);
CREATE INDEX idx_outbox_expires ON offline_outbox(expires_at_ms ASC);
```

#### Bộ Test Case bắt buộc cho FTS5 & Foreign Keys (Correction #6)
1. **TC-DB-01 (FK Enforcement):** Mở kết nối mới → xác minh `PRAGMA foreign_keys` trả về `1`; chèn `item_tags` với `tag_id` không tồn tại phải báo lỗi FK constraint.
2. **TC-DB-02 (INSERT/UPDATE/DELETE):** Chèn 1 mục có text + `file_names` → tìm FTS5 khớp cả text lẫn filename; cập nhật `text_content` → từ cũ không còn khớp, từ mới khớp; xóa mục → FTS5 trả 0 kết quả.
3. **TC-DB-03 (Tag Rename):** Gắn tag `"urgent"` cho 3 mục → đổi tên tag thành `"priority"` → tìm FTS5 `"urgent"` trả 0 kết quả, tìm `"priority"` trả đủ 3 mục.
4. **TC-DB-04 (Tag Deletion):** Xóa tag `"priority"` khỏi bảng `tags` → xác minh `item_tags` tự xóa qua CASCADE và tìm FTS5 `"priority"` trả 0 kết quả.
5. **TC-DB-05 (Bulk Delete):** Xóa hàng loạt 500 mục trong 1 transaction → xác minh `item_tags` không còn rác và truy vấn FTS5 trên nội dung/tag của 500 mục đó trả 0 kết quả.

---

## DELIVERABLE 7: API SPECIFICATION (V2.1 — CẬP NHẬT CÁC ENDPOINT BỊ ẢNH HƯỞNG)

*(Giữ nguyên toàn bộ Ma trận Ủy quyền `/api/v1/*` từ v2.0; áp dụng 4 hiệu chỉnh chính xác sau)*:

1. **`POST /api/v1/keys/rotate` (Correction #1 — Atomic Recovery Update):**
   - **Request bổ sung bắt buộc:** `updated_recovery_blob` (Base64) và `recovery_blob_sig` (Ed25519 signature bởi thiết bị xoay khóa trên `"sync-recovery-sig-v1" || user_id || be32(new_epoch) || SHA-256(updated_recovery_blob)`).
   - **Hành vi Server:** Thực thi trọn vẹn trong 1 PostgreSQL transaction (`SELECT ... FOR UPDATE` trên `users`). Nếu thiếu `updated_recovery_blob`, sai chữ ký, thiếu envelope của bất kỳ thiết bị `ACTIVE` nào, hoặc `expected_epoch != current_key_epoch` → `ROLLBACK` toàn bộ và trả `400` / `409 Conflict`.
2. **`GET /api/v1/devices` (Correction #8 — 4-State Presence):**
   - Thay trường boolean `is_online` bằng 2 trường tường minh:
     - `presence_state`: `"SOCKET_CONNECTED" | "PUSH_REACHABLE" | "LAST_SEEN" | "UNKNOWN"`
     - `last_active_at`: ISO-8601 UTC timestamp (hoặc `null` nếu `UNKNOWN`).
3. **`PUT /api/v1/transfers/{id}/files/{file_id}/chunks/{idx}` (Correction #9 — Strict Chunk Idempotency):**
   - Kiểm tra xem `(file_id, idx)` đã tồn tại trong `ephemeral_transfer_chunks` hay chưa:
     - *Chưa tồn tại:* Ghi blob vào storage, xác minh SHA-256 khớp header `X-Chunk-SHA256`, chèn bản ghi DB → trả `201 Created`.
     - *Đã tồn tại & `cipher_sha256 == X-Chunk-SHA256`:* Tăng `retry_count`, **không ghi đè blob**, trả `200 OK` (`idempotent: true`).
     - *Đã tồn tại & `cipher_sha256 != X-Chunk-SHA256`:* **Từ chối ngay với `409 Conflict` (`code: "CHUNK_DIGEST_MISMATCH"`)**, không ghi đè blob cũ.
4. **`DELETE /api/v1/transfers/{id}` (Correction #9 — Nhất quán với WebSocket `CancelTransferFrame`):**
   - Nếu `dev == transfer.sender_device_id`: Đặt `ephemeral_transfers.status = 'CANCELLED'`, `cancelled_by_device_id = dev`, gửi `CancelTransferFrame` tới mọi recipient và xóa ngay toàn bộ chunks.
   - Nếu `dev` là một trong các `ephemeral_transfer_recipients`: Đặt `ephemeral_transfer_recipients.status = 'DECLINED'`. Nếu không còn recipient nào ở trạng thái `PENDING` hoặc `DOWNLOADING`, chuyển `ephemeral_transfers.status = 'CANCELLED'` và xóa ngay toàn bộ chunks.
   - Mọi thiết bị khác: Trả `403 Forbidden`.
