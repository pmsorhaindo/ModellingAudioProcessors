# #105 keyboard-focus spike: choc WebView in Gyre's VST 3 and AU editors (done: GO)

Step 1 of the #105 UI plan (Michael, 22 Nov 2026: "try webview with choc first, and try and scope out to see if we
can handle keyboard focus appropriately early on to de risk the solution"). This is the go / no-go step before the full
v0.1 UI. **No-go** means a target host loses its keys and none of the mitigations fixes it. The fallback is then
VSTGUI, with the same design and parameter model.

**Result: GO for focus mode 3** (Michael, 2 Dec 2026: "Go on Phase 2"), on the Live 12 run below. Phase 2 (the v0.1
editor) replaced the spike page; the focus-mode selector is now in the dev view's Engine card, and the text fields are
the A/B slots' notes.

The spike ran on the 12AX7 plugin of the time. Its page (`ui/spike/index.html`, removed in Phase 2; in git history)
had a Drive knob, a Bypass button, a text field, the focus-mode selector (0–3), size buttons and diagnostics: the keys
forwarded to the host, the keys the page itself saw, `document.hasFocus()`, the size and devicePixelRatio.

## DAW result: Ableton Live 12 (observed by Nina, not by the agent)

Nina (Ohm's Ableton operator) ran the checklist below in Ableton Live 12 on the target Mac, AU and VST 3, driving it by
keyboard and mouse, before 2 Dec 2026. As she reported it:

| host | format | result in mode 3 | notes |
|---|---|---|---|
| Live 12 | AU | pass: checks 1, 2, 3, 4–7, 9, 10 and 6b | 9 and 10 are numbered on her run sheet; this file lists checks 1–8 |
| Live 12 | VST 3 | pass: the same checks | the Bypass -> Drive bug below, then fixed in Phase 2 |

- Check 3 (computer-keyboard MIDI after a knob drag and after a Bypass click) included held notes (A S D F) and rapid
  presses (×60 at 40 ms): no stuck or late notes. Shift + letter fires Live's own shortcuts (automation mode, solo),
  because Live's computer MIDI keyboard does not play notes while Shift is held; that happens with Live's own window
  focused too, so it is not a Gyre fault.
- Check 6b (Drive automation playback): the knob follows the automation, AU and VST 3.
- Mode 0 swallows keys after a knob drag. **Mode 1 is the lowest mode that passes checks 1 and 2.** Mode 3 stays the
  default.
- **Not run:** check 8 (session save / reload), Live 11, Logic / GarageBand, Reaper.
- **Bug found (VST 3 only; the AU was never affected).** Focus mode 2: clicking Bypass set Drive to 0, and undo did not
  restore it. Focus mode 3: the first Bypass click after a knob-drag sequence jumped Drive from 2.44 to 0.00 once (four
  retries did not reproduce it). Root cause and fix: [plugin/README.md](../README.md#editor-105), "Bypass -> Drive";
  regression test: `map_ui_test` (`bypass_drive_checks`).

## Focus modes (cumulative; mode 3 is the default)

| mode | what the editor does |
|---|---|
| 0 stock | choc's WKWebView as it is |
| 1 (a) forward | with no page text input focused, `keyDown` / `keyUp` / `flagsChanged` go straight to the next responder (the host), never to WebKit, and `performKeyEquivalent` returns NO, so Cmd shortcuts reach the host's menus |
| 2 (b) non-activating | + the web view refuses first responder on clicks and drags; the first click on an inactive window acts |
| 3 (c) text focus only | + the page reports text-input focus over the bridge; only then is the web view made first responder, and on blur (Esc, a click elsewhere in the page or in the host) first responder goes back to whatever had it before |

## Automated results (test host, not a DAW)

`map_ui_test` (`tests/ui_test.mm`) loads the **built** plugins the way a host does: VST 3 through
`IEditController::createView` and `IPlugView::attached`, and the AU through `kAudioUnitProperty_CocoaUI` and the
bundle's factory class. It puts each editor in a plain NSWindow whose content view stands in for the host and counts
the keys that reach it. Events are synthetic NSEvents sent through `-[NSWindow sendEvent:]`. This tests the
responder-chain mechanism. It cannot show what a particular DAW does with the keys it gets back. Run on this Mac
(macOS 15.6.1, Apple silicon, Retina) on 23 Nov 2026, universal build: the arm64 slices, and the x86_64 slices under
Rosetta (`arch -x86_64 map_ui_test --au`), with the same results. "yes" means the behaviour held. Mode 3's rows are pass / fail
checks.

| check (both formats gave the same result) | mode 0 | mode 1 | mode 2 | mode 3 |
|---|---|---|---|---|
| web view does not become first responder on a knob drag | no | no | yes | pass |
| space bar after a knob drag reaches the host (down and up) | **no** | yes | yes | pass |
| a letter key (computer-keyboard MIDI) reaches the host (down and up) | **no** | yes | yes | pass |
| space bar after clicking a button reaches the host | yes | yes | yes | pass |
| space bar does not press the page's button | yes | yes | yes | pass |
| Cmd-Z is not claimed by the web view (left to the host's menus) | **no** | yes | yes | pass |
| clicking the text field gives the web view key focus | yes | yes | yes | pass |
| typing and the left arrow edit the field ("ab", ←, "X" → "aXb") | yes | yes | yes | pass |
| space typed into the field goes to the page, not the host | yes | yes | yes | pass |
| Cmd-A in the field is handled by the page | yes | yes | yes | pass |
| Esc in the field hands first responder back to the host | no | no | no | pass |
| space bar after Esc reaches the host | yes | yes | yes | pass |
| a click on the knob after the field takes key focus back | yes | yes | no | pass |
| space bar after clicking away from the field reaches the host | yes | yes | yes | pass |
| a click on the host outside the editor blurs the field and gives the host its keys | yes | yes | yes | pass |

So the classic failure shows up in the test host too: with the stock web view, the space bar, MIDI letter keys and
Cmd-Z are swallowed after a knob drag. Mitigation (a) fixes the keys. Without (c), the host still does not get first
responder back after Esc. Mode 3 passes every check in both formats.

Also checked by `map_ui_test`, both formats (all pass):
- the page is served from memory (`document.title`), and the page knows its format;
- host → page: VST 3 `setParamNormalized(Drive, 0.5)` and AU `AUParameterSet(Drive, 4)` show "4.00×" on the knob;
- page → host: a knob drag is one gesture (VST 3: one `beginEdit`, `performEdit`s, one `endEdit`; AU: one begin and
  one end gesture event), and it raises Drive in the controller / on the AU;
- `gyre_set` with NaN, 7, −1 or an unknown id is ignored;
- resize: the page asks for 1140 × 600, which goes through `IPlugFrame::resizeView` → `onSize` (VST 3) or the view
  frame (AU). `checkSizeConstraint` clamps to 200 %;
- HiDPI: devicePixelRatio 2 at backing scale 2;
- open / close ×20 (×120 once): every WKWebView and AU view is deallocated (weak references go nil), no editor view
  is left in the host view, and the count of WebContent processes on the machine is the same before and after.
  Resident memory of the test process: 63.0 → 80.6 → 83.5 MB (VST 3, after 0 / 60 / 120 cycles) and
  29.2 → 45.5 → 43.3 MB (AU). It levels off (WebKit's caches warming up), so there is no per-open leak.

Unchanged by the spike: the engine test, the smoothing test, the Steinberg validator (47 / 47, extensive 537 / 537),
the VST 3 and AU nulls (exact) and auval (`AU VALIDATION SUCCEEDED`). Logs are in the PR.

## DAW checklist (run by Nina in Live 12, above; not run by the agent)

The agent cannot drive a DAW's GUI. With the Phase 2 editor, the focus mode is in the dev view (Engine card), the Drive
knob is in the user view, Bypass is the Power button in the header, and the text fields are the dev view's slot notes. Ableton Live 11 and 12 are
installed on this Mac. Logic and Reaper are not, and GarageBand (AU) can stand in for Logic if needed.

**Setup.**
1. Build and install: `cmake -S plugin -B plugin/build && cmake --build plugin/build -j` then
   `plugin/tests/run_checks.sh plugin/build --au` (installs the AU to `~/Library/Audio/Plug-Ins/Components`), and
   `ditto plugin/build/VST3/Release/Gyre.vst3 ~/Library/Audio/Plug-Ins/VST3/Gyre.vst3` for the VST 3.
2. In Live: enable both AU and VST 3 plugins (Settings › Plug-ins), rescan, put **Gyre** on an audio track, and give
   a MIDI track an instrument so computer-keyboard MIDI (the `M` key toggle) makes sound. Open Gyre's window.
3. The editor starts in focus mode 3 (the candidate). The page shows "keys forwarded to host" and "keys seen by the
   page". Those two counters tell you whether a key went to the host or to the page.

**Checks per host × format.** Do them in mode 3 first. Then repeat checks 1–3 in modes 0, 1 and 2 (the buttons on
the page) to record which mitigations were needed. The mode is kept per host process.

1. **Space bar after a control.** Click the plugin window's title bar, then press space: the transport starts and
   stops. Drag the Drive knob, release, and press space at once: the transport toggles, and "keys seen by the page"
   does not go up. Click Bypass, then press space: the transport toggles and Bypass does not change.
2. **Host shortcuts.** With the plugin window focused, after a knob drag: Cmd-Z / Cmd-Shift-Z undo and redo the knob
   move in the host; Tab (Live: switch Session / Arrangement) and Cmd-S work.
3. **Computer-keyboard MIDI.** Arm the MIDI track and turn on computer MIDI keyboard. With the plugin window focused
   after a knob drag, play A S D F … and hold notes: every note starts and stops when the key goes down and up, with
   no stuck or late notes. Do the same with Shift held and with fast repeats.
4. **Text field.** Click the text field and type: the text appears, and the transport does **not** start on space.
   Check the arrows, Backspace, Cmd-A, Cmd-C, Cmd-V and Cmd-X (paste text in from another app too). The host's
   shortcuts do not fire while you type.
5. **Focus back to the host.** With the field focused: press Esc, then space: the transport toggles. Type in the field
   again, then click the knob: space goes to the host. Type again, then click the host's main window, then press
   space: the transport toggles.
6. **Close / reopen / resize.** Close and reopen the plugin window 10 times quickly, with a knob drag each time: no
   crash, the page comes back with the current Drive value, and automation of Drive (draw an envelope, play) moves
   the knob. Click the 75 / 150 / 200 % buttons: the window follows. If the host lets you drag the window corner
   (VST 3), the page follows that too.
7. **HiDPI.** On the Retina display the knob and text are sharp (devicePixelRatio 2 in the diagnostics). If you have
   a second, non-Retina display, move the window there and back.
8. **Session reload.** Save the set with Drive moved, close it and reopen it: the knob shows the saved value.

**Result matrix** (pass / fail / notes; record the lowest mode that passed checks 1–3):

| host | format | 1 space | 2 shortcuts | 3 MIDI keys | 4 text field | 5 focus back | 6 close / reopen / resize | 7 HiDPI | 8 reload | lowest mode needed |
|---|---|---|---|---|---|---|---|---|---|---|
| Live 12 | AU | pass | pass | pass | pass | pass | pass (6b: automation follows) | pass | not run | 1 (Nina) |
| Live 12 | VST 3 | pass | pass | pass | pass | pass | pass (6b: automation follows) | pass | not run | 1 (Nina); Bypass -> Drive bug, fixed in Phase 2 |
| Live 11 | AU | | | | | | | | | |
| Live 11 | VST 3 | | | | | | | | | |
| Logic (or GarageBand) | AU | | | | | | | | | |
| Reaper (if cheap) | VST 3 / AU | | | | | | | | | |

**Go / no-go.** Go if every row passes in mode 3. If a host loses its keys in mode 3, note which check failed and
what the two counters showed. That is a no-go for that host unless another mitigation fixes it. Do not switch
frameworks without Michael's decision.

## Phase 2 smoke in Live 12: result of 3 Dec 2026 (observed by Nina, not by the agent)

Nina ran P1–P9 below in Live 12 on the target Mac (Apple silicon), focus mode 3, AU (build SHA 971ac37c…) and VST 3
(fc03900a…, the Phase 2 build of `95630a6`), driving both by keyboard and mouse (`cliclick` and posted key events).
Screenshots are kept by the tester on that Mac (not in the repository).

| # | AU | VST 3 | notes |
|---|---|---|---|
| P1 | pass | pass | sharp at 100 %, meters move |
| P2 | pass | pass | 75 / 125 / 150 % and the dev view verified; 200 % is clamped on this display |
| P3 | **FAIL** | pass | AU: a Power click made Drive jump to 8.00 twice (1.00 → 8.00, 5.40 → 8.00), kept after close / reopen; Live's last undo step was "Bypass", none for Drive. VST 3: Drive held at 3.00 through 10 Power clicks; undo order Bypass, then the Drive drag |
| P4 | **FAIL** (drag variant) / pass (after Power) | **FAIL** (drag variant) / pass (after Power) | drag Drive, Space ×2, Tab ×2, Cmd-Z: Live shows Redo "Drive", the page stays at 3.00×; after opening Live's Edit menu and pressing Esc the page shows 8.00×. Reproduced 3 times; not with Space only, Tab only, or a plain drag then Cmd-Z. MIDI keys, Space and Tab worked |
| P5 | pass | pass | notes, Esc, then Space |
| P6 | pass | pass | A/B, copy A → B, change B (UI and meters; audible clicks not checked; AU run with Power on) |
| P7 | pass | pass | stop transport, deactivate the device |
| P8 | pass | pass | save, quit, reopen, recall of the audio parameters |
| P9 | pass | pass | close / reopen ×10, once mid-drag; no crash |

**Root cause (the agent's analysis of the screenshots, Nina's scripts and the synthetic host; not observed in Live
itself):**
- Both failures are a knob drag that outlived the press that began it.
- While a drag is open the page ignores the host's values for that control (so its own echoes do not fight the drag).
  So the host's undo (Drive back to 1.00, `vST` series: Space-only and Tab-only runs undo cleanly to 1.00×) was not
  shown, and the page kept 3.00×.
- The next press elsewhere then moved the stale drag. The pointer going to Live's menu bar (P4), or to Power (P3), is
  far above the knob, so Drive was dragged up to its top, 8.00. In P3 it rode inside the earlier Drive gesture, which
  is why Live's last undo step was "Bypass".
- WebKit sends a press at a new place to the captured control, with the button down, so the earlier guards (a move
  with no button held; the page's own drag flag) did not catch it.
- The synthetic host reproduces the display half: on the `95630a6` build, a lost release plus a host undo leaves the
  page at 3.00× while the host is at 1.00×. It reproduces the AU half too: a host `AudioUnitSetParameter` without a
  listener notification is never shown.
- It does not reproduce the 8.00 jump itself: synthetic events cannot move the real pointer to the menu bar.
- Why Live lost those releases is not known from here.

**Fix (Phase 2, round 3):** a drag now lives exactly as long as its press, whatever the host does with the events.
1. **Native press tracking.** Every press in the web view tells the page first (`gyre.nativePress`), and so does its
   release (`gyre.nativeRelease`). A press while a drag is open ends that drag. In the plugin the page moves a control
   only during the press that began the drag.
2. **App-wide release.** An NSEvent local monitor catches a release the host routes anywhere else in its app.
3. **Hardware state.** If no release arrives at all, the button state ends the drag within ~0.3 s.
4. **Re-sync.** After every gesture the editor re-sends the host's value for that parameter.
5. **Polling.** Every editor tick compares the host's values with what the page shows, so a host change without a
   notification (AU `AudioUnitSetParameter`; a deferred undo) is shown within one tick.
6. **Diagnostics.** os_log, subsystem `local.map.gyre`.

**Re-test (needed before the hold on #149 is released): P3 and P4 in both formats**, the same scripts as before. Capture
the editor's log while doing so:
```
/usr/bin/log stream --predicate 'subsystem == "local.map.gyre"' --style compact > gyre-p3p4.log
```
A healthy run logs gesture begin / end pairs and nothing else. A line such as "release (app) ends the page's drag",
"release (button up (hardware))" or "press while dragging" means the host lost a release and the editor recovered it.
If P3 or P4 still fails, that log says which path it took.

## P3 / P4 re-test in Live 12: 23 Dec 2026 on `67efe02` (observed by Nina, not by the agent)

| check | AU | VST 3 |
|---|---|---|
| P3 drag Drive, click Power ×5 | **not run: blocked** (Power was off the window, see below) | pass: Drive alternated 4.96× / 6.40× across 5 Power clicks with no jump, 6.40× after close / reopen; undo "Bypass", then the Drive drag |
| P4 drag variant (drag, Space ×2, Tab ×2, Cmd-Z, Edit menu + Esc) | pass: 1.44× → 2.96×, held through the keys, Cmd-Z back to 1.44×, held after the menu | pass: 6.40× → 7.92×, held, Cmd-Z back to 6.40×, held after the menu |

The editor's `local.map.gyre` log showed all 7 Drive drags ending cleanly through the app-wide release monitor: no lost
releases, no jumps. So the 3 Dec P3 / P4 fix works in Live.

**AU blocker: the right end of the header and footer was off the window.** In Live 12's floating AU window, at 75 % and
100 %, the header ended just after the settings gear: Power was not visible and could not be clicked. The end of the
footer was cut too. Live's window could not be widened to show it. The VST 3 window was cut less (the end of
"POWER" and of the footer).

- **Measured** from the screenshots (screen 1680 × 1050 pt): the windows were the size the editor asked for (AU about
  750 × 450 pt at 75 %, the page drawn at 0.75; VST 3 about 1000 × 600 pt at 100 %, drawn at 1.0). Inside them, the
  header items sat further right than in the design, more so towards the right.
- **Cause (in the page, not the window):** the faceplate (`.plate`) is a flex item that could not shrink below its
  content, and the footer's text does not wrap. With the legacy engine and the meters running (the longest footer:
  path, quality, resampler, rate and latency, the version line), the plate became 1088.7 pt wide in its 956 pt slot.
  The header's spacers spread into that, and the plugin box's `overflow: hidden` cut off the last ~133 design points:
  Power and the end of the footer.
- The overflow is the same in design points at every zoom, so on screen it is about 100 pt at 75 % and 133 pt at 100 %.
- The AU's footer was the longer one (meters running: rate and latency); the VST 3's said "not processing", hence less
  clipping. The dev view's toolbar overflowed its row the same way (by ~23 pt).
- **Fix:** the plate, header, footer and toolbar keep their slots. Power, the gear and the view switch never shrink.
  The preset name, the footer items (the version line first) and the dev view's listening note shrink with an
  ellipsis.
- **Regression check (`map_ui_test`, both formats):** at 75 % and 100 %, user and dev views, the default and the longest
  footer:
  - the host view is the requested size and the web view fills it;
  - the plugin box fits the viewport, and the plate keeps its slot;
  - Power, the gear and the view switch lie inside the plate and the viewport, and are what is under their centres;
  - nothing overflows;
  - a real click on Power toggles Bypass.

  On the `67efe02` build it fails exactly there (user view, 75 %, legacy + meters: plate 816.5 pt in a 717 pt slot,
  Power outside, the click does nothing). It passes now. It does not show how Live sizes its AU window; the
  screenshots show Live using the requested size.

**Needed:** AU P3 in Live 12 on the fixed build (VST 3 P3 / P4 and AU P4 have passed).

## VST 3 P3 in Live 12: re-tests on `ebfe490` and `0e81f1e` (observed by Nina, not by the agent)

On both builds AU P3, AU P4, VST 3 P4 and the clipping check passed. VST 3 P3 failed: Drive jumped to 8.00× in 3 of
10 cycles.

Nina's script did each step separately, with a frame after each: drag Drive (press, three 12 pt moves, release), then
move the pointer to Power (one plain pointer move), then click Power. The `local.map.gyre` log showed that, in
both formats and in every cycle, Live kept the drag's release from the app: no release reached the web view or the
app-wide monitor.

- **`ebfe490`.** Live went on sending mouse-dragged events to the web view on the pointer's way to Power. They
  dragged Drive to its top before the click.
- **The `0e81f1e` fix** ended the drag on a dragged event that arrives with the hardware button up.
- **`0e81f1e` re-test.**
  - The log has 32 drags in both formats, including two discarded runs whose Power clicks missed.
  - 24 ended that way at the move to Power, and 1 through the hardware fallback, also at the move.
  - 7 did not, all VST 3; 4 of them are in the valid runs. Each drag jumped at the move, before the click, and ended
    only at the next press ("press while pressed").
  - In those cycles no native method saw the move. The 250 ms hardware fallback did not fire during the 4 s gap either.
- **Analysis (the agent's, from the log, Nina's script and the test host; not observed inside Live).**
  - In those cycles the move reached WebKit as a plain mouse move. WebKit takes plain moves through its own tracking
    area, whose owner is a WebKit object, not the web view, so none of the editor's web-view methods sees them.
    Live's events also bypass `-[NSApplication sendEvent:]`, where the app-wide monitor runs: it never saw the lost
    releases.
  - WebKit gives such a move to the page as a `pointermove` with `buttons` 0. But the page trusted the native press,
    still open, and moved Drive to its top.
  - The fallback timer runs on the main queue. It did not fire in any cycle in the gap between the release and the
    move, nor in the failing cycles' 4 s, though the hardware said the button was up. So Live evidently did not
    service the main queue while it tracked the press. The one time the fallback did fire, it fired at the moment of
    the move.
  - The AU never showed it because Live delivered the AU's moves as dragged events in all its cycles. The plugin's
    code paths are the same in both formats: the test host reproduces the jump in both.
- **Fix.** The native side tells the page whether the hardware confirmed the press (`gyre.nativePress(id, hw)`). During
  such a press, a move whose `PointerEvent.buttons` says the button is up ends the drag without moving the control.
  The check happens where every path into WebKit ends, so it needs neither a native hook nor the timer.
- **Regression check (`map_ui_test`, both formats).** A lost release, then plain mouse moves handed to WebKit through
  its tracking area, in the window WebKit treats as key, as Live's is; then the Power click; 5 cycles, stepwise and
  as one jump.
  - On `0e81f1e` it fails in both formats: Drive goes to 1.0 (8.00×) at the move, and the moves reach the page.
  - It passes now; the log shows each drag ended by the page's check.
  - The test now gives `+[NSEvent pressedMouseButtons]` the test's button state, so WebKit's `buttons` and the
    editor's hardware check both follow it.

**Needed:** VST 3 P3 in Live 12 on the new build.

## P3 in Live 12: re-test on `8fd6663` (observed by Nina, not by the agent)

The installed VST 3 and AU bundles were the `8fd6663` build. AU P4, VST 3 P4 and the clipping check passed. P3 jumped
once in each format:

- VST 3 run 1, cycle 1: Drive went from 4.96× to 8.00× at the move to Power.
- VST 3 run 1, cycle 2: the release was lost again, but Drive was already at 8.00×.
- VST 3 run 2: 5 of 5 clean.
- AU cycle 5: Drive went from 0.00× to 7.32× at the move. Its Power click did not toggle Power.

The script was the same as for `0e81f1e` (one plain pointer move to Power). In every cycle, again, no release reached
the editor.

- **Passing cycles (12 of the 15 P3 drags, and both P4 drags).** The native guard ended the drag about 1.3 s after
  the press, at the move.
- **The 3 failing drags.** The log has nothing between the press and the next press about 4 s later. That press
  ended the drag ("press while pressed"). Neither the native guard, nor the page's button-up check, nor the 250 ms
  fallback fired.

**What the evidence settles (the agent's reading of the code and the log; not observed inside Live):**

- Drive moved, so the knob's `pointermove` handler ran and `held()` returned true for that move. The pointer capture
  was not lost: no `lostpointercapture` end is logged.
- So either the press's hardware flag (`gyre.nativePress(id, hw)`) was false, or WebKit's `PointerEvent.buttons` still
  had the left bit set. Both come from `+[NSEvent pressedMouseButtons]`: the first at the press, the second at the
  move.
- The fallback also needs that state to say the button is up.
- One reading explains all three silences: `pressedMouseButtons` kept reporting the button down after the release in
  those cycles. The other is a press whose hardware flag was false, together with an editor timer that was not
  serviced. The log cannot tell them apart.
- Why most cycles passed: there, Live delivered the move as a dragged event to the web view, and the hardware read up
  at that moment.

**Diagnostics added for the next run (`b4f2cd6` changes no behaviour; opt-in since the next build, see below).**
Lines start with `trace`, only while a press is open, rate-limited to the first 4 of each kind per press, then on a
change or every 100 ms:

- `trace native: press at the web view`: the event type, the press number, the hardware flag taken for it, and the
  hardware state, which is in every native line: `pressedMouseButtons` and `CGEventSourceButtonState` for the HID and
  the session state.
- `trace native: dragged event at the web view`: each dragged event Live delivers.
- `trace native: plain mouse move over the web view`: a tracking area of the editor's own. It only logs and forwards
  nothing. WebKit takes plain moves through its own tracking area.
- `trace native: fallback held off`: no mouse event for 250 ms, but the hardware said the button was down.
- `trace native: the editor's timer was not serviced for N ms`: during an open press.
- `trace page: pointermove` / `mousemove`: `buttons`, `button`, the pointer, the page's press state, its hardware flag,
  and the `held()` result. The native side appends the hardware state at the moment the line arrives.

For a failing cycle, the lines show:
- which event types reached the editor, and whether the move came as a plain move or a dragged event;
- whether the hardware flag was false at the press, or `pressedMouseButtons` / `buttons` still said down at the move;
- whether the timer ran.

`map_ui_test` reads the trace back from the unified log (OSLogStore), both formats. Capture as before:
`/usr/bin/log show --predicate 'subsystem == "local.map.gyre"' --style compact --start '…'`.

**Needed:** P3 in Live 12 (both formats) on this build, with the log captured. Then the fix follows from the trace.

## VST 3 P3 in Live 12: the trace on `b4f2cd6` (observed by Nina, not by the agent), and the fix

The test ran on 26 Dec, VST 3 only. Drive jumped in 1 of 10 cycles (run 1, cycle 2: 6.40× → 8.00× at the move to
Power). The trace caught why.

- **No release reached the editor in any cycle.**
  - In each clean cycle, the drag's last event is a dragged event at the release point: the automation moves there
    before it releases.
  - By then the hardware state read up (`pressedMouseButtons`, the CG HID and session states all 0), so the
    dragged-event guard ended the drag.
- **In the failing cycle, that last dragged event came with all three still at 1.**
  - They stayed at 1 for 2.5 s: through the plain move to Power (`MouseMoved`, 5, 1.1 s later) and a second plain
    move, until the Power click.
  - The page got that move with `buttons` 1, so `held()` was true, and Drive followed the pointer.
- **No hardware guard could fire:** the fallback, the dragged-event guard and the page's button check all read
  "down". The only signal that told the move apart was its kind: a plain move, not a dragged event. These were the
  only two plain moves in the log. The timer was always serviced.

**Synthetic, or real hardware too?** (The agent's assessment.)

- The CG HID state is the HID system's own button state. A physical button that is up cannot read down there.
- Here it read down for 2.5 s after the automation's release, until its next press. So the posted release did not
  register in the HID state that time: an artifact of posted events, most likely.
- Live keeping the release from the editor is Live's own behaviour: it happened in every cycle. With a physical
  mouse, the hardware state would read up at once, and the existing guards would end the drag.
- So the jump needs both: a lost release, and a latched button state. The second is not expected from physical
  input, but other synthetic sources (remote control, automation) could do it too. The fix covers both.

**Is ending a drag on a plain mouse move safe for real drags?**

- AppKit's event model has mouse-moved events only between a mouse-up and the next mouse-down, never during a press.
  Apple's *Cocoa Event Handling Guide*, "Handling Mouse Events", says they "do not occur between a mouse-down and
  the subsequent mouse-up".
- Moving with the button down is a dragged event. AppKit sends it to the view that got the mouse-down, and that view's
  `mouseDragged:` is the editor's hook. WebKit takes plain moves through its own tracking area, and drags through
  `-[WKWebView mouseDragged:]`.
- Trackpad tap-to-drag and three-finger drag come to apps as left-button presses and drags. The agent found no Apple
  source to quote for that, and did not try them on a physical trackpad.
- **The fix does not depend on that alone.** A plain move to where the pointer already is ends nothing. A stray plain
  move that does end a drag only stops it: the control keeps its value. The bug was the control jumping to its top.

**Fix.**

- **Native.** A tracking area of the editor's own watches plain moves over the web view. One that moves the pointer
  while a press is open ends the press ("release (plain mouse move (no button is down))"): the page is told, and
  WebKit gets its mouse-up.
- **Page.** It moves a control only on a move WebKit got as a dragged event. The native side announces each dragged
  event (`gyre.nativeDragged`) before passing it on, on the same IPC queue, so the announcement always arrives first.
  A move without one ends the drag ("move without a dragged event (its release was lost)"), whatever `buttons` says.
- **Order.** AppKit's order among the tracking areas is not documented. If WebKit's comes first, the page check
  catches the move; if the editor's comes first, the press is already over.
- The earlier guards, the P4 keyboard behaviour and the clipping fix are unchanged.

**Regression check (`map_ui_test`, both formats).** Each cycle: a lost release with the hardware state latched "down";
plain moves to Power served to WebKit's tracking area first, to the editor's first, or to WebKit's only; the Power
click; 5 cycles.

- On `b4f2cd6`: fails in both formats. Drive goes to 1.0 (8.00×) at the move.
- Now: passes.
- A plain move to where the pointer is, during a real drag, leaves the drag going.

**The trace is now opt-in.** It is on while a client streams the subsystem at debug level, which needs no admin rights:
`/usr/bin/log stream --level debug --predicate 'subsystem == "local.map.gyre"' --style compact`. The editor checks
every tick. It is also on with `MAP_GYRE_TRACE` set in the host's environment, at the default level, which the test
uses. Otherwise the editor and the page skip it. The normal lines stay, including how each drag ended.

**Needed:** VST 3 P3 (and AU P3) in Live 12 on the new build. Expected in the log for a cycle like the failing one:
"release (plain mouse move (no button is down)) ends the page's drag", or "page: drag ended: move without a dragged
event".

## P3 in Live 12 on `3b27bbe` (observed by Nina, not by the agent), and the race fix

VST 3 P3 passed 10 of 10. AU P3 failed once: run 1, cycle 1, Drive 0.00× → 6.80× at the move to Power. The debug
trace showed why.

- **The drag's last dragged event moved nothing.** It was the automation's move to the release point, at the place of
  the one before. The hardware state was still latched "down", so the editor passed it on and announced it.
- **That announcement was never used.** The page's move for it moved nothing, and the page returned before using the
  announcement up.
- **The plain move to Power then got through.** 1.26 s later, the native watch ended the press at once. But WebKit's
  tracking area had evidently been served first: the page got the move before the release, and the left-over
  announcement made it look like a dragged event. Drive moved, and the page's release came 1 to 2 ms later.
- **VST 3 did not show it** because there, the release point's dragged event came with the hardware state up, so the
  hardware guard ended the drag.

**Fix, in two layers.**

- **Page.** A move counts only if a dragged event was announced since the move before it. Every move uses up the
  announcements before it, also one that moves nothing.
- **Native, which has the final say.** When the editor ends a press on a lost release (a plain move, or the hardware
  fallback), the page's later edits to that drag's parameter are dropped until the page ends the gesture. The end
  sends the host's value back to the page. The log says how many were dropped ("late edit(s) of a drag whose press
  had ended dropped").
  - This does not depend on how late the page hears of the end. Those edits reach the editor only after it ended the
    press, in the same dispatch as the move.
  - A press that ends on a real release is not touched, so a drag's last edits are never dropped there.

**Regression check (`map_ui_test`, both formats).** Each variant has the hardware state latched "down", WebKit's
tracking area served first, and 5 cycles.

- **Release point:** the drag ends with a dragged event that moves nothing, as in the AU run. On `3b27bbe` it fails
  in both formats: Drive goes to 1.0, or one step further, at the move.
- **Stale:** one more announcement the page cannot tell from a real one. It beats the page's own check, so only the
  native drop holds. It fails on `3b27bbe`.
- Both pass now. In the stale cycles, the log shows each late edit dropped.

**Needed:** AU P3 and VST 3 P3 in Live 12 on the new build.

## P4 in Live 12 on `4025def` (observed by Nina, not by the agent): the press stuck down

AU P4 passed. VST 3 P4's drag checklist failed: Drive 6.40× → 7.92× by the drag, held through Space ×2 and Tab ×2,
but Cmd-Z did not restore it. The Power checklist and the drag variant passed. The drag's gesture stayed open for
151.9 s, until the next test's click on the title bar ended it ("release (press elsewhere)").

**What the trace shows** (the agent's reading; not observed inside Live):

- **The latch.** The drag's last dragged event was the automation's move to the release point. It came with
  `pressedMouseButtons`, the CG HID and the session state all still 1. That is the same latch as in P3, but this time
  nothing moved afterwards, so no further event reached the editor.
- **The fallback did run.** It runs on every editor tick (about 30 Hz) while a press is open. It needs no mouse event:
  only 250 ms without one, and the hardware saying up.
  - It logged "held off" once: that line was once per press.
  - It never ended the press, so the hardware read "down" at every tick for the 151.9 s. A tick that read up would have
    logged "release (button up (hardware))".
  - The timer was always serviced.
  - The state read up again only after the next click of the automation.
- **Clean runs.** In the AU drag and the VST 3 variant, the last dragged event already read 0, so the press ended there.

So a release with the button really up ends the press within about 0.3 s with no further mouse event: the fallback
already polls the hardware. `map_ui_test`'s new P4 checks show it, in both formats. Here the hardware stayed "down".
With a physical mouse or trackpad, that HID state is the device's own, and a button that is up does not read down.

**Not fixed: it needs a decision.** In this cycle, nothing the editor can see tells the latched state from a button
held still. The hardware says down, nothing moves, and no event comes. A held button with no motion must stay held. So
every rule that would have ended this press trades something:

1. **Keep the behaviour.** Treat it as an artifact of posted events, and change the P4 automation so its release
   registers: a pause before `du`, or checking the HID state after it.
2. **A key while a press is open, and no mouse event for a while, ends the press.** A non-modifier key, such as
   Cmd-Z, Space or Tab. A key pressed while holding the mouse still would then end the drag. It is also not yet known
   whether Live's keys reach the editor or the app at all.
3. **An idle limit: no mouse event for N seconds ends the press**, whatever the hardware says. A legitimate hold longer
   than N seconds would lose its drag (the control keeps its value).

**Diagnostics added (opt-in trace) for that decision:**

- The "held off" line repeats once a second while held. It also shows when the HID system and the session last saw a
  left-button up and down. That tells whether the release ever reached the HID system, and so whether "an up came
  after the press" could be a safe signal.
- Key events during an open press are logged where they are seen: dispatched by the app, at the web view, or as key
  equivalents.

## Phase 2 smoke in Live 12 (the checklist)

The checklist for the v0.1 editor (Phase 2), run in Live 12 on the target Mac, AU and VST 3; install as in the
checklist above (`plugin/install.sh`). **Status:** run once on 3 Dec 2026 (the result section above): P1, P2 and P5–P9
passed in both formats; P3 (AU) and the P4 drag variant (both formats) failed and were fixed afterwards. P3 and P4 must
be re-run in both formats on the fixed build, with the log captured, before #105's v0.1 acceptance ("usable at HiDPI on
Michael's Mac in Ableton") can be claimed. P6's audible-click part has not been checked yet.

| # | check | AU | VST 3 |
|---|---|---|---|
| P1 | Open the editor: the user view at 100 %, sharp text and controls on the Retina display; the VU and peak ladder move with a playing clip | | |
| P2 | Settings › Window 75 / 125 / 150 / 200 %: the plugin window follows and the page fills it; dev view (DEV in the header) opens at 1200 × 800 × zoom | | |
| P3 | Drag Drive, release, click Power (Bypass) at once, five times: Drive does not move; undo undoes the Bypass click, then the Drive drag | | |
| P4 | Space bar / transport, Cmd-Z, Tab and computer-keyboard MIDI (A S D F held, fast repeats) after dragging Drive and after clicking Power | | |
| P5 | Dev view: type in slot A's notes (typing, arrows, Cmd-C / V); Esc, then space starts the transport | | |
| P6 | Dev view A/B: copy A → B, change B's Mode to T and its Bias (standby), listen to B, then A: the sound and the knobs follow; no clicks beyond the engine's crossfade | | |
| P7 | Stop the transport (and, VST 3, deactivate the device): the meters fall to silence and the footer says "not processing"; start again: they come back | | |
| P8 | Save the set with Drive, Bias, Mode, Filter, Output and Valve moved; close Live; reopen: the audio parameters and the knobs are as saved (the A/B slots and notes are not saved in v0.1, by design) | | |
| P9 | Close and reopen the plugin window ten times, once in the middle of a Drive drag: no crash, no stuck automation gesture (Live's undo history stays sane) | | |

Defaults: the user view starts from the code defaults (`src/map_params.h`: 6AS6, Standard from #143, which runs 16× on the 6AS6 since #113, P1, 0.45 mA,
filter off, Drive 1, Output 1). The "agents' best-sound" initial setting is #144's to pick; the page reads every
default from the parameter table, so #144's pick needs no editor change.
