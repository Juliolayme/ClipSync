# PHẦN 4/6 (V2.2 — STANDALONE): DATABASE SCHEMA & API SPECIFICATION

> **Phiên bản tài liệu:** `v2.2` (Bản hợp nhất hoàn chỉnh, độc lập — Standalone Engineering Handoff Package)  
> **Trạng thái:** Design-Only Clean-Room Specification (Chưa triển khai, chưa kiểm thử thực tế)  
> **Quy chuẩn nhất quán:** Toàn bộ tên bảng, cột, enum, đường dẫn `/api/v1/*`, mã lỗi HTTP và mã lỗi nghiệp vụ khớp 100% với `01`, `02`, `03` và `05` v2.2.

---

## 1. SERVER DATABASE SCHEMA (POSTGRESQL 16+ ONLY CHO MVP)

```sql
-- 1. Tài khoản người dùng, key epoch & đồng bộ recovery_blob_epoch
CREATE TABLE users (
    id                  UUID PRIMARY KEY,                     -- UUIDv7
    email               VARCHAR(320) NOT NULL UNIQUE,
    password_hash       TEXT NOT NULL,                        -- Argon2id PHC string
    status              VARCHAR(32) NOT NULL DEFAULT 'ACTIVE'
                        CHECK (status IN ('ACTIVE', 'SUSPENDED', 'DELETED')),
    current_key_epoch   INTEGER NOT NULL DEFAULT 1 CHECK (current_key_epoch >= 1),
    recovery_blob_epoch INTEGER NOT NULL DEFAULT 1
                        CHECK (recovery_blob_epoch = current_key_epoch),
    rotation_state      VARCHAR(32) NOT NULL DEFAULT 'CLEAN'
                        CHECK (rotation_state IN ('CLEAN', 'ROTATION_PENDING')),
    recovery_blob       BYTEA NOT NULL,                       -- Opaque ciphertext (SEK_e bọc bằng ARK)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Thiết bị bền vững, khóa công khai & trạng thái thông báo / push (GAP 01 & GAP 06)
CREATE TABLE devices (
    id                            UUID PRIMARY KEY,           -- UUIDv7 do thiết bị sinh
    user_id                       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    display_name                  VARCHAR(120) NOT NULL,
    platform                      VARCHAR(32) NOT NULL
                                  CHECK (platform IN ('WINDOWS', 'MACOS', 'ANDROID', 'IOS')),
    app_version                   VARCHAR(32) NOT NULL,
    identity_pub_key              BYTEA NOT NULL CHECK (octet_length(identity_pub_key) = 32),
    key_exchange_pub              BYTEA NOT NULL CHECK (octet_length(key_exchange_pub) = 32),
    status                        VARCHAR(32) NOT NULL DEFAULT 'PENDING'
                                  CHECK (status IN ('PENDING', 'ACTIVE', 'REVOKED')),
    push_token                    TEXT,                       -- FCM / APNs token
    push_token_status             VARCHAR(32) NOT NULL DEFAULT 'NONE'
                                  CHECK (push_token_status IN ('NONE', 'REGISTERED', 'INVALIDATED')),
    notification_permission_state VARCHAR(32) NOT NULL DEFAULT 'UNKNOWN'
                                  CHECK (notification_permission_state IN
                                         ('UNKNOWN', 'GRANTED', 'DENIED', 'DISABLED_IN_SETTINGS')),
    last_push_attempt_at          TIMESTAMPTZ,
    last_push_confirmed_at        TIMESTAMPTZ,
    last_active_at                TIMESTAMPTZ,
    revoked_at                    TIMESTAMPTZ,
    created_at                    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_devices_user_status ON devices(user_id, status);

-- 3. Phiên đăng nhập & Opaque Refresh Token Rotation (GAP 08)
CREATE TABLE device_sessions (
    id                  UUID PRIMARY KEY,
    device_id           UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_family_id     UUID NOT NULL,
    refresh_token_hash  BYTEA NOT NULL UNIQUE CHECK (octet_length(refresh_token_hash) = 32),
    replaced_by         UUID REFERENCES device_sessions(id),
    expires_at          TIMESTAMPTZ NOT NULL,
    revoked_at          TIMESTAMPTZ,
    last_ip             INET,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_sessions_device ON device_sessions(device_id);
CREATE INDEX idx_sessions_family ON device_sessions(token_family_id);

-- 4. Phiên ghép đôi Authenticated X25519 3-DH + SAS (TTL 120s, dùng 1 lần)
CREATE TABLE pairing_requests (
    id                      UUID PRIMARY KEY,
    user_id                 UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    approving_device_id     UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    requesting_device_id    UUID REFERENCES devices(id) ON DELETE CASCADE,
    pairing_code_hash       BYTEA NOT NULL UNIQUE CHECK (octet_length(pairing_code_hash) = 32),
    eph_pub_approver        BYTEA NOT NULL CHECK (octet_length(eph_pub_approver) = 32),
    eph_pub_approver_sig    BYTEA NOT NULL CHECK (octet_length(eph_pub_approver_sig) = 64),
    eph_pub_requester       BYTEA CHECK (eph_pub_requester IS NULL OR octet_length(eph_pub_requester) = 32),
    eph_pub_requester_sig   BYTEA CHECK (eph_pub_requester_sig IS NULL OR octet_length(eph_pub_requester_sig) = 64),
    status                  VARCHAR(32) NOT NULL DEFAULT 'WAITING'
                            CHECK (status IN ('WAITING', 'CLAIMED', 'APPROVED', 'REJECTED', 'EXPIRED')),
    expires_at              TIMESTAMPTZ NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_pairing_expires ON pairing_requests(expires_at);

-- 5. Gói khóa Sync Epoch Key bọc riêng cho từng thiết bị
CREATE TABLE device_key_envelopes (
    id                  UUID PRIMARY KEY,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_device_id    UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    sender_device_id    UUID NOT NULL REFERENCES devices(id),
    key_epoch           INTEGER NOT NULL CHECK (key_epoch >= 1),
    ephemeral_pub_key   BYTEA NOT NULL CHECK (octet_length(ephemeral_pub_key) = 32),
    wrapped_key_nonce   BYTEA NOT NULL CHECK (octet_length(wrapped_key_nonce) = 12),
    wrapped_key_cipher  BYTEA NOT NULL,
    sender_signature    BYTEA NOT NULL CHECK (octet_length(sender_signature) = 64),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (target_device_id, key_epoch)
);

-- 6. Phiên Quick Share Streaming (GAP 03: 10 trạng thái Transfer + tách biệt Storage Status)
CREATE TABLE ephemeral_transfers (
    id                      UUID PRIMARY KEY,                 -- transfer_id (UUIDv7)
    user_id                 UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sender_device_id        UUID NOT NULL REFERENCES devices(id),
    total_bytes             BIGINT NOT NULL CHECK (total_bytes > 0),
    total_files             INTEGER NOT NULL CHECK (total_files >= 1),
    status                  VARCHAR(32) NOT NULL DEFAULT 'UPLOADING'
                            CHECK (status IN (
                                'PENDING', 'UPLOADING', 'READY', 'DOWNLOADING',
                                'COMPLETED', 'COMPLETED_WITH_DECLINES',
                                'DECLINED', 'CANCELLED', 'EXPIRED', 'FAILED'
                            )),
    storage_status          VARCHAR(32) NOT NULL DEFAULT 'ACTIVE'
                            CHECK (storage_status IN ('ACTIVE', 'PENDING_CLEANUP', 'PURGED')),
    cancelled_by_device_id  UUID REFERENCES devices(id),
    expires_at              TIMESTAMPTZ NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_transfers_expires ON ephemeral_transfers(expires_at);
CREATE INDEX idx_transfers_storage ON ephemeral_transfers(storage_status) WHERE storage_status = 'PENDING_CLEANUP';

-- 7. Trạng thái riêng của từng thiết bị nhận Quick Share
CREATE TABLE ephemeral_transfer_recipients (
    transfer_id         UUID NOT NULL REFERENCES ephemeral_transfers(id) ON DELETE CASCADE,
    recipient_device_id UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    status              VARCHAR(32) NOT NULL DEFAULT 'PENDING'
                        CHECK (status IN ('PENDING', 'DOWNLOADING', 'COMPLETED', 'DECLINED', 'FAILED', 'EXPIRED', 'CANCELLED')),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (transfer_id, recipient_device_id)
);

-- 8. Danh sách tệp trong phiên Quick Share (Không lưu tên tệp thuần trên server)
CREATE TABLE ephemeral_transfer_files (
    file_id             UUID PRIMARY KEY,
    transfer_id         UUID NOT NULL REFERENCES ephemeral_transfers(id) ON DELETE CASCADE,
    declared_bytes      BIGINT NOT NULL CHECK (declared_bytes > 0),
    total_chunks        INTEGER NOT NULL CHECK (total_chunks >= 1),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 9. Trạng thái từng Chunk mã hóa bất biến (GAP 04: UNIQUE PK (file_id, chunk_index))
CREATE TABLE ephemeral_transfer_chunks (
    file_id             UUID NOT NULL REFERENCES ephemeral_transfer_files(file_id) ON DELETE CASCADE,
    chunk_index         INTEGER NOT NULL CHECK (chunk_index >= 0),
    cipher_size_bytes   INTEGER NOT NULL CHECK (cipher_size_bytes > 0),
    cipher_sha256       BYTEA NOT NULL CHECK (octet_length(cipher_sha256) = 32),
    storage_object_key  TEXT NOT NULL UNIQUE,                 -- Khóa bất biến staging/<transfer>/<file>/<idx>/<uuid>
    retry_count         INTEGER NOT NULL DEFAULT 0,
    uploaded_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (file_id, chunk_index)
);

-- 10. Hàng đợi bản tin mã hóa chờ cho thiết bị Mobile (Pending-Receive & Notification Fallback)
CREATE TABLE pending_envelopes (
    message_id          UUID PRIMARY KEY,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_device_id    UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    key_epoch           INTEGER NOT NULL,
    byte_size           INTEGER NOT NULL CHECK (byte_size > 0),
    envelope_bytes      BYTEA NOT NULL,
    expires_at          TIMESTAMPTZ NOT NULL,                 -- Mặc định 24h (cấu hình theo BLK-05)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_pending_target_exp ON pending_envelopes(target_device_id, expires_at);
```

---

## 2. CLIENT LOCAL-FIRST DATABASE SCHEMA (SQLITE + SQLCIPHER 4 + FTS5 + HLC OUTBOX)

```sql
-- BẮT BUỘC thực thi ngay khi mở MỌI kết nối SQLCipher (có runtime assertion SELECT PRAGMA foreign_keys == 1):
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE categories (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE,
    color_hex           TEXT,
    created_at_ms       INTEGER NOT NULL
);

CREATE TABLE tags (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE
);

CREATE TABLE clipboard_items (
    rowid               INTEGER PRIMARY KEY AUTOINCREMENT,
    id                  TEXT NOT NULL UNIQUE,                 -- UUIDv7
    content_type        TEXT NOT NULL CHECK (content_type IN ('TEXT', 'IMAGE', 'FILE_REF')),
    content_hash        BLOB NOT NULL,                        -- 32 bytes BLAKE3 digest
    text_content        TEXT NOT NULL DEFAULT '',
    file_names          TEXT NOT NULL DEFAULT '',             -- Tên tệp nối cách nhau bởi khoảng trắng
    tags_text           TEXT NOT NULL DEFAULT '',             -- Denormalized, cập nhật tự động qua triggers
    preview_text        TEXT NOT NULL DEFAULT '',
    blob_rel_path       TEXT,
    mime_type           TEXT,
    byte_size           INTEGER NOT NULL,
    source_device_id    TEXT NOT NULL,
    source_app_name     TEXT,
    hlc_physical_ms     INTEGER NOT NULL,                     -- HLC cho conflict ordering nhất quán
    hlc_logical_counter INTEGER NOT NULL DEFAULT 0,
    is_pending          INTEGER NOT NULL DEFAULT 0,           -- 1 = Android Pending Inbox
    is_pinned           INTEGER NOT NULL DEFAULT 0,
    is_favorite         INTEGER NOT NULL DEFAULT 0,
    category_id         TEXT REFERENCES categories(id) ON DELETE SET NULL,
    created_at_ms       INTEGER NOT NULL,
    last_used_at_ms     INTEGER NOT NULL,
    expires_at_ms       INTEGER
);
CREATE UNIQUE INDEX idx_items_hash ON clipboard_items(content_hash);
CREATE INDEX idx_items_pinned_used ON clipboard_items(is_pinned DESC, last_used_at_ms DESC);
CREATE INDEX idx_items_pending ON clipboard_items(is_pending, created_at_ms DESC) WHERE is_pending = 1;
CREATE INDEX idx_items_expires ON clipboard_items(expires_at_ms) WHERE is_pinned = 0 AND expires_at_ms IS NOT NULL;

CREATE TABLE item_tags (
    item_id             TEXT NOT NULL REFERENCES clipboard_items(id) ON DELETE CASCADE,
    tag_id              TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

CREATE VIRTUAL TABLE clipboard_items_fts USING fts5(
    text_content,
    file_names,
    tags_text,
    content='clipboard_items',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

-- Triggers FTS5 (INSERT / UPDATE / DELETE trên clipboard_items)
CREATE TRIGGER trg_items_ai AFTER INSERT ON clipboard_items BEGIN
    INSERT INTO clipboard_items_fts(rowid, text_content, file_names, tags_text)
    VALUES (new.rowid, new.text_content, new.file_names, new.tags_text);
END;

CREATE TRIGGER trg_items_ad AFTER DELETE ON clipboard_items BEGIN
    INSERT INTO clipboard_items_fts(clipboard_items_fts, rowid, text_content, file_names, tags_text)
    VALUES ('delete', old.rowid, old.text_content, old.file_names, old.tags_text);
END;

CREATE TRIGGER trg_items_au AFTER UPDATE OF text_content, file_names, tags_text ON clipboard_items BEGIN
    INSERT INTO clipboard_items_fts(clipboard_items_fts, rowid, text_content, file_names, tags_text)
    VALUES ('delete', old.rowid, old.text_content, old.file_names, old.tags_text);
    INSERT INTO clipboard_items_fts(rowid, text_content, file_names, tags_text)
    VALUES (new.rowid, new.text_content, new.file_names, new.tags_text);
END;

-- Triggers đồng bộ tags_text (thêm tag, xóa tag, đổi tên tag)
CREATE TRIGGER trg_item_tags_ai AFTER INSERT ON item_tags BEGIN
    UPDATE clipboard_items SET tags_text = COALESCE((
        SELECT group_concat(t.name, ' ') FROM item_tags it JOIN tags t ON t.id = it.tag_id WHERE it.item_id = new.item_id
    ), '') WHERE id = new.item_id;
END;

CREATE TRIGGER trg_item_tags_ad AFTER DELETE ON item_tags BEGIN
    UPDATE clipboard_items SET tags_text = COALESCE((
        SELECT group_concat(t.name, ' ') FROM item_tags it JOIN tags t ON t.id = it.tag_id WHERE it.item_id = old.item_id
    ), '') WHERE id = old.item_id;
END;

CREATE TRIGGER trg_tags_au AFTER UPDATE OF name ON tags BEGIN
    UPDATE clipboard_items SET tags_text = COALESCE((
        SELECT group_concat(t.name, ' ') FROM item_tags it JOIN tags t ON t.id = it.tag_id WHERE it.item_id = clipboard_items.id
    ), '') WHERE id IN (SELECT item_id FROM item_tags WHERE tag_id = new.id);
END;

-- Trạng thái chống Replay theo từng thiết bị gửi
CREATE TABLE peer_replay_state (
    sender_device_id    TEXT PRIMARY KEY,
    highest_seq         INTEGER NOT NULL DEFAULT 0,
    seen_window_bitmap  BLOB NOT NULL,
    updated_at_ms       INTEGER NOT NULL
);

-- Hàng đợi Offline Outbox cho Desktop (GAP 05: max 20 mục / 10 MiB / TTL 15 phút)
CREATE TABLE offline_outbox (
    id                  TEXT PRIMARY KEY,                     -- message_id (UUIDv7)
    sender_seq          INTEGER NOT NULL UNIQUE,
    hlc_physical_ms     INTEGER NOT NULL,
    hlc_logical_counter INTEGER NOT NULL,
    envelope_bytes      BLOB NOT NULL,                        -- Serialized EncryptedEnvelope đã ký sẵn
    byte_size           INTEGER NOT NULL CHECK (byte_size > 0 AND byte_size <= 10485760),
    created_at_ms       INTEGER NOT NULL,
    expires_at_ms       INTEGER NOT NULL,
    retry_count         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_outbox_seq ON offline_outbox(sender_seq ASC);
CREATE INDEX idx_outbox_expires ON offline_outbox(expires_at_ms ASC);

CREATE TABLE local_settings (
    key                 TEXT PRIMARY KEY,
    value_json          TEXT NOT NULL,
    updated_at_ms       INTEGER NOT NULL
);
```

---

## 3. API SPECIFICATION, AUTHORIZATION MATRIX & STANDARD ERROR CODES

### 3.1 Quy ước Chung & Chuẩn Mã lỗi
- **Base REST URL:** `https://<host>/api/v1` (TLS 1.3 bắt buộc trên production).
- **WebSocket Relay URL:** `wss://<host>/api/v1/relay/ws` (Xác thực qua `Authorization: Bearer <jwt_eddsa>`).
- **Standard Error Envelope:** `{ "error": { "code": "<ERROR_CODE>", "message": "...", "request_id": "<uuidv7>" } }`
- **Standard Error Codes:** `UNAUTHORIZED` (401), `TOKEN_EXPIRED` (401), `TOKEN_REUSE_DETECTED` (401), `DEVICE_REVOKED` (403), `FORBIDDEN` (403), `NOT_FOUND` (404), `KEY_ROTATION_IN_PROGRESS` (409), `EPOCH_CONFLICT` (409), `CHUNK_DIGEST_MISMATCH` (409), `TRANSFER_NOT_WRITABLE` (409), `DIGEST_HEADER_MISMATCH` (400), `PAYLOAD_TOO_LARGE` (413), `RATE_LIMIT_EXCEEDED` (429).

### 3.2 Toàn bộ Endpoints & Ma trận Ủy quyền (Explicit Authorization Matrix)

| Method & Path | Token & Trạng thái Device | Quy tắc Ủy quyền (Authorization) & Transaction | Chức năng & Phản hồi chính |
|---|---|---|---|
| `POST /api/v1/auth/register` | Public (Rate-limited) | Email duy nhất; mật khẩu đạt chuẩn; kèm `recovery_blob`. | Tạo `users` (`epoch=1`, `recovery_blob_epoch=1`), kích hoạt thiết bị đầu (`ACTIVE`), trả JWT EdDSA + Opaque Refresh Token (`201`). |
| `POST /api/v1/auth/login` | Public (Rate-limited) | Xác minh Argon2id; từ chối `403 DEVICE_REVOKED` nếu thiết bị bị thu hồi. | Cấp JWT (`dst="ACTIVE"` hoặc `"PENDING"` cho thiết bị mới) + Refresh Token (`200`). |
| `POST /api/v1/auth/refresh` | Opaque Refresh Token | `device.status != 'REVOKED'`; phát hiện reuse → hủy cả `token_family_id` (`401 TOKEN_REUSE_DETECTED`). | Xoay vòng Refresh Token & cấp JWT EdDSA mới (`200`). |
| `POST /api/v1/auth/logout` | Bearer (`ACTIVE`/`PENDING`) | Chỉ đăng xuất chính `dev`. | Thu hồi `device_sessions` hiện tại & đóng WS (`204`). |
| `PUT /api/v1/auth/password` | Bearer (`ACTIVE`) | Bắt buộc xác minh `current_password`. | Cập nhật Argon2id hash; tùy chọn thu hồi phiên thiết bị khác (`200`). |
| `POST /api/v1/pairing/initiate` | Bearer (`ACTIVE`) | Lock `users`: chỉ cho phép khi `rotation_state == 'CLEAN'`. | Tạo `pairing_requests` (TTL 120s), trả `pairing_id` & `pairing_code` (`201`). |
| `POST /api/v1/pairing/claim` | Bearer (`PENDING`) | `pairing_code_hash` khớp, `user_id == sub`, `status == 'WAITING'`, chưa hết hạn. | Ghi `IK_pub`, `KX_pub`, `eph_pub_requester` + chữ ký (`200`). |
| `POST /api/v1/pairing/{id}/approve` | Bearer (`ACTIVE`) | Lock `users → devices → pairing_requests`; kiểm tra `approving_device_id == dev`, `rotation_state == 'CLEAN'`, `envelope.key_epoch == current_key_epoch` (sai trả `409 KEY_ROTATION_IN_PROGRESS`). | Lưu `device_key_envelopes`, chuyển thiết bị mới → `ACTIVE` (`200`). |
| `GET /api/v1/devices` | Bearer (`ACTIVE`) | Chỉ trả thiết bị thuộc `user_id == sub`. | Trả `id`, `display_name`, `platform`, `status`, **`presence_state`** (`SOCKET_CONNECTED`/`PUSH_REGISTERED`/`LAST_SEEN`/`UNKNOWN`), `push_token_status`, `notification_permission_state`, `last_push_confirmed_at`, `last_active_at` (`200`). |
| `PATCH /api/v1/devices/{device_id}` | Bearer (`ACTIVE`) | `target.user_id == sub`, `target.status == 'ACTIVE'`; chỉ chính `dev` được cập nhật `push_token`, `push_token_status`, `notification_permission_state`. | Đổi tên hoặc cập nhật trạng thái push/quyền thông báo (`200`). |
| `POST /api/v1/devices/{device_id}/revoke` | Bearer (`ACTIVE`) | Lock `users → devices`; `target.user_id == sub`, `target.id != dev`. | Đặt `REVOKED`, hủy sessions, hủy pairing liên quan, đặt `rotation_state = 'ROTATION_PENDING'`, đóng WS `4003` (`200`). |
| `GET /api/v1/keys/envelopes/latest` | Bearer (`ACTIVE`) | Chỉ trả envelope có `target_device_id == dev`. | Tải `SEK_e` đã bọc cho chính thiết bị (`200`). |
| `POST /api/v1/keys/rotate` | Bearer (`ACTIVE`) | Lock `users → devices`; kiểm tra `expected_epoch == current_key_epoch`, đủ 100% thiết bị `ACTIVE`, bắt buộc kèm `updated_recovery_blob` + chữ ký (sai trả `409 EPOCH_CONFLICT` hoặc `400`). | Transaction nguyên tử cập nhật `current_key_epoch`, `recovery_blob`, `recovery_blob_epoch`, `device_key_envelopes`, `rotation_state = 'CLEAN'` (`200`). |
| `POST /api/v1/keys/rotate-root` | Bearer (`ACTIVE`) | Lock `users → devices`; xác minh mật khẩu hoặc re-auth gần nhất; đủ 100% thiết bị `ACTIVE`. | Đổi `ARK_new` + `SEK_{e+1}` + `updated_recovery_blob` (dùng khi nghi ngờ xâm nhập thiết bị — `200`). |
| `GET /api/v1/sync/pending` | Bearer (`ACTIVE`) | Chỉ trả `pending_envelopes` có `target_device_id == dev` và `now() < expires_at`. | Kéo bản tin mã hóa chờ cho Android Pending Inbox (`200`). |
| `DELETE /api/v1/sync/pending/{message_id}` | Bearer (`ACTIVE`) | Chỉ xóa bản ghi có `target_device_id == dev`. | Xác nhận đã lưu vào SQLCipher, xóa bản ghi chờ (`204`). |
| `POST /api/v1/transfers` | Bearer (`ACTIVE`) | Mọi `recipient_device_ids` thuộc `sub` và `ACTIVE`; `total_bytes <= max_transfer_bytes`. | Tạo `ephemeral_transfers` (`UPLOADING`, `storage_status='ACTIVE'`), `recipients`, `files` (`201`). |
| `PUT /api/v1/transfers/{id}/files/{file_id}/chunks/{idx}` | Bearer (`ACTIVE`) | `sender_device_id == dev`, `status == 'UPLOADING'`, `now() < expires_at`; server tự tính SHA-256 độc lập so với `X-Chunk-SHA256`. | Staging-First + `ON CONFLICT DO NOTHING`: mới → `201`; trùng digest → `200` (idempotent); khác digest → `409 CHUNK_DIGEST_MISMATCH`. |
| `POST /api/v1/transfers/{id}/complete-upload` | Bearer (`ACTIVE`) | `sender_device_id == dev`; kiểm tra đủ 100% chunks của mọi file. | Chuyển `status = 'READY'` (`200`). |
| `GET /api/v1/transfers/{id}/files/{file_id}/chunks/{idx}` | Bearer (`ACTIVE`) | Tồn tại `(id, dev)` trong `ephemeral_transfer_recipients` (chưa `DECLINED`/`CANCELLED`), `transfer.status IN ('READY', 'DOWNLOADING')`, `now() < expires_at`. | Stream tải chunk mã hóa (`200`, `application/octet-stream`). |
| `POST /api/v1/transfers/{id}/recipients/complete` | Bearer (`ACTIVE`) | Tồn tại `(id, dev)` trong `ephemeral_transfer_recipients`. | Đánh dấu recipient `COMPLETED`; tính lại trạng thái phiên (`COMPLETED` hoặc `COMPLETED_WITH_DECLINES`) và chuyển `storage_status = 'PENDING_CLEANUP'` nếu mọi recipient đã kết thúc (`200`). |
| `DELETE /api/v1/transfers/{id}` | Bearer (`ACTIVE`) | `sender_device_id == dev` (hủy toàn phiên → `CANCELLED` + `PENDING_CLEANUP`) HOẶC recipient hợp lệ (`DECLINED`; chỉ chuyển `DECLINED`/`COMPLETED_WITH_DECLINES` + `PENDING_CLEANUP` khi 100% recipients kết thúc). | Hủy/từ chối nhất quán với WebSocket `CancelTransferFrame` (`200`). |
| `GET /api/v1/server/capabilities` | Bearer (`ACTIVE`/`PENDING`) | Mọi thiết bị đã xác thực. | Trả giới hạn server, `supported_protocol_versions: [1]`, `relay_ws_url` (`200`). |
| `GET /api/v1/health` | Public | Không yêu cầu Auth. | Liveness/Readiness probe (`200`). |
| `WS /api/v1/relay/ws` | Bearer (`ACTIVE`) qua Header | Từ chối `PENDING`/`REVOKED` (HTTP 401/403). | Kênh WebSocket Binary `SyncProto v1` (`RelayFrame`). |
