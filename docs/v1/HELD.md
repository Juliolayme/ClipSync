# Máy chủ giữ tệp giúp: gửi khi máy kia tắt, link tải, link nhận

Viết ngày 31/12/2026. Người quyết: Claude, theo vai trò PM. Phần dưới viết bằng tiếng Anh vì dành cho người viết mã.

## Bạn nhận được gì

**1. Gửi khi máy kia đang tắt.** Trong cửa sổ gửi tệp, máy đang tắt cũng hiện trong danh sách. Bạn chọn máy đó, tệp được mã hóa ngay trên máy bạn rồi gửi lên máy chủ. Máy kia bật lên thì tự nhận, và máy chủ xóa tệp. Sau 24 giờ mà máy kia chưa bật, máy chủ cũng xóa, và máy bạn báo cho bạn biết.

**2. Link tải có hạn.** Tạo link cho tệp hoặc thư mục, gửi link cho người không cài app. Họ mở bằng trình duyệt và tải về. Link hết hạn sau 1 giờ, 1 ngày hoặc 7 ngày, hoặc sau số lượt tải bạn chọn. Bạn xóa link lúc nào cũng được.

**3. Link nhận tệp.** Tạo link rồi gửi cho người khác. Họ mở link trong trình duyệt và gửi tệp cho bạn. Tệp nằm chờ ở máy chủ cho tới khi bạn bấm **Nhận** trên máy đã tạo link.

**Máy chủ biết gì:** ai gửi, lúc nào, nặng bao nhiêu. Máy chủ không đọc được tên tệp và nội dung, vì khóa nằm trên máy của bạn hoặc trong phần sau dấu `#` của link, phần đó không bao giờ được gửi tới máy chủ.

**Cần biết:**

- Ai có link là mở được. Gửi link cũng như gửi chính tệp đó.
- Trang mở link do máy chủ gửi tới trình duyệt. Chỉ dùng link trên máy chủ mà bạn tin.
- Link chỉ mở được khi máy chủ có HTTPS, vì trình duyệt chỉ cho mã hóa trên trang HTTPS. Trên chính máy đang chạy máy chủ thì `http://localhost` cũng được.
- Tài khoản đang tắt mã hóa thì không gửi được khi máy kia tắt.
- Đăng xuất một máy, hoặc đổi mật khẩu, thì tệp đang chờ máy đó bị xóa. Đăng xuất một máy từ máy khác thì tệp máy đó đã gửi mà chưa ai nhận cũng bị xóa.

---

## 0. Words

**Held**: lies on the server, sealed, for a while. One upload is a **parcel**. Three kinds: `device` (for one signed-in device), `link` (for whoever has the link), `inbox` (from whoever has a receive link, for the device that made it).

`b64u`, `HKDF(k, info)` (SHA-256, empty salt, 32 bytes) and `keyId` are those of [KEYS.md](KEYS.md). GCM is AES-256-GCM. Everything is refused that has not exactly the length and form given here.

## 1. The content

The same bytes for all three kinds. `F` = 32 random bytes, new for each parcel.

```
plain    4 bytes length of the list, big-endian | list | the bytes of the files, one after the other, in the order of the list
list     UTF-8 JSON [["path",size],…], 1 to 20,000 files, at most 4 MiB. Paths by the rules of NEXT3.md, section 3. A file without a folder is just "a.pdf"
record n nonce12 | GCM(F, nonce, piece n, AAD = "clipcascade held v1" | n as 8 bytes | last) | tag16
```

`plain` is cut into pieces of 1,048,576 bytes; the last one has what is left, at least 1 byte. `last` is one byte, 1 for the last record and 0 for the others. So nothing can be left out, swapped, cut off or added. A record is 28 bytes longer than its piece. `n` begins at 0. The nonce is random for each time a piece is sealed: a file that changed between two tries can then do no harm.

**Whole size** `plainBytes` = 4 + list + files. Records = ceil(plainBytes / 1 MiB). `heldBytes` = plainBytes + 28 × records. The server is told `plainBytes` and works out the rest.

The sender opens a file only while it reads it. A file that is larger or smaller than the list says, or that has changed since, ends the upload. The receiver checks the whole list before it makes a file (rules for paths, no two files that are the same here, the sum equal to `plainBytes`) and saves as FILE_SHARE.md, "Saving", says: part files, renamed when the file is whole, no file replaced, removed when it ends early.

## 2. The note

What the receiver needs first, sealed for it alone. At most 2,900 bytes sealed.

```
{"v":1,"key":"<b64u F>","name":"Ảnh Đà Lạt","count":12,"folders":1,"bytes":81234567,"from":"Máy của Lan"}
```

`name` is the first file or folder, at most 255 bytes of UTF-8, cut at a whole character. `bytes` is the sum of the files. `from` is the name of the sending device, for `inbox` what the visitor typed, may be empty, at most 64 characters. All of these are only for showing before the list is there, and are cleaned like names of files and devices. A long name is shown without its middle, never without its end, which says what kind of file it is. With links `count` and `bytes` have to be true: when the list says something else, the parcel is `damaged`, before any file is made.

| Kind | note = |
|---|---|
| `device` | nonce12 \| GCM(HKDF(A, "clipcascade held note v1"), nonce, JSON, AAD = "clipcascade held note v1" \| id \| 0x00 \| to) \| tag16 |
| `link` | the same with HKDF(S, "clipcascade link v1"), AAD = "clipcascade link v1" \| id |
| `inbox` | E (65) \| nonce12 \| GCM(HKDF(x, "clipcascade inbox v1" \| E \| P), nonce, JSON, AAD = "clipcascade inbox v1" \| id \| inbox id) \| tag16 |

`A` is the account's key: `K` for a v 2 account, `hashed_password` for a v 1 account with encryption on. With encryption off there is no `device` parcel. `id` is the parcel's id as 16 raw bytes, `to` the id of the device as ASCII. `S` = 32 random bytes that stand only in the link. `P` is the public key in the receive link, `E` a fresh one of the visitor, both P-256, 65 bytes, checked to lie on the curve; `x` the ECDH x-coordinate.

**What this does not give.** A dishonest server decides which device has which id, so it can give a parcel to another device of the same account (KEYS.md, section 11, has the same). It can hold parcels back, and give one out again: so a device remembers the last 1,000 `device` and `inbox` ids that it has taken and leaves them aside, and nothing else that the server says can push them out. After a new password old notes do not open any more.

The pages for links come from the server, their scripts too. So `S`, and what a visitor sends, are safe from whoever reads the disk, the log or the traffic of an honest server, but not from one that hands out other scripts. A page cannot prove that it is the right one. The apps have their own code.

The sender of a `device` parcel can open its note too, and so can show what is waiting after a restart without keeping anything. For a `link` the creating device keeps `S`, the name and the address, sealed like its history; other devices see the link without its name and can only delete it.

## 3. Settings

| | Default | |
|---|---|---|
| `CC_HELD_FILES_ACCOUNT_MiB` | 2048 | How much may lie there for one account, all kinds together. 0 switches everything here off |
| `CC_HELD_FILES_TOTAL_GiB` | 20 | For the whole server |
| `CC_HELD_FILES_DIR` | `./held-files` | Beside the database, never in it, and never in a backup |
| `CC_LINKS_ENABLED` | false | Links of both kinds, because they are open to people without an account. `start-server.bat` and the kit for Lightsail set it. While it is off the server says so in its log at the start, and on the page of the administrator |

The server never lets the disk get fuller than to 1 GiB or 5 % of it free, whichever is more. Traffic counts in `TrafficBudget`: what comes in and what goes out, once each, for the account (for an `inbox` the account of the link). Only what really came or went counts, when its request is over; until then nothing else may use what it could still need. `HEAD` for records is refused with 405. `CC_FILE_RELAY_DAILY_MiB` = 0 switches off this too, since nothing may pass.

A parcel is only taken when the day and the month have enough left for all of it to come in. **The receiver never waits for tomorrow:** what it fetches counts, but it is refused with `usedUp` only after it has fetched twice the size of the parcel. So a day or month can end a little above its limit, by what the server had already taken in. That holds for `device` and `inbox`. A `link` may be fetched by many, so each download needs enough left for all of it, and each request for what it fetches.

**A quarter is always the owner's.** What people without an account do (uploads into inboxes, downloads of links) may use at most three quarters of the account's room and of its day's traffic (`TrafficBudget`, `visitors:`), so that a stranger with a link cannot stop the owner from sending. Above that they are refused with `full` and `usedUp`, as when the account itself has nothing left. What the owner uploads for a link, and fetches from an inbox, is the owner's.

When the folder cannot be written, the feature is off, one line in the log says so, and the server starts all the same.

`GET /file-sharing` gets a new field, so that the apps can say what is the matter:

```
{"version":1,"relayLimitBytes":104857600,"held":{"accountBytes":2147483648,"linkBytes":1610612736,"inboxBytes":1610612736,"hours":24,"links":true}}
```

No `held`: an older server, the apps say that it needs an update. `accountBytes` is the largest `heldBytes` that a parcel may have here: `CC_HELD_FILES_ACCOUNT_MiB`, or `CC_HELD_FILES_TOTAL_GiB` or `CC_FILE_RELAY_DAILY_MiB` when that is less. 0: switched off on this server, the apps say so and name the setting to whoever runs it. `linkBytes` is the same for a download link: three quarters of `CC_FILE_RELAY_DAILY_MiB` when that is less than `accountBytes`, because nobody could ever load more in a day. `inboxBytes` is the largest `mostBytes` of an inbox, three quarters of `accountBytes`. `links` false: the same for links. **A feature that is off is shown with the reason, never just left out.**

## 4. The server for signed-in devices

All need a session. Everything except GET needs `X-CSRF-TOKEN`. JSON bodies at most 8 KiB. Answers `no-store`. The refusals of KEYS.md, section 4: 4xx with `{"reason":"…"}`; an answer without a `reason` says nothing about the parcel.

A device is named by its id of `/my-devices`. `HELLO` with the word `held` in `features` marks the login as one that can take parcels; `/my-devices` then has `"held":true` for it, for good, also after a restart of the server. Only such a login can be a receiver. For it `connected` means there that its `/filesharing` is open: a computer that goes to sleep closes nothing, and only there the server notices within three minutes that nobody answers. A clipboard connection can look open for a quarter of an hour, and until then the device would be in neither list.

| | |
|---|---|
| `POST /held` | `{"id":"<22 letters, 16 random bytes>","kind":"device","to":"<device id>","note":"<b64u>","plainBytes":n}`, or for a link `{"id","kind":"link","note","plainBytes","seconds":86400,"downloads":5}` → `201 {"received":0,"records":78}`. The same request again from the same login → 200 with what is there |
| `PUT /held/{id}/records/{n}` | Body: 1 to 8 whole records from number `n` on, `application/octet-stream`, with `Content-Length`. `n` must be the number of records that are there → `200 {"received":n}`, else `409 {"reason":"other","received":n}`. All of the body counts, or nothing |
| `POST /held/{id}/ready` | All records are there. From now on the receiver sees it, and the time begins → 204 |
| `GET /held` | see below |
| `GET /held/{id}/records/{n}?count=4` | `count` whole records from `n` on, 1 to 8, 1 when it is left out, fewer at the end of the parcel. `Content-Length` says how much comes. Only for the receiver. `application/octet-stream`, `X-Content-Type-Options: nosniff`, `Content-Disposition: attachment` |
| `POST /held/{id}/taken` | `{"result":"saved"}` or `"unreadable"`, `"damaged"`, `"declined"`. By the receiver. The content is deleted at once → 204, also when it was so already |
| `DELETE /held/{id}` | By the login that sent it, for a link by every device of the account. Content and note go at once → 204, also when it is not there |

```
GET /held → {"forMe":[{"id","kind":"device"|"inbox","note","plainBytes","secondsLeft","inbox":"<id>"?}],
             "mine":[{"id","kind":"device"|"link","to"?,"note","plainBytes","received","state","secondsLeft","downloads"?,"downloadsLeft"?}],
             "inboxes":[…section 6…],"usedBytes":n,"accountBytes":n,"usedUp":"day"|"month"?}
```

`usedUp` is there while the traffic that is left is not enough for one more record.

`mine` has for `device` those that this login sent, for `link` those of the account. `state`: `coming`, `ready`, then `saved`, `unreadable`, `damaged`, `declined`, `expired`, `signedOut` (the receiver's login has ended), `usedUp` (a link whose last download is over). Ended ones lose their content at once and stay in the list for 24 h, or until `DELETE`, at most 100 for an account, and apart from them 100 that came from visitors. `secondsLeft` is then the time until they leave the list. `forMe` has the oldest first. `usedBytes` is the sum of `heldBytes`, counted from `POST /held` on.

Refusals of `POST /held`: 400 `form`, 404 `noDevice` (not signed in any more), 409 `cannotTake` (its app is too old), 409 `exists` (the id is in use), 413 `tooLarge` (more than `accountBytes`, for a link more than `linkBytes`), 429 `full` (the account's room, with `usedBytes`), 507 `serverFull`, 429 `usedUp` with `"until":"day"|"month"` (traffic), 429 `tooMany` (100 parcels of an account that have not ended), 403 `off`. `to` is another device than the one that sends, or it is `form`.

Refusals of the others: 403 `off` for all of them, 400 `form`, 404 `gone` (`DELETE` never says so).

- `PUT`: 409 `other` with `received`; 429 `busy`, also while another request for the same parcel is being written, for example one whose connection has broken without the server knowing; 429 `usedUp`; 507 `serverFull`. A body that breaks off leaves nothing behind. When the receiver has been signed out meanwhile it is 404 `gone`, and `GET /held` has the state `signedOut`.
- `ready`: 409 `other` with `received` while records are missing. A second time, 204, also when the receiver has already taken it.
- `GET …/records`: 429 `busy`, 429 `usedUp`. When the parcel ends while it is being read, the connection is cut before `Content-Length` is reached.
- `taken`: when the time has run out a moment before, what the receiver says still replaces `expired`.

- **Times.** `device`: 24 h from `ready`. `link`: `seconds` of 3600, 86400 or 604800 from `ready`, `downloads` 1 to 100 or 0 for no limit; the last one ends it after 6 h at the latest. `inbox`: 7 days from `ready`. What is `coming` goes without a trace 1 hour after its last record, or 10 minutes after `POST` when none has come, so that nobody keeps room for nothing. So `expired` always means that the device did not take it: it was off, paused, or had no room. The server looks every minute, and at every request before it answers: nothing is given out after its time.
- **When a login ends** (signed out here or elsewhere, new password, user renamed, disabled or deleted, backup restored) its parcels as receiver become `signedOut` within a minute, its `coming` ones go, links too. What it has sent to a device and is `ready` stays when it signed itself out or its time was over. **When another login or a new password signs it out, that goes too**, nothing of it is given out any more, and the receiver is told nothing: a stolen phone must not be able to leave files that still arrive. Links that are ready stay, also under a new name of the user, and go within a minute when the user is disabled or deleted. When a user goes, everything goes.
- **Telling the receiver:** `{"type":"HELD"}` on its `/filesharing` connection when something is ready, and on that of the sender when a state changed. It only means: ask `GET /held`. Every app also asks each time it has connected. Older apps ignore the word.
- **Files:** `CC_HELD_FILES_DIR/<id>`, a name that the server checked to be 22 letters of b64u, opened without following links, readable by the server only (on Windows by whoever may read the folder; the content is sealed anyway). Rows in the table `held_parcels`; at start everything without a partner on the other side is deleted, and so is everything when the feature is off. `ready` and every end are on the disk before they are answered, so that they are still so when the power goes out. Files with other names are left alone.
- **Slow and many requests:** these limits are for the requests with records. A request ends after 120 s, or after a minute in which nothing moves: a `PUT` with 408 or a cut connection, a `GET` with a cut connection. A proxy in front has to let bodies of 9 MiB through; an nginx that does not answers 413 without a `reason`. At most 4 at a time for a login, 8 for an account, 64 for all, else 429 `busy` with `Retry-After: 2`. Every body also needs a place among [the slow visitors](SHARE.md#slow-visitors), else 503. A body is written to the disk as it comes, never kept in memory. A client begins with 1 record in a request and takes twice as many when one took less than 2 s, up to 8, half as many after more than 20 s.
- **No name, note, id of a login or address goes to the log.** Ids of parcels do.

## 5. The two apps, `device`

- **Where:** the window or screen for sending files. Below the devices that are there now, those from `/my-devices` that are not `connected` and not this one, that are an app, each with "Đang tắt" (H1). One without `"held"` is shown but cannot be chosen, with H3. The same for encryption off, a server that is too old or has it switched off: one line that says why.
- **Old logins.** Whoever signs in again on the same machine leaves the old login behind, for up to a year, and it never comes back. A device that is off is `old` when `/my-devices` has another one of the same name and kind before it (the server lists this one, then those that are on, then the last used). At first only the others show, at most five, each with when it was last used, and a button for all of them, because two machines can have the same name. With nothing but old ones "no other device" is said as before.
- While the window or screen is open and in front (Android) the app asks `/my-devices` and `GET /held` again every 10 seconds: nobody says when a device goes off that had only its clipboard connected.
- One that was chosen while it was off and has come on stays chosen. One that goes off while it is chosen does not: this way of sending is another one, so the person chooses again. Old logins with the same name are often still there.
- **Sending** looks like any other transfer in the list, with progress and cancel. After that the row stays as "waiting on the server" with the hours left and **Hủy gửi**, and at the end says what became of it. The app asks `GET /held` on `HELD`, when connected, and when the window opens.
- **Break of the network while sending:** go on where the server is (`GET /held`, or the 409) for up to 10 minutes. Quitting the app or signing out while it is `coming` ends it (`DELETE`). After a break the next request has half as many records: a `PUT` counts only as a whole, so the same size again might never get through. Uploads have a queue of their own, so that one which waits does not hold up what goes straight to another device. A parcel that is `ready` needs the sender no more.
- **Receiving** is by itself, like files of one's own devices today (D82): on `HELD` and after connecting, one after the other, when "receive files" is on. It uses the same folder, the same rows and the same notice as other received files, with "gửi lúc máy này tắt". A break: go on with the record that is missing, on the next connection. That holds as long as the app runs. When it is closed in the middle, the parcel comes anew from the start: files that were whole already stay, so they are there twice, the second time with a number (the row says how many were saved). They are not removed, because the person may have them in use. No space: say so, leave it on the server, try again on the next connection. `taken` is said only after the last file has its final name.
- **Hủy** on a device that is receiving says `declined`. The sender reads "{device} đã hủy".
- Traffic that is used up while receiving (H28), and a folder that cannot be written, count like no space.
- A note that does not open: `unreadable`, and nothing is shown here. A record that does not open is fetched once more, then `damaged`.
- While sync is paused nothing is fetched, as for other content. What is only partly here when sync is paused or receiving is switched off stays as it is and goes on afterwards.
- What became of a parcel here is noted down before the server is told, with the result, so that something declined does not come again after a restart. Not on the desktop what did not open: anybody can make up such notes, and nothing of it is here.
- Something that waited and is not in the list any more, or whose server says that keeping files is switched off, is said (H26), never just gone from the list. A server that says nothing about keeping files is an older one that was put back: it knows of nothing, so everything here goes on waiting as it is, and it still counts when the newer one is back.
- While a transfer is running on Android, the same service, processor and Wi-Fi lock as for other files.
- **On Android:** `com/clipcascade/held`. `HeldContent.kt` (records), `HeldNotes.kt`, `HeldClient.kt` (requests) and `HeldMoves.kt` (upload and download) know nothing about devices that are off, `HeldFiles.kt` does. The list of devices is asked for with each `DEVICES`, each `HELD`, and every 10 seconds while the screen is open.
  An end that the phone has shown is deleted from the server at once, so that it is news only once. The person who cancels something that waits sees "Đang hủy…" until the server has answered, because the other device may have it by then.
  Only the first of these reasons is said: too old (H5), switched off (H4), encryption off (H6).
  A request that got no answer is made again after 5, 10, 20, 40, then 80 seconds, only one however many want it.

## 6. Links

**Addresses.** `<server>/get#1,<id>,<S>` and `<server>/give#1,<inbox id>,<P>`. The server's address is the one that the app uses. When that is `http://` and not localhost the app says before making a link that others cannot open it (L2), and makes none.

### Receive links

An **inbox** is made by one device: `d`, `P` a P-256 pair, `d` kept sealed on that device only. Its files come to that device.

| | |
|---|---|
| `POST /inboxes` | `{"id":"<22 letters>","seconds":3600\|86400\|604800,"mostBytes":n}` → 201 without a body, 200 when the same login says the same again. 400 `form`, 403 `off`, 409 `exists`, 413 `tooLarge` (`mostBytes` is more than `inboxBytes`), 429 `tooMany` (10 for an account, all that `GET /held` lists) |
| `DELETE /inboxes/{id}` | Every device of the account. What has come and was not taken goes too → 204, also when it is not there |

`GET /held` has the inboxes of the account: `"inboxes":[{"id","mine":true,"secondsLeft","mostBytes","usedBytes","waiting":2}]`. `mine`: made by this login. `waiting`: parcels that are ready. `forMe` has these for the device that made the inbox, with `"kind":"inbox"` and `"inbox":"<inbox id>"`; both ids are needed to open the note.

- **`mostBytes`** counts `heldBytes` of everything that comes through the link, once: what is taken or declined makes no room again, and neither do tries that broke off. A visitor can announce as long as `usedBytes`, which has what is announced too, stays below it. What was announced may still come after broken tries, until twice `mostBytes` have come.
- What lies there counts in the account's room (`usedBytes` of the account), of which all inboxes together have at most `inboxBytes`, but not among its 100 parcels.
- **After its time** an inbox takes nothing new. What has begun may still finish, and what waits stays for its 7 days. The inbox stays in the list with `secondsLeft` 0 until nothing waits.
- What became of a parcel is told to nobody: after `taken` it is in no list.

**Nothing from a stranger is fetched before the person has pressed Nhận**, and the app shows name, number, size and who the visitor says they are, with L7. **Không nhận** says `declined`. Files are never opened by the app. On Windows each gets the mark of the web (`Zone.Identifier`, `ZoneId=3`) before anything is in it, so that Windows warns before a program runs, as after a download. A disk that cannot keep the mark is no error. Files of one's own devices get none.

### For people without an account

No session is used or made, no cookie read, no CSRF token needed. `Origin`, where there is one, must be this server. Limits by address as in SHARE.md: `ShareGuard`'s rules for how a request's address is found, 60 requests to begin a parcel or a download, with a right id or a wrong one, and one more every 10 seconds, else 429 `{"reason":"wait","minutes":n}` with `Retry-After`; 4 at a time with records or a JSON body, 32 for all visitors, 8 for one link, 16 for the links of an account, else 429 `busy`. An unknown, ended or malformed id is always the same 404 `{"reason":"gone"}`, after the same work.

| | |
|---|---|
| `GET /get`, `GET /give` | The pages. Content policy, referrer and caching as `/share`. Also when links are off: the page then says so |
| `GET /open/links/{id}` | `{"note","plainBytes","secondsLeft"}`, and `"usedUp":"day"\|"month"` while the traffic that is left is not enough for all of it. Does not count as a download |
| `POST /open/links/{id}/downloads` | No body. Takes one download → 200 `{"ticket":"<22 letters>"}`, good for 6 h and for this parcel, header `X-Ticket` below. A link without downloads left is `gone`. 429 `usedUp` with `until` takes none |
| `GET /open/links/{id}/records/{n}?count=4` | As in section 4, with the ticket. A ticket gives out at most twice the size of the parcel, then it is `gone` |
| `DELETE /open/links/{id}/downloads` | With the ticket: the visitor has everything → 204, and the ticket is over |
| `GET /open/inboxes/{id}` | `{"secondsLeft","bytesLeft"}`, and `"usedUp"` while not one more record may come. `bytesLeft` is the largest `heldBytes` that would be taken now |
| `POST /open/inboxes/{id}/parcels` | `{"id","note","plainBytes"}` → 200 `{"ticket","received":0,"records":78}`. The same again gives a new ticket for the old one and says how many records are there. 400 `form`, 409 `exists`, 413 `tooLarge`, 429 `full` (the link or the account has no room for it), 429 `tooMany` (20 parcels wait in an inbox, or 4 are `coming`), 429 `usedUp`, 507 `serverFull` |
| `GET …/parcels/{parcel}` | With the ticket → `{"received":n}`, or what the next `PUT` would be refused for: after a break nobody sends 8 MiB in vain |
| `PUT …/parcels/{parcel}/records/{n}`, `POST …/parcels/{parcel}/ready`, `DELETE …/parcels/{parcel}` | As in section 4, with the ticket, and 429 `full`. After `ready` the ticket is only good for saying `ready` again |

403 `off` for all of them when links are off. Links that were made before then stay until their time, do nothing, and can be deleted.

Bodies are `application/json` or `application/octet-stream`, exactly, else 415. A refusal that comes before the body was read cuts the connection after the answer, so a client that is still sending may see only a broken connection: it asks with the `GET` above.

Tickets are in memory only, compared in constant time, at most 500 for a link, then the one used least lately goes. What was refused, for example with `busy`, does not count. After a restart of the server a page asks for a new one; for a link that costs another download.

**The last download.** Once it is taken the link is `gone` for everybody else, its content stays for 6 h at most, until everybody with a ticket has said that they are done, and then its state is `usedUp`. In `GET /held` it is `ready` with `"downloadsLeft":0` until then. `downloadsLeft` is only there when `downloads` is not 0.

**Traffic.** Records count for the account. Everything else that these requests and pages send counts for the address, in the 72 MiB that everybody may load of the public pages (SHARE.md), then 429 `wait`.

When the traffic of the day or month is used up the pages say so and when to try again; the owner sees it as well.

**The pages** (`held-core.js` is the protocol, `held-page.js`, `get-page.js` and `give-page.js` the pages) are made like `/share`: own scripts only, Vietnamese and English, light and dark, phone first, text put in as text. `/get` shows name, number, size, how long it lasts, and one button. It says that the files come from somebody with a link, not from ClipCascade. Saving as `share-save.js` and `share-zip.js` do it: to a file or folder that the visitor chooses where the browser can (Chrome and Edge on a computer), else kept in memory up to 1 GiB, 300 MiB on a phone. What is larger than that is said before, without the button. The first list is checked against the note: other numbers there are `damaged`. `/give` has a field for the visitor's name, a button and a drop area for files and folders, progress, and says at the end that it has arrived. It tells people to send only when they know who gave them the link (L24), and promises no more about the server than section 2 does. Without `crypto.subtle` (an `http://` address) both say why it cannot work. What follows the `#` stays in the address, so the page can be loaded again.

Both go on by themselves for 10 minutes when the network breaks, then with a button for as long as the page is open. Somebody who stops a download, or could not save it, can begin again with the same ticket. Stopping or closing `/give` deletes what has come.

**In the apps:** in the window or screen for sending files, a third choice beside devices: **Tạo link tải**, with the time (1 day chosen) and number of downloads (no limit chosen), then the link with **Sao chép** (Android also **Chia sẻ**) and a QR code. And a page **Link của tôi** with all links and inboxes, what is left, **Sao chép**, **Xóa**, and **Tạo link nhận tệp**: how long, and how much may come (100 MB chosen, 1 GB, or `inboxBytes`; what is more than that is left out).

**On the desktop** (`held/links.py`, `held/link_book.py`, `gui/link_pages.py`) all of it is in the window for files:

- **Tạo link tải…** stands below the devices. How long and how often are asked on a page over the window, and when the link is ready it opens by itself, with the QR code, unless the person is doing something else there. The row in the list has **Xem link**.
- **Sao chép** as on Android: with encryption off the link stays on this computer, since the server would read `S`.
- **Link của tôi** is a page of the same window, opened from its foot and from the tray. What came with a receive link waits at the top of the window, three at first, once with L7 for all of them.
- Only the first of these reasons is said: too old (LD4), switched off (H4), links off (L3), address (L2).
- **Nhận** counts also while sync or receiving files is paused, since the person asks for it. It is not remembered over an end of the app: then it is asked again, without another notice.
- The secrets lie in a file of their own, sealed like the history. When the password store cannot be used a download link is made all the same and LD5 says that the app forgets it; a receive link is not made (LD6), because nobody could open what comes. A key that is only out of reach never makes a parcel `unreadable`.
- A link stays known to the account that made it: another account that signs in on the same computer does not see it, and it is not forgotten.
- How a link ended is shown on the page until it is closed. Then the device that made it deletes it on the server, and the others remember that they have said it.
- Deleting a receive link asks when something waits in it. A visitor's `gone` in the middle is said with LD9.

**When a login ends** its inboxes end. Download links belong to the account and stay after a new password; the page **Link của tôi** has **Xóa tất cả link**.

**On Android:** `held/HeldLinks.kt` has the list and the secrets, `HeldFiles.kt` moves the files, `LinkRules.js` has the words. The secrets are kept with the name of the account and the server's address, so a list of another account says nothing about them; when the server has moved, its links have the new address. **Link của tôi** stands on the Share tab too, also while Share is off.

- A link upload in the list says "Link đã sẵn sàng" and has **Xem link**, which shows the link, **Sao chép**, **Chia sẻ** and the QR code.
- **Sao chép** goes to the person's other devices like everything that is copied in the app. With encryption off it does not, since the server would read `S`.
- How a link has ended is said until the person has seen the list, also after a restart. Then the phone deletes it from the server's list. Only the device that made it says so.
- **Nhận** counts also while sync is paused and with "receive files" off, because it is a tap. What strangers sent has a queue of its own, so nothing of one's own devices holds it up. The yes is not kept over a restart, and not when there was no room: then the request is there again.
- The link itself is not in the state that the screens hear all the time. A screen asks for it when it shows or copies it.
- To test on an emulator: `adb reverse` gives the phone a `localhost` that is the server.

## 7. Texts

`{hours}` rounds up. Apps use the words of DESIGN.md and the ones they have.

| | Vietnamese | English |
|---|---|---|
| H1 heading | Đang tắt, máy chủ giữ giúp tối đa 24 giờ | Off now. The server keeps the files for up to 24 hours |
| H2 | Tệp được mã hóa trên máy này. Máy chủ không đọc được, và xóa ngay khi {device} nhận xong. | Files are encrypted on this device. The server cannot read them and deletes them as soon as {device} has them. |
| H3 | Cập nhật ClipCascade trên {device}, bật mã hóa ở đó, rồi mở app một lần để dùng được. | Update ClipCascade on {device}, switch encryption on there, and open it once to use this. |
| H4 | Máy chủ này chưa bật việc giữ tệp. Người quản lý máy chủ bật bằng `CC_HELD_FILES_ACCOUNT_MiB`. | This server does not keep files. Whoever runs it can switch this on with `CC_HELD_FILES_ACCOUNT_MiB`. |
| H5 | Hãy cập nhật máy chủ để gửi được khi máy kia đang tắt. | Update the server to send to a device that is off. |
| H6 | Bật mã hóa để gửi được khi máy kia đang tắt. | Switch encryption on to send to a device that is off. |
| H7 | Đang gửi lên máy chủ | Sending to the server |
| H8 | Đang chờ {device} bật lên. Còn {hours} giờ. | Waiting for {device} to come on. {hours} h left. |
| H8 while {device} is on, but paused, not receiving or without room | Đang chờ {device} nhận. Còn {hours} giờ. | Waiting for {device} to receive it. {hours} h left. |
| H9 | {device} đã nhận. | {device} has received it. |
| H10 | {device} chưa nhận trong 24 giờ nên máy chủ đã xóa tệp. Hãy gửi lại. | {device} did not receive the files within 24 hours, so the server deleted them. Send them again. |
| H11 | {device} đã đăng xuất nên không nhận được tệp này. | {device} was signed out, so it could not get these files. |
| H12 | {device} không mở được tệp vì dùng khóa khác. Đăng xuất rồi đăng nhập lại trên máy đó. | {device} uses a different key and could not open the files. Sign out and in again there. |
| H13 | Tệp bị hỏng trên đường. Hãy gửi lại. | The files were damaged on the way. Send them again. |
| H14 | Máy chủ đang giữ {used} trong mức {limit} của bạn. Hủy bớt tệp đang chờ hoặc link rồi thử lại. | The server already keeps {used} of your {limit}. Cancel files that wait, or links, and try again. |
| H15 | Tệp quá lớn. Máy chủ này giữ tối đa {limit} cho mỗi tài khoản. | Too large. This server keeps up to {limit} for each account. |
| H16 | Ổ đĩa của máy chủ gần đầy nên chưa nhận thêm được. | The server's disk is almost full, so it cannot take more now. |
| H17 | Hôm nay đã hết mức truyền qua máy chủ. Hãy thử lại ngày mai. (Month: Tháng này … tháng sau.) | Today's traffic through the server is used up. Try again tomorrow. (This month's … next month.) |
| H18 | Gửi lúc máy này đang tắt | Sent while this device was off |
| H19 button | Hủy gửi | Cancel sending |
| H20 `tooMany` | Đang có quá nhiều lần gửi chờ ở máy chủ. Hủy bớt rồi thử lại. | Too much is waiting on the server already. Cancel some of it and try again. |
| H21 after 10 minutes | Chưa gửi được tệp lên máy chủ. Bạn kiểm tra mạng của máy này rồi gửi lại. | The files did not get to the server. Check the network on this computer, then send them again. |
| H22 ended while receiving | Máy chủ không còn giữ tệp này. Bạn gửi lại từ {device} nhé. | The server no longer has these files. Send them again from {device}. |
| H23 no space here | Máy này không đủ chỗ trống. Bạn dọn bớt nhé. Máy chủ vẫn giữ tệp, lần kết nối sau tệp sẽ tự về. | This computer does not have enough free space. Make room. The server still has the files, and they come with the next connection. |
| H24 title of the notice with H8 | Máy chủ đang giữ tệp | The server has the files |
| H25 while receiving is held back | Đang chờ vì đồng bộ hoặc nhận tệp đang tạm dừng | Waiting, because sync or receiving files is paused |
| H26 not on the server any more | Máy chủ không còn giữ tệp này. Nếu {device} chưa nhận được thì bạn gửi lại nhé. | The server no longer has these files. If {device} has not received them, send them again. |
| H27 button for old logins too | Hiện mọi máy đang tắt ({count}) | Show everything that is off ({count}) |
| H28 the traffic is used up while receiving, once | Hôm nay đã hết mức truyền qua máy chủ. Máy chủ vẫn giữ tệp, tệp sẽ tự về sau. (Month: Tháng này …) | Today's traffic through the server is used up. The server still has the files. They come later. (This month's …) |
| L1 | Ai có link này đều tải được. Chỉ gửi cho người bạn muốn. | Anybody with this link can download. Send it only to people you mean to have it. |
| L2 | Người khác chưa mở được link từ máy chủ này, vì địa chỉ của nó là `http://`. Link cần máy chủ có HTTPS. | Others cannot open links from this server yet, because its address is `http://`. Links need a server with HTTPS. |
| L3 | Máy chủ này chưa bật link. Nếu đó là máy tính ở nhà bạn, hãy mở lại máy chủ bằng `start-server.bat`. Nếu không, người quản lý máy chủ đặt `CC_LINKS_ENABLED=true`. | Links are switched off on this server. If it is your computer at home, start it again with `start-server.bat`. Otherwise, whoever runs it can set `CC_LINKS_ENABLED=true`. |
| L4 page | Link này không còn dùng được. Có thể đã hết hạn, hết lượt tải, hoặc người gửi đã xóa. | This link no longer works. It may have expired, have no downloads left, or have been deleted by the sender. |
| L5 page | Link thiếu phần sau dấu `#`, nên không mở được tệp. Hãy chép lại cả link. | The part of the link after `#` is missing, so the files cannot be opened. Copy the whole link again. |
| L6 page | Hãy mở link này bằng https. Trình duyệt chỉ mở được tệp mã hóa trên trang HTTPS. Địa chỉ này là `http://`. Hãy hỏi người đưa link địa chỉ bắt đầu bằng https. | Open this link with https. Browsers open encrypted files only on HTTPS pages. This address is `http://`. Ask whoever gave you the link for an address that begins with https. |
| L7 app | Tệp này đến từ người có link nhận của bạn, không phải từ máy của bạn. Chỉ nhận nếu bạn đang chờ. | This comes from somebody with your receive link, not from a device of yours. Take it only if you expect it. |
| L8 page, links are off | Máy chủ này chưa bật link. Người quản lý máy chủ có thể bật lên. Bạn hãy báo cho người đã đưa link này. | Links are switched off here. The person who runs this server can switch them on. Tell whoever gave you this link. |
| L9 `/get`, ended in the middle | Link đã dừng trước khi tải xong. Có thể đã hết hạn hoặc bị xóa. Hãy nhờ người gửi tạo link mới. | It ended before everything was here. It may have expired or been deleted. Ask the sender for a new one. |
| L10 `/get`, `damaged` | Tệp bị hỏng trên đường. Hãy tải về lần nữa. Nếu vẫn vậy, nhờ người gửi tạo link mới. | The files were damaged on the way. Download them once more. If that does not help, ask the sender for a new link. |
| L11 `/get`, too large | Trình duyệt này chỉ nhận được tối đa {max} một lần. Hãy mở link này bằng Chrome hoặc Edge trên máy tính. | This browser can only take {max} at once. Open this link in Chrome or Edge on a computer. |
| L12 `/get`, not saved | Chưa lưu được tệp vào đây. Hãy chọn chỗ khác rồi thử lại. | The files could not be saved here. Choose another place and try again. |
| L13 `/get`, always | Tệp này đến từ người đã đưa link cho bạn, không phải từ ClipCascade. Chỉ mở khi bạn biết đó là ai. | These files come from whoever gave you the link, not from ClipCascade. Open them only when you know who that is. |
| L14 `/give`, `gone` | Link này không nhận tệp nữa. Có thể đã hết hạn, hoặc người tạo đã xóa. Hãy hỏi họ link mới. | This link takes no more files. It may have expired, or the person who made it has deleted it. Ask for a new one. |
| L15 `/give`, more than fits | Phần này cần {size}, mà link chỉ còn gửi được {left}. Hãy chọn ít hơn, hoặc xin link mới. | This takes {size}, and only {left} can still be sent with this link. Choose less, or ask for a new link. |
| L16 `/give`, `full` | Link này đã hết chỗ. Hãy nhờ người tạo link nhận bớt tệp đang chờ, hoặc xin link mới. | This link has no room left. Ask the person who made it to take what is there, or for a new link. |
| L17 `/give`, `tooMany` | Đang có nhiều tệp chờ người kia nhận. Hãy nhờ họ nhận bớt rồi thử lại. | A lot is waiting for the other person already. Ask them to take it, then try again. |
| L18 `/give`, `serverFull` | Ổ đĩa của máy chủ gần đầy nên chưa nhận thêm được. Hãy thử lại sau. | The server's disk is almost full, so it cannot take more now. Try again later. |
| L19 pages, `usedUp` | H17 | H17 |
| L20 pages, `wait` | Mạng của bạn vừa dùng link quá nhiều lần. Hãy thử lại sau {count} phút, hoặc dùng mạng khác. | Too many links were used from your network. Try again in {count} minutes, or use another network. |
| L21 pages, 10 minutes without network | Mất mạng quá 10 phút. Phần đã xong vẫn còn, miễn là bạn chưa đóng trang này. | There was no connection for 10 minutes. Everything up to here stays as long as this page is open. |
| L22 `/give`, stopped | Bạn đã dừng. Máy chủ không giữ lại gì. | You stopped this. Nothing of it stays on the server. |
| L23 `/give`, at the end | Đã gửi xong. Tệp đã mã hóa và đang chờ trên máy chủ. Người kia bấm Nhận trong ClipCascade là lấy được. | Everything has arrived. It waits on the server, encrypted, until the other person presses Receive in ClipCascade. |
| L24 `/give`, always | Chỉ gửi khi bạn biết ai đã đưa link này cho bạn. | Send files only if you know who gave you this link. |
| L25 app, `tooLarge` for a link | Tệp quá lớn. Mỗi link trên máy chủ này chứa tối đa {limit}. | Too large. A link on this server takes up to {limit}. |
| LD1 | Tạo link tải… / Tiếp / Tạo link / Link của tôi / Tạo link nhận tệp… / Xem link / Mã QR / Sao chép link / Xóa tất cả link | Make a download link… / Next / Make link / My links / Make a receive link… / Show link / QR code / Copy link / Delete all links |
| LD2 below the choice | Dành cho người không cài ClipCascade. Họ mở link bằng trình duyệt và tải tệp về. | For people without ClipCascade. They open the link in a browser and download the files. |
| LD3 server on this computer | Máy chủ chạy trên chính máy này, nên link chỉ mở được ở đây. | The server runs on this computer, so this link opens only here. |
| LD4 | Hãy cập nhật máy chủ để tạo được link. | Update the server to make links. |
| LD5 password store, download link | Kho mật khẩu của máy không có hoặc đang khóa, nên app sẽ quên link này khi bạn thoát. Bạn chép link ngay nhé. | This computer's password store is missing or locked, so ClipCascade forgets this link when you quit. Copy it now. |
| LD6 password store, receive link | Kho mật khẩu của máy không có hoặc đang khóa, nên sau này không mở được tệp gửi qua link nhận. Bạn mở khóa hoặc bật kho rồi thử lại. | This computer's password store is missing or locked, so files sent with a receive link could not be opened later. Unlock or turn on the store, then try again. |
| LD7 with a receive link | Ai có link này đều gửi được tệp cho bạn. Chưa có gì về máy này trước khi bạn bấm “Nhận”. | Anybody with this link can send you files. Nothing comes to this computer before you press “Receive”. |
| LD8 how it ended | Đã hết hạn. / Đã hết lượt tải. / Đã bị xóa, hoặc máy chủ không còn giữ. | Its time is over. / All downloads have been used. / It was deleted, or the server no longer has it. |
| LD9 ended while receiving | Máy chủ không còn giữ tệp này. Bạn nhờ {device} gửi lại nhé. | The server no longer has these files. Ask {device} to send them again. |
| LD10 `tooMany` for an inbox | Bạn đang có 10 link nhận. Xóa bớt rồi thử lại. | There are 10 receive links already. Delete one and try again. |
| LD11 all links | Mọi link tải và link nhận của tài khoản ngừng dùng được ngay, cả link tạo trên máy khác. Tệp bạn chưa nhận cũng bị xóa. | All download and receive links of your account stop working at once, also those from other devices. What you have not received yet is deleted too. |
| LD12 the notice | Có người gửi tệp cho bạn | Somebody has sent you files |
| LD13 where it came from | Gửi qua link của bạn | Sent with your link |
| LD14 links of others | Link tạo trên máy khác / Link nhận tệp của máy khác | Link made on another device / Receive link of another device |
| LA1 too old | Hãy cập nhật máy chủ để dùng link. | Update the server to use links. |
| LA2 sync is off | Link cần đồng bộ đang bật. Bật đồng bộ ở mục Đồng bộ rồi quay lại. | Links need sync. Start it on the Sync tab, then come back. |
| LA3 beside the button | Cho người không cài app này. Họ mở link bằng trình duyệt rồi tải tệp về. | For people without this app. They open the link in a browser and download the files. |
| LA4 localhost | Địa chỉ máy chủ là localhost, nên link chỉ mở được trên chính điện thoại này. | The server’s address is localhost, so the link opens on this phone only. |
| LA5 row | Link đã sẵn sàng. | The link is ready. |
| LA6 the key could not be kept | Điện thoại này chưa lưu được khóa của link nên chưa tạo link. Bạn dọn bớt chỗ trống rồi thử lại. | This phone could not keep the key of the link, so there is none. Make room, then try again. |
| LA7 `gone` while a link is made | Máy chủ đã bỏ tệp giữa chừng. Hãy tạo link lại. | The server dropped the files on the way. Make the link again. |
| LA8 receive link | Người khác mở link bằng trình duyệt rồi gửi tệp cho bạn. Tệp nằm chờ ở máy chủ, đã mã hóa, tới khi bạn bấm Nhận. | Others open the link in a browser and send you files. These wait on the server, encrypted, until you press Receive. |
| LA9 L1 for a receive link | Ai có link này đều gửi tệp cho bạn được. Không có gì về máy này trước khi bạn bấm Nhận. | Anybody with this link can send you files. Nothing comes to this phone before you press Receive. |
| LA10 `tooMany` receive links | Đang có quá nhiều link nhận. Xóa bớt rồi thử lại. | There are too many receive links already. Delete one, then try again. |
| LA11 request | Có người gửi tệp cho bạn. Tên người gửi tự ghi: {name} | Someone sends you files. The sender’s name, as they typed it: {name} |
| LA12 notice | Có tệp chờ bạn nhận. {files}, {size}. Từ người có link nhận của bạn. Bấm để xem. | Files wait for your answer. {files}, {size}. From somebody with your receive link. Tap to look. |
| LA13 row of what came | Qua link nhận của bạn: {name} | Through your receive link: {name} |
| LA14 no room | Điện thoại này không đủ chỗ trống. Bạn dọn bớt rồi bấm Nhận lần nữa. | This phone does not have enough free space. Make room, then press Receive again. |
| LA15 `gone` while it comes | Máy chủ không còn giữ tệp này. Hãy nhờ người kia gửi lại. | The server no longer has these files. Ask for them once more. |
| LA16 `damaged` | Tệp bị hỏng trên đường. Hãy nhờ người kia gửi lại. | The files were damaged on the way. Ask for them once more. |
| LA17 ended | Đã dừng: hết lượt tải. / Đã dừng: hết hạn. / Đã dừng: máy chủ không còn link này. Có thể bạn đã xóa trên máy khác. | Ended: all downloads were used. / Ended: its time is over. / Ended: the server no longer has it. Perhaps it was deleted on another device. |
| LA18 delete with files in it | Xóa link này? Tệp đang chờ bạn nhận trong link này cũng bị xóa. | Delete this link? What waits in it for you is deleted too. |
| LA19 delete all | Xóa tất cả link? Không ai dùng được các link này nữa, kể cả link tạo trên máy khác. Tệp đang chờ bạn nhận cũng bị xóa. | Delete all links? Nobody can use them any more, also those from your other devices. What waits for your answer is deleted too. |

## 8. Who may do what

| | Sender's login | Other logins of the account | Receiver's login | Somebody with the link | Others |
|---|---|---|---|---|---|
| Read a `device` parcel | no | no | yes | | no |
| Delete a `device` parcel | yes | no | `taken` | | no |
| Read a `link` | | not without the link | | yes, while it counts | no |
| Delete a `link` | yes | yes | | no | no |
| Read an `inbox` parcel | only while sending, never back | no | yes | no | no |
| Delete an inbox with what is in it | | yes | yes | no, only what they are sending | no |

What is not allowed is answered like what is not there: 404 `gone`.

## 9. Test vectors

`docs/v1/held_vectors.json`, made by `scripts/v1/held_vectors.py` with `ClipCascade_Desktop/src/tests/held_reference.py`: notes of the three kinds, small contents with their records for given nonces, sizes, lists that are refused, and changed records with the reason. Desktop, Android and the pages check all that concerns them.

All parts together: `scripts/v1/e2e/held_check.py` has two real desktop apps and the phone's own code without a phone at the real server, with breaks, restarts and everything that ends a parcel (in "V1 end to end"). The parts `computer` and `keys` of `ClipCascade_Mobile/scripts/smoke/walk.py` do it with the whole app on a phone. `computer` has the links too, and `links` has only them.

Links: `scripts/v1/e2e/links_check.py`, with somebody in a real Chrome who opens exactly the address that the app shows.

## 10. Order

1. This page, the vectors. 2. Server part of sections 3 and 4 without links; desktop; Android, at the same time. 3. Two real devices with a real server. 4. A review. 5. Section 6 the same way. 6. A review for security of everything, by people who did not write it.
