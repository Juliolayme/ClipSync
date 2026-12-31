# Khóa của tài khoản

Viết ngày 30/12/2026. **Bản cuối, đã có hai người phản biện độc lập** (mục 14). Máy chủ, trang web và app máy tính đã làm theo bản này. App Android làm riêng; chỉ chuyển tài khoản khi mọi máy đã có bản mới. Phần dưới viết bằng tiếng Anh vì dành cho người viết mã.

## Bạn cần biết gì

**Hiện nay** khóa mã hóa được tính thẳng từ mật khẩu, và lúc đăng nhập app gửi cho máy chủ một dạng rút gọn của mật khẩu rất dễ dò. Ai điều khiển máy chủ, hoặc nghe được đường mạng `http://`, có thể dò ra mật khẩu yếu rồi đọc nội dung bạn chép.

**Sau khi chuyển:**

- Mỗi tài khoản có một khóa ngẫu nhiên, không liên quan tới mật khẩu. Máy chủ chỉ giữ khóa đó trong một "hộp" mà mật khẩu của bạn mới mở được.
- Với người điều khiển máy chủ hoặc nghe đường mạng, dò mật khẩu chậm hơn hàng nghìn lần. Với người lấy được một bản chép cơ sở dữ liệu thì chỉ khó hơn hiện nay một chút, vì chỗ đó vốn đã khó dò.
- Máy chủ không sửa được và không chèn được nội dung giả. Nội dung ghi lại từ lần kết nối trước, gửi lại cũng bị bỏ.
- Nội dung luôn được mã hóa. Không còn công tắc tắt.

**Bạn phải làm gì:**

1. Sao lưu, cập nhật máy chủ, rồi cập nhật app trên **mọi** máy.
2. Trên một máy, bấm **Chuyển sang khóa mới…** ở khay hoặc ở màn hình chính, rồi đặt **mật khẩu mới**. Phải là mật khẩu mới, vì máy chủ và đường mạng đã thấy dạng dễ dò của mật khẩu cũ. App có nút tạo giúp một mật khẩu mạnh.
3. Trên các máy còn lại, đăng nhập một lần nữa bằng mật khẩu mới, hoặc quét mã QR để khỏi gõ.

App **không bao giờ tự chuyển**. Chưa bấm thì mọi thứ chạy như cũ, kể cả với máy dùng bản cũ. Chuyển rồi thì máy dùng bản cũ sẽ báo **sai mật khẩu** dù bạn gõ đúng. Mình không sửa được câu báo đó vì nó nằm trong app cũ. Gặp vậy thì cập nhật app, đừng gõ lại nhiều lần.

**Những lúc cần nhớ:**

| Chuyện gì | Điều xảy ra |
|---|---|
| Đổi mật khẩu | Mọi máy bị đăng xuất, tài khoản có khóa mới. Đăng nhập lại từng máy |
| Mất một máy | **Đổi mật khẩu** trên trang web. Chỉ bấm "Đăng xuất máy này" thì chưa đủ, vì máy đó còn giữ khóa |
| Quên mật khẩu | Người quản lý máy chủ đặt mật khẩu mới. **Không mất gì**, vì lịch sử, mẫu câu và tệp nằm trên từng máy, có khóa riêng |
| Người quản lý quên mật khẩu của chính mình | Chạy lệnh `dat-lai-mat-khau` ngay trên máy chủ, lúc máy chủ đang tắt. Mọi người phải đăng nhập lại |
| Khôi phục máy chủ từ bản sao lưu | Mật khẩu trở về lúc sao lưu. Nếu sau lúc đó bạn từng đổi mật khẩu thì hãy đổi lần nữa, nhất là khi từng mất máy. App nhận ra khóa cũ và tự nhắc |
| Mất hết các máy | Đăng nhập trên máy mới như thường. Lịch sử trên máy đã mất thì không lấy lại được, giống hiện nay |

**Điều cách mới không làm được:** mật khẩu ngắn hoặc phổ biến vẫn có thể bị dò. Vì vậy mật khẩu mới cần ít nhất 10 ký tự và không nằm trong danh sách hay gặp. Máy chủ vẫn biết bạn gửi lúc nào, loại gì, nặng bao nhiêu. Trang web do chính máy chủ đưa ra, nên gõ mật khẩu trên trang là tin máy chủ đó.

**Hai thứ mất đi ở tài khoản đã chuyển:** công tắc tắt mã hóa, và ô gửi chữ trên trang web. Ô này vốn chỉ tới được máy đã tắt mã hóa. Trang nào có mục Chia sẻ thì dùng mục đó thay.

---

## 0. How to read this

"v 1" is an account as it is today, "v 2" one that has moved. Everything in sections 3 to 7 is about v 2 accounts only. **For a v 1 account an app does in every respect what it does today**, except for the line that offers to move and the question of section 6, step 3.

`HKDF(k, info)` is HKDF-SHA256 with an empty salt and 32 bytes of output, as in LINK.md. `b64u` is base64url without padding. A reader takes a value only if it has exactly the length given here and writing it again gives the same letters (so no bits may be left over at the end). Numbers in packets are big-endian. All fixed texts are ASCII. A `keyId` is compared as its 11 letters.

| Value | Bytes | b64u letters |
|---|---|---|
| `salt` | 16 | 22 |
| `keyId` | 8 | 11 |
| `wrapped` | 60 | 80 |
| `proof` | `"v2."` and 32 | 46 with `v2.` |
| name of a connection (`session`) | 16 | 22 |
| P-256 public key, `04` x y | 65 | 87 |

The calculations stand once more, runnable, in `ClipCascade_Desktop/src/tests/keys_reference.py`; `fake_key_server.py` beside it answers like the server of section 4.

## 1. What the code does today

Read on 30 December 2026 at `4b29576`.

| Part | Fact |
|---|---|
| Key | `PBKDF2-HMAC-SHA256(password, salt = username + password + "extra text", 664,937 rounds)`: `cipher_manager.py hash_password`, `App.js deriveKey` |
| Sign-in | The form field `password` is `sha3_512(password)` in hex, **the fast form**. The server keeps `bcrypt` of it. Whoever sees one sign-in tests guesses at the speed of one SHA3 |
| Packets | AES-256-GCM, random nonce, **no associated data**. In CCB1 `encrypted`, `type` and `metadata` are outside |
| Plain text | A device with `cipher_enabled` off sends and accepts readable content. The page sends only readable text |
| Replay | A packet recorded a year ago is accepted while the password is the same |
| Files between two devices | Signals sealed with `HKDF(key, "clipcascade files signal v1")`, bound to ids that the **server** picks |
| History, snippets | A key of each device's own. Not touched by any of this |
| Offline devices | Get nothing later (D72). Every packet is for devices that are connected now |
| Database | The H2 file has a password that stands in `application.properties` |

Two consequences decide most of what follows. **The account's key protects only what is on its way.** Losing it loses nothing, so there is no recovery code, and making a new key is always safe. **Every packet has receivers that are connected**, so they can say what is fresh. No clock and no lasting counter is needed.

## 2. Who should be kept out

1. Somebody with a copy of the database.
2. Somebody who listens to or changes an `http://` line.
3. A server that is dishonest, on its own or together with a device that was removed.

Not covered: a program that runs as the person on a device, a person with an unlocked device, traffic recorded under a key that becomes known later, and somebody who stops the service. What is left to a dishonest server is in section 11.

## 3. Keys and passwords

```
K        32 random bytes from the system's generator           the account's key
keyId    first 8 bytes of HKDF(K, "clipcascade v2 key id")      public
sealKey  HKDF(K, "clipcascade v2 sealed")                       for section 5

salt     16 random bytes, new with every password; rounds       kept by the server, public
M        PBKDF2-HMAC-SHA256(NFC(password) as UTF-8, salt, rounds, 32 bytes)
proof    "v2." + b64u(HKDF(M, "clipcascade v2 sign-in"))        goes to the server
openKey  HKDF(M, "clipcascade v2 open")                         never leaves the device

wrapped  nonce12 | AES-256-GCM(openKey, nonce, K, AAD = "clipcascade account key v2" | keyId) | tag16      60 bytes
```

- **Rounds:** 1,000,000 for new passwords. An app and the server accept whole numbers from 1,000,000 to 2,000,000 and nothing else, and a salt of exactly 16 bytes. `refusedSettings` in the vectors has the cases. *Open until step 4 of section 13: the time on a real phone with Android 8. If it is much more than a minute, the two numbers change before anybody can move.*
- **Opening a box:** decrypt, then work out the `keyId` of what came out and compare it. Both failures are "does not open".
- `M` takes long, so an app works it out once for a typed password and a salt, keeps it in memory for retries, and forgets it with the password when the sign-in or the move has ended.
- **PBKDF2 on Android:** the system's class takes characters. Whatever is used, the Vietnamese vectors decide.
- The name is not part of anything, so renaming an account needs no new key.
- **Letters with marks:** NFC makes `mật khẩu` the same on every keyboard. Spaces stay. This is for v 2 only: a v 1 password is sent as typed, as today.

**A new password** (moving, changing, a new account, the administrator's forms, on the page also for v 1 accounts) has to pass this, in this order, counted in code points after NFC:

| Word in the vectors | Rule | Text |
|---|---|---|
| `characters` | It can be written as UTF-8 (no half of a surrogate pair) | T21 |
| `short` | At least 10 | T22 |
| `long` | At most 200 | T23 |
| `common` | With A to Z made small it is not a line of `docs/v1/common_passwords.txt` | T24 |

The list has fewer than 5,000 lines, is made by `scripts/v1/common_passwords.py`, and each app ships a copy. A test compares the copy.

It is typed twice and can be shown. Every such form has a button that fills in **a generated password**: 16 signs from `abcdefghjkmnpqrstuvwxyz23456789`, for each a random byte is taken, 248 and above thrown away, the rest modulo 31. The form then shows it, and says to write it down or to add other devices by QR. When a typed new password has anything outside `!` to `~` other than single spaces inside (a mark, an outer space, a control sign), a line warns without refusing (T25; `warned` in the vectors, looked at only when nothing refused). Existing passwords stay as they are and are never checked.

**What an attacker gets.** One fast graphics card tries in the order of 10,000 passwords a second against `proof` or a box (estimated from published benchmarks, not measured), against a thousand million a second for the fast form. With a copy of the database each try costs a bcrypt of cost 12 on top, so about 1,000 a second; against today's database it is about 1,400.

## 4. Server

New tables, made by `schema.sql`. `users` stays as it is, so an older server still starts with this database.

```
account_protection(username PK, salt, rounds, verifier, key_id NULL, box_salt NULL, wrapped_key NULL)
server_secret(id PK, secret)                       one row, 32 random bytes as b64u
```

`users.password` holds `bcrypt(proof)`, cost 12, for a v 2 account and `bcrypt(fast form)` for a v 1 account. `verifier` is a copy of that very text. **An account is v 2 exactly when it has a row whose `verifier` equals its `users.password`.** So a row that an older server left behind, by changing a password or making a name again, counts for nothing, and the account is v 1 as that server meant it.

**The box at rest.** `wrapped_key` is not `wrapped` but `b64u(nonce12 | AES-256-GCM(restKey, nonce, wrapped, AAD = "clipcascade v2 box at rest" | keyId) | tag16)`, 118 letters, with `restKey = HKDF(BCrypt.hashpw(proof, box_salt), "clipcascade v2 box at rest")`. `box_salt` is a bcrypt salt of its own, `$2b$12$` and 22 letters; the input of HKDF is the whole text of 60 letters that bcrypt gives. So a copy of the database is not easier to attack through the box than through the verifier.

Passwords are checked and worked out before anything is locked. Then one transaction locks the row of `users`, compares `users.password` with what was checked, and writes both tables. Whoever comes second is told so. Sessions are ended after that transaction. A sign-in reads `users.password` before it checks the password and once more when its session is stored, and ends itself if the two differ, so no login with the old password is left. Renaming and deleting a user take the row along. Neither proofs nor boxes go to the log.

### Answers

Bodies are JSON of at most 8 KiB, `Content-Type: application/json`, answers are `no-store`. Every request other than GET carries `X-CSRF-TOKEN` from `GET /csrf-token`. An answer of 4xx has `{"reason":"…"}`:

| Status | `reason` | Meaning |
|---|---|---|
| 400 | `badSettings` | A field is missing or malformed, or the rounds are not accepted |
| 400 | `defaultPassword` | The new password is `admin123`, for the administrator |
| 400 | `reloadPage` | The old form for a v 2 account, or the new form for a new account while that is off |
| 403 | `wrongPassword` | The proof or the current password is wrong |
| 409 | `notMoved` | The account is v 1 |
| 409 | `moved` | The account is v 2 already |
| 409 | `replaced` | Another device was first |
| 429 | `wait` | Also `"minutes":n`, at least 1, and `Retry-After` in seconds |

**An answer without a `reason` never says anything about the password.** A redirect to `/login`, 401, or 403 without a `reason`: get `/csrf-token` anew and repeat once; if that leads to `/login` or the answer is the same again, the session has ended. Everything else: a connection or server error, with today's texts. Requests under `/account-key`, `/sign-in-parameters` and `/account-protection` wait **30 s** for an answer.

**The limit** counts wrong proofs only, for each login: the fifth within 15 minutes and everything after it gets 429 until the first one is 15 minutes old. A right one starts the count again. A login made with a QR code counts together with the login that made the code, so a lost phone cannot use up anybody's tries but its own, nor get new ones. It covers `/account-key/open`, `/account-key`, `/account-key/move` and `/update-password`.

### `GET /sign-in-parameters?username=lan`

Public, makes no session, 60 a minute for each address, then 429 `wait`. The name is trimmed, capital letters count, as for `/login`.

```
200 {"v":1}
200 {"v":2,"salt":"AAECAwQFBgcICQoLDA0ODw","rounds":1000000}
```

A name that does not exist gets v 2 with 1,000,000 rounds and the first 16 bytes of `HMAC-SHA256(server_secret, name)` as its salt, the same each time. An account that has not moved can be told from both; that ends when it moves. So **v 2 in this answer alone never means that an account exists or has moved.**

`GET /sign-in-parameters/new-account`, for the page: `{"v":1}`, or `{"v":2,"rounds":1000000}` when new accounts start as v 2.

### `POST /login`

As today: the form with `_csrf`, `username`, `password`. A v 2 app sends `proof` as `password`. A `password` of 128 small hex digits for a name whose parameters say v 2 can never be right. It is answered like a wrong one but does not count towards the lock, since nothing was guessed.

### `GET /account-protection`, for a session

```
200 {"v":1,"keyId":null}
200 {"v":2,"keyId":"Nwix7FSfz74"}        keyId null: no device has made a key since the last new password
```

### `POST /account-key/open`

```
{"proof":"v2.KPQv…"}
200 {"keyId":"Nwix7FSfz74","wrapped":"BwgJCgsM…"}        both null when there is no key yet
403 wrongPassword · 409 notMoved · 400 badSettings · 429 wait
```

### `POST /account-key`

```
{"proof":"v2.KPQv…","replaces":null,"keyId":"Nwix7FSfz74","wrapped":"BwgJCgsM…"}
204        `replaces` is the keyId that is there now, null for none
409 replaced · 409 notMoved · 403 wrongPassword · 400 badSettings · 429 wait
```

Replacing a key that exists ends all other sessions of the account.

### `POST /account-key/move`

```
{"currentPassword":"<fast form of the present password, 128 small hex digits>",
 "salt":"AAEC…","rounds":1000000,"proof":"v2.KPQv…","keyId":"Nwix7FSfz74","wrapped":"BwgJCgsM…"}
204        moved. All other sessions of the account and every open QR code have ended. The asking session stays
409 moved · 403 wrongPassword · 400 badSettings · 400 defaultPassword · 429 wait
```

`moved` is answered before the password is looked at. The server cannot see whether the new password is the present one, so the app refuses that (T20).

### Passwords

`PUT /update-password`:

```
v 1 {"currentPassword":"<fast form>","newPassword":"<fast form>"}                       as today, with today's texts. Stays v 1
v 2 {"currentPassword":"v2.…","salt":"…","rounds":1000000,"newPassword":"v2.…"}
200 "Password updated successfully"        all sessions have ended, also this one. There is no key now
v 2: 403 wrongPassword · 400 badSettings · 400 defaultPassword · 400 reloadPage (no salt) · 409 notMoved (a salt, account is v 1) · 429 wait
```

`PUT /admin/update-user-password` is the same with `username` in place of `currentPassword` and without its limit. An account stays what it is, v 1 or v 2.

`POST /signup` (form) and `POST /admin/register-user` (JSON) with `salt` and `rounds` and a `proof` as `password` make a v 2 account, without them a v 1 account as today. The first form is off until all three apps can do v 2: `CC_NEW_ACCOUNTS_WITH_OWN_KEY`, default `false`; while it is off it gets 400 `reloadPage`. The first administrator is always made in the v 1 form.

For the administrator the server works out the proof of `admin123` with the new salt and refuses it, so PRE-01 stays closed.

### Packets

`/clipbinary` for a v 2 account passes on only what has `"sealed":2` and the form of section 5, and for a v 1 account nothing that has `sealed`. `/app/cliptext` passes on nothing for a v 2 account. What is not passed on is dropped without an answer.

A `session` name is taken from the STOMP header `x-clipcascade-session` of CONNECT and from `"session"` in `HELLO`, and given out as `"session"` of each entry in the list of recipients (pushed and `GET /clipbinary/recipients`) and in `DEVICES`. Absent when a device has none or it is malformed.

```
{"id":"3f2c…","binary":true,"session":"ISIjJCUmJygpKissLS4vMA"}
{"id":"6f96…","name":"Máy của Lan","kind":"windows","session":"ISIjJCUmJygpKissLS4vMA"}
```

### The administrator's own password

`java -jar ClipCascade-Server-JRE_21.jar reset-admin-password`, in the folder where the server runs and with its settings, while it is stopped. It opens no port. It gives the one administrator a generated password in the v 1 form, prints it once, removes the row in `account_protection`, and ends all logins of everybody. H2 lets only one program open the file, so it stops when the server is running. The kits have it as `dat-lai-mat-khau.bat` and `sudo ./dat-lai-mat-khau.sh`. `end-all-logins` instead of `reset-admin-password` does only the last part; `khoi-phuc.sh` runs it after every restore.

## 5. Packets

One form for clipboard content in both modes and for the signals of file sharing:

```
version    1   2
kind       1   1 text, 2 image, 3 files, 16 message about files
keyId      8
sender    16   what the sending device calls itself on this connection
number     8   1, 2, 3 … of this sender, at most 2^53-1
count      2   1 to 256
receivers 16 each
nonce     12   random
content        AES-256-GCM(sealKey, nonce), then the tag, 16
```

Associated data: `"clipcascade sealed v2"` and everything before the nonce.

**Clipboard, through the server:** STOMP `SEND /app/clipbinary` with the header `x-clipcascade-recipients` as today (the `id`s of the receivers whose names are in the packet). The body is CCB1 as today: `"CCB1" | 4 bytes length | outer header | packet`. The outer header is `{"type":"text","metadata":{"contentSizeBytes":13},"encrypted":true,"sealed":2}`; there is no length of a nonce in front of the packet. It is for the server and is not trusted: after opening, the size is checked again and `type` must be the kind of the packet. The content is CCB1 content as today, with a header of up to **512 KiB** instead of 64 KiB for files. The older JSON form is never used. The whole frame may be twice `/max-size`, as today.

**Clipboard, directly between devices:** the same packet, one for all receivers. It is sealed first and cut into pieces after that, each with an outer header that has today's fields and `"sealed":2`.

**Messages about files:** the content is the JSON of FILE_SHARE.md, `kind` 16, exactly one receiver. The body on `/filesharing` is `{"sealed2":"<b64u of the packet>"}`. The answer in plain when something does not open is gone. The secret for the records of a file is inside, so the records stay as they are.

**Names of connections.** A device makes 16 random bytes for each connection to `/clipsocket`, for each connection to `/p2psignaling` with its data channels, and for each connection to `/filesharing`. It says them in the STOMP header `x-clipcascade-session`; as `"session"` beside `capabilities` in the first message on each data channel, sent as soon as the channel opens, and in each later one; and in `HELLO`. **A name, its counter for sending and its table of numbers received begin and end together.** The table is never shortened: at 4,096 senders the device connects anew.

**Sending.** Receivers are the entries with a name, other than the own one, at most 256. None: nothing is sent. Directly, content waits up to 2 s for the names of channels that are open, then goes to those that have one and the rest is noted in the log. **Taking the number and handing the packet to the connection happen under one lock**, one for each connection, so that numbers leave in order. A packet that is given up after that leaves a gap, which is fine.

**Receiving,** in this order, with the words of the test vectors:

1. Not the form above, number 0 or above 2^53-1, count 0 or above 256, shorter than list, nonce and tag → `form`
2. Not the kind that is expected here → `kind`
3. Another `keyId` → `otherKey`
4. Own name as sender → `own`
5. Own name not among the receivers → `notForUs`
6. Number not above the last accepted one of this sender (0 at first) → `old`
7. Does not open → `changed`

The number is noted only after opening, and compared once more under the same lock. Everything readable, and everything in an older form, is dropped as `form`. Only `otherKey` is told to the person, once for each connection (T10). The others are counted in the log without content.

What this gives: a packet from before a device connected does not carry its present name, so it is dropped, also by a new device and after a reinstall, without anything stored. Within a connection each number counts once and only upwards. **An older text never replaces a newer one of the same sender**; between two senders the order is the server's. A wrong clock, a device that was offline: nothing to repair. A packet sent while its receiver reconnects is lost, as today.

Random nonces are safe for 2^32 packets with one key, far more than people copy.

## 6. Signing in

**What a device keeps.**

| Where | What | Ends with |
|---|---|---|
| Credential store or Android keystore, in **new** fields: `accountKey` (K), `accountKeyId`, `accountCookie` | The login of a v 2 account. The older `hashed_password`, `cookie` and `password` are emptied, so that an older app put back on this device asks for a sign-in instead of sending what nobody can read | Signing out, or an ended session |
| Settings file, `accountNotes`: `{"<username>":{"v":2,"replaced":["<keyId>",…]}}` | For each name, whatever the address: the highest `v` a sign-in here ever had, and the last 20 replaced keyIds | Never by itself. At most 100 names, then a v 1 name goes first |

Not secret and not kept: salt and rounds. "Extra encryption text", rounds and the encryption switch stay stored but hidden, because a v 1 account needs them again. A login that is there when this version starts for the first time makes a note with `"v":1`.

A keyId is **replaced** when this device had it and then, at the same address, got another one or made one. An older app that finds `accountNotes` leaves it alone.

Readings for what this left open, chosen on Android and free for others to share:

- To notice that at a sign-in after signing out, the note of a name also has `"keys":{"<server address>":"<keyId>"}`, the last keyId at each address, at most 8. An app that finds a note without it takes it as empty.
- Android has no `accountCookie`. The session stays where it always was, in Android's own cookies, because an older version cannot be installed over a newer one without erasing all of this.
- `accountKeyId` stays after a login has ended by itself, while `K` is gone. So the app keeps saying T9 after a restart, until somebody signs in or out.

**With a password:**

1. **Ask.** `GET /sign-in-parameters?username=…`, redirects not followed.

   | Answer | Means |
   |---|---|
   | 200 with an object where `v` is the number 1 | v 1 |
   | 200 with `v` 2 and accepted settings | v 2 |
   | A redirect to the same scheme, host and port, path `<server>/login`, and that page answers 200 with an `<input name="_csrf">` | An older server, so v 1 |
   | A redirect to the same place with `https://` in place of `http://` | Take that address over and ask again, as today |
   | 429 | T31 |
   | Anything else: 404, 5xx, no answer, another page, `v` 3, refused settings | A connection or server error, with today's texts. **Nothing is sent** |

2. **v 2:** work out `M` (T8 while it takes longer than a second), `POST /login` with `proof`. On `/login?error` it is wrong, as today. Then steps 4 to 6.
3. **v 1:** does the note say `"v":2`? Then ask T11 and go on only after a clear yes, each time. Otherwise, is the address `http://`, not `localhost`, `127.*` or `[::1]`, and there is no note for this name? Then ask T12 once **before** the fast form is sent. After that everything as today; the note is made after a sign-in that worked. The rest of this section is not for v 1.
4. `POST /account-key/open` with the same proof. `keyId` null: make `K`, box it, `POST /account-key` with `replaces: null`; 409 `replaced` means that another device was first, so open again. 403 `wrongPassword` means that the password was changed just now: begin again. `notMoved`: the server was put back this moment, begin again.
5. **Is the `keyId` one of the replaced ones?** Then a backup has brought back an old key, which a lost device may still have. Say T13 and ask for a new password (the form of section 8 without the present password, which has just been typed). `PUT /update-password` in the v 2 form, then begin again with the new password. Closing the form ends the sign-in and signs out.
6. A box that does not open: T14, with **Tạo khóa mới**: a new `K`, `POST /account-key` with `replaces` the keyId that is there. Nothing is lost. It keeps out a removed device, but not a server that guesses the password: for that only a new password helps.
7. Save key, keyId and cookie in one step, make the note, forget the password, `M` and `openKey`. Then connect.

**At every connection,** new or again, before the clipboard is watched or anything is sent: `GET /account-protection`.

| Answer | Login saved as v 1 | Login saved as v 2 |
|---|---|---|
| `v` 1 | go on; section 8 may be offered | stop, T9 |
| `v` 2 with the saved keyId | stop, T9 | go on |
| `v` 2 with another keyId or null | stop, T9 | stop, T9 |
| 404, or a redirect to `/login` while `GET /server-mode` still answers 200: an older server | go on as today | stop, T15 |
| A redirect to `/login`, and `/server-mode` too | signed out, as today | signed out, as today |
| Anything else | Not known. Nothing is sent; try again like after a lost connection | the same |

"Stop" means: nothing is sent and nothing received is shown, the tray and the first screen say it all the time, and the button leads to signing in. **When a login ends, for whatever reason, or the key changes, an app first closes all direct connections**, data channels and transfers, then forgets `K`.

**With the QR code:** LINK.md, content v 2. The phone saves `K`, `keyId` and the cookie and makes the note as in step 7, and does the check of step 5. It has no password to change, so on a replaced key it shows T13, signs out and leaves the rest to a device with a keyboard. A phone whose note says `"v":2` for this name refuses content v 1 (T16). A computer with a v 2 login shows codes with content v 2, one with a v 1 login codes with content v 1.

**Signing out** by the person deletes `K`. The notes stay.

## 7. New password, lost device, forgotten password

They are one thing: **a new password always means a new key.** Changing it removes the box and ends all sessions. The first device that signs in with it makes `K`, the others open its box. A removed device has the old `K`, and nothing is sealed with that any more.

- This works from the page without the page ever holding a key, also on `http://`.
- "Đăng xuất máy này" in the list of devices ends one session. Then the server gives that device nothing more, but it still has `K`. The text beside it says to change the password against a device in wrong hands.
- The page refuses the present password as the new one.
- **After a restored backup** the password, the box and the sessions are those of the backup. So all sessions are deleted at every restore (`khoi-phuc.sh` does it; at home the guide says how), devices ask for a new password when they are offered a replaced key, and the guide says to change passwords. A device that is new cannot know and signs in with the old key.

## 8. Moving over

Only when a person says so. **While the account is v 1 and `GET /account-protection` answers, the line "Chuyển sang khóa mới…" (T1) is always there:** in the tray menu, on the phone's first screen under the state, and in both settings. It opens T2 with three fields: present password, new password, new password again. The terminal app on Linux has the same as an English question with the menu.

1. The fields are checked here: the rules of section 3, both the same, and not the present password (compared as typed and after NFC). Nothing is sent before that.
2. Make salt and `K`, work out `M` (T8), box `K`, `POST /account-key/move`.
3. 204: close direct connections, save as in section 6 step 7, connect anew, T6.
4. `wrongPassword`: at the first field, T19. `defaultPassword`: T24. `wait`: T31. `moved`, **and every answer that is not clear** (none, 5xx, a page, an ended session): ask `/sign-in-parameters` again.
   - v 2 with the salt made in step 2: the move worked. Sign in with the same proof, from step 2 of section 6.
   - v 2 with another salt: T7, and the sign-in form.
   - v 1: it did not work, today's text for a connection error. The next try uses the same salt, `K` and `M`.
   - No answer: say that it is not known yet, and ask again when the person presses the button.
     On Android: "Chưa có câu trả lời nên chưa biết đã xong hay chưa. Kiểm tra mạng rồi bấm lại." / "No answer came, so it is not known yet whether this has worked. Check your connection, then press the button again."

If the app dies after the server has moved and before it has saved, `GET /account-protection` finds it at the next start (T9).

Nothing on the devices is converted: history (pinned items too), snippets, received files and settings have nothing to do with this key.

| | Account not moved | Account moved |
|---|---|---|
| Older server | As today, all versions | Only after putting back an older server. New apps say T15 and do not sync. Nobody can sign in with a password until it is set again. **Restore the database from before the update as well**, or run `reset-admin-password` before going back and give the others new passwords after it |
| New server, app from before this design (3.11.0, 3.12.0) | As today, also together with new apps | Signed out at the move. Typing the right password gives "Sai tên đăng nhập hoặc mật khẩu". Scanning a new code says "Không đọc được mã này. Cập nhật ClipCascade…", which is right |
| New server, new app | As today, with the line that offers to move | Sections 5 to 7 |
| Page of the new server | As today; a new password has to pass section 3 | Signs in with v 2. No field for sending text |

An older app that is asked for the password after the move sends its fast form of the **new** password once more, and with that gives a dishonest server or line what the move was for. That is why the text says to update first, and the guide says to change the password again after it happened on an `http://` line.

## 9. Encryption off, and the page

**Encryption off is removed for v 2 accounts.** The apps send nothing readable and drop everything readable, whatever the setting said before. For v 1 accounts it stays, and tray and first screen say all the time that what is copied can be read by the server (T18).

**The page** gets no key: its code comes from the server, so a key in it would only look like protection. It signs in, changes passwords and shows devices. For a v 2 account the field for sending text goes. In its place a line leads to Share **where Share works** (it is on, and the page is on `https://` or localhost), and elsewhere it only says why (T41, T42). Its own connection has no name, so it is sent nothing; the log of messages is hidden too.

The page has no `crypto.subtle` on `http://` addresses other than localhost. There it uses PBKDF2, HMAC and SHA-256 written in plain JavaScript (`assets/js/keys.js`), checked with the same vectors. It needs no AES.

## 10. Texts

`{…}` is filled in. Apps use the words of DESIGN.md for buttons that exist already.

| | Where | Vietnamese | English |
|---|---|---|---|
| T1 | Line | Chuyển sang khóa mới… | Change to the new key… |
| T2 | Question | **Chuyển sang khóa mới?** Nội dung bạn chép sẽ được bảo vệ tốt hơn, và bạn đặt một mật khẩu mới. Các máy khác sẽ bị đăng xuất và phải đăng nhập lại một lần. Hãy cập nhật app trên các máy đó trước, vì bản cũ sẽ báo sai mật khẩu dù bạn gõ đúng. Trang web sẽ không còn ô gửi chữ, và không tắt mã hóa được nữa. Lịch sử và tệp vẫn còn nguyên. | **Change to the new key?** What you copy will be better protected, and you set a new password. Your other devices will be signed out and need to sign in once more. Update the app on them first, because older versions will say that the password is wrong even when it is right. The web page will no longer have a box for sending text, and encryption can no longer be turned off. Your history and files stay as they are. |
| T3 | Fields | Mật khẩu hiện tại · Mật khẩu mới · Gõ lại mật khẩu mới | Current password · New password · New password again |
| T4 | Generated | Tạo mật khẩu giúp mình. Sau khi bấm: Hãy ghi mật khẩu này lại. Trên điện thoại, bạn quét mã QR thì không phải gõ. | Make a password for me. Afterwards: Write this password down. On a phone you can scan the QR code instead of typing. |
| T5 | Buttons | **Chuyển ngay** · **Để sau** | **Change now** · **Later** |
| T6 | Done | Tài khoản đã dùng khóa mới. Bạn đăng nhập lại trên các máy khác nhé. | Your account uses the new key. Please sign in again on your other devices. |
| T7 | Another was first | Một máy khác vừa chuyển tài khoản. Đăng nhập bằng mật khẩu đã đặt trên máy đó. | Another device has just changed your account. Sign in with the password that was set there. |
| T8 | Waiting | Đang tạo khóa. Máy cũ có thể mất khoảng một phút, đừng đóng app. On the page: Đợi một chút nhé. Máy cũ có thể mất khoảng một phút. | Making the key. An older device can take about a minute. Keep the app open. On the page: Just a moment. An older device can take about a minute. |
| T9 | Stopped | Bạn cần đăng nhập lại. Mật khẩu hoặc khóa của tài khoản đã đổi, nên máy này tạm ngừng đồng bộ. | You need to sign in again. The password or the key of your account has changed, so this device has stopped syncing. |
| T10 | Other key | Máy kia đang dùng khóa khác nên chưa đọc được nội dung. Bạn đăng xuất rồi đăng nhập lại trên máy đó. | The other device uses a different key, so its content cannot be read. Sign out and in again on that device. |
| T11 | v 1 again | Máy này từng dùng khóa mới với tên đăng nhập này, nhưng máy chủ lại nói tài khoản dùng cách cũ. Chỉ tiếp tục nếu đây là một máy chủ khác, hoặc máy chủ vừa được khôi phục hay vừa đặt lại mật khẩu. Hãy dùng mật khẩu của lúc sao lưu. Mật khẩu đặt sau đó không còn đúng. | This device has used the new key with this username, but the server now says that the account uses the old way. Go on only if this is another server, or if the server was just restored or its password was just reset. Use the password from the time of the backup. One that was set later is no longer right. |
| T12 | First time on http | Máy chủ nói tài khoản này dùng cách đăng nhập cũ. Địa chỉ này là http://, nên người khác trong cùng mạng có thể giả câu trả lời đó để dò mật khẩu. Nếu bạn đã chuyển tài khoản sang khóa mới thì đừng tiếp tục. | The server says that this account uses the old way to sign in. This is an http:// address, so somebody on the same network could fake that answer to guess your password. If you have changed your account to the new key, do not go on. |
| T12b | Buttons of T11, T12 | **Vẫn đăng nhập** · **Hủy** | **Sign in anyway** · **Cancel** |
| T13 | Replaced key | Máy chủ đang dùng lại một khóa cũ, có thể vì vừa được khôi phục từ bản sao lưu. Hãy đặt mật khẩu mới để máy đã mất hoặc đã bỏ không đọc được nội dung của bạn. | The server is using an old key again, perhaps because it was restored from a backup. Set a new password, so that a device you lost or removed cannot read what you copy. |
| T14 | Box does not open | Mật khẩu đúng, nhưng không mở được khóa của tài khoản trên máy chủ. Bạn có thể tạo khóa mới. Không mất dữ liệu nào, chỉ cần đăng nhập lại trên các máy khác. **Tạo khóa mới** | Your password is right, but the account's key on the server cannot be opened. You can make a new key. No data is lost; your other devices only need to sign in again. **Make a new key** |
| T15 | Older server | Máy chủ này đang chạy bản cũ, chưa hiểu khóa mới của tài khoản. Hãy cập nhật máy chủ. | This server runs an older version that does not know your account's new key. Update the server. |
| T16 | Old code | Tài khoản này đã dùng khóa mới, nhưng mã này theo cách cũ. Hãy cập nhật ClipCascade trên máy tính, hoặc đăng nhập bằng mật khẩu. | This account uses the new key, but this code was made the old way. Update ClipCascade on the computer, or sign in with your password. |
| T17 | Not moved, in settings | Tài khoản này còn dùng cách bảo vệ cũ. | This account still uses the old protection. |
| T18 | Encryption off | Không mã hóa: máy chủ đọc được nội dung bạn chép. | Not encrypted: the server can read what you copy. |
| T19 | Field | Mật khẩu hiện tại chưa đúng. Hãy gõ lại. | The current password is wrong. Type it again. |
| T20 | Field | Hãy chọn mật khẩu khác với mật khẩu hiện tại. | Choose a password that differs from the current one. |
| T21 | Field | Mật khẩu có ký tự không dùng được. | This password has a character that cannot be used. |
| T22 | Field | Cần ít nhất 10 ký tự. | Use at least 10 characters. |
| T23 | Field | Nhiều nhất 200 ký tự. | Use at most 200 characters. |
| T24 | Field | Mật khẩu này hay gặp nên dễ bị đoán. Hãy chọn mật khẩu khác. | This password is common and easy to guess. Choose another one. |
| T25 | Warning | Mật khẩu có dấu hoặc dấu cách ở đầu, cuối dễ gõ nhầm trên máy khác. | A password with accents, or with a space at either end, is easy to mistype on another device. |
| T26 | Field | Hai mật khẩu không giống nhau. Hãy gõ lại. | The two passwords are different. Type them again. |
| T31 | 429 | Bạn đã thử sai quá nhiều lần. Thử lại sau {minutes} phút. For `/sign-in-parameters`: Mạng này vừa hỏi quá nhiều lần. Thử lại sau một phút. | Too many wrong tries. Try again in {minutes} min. For `/sign-in-parameters`: This network has asked too often. Try again in a minute. |
| T41 | Page, Share works | Tài khoản này luôn mã hóa, và trang web không giữ khóa của bạn, nên không gửi chữ từ đây được. Dùng **Chia sẻ** để gửi cho máy khác. | This account is always encrypted and this page does not have your key, so text cannot be sent from here. Use **Share** to send to another device. |
| T42 | Page, elsewhere | The first sentence of T41 | The first sentence of T41 |
| T43 | Page, new account | Tài khoản này cần app ClipCascade từ bản {version}. Bản cũ sẽ báo sai mật khẩu. | This account needs the ClipCascade app from version {version} on. Older versions will say that the password is wrong. |

## 11. What a dishonest server can still do

- Guess the password from `proof` or the box, slowly, and then read everything under that key, also what it recorded before. Making a new key with the same password does not change that, a new password does.
- Tell a device that never saw the account that it is v 1. On `https://` nobody asks, on `http://` T12 asks. Whoever goes on gives it the fast form.
- Get the fast form of the new password from an older app in which somebody types it.
- Take the password when it is typed on the page, because it writes the page.
- Read the QR code when it is scanned with the phone's camera instead of the app (D92).
- Somebody who can change the traffic **and** has a photo of the code can put a public key of their own in place of the phone's and get `K`, when the person says yes. A photo together with only listening is not enough.
- Leave packets out, or hold back everything of one sender and deliver it later in the right order while both stay connected, also after a newer text of another sender. It cannot do so across a new connection.
- Name the devices. It decides which device is shown under which name, so it can lead a file to another device of the same account, also to one that was signed out and that works together with it: "Đăng xuất máy này" takes away the session but not `K`.
- See who is connected when, the kind, size and time of each packet, and who sends to whom. Pretend that a device declined a file, or that nobody is there.

All devices share one key. A device can therefore write in the name of another one of the same account until the password is changed.

On `http://`, somebody on the line is in the same place as this server and can also take over the session. A recorded `proof` works like a password there: for signing in, for changing the password, and for fetching the box, but not for opening it. `https://` or Tailscale is the only help against that, and the apps keep saying so.

## 12. Test vectors

`docs/v1/keys_vectors.json`, made by `scripts/v1/keys_vectors.py` with `keys_reference.py`, checked by `web-tests/keys-vectors.test.mjs` (WebCrypto, and the plain JavaScript of the page), by `KeyFormsTests.java` and by `test_v1_keys_reference.py`. Desktop and Android have to pass all of it except `server`:

`passwords`, `badBoxes`, `refusedSettings`, `newPasswords`, `generated`, `good` and `bad` packets with the reason, and `link` with good and bad boxes. `server` has made-up salts and the box at rest.

## 13. Building it

1. **Done:** the definitions, the vectors, the reference, `fake_key_server.py`.
2. **Done:** server and page, with v 2 for new accounts off; the rescue command; the restore script.
3. Desktop and Android at the same time, each in this order, each part built and tested on its own and without effect:
   1. `keys` module: section 3, the vectors, the list of common passwords.
   2. `sealed packets` module: section 5 with its table and lock, the vectors.
   3. Names: header, `capabilities`, `HELLO`, reading `session`.
   4. Sign-in client against `fake_key_server.py`: section 6, the notes, the new fields, `/account-protection` at every connection.
   5. QR content v 2, first with each other's vectors, then together.
4. Both apps in use with v 2 accounts: clipboard in both modes, messages about files, closing direct connections. The time of `M` on a real phone with Android 8, and the rounds fixed for good. Then the line and the form of section 8.
5. `CC_NEW_ACCOUNTS_WITH_OWN_KEY` on by default, `{version}` in T43 set, the guides changed: "Mục Mã hóa phải giống nhau trên mọi thiết bị" goes; "sao lưu, cập nhật mọi máy, rồi mới chuyển" comes; an older app says "sai mật khẩu": update, do not retype; behind a proxy that hides addresses everybody shares the 60 a minute.

End to end: new with new in both server modes; new app with server 3.12.0 and app 3.12.0 with the new server, before and after moving; password changed with two devices, both signing in at the same moment; a recorded packet sent again on the same and on a new connection, also as a file offer with its relay frames; another key; typed and QR sign-in; `move` with its answer lost, and the app killed before it saves; two devices moving at once; a renamed account; the server restored from before the move and from before a new password; a device signed out while it is connected directly; 429, 502 and a hotel's page in place of `/sign-in-parameters`; page on `http://` without `crypto.subtle`.

## 14. Review

Two people who had not written it read the first version (`7245b2f`) independently: A tried to break it, L to lock people out. The product manager settled what differs from their proposals.

| | Found | What was done |
|---|---|---|
| A1, L3 | Moving with the same password protects little: the fast form of it is known already. Moving by itself locks out older devices | A move is always a person's choice and always sets a new password; the present one is refused. `olderLogins` and `X-ClipCascade-Keys` are gone |
| A2, L2 | 429, 502 or a hotel's page counted as v 1; "moved" was lost on signing out | Section 6, step 1: v 1 only for `{"v":1}` or an older server's own redirect to its form. Notes for each name survive signing out. Question T12 on `http://`, before the fast form is sent |
| A3 | The box made a copied database easier to attack than today | The box at rest, section 4. The Vietnamese part no longer says "hàng nghìn lần" for this case |
| A4 | Weak passwords were accepted everywhere | Section 3: 10 characters, the list, generated ones |
| A5 | A restored backup brings back a lost phone | Replaced keyIds, sessions deleted at every restore, section 7, guide and script |
| A6 | A photo of the code and listening gave `K` without a yes | LINK.md content v 2: fresh keys on both sides, the box is made at the yes. What is left is in section 11 |
| A7a | Five wrong proofs of a lost phone blocked everybody | Counted for each login, and a login by QR with its maker |
| A7b | Number 8 could overtake number 7 | One lock for taking the number and handing over |
| A, may stay | Order between senders; names given by the server; a signed-out device still has `K`; "Tạo khóa mới"; older app with the new password; `proof` on `http://` | All in section 11, and the sentence in section 5 corrected |
| A, simpler | Salt and rounds need not be on devices or in the code | Taken out |
| A | Share needs HTTPS and is off by default | T41 only where it works, T42 elsewhere |
| A | Vectors missing | Added, with the four that were not checked |
| L1 | Connected, but nothing syncs and nothing says why | `GET /account-protection` at every connection; new fields, old ones emptied |
| L4 | People who updated were never asked | The line T1 is always there |
| L5 | A mistyped new password locked out the only administrator | Typed twice, can be shown, generated; `reset-admin-password` in both kits |
| L6 | New accounts did not work with older apps | Off until step 5; T43 |
| L7 | Two devices moving, or a lost answer | Section 8, step 4; every refusal has a `reason` |
| L8 | New apps stayed stuck after a restore | T11 leads on with a clear yes, also for an older server; settings stay stored |
| L9 | A slow phone and short timeouts | `M` once, T8, 30 s; the check of `admin123` for the administrator only and before the lock; measuring in step 4 |
| L10 | Direct connections outlived the session | Closed first, section 6 |
| L11 | Two losses were not named | In T2 |
| L, limits | Older app, NFC, warning, a packet while reconnecting, proxy, terminal, guide rows, `khoi-phuc.sh` | Sections 3, 5, 8, 10 and 13 |
| L, D | Table of definitions | Taken over in section 0 and 4. One change: number 0 is `form`, not `old` |

Changed on top of that, while building:

- `verifier` in the table: an account is v 2 only when it equals `users.password`. So an older server that is put back for a while cannot leave an account that nobody can enter.
- Unknown names get the same treatment as v 2 accounts at `/login` with a fast form, or the lock would tell which names exist.
- `/clipbinary` refuses `sealed` for a v 1 account too, so that no account has both kinds.
- A keyId counts as replaced only when it changed at the same address. Otherwise somebody with an `admin` on two servers would be asked for a new password each time.
- The desktop app has no P-256 of its own yet, as it opens Share in the browser. pycryptodome, which is there already, has it.
- Files in a packet: 512 KiB for the list, not 1 MiB, because a frame may be only twice `/max-size`.
- Going back to an older server is checked with 3.11.0 and 3.12.0 (`scripts/ci/older_server_check.py`): the database opens and v 1 accounts notice nothing. A moved account cannot sign in there with today's apps until it gets a new password. Then it is v 1, also after the next update.
- The page's rules for new passwords hold for v 1 accounts too. It asks for no capital letters and digits any more.
- `/my-devices` and the "Chuyển…" line need nothing from each other: the list of devices stays as it is.

The server's part was then read by somebody who had not written it. Changed after that:

- A sign-in with the old password that was being checked while the password changed kept its session, also for v 1 accounts. Now it ends itself (section 4).
- A phone that finished signing in by QR at the moment of a move could keep its session. The sessions are now looked up while the codes are locked.
- `CC_SERVER_LOGGING_LEVEL=TRACE` wrote everything that goes to the database into the log, also `verifier` and `wrapped_key`. Not any more.
- `reset-admin-password` and `end-all-logins` take options after them, as the server does. Before, they were ignored, and the command worked on the default database.
- `khoi-phuc.sh` finishes when its window is closed half way. Before, the restored logins could stay.

While the desktop app was built, these readings were chosen. None changes a definition:

- An entry in `accountNotes` also has `"keyId"` and `"at"`, the address without its scheme. Without them a replaced key could not be told after signing out (section 6).
- Section 6, step 1: a redirect of an `https://` address to `http://` of the same host with the path `/login` also counts as an older server's own. That is what 3.12.0 answers behind a proxy that does not say `https`. Only the `https://` address is ever asked. A redirect to any other host is "moved" with today's text, and nothing is sent there.
- After signing in the desktop app has no window with settings. So T1 and T18 stand in the tray menu, and T17 in the window that T1 opens.
- T18 is shown for v 1 accounts with encryption off, as section 9 says. It is the one thing besides T1 that changes for them.
- T15 at the start of the app keeps it in the tray, and it tries again by itself. K stays, because an update of the server makes all well. With T9 and when the device was signed out, K is also taken out of what is saved, and the reason stays for the sign-in window.
- When nobody knows whether the account has moved (section 8, step 4), a sentence without a number says so: "Máy chủ chưa trả lời…". An empty first field has one too.
- Clipboard in direct mode goes on over open channels while the server cannot be reached, as today. It ends when the server can be asked and says that the login has ended.

Both apps were then read together by somebody who had written neither. Changed after that:

- Android, section 8, step 4: signing in after a lost answer asked `/sign-in-parameters` once more. A server or a line that said v 2 the first time and v 1 the second time got the fast form of the new password. A sign-in that belongs to a move is v 2 or nothing now, as on the desktop.
- Android, section 6: an older server behind a proxy that hides `https://` from it counts as an older server again, as on the desktop. `/account-protection` looks only at the host and the path of a redirect. Before, accounts of either kind did not connect any more there.
- Android: when the phone cannot read which kind of login it has, sync does not start. Before, it went on as v 1, which with encryption off is readable.
- The sign-in page of a hotel is no answer about a login: the desktop looks at the host, and Android keeps `K` at its start until `/account-protection` has said that the login has ended.
- While it is not known whether a new password counts already, another one cannot take its place: the fields on Android are closed until the server has answered, and the desktop, where the window can be opened anew, says which of the two passwords is right. During a sign-in the desktop says so too, and lets nobody in with a password that the person does not know to be the right one.
- `ClipCascade_Mobile/scripts/smoke/whole_computer.py` and the part `pair` of the walk use the app and the whole desktop app with each other: codes of both contents, text, pictures, files, pins, signing out, a new password, in both server modes.
