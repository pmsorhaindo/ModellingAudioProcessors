# plugin/ — AU v2 + VST 3 wrapper of the C++ DK cores (#22, #114)

The first loadable plugin. It wraps two valve stages behind one Valve parameter ([Valve paths](#valve-paths-114)):
the 6AS6 pentode stage `dk6as6::LiveStereoStage` from
[`prototypes/fullstage/cpp/dk6as6_stereo.h`](../prototypes/fullstage/cpp/dk6as6_stereo.h) (Gyre's v1 distortion stage,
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
| `src/map_params.h` | the parameters of both paths, their ranges, the **volts mapping** (the reference level, #181), the saved-state layout |
| `src/map_engine.{h,cpp}` | the realtime engine both formats share: the two paths, smoothing, bypass, the slot switch and the worker thread all engines share |
| `src/map_lines.h` | the 6AS6 bias lines and solved Rk, built once per process and shared read-only by every engine |
| `src/vst3/map_vst3.cpp` | VST 3 processor, controller and factory |
| `src/au/map_au.cpp` | AU v2 effect (`ausdk::AUEffectBase`) |
| `src/*/Info.plist.in` | bundle plists, filled from `map_identity.h` |
| `src/ui/map_webui.{h,mm}` | the web editor both formats share: choc WebView in an NSView, page served from memory, the JS bridge, the key-focus policy (#105) |
| `src/au/map_au_view.mm` | the AU's Cocoa view factory (`kAudioUnitProperty_CocoaUI`) and view; parameters through the AudioUnit API |
| `src/ui/map_ui_params.h` | the parameter table the page gets, built from `map_params.h` |
| `src/map_presets.h` | the factory presets (#144): one table for the AU factory presets, the VST 3 program list and the editor's preset selector |
| `src/map_meters.h` | the meter snapshot, the AU meter / UI-state properties, the VST 3 meter output parameters |
| `ui/` | the page (user and dev views, settings, about), compiled in by `cmake/embed_resources.cmake` |
| `tests/ui_test.mm` | both editors in a test window: page load, the parameter table, the bridge both ways, the gesture guard, NaN / out-of-range from the page, the Bypass → Drive regression, the T cap, A/B, meters end to end, resize, key focus per mitigation mode, UI state across reopen, open / close with dealloc checks |
| `tests/smoothing_test.cpp` | #73 / #115: full-range Drive / Output / Bias moves during a sine and silence on both paths (worst step vs a continuous reference, stated limits), 6AS6 Mode switches, block sizes 16 / 64 / 512, the Drive ramp vs aliasing ([12AX7 results](../prototypes/fullstage/cpp/RESULTS-smoothing.md), [6AS6 results](../prototypes/fullstage/cpp/RESULTS-smoothing-6as6.md)) |
| `tests/engine_test.cpp` | engine tests, both paths: exact null vs each path's core (3 qualities × 44.1 / 48 / 96 kHz, stereo and mono; 6AS6 modes, the T cap, the filter), bypass, live quality / bias / valve / mode / maths switches with no allocation, lock or listed syscall in `process()`, null after a switch, 6AS6 mono → stereo changes without re-activation under both maths settings (#183), NaN / inf input and parameters, saved-state decoding, the shared bias lines (bit-identical to a fresh build, reused and evicted as they should be, bounded, same output whichever engine built them, nothing left when the plugin image is unloaded), the shared worker (one thread for any number of engines, none after the last release, engines created, switched and released on several threads at once, `exit()` while they are: each run checks 100 child processes exit cleanly; a worker thread that cannot be started leaves nothing behind) |
| `tests/unload_module.cpp` | a module with its own copy of the engine, which `engine_test` loads, runs and unloads 100 times (no allocation may be left); a static in it asks for the shared cache from its destructor, after the registry is gone (it must get a cache of its own) |
| `tests/lines_bench.cpp` | `map_lines_bench [--rounds 9] [--engines 50]`: `prepare()` times with and without the shared bias lines (a tool; `run_checks.sh` does not run it) |
| `tests/worker_bench.cpp` | `map_worker_bench [--rounds 9] [--engines 50]`: the worker under load: how long a Quality switch of every engine at once takes to build, and an unrelated engine's `release()` / `prepare()` meanwhile (a tool; `run_checks.sh` does not run it) |
| `tests/rt_hooks.cpp` | test-only dylib linked into the engine test: counts locks, waits, allocations and common syscalls on the audio thread (dyld interposing), and can make thread creation fail |
| `tests/level_vst3.cpp` | #181: both paths' levels through the built VST 3 (small signal, −18 / 0 dBFS, Drive 1 / 4 / 8, 100 Hz–10 kHz); checks the reference level and the defaults' match |
| `tests/null_vst3.cpp`, `tests/null_au.cpp` | offline renders **through the built plugins** (VST 3 hosting classes; AudioComponent API), compared to the direct core of either path; live valve switch; saved state (round trip, pre-#114 and pre-Maths states, refused / sanitized values) |
| `tests/presets_test.mm` | #144: the preset table's rules (Init = the defaults, T cap, P2 only when marked experimental), then each preset through the built plugins: the VST 3 program list and program change (processor state and controller, Quality / Maths / Bypass untouched, no allocation / lock / syscall in `process()`, same-block ordering, NaN), the AU factory presets and PresentPreset (values, listener notifications, refused numbers, scheduled events), and both formats' state round trip through a new instance (VST 3: the program it was saved on, not re-applied; v2 and odd indices) |
| `tests/run_checks.sh` | runs the tests, the Steinberg validator, auval with `--au`, and strictness-10 pluginval when `PLUGINVAL` points to the external executable; in parallel lanes, and with `--au` it installs the AU only after the build's own checks passed |
| `tests/test_run_checks.sh` | `run_checks.sh` on stand-in binaries (no build, nothing installed; run by the CI lint job): every check and its arguments, failures per lane, the install order, lane output on a timeout |
| `install.sh` | installs both macOS bundles for a local smoke test |
| `release/` | the pre-release zip (`package.sh`, also run by the plugin CI job as a check), its `INSTALL.txt`, the release notes, and the publish step (`publish.sh`, tested offline by `test_publish.sh`) (#141) |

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
  `.tar.gz` after downloading to preserve the bundle's executable permissions. The job's build and checks are the
  shared `.github/actions/plugin-build-check`, which re-signs both bundles ad hoc (the VST 3 SDK signs before it
  writes `moduleinfo.json`) and requires `codesign --verify --deep --strict` to pass before the checks run.
- Releases (#141): `.github/workflows/release.yml` runs the same action on a pushed `v*` tag (which must be
  `v` + `MAP_VERSION_STRING`, optionally with a `-suffix`), packages the zip with `release/package.sh` (both bundles,
  the user manual, `release/INSTALL.txt`, the licences) and publishes it with its `.sha256` file as a GitHub
  pre-release with `release/publish.sh`, with `release/release-notes.md` as the notes. It publishes nothing if a
  release for the tag already exists or the tag stops pointing at the built commit. Both requests pin the release to
  the built commit. A failed publish deletes nothing and logs the release it left: delete it under Releases if it is
  still a draft, then re-run.
  `release/test_publish.sh` tests that sequence offline against a stub `gh` (CI job `release publish test`). A
  manual dispatch is a dry run: the same files as a seven-day Actions artifact, and no release.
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
  ladder, Drive, Character (6AS6 T / P1; P2 only from the dev view or its experimental preset), Bias (6AS6 mA; T never above its cap, `kTBiasCapMa`, 0.35 mA since #113), Filter,
  Output, Power (Bypass). Mix is not shown: it is not in the core. The settings popover has Quality, Engine (6AS6 /
  Legacy 12AX7, v0.1 only: with it, Character and Filter are inactive and Bias sets the 12AX7 Rk), window size
  75–200 %, the meter source, the resampler and the reported latency. Defaults are the code defaults
  (`map_params.h`), which are the Init preset. The header's preset bar (#144) names the factory preset the host's
  values match ("Custom" when none does); clicking it opens the preset menu, and the arrows step through the presets.
  A choice goes through the format's own mechanism (`gyre_preset`: the VST 3 program change, the AU's PresentPreset),
  so the plugin applies it and the page only shows the result.
- **Dev view** (1200 × 800): A/B slots, each a full snapshot of every parameter except Bypass. Copy A → B, B → A, swap;
  switching sends the other slot's values as host edits, and the engine rebuilds (valve, quality) and crossfades as
  for any change. The listening slot edits the host; the standby slot edits its snapshot. Rows: valve, mode (P2 badged
  experimental), 6AS6 bias with the T cap, 12AX7 bias, quality, Maths (Fast / Exact, #192), filter, drive, output.
  Quality items show the factor they run at: the 12AX7's fixed 4× / 8× / 16×, the 6AS6 tiers' factor at the host rate
  (#113: 8× / 16× / 32× at 44.1 / 48 kHz, halved per doubling), computed from the cores' constants
  (`ui/map_ui_params.h`), not written in the page. Grid current and the resampler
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
  page runs against a mock host (`#dev`, `#settings`, `#presets`, `#about` open a view or panel), for review without a DAW.

## Parameters

Hosts store parameter IDs. IDs 0–8 are unchanged and Maths is appended at 9 (`src/map_params.h`).

| ID | parameter | path | range (default) | what |
|---|---|---|---|---|
| 0 | Drive | both | 0–8 × (1) | linear gain on the input, before the stage (20 ms ramp in the wrapper) |
| 1 | 12AX7 Bias | 12AX7 | 0.5–2.0 × Rk (1) | cathode resistor scale (1.0 = 1.5 kΩ); 20 ms ramp in the core (`set_bias`, #73) |
| 2 | Output | both | 0–4 × (1) | linear gain after the stage (20 ms ramp in the wrapper) |
| 3 | Quality | both | Eco / Standard / HQ (Standard, #143) | 12AX7: 4× / 8× / 16× at any rate (`dkcore::ECO`, `STANDARD`, `HQ`). 6AS6 (#113): target internal rates, 8× / 16× / 32× at 44.1 / 48 kHz, 4× / 8× / 16× at 88.2 / 96, 2× / 4× / 8× at 176.4 / 192 (`dk6as6::tier_quality`) |
| 4 | Bypass | both | off / on | wrapper-level, 10 ms crossfade to the dry input delayed by the reported latency (the host's AU bypass property and the VST 3 `kIsBypass` parameter both drive it) |
| 5 | Valve | — | 6AS6 DK / 12AX7 DK (6AS6 DK) | the path ([Valve paths](#valve-paths-114)) |
| 6 | 6AS6 Bias | 6AS6 | 0.1–0.6 mA (0.45) | target DC cathode current (#110); the core solves the Rk that draws it. **T caps it at 0.35 mA** (#113). 20 ms ramp in the core along the mode's bias line (#115) |
| 7 | 6AS6 Mode | 6AS6 | P1 / T / P2 (experimental) (P1) | the Distortion switch (#111); a 27.5 ms one-voice switch in the core: 2.5 ms fade-out into a linear stand-in, 5 ms bridge, 20 ms fade-in (#115) |
| 8 | 6AS6 Filter | 6AS6 | Off / 4k / 7k (Off) | the post-distortion low-pass (#103), 15 ms crossfade in the core |
| 9 | 6AS6 Maths | 6AS6 | Fast / Exact (Fast) | vector fast law or per-lane libm, selected at the next engine chunk (#164) |

**Latency: one constant per sample rate**, whatever valve and quality run: **131 samples at 44.1 kHz, 83 at 48 kHz,
82 at 88.2 / 96 kHz, 79 at 176.4 / 192 kHz**, the largest stage latency there (6AS6 HQ). At 44.1 / 48 kHz the stages'
own latencies are 12AX7 113 / 69 (Eco), 116 / 72 (Standard), 117 / 73 (HQ) (#96) and 6AS6 with its k140 resampler
127 / 79 (Eco 8×), 130 / 82 (Standard 16×), 131 / 83 (HQ 32×; #113 added one half-band stage, +1 sample); the engine
delays each stage's output by the difference (an exact integer pad, at most 18 samples, 0.41 ms, for 12AX7 Eco at
44.1 kHz). So no switch ever changes what the host compensates: nothing has to tell the host, nothing can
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
- **6AS6 Maths (#164)** selects the valve law for both channels. Fast uses vector maths in the two-lane Newton
  solver. Exact uses scalar libm on each lane, as in the mono reference. Both use the same libm DC solve. Automation
  changes only the next solve and preserves capacitor, filter, resampler and bridge histories, including any
  switch or ramp in progress. There is no worker build, muted interval or latency change. Select Exact from the
  start of a render for reference parity. Switching to it mid-render retains the prior Fast history.
- **6AS6 Bias and Mode (#115)** move on the audio thread, without the worker; the engine passes the targets to the
  running `dk6as6::LiveStereoStage` once per 256-sample chunk. Details:
  [RESULTS-smoothing-6as6.md](../prototypes/fullstage/cpp/RESULTS-smoothing-6as6.md).
  - *Bias*: the #73 method ported. A 20 ms linear ramp along the mode's bias line, one exact pack per **internal**
    sample (the 6AS6 stage has no cathode bypass capacitor, so Rk is in the signal path), landing on the Rk that draws
    the target current. No matrix build, lock or allocation. A full-range move steps by at most 7.3e-6 FS (limits
    3.07e-5 FS in silence, 2.05e-3 FS with a sine: the #73 limits, 0.3 mV and 20 mV at the stage output, through this
    path's output map since #181), against 4.6–8.4 FS for a single swap. The circuit's own operating-point transient
    remains, as on the 12AX7 path. (Before #181, at 1/64 FS per volt: 1.1e-6 FS, limits 4.69e-6 / 3.13e-4 FS; every
    6AS6 figure in FS here scales by 64 / 9.772, +16.3 dB, so the margins are unchanged.)
  - *Mode*: one voice per channel throughout (Michael, PR #161, 1 Dec 2026). The slot's prepared bias lines hold all
    three modes. A switch fades the old mode out over 2.5 ms into a linear stand-in (the input, delayed by the stage's
    latency, times the old mode's least-squares gain; silent instead where that fit is not trustworthy: an input below
    1 mV RMS at the stage, R² < 0.5, or a gain above 20, beyond what the stage can have), re-installs the voice at the
    new mode and the current bias
    (bounded: a pack copy and a few DC solves), runs it 5 ms behind the stand-in, then fades the stand-in into it over
    20 ms. For steady and switching costs on the M1, see the
    [live stereo measurements](../prototypes/fullstage/cpp/RESULTS-cpu-6as6.md#live-stereo-in-gyre-164).
  - *Mode limits*: a mode switch with a signal has its own, loosened step limit (Michael, 1 Dec 2026): 0.5 V at the
    stage, 5.12e-2 FS here (#181's output map), and 2× below a hard switch. It covers the reported 0.023–0.23 V with
    2.2× margin; the switch measures 2.2e-3–8.7e-3 FS at Drive 1 here (at least 67.5× below a hard switch). In silence,
    and for bias, filter, Drive and Output, the #73 limits are unchanged. At Drive 8 the new mode's own settling (its
    ~0.1 s coupling and grid-leak states start from rest) differs from "always running" by up to 0.155 FS in worst step: reported,
    not asserted (Michael, 27 Nov 2026).
- **T cap (Michael, #113, 25 Dec 2026; 0.5 mA before, #114).** T's supported envelope ends at 0.35 mA with the grid
  current (`dk6as6::envelope`): above it Standard (16×) fails the inaudibility criterion at 8 V
  (`prototypes/fullstage/dk6as6/RESULTS.md`, "Quality tiers (#113)"). So in T the plugin builds at most 0.35 mA: a
  6AS6 Bias above 0.35 mA in T runs at 0.35 mA. The parameter keeps its value, so switching back to P1 restores it.
- **P2 is experimental only.** P2 is our hypothesis on the fit's weakest region and is outside every supported
  envelope; the core builds it only with `Settings::experimental`. The plugin labels it "P2 (experimental)" and builds
  it that way; the engine reports `active_experimental()`. P1 is supported over the whole 0.1–0.6 mA range.
- **Grid current** stays on (the core's default hardness, the supported envelope's assumption); it is not a
  parameter.
- **Drive and aliasing.** The Drive ramp multiplies the host-rate input before the stage, so it runs before the
  upsampler. Against the same ramp applied per internal sample after the upsampler, the in-band difference is
  −99.5 dB or less on the 12AX7 path and −107.0 dB or less on the 6AS6 path (`tests/smoothing_test.cpp`; limit −90 dB).

## Default Quality and CPU (#143)

**A new instance opens on the 6AS6 path at Standard**, P1 0.45 mA, filter off, Fast maths. Standard is Michael's
choice of default (#143, 27 Nov 2026). Since #113 (Michael, 25 Dec 2026) the 6AS6 qualities are target internal rates
(the table above), each with its own aliasing bar for inputs below 20 kHz, measured on the C++ core at 44.1 and
48 kHz over the supported envelope (P1 0.1–0.6 mA, T 0.1–0.35 mA, filter off / 4k / 7k, 2 and 8 V; 88.2–192 kHz
spot-checked; unlisted rates from 44.1 to 48 kHz measured, no claim below 44.1 kHz, #214;
`prototypes/fullstage/dk6as6/RESULTS.md`, "Quality tiers (#113)"; CI: `aliasing (6as6 C++ core, …)`):
- **Eco, 8×**: a 1.5 dB regression ratchet on its measured margins only; it does not meet the inaudibility criterion.
- **Standard, 16×** (the default): meets the criterion everywhere in that envelope.
- **HQ, 32×**: meets it with ≥ +18.46 dB to spare on #113's tone grid (`GRID_HZ`, 29 tones from 1,037 to 19,997 Hz),
  which is the decision's +18.5 dB read at one decimal (Michael, PR #213, 27 Dec 2026). Above the grid's top tone it
  is not claimed: at 44.1 kHz, 19,999 Hz reads +18.33 dB; Michael kept the claim to the grid and k140 as is (#217,
  29 Dec 2026). A render tier: about twice Standard's CPU.
- Inputs between 20 kHz and Nyquist are #147, tracked separately.
Before #113 the default ran 8× (now Eco's factor), so the default's CPU has about doubled: in the CPU records below,
"Standard" is 8× (today's Eco) and "HQ" 16× (today's Standard). **Per tier (26 Dec 2026, M1, 48 kHz, stereo Fast,
block 64, unpaced, load 4.0–4.4):** Eco 27%, Standard 55%, HQ 109% of the callback in steady state; HQ overran every
call, so it is for renders ([record](../prototypes/fullstage/cpp/RESULTS-cpu-6as6.md#the-113-quality-tiers-26-dec-2026)).

**M1 live stereo (#164, 22 Dec 2026).** Fast used 33–35% of the 64-frame callback at Standard and 70% at HQ
in steady state (median, 48 kHz). With simultaneous mode and bias changes the medians rose to 43% and 86–87%.
Exact used 54% at Standard and 109% at HQ in steady state. Exact HQ exceeded the callback budget.
See [method and overruns](../prototypes/fullstage/cpp/RESULTS-cpu-6as6.md#live-stereo-in-gyre-164).
That run was heavily loaded (load average 90.8–98.7). **Idle rerun (#194, 26 Dec 2026, load 1.5–1.8)**, unpaced at
full clock (3.15–3.22 GHz): Fast 26% at Standard and 52% at HQ in steady state, 32% and 65% with a mode switch and
a bias ramp; Exact 40% and 81–82%, 45–46% and 90–92% (HQ Exact overran in 1–10 of 630 switching calls). The paced
`--rt` method does not repeat idle: the thread then ran at 1.06–3.07 GHz and the median call filled 75–93% of
the period whatever its work, so those times measure the clock. See [the idle rerun](../prototypes/fullstage/cpp/RESULTS-cpu-6as6.md#idle-rerun-26-dec-2026-194).

**Earlier M1 CPU baseline (quiet-window run, 1 Dec 2026).** These are % of one core at 48 kHz, one instance, block 64, at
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

The table records the earlier two-mono baseline. The [full record](../prototypes/fullstage/cpp/m1_timing/README.md)
includes load and spread. For the current engine, see [live stereo in Gyre](../prototypes/fullstage/cpp/RESULTS-cpu-6as6.md#live-stereo-in-gyre-164).
The 12AX7 path's mono runs the same `StereoStage` with one signal on both lanes.

## Valve paths (#114)

One plugin, one parameter (Valve), as #75's "optional swap-in" and Michael's v0.1 slice ask: not a compile-time or
separate binary. A 12AX7-only build is #145's fallback and is not built here.

**Shared by both paths:** Drive, Output, Quality, Bypass and their ramps; the host full scale → volts input map
([below](#host-full-scale--volts-the-reference-level-181)); the engine's 256-sample chunking, dry-delay ring and bypass crossfade; the
worker thread and the two-slot switch; latency reporting. **Per path:** the stage objects; the volts → full scale
output map (#181, below), which the Output gain lands on at the switch's silent point; 12AX7 Bias (Rk scale) on
the 12AX7 path; 6AS6 Bias (mA), Mode, Filter and Maths on the 6AS6 path. A control of the other path is kept but has no
effect: the 12AX7 Rk-scale Bias and the 6AS6 cathode-current Bias are different quantities, so neither is mapped onto
the other.

**The switch.** The engine owns two slots, each holding both kinds of stage, allocated once in the constructor (the
6AS6 bias lines they run on are shared by every engine in the process, `src/map_lines.h`). The
requested configuration is (valve, quality); a 6AS6 slot is built at the requested mode and bias, which then move
live (#115, above). When it differs from the running one, the worker builds the idle slot and publishes it; the audio
thread fades out (5 ms), switches at a block boundary, acknowledges, and fades in (5 ms). That is the existing quality
switch, now carrying a valve change too. The new stage starts from its operating point. Nothing on the audio thread allocates,
locks, waits or makes a syscall: the build runs on the worker; the audio thread only reads relaxed / acquire atomics
and the published slot (`engine_test` counts operator new, and through `tests/rt_hooks.cpp` the libSystem lock,
wait, allocation and common syscall entry points, during every switch; every atomic is checked lock-free at compile
time). A valve or quality switch is not click-free beyond those fades. At the defaults both paths play small signals
at the same level (#181, below); away from them the level changes with the path's own gain. Crossfading those too is
not in #115's scope.
On the 6AS6 path every quality change builds (since #113 Eco, Standard and HQ run different factors).


**Saved state and presets.** Every save carries both paths' values, so switching the path and back restores the
same sound, and a session reopens on the path it was saved on.
- VST 3: the pre-#114 layout first (`int32` 1, then the 5 normalized values Drive … Bypass), then the #114 extension
  (`int32` magic `GYR2`, `int32` extension version 3, the 5 values Valve … Maths, then the factory preset last
  selected as a plain index, #144). An extension version 1 loads its four values through Filter and defaults Maths to
  Fast; a version 2 has no preset index and loads on Init. A pre-#114 build checks the
  version, reads the 5 values and ignores the rest, so a session saved by this build still opens there with its
  shared and 12AX7 values (rolling back keeps them). A state without the extension is the 12AX7 plugin: it loads on
  the 12AX7 path with the 6AS6 values at their defaults. Another head version, a stream short of its values, or a
  NaN / inf value is refused and nothing changes; a finite value outside 0..1 is clamped.
- VST 3 host values: a NaN / inf normalized value from the host (processor queue or controller) is ignored, so it
  never reaches the saved state or an integer conversion. List parameters (Quality, Valve, Mode, Filter, Maths) round a
  normalized value to the nearest entry on both sides: the controller's display uses the processor's
  `index_from_norm` rather than `StringListParameter`'s floor, so the two agree between entries too.
- AU: AUBase's ClassInfo plus a `gyre-state-version` key (now 3). Older presets without ID 9 load Fast.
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
- A new instance starts on the 6AS6 path (Gyre's v1 stage), with each path's defaults: the Init preset.

**Factory presets (#144).** `src/map_presets.h` holds them, for both formats and the editor; the user manual lists
them (`docs/gyre-user-manual.md`, "Presets"). A preset sets the sound (Valve, both paths' Bias, Mode, Filter, Drive,
Output; the inactive path at its defaults) and leaves Quality, 6AS6 Maths and Bypass as they are. Preset 0, Init, is
every default (the #143 pick, 6AS6 Standard). The others are the user manual's suggested starting points (#185), taken
unchanged: not a measured or listening-test voicing. T stays at or below its 0.35 mA cap, and P2 appears only in the
one preset marked experimental.
- VST 3: the controller is an `EditControllerEx1`; the root unit has one program list, "Factory Presets", and its
  program-change parameter (ID 1000, `kIsProgramChange`, after the meters so earlier parameters keep their indices).
  The parameter is not automatable: its normalized value maps to a program through the list's length, so a recorded
  value would select a different preset once one is appended (PR #216 review). Automation records the values.
  Selecting a program, in the host or the editor, applies it on both sides: the processor sets the preset's values in
  `process()` through the same `apply()` as any parameter change (atomics, one block), and the controller sets its own
  copies and sends `kParamValuesChanged`. In a block with both, a parameter change before the program change's sample
  offset loses to the preset and one at or after it wins. The saved state carries the program last selected as a
  plain index (extension v3), which does not depend on the list's length: a reopened session shows the program it was
  saved on, and the controller restores it as a label without applying the preset over the saved values. An index
  this build does not have reads as Init; a NaN one is refused. A pre-#144 build reads the v3 state's values and
  ignores the index. A host may save (`getState`, UI thread) while `process()` runs: the processor's parameter
  writes (each block's changes in `process()`, and `setState`) are bracketed by a lock-free writer count and version,
  and `getState` re-reads until no writer was inside, so a save holds a whole preset and its index, never half of a
  program change. The writers themselves take one writer slot (an atomic compare-and-swap), so a restore and a
  block's changes never interleave: `setState` waits for the slot on the UI thread (at most one block's changes),
  and `process()` never waits. If a restore holds the slot, the block's changes are kept in a fixed-size pending set
  and applied at the next block, after the restore they followed (`setProcessing` applies any left). The deferred
  changes carry that restore's ticket (the slot's value names the restore holding it): if a newer restore has
  completed by the next block, it was the later complete operation, so it wins and the deferred changes are dropped.
  PR #216 reviews; `map_presets_test` saves, and saves while restoring, on other threads during millions of program
  changes, and checks that a change deferred during one restore is never replayed over a newer completed one.
- AU: `kAudioUnitProperty_FactoryPresets` lists them; a new instance's present preset is 0, Init. Setting
  `kAudioUnitProperty_PresentPreset` sets the preset's values inside the same seqlock as a restore (render takes all of
  them or none), makes it the present preset and notifies the parameter listeners. AUBase saves the preset's name in
  ClassInfo; the ClassInfo layout is otherwise unchanged. A preset counts as a host write for scheduled parameters:
  an event already queued for the coming render still applies at its offset after the preset, and a request from
  before the preset that `settle()` would apply later (past the render's length) does not (`map_presets_test`).

**Rates the 6AS6 core refuses.** Its post-filter cannot run at an internal rate below about 32 kHz (host rates below
about 1 kHz since #113, where every tier is clamped to 32×; the Steinberg validator's 1234.5678 Hz now builds the 6AS6
path at 32×, and 900 Hz does not). There the engine runs the 12AX7 path
instead of failing activation (`active_valve()`, `build_status()`); the reported latency is the rate's constant, as
everywhere.

## Host full scale ↔ volts: the reference level (#181)

The stages work in volts. [`src/map_params.h`](src/map_params.h) is the one place that maps host full scale to them,
and [`tests/level_vst3.cpp`](tests/level_vst3.cpp) (`map_level_vst3`, run by `run_checks.sh`) measures and checks the
result through the built VST 3. Every level below was measured that way: Standard quality, 48 kHz, Drive = Output = 1
unless stated, filter off, a 1 kHz sine unless stated, 1 s of settling then 0.25 s measured, on an Apple M1 on
17 Dec 2026 (`map_level_vst3 --report`). Levels are dBFS for a sine (AES17: a full-scale sine is 0 dBFS); a gain is the
output's fundamental over the input's. None of this is a calibration to hardware: no hardware level was measured.

**Input, both paths (unchanged since #22).** 0 dBFS at Drive 1 is 1.0 V peak at the stage input, and Drive scales it:
Drive 8 at 0 dBFS is 8 V, the demo's "driven" level (`demo/render.py`'s convention for a single render). So a sine at
−18 dBFS is 0.126 V peak at Drive 1 and 1.0 V at Drive 8.
- Why keep it: the plugin's records are stated at these stage volts. The #113 aliasing criterion at 2 V and 8 V and
  #143's default-quality decision on it, the smoothing limits (#73, #115) and the M1 CPU timing at 0.5–8 V would all
  move with a new input map.
- At Drive 1 both stages stay close to linear up to 0 dBFS (below). Drive is where the amount of distortion is chosen.
- The stage input is the valve's grid. The hardware's own input and drive stages in front of it are not modelled, so
  there is no line level to calibrate it to.

**Output, per path (#181).** Each path's map makes small signals at Drive = Output = 1 and the path's default setting
leave at the level they came in. So the two paths play at the same level there, and switching the plugin in or out
(Bypass, or the host's device switch) leaves the level where it was.

| path | full scale per volt at the stage output | where it comes from |
|---|---|---|
| 12AX7 | 1/64 (unchanged, #22) | its small-signal gain at Bias 1.0 is 64.51× (36.19 dB), so the path plays at +0.07 dB |
| 6AS6 | **1/9.772** (was 1/64) | the 12AX7 map × 64.51 / 9.850, where 9.850× (19.87 dB) is the 6AS6 small-signal gain at P1 0.45 mA, grid current on, filter off. It plays at the 12AX7's level: +0.07 dB |

Levels at the small-signal level, 0.05 V peak at the stage (−26.0 dBFS in), 1 kHz, before and after #181:

| setting | stage gain | before | after | after, re the 12AX7 path |
|---|---|---|---|---|
| 12AX7, Bias 1.0 (default) | 64.51× | +0.07 dB | +0.07 dB | 0 |
| 6AS6 P1 0.3 mA | 6.887× | −19.36 dB | −3.04 dB | −3.11 dB |
| 6AS6 P1 0.45 mA (default) | 9.850× | −16.26 dB | +0.07 dB | 0.00 dB |
| 6AS6 T 0.35 mA (the T cap since #113) | 9.122× | — | −0.60 dB | −0.67 dB |
| 6AS6 P2 0.45 mA (experimental) | 0.882× | −37.21 dB | −20.89 dB | −20.96 dB |

- **Tolerance.** The two defaults match within 0.1 dB, and each plays at unity within 0.1 dB. `map_level_vst3` checks
  both, at the small-signal calibration point above, and measures 0.000 dB and +0.069 dB. `engine_test` checks the
  same unity within 0.25 dB in the engine. After a live valve switch it checks that the level 10–20 ms after the
  adoption (the 5 ms fade-in is over) is within 0.5 dB of the level 0.3 s later: measured +0.069 / +0.070 dB in
  both windows, both directions. Without the snap at the switch it reads −1.9 dB (to 6AS6) and +8.2 dB (to 12AX7)
  there. **Michael's decision (PR #188, 17 Dec 2026):** keep this small-signal match at the defaults, the 1/9.772 map
  and the 0.1 dB tolerance; leave the other biases and modes uncompensated; trim heavy drive with Output (later with
  #144's user-view defaults). His listening check of the chosen level is still to come; its result goes on #181.
- **Other biases and modes are not compensated.** They keep the stage's own gain change: −3.1 dB (P1 0.3 mA) to
  −0.7 dB (T at its 0.35 mA cap) against the 12AX7 path, and P2 about 21 dB below (the quiet mode, as documented:
  [dk6as6/RESULTS.md](../prototypes/fullstage/dk6as6/RESULTS.md)). Bias and Mode change the circuit's gain, and that is
  part of what those controls do. Compensating them would also need gain changes timed to the core's 20 ms bias ramp
  and 27.5 ms mode switch, which is a change to the DSP and is not done here.
- **Frequency.** At the small-signal level the 6AS6 path (filter off) is flat at 100 Hz, 1 kHz and 10 kHz within
  0.01 dB. The 12AX7 path is +0.01 dB at 100 Hz, +0.07 dB at 1 kHz and −1.65 dB at 10 kHz, which is its own response.
- **Drive 1, larger inputs.** At −18 dBFS both defaults are still at +0.07 dB (0.00 dB apart). At 0 dBFS (1 V) the
  12AX7 path starts to compress: −0.15 dB against the 6AS6 default's +0.05 dB, a 0.20 dB gap. That is outside the
  0.1 dB tolerance, which applies at the small-signal calibration point only.

**Driven, the paths part.** The two stages compress differently. At 8 V the 12AX7 stage's gain is 22.1 dB, 14 dB
below its small-signal gain. The 6AS6 stage at P1 0.45 mA is at 18.1 dB, only 1.7 dB below its own. So, with the same
small-signal level, the 6AS6 path is 11 dB louder at Drive 8 and goes above full scale. Output RMS for a 0 dBFS
1 kHz input (sample peak in brackets), after #181:

| setting | Drive 1 | Drive 4 | Drive 8 |
|---|---|---|---|
| 12AX7, Bias 1.0 | −0.14 dBFS (+0.12) | +4.97 dBFS (+5.70) | +5.36 dBFS (+6.64) |
| 6AS6 P1 0.3 mA | −3.05 dBFS | +8.81 dBFS | +13.81 dBFS |
| 6AS6 P1 0.45 mA | +0.05 dBFS (+0.12) | +11.81 dBFS (+11.94) | +16.41 dBFS (+15.89) |
| 6AS6 T 0.35 mA (cap) | −0.60 dBFS | +11.42 dBFS | +17.29 dBFS |
| 6AS6 P2 0.45 mA (experimental) | −19.11 dBFS | −0.40 dBFS | +5.37 dBFS |

Before #181 the 6AS6 default at Drive 8 was at +0.09 dBFS. The output is float and carries levels above full scale,
but the host's meters show them as over, and a hard limit after the plugin clips them. Lower Output when driving
the 6AS6 path: Output 0.15 is −16.5 dB.

**#113 (PR #213, merged with this on 27 Dec 2026):** T caps at 0.35 mA, so `map_level_vst3`'s T row now asks for
0.35 mA (it used to ask for 0.45 mA; the plugin builds the cap either way and reads the same). Its rows are measured
through the built VST 3 at the new Standard (16× at 48 kHz). Every other row reads as before to 0.01 dB (defaults
+0.069 dB, 0.000 dB apart), so the 1/9.772 map holds at 16×. T 0.35 mA has no pre-#181 ("before") measurement.

**Re-measured after #164** (PR #192, the live 6AS6 stereo stage, with 6AS6 Maths at its default, Fast) on
27 Dec 2026, by the same method: every level above is unchanged to 0.01 dB (defaults +0.069 dB, 0.000 dB apart;
6AS6 default at Drive 8 +16.41 dBFS RMS). **Re-measure** after any change to a core's gain. Run
`plugin/build/bin/Release/map_level_vst3 --report`, set `kFullScalePerVolt6AS6` from the new stage gains, and update
this section. The user-view defaults and presets (#144) are set after this choice. The map is folded into the
wrapper's drive and output ramps, and the cores' own drive and output stay 1.0. A valve switch lands the Output gain
on the new path's map while the switch is faded out, so the new path fades in at its own level.

## Threads and realtime rules

| call | thread | notes |
|---|---|---|
| `Engine::prepare()` / `release()` | non-RT, never concurrently with `process()` | VST 3 `setActive`, AU `Initialize` / `Cleanup`; prepares at the host's actual sample rate |
| `Engine::set_*()` / `request_reset()` | any, including the audio thread | relaxed atomics; NaN ignored, other values clamped to the range |
| `Engine::process()` | audio thread | no allocation, locks or syscalls (counted in `engine_test`: operator new, and `tests/rt_hooks.cpp`); holds `ScopedFlushDenormals`; works in fixed 256-sample chunks |
| worker thread | one for all engines of the plugin image (an AU and a VST 3 have their own), started by the first `prepare()`, joined by the last `release()`; never destroyed, so nothing of it but its static storage is left once the last engine is released | polls the prepared engines one at a time, then waits 5 ms, so a round starts 5 ms after the previous one ended, builds included (at idle a round every 6 ms on an M1, with the system's timer coalescing); `prepare()` and `release()` wait for their own engine's poll, if one runs, not for the others' builds. Builds of different engines run one after another: with 50 engines switching Quality at once, `map_worker_bench` measured the last built 10.9 ms after the switch (7.5 ms with one thread per engine) and an unrelated engine's `release()` under 0.01 ms meanwhile (PR #204, M1, informal). It builds the idle slot for a quality or valve change (the 12AX7 bias and the 6AS6 bias, mode and filter do not go through it). A 6AS6 build's cost depends on the plugin image's shared cache (`src/map_lines.h`: one per loaded AU or VST 3 image, alive while any of its engines is). `prepare()` at 48 kHz on an M1, informal, medians of 9 rounds of `map_lines_bench` (built with the plugin; each round starts with no engine, so no cache): 10.2 ms for the first engine (it solves the three modes' lines and the Rk); 0.10 ms for another at the same rate and bias (both from the cache); 0.53 ms at another bias (an Rk miss: it solves the Rk); 0.59 ms at another internal rate (the lines' DC part copied, the Rk reused); 15 ms for 50 engines one after another |

**Quality and valve changes without stopping the host.** `prepare()` of a stage must not run while
that stage is processed, so the engine owns two slots ([Valve paths](#valve-paths-114)). The worker builds the idle one
and publishes it. The audio thread then fades out for 5 ms, switches at a block boundary, acknowledges and fades back
in for 5 ms. The worker reuses a slot only after that acknowledgement. Latency reporting: `kAudioUnitProperty_Latency`
and `getLatencySamples()` return the rate's constant (above), before and after activation, so neither format notifies
the host of anything. The AU tail time and VST 3 `getTailSamples()` follow the running valve.

## Sleep on silence

A stage whose input is exactly zero settles to a constant output and then computes that constant at 60–75 % of its
playing cost. The engine stops running it, and holds its last output, once the driven input has been exactly 0 and the
stage's output has stayed within a band of 1e-8 V (at Output 1: 1.0e-9 FS, -180 dBFS, on the 6AS6 path; 1.6e-10 FS,
-196 dBFS, on the 12AX7 path) for 0.1 s (below about 2.6 kHz, for the longer time an input sample takes to leave the
oversampling filters: twice the latency, plus two samples), with no reset, slot switch, channel-count change or stage
parameter change (12AX7 Bias; 6AS6 Bias, Mode, Filter, Maths) in that time. After loud material that takes about 2–3 s
of silence on the 6AS6 path. The state is kept, so the first chunk with input, or with any such change, carries on from
it. Bypass does not matter: a bypassed instance sleeps in silence too, and runs its
stage when there is input, as before.

This is not bit-exact and cannot be: about half the settings never reach a bitwise fixed point (they dither around
1e-10 V). Against an engine that never sleeps (the same engine fed 1e-30 instead of 0), at Drive 8, over both valves,
every quality, every 6AS6 mode with both Maths settings, and three bias points at 44.1–192 kHz (252 settings), the
largest difference is 8.2e-10 FS (-182 dBFS) during silence on the 6AS6 path (3.5e-12 FS on the 12AX7 path). After it,
a sample differs by at most one float step of its own value plus 8.2e-10 FS (largest 4.8e-07 FS, one step at 4–8 FS)
(`engine_test` section 15 guards a subset). It lowers the average load of a session, not the worst callback: when every
instance plays, nothing sleeps.

## Known limits

- A valve or quality switch is a 5 ms fade out / in around a rebuilt stage. The paths are level-matched at small
  signals at their defaults only; driven, and at other biases and modes, they differ (#181, [below](#host-full-scale--volts-the-reference-level-181)).
- A 6AS6 Mode switch passes for 27.5 ms through a linear stand-in of the stage, so the distortion of both modes is
  partly missing there (the loosened switch limit, above). At Drive 8 the new mode then settles over ~0.1 s from rest.
  A Mode change during a switch waits for it to finish (at most 27.5 ms).
- On the 6AS6 path a mono instance runs the left stage only. If a host changes from mono to stereo without
  re-activating, the right stage is reset to the current Mode, Bias and Filter at the first stereo block (#183), so the
  right channel starts from rest while the left one carries on. If their mode or bias clocks differ, the two mono
  voices run independently until both have settled. The next sub-block then shares the SIMD kernel again.
- Sample rates other than 48 kHz are untested against the reference (#74). The plugin prepares at whatever rate the
  host gives. The wrapper's nulls were run at 44.1, 48 and 96 kHz, and the validators process at many more rates;
  neither tells whether the model is accurate there.
- Quality and valve changes reach the stage through the worker. They land about 5 ms (wall clock) plus the build time
  after the parameter changes, also in an offline render that runs faster than real time. The 12AX7 Bias (since #73)
  and the 6AS6 Bias, Mode, Filter and Maths do not go through the worker: they are sample-aligned and build
  nothing (`engine_test` 4c counts the builds).
- Reported tail: latency + 0.2 s on the 12AX7 path, about 6 × the slowest time constant of its circuit values
  (Ck · Rk = 33 ms); latency + 0.8 s on the 6AS6 path, about 6 × its slowest coupling RC (Cout · (Ra + Rl) =
  100 nF · 1.27 MΩ = 0.127 s, `dk6as6/circuit.py`, inferred values). Provisional choices, not measured decays.
- 32-bit float processing only (`kSample32`); mono → mono and stereo → stereo.

VST is a registered trademark of Steinberg Media Technologies GmbH.
