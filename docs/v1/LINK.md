# Thêm điện thoại bằng mã QR

Ngày chốt: 29/12/2026. Người quyết: Claude, theo vai trò PM. Phần dưới viết bằng tiếng Anh vì dành cho người viết mã.

## Người dùng nhận được gì

1. Trên máy tính đã đăng nhập, bấm biểu tượng ở khay, chọn **Thêm điện thoại…**. Một cửa sổ hiện mã QR, dùng được 2 phút.
2. Trên điện thoại, mở ClipCascade và bấm **Quét mã**. Camera của điện thoại cũng quét được: trang hiện ra có nút **Mở ClipCascade**. App hỏi có đăng nhập vào máy chủ này không.
3. Hai máy cùng hiện một số có 4 chữ số. Trên máy tính, xem đúng số và bấm **Cho vào**. Điện thoại đăng nhập xong và bắt đầu đồng bộ.

Không phải gõ địa chỉ, tên hay mật khẩu. Ai chụp trộm mã cũng không tự vào được: phải có người bấm đồng ý trên máy tính, và mã chỉ nhận một máy.

## Terms

`S` 32 random bytes made by the computer. `b64u` is base64url without padding. HKDF is HKDF-SHA256, one block, no salt (32 zero bytes).

- `claimKey = HKDF(S, info="clipcascade link claim v1")`
- `boxKey = HKDF(S, info="clipcascade link box v1")`
- `verifier = SHA-256(claimKey)`
- `box = b64u(nonce12 | ciphertext | tag16)`, AES-256-GCM with `boxKey`, random nonce, AAD `clipcascade link v1`. Plain text, UTF-8 JSON:
  `{"v":1,"username":"lan","encryption":true,"key":"<base64 of the 32-byte shared key>","salt":"","hashRounds":664937}`.
  Without end-to-end encryption `encryption` is false and `key` is "". `salt` and `hashRounds` are the computer's settings.

The server never sees `S`, `boxKey` or the shared key. It could still let itself in to its own account, as always.

## The code

`<server address>/link#1,<id>,<S as b64u>[,<host>]*`: `id` is 22 characters (16 bytes), `S` 43. Everything after `#` stays in the
browser. The extra hosts (at most 3, IPv4, no scheme or port) are other addresses of the same server with the same scheme and port.

The computer's own server address is used as it is, unless its host is `localhost`, `127.*` or `[::1]`: then the QR carries this
computer's addresses from `own_addresses()` that are IPv4, the first as the server address, the others as extra hosts. Without any,
the window says that this computer has no network.

## Server

Links live in memory only. All bodies are JSON, at most 8 KiB. Times count from creation: 120 s to claim, then 60 s to approve, then 60 s to finish.

For the signed-in computer (session cookie, `X-CSRF-TOKEN` as for other requests of the apps):

- `GET /device-links` → `{"version":1}`. An older server answers 404 or a sign-in page; the app then says the server needs an update.
- `POST /device-links` `{"verifier":b64u(32 bytes),"box":"…"}` → 201 `{"id":"…","expiresInSeconds":120}`. A new link of the same
  login replaces its old one. At most 10 per user and 1,000 in all, else 429.
- `GET /device-links/{id}` → `{"state":"waiting|claimed|approved|done|gone","name":"…","kind":"android","number":"0421"}`; name, kind
  and number only from `claimed` on. Only for the login that made it; anything else is `gone`. `done` stays readable for 30 s, and so
  does `{"state":"gone","reason":"left"}` after the phone cancelled.
- `POST /device-links/{id}/approve` `{"number":"0421"}` → 204, or 409 when that is not the claim that is waiting.
- `DELETE /device-links/{id}` → 204 always. Also the way to say no.

For the phone, without a session. These need the header `X-ClipCascade-Link: 1` and `Content-Type: application/json`, so that no web
page can call them from a browser, and no CSRF token:

- `POST /device-links/{id}/claim` `{"claimKey":b64u,"ticket":b64u(32 random bytes of the phone),"name":"RMX3301","kind":"android"}`
  → 200 `{"number":"0421","expiresInSeconds":60}`. The same ticket again gets the same answer. Another ticket after a claim: 409.
  Unknown, expired or replaced: 410. Wrong claimKey: 403, and after 5 of them the link is gone. The name is cleaned like a device
  name in `/filesharing`. The number is random, 0000 to 9999.
- `POST /device-links/{id}/finish` `{"ticket":b64u}` → 202 `{"state":"waiting"}` until approved; then once 200
  `{"username":"lan","box":"…"}` with a new, signed-in session in Set-Cookie; 410 when refused, expired, taken or wrong ticket.
- `POST /device-links/{id}/leave` `{"ticket":b64u}` → 204 and the link is over, also after a yes and while the session is being made;
  the same again 204. 410 when it had ended, is not this phone's, or the phone is signed in already: then it signs out as usual.

The new session is the same as after a normal sign-in: session fixation protection, the session registry, the long timeout, the last
sign-in noted. It is only made when at that moment the login that made the link is still signed in and the account may still sign in.
Signing out, "sign out everywhere", a changed password and a deleted account end the open links with it. No session row is stored for
a request that does not end in a sign-in. Nothing secret goes to the log.

`GET /link` is a public page, also for people who are signed in. It works without the server knowing the part after `#`. In Vietnamese
and English, light and dark, like the other pages. It has the button "Mở ClipCascade", a link to `clipcascade://link?u=<server
address, percent-encoded>#<the part after # unchanged>`, and says what to do when nothing happens (install the app, scan again). On a
computer it says to scan with the phone. Without a well-formed part after `#` it says that the code is not complete. No caching,
`Referrer-Policy: no-referrer`, no scripts from elsewhere.

## Phone

Opens `clipcascade://link?u=…#1,…` from the page, or a scanned `…/link#1,…` from **Quét mã** in the app.

Anybody can make such a link, and following one would send the clipboard to someone else's account. So the app always asks first, shows
the server's address, and says to go on only after scanning a code on one's own computer. Signed in already: it says so and offers to
sign out first; nothing else changes. A malformed code says so.

**Quét mã** is above the sign-in form where the device has a camera. It says why it needs the camera, then Android asks; that happens on
the first scan only. A code for something else is named as such, without showing or opening what it says, and scanning goes on. Pictures
stay in memory and are read on the phone (ZXing core, Apache-2.0). The camera is open only while its picture is on the screen.
`screens/ScanScreen.js` knows nothing of this sign-in: the caller gives it the words and says which code is the right one.

Then: the existing address rules (plain http outside the home needs a yes), the address that answers `GET /ping` first within 4 s,
the main one preferred; claim; the number in large digits with "check that your computer shows the same number"; finish every second;
open the box; store what a normal sign-in stores (`username`, key, address, salt, rounds, `cipher_enabled`), find the server mode,
and start sync at once: the person has just said yes on both devices, so nothing is left to press. `username` in the box and in the answer must
be the same. Every end has its own sentence: used by another device, expired, refused on the computer, no connection (with "same
Wi-Fi?" for home addresses), cannot be read. Cancel works at any time. From the first claim on the phone then sends
`leave` once, without cookies and without waiting for the answer; an older server does not know it, and the question on the computer
runs out by itself. Nothing of the link is kept after the end or in Recents.

## Computer

Tray entry "Thêm điện thoại…" while signed in. A window of its own process like the file window: the code at least 280 px wide with a
quiet zone of 4 modules, dark on white also in the dark theme; three short steps; the time left; a new code by itself when one ran out
while the window is open, at most 5 times, then a button. After a claim: the phone's name, the number in large digits, "Điện thoại của
bạn có hiện số này không?", **Cho vào** and **Không phải máy của tôi**. The keyboard starts on neither, so that Enter lets nobody in.
Closing the window ends the link. When the phone cancels, the window says so and shows a new code at once; a yes given before that
does not count for the next phone. Success and every failure have their own sentence.

QR: byte mode, error correction M, smallest version that fits, all 8 masks tried. Own code, no new library.

## Test vectors

`docs/v1/link_vectors.json`, checked by the desktop and the Android tests.
