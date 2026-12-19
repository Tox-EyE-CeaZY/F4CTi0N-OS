# Boot animation & handoff spec (shared by plymouth and the shell)

Reference canvas 1920x1080; scale everything by `screenHeight / 1080`, horizontally centered.
- Background: solid `#060810`.
- Emblem center: (960, 480). Wing sprites: `wing-a.png` (cyan), `wing-b.png` (violet), square 208 px, rotation about the sprite center.
- Spin (both plymouth and shell), t in seconds:
  - `angle_a = 300·t` degrees (clockwise)
  - `angle_b = angle_a + 180 + 40·sin(2π·t/1.4)` (the wings chase and part, like a three-dot menu morph)
- Plymouth fades the wings in over 0.5 s and never shows text.

## Handoff (shell)
1. `faction-session-tv` starts the compositor + shell while plymouth is still up. The shell's first frame = background + the two wings spinning per the formula (start its own t at 0).
2. As soon as the shell window is mapped it calls `plymouth quit --retain-splash` (via `faction-plymouth-handoff`), then crossfades over 150 ms from the retained frame. Same speed, same place, so the swap is not noticeable.
3. When Home (or the profile picker) data is ready, minimum 600 ms after mapping: **merge**. Over 700 ms (OutBack easing), both wings ease from their current angle to the rest pose shown in `preview-final.png` (wing A turned to the left side, wing B to the right side, each pulled 10 px toward the center), then `wordmark.png` fades and rises 12 px into place under the emblem (300 ms).
4. Hold 250 ms, then the emblem shrinks into the top-bar logo position while Home's glass panels slide up (400 ms). The picker variant: the emblem shrinks and the avatars fan out.
5. Lite tier: same sequence, no blur and no glow pass.
