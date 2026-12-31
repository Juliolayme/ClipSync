# Nhóm 3: app tự tìm máy chủ trong Wi-Fi nhà bạn

Ngày chốt: 30/12/2026. Người dùng nhận được: ở màn hình đăng nhập, app hiện "Tìm thấy máy chủ trong mạng này" với tên máy, bấm một cái là điền địa chỉ. Khi địa chỉ của máy chủ ở nhà đổi (hay gặp sau khi khởi động lại bộ phát Wi-Fi), app đã đăng nhập tự tìm lại đúng máy chủ đó. Vẫn cần máy chủ: bản này không ghép hai máy khi không có máy chủ.

## For developers

No new library, no new permission. IPv4 only. "Home address" means 10.0.0.0/8, 172.16.0.0/12 or 192.168.0.0/16, written as a number. Test vectors for all three programs: `docs/v1/find_vectors.json`.

### The question (UDP)

- The client sends `{"q":"clipcascade","v":1,"n":"<16 random bytes b64u>","pad":"…"}`, padded to 256 bytes, from each of its networks with a home address (at most 8, prefix /8 to /30) to the broadcast address of that network and to 255.255.255.255, port **8765**, at 0, 0.5 and 1.2 s. It listens for 2 s. The question holds nothing that tells who asks or for which server.
- The server answers the asker alone:
  `{"a":"clipcascade","v":1,"n":"<the same>","name":"Máy của Lan","id":"<server id>","port":8080,"https":false,"version":"3.13.0"}`. Never an address: the client takes the one the answer came from. At most 1 KiB and at most three times the question; a long name is cut to fit. A question of less than 200 bytes gets no answer.
- The client takes an answer only with its own nonce and from a home address inside the network it asked in, and looks at 32 answers at most. The name loses control and direction signs and is cut to 40 characters.

### The server

- `CC_DISCOVERY_ENABLED`, default **false**, `CC_DISCOVERY_PORT` 8765. `start-server.bat` turns it on, the kit for a rented machine never does. It stays off, whatever that says, on a server that is set up for a proxy (`SERVER_FORWARD_HEADERS_STRATEGY`, `CC_TRUSTED_PROXIES`) or that listens only on its own computer. In a container leave it off (broadcasts do not get in). The log at the start and the administrator's page say when it is off, and how to switch it on.
- It answers only questions from a home address in the same network as one of its own interfaces, never to a broadcast address, 10 answers a second altogether and one a second for each address. One small thread. When the port is taken the server runs without it.
- **Key.** With discovery on, the server makes a P-256 key pair once and keeps it in `database/server_key.pem` (`CC_SERVER_KEY_FILE`), readable by its owner alone. `id` is b64u(SHA-256(public key as SubjectPublicKeyInfo)). A file that cannot be read is never replaced: discovery stays off and the log says so.
- **Proof.** `GET /server-identity?n=<nonce>` with the header `X-ClipCascade-Find: 1` → `{"id","publicKey","signature"}`, the signature SHA256withECDSA over
  `"clipcascade server v1\n" + n + "\n" + "http://<address>:<port>"`. Address and port are those of **the server's own end of this connection**, never what the request says. Everything else gets a bare 404: discovery off, a caller that is not at a home address (this computer included), a `Host` that is not exactly that address and port, any sign of a proxy (`Forwarded`, `X-Forwarded-*`, `X-Real-IP`, `Via`), a browser (`Sec-Fetch-Site`), a wrong nonce. No session, no cookie.

### The apps

- **Sign-in screen.** While it is open the app looks once, then every 30 s for two minutes. Each answer has to prove its id at the address it came from, or it is not shown. One line for each server: name and address. A server this app was signed in to before comes first and says so, beside the address and not beside the name, because a name can say anything. One with `https` is asked nothing and never called known: its certificate comes first, when signing in. Nothing is filled in until it is pressed, and several are never chosen from by the app. A line says to use it only in one's own network and to compare the address with the one in the server's window. The app on the server's own computer gets `http://localhost:<port>`, which never changes. The one whose address stands in the field already stays in the list, says so and has nothing to press. Nothing found: nothing shown.
- **Remembering.** After a successful connection to a server at `http://<home address>` without a path, the app asks for the proof and keeps the id. Signing in or out forgets it for the check below, so a server that was set up anew works after signing in again.
- **The check.** With an id kept, the app sends no cookie and no password to that server before it has proved its key at the address in use: right before every single request and connection, for syncing as well as for files, signing out and everything else. No proof is used twice. Asking takes 3 s and 8 KiB at most as a whole, whatever comes and however slowly. An answer that never ends counts as none. (A first version trusted a proof for 15 s. The emulator check caught a stranger who took the address over within that time and got the cookie.) This holds for the old address too, where a stranger's device may be by now.
- **Signing in again** at an address where another server used to prove itself: the password is not sent at first. The app says so, and the person has to confirm that the server was set up anew. When nothing answers the question for a proof, nothing is sent either: a false server could keep silent there and show its sign-in page a moment later. Without this a stranger at the old address would only have to wait until somebody signs in again. After a proof, every request of the sign-in needs its own again. A remembered password never goes to another server: on the phone it has to be typed for that.
- **Looking again.** After 20 s without a proof the app looks around, then 1, 2 and 5 minutes after the loss and every 15 minutes, and when its networks change. First it tries the address it used before, then the answers with the kept id, 8 at most (on a computer those next to the last address first, because the networks of Docker and Hyper-V on the server's own computer answer too). The first that proves the key becomes the address. The old one is kept for the next time. One line tells the person. All of this happens where the app reconnects anyway, never on a screen.
- **Never moved:** a server with a name, https, a path, an address on the Internet or of a VPN like Tailscale (100.64.0.0/10), or this computer itself. Nor does an answer with `"https":true` ever move an app.
- **Android** needs no permission for this up to Android 16. If a later version refuses the local network, the search ends quietly; no MulticastLock is taken, because the answers come to the phone alone.
- **Windows Firewall** asks once for the server (the question the guide already explains, it covers both kinds of connection). The app itself is not asked about: answers to its own question may come in.

## Trying to break it

Somebody else is in the same Wi-Fi, can send and answer anything, and wants the session cookie.

| Attack | What happens |
|---|---|
| A false server answers with the real id | It cannot sign. Not shown, not used |
| It passes the question on to the real server and hands back the answer, also with a `Host` that names itself | The real server signs the address at its own end of the connection, `192.168.1.20`. The app built the text with the address it really uses, `192.168.1.66`. They differ. This is why the server must never sign what it is told |
| It takes an old proof again | Another nonce |
| It sends the answer with a false sender address | The app goes to that address and asks there |
| It sends the app to another device with this | One harmless GET to a device in the same network, 8 at most for each search, without a cookie, no redirect followed, 4 KiB read at most, 3 s at most |
| It answers byte by byte or without an end, to hold the app or fill its memory | 3 s and 8 KiB at most, then it counts as gone. A first version began its time limit anew with every byte, so one byte a second held the app for good |
| It asks with the broadcast address as the false sender, so that the answer reaches everybody | No answer |
| It calls itself "Home (you used it before)" | The app says that beside the address, where no name can come |
| It answers faster, or a thousand times | It can keep the real one from being found, as it can by jamming the network. It never gets anything |
| It waits at the old address after the real server has moved | Before this version it got the cookie. Now it is asked for the proof first |
| A page in a browser at home asks for a signature (also with a name that points to the server) | The header, `Host` and `Sec-Fetch-Site` stop it |
| A false server in a café has the same address as the one at home, and gets the signature from there over the Internet | The server at home answers only callers at a home address and nobody behind a proxy, so not what comes through an opened port |
| It uses the server to flood somebody | Answers only within the same network, three times the question at most, ten a second |
| Two servers at home | Different ids. The app goes back to its own. The sign-in screen shows both |
| A copy of the server from a backup, with the same key | Both prove themselves, and both are the person's own, with the same accounts. The app stays where it is while that works. Whoever steals a backup has the accounts as well, so the key opens nothing more |
| The server has moved to https | The app is not moved. The sign-in screen offers the new address, and the certificate is checked there as always |
| A server that no longer does this, or was set up anew, at the old address | No proof, so no cookie. The app says so once and asks to sign in again if that is what happened. The password then waits for a second yes |

What it does **not** protect from, over plain `http://`:

1. Somebody who stands **between** the two (takes over the address of the server or of the router). They can read the cookie of any http connection, today as before. The proof is for the address, not for the rest of the conversation. Only https helps.
2. The first sign-in. A stranger's server with a nice name can be in the list, because every server there only proves that it is itself. Hence the line about the address, and nothing chosen by itself.
3. A server with this turned on, whose port is open to the Internet through a router or proxy that hides where callers come from. A plain nginx in front of the server does that when nobody told the server about it. Then the café row above would work for somebody who knows both networks. The same goes for somebody who has a device in both at the same time, but then they are in the home network anyway. The guide says to turn it off on a server that is open to the Internet.
4. The moment between a proof and the request right after it, some thousandths of a second.
5. The other way round: an app that knows the server's key does not connect while the server refuses the proof. That happens when discovery is turned off later (sign in once more, as the message says; the server cannot go on proving itself, because being open to the Internet is the reason to turn it off), and through a VPN that reaches the home address with a caller's address outside the three home ranges, such as a Tailscale subnet router with SNAT turned off.
6. Anybody at home can see that a ClipCascade server is there, its name and version, and slow the search down.

**Result:** safe enough over plain http for what it does. An attacker at another address gets nothing, which is better than before this version, and one in the middle gains nothing new. Both parts are built.

## Tests

Forged answers, answers from elsewhere, many answers, wrong nonce, a proof for another address, a relayed proof, replay, old servers without all this; end to end on Actions with network namespaces and several addresses.
