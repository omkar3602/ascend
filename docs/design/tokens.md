# Ascend design tokens

Every page uses these (since Phase 1c); use them for any new screen too. In code: `core/static/shell.css`.
Mockups: "Ascend: App Screens" canvas on claude.ai (phone + laptop, light "Original" and dark "Midnight").

## Fonts
- Headings and wordmark: Space Grotesk 500/700
- Body: Inter 400/600

## Colors

| Token | Light (Original) | Dark (Midnight) |
|---|---|---|
| Page background | #F7F6F2 | #0F1217 |
| Card | #FFFFFF | #181C23 |
| Ink (main text, dark surfaces) | #14213D | #E8EAEE |
| Body text | #4A5568 | #A3ACBA |
| Border | #E3E0D8 | #2C323C |
| Button border | #CFCBC0 | #3A414D |
| Accent (links, primary buttons) | #2F6FED (hover #1E4FBF) | #5B8CFF / text #7AA2FF |
| Light accent fill | #EAF1FE | #1D2A44 |
| Warm (DreamList, warnings) | #B4480E, fill #FCEFE2 | #F08A4B, fill #3A2516 |

## App colors (match the four logo bars; use for each app's name and eyebrow label)

| App | Light | Dark |
|---|---|---|
| AutoApply | #14213D | #F2F4F7 |
| LeadPursuit | #2F6FED | #7AA2FF |
| DreamList | #B4480E | #F08A4B |
| TailorKit | #7C3AED | #A78BFA |

Sidebar and bottom-bar items stay neutral; only labels and headings use app colors.

## Layout
- Radius 14–16 px on cards, 10 px on buttons
- Touch targets at least 44 px
- Phone: bottom bar with Today, LeadPursuit, DreamList, TailorKit, AutoApply
- Laptop: left sidebar (logo + "Ascend"), same five items, with Settings at the bottom
- Check every page at 360 and 390 px wide with no sideways page scroll

## Logo
- `ascend-logo.svg`: the mark for light backgrounds
- `ascend-icon.svg`: the app icon (PWA manifest, favicon); export 192 and 512 px PNGs from it

## App logos (issue #55)
- Each app has a tile in its app colour with a white line glyph (`app_logo` in `core/templates/core/macros.html`): AutoApply a cursor clicking, LeadPursuit a person with an arrow, DreamList a rocket, TailorKit a page with a pen.
- AutoApply's glyph is the page colour, since its tile is navy in light and near-white in dark.
- In the sidebar (navy in both themes) the tiles always use the dark-theme app colours.
- Shown before each app's name in the sidebar, its navbar, DreamList's page heading and the phone's bottom bar (#60). Today keeps its house icon.
- In the bottom bar a logo is its glyph alone, with no tile, in the item's colour like Today's icon: grey, or the highlight blue for the current app (#63).
