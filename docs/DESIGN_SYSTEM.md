# Design System — סטודיו במהירות האור (M18)

This spec governs `frontend/tailwind.config.ts`, `frontend/src/index.css` and every screen. If a screen needs something this file
does not allow, change this file first.

## 1. Diagnosis: why the M15 UI felt boxy, flat and "vibe-coded"

| Symptom | Cause in code |
|---|---|
| Everything looks like the same grey box | One surface colour (`ink-900`) for page, cards, inputs and panels; borders (`ink-700`) do all the separation work. |
| Flat, no depth | `boxShadow` forced to `none` for every utility; no top-edge highlight, so surfaces never read as lifted planes. |
| Harsh, "default bootstrap" geometry | Every radius forced to 4 px (`rounded-lg`, `rounded-xl`, `rounded-2xl` all = 4 px): media cards, buttons and pills share one corner. |
| Dead UI | No transitions, no hover lift, no press feedback; loading = the text "טוען...", which also shifts layout when data lands. |
| Pipeline-as-navigation | Five top tabs (`הגדרת פרק / עיבוד / סקירה`) expose internal stages as places, so users "navigate" into empty states. |
| Text-first media | Projects are text cards with button rows; Shorts are text rows. A video tool must lead with pictures. |

## 2. References (what we take, what we leave)

| Product | Take | Leave |
|---|---|---|
| DaVinci Resolve | Near-black canvas so footage carries the colour; panels separated by tone steps, not borders; monospaced timecode everywhere. | Dense toolbars, tiny 10 px labels. |
| CapCut Desktop | Media-first grid with real thumbnails and duration pills; one big primary action. | Neon gradients, sticker chrome. |
| Descript | Calm document-like editing column; inline-editable titles; edits near the media. | Light theme. |
| Frame.io | Player as the stage, a playlist/version list beside it, per-asset status badges. | Comment-centric chrome. |
| Linear | Layered dark surfaces (`#08090A` -> `#0F1011` -> `#151617`), 1 px top-edge hairline, 150 ms ease-out micro-motion, quiet typography with one accent. | Purple brand. |
| Raycast | Glow used sparingly on the single focused primary; crisp 6–10 px radii; keyboard-first focus rings. | Translucent blur (heavy on WebView2). |

## 3. Tokens

### Colour (dark only)
| Token | Value | Use |
|---|---|---|
| `canvas` (`ink-950`) | `#090B0E` | App background, player letterbox. |
| `surface-1` (`ink-900`) | `#11141B` | Panels, cards, top bar, sidebar. |
| `surface-2` (`ink-800`) | `#171C26` | Raised: hover rows, inputs, popovers, modal body. |
| `surface-3` (`ink-750`) | `#1E2430` | Pressed / selected rows, skeleton base. |
| `line` (`ink-700`) | `#262D3A` | Rare dividers and input borders only. |
| `hairline` | `rgba(255,255,255,0.07)` | 1 px **top inset** highlight on every raised surface. |
| `brand-400/500/600` | `#5B9BFF / #3F7FF0 / #2F6AD9` (electric blue) | Accent, active playback, focus, primary CTA. |
| `ok / warn / bad` | existing | Status only, never decoration. |

Text: `slate-100` primary, `slate-300` body, `slate-400` secondary, `slate-500` hints. Never pure white body text.

### Elevation (shadow + hairline, never border-only)
- `elev-1` panels: `inset 0 1px 0 hairline, 0 1px 2px rgba(0,0,0,.4)`.
- `elev-2` raised / hover cards: `inset 0 1px 0 rgba(255,255,255,.09), 0 8px 24px -12px rgba(0,0,0,.7)`.
- `elev-3` modal / splash card: `inset 0 1px 0 rgba(255,255,255,.1), 0 24px 64px -16px rgba(0,0,0,.8)`.
- `glow`: `0 0 0 1px rgba(brand,.45), 0 6px 20px -6px rgba(brand,.55)` — ONLY the screen's single primary CTA and the active playback item.

### Radii
`6px` controls (buttons, inputs, pills, chips) · `8px` panels / cards / modals · `10px` media cards and the player · `full` dots and the engine pill.

### Motion
- Default: `150ms cubic-bezier(0.2, 0, 0, 1)` on color, background, box-shadow, transform, opacity.
- Hover lift on cards: `translateY(-1px)` + `elev-2`. Press: `scale(.985)`.
- Enter: 180 ms fade + 4 px rise (`.anim-in`). Skeleton shimmer 1.4 s linear.
- `prefers-reduced-motion: reduce` disables transforms, shimmer and splash animation (opacity changes stay, instant).

### Typography
Heebo (UI), JetBrains Mono (ids, paths, timecodes). Sizes: 11 (meta), 12 (labels), 13 (body), 15 (card title), 18 (screen title), 22 (hero).
Weights 400/500/600 only. Timecodes, durations, metrics, byte sizes: `.mono` / `tabular-nums` always, wrapped in `<Bidi>`.

## 4. Layout rules
1. Shell: 44 px top bar (brand · `פרויקטים` · `הגדרות` · breadcrumb · engine pill) + content + 28 px status bar. No pipeline tabs: stages are reached through project actions.
2. Home: hero row with the single primary `+ פתיחת פרויקט חדש` at the inline-start (right in RTL); a responsive grid of media cards (16:9 thumbnail on top, 10 px radius, title, status badge, quick actions). A running project shows its live status on the card.
3. Review: two columns — stage (player + details + edits) and a 360 px playlist sidebar (full episode pinned, then Shorts). Selected row = brand inline-start bar + `surface-3`.
4. Loading: every async region renders `<Skeleton />` blocks shaped like the final content (same height), never bare text.
5. Spacing scale 4/8/12/16/24/32; page padding 24; card padding 16; gaps 12–16.
6. RTL: logical classes only (`ms-/me-/ps-/pe-/start-/end-/border-s`); media timelines and players are `dir="ltr"`.
7. Copy: Hebrew only in JSX; product terms "Shorts" appear only inside data or file names.
