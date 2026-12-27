# plugin/ — AU v2 + VST 3 wrapper of the C++ DK cores (#22, #114)

The first loadable plugin. It wraps two valve stages behind one Valve parameter ([Valve paths](#valve-paths-114)):
the 6AS6 pentode stage `dk6as6::Stage` from
[`prototypes/fullstage/cpp/dk6as6_core.h`](../prototypes/fullstage/cpp/dk6as6_core.h) (Gyre's v1 distortion stage,
#104), and `dkcore::StereoStage` from [`prototypes/fullstage/cpp/dk_core.h`](../prototypes/fullstage/cpp/dk_core.h),
the validated 12AX7 common-cathode stage (#75 option A). The wrapper is a thin one of our own, written directly against the Steinberg
VST® 3 SDK and Apple's AudioUnitSDK ([licensing plan](../docs/licensing-and-wrapper-plan.md), section 6). It does not
use iPlug2, JUCE, VSTGUI or Steinberg's AUWrapper. The editor (#105) is a web page in a system WKWebView, through
Tracktion's header-only CHOC `WebView` (ISC), hosted in our own VST 3 `IPlugView` and AU Cocoa view; see
[Editor](#editor-105).
The builds use ad-hoc signatures from the linker on both binaries and the VST 3 SDK's post-build `codesign --sign -` of the
.vst3 bundle (its "Adhoc codesign workaround for Xcode 15" in `smtg_add_vst3plugin`). The AU is not signed
beyond the linker's signature, and auval did not need more.

**Gyre is the working code name** (#75; renamed from the temporary identity in #116), not yet the final shipping
name. Every identifier lives in one file, [`src/map_identity.h`](src/map_identity.h): names, bundle identifiers, AU
type / subtype / manufacturer (`aufx` `Gyr1` `MapT`) and the VST 3 class IDs. CMake reads the same file to write
both Info.plist files, and `tests/run_checks.sh` reads it for the bundle file name and the AU codes. Hosts cache
these, so a renamed plugin looks like a new plugin to them, and old sessions will not find it.

| file | what |
|---|---|
| `CMakeLists.txt` | the build: fetches both SDKs at pinned tags, builds the bundles, the validator and the tests |
| `src/map_identity.h` | the identity, single source of truth |
| `src/map_params.h` | the parameters of both paths, their ranges, the **provisional volts mapping**, the saved-state layout |
| `src/map_engine.{h,cpp}` | the realtime engine both formats share: the two paths, smoothing, bypass, the slot switch and its worker |
| `src/vst3/map_vst3.cpp` | VST 3 processor, controller and factory |
| `src/au/map_au.cpp` | AU v2 effect (`ausdk::AUEffectBase`) |
| `src/*/Info.plist.in` | bundle plists, filled from `map_identity.h` |
| `src/ui/map_webui.{h,mm}` | the web editor both formats share: choc WebView in an NSView, page served from memory, the JS bridge, the key-focus policy (#105) |
| `src/au/map_au_view.mm` | the AU's Cocoa view factory (`kAudioUnitProperty_CocoaUI`) and view; parameters through the AudioUnit API |
| `src/ui/map_ui_params.h` | the parameter table the page gets, built from `map_params.h` |
| `src/map_meters.h` | the meter snapshot, the AU meter / UI-state properties, the VST 3 meter output parameters |
| `ui/` | the page (user and dev views, settings, about), compiled in by `cmake/embed_resources.cmake` |
| `tests/ui_test.mm` | both editors in a test window: page load, the parameter table, the bridge both ways, the gesture guard, NaN / out-of-range from the page, the Bypass → Drive regression, the T cap, A/B, meters end to end, resize, key focus per mitigation mode, UI state across reopen, open / close with dealloc checks |
| `tests/smoothing_test.cpp` | #73 / #115: full-range Drive / Output / Bias moves during a sine and silence on both paths (worst step vs a continuous reference, stated limits), 6AS6 Mode switches, block sizes 16 / 64 / 512, the Drive ramp vs aliasing ([12AX7 results](../prototypes/fullstage/cpp/RESULTS-smoothing.md), [6AS6 results](../prototypes/fullstage/cpp/RESULTS-smoothing-6as6.md)) |
| `tests/engine_test.cpp` | engine tests, both paths: exact null vs each path's core (3 qualities × 44.1 / 48 / 96 kHz, stereo and mono; 6AS6 modes, the T cap, the filter), bypass, live quality / bias / valve / mode switches with no allocation, lock or listed syscall in `process()`, null after a switch, a 6AS6 mono → stereo change without re-activation (#183), NaN / inf input and parameters, saved-state decoding |
| `tests/rt_hooks.cpp` | test-only dylib linked into the engine test: counts locks, waits, allocations and common syscalls on the audio thread (dyld interposing) |
| `tests/null_vst3.cpp`, `tests/null_au.cpp` | offline renders **through the built plugins** (VST 3 hosting classes; AudioComponent API), compared to the direct core of either path; live valve switch; saved state (round trip, pre-#114 states, refused / sanitized values) |
| `tests/run_checks.sh` | runs the tests, the Steinberg validator, auval with `--au`, and strictness-10 pluginval when `PLUGINVAL` points to the external executable |
| `install.sh` | installs both macOS bundles for a local smoke test |

## Build and check (macOS)

```bash
cmake -S plugin -B plugin/build -DCMAKE_BUILD_TYPE=Release   # fetches the SDKs (git) on first configure
cmake --build plugin/build -j
plugin/tests/run_checks.sh plugin/build          # engine test, VST 3 validator, VST 3 null
plugin/tests/run_checks.sh plugin/build --au     # + installs the AU to ~/Library/Audio/Plug-Ins/Components, auval, AU null
```

- The hosted macOS plugin job runs on pushes to `main`, ready PRs and manual dispatches. It validates both
  bundles with pluginval in addition to the Steinberg validator and auval. Only successful manual runs upload
  the `Gyre.vst3` and `Gyre.component` Actions artifacts, retained for seven days. Each artifact contains a
  `.tar.gz` with its bundle, licences and the plain-text user manual (`gyre-user-manual.txt`). Extract the
  `.tar.gz` after downloading to preserve the bundle's executable permissions.
- Output: `plugin/build/VST3/Release/Gyre.vst3` and `plugin/build/AU/Gyre.component`. The build is universal
  (`arm64;x86_64`) with a macOS 11.0 deployment target (AudioUnitSDK's minimum). Use
  `-DCMAKE_OSX_ARCHITECTURES=arm64` for arm64 only.
- Toolchain: CMake ≥ 3.25 and Apple clang with C++23 (AudioUnitSDK 1.4.0 needs `std::expected`). Built here with
  Apple clang 17 from the Command Line Tools alone, with no Xcode.app. The VST 3 SDK's CMake asks `xcodebuild` for
  a version; with the CLT alone, `CMakeLists.txt` passes the CLT version through the SDK's own `XCODE_VERSION`
  override.
- The VST 3 SDK's `SMTG_CREATE_PLUGIN_LINK` and its post-build validator run are off. The build leaves
  `~/Library/Audio/Plug-Ins` alone. `run_checks.sh --au` installs the AU for validation.
- `dk_core.h` must not be built with `-ffast-math` (it `#error`s).

## Install for a local Ableton Live smoke test (#142)

For tester-facing install steps, controls, views, presets and a quick start, see the
[Gyre v0.1 user manual](../docs/gyre-user-manual.md) (plain-text pre-release copy:
[`docs/gyre-user-manual.txt`](../docs/gyre-user-manual.txt)).

Quit Live before installing. From the repo root, install an existing local build with `plugin/install.sh`
(or `plugin/install.sh path/to/build` for a custom build directory).

To reuse the validated #140 CI outputs, download `Gyre.vst3` and `Gyre.component` from the same successful
manual CI run and extract each `.tar.gz`. Pass the extracted bundles to the installer:

```bash
plugin/install.sh /path/to/Gyre.vst3 /path/to/Gyre.component
```

The installer replaces only the two Gyre bundles in `~/Library/Audio/Plug-Ins/VST3` and
`~/Library/Audio/Plug-Ins/Components`. It applies an ad-hoc signature to each staged copy without a developer
identity or `sudo`. To test the copy in isolation, run the same command with `HOME` set to a temporary directory.

### Ableton Live checklist (macOS)

- [ ] Launch Live. In **Settings → Plug-Ins**, enable **Use Audio Units v2** and **Use VST3 Plug-In System
  Folders** (this also scans the user VST3 folder). Click **Rescan** and wait for the scan to finish. If either
  format is missing, hold **Option** and click **Rescan** for a full scan. [Ableton's scan instructions](https://help.ableton.com/hc/en-us/articles/115000349184-VST-AU-plug-in-doesn-t-appear-in-Live-s-Browser)
- [ ] Find Gyre under both **VST3** and **Audio Units** in the Plug-Ins browser. Load each format on an audio
  track with a looping clip. Test one instance at a time.
- [ ] For each format, start playback with the device enabled and confirm audible output and track meter activity.
  Increase Drive and listen for a change, then toggle Live's device activator to compare with the dry clip.
- [ ] Once [#105](https://github.com/pmsorhaindo/ModellingAudioProcessors/issues/105) is present in the tested
  build, open the custom editor in each format. In the dev view, check that the available path, quality, mode
  and filter controls can be changed. Open a fresh instance in the user view, check its defaults and try Drive
  and Output. Record the UI check as pending for builds without the custom editor.

Record the source commit or CI run, Live and macOS versions, and the result for each format.

## Editor (#105)

Michael's choice (22 Nov 2026): a WebView with CHOC first, VSTGUI as the fallback. The keyboard-focus spike was a GO
(Nina's Live 12 run, AU and VST 3; Michael, 2 Dec 2026): [ui/FOCUS_SPIKE.md](ui/FOCUS_SPIKE.md). The v0.1 editor is
one page (`ui/index.html`, `gyre.css`, `gyre.js`, three small textures), from Ohm's mockups:

- **User view** (1000 × 600 at 100 %): VU (output or input; 0 VU = −18 dBFS RMS, a display calibration) and a peak
  ladder, Drive, Character (6AS6 T / P1; P2 is dev only), Bias (6AS6 mA; T never above the 0.5 mA cap), Filter,
  Output, Power (Bypass). Mix is not shown: it is not in the core. The settings popover has Quality, Engine (6AS6 /
  Legacy 12AX7, v0.1 only: with it, Character and Filter are inactive and Bias sets the 12AX7 Rk), window size
  75–200 %, the meter source, the resampler and the reported latency. Defaults are the code defaults
  (`map_params.h`) until #144's presets.
- **Dev view** (1200 × 800): A/B slots, each a full snapshot of every parameter except Bypass. Copy A → B, B → A, swap;
  switching sends the other slot's values as host edits, and the engine rebuilds (valve, quality) and crossfades as
  for any change. The listening slot edits the host; the standby slot edits its snapshot. Rows: valve, mode (P2 badged
  experimental), 6AS6 bias with the T cap, 12AX7 bias, quality, filter, drive, output. Grid current and the resampler
  are shown as fixed in v0.1 (the engine builds grid current on, h = 1, and k140 on the 6AS6 path, the shipped FIR on
  the 12AX7 path; neither is a plugin parameter). WDF, ADAA (#136), level-match, Mix and instant A/B are greyed as
  planned. Cards: input / output levels, solver counters, the running engine (valve, mode, bias, oversampling,
  internal rate, resampler, latency) and the key-focus mode.
- **About**: Gyre MIT, VST 3 SDK MIT, AudioUnitSDK Apache-2.0, CHOC ISC (with its notice).
- A/B slots, notes, the view, zoom and meter source are the page's **UI state**, kept per plugin instance (VST 3
  controller; AU custom property 64106) for as long as it lives, and saved on every change (closing the editor right
  after a change keeps it). They are not in the saved session, so the state
  layout is unchanged.

**Bridge** (`src/ui/map_webui.{h,mm}`, both formats):
- The page is served from memory through choc's `fetchResource` under a private `gyre://` scheme (no `file://`) and
  may not navigate anywhere else. Before its scripts run it gets the parameter table, built from `map_params.h`
  (`src/ui/map_ui_params.h`): ids, ranges, defaults and names cannot drift from the plugin.
- Page edits are host edits: VST 3 `beginEdit` / `performEdit` / `endEdit`, AU gesture events and `AUParameterSet`.
  A **gesture guard** keeps the host's view consistent whatever the page sends: one open gesture at a time, every
  begin has one end on the same id (a begin on another id ends the open one, a set outside a gesture is wrapped in
  its own, stray ends are ignored, a page reload or closing the editor ends the open gesture; the AU view ends it
  while its event listener is still valid). Ids must be integers of the table, checked before any conversion: a
  fraction, NaN, an infinity or a string is dropped, as are values that are NaN or outside [0, 1].
- Host automation and state recall reach the page through `WebEditor::set_param` (relaxed atomics and a dirty mask,
  any thread); a ~30 Hz main-thread timer sends the changes and the latest meter window in one `evaluateJavascript`.
- **Meters.** The engine publishes one snapshot per ~1/30 s window from the audio thread (input / output peak and
  RMS, the running stage's solver counters, the active configuration) through a single-writer seqlock: no
  allocation, lock or syscall (`engine_test` checks it with a reader thread running). The AU's view reads it through
  a custom property (64105); the VST 3 processor sends each new window as read-only, hidden output parameters
  (IDs 100–122, `src/map_meters.h`), which the controller decodes. VU ballistics and the peak hold are in the page.
  Window numbers rise for the engine's whole life (never reused by a reactivation), and releasing the engine
  publishes a last "stopped" snapshot (levels 0, the solver counters kept as last known). The page treats levels as
  live only while new windows arrive (250 ms): when a host stops processing, the needle and the ladder fall to
  silence and the footer says "not processing". The VST 3 values are separate parameters, so a host may deliver one
  window across two editor ticks; the display tolerates a frame that mixes two neighbouring windows.
- **Key focus**: three mitigations, cumulative; mode 3 is the default, selectable in the dev view. (a) keys go to the
  next responder unless a page text input has focus, and Cmd shortcuts are left to the host's menus; (b) the web view
  refuses first responder on clicks, and the first click acts; (c) it takes key focus only while a page text input
  has focus, and hands it back on blur (Esc, a click elsewhere in the page or in the host).
- **Drags live exactly as long as their press** (#105: Bypass → Drive in Live 12 VST 3; the Phase 2 smoke's P3 / P4,
  Drive jumping to 8.00 and the page missing an undo). A knob drag that outlived its press ignored the host's values
  for that control and moved with the next press elsewhere. Now:
  - every press and release in the web view reaches the page before WebKit acts on it (`gyre.nativePress` /
    `gyre.nativeRelease`), and a press while a drag is open ends that drag;
  - an NSEvent local monitor ends a drag on a release the host routed anywhere else in its app;
  - if no release arrives at all, the hardware button state ends it: a dragged event with the button up (Live 12
    VST 3 P3), a move the page gets with `PointerEvent.buttons` up during a press the hardware confirmed (Live 12 hands
    WebKit plain moves no native hook sees, while the editor's timer does not run), or, after ~0.3 s, the timer;
  - a plain mouse move over the web view while a press is open ends it. AppKit sends plain moves only with no button
    down; Live 12 left the hardware state "down" after a lost release. The page also moves a control only on a move
    WebKit got as a dragged event, which the native side announces first (one since the move before). After a press
    ends on a lost release, the page's late edits for that drag are dropped until the page ends it;
  - after every gesture the editor re-sends the host's value, and every tick it polls the host's values, so a host
    change without a notification (an AU host's `AudioUnitSetParameter`, a deferred undo) is shown.
  `map_ui_test` covers these, in both formats:
  - the lost-release and host-undo sequences;
  - the Live 12 VST 3 P3 pattern: dragged events and plain moves after a lost release, also with the hardware state
    latched "down";
  - ten P3 rounds;
  - an AU set with no notification.
- **Diagnostics:** the editor logs gesture begins and ends, and any drag it had to end abnormally, to os_log
  (subsystem `local.map.gyre`): `/usr/bin/log stream --predicate 'subsystem == "local.map.gyre"' --style compact`.
  On request it also logs a rate-limited drag trace while a press is open (`trace native:` / `trace page:` lines). It is
  on while a client streams the subsystem at debug level (`log stream --level debug ...`), or with `MAP_GYRE_TRACE`
  set in the host's environment. The trace logs:
  - the events that reached the editor, with their type;
  - the page's `pointermove` / `mousemove` with `buttons`;
  - the press state and its hardware flag;
  - the hardware button state (`pressedMouseButtons`, `CGEventSourceButtonState`);
  - a fallback held off, or the timer not serviced.

  `ui/FOCUS_SPIKE.md` says how to read it.
- **Objective-C names.** The AU's view classes carry a per-build suffix (`MAP_OBJC_SUFFIX`: version + a token drawn at
  configure time), so two builds in one host process cannot collide. choc names its own runtime classes uniquely.
- **Size.** The page scales to the window (CSS transform, so HiDPI stays vector-sharp) and asks for its view's size at
  the chosen zoom (`IPlugFrame::resizeView`; the AU view's frame). A VST 3 host may resize between 750 × 450 and
  2400 × 1600.
- Right-click › Inspect Element opens Safari's inspector on the page (v0.1 test builds). In a desktop browser the
  page runs against a mock host (`#dev`, `#settings`, `#about` open a view or panel), for review without a DAW.

## Parameters

IDs are what hosts store; 0–4 are the pre-#114 IDs, unchanged, and 5–8 are new (`src/map_params.h`).

| ID | parameter | path | range (default) | what |
|---|---|---|---|---|
| 0 | Drive | both | 0–8 × (1) | linear gain on the input, before the stage (20 ms ramp in the wrapper) |
| 1 | 12AX7 Bias | 12AX7 | 0.5–2.0 × Rk (1) | cathode resistor scale (1.0 = 1.5 kΩ); 20 ms ramp in the core (`set_bias`, #73) |
| 2 | Output | both | 0–4 × (1) | linear gain after the stage (20 ms ramp in the wrapper) |
| 3 | Quality | both | Eco / Standard / HQ (Standard, #143) | 12AX7: 4× / 8× / 16× (`dkcore::ECO`, `STANDARD`, `HQ`). 6AS6: 8× / 8× / 16×: it has no eco (`dk6as6::STANDARD`, `HQ`) |
| 4 | Bypass | both | off / on | wrapper-level, 10 ms crossfade to the dry input delayed by the reported latency (the host's AU bypass property and the VST 3 `kIsBypass` parameter both drive it) |
| 5 | Valve | — | 6AS6 DK / 12AX7 DK (6AS6 DK) | the path ([Valve paths](#valve-paths-114)) |
| 6 | 6AS6 Bias | 6AS6 | 0.1–0.6 mA (0.45) | target DC cathode current (#110); the core solves the Rk that draws it. **T caps it at 0.5 mA**. 20 ms ramp in the core along the mode's bias line (#115) |
| 7 | 6AS6 Mode | 6AS6 | P1 / T / P2 (experimental) (P1) | the Distortion switch (#111); a 27.5 ms one-voice switch in the core: 2.5 ms fade-out into a linear stand-in, 5 ms bridge, 20 ms fade-in (#115) |
| 8 | 6AS6 Filter | 6AS6 | Off / 4k / 7k (Off) | the post-distortion low-pass (#103), 15 ms crossfade in the core |

**Latency: one constant per sample rate**, whatever valve and quality run: **130 samples at 44.1 kHz, 82 elsewhere**
(the 48 kHz-rate geometry), the largest stage latency there (6AS6 HQ). The stages' own latencies are 12AX7 113 / 69
(Eco), 116 / 72 (Standard), 117 / 73 (HQ) (#96) and 6AS6 with its k140 resampler 127 / 79 (Standard, and Eco), 130 /
82 (HQ); the engine delays each stage's output by the difference (an exact integer pad, at most 17 samples, 0.39 ms, for
12AX7 Eco at 44.1 kHz). So no switch ever changes what the host compensates: nothing has to tell the host, nothing can
leave its delay compensation stale, and nothing depends on a host passing a notification on. The pre-#114 12AX7-only
plugin reported the stage's own latency, so its latency grows by that pad.

- **12AX7 Bias range.** The core's reference vectors cover bias 1.0 and 1.5. The range ends 0.5 and 2.0 build a pack and
  solve the DC point (checked in `engine_test`), but have not been validated further. A bias whose build fails is
  never published: the stage keeps its last pack.
- **12AX7 Bias smoothing (#73).** The audio thread passes the target to the running stage once per 256-sample chunk.
  The core ramps there over 20 ms, one exact pack per base sample from its bias line. It does no matrix build, takes
  no lock and allocates nothing, and the worker is not involved. A full-range move steps by at most 1.2e-4 FS at Drive
  8, against 0.108 FS for the old single swap. The circuit's own operating-point transient (a thump) remains: it is
  physical and present in the continuous reference. Details:
  [RESULTS-smoothing.md](../prototypes/fullstage/cpp/RESULTS-smoothing.md).
- **6AS6 Bias and Mode (#115)** move on the audio thread, without the worker; the engine passes the targets to the
  running stages (`dk6as6::LiveStage`, one per channel) once per 256-sample chunk. Details:
  [RESULTS-smoothing-6as6.md](../prototypes/fullstage/cpp/RESULTS-smoothing-6as6.md).
  - *Bias*: the #73 method ported. A 20 ms linear ramp along the mode's bias line, one exact pack per **internal**
    sample (the 6AS6 stage has no cathode bypass capacitor, so Rk is in the signal path), landing on the Rk that draws
    the target current. No matrix build, lock or allocation. A full-range move steps by at most 1.1e-6 FS (limits
    4.69e-6 FS in silence, 3.13e-4 FS with a sine, the #73 ones), against 0.7–1.3 FS for a single swap. The circuit's
    own operating-point transient remains, as on the 12AX7 path.
  - *Mode*: one voice per channel throughout (Michael, PR #161, 1 Dec 2026). The slot's prepared bias lines hold all
    three modes. A switch fades the old mode out over 2.5 ms into a linear stand-in (the input, delayed by the stage's
    latency, times the old mode's least-squares gain; silent instead where that fit is not trustworthy: an input below
    1 mV RMS at the stage, R² < 0.5, or a gain above 20, beyond what the stage can have), re-installs the voice at the
    new mode and the current bias
    (bounded: a pack copy and a few DC solves), runs it 5 ms behind the stand-in, then fades the stand-in into it over
    20 ms. A switch costs no more CPU than the stage: 51–53 % of a 64-sample period in stereo at Standard on this
    repo's M1, against 133–208 % for the first, two-voice design (`map_switch_cpu`).
  - *Mode limits*: a mode switch with a signal has its own, loosened step limit (Michael, 1 Dec 2026): 0.5 V at the
    stage, 7.81e-3 FS here, and 2× below a hard switch. It covers the reported 0.023–0.23 V with 2.2× margin; the
    switch measures 3.4e-4–1.32e-3 FS at Drive 1 here (at least 67.5× below a hard switch). In silence, and for bias,
    filter, Drive and Output, the #73 limits are unchanged. At Drive 8 the new mode's own settling (its ~0.1 s coupling
    and grid-leak states start from rest) differs from "always running" by up to 0.023 FS in worst step: reported,
    not asserted (Michael, 27 Nov 2026).
- **T cap (Michael, #114, 22 Nov 2026).** T's supported envelope ends at 0.5 mA with the grid current
  (`dk6as6::envelope`, PR #128), so in T the plugin builds at most 0.5 mA: a 6AS6 Bias above 0.5 mA in T runs at
  0.5 mA. The parameter keeps its value, so switching back to P1 restores it. Whether the T panel range should be
  narrowed further is #146's open question (Michael's call); it stays 0.5 mA here.
- **P2 is experimental only.** P2 is our hypothesis on the fit's weakest region and is outside every supported
  envelope; the core builds it only with `Settings::experimental`. The plugin labels it "P2 (experimental)" and builds
  it that way; the engine reports `active_experimental()`. P1 is supported over the whole 0.1–0.6 mA range.
- **Grid current** stays on (the core's default hardness, the supported envelope's assumption); it is not a
  parameter.
- **Drive and aliasing.** The Drive ramp multiplies the host-rate input before the stage, so it runs before the
  upsampler. Against the same ramp applied per internal sample after the upsampler, the in-band difference is
  −99.5 dB or less on the 12AX7 path and −107.0 dB or less on the 6AS6 path (`tests/smoothing_test.cpp`; limit −90 dB).

## Default Quality and CPU (#143)

**A new instance opens on the 6AS6 path at Standard (8×)**, P1 0.45 mA, filter off. This is Michael's decision of
27 Nov 2026, and it knowingly trades the #113 inaudibility criterion for CPU.
- At that setting Standard misses the criterion at 8 V drive: by 18.7 dB at 48 kHz and 12.7 dB at 44.1 kHz. At 2 V
  it passes by ≥ 52 dB.
- HQ meets it (+41.7 / +40.8 dB) and stays selectable, but in stereo at 48 kHz it overruns the callback at the
  median on an Apple M1 (measured below).
- These margins are PR #146's sweep on the shipping core, for inputs below 20 kHz. Between 20 kHz and Nyquist, HQ
  fails by up to 76.7 dB, and Standard was not measured there (#147).

**M1 CPU (quiet-window run, 1 Dec 2026).** These are % of one core at 48 kHz, one instance, block 64, at
0.5–8 V peak. Block p50 / p99 are in % of the 1.333 ms callback.
- Harness: the #20 harness (`python3 -m cpp.bench --core 6as6 --flags=-O3 --seconds 2 --reps 11`), two runs that
  agree to within 1.00–1.04×.
- Conditions: near-quiet, not idle. Unneeded apps were closed, while Grok Bot, an Ableton window and system daemons
  stayed up. Load was 2.6–3.9 on 8 cores, and the P-cores ran at 3.06–3.09 GHz against ~3.16 idle.
- The 12AX7 row is the idle 13 Nov record of the same harness (load 1.7). Its core has changed by under 1 % in
  instructions since then.

| path | Standard, stereo | HQ, stereo | HQ, mono |
|---|---|---|---|
| 12AX7 (`StereoStage`, libm) | 19.5–23.7 % | 37.9–41.7 % | not timed apart (≤ HQ stereo, inferred) |
| 6AS6 (two mono stages, libm) | **55–68 %** (p50 53–68 %, p99 75–91 %) | **109–119 %** (p50 106–115 %, p99 137–165 %) | 54–60 % |

So 6AS6 Standard stereo stays inside the 64-sample callback at the block p50 and p99, though its slowest blocks
exceed it. The harness runs at user priority and cannot separate those blocks from preemption. HQ stereo overruns
the callback at the median. All of this is at 48 kHz, under the measured conditions. Live itself was not timed. Michael accepted these near-quiet figures as #143's M1 timing on 1 Dec 2026, "for now";
a clean idle rerun can come later. They time `dk6as6::Stage`. The plugin now runs #161's `LiveStage`, whose own
timing in the same window agrees: 52 % / 104–108 % of the callback at Standard / HQ. #135's opt-in two-lane vector
kernel, merged in #163 but not used by the plugin (libm stays the default), measured 0.50–0.52× of these in the
same window: HQ stereo 54–60 %. The full record, with method, load, spread and the earlier loaded runs, is
`prototypes/fullstage/cpp/m1_timing/README.md`.

The 12AX7 path's mono runs the same `StereoStage` with one signal on both lanes, so it was not timed apart.
`kQualityDefault` and `kValveDefault` (`src/map_params.h`) hold the default, and the engine test checks it. Revisit
it when #135's kernel (or other CPU work) brings 6AS6 HQ stereo clearly under one core.

## Valve paths (#114)

One plugin, one parameter (Valve), as #75's "optional swap-in" and Michael's v0.1 slice ask: not a compile-time or
separate binary. A 12AX7-only build is #145's fallback and is not built here.

**Shared by both paths:** Drive, Output, Quality, Bypass and their ramps; the host full scale ↔ volts map below
(unchanged, the same constants for both); the engine's 256-sample chunking, dry-delay ring and bypass crossfade; the
worker thread and the two-slot switch; latency reporting. **Per path:** the stage objects; 12AX7 Bias (Rk scale) on
the 12AX7 path; 6AS6 Bias (mA), Mode and Filter on the 6AS6 path. A control of the other path is kept but has no
effect: the 12AX7 Rk-scale Bias and the 6AS6 cathode-current Bias are different quantities, so neither is mapped onto
the other.

**The switch.** The engine owns two slots, each holding both kinds of stage, allocated once in the constructor. The
requested configuration is (valve, quality); a 6AS6 slot is built at the requested mode and bias, which then move
live (#115, above). When it differs from the running one, the worker builds the idle slot and publishes it; the audio
thread fades out (5 ms), switches at a block boundary, acknowledges, and fades in (5 ms). That is the existing quality
switch, now carrying a valve change too. The new stage starts from its operating point. Nothing on the audio thread allocates,
locks, waits or makes a syscall: the build runs on the worker; the audio thread only reads relaxed / acquire atomics
and the published slot (`engine_test` counts operator new, and through `tests/rt_hooks.cpp` the libSystem lock,
wait, allocation and common syscall entry points, during every switch; every atomic is checked lock-free at compile
time). A valve or quality switch is not click-free beyond those fades, and the output level changes with the path
(below; #22). Crossfading those too is not in #115's scope.
On the 6AS6 path a change between Eco and Standard builds nothing (both run 8×).

**Saved state and presets.** Every save carries both paths' values, so switching the path and back restores the
same sound, and a session reopens on the path it was saved on.
- VST 3: the pre-#114 layout first (`int32` 1, then the 5 normalized values Drive … Bypass), then the #114 extension
  (`int32` magic `GYR2`, `int32` extension version 1, the 4 values Valve … Filter). A pre-#114 build checks the
  version, reads the 5 values and ignores the rest, so a session saved by this build still opens there with its
  shared and 12AX7 values (rolling back keeps them). A state without the extension is the 12AX7 plugin: it loads on
  the 12AX7 path with the 6AS6 values at their defaults. Another head version, a stream short of its values, or a
  NaN / inf value is refused and nothing changes; a finite value outside 0..1 is clamped.
- VST 3 host values: a NaN / inf normalized value from the host (processor queue or controller) is ignored, so it
  never reaches the saved state or an integer conversion. List parameters (Quality, Valve, Mode, Filter) round a
  normalized value to the nearest entry on both sides: the controller's display uses the processor's
  `index_from_norm` rather than `StringListParameter`'s floor, so the two agree between entries too.
- AU: AUBase's ClassInfo plus a `gyre-state-version` key (a pre-#114 build ignores the key and the IDs it lacks).
  RestoreState first sets every parameter to its default, so a preset defines all of them; a ClassInfo without the key
  is from before #114 and loads on the 12AX7 path (set before AUBase announces the preset); NaN and out-of-range values
  are sanitized (`sanitize_plain`). If AUBase refuses the preset, or throws while decoding it, the previous values come
  back (an RAII scope). Render is the only place that publishes parameters to the engine (and Initialize, before
  prepare), so no older snapshot can overwrite a newer one, and it publishes nothing while a restore runs (a seqlock
  that the same scope always ends).
- AU scheduled parameters (`AudioUnitScheduleParameters`) keep AUBase's slicing: an immediate event takes effect at its
  buffer offset. AUBase's event list is a `std::vector`; Initialize reserves 1024 entries, and an immediate event past
  that in one render cycle is not appended, so the render thread never grows it. It is applied at once and, after the
  render's slices, again unless a queued event of the same parameter has a later offset, so the last value requested
  for each parameter is always the one kept; only its timing is lost (at the latest it takes effect from the next
  render). Ramped events are dropped: the pinned SDK sets nothing for them anyway, but would split slices at them and
  log a warning through `os_log` on the render thread for each slice a ramp covers.
- A new instance starts on the 6AS6 path (Gyre's v1 stage), with each path's defaults. User-view presets are #144.

**Rates the 6AS6 core refuses.** Its post-filter cannot run at an internal rate below about 32 kHz (host rates below
about 4 kHz at Standard; the Steinberg validator activates at 1234.5678 Hz). There the engine runs the 12AX7 path
instead of failing activation (`active_valve()`, `build_status()`); the reported latency is the rate's constant, as
everywhere.

## Host full scale ↔ volts (provisional)

The stage works in volts, and the mapping to digital full scale is still undefined (#22). The wrapper sets it in one
place, `src/map_params.h`:

- **Input:** a host sample of 1.0 (0 dBFS) at Drive 1 is 1.0 V at the stage input. This is the convention
  `demo/render.py` uses for a single render. Drive 8 at 0 dBFS gives 8 V, the demo's "driven" level.
- **Output:** 1/64 of full scale per volt. With that, small signals through the 12AX7 path at Drive = Bias = Output =
  1 come out at about the level they went in. The stage's small-signal gain, measured through the core for this choice
  (1 kHz, 0.05 V peak, Standard, 48 kHz), is 64.5× (36.2 dB).
- **The 6AS6 path uses the same map** (#114 does not invent a new one). Its small-signal gain, measured the same way
  through `dk6as6::Stage` (grid current on, filter off), is 9.8× (19.9 dB) at P1 0.45 mA, 6.9× (16.8 dB) at P1 0.3 mA
  and 12.9× (22.2 dB) at T 0.45 mA. So at the same Output it plays about 14–19 dB quieter than the 12AX7 path at
  small signals. Level matching between the paths belongs with the volts mapping (#22) and the user-mode defaults,
  not here.

Both are placeholders, not a calibration. The mapping is folded into the wrapper's drive and output ramps; the
cores' own drive and output stay 1.0.

## Threads and realtime rules

| call | thread | notes |
|---|---|---|
| `Engine::prepare()` / `release()` | non-RT, never concurrently with `process()` | VST 3 `setActive`, AU `Initialize` / `Cleanup`; prepares at the host's actual sample rate |
| `Engine::set_*()` / `request_reset()` | any, including the audio thread | relaxed atomics; NaN ignored, other values clamped to the range |
| `Engine::process()` | audio thread | no allocation, locks or syscalls (counted in `engine_test`: operator new, and `tests/rt_hooks.cpp`); holds `ScopedFlushDenormals`; works in fixed 256-sample chunks |
| worker thread | the engine's own, started by `prepare()` | polls every 5 ms; builds the idle slot for a quality or valve change (the 12AX7 bias and the 6AS6 bias, mode and filter do not go through it; a 6AS6 slot build includes the three modes' bias lines, about 20 ms on an M1, informal) |

**Quality and valve changes without stopping the host.** `prepare()` of a stage must not run while
that stage is processed, so the engine owns two slots ([Valve paths](#valve-paths-114)). The worker builds the idle one
and publishes it. The audio thread then fades out for 5 ms, switches at a block boundary, acknowledges and fades back
in for 5 ms. The worker reuses a slot only after that acknowledgement. Latency reporting: `kAudioUnitProperty_Latency`
and `getLatencySamples()` return the rate's constant (above), before and after activation, so neither format notifies
the host of anything. The AU tail time and VST 3 `getTailSamples()` follow the running valve.

## Known limits

- A valve or quality switch is a 5 ms fade out / in around a rebuilt stage, and the paths differ in level (#22).
- A 6AS6 Mode switch passes for 27.5 ms through a linear stand-in of the stage, so the distortion of both modes is
  partly missing there (the loosened switch limit, above). At Drive 8 the new mode then settles over ~0.1 s from rest.
  A Mode change during a switch waits for it to finish (at most 27.5 ms).
- The 6AS6 path costs about 2.6× the 12AX7's instructions per sample and has no stereo SIMD kernel (README-6as6.md,
  "CPU"); HQ stereo overruns one Apple M1 core at 48 kHz (109–119 %, p50 106–115 % of a 64-sample callback, quiet-window run), and the default is Standard ([Default Quality and CPU](#default-quality-and-cpu-143)).
- On the 6AS6 path a mono instance runs the left stage only. If a host changes from mono to stereo without
  re-activating, the right stage is reset to the current Mode, Bias and Filter at the first stereo block (#183), so the
  right channel starts from rest there, as after a re-activation, while the left one carries on.
- Sample rates other than 48 kHz are untested against the reference (#74). The plugin prepares at whatever rate the
  host gives. The wrapper's nulls were run at 44.1, 48 and 96 kHz, and the validators process at many more rates;
  neither tells whether the model is accurate there.
- Quality and valve changes reach the stage through the worker. They land about 5 ms (wall clock) plus the build time
  after the parameter changes, also in an offline render that runs faster than real time. The 12AX7 Bias (since #73)
  and the 6AS6 Bias, Mode and Filter (since #115) do not go through the worker: they are sample-aligned and build
  nothing (`engine_test` 4c counts the builds).
- Reported tail: latency + 0.2 s on the 12AX7 path, about 6 × the slowest time constant of its circuit values
  (Ck · Rk = 33 ms); latency + 0.8 s on the 6AS6 path, about 6 × its slowest coupling RC (Cout · (Ra + Rl) =
  100 nF · 1.27 MΩ = 0.127 s, `dk6as6/circuit.py`, inferred values). Provisional choices, not measured decays.
- 32-bit float processing only (`kSample32`); mono → mono and stereo → stereo.

VST is a registered trademark of Steinberg Media Technologies GmbH.
