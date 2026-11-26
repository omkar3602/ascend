# Ascend design tokens

Use these for Phase 1b (one mobile app) and any new screens (DreamList, Discover, Reachout).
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
- Laptop: left sidebar (logo + "Ascend"), same five items
- Check every page at 360 and 390 px wide with no sideways page scroll

## Logo
- `ascend-logo.svg`: the mark for light backgrounds
- `ascend-icon.svg`: the app icon (PWA manifest, favicon); export 192 and 512 px PNGs from it
