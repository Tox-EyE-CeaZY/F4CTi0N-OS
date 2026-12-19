# Remote API for apps and phones

## 1. Zero-effort: standard keys
Every remote/controller/phone is re-emitted on the uinput device **"F4CTi0N Remote"**:

| Action | Linux key | Action | Linux key |
|--------|-----------|--------|-----------|
| up/down/left/right | KEY_UP/DOWN/LEFT/RIGHT | select | KEY_ENTER |
| back | KEY_ESC (KEY_BACK also) | home | KEY_HOMEPAGE (shell grabs) |
| menu | KEY_COMPOSE (context menu) | play_pause | KEY_PLAYPAUSE |
| next/prev | KEY_NEXTSONG/PREVIOUSSONG | vol_up/down/mute | KEY_VOLUMEUP/DOWN/MUTE |
| search | KEY_SEARCH | keyboard | (opens OSK) |
| pointer mode | REL_X/REL_Y + BTN_LEFT | scroll | REL_WHEEL/REL_HWHEEL |

Apps that handle arrow keys + Enter + Esc work out of the box.

## 2. Manifest hint
`"input": ["pointer"]` in `faction.json` makes inputd switch the touchpad/stick to pointer mode while the app is focused.

## 3. WebSocket (local apps, web apps, phones)
`ws://127.0.0.1:7381/api` (local, no auth) — phones use `wss://<tv-ip>:7380/ws?token=…` (token from QR).

Client → TV (JSON per message):
```json
{"t":"action","a":"select"}
{"t":"text","s":"hello"}
{"t":"key","k":"BackSpace"}
{"t":"pointer","dx":12,"dy":-3}
{"t":"click","b":"left"}
{"t":"scroll","dx":0,"dy":-2}
{"t":"install","url":"https://github.com/alice/tubeviewer"}
{"t":"subscribe"}            // receive actions (local only)
{"t":"profiles"}             // list profiles (phones)
{"t":"switch_profile","user":"p2","pin":"..."}
```
TV → client:
```json
{"t":"hello","tv":"Living Room","osk":false}
{"t":"osk","open":true,"value":"","hint":"Search","mode":"text"}   // phone shows keyboard automatically
{"t":"profiles","active":"p1","profiles":[{"user":"p1","name":"Maven","avatar":"…","has_pin":true}]}
{"t":"action","a":"up","src":"remote:aa:bb"}         // after subscribe
```
Whenever the TV's on-screen keyboard opens (shell or browser), connected phones get `osk.open=true` and pop their native keyboard; typed text goes straight into the focused field.

## 4. D-Bus
See `docs/IPC.md` → `org.faction.Input`.
