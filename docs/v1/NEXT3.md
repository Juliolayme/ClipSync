# Gửi tiếp khi đứt mạng, gửi cả thư mục, báo có bản mới

Ngày chốt: 30/12/2026. Bạn đã chọn làm cả ba. Chi tiết do Claude quyết, theo vai trò PM. Phần dưới viết bằng tiếng Anh vì dành cho người viết mã.

## Người dùng nhận được gì

- **Gửi tiếp khi mạng đứt:** đang gửi mà mất mạng thì hai máy hiện "Đang chờ mạng, sẽ tự gửi tiếp" và giữ phần đã nhận. Có mạng lại trong 10 phút thì gửi tiếp từ chỗ dừng, kể cả khi đổi từ Wi-Fi sang 4G. Vẫn hủy được trong lúc chờ. Tắt hẳn app thì phải gửi lại.
- **Gửi cả thư mục:** chọn thư mục (trang Chia sẻ còn kéo thả được), máy nhận có đúng thư mục đó với các thư mục con. Không phải nén. Thư mục trống không được gửi.
- **Báo có bản mới:** app Windows, Android và trang quản trị cho biết khi có bản mới, có nút mở trang tải và nút bỏ qua bản này. App không tự cài. Phần này chỉ báo được sau khi bạn phát hành bản đầu tiên.

Hai chức năng đầu có ở **Gửi tệp** (giữa các máy của bạn) và ở tab **Chia sẻ**. Hai máy đều phải dùng bản 3.12.0 trở lên. Máy kia dùng bản cũ thì gửi tệp vẫn như trước, còn thư mục thì app nói rõ là máy kia cần cập nhật.

## 1. What an app can do

`HELLO` on `/filesharing` carries `"features":"resume folders"`; `DEVICES` gives each device's words back (no field: none). An older server drops them. Nothing below is used towards a
device without the word. In Share both sides say it in `hello` and `key`: `"can":["resume","folders"]`; older versions ignore the field.

## 2. Resume, in Send files (`/filesharing`)

Applies to a transfer in the phase of moving, when both devices have `resume`. These count as a lost line and no longer end it: a broken or silent connection (30 s without movement; at once when
the phone's network goes), this device or the other one losing the server while the files go through it. A damaged record, a changed or unreadable file, no space, a cancel, turning off, signing out and quitting still end it.

- **Paused:** both sides close the connection and keep the transfer: the receiver its part file, the hash so far and what is finished, the sender its place in the list. The transfer keeps its slot in its
  direction. It ends after 10 minutes without a new connection, with a sentence of its own, and the part file goes. The next pause has 10 minutes again if something has arrived in between; a line that
  breaks again and again without moving anything does not wait for ever. Nothing is kept over a restart of the app.
- While a transfer can still go on, the app tells the server no new name: the other device looks for the old one.
- **The sender asks**, at once and then every 3 s while the other device is in the list: `{"op":"resume","transfer":T,"as":U,"proof":P,"addresses":[…],"port":n}`. `U` is a fresh UUID for each try. Asked are the device with
  the same id **and** those with the same name and kind, each with a `U` of its own: after a silent loss the server lists the old connection for up to two minutes beside the new one, and only the new one answers.
  An answer counts only for the latest `U`. So that an answer that takes longer than 3 s is ever in time, the gap grows, up to 12 s.
- **The receiver answers** `{"op":"resumed","transfer":T,"as":U,"proof":P2,"index":i,"offset":n,"addresses":[…],"port":n}`: file `i` in the list and the bytes of it that are written (`i` = number of files when all are finished, -1 when the
  list of a folder has not arrived in full). When it had not noticed the loss yet, it drops its old connection first. When all is saved already it answers with `"done":true`, `index` the number of files and `offset` 0, and the sender is done; it remembers this for 15 minutes.
  For as long it answers for a transfer that ended otherwise with `cancel` and the reason why.
  A receiver that does not know `T` answers `{"op":"cancel","transfer":T,"reason":"error"}`; the sender ends when nobody it asked knows it.
  An **offer** from the device whose transfer is paused (same id, or the only one with its name and kind) ends that one and is taken, not declined with `busy`: a sender that still had the first would keep its slot and offer nothing.
- `P = base64(HMAC-SHA256(secret, "resume" | T (16 raw bytes) | U (16 raw bytes)))`, `P2` the same with `"resumed"` and, after U, the index and the offset as two 8-byte big-endian signed numbers. Checked in constant time;
  a wrong one is ignored. A `U` is good once, and never the id of the transfer itself, which would give the keys of the first connection again.
- **From here on `U` stands wherever the connection used the transfer id**: the proof on TCP, the salt of the record keys, the relay frames, `RELAY_REFUSED`, and `{"op":"relay","transfer":U}`. `secret` stays. So every connection has keys of its own and
  counters begin at 0 without a nonce being used twice. `cancel` keeps using `T`. A late word about an old `U` is ignored.
- Direct first (8 s), otherwise the relay when **what is left** is within the limit, as at the start. When neither works: paused again, not ended, unless the relay is used up (`RELAY_REFUSED`): then it stays paused and waits for a direct way.
  `RELAY_REFUSED` on the very first connection (for `T`) still ends the transfer, on both sides, so that the user hears about the limit at once instead of waiting for a network that is there.
- The first record is file start with `{"index":i,"offset":n}`, then the data from there. The receiver checks both. `offset` is left out when 0. After `index` -1 it is the list, once more
  from its start; after the number of files it is type 4. The hash is always that of the whole file: the sender keeps snapshots of it for the
  places it can be sent back to (not more than the 4 MiB window behind), or reads the start again when it has none, and asks with a new `U` when that took longer than 3 s. A file whose size or time of change differs from before ends the transfer as changed.
- Progress (type 5) goes on counting over the whole transfer. Speed and time left begin anew. Cancel works while paused: the other device hears of it as soon as it is there, in answer to `resume` at the latest.
  So whoever ends a transfer tells every device that could be the other one, now and for 10 minutes each new one that appears. A device that does not know `T` ignores that.
- The phone keeps its foreground service while paused and looks for the network with a network callback, not by asking all the time.

Compared and settled in the review (30/12/2026). Both apps do this:

- **Before the first record.** The receiver counts as moving from its `accept` on: the sender may have said `relay` or sent a first record that never came. It answers a `resume` then too, with index 0 (-1 for a folder), and after 30 s
  without a first record it is paused, not ended. The sender counts as moving from its first record on; what breaks before that ends the transfer.
- **Which question counts.** The receiver goes with the newest `resume`, whatever it was doing. The sender takes only an answer to its last question. The gap between two questions grows to 12 s when nobody answers or when answers come too late.
- **One connection for each id.** What the server passes on once more for an id whose connection has ended, `relay` and records, is not heard: answering it would use a key and its counter a second time.
- **The first record** is file start only when a file is to come: with `i` = number of files it is type 4, with -1 the list from its beginning.
- `done` and a `cancel` with the reason why are answers for 15 minutes; the word that a transfer ended goes to every id that looks like the other device, once each, and for at least 10 minutes to each new one.
- **30 s are not needed** when the receiver, or the sender itself, is there under a new id and nothing has moved for 3 s: the sender then drops the line and asks. Without this, a change of network costs half a minute.
- **An answer is good for the ids it was asked under** (02/01/2027, D298). When the sender or the receiver gets another id after the question, or the phone another network, the sender gives up that try at once and asks anew, without waiting for the
  next 3 s or the 8 s for a direct way. The receiver hears `relay` only from the id that asked, so the sender used to send into nothing for 30 s. Only the sender needs this; every receiver since 3.12.0 goes with the newest question.
- **Reading the start of a file again** comes before the connection, and a new question after it when it took longer than 3 s: nobody waits longer than 30 s for the first record. Where nobody can tell a file's time of change (some Android apps),
  the start is always read again: only then the hash shows that it changed.
- The 10 minutes begin anew only once something has come over the new line, not already when it is made.

## 3. Folders, in Send files

Needs `folders`. A selection with at least one folder is one transfer: folders and single files together.

- Offer: `"files":[]` and `"list":{"count":N,"bytes":T,"name":"Ảnh Đà Lạt","folders":1}`; `name` is the folder's, or that of the first item, `folders` the number of folders chosen. The receiver checks free space with `bytes`. N 1 to 20,000.
- After connecting, before the first file: records of type 7, each a JSON array of `["Ảnh Đà Lạt/Ngày 1/a.jpg",12345]`, at most 256 KiB, until N entries have come. Then the files as always.
- The server closes a connection for which more than 8 MiB wait, and counts 256 bytes for each record on top of its size. So the sender keeps the list within 4 MiB, counts it as on its way until the first progress, and never has more
  than 2,000 files sent to the end but not yet reported (one report for each file end; files of zero bytes too). "Finished" on the sender's screen is what has been reported, not what has been sent.
- Paths use `/`, 1 to 32 parts, at most 1,000 bytes in UTF-8, NFC. No empty part, `.`, `..`, `\`, drive, or control character; none twice, also not when upper and lower case count as the same; no file that is also a folder. Each part goes through the same rules as
  file names, except that a name keeps the dots it begins with (`.gitignore`; Downloads on Android 10 and later take nothing hidden, so there it becomes `_.gitignore`). "The same" is meant after lower case without a language. A sender whose folder has two such names, or two that are the same in NFC, sends the second one with ` (1)`;
  a receiver does that for names that only become the same through its own rules (`a?.txt` and `a*.txt`), and never refuses a folder for them. `Straße.txt` and `Strasse.txt` are two names. A list that breaks this, or whose sum is not `bytes`, ends the transfer as damaged.
- The sender leaves out empty folders, links and junctions, what it may not read (and says how many of these two), and `.DS_Store`, `Thumbs.db`, `desktop.ini`. It counts before it offers, off the UI thread, and says so while it counts. Above 20,000 files, above 4 MiB of list, or with a path that is too long or too deep, nothing is offered:
  "pack it into a zip file". Such files are not left out like unreadable ones, because somebody would miss them later.
- Relay: N × 128 bytes and the size of the list count on top of the size when it asks whether the limit is enough; when going on, only for the files that are left.
- The receiver chooses a free name for each top folder once (` (1)` behind it) and puts everything in there, single files beside it. It never writes outside of the receive folder, also not through a link that lies there. Files that are finished stay when the transfer ends early.
- Screens show the folder's name, "123 / 500 tệp" and the bytes. "Mở thư mục" opens the received folder.
- A folder with nothing to send is said at once and not offered.
- Whether the **server** is too old shows in the app's own entry in `DEVICES`: it has no words either.
- "Mở thư mục" opens the folder itself when it came alone, otherwise the place where all of it is. Folders that were made for files that never came are removed when they are empty.
- Windows and Tkinter: a button **Chọn thư mục…** beside the one for files. Each choice takes the place of the one before. Android: `ACTION_OPEN_DOCUMENT_TREE`, read with `DocumentsContract` children queries (not `DocumentFile`, which is slow). No new permission.

## 4. Share (`/sharing`)

- **The session stays when a line breaks.** With `resume` on both sides, a connected pair survives up to 2 minutes without a line: the server holds the place as it does while pairing (`holds`, `resume`, `AWAY`, `BACK`, `got`), now also after
  the pairing and when files have gone through the server. A new direct connection is always a new peer connection (not an ICE restart, so that nothing of an old channel can come late), through the sealed `SIGNAL`s. No new number, no new keys for signals; a relay that begins again
  needs fresh keys, never a counter used twice.
- **A transfer goes on from what the receiver has confirmed**, whichever way comes back, also when it changes from direct to the server or back. The receiver says for each transfer that runs `{"op":"resume","t":2,"index":i,"offset":n}`; the sender goes on from there. Texts are neither lost nor doubled.
- The screen says "Đang chờ mạng, sẽ tự gửi tiếp" and keeps **Dừng** and **Kết thúc**. After 2 minutes the session ends as today.
- **Added while building**, because the lines above left it open. [SHARE.md](SHARE.md), "When a way breaks", has the details:
  - The server has to know that both apps can do this, or a 3.11.0 on one side would wait for nothing: `"stays":true` in `HOST` and `JOIN`, then `"seconds":120` in `PEER`. The same 2 minutes then count while they pair.
  - 128 KiB of signals for a room are used up after about 7 direct ways, so with `stays` they fill up again within 5 minutes, out of the budget of the address. The apps look at what is left (`signalsLeft` in `BACK`) before they try again.
  - The limit for the relay counts over all breaks (`relayedBytes` in `BACK`). Frames on their way to somebody who has just gone are paid by the relay, not by the sender's line, or a break would get the sender expelled.
  - One side has to decide: the host. New words, all sealed: `again`, `failed`, `here`, `relay` with a `turn`, and on the channel `hold`.
  - A direct transfer whose rest is too large for the server waits up to 2 minutes for a direct way, then ends with a sentence of its own. When the limit is used up on the way, the session ends as today.
  - Files that are offered and texts that are written while there is no way go as soon as there is one. A person who picks files on a phone looks at another app meanwhile, and the line is made anew when they come back.
  - Two steps for paths: what breaks the rules of section 3 (`..`, two that are the same) ends the transfer and is never repaired. What only one device could not save (`a:b`, `CON`) is made to fit by the rules for file names, on both sides, and gets a number when two become the same.
- **Folders:** the offer has `"list":{"count","bytes","name","folders"}` and no `files`; after `accept` the entries follow in `{"op":"list","t":2,"part":0,"files":[["path",size],…]}`, each at most 60 KiB, N 1 to 5,000. The same rules for paths as above, in one shared function with shared test cases.
- Browser: picking with `webkitdirectory` and by dropping folders. Saving: `showDirectoryPicker` where there is one; elsewhere one zip file (stored, not compressed, made in the page without a library, names in UTF-8), up to the limits for memory of today. The page says which before **Nhận**.
- App: saved as in Send files.

## 5. A new version is out

- One file says it: `version.json` on `main` of **this** project, `https://raw.githubusercontent.com/Juliolayme/ClipSync/main/version.json`, and the page to open is `https://github.com/Juliolayme/ClipSync/releases/latest`. Never the original project's addresses, whose builds are another app. The release workflow
  writes the file only after a release is out, so nobody hears of a version that is not there. Until the owner merges to `main` and releases, the file names an older version and nobody is told anything.
- Optional in the file: `"notes":{"vi":"…","en":"…"}`, at most 300 characters each, shown as plain text. No address is taken from the file.
- Desktop and Android ask once after the start and once a day, without account, name or anything about the person, only over HTTPS, at most 64 KiB, 10 s. A setting **Báo khi có bản mới** (on) turns it off, and then nothing is asked at all.
  A quiet notice, once for each version: **Mở trang tải**, **Để sau** (again tomorrow), **Bỏ qua bản này**. Also a line in the tray menu and in the settings, with **Kiểm tra ngay**, which also says "Bạn đang dùng bản mới nhất" and "Không kiểm tra được". Nothing is downloaded or installed by the app.
- The server's administrator page shows the same for the server (asked by the server, kept for a day, off with `CC_UPDATE_CHECK_ENABLED=false`).
- The release workflow has to number the next release above the trial versions: `version.json` says 3.5.x while people run 3.11.0.

## Tests

The two sides against each other: `scripts/v1/e2e/phone_check.py` runs the phone's own code without Android against the desktop app's, over the real server, with breaks at any time (about three minutes, in "V1 end to end"). The part `computer` of the
walk on the emulator does the same with the whole app: the phone without a network, the server restarted, cancelling while apart, a folder both ways.

`docs/v1/next3_vectors.json`: proofs, keys and paths, good and bad. Desktop, Android and page check it. End to end: a transfer cut at several places, direct and through the server, each time with the network gone on one side, on both, and the server restarted; a folder with
1,000 small files, Vietnamese names in both Unicode forms, a file of zero bytes, deep folders; new with 3.11.0 on either side.
