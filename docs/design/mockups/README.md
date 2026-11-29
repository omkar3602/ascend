# Ascend mockups

Static HTML exported from the "Ascend: App Screens" canvas. Open any file in a browser; the links between screens work.
They are **visual references, not code to copy**: rebuild them with the app's own Jinja templates, shared `base.html` and CSS, using `../tokens.md`.

Sample data (Versana, Hugging Face, David Kamp…) comes from the NYC Startup Leads lists. `[brackets]` mark values the app fills in.

| Screen | Files | Built in |
|---|---|---|
| Shell: sidebar (laptop), bottom bar (phone), logo | every file; `logo.html` | Phase 1b |
| Today (suite home) | `phone-today-*`, `laptop-today-*` | Phase 1b |
| LeadPursuit · Discover | `phone-discover-*`, `laptop-discover-*` | Phase 5, yellow 1 (built); matched to the mockup in Phase 1c |
| DreamList · board | `phone-dreamlist-*`, `laptop-dreamlist-*` | Phase 5, red 1 and red 2 (built; the board has followed LeadPursuit's since Phase 7, #98) |
| TailorKit · Reachout tab | `phone-reachout-*`, `laptop-reachout-*` | Phase 5, red 3 (built) |
| AutoApply · runs | `phone-autoapply-*`, `laptop-autoapply-*` | Phase 1c restyle (done, no new features) |

`-light` = Original theme, `-dark` = Midnight. Phone files are 390 px wide, laptop files 1440 px.

Where a mockup and the plan disagree, the plan wins; ask Omkar.
