# The look: clear panes over colour ("kính mờ, màu biển")

Chosen by the owner on 1 January 2027 from the mock-up in `mockup/` (open `mockup/index.html` through any small web server).
The mock-up is the reference for shapes, sizes and motion. This page says what has to be the same everywhere.
It replaces the colours, the radius and the look in `DESIGN.md`. The wording, languages, history rules and 48dp touch areas there stay.

## Three layers

1. **Wall.** One still picture of soft colour behind everything. Never moves, never scrolls with the content.
2. **Tile.** What lies on the page: cards, rows, fields. A see-through fill and a bright rim. **Never a blur**, so a list of 500 rows scrolls as before.
3. **Glass.** Only what floats above content that moves: tab bar, top bar on the web, sheets, dialogs, menus, notes, the tray panel. A real blur of what is behind, where the device can. At most three at a time.

## Colours

| Name | Light | Dark |
|---|---|---|
| wall, ground | `#dfeefc` | `#0a1426` |
| wall spots: top left, right, lower left, bottom right | `#8fd0ff` `#7fe3dc` `#b6c4ff` `#fff3dc` | `#0e3f73` `#0a555e` `#2f3886` `#14233f` |
| ink | `#0e1c33` | `#f2f6fc` |
| muted | `#43536b` | `#c6d0e0` |
| accent, and its lighter top | `#0b5fd6` `#1a86ee` | `#1863cf` `#2f7fe6` |
| tint (words and icons in colour) | `#0a56c2` | `#a9d0ff` |
| ok / warn / bad | `#0c6b43` `#8a4b00` `#b3261e` | `#6ee0ad` `#ffcb6b` `#ffa69e` |
| tile / raised tile | white 56% / 78% | white 8.5% / 15% |
| well (fields, tracks) | `rgb(20 45 90 / 7%)` | black 24% |
| glass | white 58%, blur 26, saturation 1.7 | `rgb(34 46 70 / 58%)`, blur 26, saturation 1.5 |
| plain pane (see below) | `#fbfdff` | `#1a2438` |
| line | `rgb(20 40 80 / 10%)` | white 11% |

On a well, on glass and on a small coloured ground some of these are too faint when a spot of the wall lies below. The web has its own there: quiet `#36445a` (light; dark is muted) for muted words, ok `#0c5b40` / `#88e4bd`, bad `#9a2521` / `#fdb2ac`. What is switched off stands on a well in quiet words and is not faded.

Rim: one pixel, light from the upper left: strong, nearly nothing in the middle, medium at the lower right. Light: 95%, 25%, 70% white. Dark: 50%, 6%, 24%.
Words need 4.5 to 1 against the real pixels behind them (3 to 1 from 24px, or bold from 19px). Measured, not guessed.

## Shapes

Bars, buttons, search and tabs are round at the ends. Tiles 22, large cards 26 to 32, sheets 38 on the phone and 30 on the computer. A shape inside another has the outer radius less the gap.
Title 31 on the phone, 27 on the computer, bold 700. Section 16, 600. Body 15, small 13 and never smaller. Letters: Be Vietnam Pro (OFL, its licence goes along), 400 500 600 700, with the system's own as the fallback.
One accent button a screen. Icons are line icons of 1.8 from the sprite. No pictures, letters or icons of Apple.

## Motion

- The drop under the chosen tab slides and overshoots a little (about 450 ms, `cubic-bezier(.3,1.35,.45,1)`). Sheets rise in 400 ms, notes pop in 350 ms, a page comes in within 300 ms after the press (rows may follow by 30 ms each, five at most). A pressed thing shrinks to 96%.
- Only `transform` and `opacity` move. Nothing moves for ever except the one ring while sync is running, and that stops in the background.

## The plain version

The same screens with the plain pane in place of glass and no blur. Used by itself when the person asks their system for less transparency or more contrast, when the system cannot blur, in battery saver, and when the device is weak. With less motion asked for, everything is simply there. Both are separate switches: one may be on without the other.

## Words

- A screen says what it is for in its title and does not explain itself twice. Long help goes behind "Chi tiết" or into the empty state.
- Every button has a verb. Two actions of the same weight are never stacked as equal buttons: one is the accent, the others are quiet.
- Empty, loading, offline and failed each have their own picture on the screen (see "Lúc" in the mock-up), with what to do next. Loading shows the shape of what comes, not a turning wheel, when it takes longer than 300 ms.
- No function of today disappears. What no longer stands on the first screen has a place one press away, and this page lists it.

## How it merges

Work is on `feat/ui-glass` and its branches `feat/ui-glass-web`, `-android`, `-windows`. Others are changing screens on `feat/next3`, `feat/hold*`, `feat/links*`, `feat/ocr-android`. So: the look lives in the shared pieces (`app.css`; `theme.js` and `components/`; `gui/theme.py`), keeps the names those pieces already have, and edits to a screen are small and explained in the commit. The workflow `ui-pictures.yml` and `scripts/v1/ui/` help only this work and may go after the merge.

## Android: where things went, and how the glass works

| Before | Now |
|---|---|
| "Gửi từ ứng dụng khác", a card at the end of the first tab | the last line of the first tab, opens a sheet |
| Lengths of a pause, unfolded below the button | a sheet |
| "Dừng đồng bộ", a button | a quiet line below "Tạm dừng đồng bộ" |
| What else can be done with an item or a snippet, unfolded in the list | a sheet, also with "Sao chép" and "Ghim". It stays open while a snippet is moved |
| The unit of the size limit, a menu | a sheet |
| Files that wait and files on their way, below the state | above it |
| New on the first tab | the devices that are connected ("Xem tất cả" leads to the signed-in devices) and the two latest copies |
| "Xóa tất cả" beside the title of the history | beside the line on where the history is kept |
| A question to sign in again, below the files on their way | above them and the files that wait: then the state comes first, with the one blue button of the screen |
| That nothing is encrypted, a line in colour | a warning with its sign, at the same place |
| What went wrong at sign-in, below the password | above the form; the page goes there |
| Undo, a line between the history and the tabs | a note above the tabs, with the other notes. The list leaves room for it |
| "Pinned" in the line below an item | the headings "Đã ghim" and "Gần đây" |
| "Không phải nội dung nhạy cảm", unfolded when hidden content is shown | right below that content, and in the sheet of the item |
| The buttons below each link | a tap shows the link, the sheet has "Chép" and "Xóa" |
| "Link của tôi" inside the card for sending | a row of its own below it |
| "Nội dung có thể nhạy cảm", "Giấy phép" and "Tạo tệp báo lỗi" in the settings | the same places, as rows with icons |

- `android/…/look`: `GlassHost` holds the wall and the page. From Android 12 on it records them in a RenderNode, and each `PaneView` of the kind "glass" draws that once more, a quarter as large, with a RenderEffect (blur, then saturation). It draws again only when something behind it has changed.
- How little is drawn for it, because every frame covers the whole window again. Each of these was measured (numbers below), and the rest of the ideas were dropped:
  - The wall is 800 cells with a colour at each corner (`Look.drawWall`), not a picture looked up for every point. Before Android 10 it is the picture. The window's own colour is drawn only where no wall is (`Ground`).
  - The corners and the rim of a surface are drawn once for each size, kind and theme and then copied (`Edges`); the middle is one plain rectangle. So a tile has one fill and no shadow.
  - The ends of a page, where it fades into the wall, are pictures too.
  - A row cuts nothing off at its round corners, except for a moment after a tap, for the spreading colour.
- Numbers from the emulator of the workflow, which draws without a graphics chip, in milliseconds, the app before this look and now on the same machine (three machines, runs 53186315141 and 53190592130; "first" is this look before this work, from an earlier run):

  | Median | Before | First | Now |
  |---|---|---|---|
  | A frame while 500 rows are scrolled | 65 to 81 | 121 to 150 | 81 to 101 |
  | Only the drawing of it | 37 to 50 | about 75 | 48 to 61 |
  | A frame while the tabs are changed | 32 to 48 | 150 | 77 to 105 |
  | Only the drawing of it | 29 to 37 | about 76 | 47 to 62 |

  So scrolling still takes a fifth to a quarter longer than before, and that is the look itself: without any blur ("plain pane") it is 15 to 20 percent, and the rest is the wall and seeing it through the tiles. Changing tabs draws three times as many frames, because the drop, the button and the page move. Nobody has measured it yet on a phone, where a graphics chip does this work.
- Keeping the pages of the tabs for later was measured on 1 January 2027 (run 53213494951, two machines, each app twice). A frame takes as long as before. The page is there sooner: 34 in place of 50 ms after the tap on the faster machine, about 80 in place of 220 on the slower one, where the same processor also draws every frame. It is not done: leaving the history hides codes again, stops reading a picture and keeps a draft, and pages out of sight would go on changing with everything that arrives. A page without its way in made no difference either.
- What did not help: hardware layers while a page comes in, a wall without transparency or in full size, a blur from an eighth of the size, and a picture in place of Android's shadow under the glass.
- The plain pane: before Android 12, in battery saver, with high contrast text or more contrast, when blur is switched off for windows, on a device with little memory, and after an error. `adb logcat -s ClipLook` says which.
- What shines through glass has a limit for each colour (`limit` in `Look.kt`): in the light it is never darker, in the dark never brighter than that. Otherwise a white picture below the tabs leaves 2.4 to 1 for their words in the dark, and a black one 2.6 to 1 in the light. Now the walk measures 4.5 to 6.2 over both. The wall and the tiles stay within the limits, so nothing else looks different.
- The ground of something that can be pressed is a view of its own (`Fill`, `Pane`), never the `backgroundColor` of a pressable with a ripple: Android went on drawing the old colours of these when the theme or the language changed.
- The ring on the first tab runs twice when the phone gets connected and then rests, also when somebody comes back to the tab. One that runs for ever would draw the glass of the tabs again and again.
- `theme.js` keeps its names. `bg` is see-through now, because the wall is behind every page; `ground` is the colour of the wall.
- A page needs no care for Android's bars or the tabs when it uses `Screen`, or `usePageStyle()` for a list.
