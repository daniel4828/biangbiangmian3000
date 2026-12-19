# MOBILE-UX: smartphone-first design for BiangBiangMian (T59, issue #1748)

Scope: PROJECT.md part 4 (mobile first), part 1 sections 13, 17, 18. Design only, no application code changed.
Removed features (podcasts, audiobooks, transcription, e-mail, Instagram, acquisition) are ignored. Knowledge base,
article saving, book reader and "Listening shelf" are undecided: nothing below depends on them.
All UI texts are drafted in English (open question Q4 asks whether family needs German).

Evidence notation: paths are relative to `static/`; `html:` = `index.html`, `css:` = `style.css`. Pixel heights marked
"(computed)" come from the CSS values, not from a rendering. Contrast ratios are computed from the hex values with the
WCAG formula and must be re-checked with a tool.

## 0. Key decisions (summary)

1. Bottom tab bar with five destinations (Learn, Words, Add, Progress, Me) on phone and tablet; the docked side menu
   stays on desktop (>= 1000 px), same five on top, today's expert entries below.
2. Review becomes a full-screen shell: top bar, scrolling stage, fixed dock (aux row + 60 px action row). Show answer and
   the four ratings share one spot. Tab bar and floating composer are hidden while reviewing. Desktop >= 1100 px and all
   shortcuts are unchanged.
3. Double-tap protection is time-based and touch-only (350 ms after reveal, 400 ms after a new card); keyboard and mouse are
   never delayed; no confirmation dialogs in the hot path.
4. "Study now" never opens the Story setup modal (Q1). The floating composer and the edge-swipe gestures go below 1000 px.
5. Pinch zoom is re-enabled; `touch-action: manipulation` stops double-tap zoom instead. Rating colours darkened to 4.5:1,
   no text under 12 px.
6. Browser storage is split into account scope and device scope; drafts and a rating outbox make backgrounding, screen
   lock and a dead connection harmless.
7. Settings: 7-item beginner page, "Advanced" behind a switch, a scope chip on every setting, confirmation before a change
   hits several decks. Plain CSS/JS: `static/mobile.css`, `static/js/shell.js`, `static/js/resilience.js`.

## 1. Audit of the current state

### 1.1 Findings, ranked by effect on a learner

| # | Finding | Evidence | Effect | Fix |
|---|---------|----------|--------|-----|
| 1 | Starting a session first shows an AI "Story setup" modal (content mode, model list with prices, HSK slider, grammar focus) whenever the deck has no story today. A family member sees "GPT-6 Astra $10.00/$50.00" before the first card. | `js/review.js:68-76` (opens `openStorySetup`), `html:1031-1196`, model list `html:1155-1175` | Blocks the two-minute session at step 1 | S5 |
| 2 | Deck rows start sessions through 3 category pills plus up to 4 micro-buttons each (suspend badge 15 px, pill ~23 px, speed mode, gear, regenerate ~20 px). On a phone this is an unreadable strip of tiny targets. | `js/home.js:316-327`, `css:2318-2331, 2342-2367, 2396-2413` (computed heights) | Wrong tap, no clear "Start" | S5 |
| 3 | Review has no anchored action zone. Show answer and ratings are in the page flow after variable content (`side-front` / `side-back` swap changes height); Undo and the counters live in the top header, wrapped on two or three rows; the 112 px floating search composer covers the lower part of the page; error banner and story banner are inserted above the card and push it down. | `html:39-73, 306-310, 435-440`, `js/review.js:1251-1254`, `css:6512-6565, 6650, 6864-6890, 407-416, 440-451` | Unstable button positions, thumb must reach the top for Undo | S2, S3 |
| 4 | Failure and interruption handling: `api()` has no timeout or abort; `rate()` disables the rating buttons and awaits forever on a stalled connection; errors appear as a 6 s banner at the top of the page (invisible when scrolled); a 401 redirects to `/login` with no return path and no draft; no `visibilitychange` handling in review or add; no input drafts; no service worker. | `shared.js:11, 14-17`, `js/review.js:4150, 4177, 4198-4199`, `app.js:1456-1462`, `css:407-416`; `grep` finds `visibilitychange` only in `app.js:1538`, `home-discovery.js:90`, `js/player.js:1857` | Lost rating or typed answer, frozen screen without explanation | S4 |
| 5 | Accessibility and touch safety: zoom blocked; three of four rating colours fail 4.5:1; many 10-12 px texts; delete card is one tap below a 25 px menu button and executes at once; refresh-sentence button sits beside Show answer; edge swipes collide with iOS/Android back gestures. | `html:5`, `nozoom.js:1-11`, `css:62-65, 1000-1017` (white on `#d97706` 3.2:1, `#16a34a` 3.3:1, `#0891b2` 3.7:1, `#dc2626` 4.8:1), `css:493, 510, 697, 704`, `html:197-202`, `js/story-setup.js:1657-1658`, `html:306-310`, `js/home.js:396-414` | Excluded users, accidental data loss | S1, S3, S8 |

Further findings below, grouped by the audit topics you asked for.

### 1.2 Desktop assumptions

- Desktop-first stylesheet patched with `max-width` queries (560/600/700/1099 px): `css:15, 163, 371, 400, 647, 754, 1059, 6654, 6864, 6893`.
- Review is a three-column grid at >= 1100 px; below it the mascot and calendar tiles stack under the card
  (`css:5329-5343, 5359-5404`, `html:469-511`). `main` is capped at 500 px (`css:264-271`), the card has 24 px side padding
  (`css:546`): 272 px of content at 320 px.
- "Random words" opens a pop-up window (`js/misc.js:159-162`); import preview is a table with fixed column widths
  (`html:1405-1414`); the conflict dialog is a fixed desktop box (`html:1440-1458`).
- Shortcut hints live in `title=` tooltips (`html:26, 71, 109`), invisible on touch.
- Hover-revealed actions: story regenerate (`css:692-695`), per-deck "new first" (`css:2535-2540`), suspend badge at .35
  opacity (`css:2415-2421`), heat-map day summary (`js/stats.js:5-9`; click opens the full panel). Knowledge rows already
  use swipe actions plus an undo toast (`css:3752-3770`): a good precedent.
- Deck rows and home rows are clickable `div`s without role or keyboard handling (`css:2204-2214`, `js/home.js:500`).
  The Shortcuts page is shown to everyone (`js/settings.js:934-941`).

### 1.3 Touch targets and top-of-screen controls (computed from CSS)

Under 44 px: card toggle chips (pinyin, translation, star, flag, ask AI) ~22 px (`css:1732-1759`); Undo and Session ~25 px
(`css:978-989`); card menu "..." ~25 x 36 px (`css:3248-3259`); category circles 24 px, 36 px hit area on coarse pointers
(`css:1104-1113, 8220-8224`); deck category pill, speed, gear, regenerate ~20-23 px (`css:2318-2383`); suspend badge 15 px
(`css:2396-2413`); hint save star and "always show" eye 14-16 px with no padding (`css:861-872, 1708-1721`); modal close
44 px only on coarse pointers (`css:1170-1178, 8218`); composer buttons 36/34 px (`css:6593-6612`); tree arrow 10 px (`css:2218`).
Already fine: rating buttons ~52 px (`css:1000-1017`), phone speaker ~46 px (`css:754-766`), deck regen 44 px under
`(hover: none)` (`css:2511-2513`), a short `(pointer: coarse)` list (`css:8211-8225`).
Frequent controls at the top: Undo and Session graph in the header counts row (`html:71-72`), card menu, audio, speed pill and
category circles in the card head (`html:182-223`), the only route to 15 destinations is the top-left hamburger (`html:26`),
Back is top-left (`html:27`). Only Show answer and the ratings are low, and only on short cards.

### 1.5 Fixed widths, 100vh, safe areas

- Fixed pixel widths: composer input `min(220px, 40vw)` (`css:185-189`), loading bar 260 px (`css:295`), tasks panel 320 px
  (`css:6955`), listening hint row max 320 px (`css:842`), desktop grid `300px 500px 300px` (`css:5367`, desktop only).
- Plain `vh` for heights: `css:221, 6641, 6957` (60/55/60 vh), `css:1157, 4020` (85 vh), `css:1514` (92 vh), inline `88vh`
  (`html:1443`), `86vh` (`shared.js:61`), `min-height:100vh` on login/add (`login.html:13`, `add.html:25`). `dvh` is used
  correctly with a `vh` fallback at `css:2586-2587, 4798, 5368-5369, 7999-8000`.
- Safe-area insets are used in about twenty places (`css:424, 6290-6291, 6495, 6515, 6650-6652, 7027, 8140, 8196`) but
  `index.html` has no `viewport-fit=cover` (`html:5`), while login, add, dict and save have it (`login.html:5`,
  `add.html:5`). Without it `env(safe-area-inset-*)` is 0 in the browser, so these rules do nothing on `/`. Once the
  meta is added, the sticky header (`css:107-120`) needs a top inset.
- `html, body {height: 100%}` plus `main {overflow-y:auto}` (`css:91-93, 264-271`) mix document scroll and inner scroll;
  `js/settings.js:75-79` resets both. Which one scrolls (and whether the browser toolbar can collapse) cannot be judged
  without rendering.

### 1.6 Keyboard overlap

- Only the composer follows the keyboard (`--kb-offset` from `visualViewport`, `js/review.js:2737-2750`, `css:6554`).
- Centred modals ignore it: `#edit-modal` (`css:1147-1161`, 85vh), `#setup-modal` (`css:1505-1515`), conflict and import
  modals. The add-word modal docks to the bottom at <= 560 px but without `--kb-offset` (`css:6486-6496`); on iOS fixed
  elements stay behind the keyboard (the comment at `js/review.js:2737-2739` says so). Real-device check required.
- Creating cards auto-focus a text field 80 ms after render (`js/review.js:1184, 4064`), so the keyboard opens on every
  such card, even in word-bank mode where tiles are the primary input (`js/review.js:4053-4059`).
- Inputs with 15 px text (`.edit-input`, `css:1192-1193`) trigger iOS focus-zoom; today zoom-out is blocked (see 1.7).

### 1.7 Zoom blocking (judged against its reason)

`nozoom.js` (`nozoom.js:1-11`) sets `touch-action: pan-x pan-y` on `<html>`, cancels `gesturestart/gesturechange`, and
cancels two-finger `touchmove`; `html:5` adds `maximum-scale=1, user-scalable=no`. Reason given in the file: stop pinch and
double-tap zoom. Judgement: the reason is legitimate (a tap-heavy UI must not zoom on a fast double tap), the means are
not. Blocking pinch fails WCAG 1.4.4 (resize), and a learner cannot enlarge a 20-stroke character. Worse, iOS focus-zoom on
15 px inputs still happens, and with pinch blocked the user may be unable to zoom back out. Decision: remove all of it,
keep `touch-action: manipulation` on `html` (removes double-tap zoom, keeps pinch), set inputs to >= 16 px.

### 1.8 Contrast, focus, ARIA

- Contrast (computed): white on `--hard #d97706` 3.2:1, on `--good #16a34a` 3.3:1, on `--easy #0891b2` 3.7:1, on
  `--again #dc2626` 4.8:1 (`css:62-65`) with 13 px bold text (`css:1004`). `--muted #64748b` on `--bg #f5f6fa` about 4.4:1
  (`css:22, 26`) and it carries 10-12 px texts (`css:493, 510, 697, 704, 1768`). Dark theme is better (`css:8047-8113`).
- Login, add and dict pages follow only the system dark mode and ignore the chosen theme (`login.html:46-52`,
  `theme.js:7-8`).
- Focus: a global `:focus-visible` ring exists (`css:81`), good. Several inputs remove the outline and substitute a
  border colour (`css:197, 1200, 1342, 2195`), acceptable. No focus management for modals or view changes.
- ARIA: only four `role=` attributes in `index.html` (`html:262, 290, 403, 1029`); modals have no `role="dialog"`
  or `aria-modal` (`html:694, 990, 1031, 1296`); icon-only buttons (`...` `html:197`, back `html:27`, speaker `html:190`,
  undo `html:71`) rely on `title`. `showConfirm` is a custom dialog (`app.js:1049`) with unknown a11y behaviour.
- Mixed UI languages: German placeholder (`html:388`), "Zeitform?" (`html:377`), Spanish conjugation label
  (`html:443-448`), Chinese done screen and mascot caption (`html:519-520, 478`), "Wortschatz" (`html:546`).

### 1.9 Layout shifts

Header title swaps per view (`app.js:1153-1163`); error and story banners are in flow above the card
(`css:407-451`); front/back swap (`js/review.js:1251-1254`); conditional card-head items (`js/review.js:938-976`);
rating row depends on content height. Chinese font stack lacks Android names ("Noto Sans CJK SC", "Source Han Sans SC",
"Droid Sans Fallback") and `--font-zh` is used once (`css:34-35, 2692`); `<html lang="en">` (`html:2`) and no
`lang="zh-Hans"` on rendered Chinese (only three inputs, `html:1007, 1013-1014`), so Android may pick Japanese glyph
variants for Han characters. Cannot be judged without a real Android phone.

### 1.10 Data loss when backgrounded

Add-word input is cleared on submit and on close (`js/review.js:3029-3031, 3092, 3042-3049`); the add queue is
in-memory; typed creating answers and word-bank input live only in DOM nodes; the "note for next time" is sent with the
rating (`js/review.js:4162-4163`); session state (`deckId`, `category`, `story`) is in JS variables, so a reloaded
tab returns to the deck list (`js/boot.js:25`). iOS kills background tabs regularly. Audio auto-play on reveal and on
listening cards (`js/review.js:1523-1524, 1031-1037`) has no mute setting among the files read, and a blocked
`play()` fails silently (`js/story-setup.js:2112`). All browser storage keys are global, not per account
(`app.js:113, 370`, `js/story-setup.js:324`, several dozen keys, none with an account prefix), so two people on one phone share language, keymap, hint stages.

### 1.11 What cannot be judged without rendering

Visible height under browser toolbars; which element scrolls (1.5); keyboard behaviour of modals (1.6); Chinese glyph
variants on Android (1.9); whether four rating buttons fit at 320 px today; `backdrop-filter` cost on old phones
(`css:107-112, 6537-6546, 7036-7037`); iOS scroll lock behind sheets; real touch accuracy; autoplay policy per browser.

## 2. Information architecture

### 2.1 Final navigation

Persistent bottom tab bar, five items, in this order (thumb zone, Add in the centre):

```
+---------+---------+---------+----------+---------+
| Learn   | Words   |  [ + ]  | Progress |  Me     |
| (23)    |         |   Add   |          |         |
+---------+---------+---------+----------+---------+
```

Why a tab bar: the five user journeys are "study now", "see/manage my words", "add a word", "how am I doing", "my account".
They are peers, used in short interrupted sessions, so one-tap switching beats a drawer. Today the only route to
15 destinations is a drawer behind a top-left button plus edge swipes (`html:26`, `js/home.js:364-416`).

- Learn: a due summary and one primary button "Study now" (details in 3 and 5).
- Words: deck list (collapsed by default) and word list (browse) with search; deck detail; word detail.
- Add: type or paste a word, preview, look up (details in 4).
- Progress: calendar heat-map, evolution chart, history (stories and sessions, from "Archive").
- Me: account, beginner settings, advanced settings, usage, sign out.
- The tab bar is hidden in the review shell, in sheets with a text input focused (keyboard open), and in the onboarding.
- Each tab keeps its own scroll position and sub-screen stack. Android back and iOS swipe-back use the existing
  `history` stack (`js/misc.js:100-144`): back pops sub-screens, from a tab root goes to Learn, from Learn leaves the app.
- Due badge on Learn: number of cards due now, `aria-label="Learn, 23 cards due"`.

### 2.2 Mapping of existing views, menu entries and dialogs

| Existing | New place |
|----------|-----------|
| View `decks` (home): due counts, deck tree, calendar, evolution | Learn (counts, Study now); Words (deck tree); Progress (calendar, evolution) |
| View `review` | Review shell (no tab bar), entered from Learn, Words (deck), or onboarding |
| View `done` | Learn "All done" state plus Session sheet |
| View `loading` (generation progress) | Inline on Learn ("Preparing your cards") with Cancel; no full screen unless generation is required |
| View `browse` (Wortschatz) | Words tab, word list mode |
| View `word-detail`, `hanzi-detail` | Words > word page (push screen); also sheet from review |
| View `stats` | Progress |
| View `settings` | Me > Settings (beginner / advanced split, section 6) |
| View `archive` | Progress > History |
| Views `knowledge`, `books`, `listening` (undecided) | Desktop side menu "Library" if kept; phone: Words > Library row only if kept. Not in the tab bar. |
| Menu (`js/home.js:364-379`): Add Word, Dictionary, Random, Add Card | Add tab: add, "Look up", an "Ideas" row (same tab, no pop-up window), "Add a sentence card". Cmd+A, key A and `/dict` keep working |
| Menu: Browse Cards, New Deck, Trash | Words tab (key B still works); "+ New deck" extended button above the tab bar; "..." > Trash |
| Menu: Stats, Archive | Progress, Progress > History |
| Menu: Settings, API Costs | Me > Settings, Me > Usage (per-account limits, T43) |
| Menu: Import | Add > "Import a file" (advanced row); phone shows a summary and "Import all", the detail table is desktop only |
| Dialog: Deck Options (`html:693-965`) | Words > deck > Settings (full-screen page, section 6.3); from review via More sheet |
| Dialog: Story setup, All start choice, Unfinished cards | Not on the Study-now path. Deck > "New story..." and Learn > "..." (advanced). Choice "existing sentences or new story" becomes one setting (Q1). |
| Dialogs: Edit card, Add word, Dict result, Prompt, Session summary, FSRS inspector, Story modal | Bottom sheets on phone (section 8.5); unchanged centred modals on desktop |
| Dialogs: Server logs, Sync (local mode only), Conflict, YAML edit | Me > Advanced (admin / local mode only); conflict is a full-screen step; YAML edit hidden on touch devices |
| Background tasks panel (gear badge, `html:77-85`) | Inline row "Working on 2 things" on Learn and Add |
| Header search composer (`html:107-129`, key Cmd+K) | Add tab and Words search on < 1000 px; unchanged on >= 1000 px |
| Header language tabs, Back, logo (`html:27-36`) | Language chips inside Words and Add; Back is the OS back; logo not needed |

### 2.3 Tablet and desktop

- 600-999 px (tablet): same tab bar, content column 640 px centred, review shell as on phone with larger type clamps,
  side tiles (mascot, calendar) hidden and reachable from the More sheet ("Card history").
- Landscape phone (`max-height: 500px` and landscape): the tab bar becomes a 56 px left rail; review uses the two-column
  layout of 3.8.
- >= 1000 px (desktop, iPad landscape): docked 240 px side menu as today (`css:8155-8169`, Cmd+B folds it). Top of the
  menu: Learn, Words, Add, Progress, Me (the same five); below a divider "More": Import, Trash, Archive, API costs, and
  whatever of Knowledge/Books survives. Composer stays docked at the bottom (Cmd+K). >= 1100 px review keeps the
  three-panel layout. All shortcuts (`js/misc.js:1322-1736`, keymap `app.js:312-361`) are untouched.

## 3. Review screen

### 3.1 Zones

```
Z1 top bar     48 px   [x End]  deck path / mode (ellipsis)  [... More]      + safe-top
Z1b counts     28 px   5 new . 3 learning . 12 due      3 px progress bar
Z2 stage       flex 1, min 220 px, scrolls inside, overscroll-behavior: contain
Z3 dock        row A  44 px aux chips (Undo, Replay, mode chips)
               row B  60 px primary action (Show answer, or 4 ratings)     + 8/8/12 px padding + safe-bottom
```
Minimum dock height without safe area: 8 + 44 + 8 + 60 + 12 = 132 px. Stage minimum 220 px: if less (keyboard open,
landscape) the stage scrolls, the dock never leaves the screen. The shell height is `var(--app-h)` (section 8.3).

### 3.2 Wireframe 390 x 844 (iPhone 14, standalone; Safari with toolbars leaves about 664 px, stage shrinks)

Front, reading card:
```
+------------------------------------------+
| (safe-top 47 px)                         |
| [x]  Spanish Basics . Reading      [...] |  48
| 5 new . 3 learning . 12 due  ======----- |  28
+------------------------------------------+
|                                          |
|                                          |
|         Ella siempre llega tarde         |  sentence 24-32 px, centred,
|         al [trabajo].                    |  target word highlighted
|                                          |
|                                          |  stage ~555 px (844 standalone)
|                                          |
+------------------------------------------+
| [ Undo ]  [ Replay ]                     |  row A 44
| [          Show answer                 ] |  row B 60
| (safe-bottom 34 px)                      |
+------------------------------------------+
```
Back:
```
| [x]  Spanish Basics . Reading      [...] |
| 5 new . 3 learning . 12 due  ======----- |
+------------------------------------------+
|  Ella siempre llega tarde al trabajo.    |  same size as front: no jump
|  She is always late for work.            |  translation shown on back
|  +------------------------------------+  |
|  | trabajo                      B1    |  |  word card: headword, level,
|  | Arbeit . work . travail            |  |  definitions (de/en/fr as today)
|  +------------------------------------+  |
|  > Examples   > Notes   > Conjugation    |  accordions, 44 px rows
+------------------------------------------+
| [Undo: Good] [Replay] [Translation]      |  row A
| [ Again ][ Hard ][ Good ][ Easy ]        |  row B: 4 buttons, ~85 x 60 px
|   <1m      6m      3d      8d            |  interval 12 px under label
```

### 3.3 Wireframe 320 x 568 (iPhone SE class, standalone; in a browser the stage has about 250 px)

Front:
```
+--------------------------------+
| [x] Basics . Reading      [...]|  48
| 5 . 3 . 12        ====------   |  28 (labels shortened)
+--------------------------------+
|                                |
|     Ella siempre llega         |  stage 360 px (standalone)
|     tarde al [trabajo].        |  sentence 24 px
|                                |
+--------------------------------+
| [Undo] [Replay]                |  44
| [      Show answer           ] |  60
+--------------------------------+
```
Back: row A `[Undo] [Replay] [Pinyin] [Transl.]` = 44 + 44 + 60 + 72 + 3 x 8 gaps = 244 px, fits in 296 px;
row B four buttons each (296 - 3 x 8) / 4 = 68 px wide, 60 px high, 15 px bold label, 12 px interval.
Rules at this width: Undo shows only the icon + `aria-label="Undo last rating"`; counts lose the labels
("5 . 3 . 12" with `aria-label="5 new, 3 learning, 12 due"`); card side padding is 16 px, not 24 px.

### 3.4 Placement of the required elements

- Ratings: row B, order left to right Again, Hard, Good, Easy (as today, keys 1-4, `js/misc.js:1645-1648`). Each button
  60 px high, 8 px gap, label 16 px bold plus 12 px interval, never colour alone (label and position carry the meaning).
  New colours (white text, computed 4.5:1 or better): Again `#b91c1c` 6.5, Hard `#b45309` 5.0, Good `#15803d` 5.0,
  Easy `#0e7490` 5.4. The existing dark theme (dark text on light tones, `css:8113`) stays.
- Reveal: row B on the front, 60 px, full width, same top edge as the rating row. "Check answer" for creating cards.
- Audio: Replay chip in row A (44 x 44) on all sides; for listening cards the stage additionally shows a 120 px round
  replay target with the play count (replaces the cat, `js/review.js:1054-1060`). Speed pill moves into the More sheet and
  stays reachable by keys (rate-minus/plus). If `play()` is rejected the replay target pulses and shows "Tap to play"
  instead of failing silently.
- Undo: row A, left corner, always present, disabled when empty. It shows the last rating while enabled
  ("Undo: Good", icon only below 360 px). After Undo the card reappears on its back (as today, `js/review.js:4235-4247`).
- Progress: Z1b counts (same three colours as today, active state underlined as `.cnt-item-active`) plus a 3 px bar for
  cards done / (done + left). Tap opens the Session sheet (the existing graph). Removed from the top: RR badge, average
  time, per-category counts (into the Session sheet).
- Mode chips in row A on the back: Pinyin (Chinese only), Translation. Star, flag, "Ask AI" and "Why this tense?" move
  to the More sheet; their shortcuts (Shift+F, Shift+G, t, p) are unchanged.
- Nothing persistent covers the stage: no composer, no tab bar, no banners in flow.

### 3.5 More sheet (the "..." button, 52 px rows, in this order)

Replay speed - Note for next time (dot on the button when a note exists) - New sentence (the old refresh button, no
longer beside Show answer) - Star this sentence - Flag this sentence - Ask AI about this sentence - Edit card -
Suspend card - Bury until tomorrow - Mark as troublesome (leech) - Session summary - Scheduling details (FSRS inspector) -
Deck settings - Delete card (red, last, separated). "Delete card" opens a confirm sheet: title "Delete this card?", text
"This word's other cards stay.", buttons "Delete card" (red) and "Keep" (default focus). The keyboard shortcuts
(Option+Shift+D, the rebindable delete keys) keep deleting at once, as today (`js/misc.js:1512-1518, 1689-1691`).
Suspend and bury are reversible and show an undo snackbar instead of a dialog.

### 3.6 Double-tap and accidental-tap protection (exact rules)

Track the last input type with a capture-phase `pointerdown` listener (`_lastPointerType`). Keyboard activation and mouse
are never delayed, so the fast keyboard user (key 1-4, Space, Enter) is not slowed.

1. After the answer is revealed by a touch or pen tap, rating buttons ignore touch/pen taps for 350 ms (they fade from
   .6 to 1 opacity over that time, so the guard is visible, not silent). Reveal by key or mouse: no delay.
2. After a new card is rendered (also after Undo), Show answer ignores touch/pen taps for 400 ms. This stops the second
   half of a double-tap on "Good" from flipping the next card, which would defeat recall.
3. A rating in flight sets `_rateInFlight`; further `rate()` calls (any input) return at once. Rating buttons stay
   disabled until the next card's back is shown (today's behaviour, `js/review.js:1510, 4150`).
4. Undo: one tap, button disabled until the response arrives, no confirmation (it is the safety net).
5. `touch-action: manipulation` on all buttons (no double-tap zoom, no 300 ms delay).
6. Buttons that are 44 px apart or closer to a primary action do not exist: Show answer / ratings have 12 px of free
   space above (row A is separated by 8 px and contains only non-destructive items).
7. Failure of a rating is shown inline in the dock (3.9 and 7.3), not as a transient banner.

### 3.7 Long content

The stage is the only scroller. The inner wrapper uses `margin-block: auto` so short content is centred and long content
starts at the top. Fade mask (24 px) at the stage bottom when more content exists. Back side first view: sentence,
translation, word card; examples, notes, analysis, conjugation, inflection are accordions (reuse
`SECTION_DEFAULTS` and the "peek" mode, `js/review.js:1527-1575`; default on phone: peek on, examples closed). Ratings stay
visible while the user scrolls the stage. A long German or French translation wraps (no `nowrap` inside the stage); a
sentence longer than 6 lines drops one type step (clamp minimum 22 px).

### 3.8 Landscape (phone, `max-height: 500px`)

```
+--------------------------------------------+---------------------+
| [x] Basics . Reading     5 . 3 . 12  [...] |  [Undo] [Replay]    |
|                                            |  [Again ] [ Hard ]  |
|        Ella siempre llega tarde            |  [ Good ] [ Easy ]  |
|        al trabajo.                         |  (Show answer here  |
|                                            |   on the front)     |
+--------------------------------------------+---------------------+
```
Left stage flexible, right dock column 240 px with left/right safe-area padding; top bar shrinks to 40 px and sits over the
stage column; ratings become a 2 x 2 grid of 52 px buttons. Tab bar is a left rail outside the review.

### 3.9 Review modes

| Mode | Front | Back | Notes |
|------|-------|------|-------|
| Reading | Sentence with highlighted target; row A: Undo, Replay | Sentence, translation, word card; row A adds Pinyin, Translation | Source clicks (knowledge links) removed with the feature |
| Listening | 120 px replay target, hint sentence with blanks, hint stepper `[-] Hint: New words only [+]` in row A (keys hint-minus/plus unchanged; the desktop slider stays >= 1100 px); auto-play on render | Same as reading back | Hint stages page stays in Advanced. Autoplay respects the device setting "Play audio automatically" (default on). |
| Creating, word bank | Translation prompt hidden behind chip "Show hint"; skeleton with blanks; tile buttons (min 48 x 48 px) plus a backspace tile and "Clear"; the number input is hidden on touch; no auto-focus of the keyboard | Your answer vs correct answer, match bar, row B ratings | Keyboard users keep typing digits (`html:294-298`) |
| Creating, text / sentence cards | Prompt, one large text field (`lang` of the target, `enterkeyhint="go"`, `autocapitalize="none"`, `autocorrect="off"`, `spellcheck="false"`); no auto-focus on touch; Enter = Check answer | Comparison block | With the keyboard open the shell shrinks to the visible area, the dock (Check answer) sits directly above the keyboard, row A is hidden until blur |
| Conjugation rating | n/a | Under the sentence in the stage: label "Conjugation" and a two-segment control "x Wrong / v Right" (each 48 px high), default Right as today (`js/review.js:4113-4118`); keys E / R unchanged; a rating tapped before a choice cannot happen because a default exists | Form cards derive the answer and hide the control (`js/review.js:4103-4107`) |
| Note for next time | In More sheet | Sent with the rating as today (`js/review.js:4162-4163`) | Textarea 16 px |
| Done | n/a | n/a | Learn shows "All done" (5.4) and the Session sheet; the 1m/10m pending hint (`app.js:1095-1114`) becomes "Next card in 8 minutes" |

## 4. Adding a word (Add tab)

### 4.1 Flow

1. Open Add (tab, key A, Cmd+A on desktop). The input is focused only if the user came from a tap on Add with no card
   shown; no auto-focus when returning to the tab (avoids a keyboard after every tab switch).
2. Language chips (44 px) appear only when more than one language is active. Default = language last used (stored per
   account), not the old tab state.
3. One large field (20 px). Paste button (44 px, `navigator.clipboard.readText()`, falls back to the OS paste). Pasted text
   with line breaks or `, ; ` is split into several words and shown as removable chips ("3 words").
4. Target: one chip "Add to: My words" (default = last used deck; first run creates "My words"). Tap opens a deck sheet
   with recent decks on top and "+ New deck".
5. Primary button "Add" (56 px) in the dock above the keyboard; Enter does the same. The field clears and keeps focus so
   the next word can be typed while the first is generated (as today).
6. Each submitted word becomes a list item with state: "Generating... you can keep adding" then a preview card
   (headword, pinyin or IPA, first definition, one example), buttons "Edit" and "Remove". "Remove" is available for
   10 s inline and later in Words. Errors: "Couldn't add this word. Try again." with a Retry button.
7. Preview correction: "Edit" opens a sheet with the existing edit fields (word, pinyin, definition, part of speech,
   notes), all 16 px.
8. A word that already exists opens a plain-language sheet instead of today's 7-column table (`shared.js:51-168`):
   "You already have trabajo in Spanish Basics. Next review in 3 days." buttons "Keep it" and "Move it here" (warning line
   "Moving resets its progress." only when progress would be lost).
9. Look-up mode: while typing, the vocabulary is searched live (as the composer does). Rows: matches, "Look up meaning" (AI
   dictionary result in a sheet), "Add". The dictionary model chooser moves to Advanced settings.

Keyboard attributes per language: zh `lang="zh-Hans" inputmode="text" autocapitalize="none" autocorrect="off"
spellcheck="false" enterkeyhint="go"`; es `lang="es" autocapitalize="none" autocorrect="off" spellcheck="false"
enterkeyhint="go"`; fr the same with `lang="fr"`. Update the `lang` attribute when the language chip changes (the keyboard
and IME pick it up on next focus). Placeholder texts: zh "New word, e.g. 努力", es "New word, e.g. trabajo", fr "New word, e.g. travail".

Existing clipboard workflow: `/add?word=...&lang=...&day=...` (`add.html:196-220`) keeps working (iOS Shortcuts) and is
re-skinned with the same components; it must not auto-submit twice after a reload (history is already replaced there).
Where new words go (active vs the star list, `js/review.js:3100-3101`, `add.html:82`) is Q2.

### 4.2 Keyboard-safe layout

Add screen is a flex column of height `var(--app-h)`: header (title), scroll area (chips, field, list), dock (Add button).
`--app-h` follows `visualViewport` while a field is focused (8.3). The tab bar is hidden while `kb-open`. No element uses
`position: fixed` against the layout viewport for essential actions.

## 5. First use

### 5.1 Journey and texts

Invitation link `/invite/<token>` (owned by T31/T62; texts below are the contract for the screens):

| Step | Screen | Texts |
|------|--------|-------|
| 1 | Invitation | Title "Join BiangBiangMian". Body "{Name} invited you. Learn Chinese, Spanish or French with a few minutes a day." Button "Create my account". Invalid token: title "This invitation can't be used", body "It may have expired or already been used. Ask {Name} for a new link." |
| 2 | Account | Fields (16 px, 52 px high): Name (`autocomplete="name"`), Username (`autocomplete="username" autocapitalize="none"`), Password (`autocomplete="new-password"`, "Show" toggle 44 px, hint "At least 10 characters"). Optional e-mail "For password recovery". Button "Continue". Errors inline under the field: "That username is taken." |
| 3 | Onboarding 1/3 | "What do you want to learn?" Cards: Chinese, Spanish, French (multi-select, at least one). Button "Next" disabled until chosen. |
| 4 | Onboarding 2/3 | "How much time do you have each day?" Options: "A little - 5 new words a day", "Regular - 10 new words a day" (default), "A lot - 20 new words a day". Note "You can change this later in Me." |
| 5 | Onboarding 3/3 | "Pick your first words". Buttons: "Use the starter words" (only if starter lists exist, Q3) and "I'll add my own". Own: the Add field inline with the hint "Type a word you want to learn." |
| 6 | Learn, first session | Coach card "Your first session: 5 cards, about 2 minutes." Button "Start". |

Rules: one decision per screen, primary button in the bottom 140 px, dots "1 of 3", "Back" text button at the left
bottom (44 px), "Skip" not offered for steps 3-4 (needed to build content). Screens use `min-height: 100svh` and do not
scroll at 320 x 568 (computed content about 380 px).

First-session coach marks (each shown once, dismissed by tapping anywhere or acting; `role="status"`, above the dock, never
over the card text):
1. Front: "Try to remember it. Then tap Show answer."
2. Back: "How well did you know it? Again = not at all, Good = I knew it."
3. After the first rating: "Tapped the wrong one? Undo is right here."

### 5.2 Empty and edge states (exact texts)

| Where | Title | Body | Button(s) |
|-------|-------|------|-----------|
| Learn, no words | "Nothing to study yet" | "Add a few words and they will show up here." | "Add words" |
| Learn, words but none due today | "You're all caught up" | "Next cards: tomorrow. 0 reviewed today." | "Add words", "See progress" |
| Learn, finished a session | "Done for today" | "{n} cards reviewed in {m} min." | "Add words", "See progress" |
| Learn, cards waiting in learning steps | "Next card in {m} min" | "Cards you marked Again come back soon." | "Wait here", "Close" |
| Words, empty | "No words yet" | "Words you add live here, grouped in decks." | "Add words" |
| Words, search without hit | "No match for \"{q}\"" | "" | "Look up \"{q}\"" |
| Progress, empty | "Nothing to show yet" | "Your progress appears after your first session." | "Start studying" |
| Offline | "You're offline" | "Studying needs a connection. Your last changes are kept." | "Try again" |
| Rating could not be saved | "Couldn't save your answer" | "Check your connection." | "Try again", "Leave session" |
| Session expired | "Please sign in again" | "Your answers are kept." | "Sign in" |
| Limit reached (T43) | "Daily limit reached" | "Adding words with AI is paused until tomorrow. You can still study." | "OK" |

## 6. Settings

### 6.1 Beginner page (Me > Settings, first screen, 7 items, each row 56 px)

| Row | Control | Scope chip |
|-----|---------|------------|
| New cards per day (per language) | stepper `[-] 10 [+]`, 44 px | My account |
| Languages | switches | My account |
| Play audio automatically | switch | This device |
| Voice speed (per language) | segmented 0.75 / 1 / 1.25 + "Custom" | This device |
| Theme | System / Light / Dark | This device |
| Text size | Default / Large / Extra large | This device |
| Show advanced settings | switch | This device |

### 6.2 Advanced (hidden until enabled, plain-language names)

Existing pages (`js/settings.js:942-1089`) map as: Review (daily card target, card priority per word, day boundary, "Again
-> new sentence") -> "Daily plan, Same-word cards, New day starts at, After Again", chip "My account (language)"; Cards (hint
stages, section defaults) -> "Listening hints, Card sections", chip "This device (per language)"; Voices -> "Voices", "My
account"; Spanish / French verb panels -> "Verb practice", "My account (language)"; Stories & AI -> account-level options,
GPT backend and prompt editing admin only; Appearance home-page toggles (podcast suggestions) -> removed, the rest folded into
Learn options; Shortcuts -> "Keyboard shortcuts", hidden on touch devices, chip "This device"; Server logs -> Me > Admin only.

### 6.3 Scope wording and confirmation

- Every row and panel header carries a chip: "This device" (grey), "My account" (blue), "This deck" (green), "All decks
  using preset \"Default\" (7)" (amber). Hint lines start with the scope: "Applies to all 7 decks that use this preset."
- Deck settings page (replaces the options modal) shows a banner on top: "Preset \"Default\" - used by 7 decks. Changes here
  affect all 7." with two buttons: "Edit the preset" and "Give this deck its own preset" (creates a copy).
- Before saving a change to a shared preset: sheet "Change 7 decks?" - "These decks use \"Default\": Spanish Basics, Travel,
  ... Changing it affects all of them." Buttons "Change all 7" (primary), "Only Spanish Basics" (copies the preset), "Cancel".
- Fields that differ from the inherited value show "Changed" and a link "Reset to preset default". Beginner part of
  deck settings: new per day, reviews per day, the three card types on/off. Everything else sits under "Advanced
  scheduling" (collapsed): steps, intervals, FSRS switch and retention, lapses, burying, order, queue mix.
- Jargon rewrites in beginner text: "leech" -> "troublesome word", "learning steps" -> "retry timing", "preset" is kept
  but explained once ("A preset is a set of study settings shared by decks.").
- Copy rule: "Saved on this phone only" never appears; use the chip.

## 7. Resilience

### 7.1 Storage separation (coordinate with T42)

- Account scope `bbm:u<accountId>:<name>`: active language, keymap, hint stages, word-bank tile count, always-translation,
  last add language and deck, drafts, outbox, session pointer. Device scope `bbm:dev:<name>`: theme, text size, auto-play
  audio, composer/side-menu state, advanced switch. The account id comes from `GET /api/me`. A single helper
  `store(scope, key)` is the only code allowed to touch `localStorage` (a test greps for violations).
- Sign out: ask "Unsaved text will be removed from this phone" and delete `bbm:u<id>:draft:*` and the outbox. Session
  expiry keeps them.

### 7.2 What is preserved and where

| State | Key | Written | Restored |
|-------|-----|---------|----------|
| Add field text and unsent queue | `bbm:u<id>:draft:add` | `input` (debounced 300 ms), `visibilitychange` hidden, `pagehide` | opening Add |
| Typed answer (creating) | `bbm:u<id>:draft:ans:<cardId>` | same | when the same card is shown again |
| Word-bank chosen tiles | same key, JSON | same | same |
| Note for next time | `bbm:u<id>:draft:note:<cardId>` | same | same |
| Open session pointer | `bbm:u<id>:session` `{deckId, category, mode, lang, updatedAt}` | each card load | Learn shows "Continue your session (12 left)" for 12 h |
| Unsent ratings (outbox) | `bbm:u<id>:outbox` list of `{opId, cardId, rating, durationMs, convOk, nextNote, queuedAt}` | before every rating request | on load, `online`, `visibilitychange` visible |
| Scroll position per tab | memory only | - | tab switch |
Drafts expire after 24 h and when the card is rated.

### 7.3 Behaviour on interruptions

- Backgrounded or screen locked: nothing to do while hidden (the 40 s timer cap already ignores idle time, `js/review.js:4153-4154`).
  On return after more than 30 s, refresh counts and the current card, and re-run the outbox. If the card was already
  rated elsewhere, show "This card was already answered on another device" and load the next card.
- Request failure: every `api()` call gets an `AbortController` (reads 15 s, writes 20 s; AI jobs are polled, not held).
  A rating retries with the same operation id (T21) after 1 s and 3 s. After the third failure the dock row B turns into
  "Couldn't save your answer. [Try again]" and a text button "Leave session" (the answer stays in the outbox). Auto-retry on
  the `online` event and on return to foreground. Review without a connection is not supported (the server returns the next
  card); offline sync (T51) is owner-only.
- Session expired (401): write drafts and the outbox first, then go to `/login?next=<path>`; after sign-in return to
  the same tab and show "Welcome back". `shared.js:14-17` currently loses the return path.
- Errors replace the top banner by a snackbar above the dock or the tab bar (`role="alert"` for errors, `role="status"`
  for success), errors stay until dismissed, success 4 s. The fixed-position variant exists for the full-screen player
  (`css:422-430`); generalise it.
- Audio: if autoplay is blocked, show "Tap to play" on the replay target; never fail silently.
- Wake lock: not used (battery). PWA: add `apple-mobile-web-app-capable`, title and status-bar meta to `index.html` and
  `orientation: any` plus real `theme_color`/`background_color` to the manifest (currently `#141b24` vs meta `#f1f5f9`,
  `manifest.webmanifest:8-9`, `html:11`). No service worker in this release (offline shell is out of scope).

## 8. Technical foundation (plain CSS and JS)

### 8.1 Files

New: `static/mobile.css` (tokens, tab bar, sheets, review shell, onboarding; loaded after `style.css`), `static/js/shell.js`
(tab router, sheet manager, keyboard/`--app-h` handling, store helper, snackbar), `static/js/resilience.js` (drafts, outbox,
retry). Legacy `max-width` rules stay until each screen is migrated; new components are written mobile-first (no media
query for the phone case).

### 8.2 Tokens (derived from `css:20-77`, additions marked +)

```
Spacing   --sp-1 4, --sp-2 8, --sp-3 12, --sp-4 16, --sp-5 24, --sp-6 32          (existing)
Targets   --tap-min 44 (existing), +--tap-lg 56, +--tap-action 60, +--tap-gap 8
Type      --fs-xs 12 (floor, no smaller), --fs-sm 13, --fs-md 15, --fs-base 16, --fs-lg 17, --fs-xl 20, --fs-2xl 24, --fs-3xl 32 (existing)
         +--fs-card-sentence clamp(1.5rem, 6.8vw, 2rem)   (24-32 px), +--fs-card-word clamp(2.25rem, 11vw, 3rem)
         +--fs-pinyin clamp(1rem, 4.4vw, 1.1875rem), line-height zh 1.6, ui 1.4
Radius    --r-sm 6, --r-md 10, --r-lg 16, --r-pill 999 (existing)
Colour    existing --bg --card --border --text --primary; +--muted #586579 (5.4:1 on --bg, was #64748b)
         +--rate-again #b91c1c, +--rate-hard #b45309, +--rate-good #15803d, +--rate-easy #0e7490, +--on-rate #fff
         dark theme: keep --again/--hard/--good/--easy pastel with dark text (css:8059-8062, 8113)
         +--scrim rgba(15,23,42,.45)
Layout    +--topbar-h 48, +--nav-h 56, +--nav-total calc(var(--nav-h) + var(--safe-bottom)),
         +--safe-top/right/bottom/left: env(safe-area-inset-*, 0px), +--app-h, +--kb: 0px
z-index   existing --z-dropdown 100, --z-sticky 200, --z-overlay 1000, --z-modal 1100, --z-toast 2000
Motion    +--dur-fast 120ms, +--dur-sheet 200ms
```
Chinese font: `--font-zh: "PingFang SC","Hiragino Sans GB","Noto Sans SC","Noto Sans CJK SC","Source Han Sans SC","Microsoft YaHei","WenQuanYi Micro Hei",sans-serif;`
applied with `:lang(zh)`. `lang` is set per card on the review container (`zh-Hans`, `es`, `fr`) in `showFront()`, and on
Browse/word-detail containers by entry language, so no template needs touching one by one. No web fonts (speed).

### 8.3 Breakpoints and viewport units

- Base (no query) = phone portrait 320-599. `min-width: 600px` = tablet (column max 640 px, two-column deck lists).
  `min-width: 1000px` = desktop shell (side menu, existing). `min-width: 1100px` = three-panel review (existing).
  `(max-height: 500px) and (orientation: landscape)` = landscape phone.
- Input capability, not width, drives hover and size rules: `(hover: hover) and (pointer: fine)` for hover effects,
  `(pointer: coarse)` for 44/48/60 px sizing.
- Viewport meta: `width=device-width, initial-scale=1, viewport-fit=cover` (no maximum-scale, no user-scalable). `html`
  gets `touch-action: manipulation`; `nozoom.js` is deleted from all pages.
- Heights: shells use `height: 100vh; height: 100dvh; height: var(--app-h)`. `--app-h` defaults to `100dvh`; `shell.js`
  sets it to `visualViewport.height` only while a text field is focused (iOS does not shrink the layout viewport for the
  keyboard) and calls `window.scrollTo(0, 0)` on `visualViewport` resize to undo iOS panning. Stable layouts that must not
  jump when the toolbar collapses (onboarding, login) use `100svh`. Replace the `vh` max-heights listed in 1.5 by
  `calc(var(--app-h) - 24px)`.
- Safe areas: tab bar `padding-bottom: var(--safe-bottom)`, top bar `padding-top: var(--safe-top)`, sheets
  `padding-bottom: calc(var(--sp-4) + var(--safe-bottom))`, landscape uses left/right insets.

### 8.4 Bottom tab bar component

`<nav class="tabbar" aria-label="Main">` with five `<a role="link" href="#/learn">` items (real links so Open in new tab and
SR work); icon 24 px inline SVG plus 12 px label; item `min-width: 64px; min-height: 56px`; active state `aria-current="page"`,
filled icon, 3 px top indicator and primary colour (not colour alone). Fixed bottom, `z-index: var(--z-sticky)`, solid
background (no `backdrop-filter` on phones, performance). `body.tabbar-on { padding-bottom: var(--nav-total) }`. Hidden when
`body.kb-open`, `body.review-open`, `body.onboarding`. Rail variant in landscape; replaced by the side menu >= 1000 px.

### 8.5 Bottom sheet component

`<div class="sheet-scrim"><section class="sheet" role="dialog" aria-modal="true" aria-labelledby="...">`. Max height
`calc(var(--app-h) - 24px)`, header with title and a 44 px "Close" button, body scrolls (`overscroll-behavior: contain`),
sticky footer for actions. Opens by pushing a `history` state, so Android back and iOS back close it. Closes by Close
button, scrim tap, Esc. No swipe-down gesture is required. Focus: move to the title on open, trap Tab, restore to the opener on
close, set `inert` on `main` and the tab bar (fallback `aria-hidden`). Motion: translateY 200 ms; reduced motion = no transform.
Existing centred modals become sheets below 600 px through a class (`.sheet-on-phone`) that overrides `position`, `width`,
`transform`, `max-height`, radius; desktop appearance is unchanged. Inputs inside sheets are >= 16 px.

### 8.6 Focus, motion, text size

- Keep the global ring (`css:81`). After each tab change move focus to the screen heading (`tabindex="-1"`) and announce it
  in a polite live region. On a new card move focus to the stage container, not to a button.
- Global `@media (prefers-reduced-motion: reduce)` rule: animation and transition durations 0.01 ms, no infinite animations
  (today only three scoped rules: `css:5229, 6947`; spinner `css:289` and `badge-pulse` `css:2429` are not covered). Card
  transition is a 120 ms opacity fade only; no slide, no parallax, no confetti on touch (`css:5407-5421`).
- Text size setting maps to root font size 100 / 112.5 / 125 %. New components use `rem`; screens converted in S8 use `rem`
  for body text, so browser text scaling works there; legacy `px` screens do not scale until converted (stated limit).

## 9. Implementation slices

Mapping to the plan: S1+S2 = T60, S3+S4 = T61, S7 = T62, S5+S6+S8 = T63, S9 = T64. Desktop risk is judged for the owner's
workflow (>= 1000 px, shortcuts).

| Slice | Content | Files | Depends on | Desktop risk | Acceptance (testable) |
|-------|---------|-------|------------|--------------|------------------------|
| S1 Foundations | Viewport meta, delete `nozoom.js`, `touch-action: manipulation`, `viewport-fit=cover`, tokens, reduced-motion, rating colours, `--muted`, `lang` per card, Chinese font stack, 16 px inputs, theme respected on login/add/dict, `vh` -> `--app-h` | `index.html`, `login.html`, `add.html`, `dict.html`, `quick.html`, `save.html`, `nozoom.js` (delete), `mobile.css`, `style.css`, `theme.js`, `manifest.webmanifest` | T07 | Low | A node/pytest source test fails if any page has `user-scalable=no`; a test computes contrast of the four rating pairs >= 4.5; no text smaller than 12 px in `mobile.css`; no horizontal scroll at 320-430 px on home, Words, settings (simulated) |
| S2 Shell and navigation | Tab bar, tab router with history, sheet component, snackbar, `--app-h` handling, remove edge swipes and (below 1000 px) the composer, side menu keeps the five entries on top | `index.html`, `js/shell.js`, `js/home.js` (`_SIDE_MENU_ITEMS`, swipe code), `js/misc.js` (navPush), `js/review.js` (composer layout), `mobile.css` | S1, T07 | Medium (side menu and Cmd+K/B/A must still work) | Five tabs reachable with one tap each; Back from a sub-screen returns to the tab; no `touchstart` edge-swipe listener remains (grep); at >= 1000 px side menu, Cmd+K, Cmd+B, Cmd+A tests pass; tab bar hidden when keyboard open (simulated via `visualViewport` stub) |
| S3 Review shell | Top bar, counts + progress bar, stage, dock (row A, row B), More sheet, landscape layout, tablet hiding of side tiles, modes of 3.9 | `index.html` (`#view-review`), `css`, `js/review.js` (`showFront`, `revealAnswer`, `loadCard`), `js/story-setup.js` (`reviewCardAction`, rate picker), `mobile.css` | S1, S2 | High (three-panel layout, rating row for desktop) | At 320x568 and 390x844 Show answer and rating row have the same `getBoundingClientRect().top` (+/- 1 px) on all four modes; the dock stays visible with a 600-character back; >= 1100 px layout identical to today in a screenshot diff; shortcuts test suite (`tests/*.test.cjs`) green; delete via menu needs the confirm sheet, via shortcut does not |
| S4 Protection and resilience | Arm delays, `_rateInFlight`, `AbortController` in `api()`, retry with operation id, outbox, drafts, store helper, session pointer, 401 return path | `shared.js`, `js/review.js` (`rate`, `undoReview`), `js/resilience.js`, `js/boot.js`, `main.py`/auth route for `next=` (owner T31) | S3, T21, T22, T42 | Low-medium (`api()` is used everywhere) | Unit tests with fake timers: touch tap 349 ms after reveal ignored, 351 ms accepted; keyboard `3` at 10 ms accepted; second `rate()` while in flight ignored; stalled fetch aborts at 20 s and shows the retry row; outbox survives reload; keys of account A not readable under account B (T42 scenario J) |
| S5 Learn and session start | Learn tab, Study now (no setup modal), simplified deck rows with one Start button and a deck sheet for category/speed/settings, empty and done states, resume card, coach marks | `index.html`, `js/home.js`, `js/review.js` (`startReview`), `js/tools.js` (`_startAllDeckCategory`), `mobile.css` | S2, S3, Q1 | Medium (deck tree on desktop keeps pills) | From a fresh app start, Study now -> first card in <= 2 taps and no modal on a deck without a story today; deck row targets >= 44 px at `pointer: coarse`; all empty-state texts of 5.2 present (string test) |
| S6 Add flow | Add tab, language and deck chips, paste split, preview and edit sheet, existing-word sheet, drafts, `/add` re-skin | `index.html`, `js/review.js` (add-word code), `shared.js` (`confirmExistingWord`, `addWordViaAi`), `add.html`, `mobile.css` | S2, S4, Q2 | Low (modal stays for Cmd+A) | Typing a word then backgrounding and reloading restores the text; Add button stays visible with keyboard open (simulated viewport 390x350); pasted "a, b, c" shows 3 chips; the existing-word sheet has no table |
| S7 Login, invitation, onboarding | Invitation, account, three onboarding steps, first-session coach marks, error texts | `login.html`, new `invite.html`/`onboarding` module, `mobile.css`, auth routes (T31) | S1, T31 | None | Scenario A on a phone viewport: 7 screens, no scroll at 320x568, autofill attributes present, all texts of 5.1 present |
| S8 Words, Progress, Me, deck settings | Words list with 48 px rows and selection bar, Progress, beginner/advanced settings with scope chips, deck settings page, preset-change confirmation, accessibility pass (roles, labels, `rem` text) | `index.html`, `js/browse.js`, `js/stats.js`, `js/settings.js`, `mobile.css` | S2, T44 | Medium (settings and browse are used by the owner) | Beginner page lists exactly 7 rows; every setting row has a scope chip (test over `renderSettings` output); changing a preset used by 2+ decks shows the confirm sheet before the request; every icon-only button has an accessible name (static scan); dialogs have `role="dialog"` |
| S9 Verification | Section 10 checklist, independent mobile review, usability test | docs only, test fixtures | S3-S8 | None | All simulated checks pass at the seven widths; real-device list executed or marked "not done" |

## 10. Verification

Only fictional data. Browser rule from the owner's global instructions: use the built-in Codex browser (`@Browser`) with a
dedicated tab, never start Chrome for Testing or headless shells from a terminal, never touch the owner's daily browser. If
interactive rendering is unavailable, run the automated checks and record every unverified item as "not verified".

### 10.1 Checklist by width (simulated viewport)

Run each row at 320, 360, 375, 390, 430 (portrait), 768 and 1024 (tablet, portrait and landscape), 1440 (desktop). Test data:
Spanish "trabajo", French "travail", Chinese "努力" plus one 40-character sentence, one German translation of 150 characters,
a deck with 2,000 words, one card with 600 characters of notes.

Checks marked P run at 320, 360, 375, 390, 430 (portrait) and tablet; D = desktop only; A = all widths.
- A: no horizontal scroll or clipping on invitation, login, onboarding, Learn, Words, Add, Progress, Me, review front and back.
- P: tab bar shows five labels, 56 px high. Review dock fully visible; Show answer and the rating row share the same top
  edge; four rating buttons equal width. A 600-character back scrolls inside the stage only, ratings stay. A 3-line
  sentence needs no scroll on the front.
- P: keyboard open (resize viewport height to 350 px): Add button and Check answer visible above it.
- Landscape phone: 568x320, 640x360, 667x375, 844x390, 932x430: two-column review, nothing under the notch area.
- A: text at 200% (browser zoom or Large text setting) without overlap in review, Add, settings; dark theme contrast of
  ratings, chips, sheets; reduced motion (no card slide, no pulsing badge).
- D (1440 and 1024 landscape): three-panel review >= 1100 px; shortcuts 1-4, Space, Z, P, T, B, A, Cmd+K, Cmd+B, Cmd+A,
  Cmd+S; focus order and visible ring through side menu, sheets, review.

Journeys at 390 and 320: invitation acceptance (valid, expired, used), registration errors, onboarding three steps, empty
account, create deck, add a word (generating, done, existing word, error), study 5 cards in each mode, reveal, rate, Undo
(multiple times), end of session, Progress, Settings change with scope confirmation, sign out, session expiry mid-review,
request failure (block network in the browser tools), reload mid-session (resume card).

### 10.2 Simulated versus real device

Simulated (desktop browser, device emulation): layout, overflow, clipping, wrapping, dark mode, reduced motion, touch
event timing with synthetic pointer events, `visualViewport` stubbing, text zoom, offline toggling.
Real device only (must be listed as "not verified" until done): iOS Safari and home-screen PWA (safe areas, toolbar
collapse, real keyboard overlap in add and creating cards, scroll lock behind sheets, audio autoplay policy, focus-zoom, swipe-back
vs the history stack, 8.3 `--app-h` behaviour); Android Chrome and installed PWA (gesture back and sheets, Chinese glyph variants
with `lang="zh-Hans"`, keyboard `enterkeyhint` and IME for Chinese, `dvh`); low-end phone (scroll smoothness, card-to-card time
without `backdrop-filter`); real thumb reach one-handed on a 6.1 inch and a 6.7 inch phone; screen reader pass (VoiceOver,
TalkBack) on the review screen.

### 10.3 Ten-minute usability script (one family member, own phone, new invitation, observer silent)

Setup: fictional starter content, screen recording off, think aloud. Ask the person to hold the phone in one hand.

| Min | Task | Observe | Success |
|-----|------|---------|---------|
| 0-1 | "You received this link from a friend. Open it and get started." | Understands the invitation; finds the button | Reaches the account form unaided |
| 1-3 | "Create your account and tell the app what you want to learn." | Password field, autofill, onboarding choices | Finishes three steps without help, no error dead end |
| 3-4 | "Add two words you would like to learn." | Add field, deck chip, generating wait | Both words appear in the list |
| 4-7 | "Study for two minutes." | Finds Study now; recognises Show answer; understands the four ratings; does a double tap by accident? | Rates 8 or more cards; no accidental flip; can say what Again/Good mean |
| 7-8 | "You tapped the wrong rating. Fix it." | Finds Undo | Undo used within 5 s |
| 8-9 | "Put the phone in your pocket, take it out again." (lock the screen 30 s) | Resumes where they were | Session continues, no sign-in, no lost rating |
| 9-10 | "Show me how many days you studied. Change how many new words you get per day." | Progress, Settings, scope wording | Finds both; says the setting applies to their account |
Questions at the end: "What was confusing?", "What would you not touch because you were afraid to break it?", "Would you use
this on the bus tomorrow?". Record time per task, taps, errors, and one quote each. Do not claim that a beginner understands
the interface from automated tests alone (PROJECT.md section 18).

## 11. Open questions for the product owner

- Q1. Default session: should "Study now" use existing sentences and generate new ones in the background (assumed), or
  always generate a story first? Story setup (model, topic, grammar focus) would become advanced-only. It changes cost per
  user (T43).
- Q2. Where do newly added words go? Today they are parked suspended in the star list until promoted in Browse
  (`js/review.js:3100-3101`, decision #715). For family members this reads as "my words never show up". Assumed: active in the
  chosen deck by default, with a switch "Save for later" for the owner.
- Q3. Are there ready-made starter lists per language (for example the 100 most frequent words from the frequency lists)?
  Without them, onboarding step 5 depends on AI generation (about 30 s per word, a cost per new user).
- Q4. Interface language for family and friends: English (assumed, as the repository says) or German? Strings are drafted in
  English and must be extractable.
- Q5. Pinch zoom is re-enabled and `nozoom.js` removed. Was there a concrete problem (accidental zoom while tapping)? The
  replacement (`touch-action: manipulation`) should cover it; confirm before S1 ships.
- Q6. The owner's floating search composer stays on desktop only (>= 1000 px). Assumed acceptable on iPad portrait to lose it.
- Q7. Auto-play audio on reveal and on listening cards stays default on, with a device switch. Confirm the default for
  users on public transport (alternatively default off with a one-time prompt).

Assumptions: modern browsers (iOS 16.4+, Android Chrome 110+, `dvh`, `inert`, `:has`, `color-mix` are available, which the
code already uses); the PWA is optional; categories reading / listening / creating remain; the server returns the next card
with the rating response and accepts an operation id (T21); `GET /api/me` returns an account id (T31).
