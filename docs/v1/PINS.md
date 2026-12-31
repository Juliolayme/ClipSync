# Đồng bộ mục đã ghim

Viết ngày 31/12/2026. Phần dưới viết bằng tiếng Anh vì dành cho người viết mã.

## Bạn cần biết gì

- Ghim một mục trong lịch sử ở máy này thì các máy khác của bạn cũng có mục đó, đã ghim sẵn. Chữ và ảnh đều được. Bảng nhớ tạm của máy kia không bị đụng tới.
- Bỏ ghim ở máy nào cũng được, các máy khác bỏ ghim theo. Mục đó vẫn nằm trong lịch sử của chúng thêm 30 ngày như mọi mục khác.
- **Xóa** một mục đã ghim thì máy bạn đang dùng xóa hẳn, các máy khác chỉ bỏ ghim. **Xóa tất cả** chỉ có tác dụng trên máy đang bấm, các máy khác giữ nguyên mục ghim của chúng.
- Máy đang tắt thì nhận sau, vào lúc nó và một máy đang có mục đó cùng có mạng. Máy chủ không cất gì.
- Hai máy cùng sửa một mục khi không thấy nhau: một bên ghim, một bên bỏ ghim thì mục **vẫn được ghim**, để không mất thứ bạn muốn giữ.
- Nội dung luôn được mã hóa như tin gửi giữa các máy. Tài khoản đang tắt mã hóa thì không đồng bộ mục ghim.
- Mục "Chỉ trên máy này" không bao giờ được gửi đi, kể cả khi ghim.
- Máy dùng bản cũ không nhận và không gửi gì, mọi thứ trên máy đó như trước. Cập nhật xong thì mục đã ghim sẵn trên máy đó cũng được đồng bộ.
- Lúc tạm dừng đồng bộ thì mục ghim cũng dừng, hết tạm dừng thì các máy đối chiếu lại.
- Tắt được riêng: khay trên máy tính, và mục Lịch sử trong Cài đặt trên điện thoại.

**Giới hạn:** chữ tối đa khoảng 1 MB, ảnh tối đa 10 MB mỗi mục. Mục lớn hơn vẫn ghim được nhưng chỉ ở máy đó, app nói rõ lúc bạn ghim. Mỗi máy nhận tối đa 100 MB ảnh ghim và 1.000 mục.

---

## 1. The idea

Every device keeps, beside its history, a small table of what it knows about pins. Whenever two devices see each other they compare the tables, and both end up with the same one. Content follows afterwards, asked for by the device that lacks it.

- **The server keeps nothing** and does not change. Messages go over `/filesharing` as messages between two devices (FILE_SHARE.md), in both server modes. An older server passes them on too, but only one from 3.12.0 passes on `features`, and without that nothing happens.
- **No clock.** Each pin has a number that goes up with each change by a person.
- **The order of messages does not matter, and neither does one that arrives twice.** So what an old recording of a v 1 account can do is nothing.

Why not a list on the server: it would have to be sealed with the account's key, which changes with every new password, and KEYS.md rests on losing that key costing nothing. It would also be the first content that the server keeps. What this design gives up: two devices that are never on at the same time never meet. "Sending while the other device is off" can carry the same messages later without a change here, since they may arrive late and twice.

## 2. The table

Kept with the history, sealed like it, and gone when it is gone. For each account (by username):

```
id     "t" (text) or "i" (image), then b64u(SHA-256(content)), 44 characters
n      1, 2, 3 …          one more with each change by a person
p      1 pinned, 0 not
row    the item of the history here, or none
gone   pinned elsewhere, but cleared from this device
size   bytes of the content
```

The content of a text is its UTF-8, that of an image its file. An `id` is only a name: for an image that another system wrote anew the name stays the one from the first device. It never leaves the devices unsealed, and it is not on the disk in the clear, because the hash of a short text can be guessed.

**(n, p) decides.** Of two entries the one with the larger `n` counts; with the same `n` the pinned one. That is a total order, so all devices end with the same entry whatever they hear first.

| What happens here | Entry |
|---|---|
| Pin | None yet: `n` 1, `p` 1. Unpinned or `gone`: `n`+1, `p` 1. Pinned already: unchanged |
| Unpin, or delete a pinned item | Pinned: `n`+1, `p` 0. No entry: none |
| Clear all | Pinned entries become `gone`, `n` stays |
| A newer entry with `p` 0 | The item is unpinned, stays, and starts new 30 days |
| A newer entry with `p` 1 | An item that is still here is pinned, otherwise the content is wanted. No longer `gone` |

**At the start, and when somebody signs in,** the table is compared with the history, because an older version of the app may have worked with it: pinned here but not in the table → pin; pinned there but unpinned here → unpin; the item has disappeared → `gone`, **never** an unpin. So a history that was lost or could not be opened never unpins anything elsewhere.

**Not in the table:** items marked "here only" (D131), texts over 1,000,000 bytes, images over 10 MiB, and items beyond 1,000 pinned ones. They are pinned on this device only. An item pinned with one account does not go to another one: it is taken in only while no other account here has it as pinned.

Unpinned entries are kept so that a device that was away hears of them, the last 1,000 that changed. A device that was away for longer than that brings such a pin back.

Two images with the same pixels but different files are one item on a computer. Then the smaller `id` stays pinned and the other one is unpinned with `n`+1, on every device the same.

## 3. Messages

`features` has the word `pins` when the app can do this and its messages are sealed (an account with its own key, or encryption on). Nothing about pins is sent to a device without the word, or in the clear. The bodies are messages about files, so they are sealed as those are: `{"sealed":…}` for v 1, a packet of kind 16 in `{"sealed2":…}` for v 2. Nothing here depends on which.

```
{"op":"pins","state":[["tLPJ…",3,3,120],…],"ask":true}
{"op":"pins","get":"iW3s…","at":240000}
{"op":"pins","part":"iW3s…","at":240000,"size":812345,"sum":"<b64u SHA-256>","age":86400,"data":"<base64>"}
{"op":"pins","none":"iW3s…"}
```

- **`state`**: entries `[id, n, flags, size]`; flags 1 pinned, 2 the sender can give the content. At most 500 in one message, more in further ones. `ask` (in the last one) asks for the other's table in return; the answer never asks.
- **Who begins:** a device sends its table with `ask` to every device with the word when it has connected, and again when it takes part again (after a pause, after the switch was off). Nobody else has to do anything when a device appears.
- **A change** goes at once to all of them as a `state` with the entries that changed. So does the news that a wanted content has arrived, for others that want it too.
- **`get`** asks for up to 8 parts from `at` on. The answer is that many `part`s, or `none`. A part has 30,000 bytes, the last one fewer. `at` is a multiple of 30,000. The next `get` goes out when these have arrived, so no more than 0.5 MB are ever on their way, far below the 8 MiB at which the server closes a slow connection.
- `sum` is the hash of the whole as this sender has it. The receiver compares it at the end, for a text also with the `id`. `age` is how many seconds ago the item was last used there, so that the order is about the same.
- One content at a time. 20 s without a part: leave it, take the next one, and try this one again when a device says that it has it.
- What is not of this form is left out: `n` from 1 to 2^31, `size` up to the limits above. A word that is not known is ignored.

**When nothing goes out or comes in:** paused, history off, the switch off, encryption off. `send_clipboard` off: no `state`, no `part`. `receive_clipboard` off: `state` is ignored, and no `ask`. Pictures off: images are neither given nor wanted. What a person changes meanwhile stays in the table and goes out afterwards.

A received pin goes into the history only. It never touches the clipboard, and makes no notification.

## 4. What the server and others can learn

The server sees that sealed messages pass between two devices, when, and how large. It can hold them back. It cannot read or change them, and repeating them changes nothing: a table that was already heard loses to the present one or equals it.

A device that was signed out keeps what it had, pins included. As in KEYS.md, section 7: after losing a device, change the password.

A device of the account can pin and unpin for all, as it can write to all clipboards.

## 5. In the code

| | Rules | Storage | Exchange |
|---|---|---|---|
| Desktop | `pins/rules.py` | `history/store.py`: a sealed value `pins` in the table `meta`, which older versions leave alone | `pins/service.py`, on a thread of its own, over `files/service.py` |
| Android | `PinRules.js` | `ClipboardHistory.js`: `pins` in the encrypted list | `PinSync.js`, over `FileSharing.js` and `files/FileEngine.kt` |

`docs/v1/pins_vectors.json` holds names, tables and messages that both have to treat alike.

The terminal app for Linux has no history, the web page has no key: neither takes part.
