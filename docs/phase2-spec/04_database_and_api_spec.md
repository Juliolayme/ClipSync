# PHẦN 4/5: DATABASE SCHEMA & API SPECIFICATION

> **Trạng thái:** Design-Only Clean-Room Specification  
> **Nguyên tắc Zero-Knowledge:** Cơ sở dữ liệu phía Server **không bao giờ** chứa bảng lưu nội dung clipboard thuần hoặc khóa giải mã chưa bọc. Toàn bộ lịch sử clipboard được lưu cục bộ trên thiết bị người dùng (Local-First).

---

## DELIVERABLE 6: DATABASE SCHEMA

### 6.1 Server Database Schema (PostgreSQL 16+ cho Cloud / SQLite 3.45+ cho Self-Hosted)

```sql
-- 1. Tài khoản người dùng (Tách biệt thông tin đăng nhập và dữ liệu mã hóa)
CREATE TABLE users (
    id                  UUID PRIMARY KEY,                 -- UUIDv7
    email               VARCHAR(320) NOT NULL UNIQUE,
    password_hash       TEXT NOT NULL,                    -- Argon2id PHC string
    status              VARCHAR(32) NOT NULL DEFAULT 'ACTIVE', -- ACTIVE | SUSPENDED | DELETED
    current_key_epoch   INTEGER NOT NULL DEFAULT 1,
    recovery_blob       BYTEA,                            -- Bản sao lưu SEK bọc bằng ARK (opaque ciphertext)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Quản lý thiết bị bền vững & khóa công khai của từng thiết bị
CREATE TABLE devices (
    id                  UUID PRIMARY KEY,                 -- UUIDv7 do thiết bị sinh
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    display_name        VARCHAR(120) NOT NULL,
    platform            VARCHAR(32) NOT NULL,             -- WINDOWS | MACOS | ANDROID | IOS
    app_version         VARCHAR(32) NOT NULL,
    identity_pub_key    BYTEA NOT NULL,                   -- 32 bytes Ed25519 public key
    key_exchange_pub    BYTEA NOT NULL,                   -- 32 bytes X25519 public key
    status              VARCHAR(32) NOT NULL DEFAULT 'PENDING', -- PENDING | ACTIVE | REVOKED
    push_token          TEXT,                             -- FCM / APNs token (tùy chọn cho Mobile)
    last_active_at      TIMESTAMPTZ,
    revoked_at          TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_devices_user_status ON devices(user_id, status);

-- 3. Phiên đăng nhập & Refresh Token Rotation gắn chặt với từng thiết bị
CREATE TABLE device_sessions (
    id                  UUID PRIMARY KEY,
    device_id           UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_family_id     UUID NOT NULL,                    -- Phát hiện tái sử dụng Refresh Token
    refresh_token_hash  BYTEA NOT NULL UNIQUE,            -- SHA-256(refresh_token)
    expires_at          TIMESTAMPTZ NOT NULL,
    revoked_at          TIMESTAMPTZ,
    last_ip             INET,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_sessions_device ON device_sessions(device_id);
CREATE INDEX idx_sessions_family ON device_sessions(token_family_id);

-- 4. Phiên ghép đôi thiết bị ngắn hạn (QR / 6-digit Pairing Code)
CREATE TABLE pairing_requests (
    id                  UUID PRIMARY KEY,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    requesting_device_id UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    pairing_code_hash   BYTEA NOT NULL,                   -- SHA-256(6-digit code hoặc QR nonce)
    approving_device_id UUID REFERENCES devices(id),
    status              VARCHAR(32) NOT NULL DEFAULT 'WAITING', -- WAITING | APPROVED | REJECTED | EXPIRED
    expires_at          TIMESTAMPTZ NOT NULL,             -- TTL mặc định 120 giây
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_pairing_expires ON pairing_requests(expires_at);

-- 5. Gói khóa Sync Epoch Key được bọc riêng cho từng thiết bị (Opaque Ciphertext)
CREATE TABLE device_key_envelopes (
    id                  UUID PRIMARY KEY,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    target_device_id    UUID NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    sender_device_id    UUID NOT NULL REFERENCES devices(id),
    key_epoch           INTEGER NOT NULL,
    ephemeral_pub_key   BYTEA NOT NULL,                   -- 32 bytes X25519 ephemeral pubkey
    wrapped_key_nonce   BYTEA NOT NULL,                   -- 12 bytes AES-GCM nonce
    wrapped_key_cipher  BYTEA NOT NULL,                   -- Encrypted SEK_e + tag
    sender_signature    BYTEA NOT NULL,                   -- 64 bytes Ed25519 signature
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (target_device_id, key_epoch)
);

-- 6. Phiên truyền tệp Quick Share tạm thời (Tự động xóa khi hết hạn)
CREATE TABLE ephemeral_transfers (
    id                  UUID PRIMARY KEY,
    user_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    sender_device_id    UUID NOT NULL REFERENCES devices(id),
    total_bytes         BIGINT NOT NULL,
    chunk_count         INTEGER NOT NULL,
    uploaded_chunks     INTEGER NOT NULL DEFAULT 0,
    status              VARCHAR(32) NOT NULL DEFAULT 'UPLOADING', -- UPLOADING | READY | CANCELLED | EXPIRED
    storage_prefix      TEXT NOT NULL,                    -- Đường dẫn object/folder lưu chunk mã hóa
    expires_at          TIMESTAMPTZ NOT NULL,             -- TTL mặc định 15 phút
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_transfers_expires ON ephemeral_transfers(expires_at);
```

> **Sẵn sàng mở rộng cho Giai đoạn Workspace/Team (Phase 5):** Thiết kế trên chỉ cần bổ sung thêm các bảng `workspaces`, `workspace_members (role, status)`, `workspace_key_envelopes` và `audit_logs` mà không phá vỡ dữ liệu cá nhân (`users`/`devices`).

### 6.2 Client Local-First Database Schema (SQLite + SQLCipher 4 + FTS5)

Toàn bộ tệp DB cục bộ được mã hóa bằng SQLCipher (`DB_KEY` lưu trong OS Secret Store):

```sql
-- 1. Mục lịch sử clipboard cục bộ
CREATE TABLE clipboard_items (
    id                  TEXT PRIMARY KEY,                 -- UUIDv7
    content_type        TEXT NOT NULL,                    -- 'TEXT' | 'IMAGE' | 'FILE_REF'
    content_hash        BLOB NOT NULL,                    -- 32 bytes BLAKE3 digest (chống trùng lặp)
    text_content        TEXT,                             -- Lưu trực tiếp nếu là TEXT
    preview_text        TEXT,                             -- Đoạn trích ngắn hiển thị danh sách
    blob_rel_path       TEXT,                             -- Đường dẫn file mã hóa cục bộ nếu là IMAGE/FILE
    mime_type           TEXT,
    byte_size           INTEGER NOT NULL,
    source_device_id    TEXT NOT NULL,                    -- Thiết bị tạo ra mục này
    source_app_name     TEXT,                             -- Ứng dụng nguồn (nếu có)
    is_pinned           INTEGER NOT NULL DEFAULT 0,       -- 0 | 1 (không bị auto-expire)
    is_favorite         INTEGER NOT NULL DEFAULT 0,       -- 0 | 1
    category_id         TEXT REFERENCES categories(id) ON DELETE SET NULL,
    created_at_ms       INTEGER NOT NULL,
    last_used_at_ms     INTEGER NOT NULL,
    expires_at_ms       INTEGER                           -- NULL nếu không hết hạn hoặc đã Pin
);
CREATE UNIQUE INDEX idx_items_hash ON clipboard_items(content_hash);
CREATE INDEX idx_items_pinned_used ON clipboard_items(is_pinned DESC, last_used_at_ms DESC);
CREATE INDEX idx_items_expires ON clipboard_items(expires_at_ms) WHERE is_pinned = 0 AND expires_at_ms IS NOT NULL;

-- 2. Chỉ mục tìm kiếm toàn văn (Full-Text Search FTS5)
CREATE VIRTUAL TABLE clipboard_items_fts USING fts5(
    text_content,
    preview_text,
    content='clipboard_items',
    content_rowid='rowid',
    tokenize='unicode61 remove_diacritics 2'
);

-- 3. Danh mục & Thẻ (Categories / Tags)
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

CREATE TABLE item_tags (
    item_id             TEXT NOT NULL REFERENCES clipboard_items(id) ON DELETE CASCADE,
    tag_id              TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

-- 4. Trạng thái chống Replay theo từng thiết bị gửi
CREATE TABLE peer_replay_state (
    sender_device_id    TEXT PRIMARY KEY,
    highest_seq         INTEGER NOT NULL DEFAULT 0,
    seen_window_bitmap  BLOB NOT NULL,                    -- Sliding window 256-bit
    updated_at_ms       INTEGER NOT NULL
);

-- 5. Cấu hình & Danh sách ứng dụng loại trừ cục bộ
CREATE TABLE local_settings (
    key                 TEXT PRIMARY KEY,
    value_json          TEXT NOT NULL,
    updated_at_ms       INTEGER NOT NULL
);
```

---

## DELIVERABLE 7: API SPECIFICATION

### 7.1 Quy ước chung
- **Base URL:** `https://<host>/api/v1` (Bắt buộc HTTPS/TLS 1.3 trên môi trường production).
- **Content-Type:** `application/json; charset=utf-8` (trừ upload/download chunk dùng `application/octet-stream`).
- **Authentication:** `Authorization: Bearer <access_token>` (JWT/PASETO ngắn hạn 15 phút).
- **Standard Error Envelope:**
  ```json
  {
    "error": {
      "code": "DEVICE_REVOKED",
      "message": "This device has been revoked by the account owner.",
      "request_id": "019412a8-..."
    }
  }
  ```

### 7.2 REST API Endpoints

#### A. Authentication & Account
| Method | Endpoint | Auth | Mô tả & Request/Response chính |
|---|---|---|---|
| `POST` | `/auth/register` | Public (Rate-limited) | Đăng ký tài khoản mới + đăng ký thiết bị đầu tiên (`email`, `password`, `device_info`, `identity_pub_key`, `key_exchange_pub`, `recovery_blob`). Trả `201` kèm `access_token`, `refresh_token`, `device_id`. |
| `POST` | `/auth/login` | Public (Rate-limited) | Đăng nhập bằng `email`, `password`, `device_id` (hoặc tạo thiết bị `PENDING` mới). Nếu thiết bị chưa được duyệt, trả trạng thái `PAIRING_REQUIRED`. |
| `POST` | `/auth/refresh` | Refresh Token | Xoay vòng Refresh Token (`refresh_token`, `device_id`) → trả cặp `access_token` + `refresh_token` mới. Phát hiện reuse sẽ thu hồi toàn bộ family. |
| `POST` | `/auth/logout` | Bearer | Thu hồi phiên hiện tại của thiết bị gọi API và ngắt WebSocket tương ứng. |
| `PUT` | `/auth/password` | Bearer | Đổi mật khẩu — **bắt buộc** xác minh `current_password` và `new_password`; tùy chọn thu hồi các phiên khác. |

#### B. Device Pairing & Device Management
| Method | Endpoint | Auth | Mô tả |
|---|---|---|---|
| `POST` | `/pairing/initiate` | Bearer (Active Device) | Thiết bị tin cậy tạo phiên ghép đôi mới → trả `pairing_id`, `pairing_code` (6 ký tự), `qr_payload`, `expires_at` (120s). |
| `POST` | `/pairing/claim` | Bearer (Pending Device) | Thiết bị mới gửi `pairing_code` + `identity_pub_key` + `key_exchange_pub` để yêu cầu duyệt. |
| `POST` | `/pairing/{id}/approve` | Bearer (Active Device) | Thiết bị tin cậy xác nhận ghép đôi và đính kèm `device_key_envelope` (bản bọc `SEK_e` cho thiết bị mới). |
| `GET` | `/devices` | Bearer | Lấy danh sách thiết bị của tài khoản (`id`, `display_name`, `platform`, `status`, `is_online`, `last_active_at`, `identity_pub_key`, `key_exchange_pub`). |
| `PATCH` | `/devices/{device_id}` | Bearer | Đổi tên hiển thị (`display_name`) hoặc cập nhật `push_token`. |
| `POST` | `/devices/{device_id}/revoke` | Bearer (Active Device) | **Thu hồi riêng lẻ 1 thiết bị:** Đánh dấu `REVOKED`, hủy mọi session/token của thiết bị đó, đẩy lệnh ngắt kết nối tức thời tới Relay. |

#### C. Key Epoch & Key Envelopes
| Method | Endpoint | Auth | Mô tả |
|---|---|---|---|
| `GET` | `/keys/envelopes/latest` | Bearer | Thiết bị lấy `device_key_envelope` mới nhất của chính mình (`key_epoch` hiện tại) để giải mã `SEK_e`. |
| `POST` | `/keys/rotate` | Bearer (Active Device) | Gửi `expected_epoch`, `new_epoch` và danh sách `envelopes[]` bọc `SEK_{new_epoch}` cho toàn bộ thiết bị `ACTIVE` còn lại. Trả `409 Conflict` nếu có thiết bị khác vừa xoay khóa trước đó. |

#### D. Ephemeral Encrypted Quick Share Transfers
| Method | Endpoint | Auth | Mô tả |
|---|---|---|---|
| `POST` | `/transfers` | Bearer | Khởi tạo phiên truyền tệp (`total_bytes`, `chunk_count`, `target_device_ids`). Kiểm tra hạn mức dung lượng, trả `transfer_id` và `expires_at`. |
| `PUT` | `/transfers/{id}/chunks/{index}` | Bearer | Upload streaming 1 chunk mã hóa (`application/octet-stream`, tối đa 1 MiB + AEAD overhead). Hỗ trợ idempotent retry. |
| `GET` | `/transfers/{id}/chunks/{index}` | Bearer | Thiết bị đích tải streaming chunk mã hóa `index`. |
| `DELETE` | `/transfers/{id}` | Bearer | Hủy phiên truyền tải và xóa ngay toàn bộ dữ liệu tạm trên server. |

#### E. Health & Discovery
| Method | Endpoint | Auth | Mô tả |
|---|---|---|---|
| `GET` | `/health` | Public | Kiểm tra tình trạng dịch vụ (liveness/readiness) cho Docker/Kubernetes/Reverse Proxy. |
| `GET` | `/server/capabilities` | Bearer | Trả giới hạn server (`max_inline_bytes`, `max_transfer_bytes`, `supported_protocol_versions`, `relay_ws_url`). |

### 7.3 WebSocket Relay Endpoint
- **Endpoint:** `wss://<host>/api/v1/relay/ws`
- **Xác thực:** Header `Authorization: Bearer <access_token>` (không đưa token lên URL query string để tránh lộ trong access log của reverse proxy).
- **Khung dữ liệu:** Chỉ chấp nhận **Binary WebSocket Frames** chứa serialized `syncproto.v1.RelayFrame`.
- **Heartbeat & Timeout:** Client gửi `PingFrame` mỗi 25 giây; Server đóng kết nối nếu quá 60 giây không có hoạt động.
- **Close Codes chuẩn hóa:**
  - `4001`: `UNAUTHORIZED_OR_TOKEN_EXPIRED` (Client thực hiện refresh token và kết nối lại).
  - `4002`: `UNSUPPORTED_PROTOCOL_VERSION` (Thông báo người dùng cập nhật ứng dụng).
  - `4003`: `DEVICE_REVOKED` (Client xóa cục bộ `SEK`, đăng xuất và hiển thị thông báo thiết bị đã bị thu hồi).
  - `4008`: `RATE_LIMIT_EXCEEDED` (Client áp dụng backoff).

### 7.4 Rate Limiting & Chống lạm dụng (Abuse Protection)
- `/auth/login`, `/auth/register`, `/pairing/claim`: Giới hạn theo IP và theo tài khoản (ví dụ: 5 lần/phút/IP, khóa tạm thời theo cấp số nhân khi sai liên tiếp).
- `/relay/ws`: Token bucket mỗi thiết bị (ví dụ: 10 bản tin clipboard/giây, burst 20) để ngăn bão vòng lặp clipboard từ client lỗi làm nghẽn hệ thống.
- `/transfers`: Giới hạn tổng dung lượng đồng thời đang mở theo từng user (ví dụ: tối đa 3 phiên truyền tải song song / user).
