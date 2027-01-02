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

- The drop under the chosen tab slides and overshoots a little (about 360 ms, `cubic-bezier(.3,1.35,.45,1)`). Sheets rise in 400 ms, notes pop in 350 ms, a page comes in within 300 ms after the press (rows may follow by 30 ms each, five at most). A pressed thing shrinks to 96%.
- Only `transform` and `opacity` move. Nothing moves for ever except the one ring while sync is running, and that stops in the background.

## The plain version

The same screens with the plain pane in place of glass and no blur. Used by itself when the person asks their system for less transparency or more contrast, when the system cannot blur, and in battery saver. With less motion asked for, everything is simply there. Both are separate switches: one may be on without the other.

**Fewer effects** ("Giảm hiệu ứng", on the phone in the settings under "Hiển thị") is both at once, and the wall is its ground in one colour. The phone turns it on by itself when it has little memory or when it draws too slowly, and says so at the switch. What the person chose always wins.

## Words

- A screen says what it is for in its title and does not explain itself twice. Long help goes behind "Chi tiết" or into the empty state.
- Every button has a verb. Two actions of the same weight are never stacked as equal buttons: one is the accent, the others are quiet.
- Empty, loading, offline and failed each have their own picture on the screen (see "Lúc" in the mock-up), with what to do next. Loading shows the shape of what comes, not a turning wheel, when it takes longer than 300 ms.
- No function of today disappears. What no longer stands on the first screen has a place one press away, and this page lists it.

## How it merges

`feat/ui-glass` holds the web and the phone in the new look, on top of `feat/next3` at 07d74c9 (kit 3.15.0), so that branch takes it without conflicts as long as it has not moved. `feat/ui-glass-web` and `-android` are in it and need nothing more. Windows is only a study (`docs/v1/ui/WINDOWS.md` on `feat/ui-glass-windows`): the app there still has its old look until the owner has chosen how to draw it.

- The look lives in the shared pieces (`app.css`; `theme.js`, `components/` and the glass in Kotlin). A new screen on the phone takes its list style from `usePageStyle()`; `theme.bg` is see-through there.
- The guide and the checklist in `docs/v1/trial/` name buttons by their words. Those are unchanged, but some moved (the list above), so the steps should be read once against the new screens.
- `ui-pictures.yml` and `scripts/v1/ui/` help only this work and may go.
- To look at on a real phone: scrolling a long history and changing tabs (the emulator is slower than before), battery after ten minutes, dark mode changed while a sheet is open, a sheet with TalkBack, and a file sent while Wi-Fi changes to mobile data. The last failed once in a test run ("Android 9, breaks and folders", run 53232602524, first attempt) after two changes of network within 5 seconds; the code for it is that of `feat/next3`.
