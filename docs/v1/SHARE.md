# Tab Chia sẻ: ghép hai máy bằng mã

Ngày chốt: 30/12/2026. Người quyết: Claude, theo vai trò PM, dựa trên ba ảnh bạn gửi. Chỉ lấy ý tưởng về cách dùng. Tên, chữ, hình và màu là của ClipCascade.

## Người dùng nhận được gì

1. Máy thứ nhất mở **Chia sẻ**: hiện mã QR và 6 chữ số. Có thêm **Quét**, **Nhập mã** và **Gửi link**.
2. Máy thứ hai quét mã, gõ 6 số hoặc mở link. Không cần tài khoản, chỉ cần trình duyệt.
3. Hai máy hiện cùng một số có 4 chữ số. Máy thứ nhất bấm **Đồng ý**.
4. Hai bên gửi tệp, link và tin nhắn ngắn cho nhau. Người nhận bấm **Nhận** rồi tệp mới về. Đóng trang là hết, máy chủ không giữ gì.

Tệp đi thẳng giữa hai máy. Có mạng không cho nối thẳng, hay gặp với 4G. Khi đó tệp đi qua máy chủ, vẫn được mã hóa, nếu ít nhất một bên có tài khoản và chưa quá mức cho phép. Không thì trang nói rõ và gợi ý dùng chung một Wi-Fi.

Cần máy chủ có HTTPS, vì trình duyệt chỉ cho mã hóa và mở camera trên trang HTTPS.

## Thứ tự làm

| # | Việc | Ghi chú |
|---|---|---|
| 1 | Máy chủ và trang web `/share` | Máy nào có trình duyệt cũng dùng được ngay |
| 2 | Tab Chia sẻ trong app Android | Nhận từ menu Chia sẻ, lưu thẳng vào máy |
| 3 | Mục **Chia sẻ với người khác…** ở khay trên máy tính | Mở trang `/share` trong trình duyệt. Trình duyệt truyền tệp nhanh hơn thư viện nối thẳng của app Windows |
| Sau | Link có hạn, máy chủ giữ tệp đã mã hóa | Cho người nhận không có mặt cùng lúc. Tốn ổ đĩa, cần giới hạn theo tài khoản |
| Sau | Gửi khi máy kia đang tắt, gửi tiếp khi đứt, gửi cả thư mục, nhiều người cùng lúc | |

## Settings

`CC_SHARE_ENABLED` (default false), `CC_SHARE_GUEST_RELAY_MiB` (default 0: people without an account get no relay), `CC_P2P_STUN_URL` as today,
the relay limit for account holders is `CC_FILE_RELAY_LIMIT_MiB`. Limits are read through one small class, so that they can depend on the account later.

## Server

`GET /share` public page. `GET /share-info` public → `{"version":1,"enabled":true,"stunUrl":"stun:…"}`; `enabled` false hides the feature in the apps
and the page says that this server does not offer it. The desktop app asks this without its session each time it has connected, and then
shows "Chia sẻ với người khác…" in the tray, which opens `<server>/share`; an older server answers otherwise and the entry stays away. No session is created or stored by any of these.

WebSocket `/sharing`, public. A browser's `Origin` must be this server (the allowed-origins setting does not widen this one). Text frames are JSON,
at most 64 KiB. A signed-in session cookie is recognised but not needed. Rooms are in memory only and hold at most two people.

| Client → server | |
|---|---|
| `{"type":"HOST","version":1}` | answer `{"type":"ROOM","code":"357452","id":"<16 bytes b64u>","expiresInSeconds":600}` |
| `{"type":"JOIN","version":1,"code":"357452"}` or `"id":"…"` | answer `PEER`, or `{"type":"NO_ROOM"}`, or `{"type":"TOO_MANY","minutes":n}` |
| `{"type":"SIGNAL","body":…}` | reaches the other side as `{"type":"SIGNAL","body":…}` |
| `{"type":"REJECT"}` host only | guest gets `{"type":"REJECTED"}` and is out; the host gets a new `ROOM` |
| `{"type":"LEAVE"}` or closing | the other side gets `{"type":"LEFT"}`; the room is gone |
| binary, at most 300 KiB | relay to the other side, within the limit; beyond it `{"type":"RELAY_REFUSED","limitBytes":n}` once |

`{"type":"PEER","relayLimitBytes":n}` goes to both sides when a guest joins; n is the larger limit of the two (0 none, -1 no limit). From then on code and
id no longer work, so nobody can walk in later. An unused room ends after 10 minutes with `{"type":"EXPIRED"}`.

Codes are random and unused at that moment. Guessing: a wrong code or id counts against the address it came from, 10 in 10 minutes, then `TOO_MANY`; 300 wrong ones
a minute on the whole server stop joining by digits for a minute, never by id. Someone who does guess only gets to ask; the host sees the request and the number. At most 10 open
sockets for each address (30 when signed in), 2,000 rooms, 300 text frames a minute for each socket, 30 s to HOST or JOIN, 8 MiB buffer to a slow side, ping as in `/filesharing`.
Nothing but counts goes to the log: no codes, ids, addresses, names or bodies.

## Handshake (the server must not be able to read or swap anything)

P-256 ECDH, SHA-256, HKDF-SHA256, AES-256-GCM: what WebCrypto and Android both have. Public keys are 65 bytes uncompressed. `S` is 32 random bytes of the host.

The code to scan and the link: `<server>/share#1,<id>,<S b64u>`. Six digits carry no `S`; then `S` counts as 32 zero bytes, which the guest says with `"scanned":false`.

1. guest → host `{"op":"hello","commit":b64u(SHA-256(guestPub | guestNonce)),"scanned":true,"name":"Chrome, Windows","kind":"browser"}`, nonce 32 bytes
2. host → guest `{"op":"key","pub":b64u,"nonce":b64u(32),"name":…,"kind":…}`
3. guest → host `{"op":"reveal","pub":b64u,"nonce":b64u}`. The host checks the commitment, else ends with an error.

`T = SHA-256("clipcascade share v1" | hostPub | guestPub | hostNonce | guestNonce)`, `K = HKDF(ikm = ECDH x-coordinate | S, salt = T, info = "root")`.
`number = first 4 bytes of HKDF(K, salt = T, info = "number") as big-endian unsigned, mod 10000`, four digits. The commitment keeps someone in the middle from trying
keys until the numbers match. Both sides show it; the host's buttons are **Đồng ý** and **Từ chối**, with the focus on neither.

Everything later is sealed: `{"sealed":b64u(nonce12 | ciphertext | tag16)}`, key `HKDF(K, salt = T, info = "signal host"` or `"signal guest")` for the direction, random nonce, plain JSON with `"n"`:
1, 2, 3… A number that is not the next one ends the session. The host's first sealed body is `{"op":"welcome"}`, only after the yes. Before it neither side sends SDP, candidates, or anything that
shows its network address. A guest that scanned knows from it that the host holds `S`.

## Connection

The host makes the WebRTC offer: `{"op":"sdp","sdp":…}`, `{"op":"ice","candidate":…}` both ways. One ordered, reliable data channel, label `clipcascade`. DTLS fingerprints travel in the
sealed SDP, so the channel ends at the right device. Not open within 12 s, or lost for 8 s: with a relay limit other than 0 the host sends `{"op":"relay"}` and both go on through binary frames,
each `AES-256-GCM(HKDF(K, salt = T, info = "relay host"|"relay guest"), nonce = 4 zero bytes | 8-byte counter)`. Otherwise the page says that the two networks do not allow it.
The page always shows which way is in use.

## Messages on the channel, the same on both ways

One record per message: byte 1 + JSON (UTF-8, at most 60 KiB), or byte 2 + 4-byte transfer number + 1 to 61,440 bytes of data. The host uses even transfer numbers, the guest odd ones.

- `{"op":"offer","t":2,"files":[{"name":"a.pdf","size":123,"type":"application/pdf"}]}` 1 to 200 files; `accept`, `decline` with `t`
- `{"op":"file","t":2,"index":0}`, then its data, in the offered order; the next `file` or `{"op":"sent","t":2}` ends it. The size must fit exactly.
- `{"op":"got","t":2,"bytes":n}` at least every 1 MiB; the sender keeps at most 8 MiB on the way. `{"op":"saved","t":2}` from the receiver: only now "sent".
- `{"op":"cancel","t":2,"reason":"user|error|space"}`
- `{"op":"text","id":1,"text":"…"}` 1 to 10,000 characters, answered with `{"op":"seen","id":1}`
- `{"op":"bye"}`

One transfer in each direction at a time. Nothing is taken without a tap. Names are cleaned before use. A text that is an http(s) address gets a button to open it in a new tab and shows the
address in full; nothing opens by itself. Text is put on the page as text, never as HTML.

## The page

Own design of ClipCascade (docs/v1/DESIGN.md), Vietnamese and English, light and dark, phone first. One card with three tabs: **Mã của tôi**, **Quét** (only where the browser can: `BarcodeDetector` and
a camera), **Nhập mã**. **Gửi link** uses the share menu or copies. After pairing: who is there, the way in use, a box for text, a button and a drop area for files, the list of what went and came.
Every end has its own sentence. Leaving with something on the way asks first. The camera stops as soon as it is not needed.

Saving in the browser: with `showSaveFilePicker` straight to disk; elsewhere in memory, up to 1 GB on a computer and 300 MB on a phone, checked before **Nhận**, with a hint to use the app for more.

The protocol lives in one file without any page code, `share-core.js`, which the Android app uses unchanged. Test vectors: `docs/v1/share_vectors.json`.

## The Android app

A fourth tab **Chia sẻ**, only when `/share-info` of the server says `enabled`. The same three ways in, the same steps and sentences as on the page.

- `ClipCascade_Mobile/src/share/` holds the page's `share-core.js` and `qr.js` unchanged; a test compares the files. `ShareSession.js` runs a visit outside the screens,
  `ShareTools.js` gives `share-core.js` what the phone has, `ShareRules.js` picks the sentences.
- Cryptography, the socket, the data channel and the files are in Kotlin (`android/…/share`). Pieces of files never go to JavaScript: `share-core.js` gets stand-ins of the same length, decides
  what is sent, counted and saved, and Kotlin does that with the real bytes. The data channel uses the WebRTC library that react-native-webrtc brings along.
- The code works as long as the tab is on screen or the app is behind another app; changing the tab gives it up. While two devices are connected, or a code waits behind another app, a foreground
  service keeps the app running, of the type `remoteMessaging` like the one for sync. It ends with the connection, when the app is swiped away, or after 30 minutes behind other apps without use. When Android refuses it, the
  screen says to keep the app open.
- Received files go where all received files go (docs/v1/FILE_SHARE.md, "Saving"). Files of a transfer that were finished before it stopped stay.
- A scanned code of another server is named and asked about before anything is sent there. A code for signing in says where it belongs.
- **Share** in other apps asks where to: a device of the person, all of them through the clipboard, or **Người khác, bằng mã**. This also counts for texts and pictures, and works while sync is stopped.
  The menu for selected text still sends at once. Without the Share tab nothing changes.
- On a server with `http://` two apps can share. A browser on the other side needs `https://`; the tab says so.
