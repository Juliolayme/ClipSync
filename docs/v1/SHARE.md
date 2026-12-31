# Tab Chia sẻ: ghép hai máy bằng mã

Ngày chốt: 30/12/2026. Người quyết: Claude, theo vai trò PM, dựa trên ba ảnh bạn gửi. Chỉ lấy ý tưởng về cách dùng. Tên, chữ, hình và màu là của ClipCascade.

## Người dùng nhận được gì

1. Máy thứ nhất mở **Chia sẻ**: hiện mã QR và 6 chữ số. Có thêm **Quét**, **Nhập mã** và **Gửi link**.
2. Máy thứ hai quét mã, gõ 6 số hoặc mở link. Không cần tài khoản, chỉ cần trình duyệt.
3. Hai máy hiện cùng một số có 4 chữ số. Máy thứ nhất bấm **Đồng ý**. Nếu máy thứ hai gõ 6 số thay vì quét, máy đó cũng phải trả lời **Có** cho câu "Máy kia có hiện số này không?".
4. Hai bên gửi tệp, cả thư mục, link và tin nhắn ngắn cho nhau. Người nhận bấm **Nhận** rồi tệp mới về. Đóng trang là hết, máy chủ không giữ gì.
5. Đang gửi mà mất mạng hoặc đổi từ Wi-Fi sang 4G, hai máy hiện "Đang chờ mạng, sẽ tự gửi tiếp" và gửi tiếp từ chỗ dừng. Quá 2 phút không có mạng lại thì kết thúc.

Gửi link xong, người gửi cứ sang app khác. Mã vẫn dùng được trong 10 phút, và trang tự nối lại khi quay về. Người mở link lúc đó được báo là máy kia đang không mở trang, và được đợi tối đa 1 phút.

Tệp đi thẳng giữa hai máy. Có mạng không cho nối thẳng, hay gặp với 4G. Khi đó tệp đi qua máy chủ, vẫn được mã hóa, nếu ít nhất một bên có tài khoản và chưa quá mức cho phép. Không thì trang nói rõ và gợi ý dùng chung một Wi-Fi.

Cần máy chủ có HTTPS, vì trình duyệt chỉ cho mã hóa và mở camera trên trang HTTPS.

## Thứ tự làm

| # | Việc | Ghi chú |
|---|---|---|
| 1 | Máy chủ và trang web `/share` | Máy nào có trình duyệt cũng dùng được ngay |
| 2 | Tab Chia sẻ trong app Android | Nhận từ menu Chia sẻ, lưu thẳng vào máy |
| 3 | Mục **Chia sẻ với người khác…** ở khay trên máy tính | Mở trang `/share` trong trình duyệt. Trình duyệt truyền tệp nhanh hơn thư viện nối thẳng của app Windows |
| Sau | Link có hạn, máy chủ giữ tệp đã mã hóa | Cho người nhận không có mặt cùng lúc. Tốn ổ đĩa, cần giới hạn theo tài khoản |
| 4 | Gửi tiếp khi đứt mạng, gửi cả thư mục | [NEXT3.md](NEXT3.md), mục 4. Cả hai máy cần bản 3.12.0 |
| Sau | Gửi khi máy kia đang tắt, nhiều người cùng lúc | |

## Settings

`CC_SHARE_ENABLED` (default false), `CC_SHARE_GUEST_RELAY_MiB` (default 0: people without an account get no relay), `CC_P2P_STUN_URL` as today,
the relay limit for account holders is `CC_FILE_RELAY_LIMIT_MiB`. Limits are read through one small class, `ShareLimits`, so that they can depend on the account later.

`CC_FILE_RELAY_DAILY_MiB` (default 2048, -1 no limit, 0 nothing) for each account and day, for `/sharing` and `/filesharing` together. `CC_RELAY_MONTHLY_GiB` (default 0, no limit)
for the whole server and month, also both together. `CC_TIME_ZONE` (default: that of the server) says where days and months begin. See "Traffic".

## Server

`GET /share` public page. `GET /share-info` public → `{"version":1,"enabled":true,"stunUrl":"stun:…"}`; with `enabled` false the page
says that Share is switched off here and how to switch it on, and so do the apps. They never hide it: the phone keeps its tab, the tray keeps "Chia sẻ với người khác…" (trial 3.12.0:
a missing entry looked like a missing feature). The desktop app asks without its session each time it has connected; the entry opens `<server>/share`, or a window that says why not. An older
server gives 404 or leads to `/login` and is called older. Any other answer says nothing about the server, and the apps say just that. No session is created or stored by any of these.

WebSocket `/sharing`, public. A browser's `Origin` must be this server (the allowed-origins setting does not widen this one). Text frames are JSON,
at most 16 KiB. A signed-in session cookie is recognised but not needed. Rooms are in memory only and hold at most two people.

| Client → server | |
|---|---|
| `{"type":"HOST","version":1}` | answer `{"type":"ROOM","code":"357452","id":"<16 bytes b64u>","resume":"<16 bytes b64u>","expiresInSeconds":600}` |
| `{"type":"HOST","version":1,"resume":"…"}` | the same room again on another line, with the seconds that are left; a new room when there is none any more |
| `{"type":"JOIN","version":1,"code":"357452"}` or `"id":"…"` | answer `PEER`, or `{"type":"AWAY","seconds":60}`, or `{"type":"NO_ROOM"}`, or `TOO_MANY` |
| `{"type":"SIGNAL","i":n,"body":…}` | reaches the other side as it is. `i` counts the messages of this side, see below |
| `{"type":"REJECT"}` host only | guest gets `{"type":"REJECTED"}` and is out; the host gets a new `ROOM` |
| `{"type":"LEAVE"}` or closing | the other side gets `{"type":"LEFT"}`; the room is gone |
| binary, at most 300 KiB | relay to the other side, within the limit; beyond it both sides get `{"type":"RELAY_REFUSED","limitBytes":n,"usedUp":"pair|day|month"}` once |

`{"type":"PEER","relayLimitBytes":n}` goes to both sides when a guest joins; n is the larger one of what each of the two could get alone (0 none, -1 no limit). When it is 0 only because
the budget of the day or the month is used up, `"usedUp":"day|month"` says so. From then on code and id no longer work, so nobody can walk in later. An unused room ends after
10 minutes with `{"type":"EXPIRED"}`.

**When the line of the host breaks** before it has said anything to a guest, the room stays until its 10 minutes are over. `resume` is random, only the host gets it, it is not in the link
and it changes with the code. A guest who comes meanwhile, or was there already, gets `AWAY` and waits up to 60 s; then `{"type":"NO_ROOM","away":true}`, and the code goes on working for the
next try. When the host is back, both get `PEER` (again), and the guest says `hello` anew. A host that comes back while the server still believes in its old line gets the room all the
same, and the old line is closed. After the host has sent its `key`, only a host that knows of this guest can go on, see the next part. At most 40 rooms without their host for each address, the oldest one
goes; when the server is full, a room without its host makes room for a host who is there. A `LEAVE` ends the room at once.

**When the line of either one breaks while they pair**, for example because the person compares the number in another app, the server keeps the place for 60 s. Both apps have to know
this: `HOST` and `JOIN` say `"holds":true`, and only when both do, `PEER` brings each one a secret of its own, `resume`. The one who is still there gets `AWAY` and waits. The other one comes
back with `{"type":"HOST","version":1,"holds":true,"paired":true,"resume":"…"}` or `{"type":"JOIN","version":1,"holds":true,"resume":"…"}`, also before the server has noticed that the old line is dead. The Android app ends its line at once when the
network below it goes, because such a line can stay silent for minutes.
Then both get `{"type":"BACK","relayLimitBytes":n}`, and each one says `{"op":"got","count":n}` in a `SIGNAL`: so many messages of the other have come. The other sends the rest again, the same bytes
with the same `i`. Nothing is made anew: the same keys, the same number, no second exchange. `got` works once for each `BACK`, a message that came already is left aside, and a gap at any
other time ends the session. After 60 s the one who waited gets `LEFT`. Times in which the other device has to answer stand still meanwhile. Once a file goes through the server
nobody comes back: then `LEFT` comes at once. All of this is so when only one of the two knows the next part, and with 3.11.0 on one of the two sides.

**When the line breaks after they are connected**, the server keeps the place as well. Both apps have to know what to do then, so `HOST` and `JOIN` also say `"stays":true`. When both do:

- `PEER` has `"seconds":120`. The place of either one is kept for 2 minutes from its break, while they pair and afterwards, also after frames were relayed. The secret `resume` stays the same.
- `BACK` has `"relayedBytes":n`, what the server has counted for this pair so far, and `"signalsLeft":n`, what is left of the budget for signals. `relayLimitBytes` is what the pair may use altogether, new by the budget of the day.
  `relayedBytes` never begins anew, however often they come back.
- A page that is closed says `LEAVE` before anything else, so the other side hears it at once. An app or browser that is killed cannot, and then the other side waits for these 2 minutes.
- `LEFT` has `"away":true` when nobody ended it and only the time was over.
- The 128 KiB for `SIGNAL` fill up again within 5 minutes, but only while the address of the sender has something left of its own budget. Time in which it has nothing left is lost. `REJECT` does not begin anew.
- Frames that were on their way to somebody who is gone are paid by the relay: they count for the pair and for the day of the account, not for the line of the sender, who cannot know yet.

A held place is one room object with one socket and no waiting data. At most 40 rooms of one address have somebody away; the oldest one goes. What is held counts for the 2,000 rooms.

Codes are random and unused at that moment. Someone who guesses one only gets to ask; the host sees the request and the number.

`{"type":"TOO_MANY","minutes":n,"reason":"…"}` names the true reason, and the pages never advise what would be refused as well:

| reason | when | what still works |
|---|---|---|
| `wrong` | 20 wrong six-digit codes from one address in 10 minutes | scanning, links |
| `joins` | 30 joins a minute or 300 an hour from one address, right or wrong | another network |
| `paused` | 300 wrong six-digit codes a minute on the whole server, for a minute | scanning, links |
| `traffic` | the devices of the address have said too much for now, also in answer to `HOST`. It takes minutes | another network |

A wrong `id` counts only as a join: nobody can guess 16 bytes, and an old link is no attack.

At most 40 open sockets for each address, 60 for someone signed in, because mobile networks put thousands of people behind one. A socket that is paired and relays nothing counts a quarter.
A closed one counts until Tomcat has really let go of it, 6 s at most when nobody answers the goodbye. At most 120 new ones a minute for each address.

Whoever gets no socket is refused before the upgrade, with 429 or 503. A page only learns that it did not work, so it asks `/share-info` afterwards, which says `"refuses":"crowded|often|traffic|full"`
and `"minutes":n` when that is so for this address now or was up to 30 s ago. Version 3.11.0 does not ask and says that the server does not answer.

2,000 rooms, 300 text frames a minute for each socket, 30 s to HOST or JOIN, ping as in `/filesharing`, by a clock that does not jump.
Nothing but counts goes to the log: no codes, ids, addresses, names or bodies.

### Traffic

`TrafficBudget`, one small class. Providers count what comes in and what goes out, so every byte that is passed on counts twice, in both directions. Days and months begin at midnight in `CC_TIME_ZONE`. The sum of a month outlasts a clock that is set wrong and back.

| | Limit | When it is used up |
|---|---|---|
| `SIGNAL` of a room | 128 KiB, so 64 KiB of messages; `REJECT` does not begin anew. With `stays` as much again within 5 minutes, while the address has something left | the sender is closed |
| A socket, for all that is not passed on: its own frames, pings and Tomcat's answers, frames for nobody. 64 bytes on top for each frame | 64 KiB, as much again every 10 minutes | closed, `Too much data`, and nothing more is read |
| An address, for the same and its `SIGNAL` | 4 MiB, as much again every 10 minutes; after 128 MiB in a day every 40 minutes | `TOO_MANY`, `traffic`, for minutes. Pairs and codes that are there go on. Below −1 MiB no new sockets either |
| Relay of an account | `CC_FILE_RELAY_DAILY_MiB` a day; the account whose limit the pair uses pays | `RELAY_REFUSED`, `day` |
| Relay of guests, where it is allowed | the same number for each address | `RELAY_REFUSED`, `day` |
| Relay of everybody | `CC_RELAY_MONTHLY_GiB` a month | `RELAY_REFUSED`, `month`; direct transfers go on |

With `CC_FILE_RELAY_DAILY_MiB` = 0 the relay is off, and nobody is told to wait for tomorrow. All of this counts for the month, but only the relay ends with it.

Tomcat answers pings by itself, so `ShareUpgradeHandler` takes the place of its own handler, knows all bytes and frames, and `settleAll()` looks at them every second.

Pages, scripts and pictures (`PublicPagesFilter`): without a sign-in 72 MiB for each address, as much again every 2 hours, then 429. Scripts and styles carry a hash in their name and stay in the browser.

This is no wall: somebody with many addresses, or who only sends and never asks, still costs traffic. The guide for Lightsail says so.

The sums of the accounts and of the month are in the table `relay_usage`, written once a minute and at the end, so a server that is killed forgets a minute at most. What addresses have used is only in memory.
The administrator sees the month under **Máy chủ** (`GET /admin/relay-usage`). `/filesharing` answers `RELAY_REFUSED` with `usedUp` as well; its apps say that this is more than the server passes on.

### A slow receiver

When more than 512 KiB wait for one side, the server stops reading from the other side (Tomcat's `suspend()`, no thread waits) and goes on at half of that. TCP then holds back the sender.
When half of the memory for waiting data (an eighth of the heap) is taken, 64 KiB are enough to stop. So a slow receiver only slows down its own sender. Before, 4 MiB waited for each
slow one, and about 20 of them made the server close connections. The 8 MiB for one side and "whoever takes up most goes" stay as the last resort. Records go out in pieces of 16 KiB; a side that
does not take one of them in 15 s is closed. Each piece that gets out is a sign of life, because the answer to a ping comes only after all that is on its way.

### Pings that nobody reads the answers to

Tomcat writes the answer to a ping on the thread that read it, one of 400 for the whole server (200 then), and waits when the visitor does not read. 240 such sockets from six addresses once stopped everything for 30 s
(`ShareAttackTests`). Now at most 96 of these threads read here at one moment, 8 for one address; whoever finds none is read 100 ms later without keeping a thread. Virtual threads would not help with
Java 21: Tomcat 10.1 waits in `Object.wait()`, which keeps the thread underneath, and there are 256 of those at most.

### Slow visitors

Tomcat also keeps a thread while a body is on its way, and while somebody does not read an answer. 200 sockets that sent one byte a second, without a login, once stopped the whole server
for as long as they liked (`SlowVisitorsTests`): with `POST /login`, with uploads that were refused, because Tomcat reads the rest of those too, even with `GET /health`. A time limit alone only
makes them come back.

`SlowVisitors` stands between Tomcat's connections and everything else, so no body is read past it. Of the 400 threads

- 200 are **places** for those who can make the server wait: everybody whose body is read, and everybody without a sign-in who asks for a page, a script or a picture. A place is kept until
  the answer is out. An address gets as many places as are free for all others: 100 when nobody else is there, never all.
  With IPv6 a whole /48 is one address here, because a line at home often has 256 networks of /64, and a rented server more. Usually a place is needed for some milliseconds, so
  thousands of people behind the address of a mobile network do not notice. Without a place: 503 with `Retry-After`, and the connection is closed before anything is read or a session made;
- 96 are for the Share page, see above, and 64 for the records of files that the server keeps (HELD.md);
- 40 are always free, for those who are signed in and only ask, and for everything that goes over a WebSocket. Those need no place.
  Any cookie passes for a sign-in at this point, so what a stranger can get without a place has to fit on its way unread: at most 20 short answers for a connection, and a host with a name of more than 253 letters is refused.

A body has 60 s, and beyond that as long as it needs at 4 KiB a second. Then the connection is cut. Extensions and trailers of a chunked body are refused, because time is only looked at between two pieces. What nobody wants is still read for 10 s and up to 9 MiB, so that an app which is sending hears why it was refused.

Behind Caddy, nginx and Traefik as the templates set them up most of this never reaches the server: nginx passes on only whole bodies, Caddy waits for the first 64 KiB. Addresses are found as everywhere else (`IpAddressResolver`).

Checked, and nothing is done about it: a head that never ends and a connection that is only open keep no thread, but one of 8,192 connections, for a minute after the last byte. About ten addresses that
have nothing else to do can still take all places together.

## Handshake (the server must not be able to read or swap anything)

P-256 ECDH, SHA-256, HKDF-SHA256, AES-256-GCM: what WebCrypto and Android both have. Public keys are 65 bytes uncompressed. `S` is 32 random bytes of the host.

The code to scan and the link: `<server>/share#1,<id>,<S b64u>`. Six digits carry no `S`; then `S` counts as 32 zero bytes, which the guest says with `"scanned":false`.

1. guest → host `{"op":"hello","commit":b64u(SHA-256(guestPub | guestNonce)),"scanned":true,"name":"Chrome, Windows","kind":"browser"}`, nonce 32 bytes
2. host → guest `{"op":"key","pub":b64u,"nonce":b64u(32),"name":…,"kind":…}`
3. guest → host `{"op":"reveal","pub":b64u,"nonce":b64u}`. The host checks the commitment, else ends with an error.

`T = SHA-256("clipcascade share v1" | hostPub | guestPub | hostNonce | guestNonce)`, `K = HKDF(ikm = ECDH x-coordinate | S, salt = T, info = "root")`.
`number = first 4 bytes of HKDF(K, salt = T, info = "number") as big-endian unsigned, mod 10000`, four digits. The commitment keeps someone in the middle from trying
keys until the numbers match. Both sides show it; the host's buttons are **Đồng ý** and **Từ chối**, with the focus on neither.

**With typed digits the guest answers too:** "Máy kia có hiện số này không?", **Có** or **Không**, the focus on neither. Without `S` nothing proves to the guest who is there: a server that wants to
listen knows the digits, could play the host and say yes at once. After the yes of the host (`welcome`) and its own, the guest sends the sealed `{"op":"agree"}`, and only then the host begins with SDP.
Until both have said yes there is no content, no SDP, no candidate, and neither side says that it is connected. **Không** ends it as not safe. A guest who scanned is not asked and sends no `agree`: the
`welcome` can only come from who holds `S`. (Version 3.11.0 did not send `agree`. With typed digits both sides need this version, scanning works with both.)

**At most three tries:** four digits only protect when nobody can try again and again until two numbers happen to agree. Once the host has sent its `key`, or the guest has got it, a side that breaks
off before both have said yes counts as a try, whatever the end is: leaving, silence, nonsense, a key that does not fit, a line that does not come back, any word of the server, and for the guest also a no. `end()` and
`forgetGuest()` in `share-core.js` both ask `isOnceTooOften()`, so there is no end that forgets it. The host shows after the first and the second that a device came and went. After three
in one Share screen it stops with the reason `tries`, says so plainly, and makes a new code only at a tap. The count is shared by all sessions of the screen (`tries` in `share-core.js`), also when
the screen is host first and then guest. It stays when the page is loaded again in the same tab (`sessionStorage`) and when the tab of the app is left and opened again. When it was the own line that broke, no
sentence speaks of the other device. A real connection sets it back. A no of the person at this screen does not count, because the person has seen that one.

Everything later is sealed: `{"sealed":b64u(nonce12 | ciphertext | tag16)}`, key `HKDF(K, salt = T, info = "signal host"` or `"signal guest")` for the direction, random nonce, plain JSON with `"n"`:
1, 2, 3… A number that is not the next one ends the session. The host's first sealed body is `{"op":"welcome"}`, only after the yes, and the first one of a guest who typed is `{"op":"agree"}`. Before
that neither side sends SDP, candidates, or anything that shows its network address. A guest that scanned knows from it that the host holds `S`.

## Connection

The host makes the WebRTC offer: `{"op":"sdp","sdp":…}`, `{"op":"ice","candidate":…}` both ways. One ordered, reliable data channel, label `clipcascade`. DTLS fingerprints travel in the
sealed SDP, so the channel ends at the right device. Not open within 12 s, or lost for 8 s: with a relay limit other than 0 the host sends `{"op":"relay"}` and both go on through binary frames,
each `AES-256-GCM(HKDF(K, salt = T, info = "relay host"|"relay guest"), nonce = 4 zero bytes | 8-byte counter)`. Otherwise the page says that the two networks do not allow it.
The page always shows which way is in use.

### When a way breaks

`hello` and `key` say `"can":["resume","folders"]`. Nobody vouches for these words: a server that strikes them out only gets the behaviour of 3.11.0. What follows needs `resume` on both sides. What opens a way is said in sealed `SIGNAL`s, so
the server can keep two devices apart but not join them to somebody else. There is no new number and no new root key. The keys and the counter for signals go on over all breaks.

- **The host decides which way is next.** The guest only says what it has lost: `{"op":"again","try":k,"turn":e}`, with the number of its last direct way and relay turn.
- **A direct way is always a new peer connection**, not an ICE restart: the DTLS keys are new, and nothing of the old channel can arrive late. Its number is `"try":k` in `sdp` and `ice` (left out for the first), and words about another number are
  ignored. A guest that cannot make one says `{"op":"failed","try":k}`, with `"never":true` where there is no WebRTC. Up to 8 s for each.
- **A relay that begins again is a new turn:** `{"op":"relay","turn":e}` by the host, the same back from the guest. The keys are `HKDF(K, salt = T, info = "relay host 2")` and so on with the number of the turn; the first turn keeps the names without a number.
  The counter begins at 0 with each new key, so no pair of key and counter comes twice. Both go up only with a sealed word that has never come before. Until the word of the other side for this turn has come, binary frames are dropped.
  That is never much: before both have said yes the first one ends it, and later more than 16 MiB between two ways. Otherwise a stranger could use up the traffic of the account that pays, and nobody would see it.
- **Which one:** direct first, otherwise the server. After a break of the line to the server while it carried the files, the server at once. While a file goes through the server the host looks for a direct way after 5 s, 60 s and 5 minutes, and both change to it.
  Tries without a result wait longer each time (2, 5, 10, 20, 30 s) and stop while less than 32 KiB of the signals are left.
- **A line that is dead without a word:** a relay that is silent for 20 s with files on their way (60 s without) sends the record `{"op":"here","ask":true}`, which the other side answers with `{"op":"here"}`; without an answer for 10 s there is another line. The same after 15 s in which neither side finds a way. A direct way that is `disconnected` is given up after 4 s.
- **On the new way** each side first says again what may have got lost: texts without `seen` (the same `id`, so none comes twice), an offer without an answer, its own `decline`, `cancel` or `saved`. The receiver of a running transfer says
  `{"op":"resume","t":2,"index":i,"offset":n}`: this is written. `i` = number of files when all are there, -1 when the list of a folder is not. The sender goes on with `{"op":"file","t":2,"index":i,"offset":n}` (`offset` left out when 0). A place before
  what was confirmed or beyond what was sent ends the session as broken. So does a second `resume` on one way.
- **What is left is too large for the server:** the sender says `{"op":"hold","t":2}`. Both wait up to 2 minutes for a direct way and say so, then the transfer ends with a sentence of its own. When the limit is used up while the server carries the files, the
  session ends as before (`relayUsed`).
- After 2 minutes without any way the session ends as `lost`.

Each break can cost up to 4 MiB of the relay, what was on its way.

## Messages on the channel, the same on both ways

One record per message: byte 1 + JSON (UTF-8, at most 60 KiB), or byte 2 + 4-byte transfer number + 1 to 61,440 bytes of data. The host uses even transfer numbers, the guest odd ones.

- `{"op":"offer","t":2,"files":[{"name":"a.pdf","size":123,"type":"application/pdf"}]}` 1 to 200 files; `accept`, `decline` with `t`
- `{"op":"file","t":2,"index":0}`, then its data, in the offered order; the next `file` or `{"op":"sent","t":2}` ends it. The size must fit exactly.
- `{"op":"got","t":2,"bytes":n}` at least every 1 MiB; the sender keeps at most 8 MiB on the way. `{"op":"saved","t":2,"kept":true}` from the receiver: only now "sent". `kept` is true when the
  receiver knows that the files are saved: written to the disk by the page, or in the app. Then the sender says "Đã đến và lưu trên máy kia". Without `kept`, or with false, the browser over there has only begun a download, or it is an
  older version: "Máy kia đã nhận đủ".
- `{"op":"cancel","t":2,"reason":"user|error|space|overLimit"}`
- `{"op":"text","id":1,"text":"…"}` 1 to 10,000 characters, answered with `{"op":"seen","id":1}`
- `{"op":"bye"}`

**A folder** needs `folders` on both sides. Its offer has no `files` but `"list":{"count":3,"bytes":4567,"name":"Ảnh Đà Lạt","folders":1}`, 1 to 5,000 files. After `accept`, before the first file, the entries follow:
`{"op":"list","t":2,"part":0,"files":[["Ảnh Đà Lạt/Ngày 1/a.jpg",1234],…]}`, each record at most 60 KiB, until `count` have come. Then the files as always. The rules for paths are those of [NEXT3.md](NEXT3.md), section 3, in `arePaths()`, checked against
`next3_vectors.json`: a list that breaks one, or whose sum is not `bytes`, ends the transfer before a file is made. Both sides make names fit (`cleanPaths()`): each part by the rules for file names, two that become the same get a number. The app checks each path once more in Kotlin before it writes.

One transfer in each direction at a time. Nothing is taken without a tap. Names are cleaned before use. A text that is an http(s) address gets a button to open it in a new tab and shows the
address in full; nothing opens by itself. Text is put on the page as text, never as HTML.

## The page

Own design of ClipCascade (docs/v1/DESIGN.md), Vietnamese and English, light and dark, phone first. One card with three tabs: **Mã của tôi**, **Quét** (only where the browser can: `BarcodeDetector` and
a camera), **Nhập mã**. **Gửi link** uses the share menu or copies. After pairing: who is there, the way in use, a box for text, a button and a drop area for files, the list of what went and came.
Every end has its own sentence. Leaving with something on the way asks first. The camera stops as soon as it is not needed.

While a code waits or a number is shown and the line breaks, the page keeps showing it, tries again after 0.5, 1, 2, 5, 10 and then every 15 s, and at once when it comes back to the front or the network returns. After 10 s
out of sight it takes a new line in any case, because the old one can be dead without a word. When the server has lost the room, the page says that the old code no longer works.

Saving in the browser: with `showSaveFilePicker` straight to disk; elsewhere in memory, up to 1 GB on a computer and 300 MB on a phone, checked before **Nhận**, with a hint to use the app for more.

**Folders:** the button **Chọn thư mục…** or dropping, also several folders and files together. `.DS_Store`, `Thumbs.db` and `desktop.ini` stay behind, and what cannot be read is counted and said. A folder that comes is made with `showDirectoryPicker` where the browser
has it, under a free name, and files that were finished before a stop stay. Elsewhere it becomes one zip file, made by `share-zip.js` in the page (stored, CRC-32, names in UTF-8) within the limits
for memory. It has no ZIP64, so nothing above 4 GB would be taken either, and that is said before **Nhận** as well. A zip is only there when all of it has come. The page says before **Nhận** which of the two it will be.

The protocol lives in one file without any page code, `share-core.js`, which the Android app uses unchanged. Test vectors: `docs/v1/share_vectors.json`.

## The Android app

A fourth tab **Chia sẻ**, only when `/share-info` of the server says `enabled`. The same three ways in, the same steps and sentences as on the page.

- `ClipCascade_Mobile/src/share/` holds the page's `share-core.js` and `qr.js` unchanged; a test compares the files. `ShareSession.js` runs a visit outside the screens,
  `ShareTools.js` gives `share-core.js` what the phone has, `ShareRules.js` picks the sentences.
- Cryptography, the socket, the data channel and the files are in Kotlin (`android/…/share`). Pieces of files never go to JavaScript: `share-core.js` gets stand-ins of the same length, decides
  what is sent, counted and saved, and Kotlin does that with the real bytes. The data channel uses the WebRTC library that react-native-webrtc brings along.
- The code works as long as the tab is on screen or the app is behind another app, also when the line to the server breaks meanwhile (as on the page); changing the tab gives it up. While two devices are connected, or a code waits behind another app, a foreground
  service keeps the app running, of the type `remoteMessaging` like the one for sync. It ends with the connection, when the app is swiped away, or after 30 minutes behind other apps without use. When Android refuses it, the
  screen says to keep the app open.
- Received files go where all received files go (docs/v1/FILE_SHARE.md, "Saving"). Files of a transfer that were finished before it stopped stay.
- A folder that comes gets a folder of its own there, with a free name (`Ảnh (1)`). One to send is picked with Android's own picker (`ACTION_OPEN_DOCUMENT_TREE`) and listed with one question for each folder in it. No new permission.
- Android tells when the phone is in another network (`AndroidShareNetwork.kt`), and then the line to the server is made anew at once. A file that changed while the network was away is noticed by its size, its time and its place on the disk, and the transfer ends as changed.
  Files from apps that only give a stream cannot be checked this way.
- A scanned code of another server is named and asked about before anything is sent there. A code for signing in says where it belongs.
- **Share** in other apps asks where to: a device of the person, all of them through the clipboard, or **Người khác, bằng mã**. This also counts for texts and pictures, and works while sync is stopped.
  The menu for selected text still sends at once. Without the Share tab nothing changes.
- On a server with `http://` two apps can share. A browser on the other side needs `https://`; the tab says so.
