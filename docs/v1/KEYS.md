# Khóa của tài khoản

Viết ngày 30/12/2026. **Đây là bản thiết kế, chưa có dòng mã nào của app dùng nó, và chưa được người khác phản biện.** Phần dưới viết bằng tiếng Anh vì dành cho người viết mã.

## Bạn cần biết gì

**Hiện nay** khóa mã hóa được tính thẳng từ mật khẩu, và lúc đăng nhập app gửi cho máy chủ một dạng rút gọn của mật khẩu rất dễ dò. Ai đọc được máy chủ, hoặc nghe được đường mạng `http://`, có thể dò ra mật khẩu yếu rồi đọc nội dung bạn chép.

**Sau khi đổi:**

- Mỗi tài khoản có một khóa ngẫu nhiên, không liên quan tới mật khẩu. Máy chủ chỉ giữ khóa đó trong một "hộp" mà mật khẩu của bạn mới mở được. Dò mật khẩu chậm hơn hàng nghìn lần.
- Máy chủ không gửi lại được nội dung cũ, không sửa được, không chèn được nội dung giả.
- Nội dung luôn được mã hóa. Không còn công tắc tắt.

**Bạn phải làm gì:**

1. Cập nhật máy chủ, rồi cập nhật app trên mọi máy.
2. Đăng nhập trên một máy. App hỏi **Chuyển sang khóa mới?** Nên đặt luôn mật khẩu mới ở bước này.
3. Trên các máy còn lại, đăng nhập một lần nữa, bằng mật khẩu hoặc mã QR.

Chưa bấm chuyển thì mọi thứ chạy như cũ, kể cả với máy dùng bản cũ. Chuyển rồi thì máy dùng bản cũ sẽ báo **sai mật khẩu** dù bạn gõ đúng, cho tới khi cập nhật app. Mình không sửa được câu báo đó vì nó nằm trong app cũ, nên app mới nói trước với bạn.

**Những lúc cần nhớ:**

| Chuyện gì | Điều xảy ra |
|---|---|
| Đổi mật khẩu | Mọi máy bị đăng xuất, tài khoản có khóa mới. Đăng nhập lại từng máy |
| Mất một máy | Đổi mật khẩu trên trang web. Máy bị mất không đọc được gì mới nữa |
| Quên mật khẩu | Người quản lý máy chủ đặt mật khẩu mới. **Không mất gì**, vì lịch sử, mẫu câu và tệp nằm trên từng máy, có khóa riêng |
| Mất hết các máy | Đăng nhập trên máy mới như thường. Lịch sử trên máy đã mất thì không lấy lại được, giống hiện nay |

Nếu chính người quản lý máy chủ quên mật khẩu của mình thì hiện chưa có cách đặt lại. Bản thiết kế này không đổi điều đó.

**Điều cách mới không làm được:** mật khẩu ngắn hoặc phổ biến vẫn có thể bị dò, chỉ là chậm hơn. Máy chủ vẫn biết bạn gửi lúc nào, loại gì, nặng bao nhiêu. Trang web do chính máy chủ đưa ra, nên gõ mật khẩu trên trang là tin máy chủ đó.

**Hai thứ bớt đi:** công tắc tắt mã hóa, và ô gửi chữ trên trang web. Ô này vốn chỉ tới được máy đã tắt mã hóa. Thay bằng mục Chia sẻ.

---

## 1. What the code does today

Read on 30 December 2026 at `4b29576`.

| Part | Fact |
|---|---|
| Key | `PBKDF2-HMAC-SHA256(password, salt = username + password + "extra text", 664,937 rounds)`: `cipher_manager.py hash_password`, `App.js deriveKey`. The salt holds nothing the attacker has to find out besides the password |
| Sign-in | The form field `password` is `sha3_512(password)` in hex. The server keeps `bcrypt` of it. Whoever sees one sign-in tests guesses at the speed of one SHA3, then needs the slow function only for the hits |
| Packets | AES-256-GCM, random nonce, **no associated data**. In CCB1 `encrypted`, `type` and `metadata` are outside. The kind is inside too and is compared; in the older JSON form it is not |
| Plain text | A device with `cipher_enabled` off sends and accepts readable content. The page sends only readable text |
| Replay | Nothing. A packet recorded a year ago is accepted while the password is the same |
| Files between two devices | Signals sealed with `HKDF(key, "clipcascade files signal v1")`, bound to both device ids. The **server** picks those ids, so it can give a device an old id and repeat an old offer together with its recorded relay frames |
| History, snippets | A key of each device's own (`ClipCascade History` in the credential store, `ClipCascade.history.v1` in the Android keystore). Not touched by any of this |
| Offline devices | Get nothing later (D72). Every packet is for devices that are connected now |
| Changing the password | On the page only. Ends all sessions, so all devices type the new one |
| Renaming an account | An administrator can. The key changes with it, because the name is in the salt |
| Database | The H2 file has a password that stands in `application.properties`. Unless `CC_SERVER_DB_PASSWORD` is set, whoever has the file can read it |

Two consequences decide most of what follows. **The account's key protects only what is on its way.** Losing it loses nothing, so there is no recovery code, and making a new key is always safe. **Every packet has receivers that are connected**, so they can say what is fresh. No clock and no lasting counter is needed.

## 2. Who should be kept out

1. Somebody with a copy of the database.
2. Somebody who listens to or changes an `http://` line.
3. A server that is dishonest, on its own or together with a device that was removed.

Not covered: a program that runs as the person on a device, a person with an unlocked device, traffic recorded under a key that becomes known later (no forward secrecy), and somebody who stops the service.

## 3. Keys

`HKDF(k, info)` is HKDF-SHA256 with an empty salt and 32 bytes of output, as in LINK.md. `b64u` is base64url without padding. All texts are ASCII. All numbers are big-endian.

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

- `proof` and `openKey` come from the same slow function but neither leads to the other. The server holds `bcrypt(proof)`, `salt`, `rounds`, `keyId` and `wrapped`.
- **Rounds:** 1,000,000 for new passwords. An app refuses fewer than 600,000 (a server could otherwise ask for a weak one), more than 5,000,000, anything but a whole number, and a salt that is not 16 bytes.
- **Why PBKDF2.** Python, Android from 8 on, Java and WebCrypto all have it. scrypt is missing in WebCrypto and in Android's public API, Argon2 in all of them.
- **Limit.** PBKDF2 needs no memory, so graphics cards are good at it. At 1,000,000 rounds one fast card tries in the order of 10,000 passwords a second (estimated from published benchmarks, not measured). A list of 10 million common passwords takes less than half an hour, eight random letters and digits years, five random words longer than anybody waits. Today the same card tests in the order of a thousand million a second.
- **Letters with marks** can be written in two ways in Unicode. NFC makes `mật khẩu` the same on every keyboard. Spaces stay. A password with half a surrogate pair is refused.
- The name is not part of anything, so renaming an account needs no new key.
- The page has no `crypto.subtle` on `http://` addresses other than localhost. There it uses PBKDF2, HMAC and SHA-256 written in plain JavaScript in this project, checked with the same vectors. A trial took 0.35 s for 600,000 rounds in Node on the build machine; phones are not measured. The page needs no AES, because it never touches `K`.

## 4. Server

New table, made by `schema.sql`. `users` stays as it is, so an older server still starts with this database.

```
account_protection(username PK, salt, rounds, key_id NULL, wrapped_key NULL)
```

`users.password` holds `bcrypt(proof)` once there is a row, `bcrypt(sha3)` as long as there is none. A row is what "moved" means. Renaming and deleting a user take the row along in the same transaction. Every change of `users.password` and of this table for one user happens in one transaction with the row of `users` locked. Neither proofs nor wrapped keys go to the log.

`GET /sign-in-parameters?username=…`, no session, `no-store`, 60 a minute for each address →
`{"v":2,"salt":"…","rounds":1000000}` or `{"v":1}` for an account that has not moved. A name that does not exist gets v 2 with the salt `HMAC-SHA256(secret of this server, name)`, the same each time. So a made-up name looks like a moved one. An account that has not moved can be told from both; that ends when it moves. An older server answers with its sign-in page: anything but this JSON means v 1.

`POST /login` stays. The apps send `proof` as `password`. A `password` of 128 hex digits for a name whose parameters say v 2 can never be right: it is refused like a wrong one, but does not count towards the lock, since nothing was guessed.

For a session, with `X-CSRF-TOKEN`. Each needs the proof again, under the limit of `/update-password` (5 wrong ones, then 15 minutes), so a stolen cookie or a lost device can neither fetch a box to guess on nor change the key:

- `POST /account-key/open` `{"proof"}` → `{"keyId","wrapped"}`, both null when there is no key yet. 403 for a wrong proof, 409 `{"reason":"notMoved"}`.
- `POST /account-key` `{"proof","replaces":<keyId or null>,"keyId","wrapped"}` → 204. 409 `{"reason":"replaced"}` when `replaces` is not what is there. Replacing a key that exists ends all other sessions.
- `POST /account-key/move` `{"currentPassword":<sha3 or proof of today>,"salt","rounds","proof","keyId","wrapped"}` → 204: the new verifier, the row and the end of all other sessions together or not at all. 409 `{"reason":"moved"}` when another device was first.
- `GET /account-protection` → `{"v":1,"olderLogins":true}`. An older login is a session of this user, other than the asking one, that neither came with `X-ClipCascade-Keys: 2` (apps, at sign-in and at `claim`) nor from the new sign-in page.

`PUT /update-password` and the administrator's form for a moved account take `{"salt","rounds","newPassword":<proof>}` and set `key_id` and `wrapped_key` to null. A new password in the old form is refused for a moved account ("reload the page"). `/signup` and `/admin/register-user` with a salt make an account that is moved from the start; without one, as today.

For an administrator the server works out the proof of `admin123` with the new salt and refuses it, so PRE-01 stays closed.

`/clipbinary` accepts `"sealed":2` in the outer header and checks the sizes with section 5. For a moved account it passes on nothing else, and `/app/cliptext` nothing at all.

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

Associated data: `"clipcascade sealed v2"` and everything before the nonce. So version, kind, key, sender, number and receivers cannot be changed. The content of a clipboard packet is CCB1 as today, with a list of files of up to 1 MiB instead of 64 KiB, so the older JSON form is not needed as a way out. The content of a signal is its JSON.

In CCB1 the outer header is `{"type","metadata","encrypted":true,"sealed":2}`. It is for the server and is not trusted: the size is checked again after opening, the kind must be the sealed one. A body in `/filesharing` is `{"sealed2":"<base64>"}`. The secret for the records of a file is inside, so the records of FILE_SHARE.md stay as they are.

**Names of connections.** A device makes 16 random bytes for each connection to `/clipsocket`, for each set of direct connections, and for each `/filesharing`. It says them in the STOMP header `x-clipcascade-session`, in the first message on each data channel (`"session"` beside `capabilities`), and in `HELLO`. A data channel says it as soon as it opens, and content made before the other side's name has come waits for it, 2 s at most. The server passes them on in the list of recipients (both ways of getting it) and in `DEVICES`. **A name, its counter for sending and its table of numbers received begin and end together.** The table is never shortened: at 4,096 senders the device connects anew.

**Receiving,** in this order, with the words of the test vectors: not the form above → `form`; kind → `kind`; another `keyId` → `otherKey`; own name as sender → `own`; own name not among the receivers → `notForUs`; number not above the last accepted one of this sender → `old`; does not open → `changed`. The number is noted only after opening, and compared once more under the same lock. Only `otherKey` is told to the person, once for each connection. The others are counted in the log without content.

What this gives:

- A packet from before a device connected does not carry its present name, so it is dropped, also by a new device and after a reinstall, without anything stored.
- Within a connection each number counts once and only upwards. An older text never replaces a newer one. When two copies overtake each other, the newer one wins, as today.
- A device that was offline, a wrong clock, a restored backup: nothing to repair, because nothing depends on them.
- Whether the server hands out the right names is not checked. A wrong name only means that the packet is dropped, which the server can do anyway.

A recipient without a name (the monitor of the page) still gets the packet and cannot read it. With no named receiver nothing is sent. Random nonces are safe for 2^32 packets with one key, far more than people copy.

## 6. Signing in

**With a password:**

1. Ask for the parameters. v 2: check them, work out `M`, send `proof`. v 1: section 8.
2. `POST /account-key/open`. A box: open it, compare `keyId`. None: make `K`, box it, `POST /account-key` with `replaces: null`. 409 means that another device was first: open again. 403 means that the password was changed just now: start again.
3. Save `K`, `keyId`, `salt`, `rounds` and "moved" together with the login, in the credential store or the Android keystore. Forget the password, `M` and `openKey`. Then connect.

A box that does not open although the server accepted the password was damaged or exchanged. The app says so and offers **Tạo khóa mới**, which replaces it. Nobody is locked out, and nothing is lost.

**With the QR code:** as in LINK.md, with the content `{"v":2,"username","key":<b64u K>,"keyId","salt","rounds"}`. The code keeps its `#1`: a phone with an older app then says "Không đọc được mã này. Cập nhật ClipCascade trên máy tính và trên điện thoại", which is right. The server never sees `K`.

**Signing out** by the person deletes `K`. When the server ended the session, the next sign-in fetches the present key.

## 7. New password, lost device, forgotten password

They are one thing: **a new password always means a new key.** Changing it removes the box and ends all sessions. The first device that signs in with it makes `K`, the others open its box. A removed device has the old `K`, and nothing is sealed with that any more.

- This works from the page without the page ever holding a key, also on `http://`.
- "Đăng xuất máy này" in the list of devices ends one session. Then the server gives that device nothing more. Against a device in wrong hands the text beside it says to change the password.
- The page refuses the same password again. Somebody who returns to an earlier one lets a dishonest server, together with a removed device that remembers, offer the old box to a new device.

## 8. Moving over

An account moves when a person says so in an app, or by itself when there is nothing older that could stop working.

1. A new app signs in to a v 1 account as today, with the key of today. With an older server or an account that has not moved it is in every respect the app of today.
2. When the password has just been typed and the server knows section 4, it asks for `/account-protection`. No older logins: it moves the account and says so in one line. Otherwise it asks (texts in section 10). **Để sau** changes nothing; a line stays in the tray menu and on the phone's first screen, and opens the same question with a field for the password.
3. The person can set a new password in the same step. This is recommended, because the server and any `http://` line have already seen the fast form of the present one.
4. `move` succeeds as a whole or not at all. If its answer is lost, the next try finds v 2 and signs in.

Nothing on the devices is converted: history (pinned items too), snippets, received files and settings have nothing to do with this key. A saved password (only possible with encryption off) is deleted after the move.

**Not back by itself.** A device that knows an account as moved never again sends the fast form because a server says v 1. It explains, and goes on only after a clear yes, for the case that the server was restored from a backup. A device that never saw the account cannot know; it says after signing in that the account still uses the old protection.

| | Account not moved | Account moved |
|---|---|---|
| Older server | As today, all versions | Only after putting back an older server. New apps say that the server has to be updated, and do not sync. **Restore the database from before the update as well** |
| New server, app from before this design (3.11.0, 3.12.0) | As today, also together with new apps | Signed out at the move. Typing the right password gives "Sai tên đăng nhập hoặc mật khẩu", because that app has no better sentence. After an update everything works. Scanning a new code tells it to update |
| New server, new app | As today, with the offer to move | Section 5 |
| Page of the new server | As today | Signs in with v 2. No field for sending text |

Accounts made on the page of a new server are v 2 from the start. The first administrator is still made by the server in the old form and moves with the first app.

An older app that is asked for the password after the move sends its fast form once more. That is why the text says to update first.

## 9. Encryption off, and the page

**Encryption off is removed for moved accounts.** The apps send nothing readable and drop everything readable, whatever the setting said before.

- It was needed for the page and for people who did not want to type the same extra text everywhere. The key now comes by itself.
- A switch on each device means that one of them can be wrong, and that a receiver has to decide whether readable content is meant. A server could use exactly that.
- For accounts that have not moved it stays, and tray and first screen say all the time that what is copied can be read by the server.

"Extra encryption text" and the number of rounds disappear from the settings of a moved account.

**The page** gets no key: its code comes from the server, so a key in it would only look like protection. It signs in, changes passwords and shows devices. Sending text goes; in its place a line leads to Share, which has its own keys between two devices.

## 10. Texts

| Where | Vietnamese | English |
|---|---|---|
| Question | **Chuyển sang khóa mới?** Nội dung bạn chép sẽ được bảo vệ tốt hơn. Các máy khác sẽ bị đăng xuất và phải đăng nhập lại một lần. Hãy cập nhật app trên các máy đó trước, vì bản cũ sẽ báo sai mật khẩu dù bạn gõ đúng. Lịch sử và tệp vẫn còn nguyên. | **Change to the new key?** What you copy will be better protected. Your other devices will be signed out and need to sign in once more. Update the app on them first, because older versions will say that the password is wrong even when it is right. Your history and files stay as they are. |
| Below it | Đặt mật khẩu mới luôn (nên làm) | Set a new password too (recommended) |
| Buttons | **Chuyển ngay** · **Để sau** | **Change now** · **Later** |
| Done | Tài khoản đã dùng khóa mới. Bạn đăng nhập lại trên các máy khác nhé. | Your account uses the new key. Please sign in again on your other devices. |
| Other key | Máy kia đang dùng khóa khác nên chưa đọc được nội dung. Bạn đăng xuất rồi đăng nhập lại trên máy đó. | The other device uses a different key, so its content cannot be read. Sign out and in again on that device. |
| Box does not open | Mật khẩu đúng, nhưng không mở được khóa của tài khoản trên máy chủ. Bạn có thể tạo khóa mới. Không mất dữ liệu nào, chỉ cần đăng nhập lại trên các máy khác. | Your password is right, but the account's key on the server cannot be opened. You can make a new key. No data is lost; your other devices only need to sign in again. |
| Server says v 1 again | Máy này từng dùng khóa mới với tài khoản, nhưng máy chủ lại nói tài khoản dùng cách cũ. Chỉ tiếp tục nếu máy chủ vừa được khôi phục từ bản sao lưu. | This device has used the new key with your account, but the server now says that it uses the old way. Go on only if the server was just restored from a backup. |
| Not moved | Tài khoản này còn dùng cách bảo vệ cũ. | This account still uses the old protection. |
| Encryption off | Không mã hóa: máy chủ đọc được nội dung bạn chép. | Not encrypted: the server can read what you copy. |

## 11. What a dishonest server can still do

- Guess the password from `proof` or the box, slowly, and then read everything under that key, also what it recorded before.
- Tell a device that never saw the account that it is v 1, and so get the fast form of the password.
- Take the password when it is typed on the page, because it writes the page.
- Read the QR code when it is scanned with the phone's camera instead of the app (D92).
- Leave packets out, or hold back everything of one sender and deliver it later in the right order while both stay connected. It cannot do so across a new connection.
- See who is connected when, the kind, size and time of each packet, and who sends to whom.
- Pretend that a device declined a file, or that nobody is there. It can stop things, not forge content.

All devices share one key. A device can therefore write in the name of another one of the same account until the password is changed.

On `http://`, somebody on the line is in the same place as this server and can also take over the session. `https://` or Tailscale is the only help against that, and the apps keep saying so.

## 12. Test vectors

`docs/v1/keys_vectors.json`, made by `scripts/v1/keys_vectors.py` (Python, pycryptodome) and checked by `web-tests/keys-vectors.test.mjs` (WebCrypto). Passwords in both Unicode forms and longer than a block, refused settings, three packets that open and fifteen that must be dropped, with the reason. Desktop, Android, the server and the plain JavaScript of the page have to pass them too.

## 13. Building it

Each step builds, is tested and leaves today's behaviour alone until the last one.

1. Server: table, parameters, `/account-key…`, both forms of `/update-password`, renaming, deleting, `olderLogins`. Page: sign-in, sign-up, passwords, plain JavaScript.
2. Desktop, then Android: keys and packets as modules with the vectors, not yet used.
3. Names of connections in the server and both apps, clipboard in both modes, signals of file sharing.
4. Signing in, saving, the QR content, "not back by itself". Then the question and moving. Then the page without sending.

End to end: new with new in both server modes; new app with server 3.11.0 and app 3.11.0 with the new server, before and after moving; password changed with two devices, both signing in at the same moment; a recorded packet sent again on the same and on a new connection, also as a file offer with its relay frames; another key; typed and QR sign-in; `move` with its answer lost; a renamed account; the server restored from before the move; page on `http://` without `crypto.subtle`.

## 14. Review

Not done yet. Product code starts only after somebody else has tried to break this design or to lock people out with it. What they raise, and how it was settled, belongs here.
