# Gửi tệp thẳng giữa hai máy

Ngày chốt: 29/12/2026. Người quyết: Claude, theo vai trò PM. Phần dưới đây viết bằng tiếng Anh vì dành cho người viết mã.

## Người dùng nhận được gì

- Chọn một hoặc nhiều tệp, chọn máy nhận, bấm gửi. Chỉ máy được chọn nhận tệp. Chép chữ và ảnh vẫn như cũ.
- Cùng mạng thì tệp đi thẳng, không qua máy chủ. Không nối thẳng được thì tệp đi qua máy chủ nếu không quá mức máy chủ cho phép. Quá mức thì app nói rõ vì sao và làm gì tiếp.
- Có tiến độ, tốc độ, nút hủy ở cả hai bên. Hủy hoặc lỗi thì không để lại tệp dở.
- Mạng đứt giữa chừng thì hai máy giữ phần đã nhận, chờ tối đa 10 phút rồi tự gửi tiếp. Cả hai máy và máy chủ cần bản 3.12.0.
- Gửi được cả thư mục, đủ các thư mục con, tối đa 20.000 tệp một lần. Cũng cần bản 3.12.0.
- Tệp tự lưu vào `Downloads/ClipCascade`, không đè tệp cũ, không tự mở. Có công tắc tắt nhận tệp.
- Bật mã hóa đầu cuối thì máy chủ không đọc được tên tệp lẫn nội dung.

Chưa có trong bản này: gửi từ trang web, bản dòng lệnh Linux.

## Why TCP and not the existing WebRTC mode

Direct mode's WebRTC holds a file in memory and the Python stack is slow: 6 MB did not get through a local loopback in 25 s
in a rough test, while AES-GCM over TCP moved 300 MB/s. Devices in one home, or joined by Tailscale or another VPN, can reach
each other by TCP. Everything else uses the server. No new library is needed.

## Server

Available in both server modes, whatever `CC_P2P_ENABLED` says. All paths need a signed-in session.

`GET /file-sharing` → `{"version":1,"relayLimitBytes":104857600}`. `relayLimitBytes` 0 means no relaying, -1 no limit.
Setting: `CC_FILE_RELAY_LIMIT_MiB`, default 100. The budgets for each day and month in SHARE.md, "Traffic", count here too. What the server keeps for devices that are off is in [HELD.md](HELD.md). An older server answers 404 or its sign-in page: clients then hide the
feature and say, where the person looks for it, that the server needs an update.

WebSocket `/filesharing` (same session cookie, origin rules and session revocation as the other sockets). It must **not** count
as a device in "connected devices", online users or the per-user clipboard connection limit; it has the same limit of its own.

Text frames, JSON, at most 64 KiB. Client → server:

- `{"type":"HELLO","version":1,"name":"Máy của Lan","kind":"windows"}` first, within 10 s, once. Kinds: windows, mac, linux,
  android. `"features":"resume folders"` says what the app can do beyond this version, see "Going on after a break" and "Folders".
  The server trims the name, removes control characters, cuts it at 64 characters, uses the kind when empty.
- `{"type":"MESSAGE","to":"<device id>","body":<any JSON>}`

Server → client:

- `{"type":"WELCOME","id":"<own device id>"}` in answer to HELLO. A fresh UUID for each connection.
- `{"type":"DEVICES","devices":[{"id","name","kind","features"}]}`: full snapshot of this user's devices, itself included, after each change.
- `{"type":"MESSAGE","from":"<device id>","body":...}`. `from` is set by the server.
- `{"type":"GONE","id":"<device id>"}` when a MESSAGE or a relay frame names a device that is not there.
- `{"type":"SIGNED_OUT","id":"<device id>"}` when the user has signed this device out from another one ([API.md](../../ClipCascade_Server/API.md), "Signed-in devices"). It comes before the DEVICES
  without it. Every transfer with that device ends at once, also a direct or a paused one. Older clients ignore it: they notice when the other side closes.
- `{"type":"RELAY_REFUSED","transfer":"<uuid>","limitBytes":N,"usedUp":"transfer|day|month"}` once, when a transfer passes the limit, or the budget of the account's day or of the server's month is used up. Its later frames are dropped.

Binary frames (relay): `target id (16 raw bytes) | transfer id (16 raw bytes) | sealed record`, at most 300 KiB. The server swaps
the target id for the sender's id and forwards. It keeps nothing on disk and nothing in the log beyond ids and sizes. One slow
receiver must not hold up other people: bounded buffer per connection (8 MiB), a connection that passes it is closed.
WebSocket ping every 40 s as in `/p2psignaling`; a client silent for 120 s is dropped.

## Bodies between devices

`K` is the existing shared key (`hashed_password`, 32 bytes) when end-to-end encryption is on.
Encryption on: `body = {"sealed": base64(nonce12 | ciphertext | tag16)}`, AES-256-GCM, key
`HKDF-SHA256(ikm=K, salt="", info="clipcascade files signal v1", 32)`, random nonce, AAD = UTF-8 of `<from id>|<to id>`.
Encryption off: the plain object. A device that gets the other form, or cannot open it, answers in plain
`{"op":"decline","transfer":null,"reason":"encryption"}` at most once per sender and 3 seconds.

- `{"op":"offer","transfer":"<uuid>","secret":base64(32 random bytes),"files":[{"name":"a.pdf","size":123}],"addresses":["192.168.1.5"],"port":50123}`
  1 to 500 files. `port` 0 when this side does not listen.
- `{"op":"accept","transfer":"<uuid>","addresses":[...],"port":50124}`
- `{"op":"decline","transfer":"<uuid>","reason":"off|busy|space|invalid"}`
- `{"op":"relay","transfer":"<uuid>"}` sender → receiver: no direct connection, records follow through the server.
- `{"op":"cancel","transfer":"<uuid>","reason":"user|error|space"}` either way, at any time.
- `{"op":"resume"|"resumed",…}`, and `"list"` in place of `files` in an offer: see "Going on after a break" and "Folders".

A device that is off gets no offer: what is for it waits on the server, see [HELD.md](HELD.md).

After a server connection is lost a device gets a new id. A running direct transfer goes on. A `cancel` for it also counts from a
new id: with encryption on when it opened as sealed, otherwise when the device list shows the same name and kind. Each side sends
its own cancel to the new id too. Queued transfers find the device again by name and kind when exactly one fits. An offer
that got no answer because the device or the server went away goes back to the queue and is made again, with a new id and secret, when
the device is back within 15 s. A device that quits needs this: it ends its transfers a moment before it leaves the list, and the next
one is offered in between.

A transfer id is used once; a second offer with a known id is ignored. One transfer at a time in each direction; another offer
is declined with `busy`, the sender's own next ones wait in its queue. No answer in 20 s: the sender gives up and says so.

## Direct connection

- Addresses: the device's own IPv4 (and non-link-local IPv6) addresses of interfaces that are up, no loopback, at most 8.
- Android always listens, on a random port, only from offer/accept until the connection is made or 10 s passed. A computer
  listens only when the other device is a computer too, so Windows shows its firewall question only when it matters.
- Each side connects to every address of the other at once (the emulator and firewalls work in one direction only).
  Connect only to private, link-local, unique-local or 100.64/10 addresses. Ports 1024 to 65535.
- Proof, both ways, before anything else is read: the connecting side sends `"CCFS1"(5 bytes) | transfer id (16) | role (1 byte: 1 sender,
  2 receiver) | HMAC-SHA256(secret, "connect" | transfer id | role)`; the listening side checks it in constant time and answers
  `HMAC-SHA256(secret, "accept" | transfer id | role of the connecting side)`. Wrong or late (3 s): close, log no secret, keep listening.
- The **sender** picks the first proven connection and closes the others. The receiver keeps all proven ones until one carries a record.
- None within 8 s of `accept`: total size within the server's relay limit → `relay`; otherwise `cancel` with `error`, and the app says
  the two devices could not reach each other, and to put them on the same Wi-Fi.

## Records

Key for each direction and way: `HKDF-SHA256(ikm=secret, salt=transfer id (16 raw bytes), info="clipcascade files <way> <direction> v1", 32)`,
way `tcp` or `relay`, direction `data` (sender → receiver) or `back`. With end-to-end encryption off the server knows the secret,
as it already sees everything else then.
Sealed record = AES-256-GCM(key, nonce = 4 zero bytes | 8-byte big-endian counter from 0, no AAD) = `ciphertext | tag16`.
The counter is not sent: a missing, repeated or changed record fails to open and ends the transfer.
On TCP each sealed record has a 4-byte big-endian length in front (17 to 262144+17). On the relay one frame is one record.

Plain record = 1 type byte + content:

| Type | Direction | Content |
|---|---|---|
| 1 file start | data | JSON `{"index":0}`, files in the offered order |
| 2 data | data | 1 to 262144 bytes |
| 3 file end | data | SHA-256 of the file, 32 bytes |
| 4 all sent | data | empty |
| 5 progress | back | 8-byte big-endian total of data bytes written, at least every 1 MiB and at each file end |
| 6 all saved | back | empty; only now the sender says "sent" |
| 7 list | data | JSON `[["path",size],…]`, before the first file of a folder |

The sender keeps at most 4 MiB of data and 2,000 files without progress. 30 s without any movement ends the transfer with a clear message,
or pauses it when it can go on later.
More bytes than the offered size, a wrong hash or a wrong order ends it as an error.

## Going on after a break

When both devices have the word `resume`, a transfer that is moving outlives its connection. Both sides close it and keep what they have for 10 minutes. The sender asks
`resume` with a fresh id for each try, the receiver answers `resumed` with the file and the bytes it has written, each with a proof from `secret`. The new connection, direct or through the server, uses the id of the try wherever the
first one used the transfer's id, so no key is used twice. The first record is `{"index":i,"offset":n}`. The hash at the end is still that of the whole file.
A device that is signed out does not come back: its own app ends everything, also what goes straight to another device, as soon as the server answers with its sign-in page, and the others end what they had with it on SIGNED_OUT.
A file that changed in between, a damaged record, no space, a cancel and quitting still end the transfer. Without the word everything is as described above. Every detail: [NEXT3.md](NEXT3.md), section 2.

## Folders

When the receiver has the word `folders`, the offer has `"files":[]` and `"list":{"count","bytes","name","folders"}`; the paths and sizes follow in records of type 7. Paths use `/`, at most 32 parts and
1,000 bytes; the receiver refuses the whole list when one could lead out of its folder or two could be the same file. It makes a new folder for each one that was chosen, with a free name, and never follows a link that lies there.
Empty folders, links and what cannot be read are left out. Every detail: [NEXT3.md](NEXT3.md), section 3.

## Saving

Names go through the app's existing rules for received files (no path, no reserved Windows names, bounded length). Data goes to a
hidden or `.part` file in the same place (for a folder: beside it), renamed only after the hash is right; a name in use gets ` (1)`. Free space is
checked before `accept`. Cancel, error, sign-out and quit remove the part file; a leftover from a crash is removed at the next start.
Files finished before a cancel stay. The sender opens a file only while sending it; a file that changed size meanwhile is an error.

## On Android from 3.12.0

The app says `"features":"resume folders"` and follows NEXT3.md, sections 1 to 3. Towards a device or through a server without these words everything above stays as it is. A third word, `pins`, is for pinned items (PINS.md), whose messages travel like those about files.
`held` says that files may wait for this login on the server ([HELD.md](HELD.md)).

- **Files** (`com/clipcascade/files`): `Transfers.kt` what both directions share, `Outgoing.kt`, `Incoming.kt`, `FilePaths.kt` the rules for paths, `FolderCount.kt` what is in a folder. Only the files that start with `Android` need a phone.
- **Network:** a default network callback closes the connections and asks the server for a new one at once, when the network goes and when it is another one. A connection that a transfer without `resume` needs is left alone.
  While a transfer waits, the sync service with its notification, the processor and the Wi-Fi lock stay on, for ten minutes at most.
- **Reading a folder:** one `DocumentsContract` query for each folder, on a thread of its own. The list stays on the native side; the screens get the name, the number and the size.
- **Saving a folder:** Android 10 and later with MediaStore and `RELATIVE_PATH`, Android 8 and 9 with `File`, a chosen folder with `DocumentsContract` and remembered folder addresses. The free name of the top folder is found once.
- **For others in the app:** `FilePaths.check(paths)` (names to save them under, numbered where two become the same here), `Storage.reserve(FilePaths.tops(paths))`, then `Storage.create("a/b/c.txt")` for each file; `folderOf("a")` is what "Mở thư mục" opens, `removeEmptyFolders()` for a transfer that ended early.

## Test vectors

`docs/v1/file_share_vectors.json` and, for going on and folders, `next3_vectors.json`, checked by the desktop and the Android tests.
