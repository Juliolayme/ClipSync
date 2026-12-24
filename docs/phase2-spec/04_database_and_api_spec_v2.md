# PHẦN 4/5 (V2): DATABASE SCHEMA & API SPECIFICATION

> **Phiên bản tài liệu:** `v2.0` (Đã hiệu chỉnh sau Phase 2.1 Consistency Review)  
> **Trạng thái:** Design-Only Clean-Room Specification  
> **Thay đổi quan trọng ở v2:**
> 1. Chốt **PostgreSQL 16+ là cơ sở dữ liệu máy chủ duy nhất cho MVP** (loại bỏ giả định chạy chung DDL trên SQLite).
> 2. Hoàn thiện **FTS5 Triggers (`INSERT`, `UPDATE`, `DELETE`)** trên Client SQLCipher hỗ trợ tìm kiếm đồng thời **text, filename và tags**.
> 3. Bổ sung đầy đủ các bảng Quick Share (`recipients`, `files`, `chunks`, `retry_count`, `cancelled_by_device_id`).
> 4. Thống nhất toàn bộ đường dẫn dưới `/api/v1/...` và bổ sung **Ma trận Ủy quyền (Authorization Matrix)** tường minh cho từng endpoint.

---

## DELIVERABLE 6: DATABASE SCHEMA

### 6.1 Server Database Schema (PostgreSQL 16+ Only cho MVP)

```sql
-- 1. Tài khoản người dùng & trạng thái xoay khóa toàn cục
CREATE TABLE users (
    id                  UUID PRIMARY KEY,                     -- UUIDv7
    email               VARCHAR(320) NOT NULL UNIQUE,
    password_hash       TEXT NOT NULL,                        -- Argon2id PHC string
    status              VARCHAR(32) NOT NULL DEFAULT 'ACTIVE'
                        CHECK (status IN ('ACTIVE', 'SUSPENDED', 'DELETED')),
    current_key_epoch   INTEGER NOT NULL DEFAULT 1 CHECK (current_key_epoch >= 1),
    rotation_state      VARCHAR(32) NOT NULL DEFAULT 'CLEAN'
                        CHECK (rotation_state IN ('CLEAN', 'ROTATION_PENDING')),
    recovery_blob       BYTEA,                                -- Opaque ciphertext (SEK bọc bằng ARK)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Thiết bị bền vững & khóa công khai (Ed25519 + X25519)
CREATE TABLE devices (
    id                  UUID PRIMARY KEY,                     -- UUIDv7 do thiết bị sinh
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    display_name        VARCHAR(120) NOT NULL,
    platform            VARCHAR(32) NOT NULL
                        CHECK (platform IN ('WINDOWS', 'MACOS', 'ANDROID', 'IOS')),
    app_version         VARCHAR(32) NOT NULL,
    identity_pub_key    BYTEA NOT NULL CHECK (octet_length(identity_pub_key) = 32),
    key_exchange_pub    BYTEA NOT NULL CHECK (octet_length(key_exchange_pub) = 32),
    status              VARCHAR(32) NOT NULL DEFAULT 'PENDING'
                        CHECK (status IN ('PENDING', 'ACTIVE', 'REVOKED')),
    push_token          TEXT,                                 -- FCM / APNs token
    last_active_at      TIMESTAMPTZ,
    revoked_at          TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_devices_user_status ON devices(user_id, status);

-- 3. Phiên đăng nhập & Refresh Token Rotation theo từng thiết bị
CREATE TABLE device_sessions (
    id                  UUID PRIMARY KEY,
    device_id           UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_family_id     UUID NOT NULL,
    refresh_token_hash  BYTEA NOT NULL UNIQUE CHECK (octet_length(refresh_token_hash) = 32),
    expires_at          TIMESTAMPTZ NOT NULL,
    revoked_at          TIMESTAMPTZ,
    last_ip             INET,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_sessions_device ON device_sessions(device_id);
CREATE INDEX idx_sessions_family ON device_sessions(token_family_id);

-- 4. Phiên ghép đôi Authenticated X25519 + SAS (dùng 1 lần, TTL 120s)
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

-- 5. Gói khóa Sync Epoch Key bọc riêng cho từng thiết bị (Opaque Ciphertext)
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

-- 6. Phiên Quick Share Streaming (Tự động xóa khi hủy hoặc hết hạn)
CREATE TABLE ephemeral_transfers (
    id                      UUID PRIMARY KEY,                 -- transfer_id (UUIDv7)
    user_id                 UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sender_device_id        UUID NOT NULL REFERENCES devices(id),
    total_bytes             BIGINT NOT NULL CHECK (total_bytes > 0),
    total_files             INTEGER NOT NULL CHECK (total_files >= 1),
    status                  VARCHAR(32) NOT NULL DEFAULT 'UPLOADING'
                            CHECK (status IN ('UPLOADING', 'READY', 'CANCELLED', 'EXPIRED', 'COMPLETED')),
    cancelled_by_device_id  UUID REFERENCES devices(id),
    expires_at              TIMESTAMPTZ NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_transfers_expires ON ephemeral_transfers(expires_at);

-- 7. Danh sách thiết bị nhận hợp lệ của phiên Quick Share (Phục vụ ủy quyền tải & hủy)
CREATE TABLE ephemeral_transfer_recipients (
    transfer_id         UUID NOT NULL REFERENCES ephemeral_transfers(id) ON DELETE CASCADE,
    recipient_device_id UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    status              VARCHAR(32) NOT NULL DEFAULT 'PENDING'
                        CHECK (status IN ('PENDING', 'DOWNLOADING', 'COMPLETED', 'DECLINED')),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (transfer_id, recipient_device_id)
);

-- 8. Danh sách tệp trong phiên Quick Share (Chỉ lưu metadata kỹ thuật, KHÔNG lưu tên tệp gốc)
CREATE TABLE ephemeral_transfer_files (
    file_id             UUID PRIMARY KEY,                     -- UUIDv7 khớp FileEntry.file_id
    transfer_id         UUID NOT NULL REFERENCES ephemeral_transfers(id) ON DELETE CASCADE,
    declared_bytes      BIGINT NOT NULL CHECK (declared_bytes > 0),
    total_chunks        INTEGER NOT NULL CHECK (total_chunks >= 1),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 9. Trạng thái từng Chunk mã hóa (Hỗ trợ Retry, Idempotency & dọn dẹp Storage)
CREATE TABLE ephemeral_transfer_chunks (
    file_id             UUID NOT NULL REFERENCES ephemeral_transfer_files(file_id) ON DELETE CASCADE,
    chunk_index         INTEGER NOT NULL CHECK (chunk_index >= 0),
    cipher_size_bytes   INTEGER NOT NULL CHECK (cipher_size_bytes > 0),
    cipher_sha256       BYTEA NOT NULL CHECK (octet_length(cipher_sha256) = 32),
    storage_object_key  TEXT NOT NULL,
    retry_count         INTEGER NOT NULL DEFAULT 0,
    uploaded_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (file_id, chunk_index)
);

-- 10. Hàng đợi bản tin mã hóa ngắn hạn cho thiết bị di động (Pending-Receive Flow)
CREATE TABLE pending_envelopes (
    message_id          UUID PRIMARY KEY,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_device_id    UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    key_epoch           INTEGER NOT NULL,
    envelope_bytes      BYTEA NOT NULL,                       -- Serialized EncryptedEnvelope
    expires_at          TIMESTAMPTZ NOT NULL,                 -- TTL ngắn (mặc định 15 phút)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_pending_target_exp ON pending_envelopes(target_device_id, expires_at);
```

---

### 6.2 Client Local-First Database Schema (SQLite + SQLCipher 4 + FTS5 Triggers Đầy đủ)

```sql
-- 1. Danh mục & Thẻ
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

-- 2. Mục lịch sử clipboard (Hỗ trợ cả Pending Inbox trên Android & Tìm kiếm Filename/Tags)
CREATE TABLE clipboard_items (
    rowid               INTEGER PRIMARY KEY AUTOINCREMENT,
    id                  TEXT NOT NULL UNIQUE,                 -- UUIDv7
    content_type        TEXT NOT NULL CHECK (content_type IN ('TEXT', 'IMAGE', 'FILE_REF')),
    content_hash        BLOB NOT NULL,                        -- 32 bytes BLAKE3 digest
    text_content        TEXT NOT NULL DEFAULT '',             -- Văn bản thuần (nếu TEXT)
    file_names          TEXT NOT NULL DEFAULT '',             -- Danh sách tên tệp nối cách nhau bởi khoảng trắng (phục vụ FTS5)
    tags_text           TEXT NOT NULL DEFAULT '',             -- Chuỗi tên tag denormalized tự động cập nhật qua trigger
    preview_text        TEXT NOT NULL DEFAULT '',
    blob_rel_path       TEXT,                                 -- Đường dẫn tệp ảnh/đính kèm mã hóa cục bộ
    mime_type           TEXT,
    byte_size           INTEGER NOT NULL,
    source_device_id    TEXT NOT NULL,
    source_app_name     TEXT,
    is_pending          INTEGER NOT NULL DEFAULT 0,           -- 1 = mục chờ người dùng Copy trên Android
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

-- 3. Bảng ảo FTS5 lập chỉ mục ĐẦY ĐỦ: text_content, file_names, tags_text
CREATE VIRTUAL TABLE clipboard_items_fts USING fts5(
    text_content,
    file_names,
    tags_text,
    content='clipboard_items',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

-- 4. Triggers đồng bộ FTS5 (INSERT / UPDATE / DELETE)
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

-- 5. Triggers tự động cập nhật tags_text khi thêm/xóa tag trên mục lịch sử
CREATE TRIGGER trg_item_tags_ai AFTER INSERT ON item_tags BEGIN
    UPDATE clipboard_items
    SET tags_text = COALESCE((
        SELECT group_concat(t.name, ' ')
        FROM item_tags it JOIN tags t ON t.id = it.tag_id
        WHERE it.item_id = new.item_id
    ), '')
    WHERE id = new.item_id;
END;

CREATE TRIGGER trg_item_tags_ad AFTER DELETE ON item_tags BEGIN
    UPDATE clipboard_items
    SET tags_text = COALESCE((
        SELECT group_concat(t.name, ' ')
        FROM item_tags it JOIN tags t ON t.id = it.tag_id
        WHERE it.item_id = old.item_id
    ), '')
    WHERE id = old.item_id;
END;

-- 6. Trạng thái chống Replay theo từng thiết bị gửi
CREATE TABLE peer_replay_state (
    sender_device_id    TEXT PRIMARY KEY,
    highest_seq         INTEGER NOT NULL DEFAULT 0,
    seen_window_bitmap  BLOB NOT NULL,                        -- Sliding window 256-bit
    updated_at_ms       INTEGER NOT NULL
);

CREATE TABLE local_settings (
    key                 TEXT PRIMARY KEY,
    value_json          TEXT NOT NULL,
    updated_at_ms       INTEGER NOT NULL
);
```

---

## DELIVERABLE 7: API SPECIFICATION & AUTHORIZATION MATRIX

### 7.1 Quy ước thống nhất
- **Base REST URL:** `https://<host>/api/v1` (Bắt buộc TLS 1.3 trên production).
- **WebSocket Relay URL:** `wss://<host>/api/v1/relay/ws` (nhất quán 100% giữa mọi tài liệu).
- **Authentication:** `Authorization: Bearer <access_token>`. Token nhúng claim `sub` (`user_id`), `dev` (`device_id`), `dst` (`device_status`: `ACTIVE` | `PENDING`), `exp`.

### 7.2 Danh sách Endpoint & Ma trận Ủy quyền Tường minh (Explicit Authorization Matrix)

| Method & Path | Trạng thái Auth & Device yêu cầu | Quy tắc Ủy quyền (Authorization Rule) | Chức năng chính |
|---|---|---|---|
| `POST /api/v1/auth/register` | Public (Rate-limited) | Email chưa tồn tại; mật khẩu đạt chuẩn độ mạnh. | Đăng ký tài khoản + kích hoạt thiết bị đầu tiên (`ACTIVE`) + lưu `recovery_blob`. |
| `POST /api/v1/auth/login` | Public (Rate-limited) | Xác minh `Argon2id`. Nếu `device_id` mới → cấp token `PENDING`; nếu `device_id` bị `REVOKED` → từ chối `403 DEVICE_REVOKED`. | Đăng nhập tài khoản; trả cặp Access/Refresh Token. |
| `POST /api/v1/auth/refresh` | Refresh Token hợp lệ | `device.status != 'REVOKED'` và `session.revoked_at IS NULL`. Nếu phát hiện dùng lại token cũ → thu hồi toàn bộ `token_family_id`. | Xoay vòng Refresh Token & cấp Access Token mới. |
| `POST /api/v1/auth/logout` | Bearer (`ACTIVE` hoặc `PENDING`) | Chỉ được đăng xuất chính `device_id` trong token. | Thu hồi `device_sessions` hiện tại & đóng WS của thiết bị này. |
| `PUT /api/v1/auth/password` | Bearer (`ACTIVE`) | Bắt buộc xác minh `current_password` khớp `Argon2id` của `sub`. | Đổi mật khẩu; tùy chọn thu hồi phiên các thiết bị khác. |
| `POST /api/v1/pairing/initiate` | Bearer (`ACTIVE`) | Chỉ thiết bị `ACTIVE` của `sub` mới được khởi tạo pairing; đính kèm `eph_pub_approver` + chữ ký `IK_priv`. | Tạo phiên pairing 120s, trả `pairing_id` & `pairing_code`. |
| `POST /api/v1/pairing/claim` | Bearer (`PENDING`) | `pairing_code_hash` khớp, `user_id == sub`, `status == 'WAITING'`, chưa hết hạn. | Thiết bị mới nộp `IK_pub`, `KX_pub`, `eph_pub_requester` + chữ ký để tính SAS. |
| `POST /api/v1/pairing/{id}/approve` | Bearer (`ACTIVE`) | `approving_device_id == dev` trong token, `status == 'CLAIMED'`, chưa hết hạn. | Xác nhận SAS khớp, lưu `device_key_envelopes` và chuyển thiết bị mới sang `ACTIVE`. |
| `GET /api/v1/devices` | Bearer (`ACTIVE`) | Chỉ trả về thiết bị thuộc `user_id == sub`. | Lấy danh sách thiết bị, khóa công khai, trạng thái online và `last_active_at`. |
| `PATCH /api/v1/devices/{device_id}` | Bearer (`ACTIVE`) | `target.user_id == sub` và `target.status == 'ACTIVE'`. | Đổi `display_name` hoặc cập nhật `push_token` (chỉ chính thiết bị đó được đổi `push_token` của mình). |
| `POST /api/v1/devices/{device_id}/revoke` | Bearer (`ACTIVE`) | `target.user_id == sub` và `target.id != dev` (tránh tự khóa mất thiết bị cuối cùng mà không xác nhận riêng). | Thu hồi session/token của `target`, đóng WS (`4003`), đặt `users.rotation_state = 'ROTATION_PENDING'`. |
| `GET /api/v1/keys/envelopes/latest` | Bearer (`ACTIVE`) | Chỉ trả về envelope có `target_device_id == dev` và `user_id == sub`. | Tải `SEK_e` đã bọc cho chính thiết bị đang gọi. |
| `POST /api/v1/keys/rotate` | Bearer (`ACTIVE`) | `expected_epoch == users.current_key_epoch` (optimistic lock; sai trả `409 Conflict`); phải cung cấp envelope hợp lệ cho **đủ 100%** thiết bị `ACTIVE` hiện tại của `sub`. | Commit `current_key_epoch = e + 1`, chuyển `rotation_state = 'CLEAN'`, phát `KeyRotationNotice`. |
| `GET /api/v1/sync/pending` | Bearer (`ACTIVE`) | Chỉ trả về `pending_envelopes` có `target_device_id == dev` và chưa hết hạn. | Kéo bản tin mã hóa chờ cho Android (Pending-Receive Flow) sau khi được FCM đánh thức. |
| `DELETE /api/v1/sync/pending/{message_id}` | Bearer (`ACTIVE`) | Chỉ xóa bản ghi có `target_device_id == dev`. | Xác nhận đã lưu cục bộ vào SQLCipher, xóa bản tin tạm trên server. |
| `POST /api/v1/transfers` | Bearer (`ACTIVE`) | Mọi `recipient_device_ids` phải thuộc `sub` và có `status == 'ACTIVE'`; `total_bytes <= server_max_transfer_bytes`. | Khởi tạo phiên Quick Share, tạo `ephemeral_transfers`, `recipients` và `files`. |
| `PUT /api/v1/transfers/{id}/files/{file_id}/chunks/{idx}` | Bearer (`ACTIVE`) | `transfer.sender_device_id == dev`, `status == 'UPLOADING'`, `now() < expires_at`, `idx < total_chunks`. Header `X-Chunk-SHA256` bắt buộc. | Upload streaming 1 chunk mã hóa (idempotent khi retry cùng `idx` + `X-Chunk-SHA256`). |
| `POST /api/v1/transfers/{id}/complete-upload` | Bearer (`ACTIVE`) | `transfer.sender_device_id == dev`; kiểm tra đủ 100% chunks của mọi file. | Chuyển `status = 'READY'` để người nhận bắt đầu tải. |
| `GET /api/v1/transfers/{id}/files/{file_id}/chunks/{idx}` | Bearer (`ACTIVE`) | Tồn tại bản ghi `(id, dev)` trong `ephemeral_transfer_recipients`, `transfer.status == 'READY'`, `now() < expires_at`. | Tải streaming 1 chunk mã hóa; kiểm tra quyền tải còn hạn trên mọi request. |
| `DELETE /api/v1/transfers/{id}` | Bearer (`ACTIVE`) | Cho phép `sender_device_id == dev` (hủy toàn phiên) HOẶC recipient hợp lệ (từ chối/hủy nếu là người nhận duy nhất). | Hủy phiên Quick Share, kích hoạt xóa ngay toàn bộ chunk blobs khỏi storage. |
| `GET /api/v1/server/capabilities` | Bearer (`ACTIVE` hoặc `PENDING`) | Mọi thiết bị đã xác thực. | Trả `max_inline_bytes`, `max_transfer_bytes`, `supported_protocol_versions`, `relay_ws_url`. |
| `GET /api/v1/health` | Public | Không yêu cầu Auth (chỉ trả trạng thái sức khỏe, không lộ version chi tiết). | Liveness/Readiness probe cho Docker/K8s. |
| `WS /api/v1/relay/ws` | Bearer (`ACTIVE`) qua Header | Chỉ chấp nhận thiết bị `ACTIVE`; từ chối token `PENDING`/`REVOKED` bằng HTTP `401`/`403`. | Kênh WebSocket Binary truyền `SyncProto v1` (`RelayFrame`). |
