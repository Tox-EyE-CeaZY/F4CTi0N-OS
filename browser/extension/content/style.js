/* TV overlay styles (liquid glass). Injected into a closed shadow root so pages can't break them,
 * and our styles never touch the page. */
(function (root) {
  root.LumenStyle = String.raw`
:host { all: initial; }
* { box-sizing: border-box; }
.layer { position: fixed; inset: 0; pointer-events: none; z-index: 2147483647;
  font-family: "Inter", "Noto Sans", "Cantarell", system-ui, sans-serif; color: #fff;
  font-size: clamp(15px, 1.55vw, 30px); -webkit-font-smoothing: antialiased; }
.glass { background: rgba(28, 30, 40, .55); backdrop-filter: blur(28px) saturate(1.5);
  border: 1px solid rgba(255,255,255,.16); border-radius: 1.2em;
  box-shadow: inset 0 1px 0 rgba(255,255,255,.28), 0 1.2em 3em rgba(0,0,0,.45); }
:host(.lite) .glass { backdrop-filter: none; background: rgba(24, 26, 34, .92); }
:host(.reduce-motion) * { transition: none !important; animation: none !important; }

/* focus ring that follows the focused page element */
.ring { position: fixed; border-radius: 12px; pointer-events: none; display: none;
  box-shadow: 0 0 0 3px rgba(255,255,255,.95), 0 0 0 7px rgba(90,160,255,.55), 0 0 28px 6px rgba(90,160,255,.45);
  transition: left .12s ease, top .12s ease, width .12s ease, height .12s ease; }
.ring.on { display: block; }

/* virtual cursor */
.cursor { position: fixed; width: 34px; height: 34px; margin: -17px 0 0 -17px; border-radius: 50%;
  display: none; pointer-events: none; background: rgba(255,255,255,.22);
  border: 2px solid rgba(255,255,255,.95); box-shadow: 0 0 18px rgba(90,160,255,.8), inset 0 0 8px rgba(255,255,255,.5); }
.cursor.on { display: block; }
.cursor.press { transform: scale(.8); background: rgba(90,160,255,.6); }

/* toasts */
.toasts { position: fixed; top: 1.2em; right: 1.2em; display: flex; flex-direction: column; gap: .6em; align-items: flex-end; }
.toast { padding: .7em 1.1em; max-width: 32em; opacity: 0; transform: translateY(-.6em);
  transition: opacity .25s, transform .25s; }
.toast.show { opacity: 1; transform: none; }

/* shared buttons */
button.b { pointer-events: auto; font: inherit; color: #fff; cursor: pointer; border: 1px solid rgba(255,255,255,.14);
  background: rgba(255,255,255,.08); border-radius: .8em; padding: .55em 1em; min-height: 2.4em;
  transition: transform .12s ease, background .12s, box-shadow .12s; white-space: nowrap; outline: none; }
button.b:focus, button.b.focus { background: rgba(255,255,255,.92); color: #0b0d14; transform: scale(1.06);
  box-shadow: 0 0 0 3px rgba(90,160,255,.6), 0 .4em 1.4em rgba(90,160,255,.45); }
button.b.primary { background: rgba(90,160,255,.35); }
button.b.primary:focus { background: #fff; }

/* TV menu panel */
.scrim { position: fixed; inset: 0; background: linear-gradient(180deg, rgba(0,0,0,.55), rgba(0,0,0,.15) 70%); pointer-events: auto; }
.panel { position: fixed; left: 2em; right: 2em; top: 1.5em; padding: 1.1em; display: flex; flex-direction: column; gap: .9em; pointer-events: auto; }
.row { display: flex; gap: .6em; align-items: center; flex-wrap: wrap; padding: .3em; }
.row.scroll { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; padding: .5em .4em; }
.label { opacity: .7; font-size: .8em; letter-spacing: .06em; text-transform: uppercase; margin: .2em .2em 0; }
input.url { pointer-events: auto; flex: 1; font: inherit; color: #fff; background: rgba(0,0,0,.35);
  border: 1px solid rgba(255,255,255,.18); border-radius: .8em; padding: .55em .9em; min-height: 2.4em; outline: none; }
input.url:focus, input.url.focus { box-shadow: 0 0 0 3px rgba(90,160,255,.75); border-color: transparent; }
.tab { display: flex; flex-direction: column; align-items: flex-start; gap: .3em; width: 14em; min-height: 4.2em; white-space: normal; text-align: left; }
.tab .t { font-size: .85em; line-height: 1.25; max-height: 2.5em; overflow: hidden; }
.tab .u { font-size: .7em; opacity: .6; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tab.active { border-color: rgba(90,160,255,.9); }

/* install prompt */
.dialog { position: fixed; left: 50%; top: 50%; transform: translate(-50%,-50%); width: min(40em, 90vw);
  padding: 1.6em; display: flex; flex-direction: column; gap: 1em; pointer-events: auto; }
.dialog h2 { margin: 0; font-size: 1.4em; font-weight: 650; }
.dialog p { margin: 0; opacity: .85; line-height: 1.4; }
.dialog .actions { display: flex; gap: .8em; justify-content: flex-end; }

/* on-screen keyboard */
.osk { position: fixed; left: 50%; bottom: 1.2em; transform: translateX(-50%); width: min(62em, 96vw);
  padding: 1em; display: flex; flex-direction: column; gap: .45em; pointer-events: auto; }
.osk .preview { font-size: 1.05em; padding: .45em .8em; min-height: 2.2em; background: rgba(0,0,0,.35);
  border-radius: .7em; white-space: pre; overflow: hidden; text-overflow: ellipsis; }
.osk .preview .hint { opacity: .5; }
.osk .preview .caret { display: inline-block; width: 2px; height: 1.1em; vertical-align: -.15em; background: #5aa0ff; animation: blink 1s steps(1) infinite; }
@keyframes blink { 50% { opacity: 0; } }
.osk .krow { display: flex; gap: .4em; justify-content: center; }
.osk .key { flex: 1 1 0; min-width: 0; text-align: center; padding: .55em 0; border-radius: .6em;
  background: rgba(255,255,255,.09); border: 1px solid rgba(255,255,255,.1); transition: transform .08s, background .08s; }
.osk .key.w2 { flex-grow: 2; } .osk .key.w3 { flex-grow: 3; }
.osk .key.on { background: #fff; color: #0b0d14; transform: scale(1.08); box-shadow: 0 0 0 3px rgba(90,160,255,.6); }
.osk .key.lit { background: rgba(90,160,255,.45); }
.osk .foot { font-size: .7em; opacity: .6; text-align: center; }
`;
})(typeof self !== "undefined" ? self : this);
