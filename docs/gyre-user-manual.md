# Gyre v0.1 — User Manual & Quick Start

Gyre is a macOS Audio Unit (AU v2) and VST® 3 valve saturator plugin, **inspired by** classic valve distortion hardware.

> **Test release note (v0.1):** Gyre is not an emulation or copy of any commercial product, and nothing in it is
> measured from or calibrated to a hardware unit. **Gyre** is a working name for this v0.1 test build. Supported formats
> are macOS (`arm64` / `x86_64` universal, macOS 11.0 or later), AU v2 and VST 3, mono and stereo (32-bit float).
> Ableton Live is the primary v0.1 test host.

---

## Quick Start

### 1. Install (macOS)

Quit your DAW before installing.

- **From a GitHub pre-release:** Download the `.zip` and its `.sha256` file and follow `INSTALL.txt` in the zip
  (checksum, install folders, and macOS Gatekeeper for these ad-hoc signed, non-notarised builds).
- **From a CI test-build archive:** Extract `Gyre.vst3.tar.gz` and `Gyre.component.tar.gz` (for example with `tar -xzf`
  or Archive Utility so bundle executable permissions are preserved), then either:
  - run the installer from a repository checkout:
    ```bash
    plugin/install.sh /path/to/Gyre.vst3 /path/to/Gyre.component
    ```
  - or copy `Gyre.vst3` into `~/Library/Audio/Plug-Ins/VST3/` and `Gyre.component` into
    `~/Library/Audio/Plug-Ins/Components/`.
- **From a local source build:** Run `plugin/install.sh` (or `plugin/install.sh /path/to/build`).

Test builds use ad-hoc signatures (not Developer ID signed or notarised) and install only into your user
`~/Library/Audio/Plug-Ins/` folders. No `sudo` is needed.

### 2. Load in a host

1. Launch your DAW.
2. In **Ableton Live**: open **Settings → Plug-Ins**, enable **Use Audio Units v2** and/or **Use VST3 Plug-In System
   Folders** (this also scans your user `~/Library/Audio/Plug-Ins/VST3/` folder), and click **Rescan**. If Gyre does
   not appear, hold **Option** and click **Rescan** for a full scan.
3. Find **Gyre** under **Audio Units** or **VST3** (`MAP project` / Distortion) and place it on an audio track with a
   looping clip playing (drums, bass, guitar, or a synth work well). Builds without the #105 custom editor open in your
   host's generic parameter interface with all nine controls listed directly.

### 3. Starting configuration & presets

Every new instance opens on the **`Init`** factory preset, which is the initial parameter configuration (the code
defaults): `6AS6 DK`, `P1`, `0.450 mA`, Filter `Off`, Drive `1.00×`, Output `1.00×`, Quality `Standard`, Bypass
`Off`. Six factory presets come with Gyre (see [Presets](#presets) below). Pick one from your host's preset menu (AU
factory presets, or the VST 3 program list "Factory Presets") or from the preset bar at the top of the custom editor,
or recall a preset you have saved in your DAW.

### 4. First three things to try

1. **Drive vs. Output and Bypass:** With audio looping, sweep **Drive** from `1.00×` up to `4.00×`–`6.00×` while
   adjusting **Output** up or down to match the dry loudness *(at Drive `1.00×` and Output `1.00×` the default
   `6AS6 DK` path plays quiet signals at the dry level; it gets louder as Drive rises, so lower **Output** at heavy
   Drive)*. Toggle **Bypass** in your
   host's generic parameter list—or **POWER** when the #105 custom editor is included—to compare the latency-aligned
   clean and saturated signals *(in AU, both host bypass and the plugin `Bypass` parameter must be off to hear
   processing)*.
2. **Mode (`P1` vs. `T`), 6AS6 Bias, and Filter:** Switch **6AS6 Mode** (`Character` in the #105 editor) between
   **`P1`** (pentode wiring whose distortion and even/odd harmonic balance shift with both Drive and Bias) and **`T`**
   (triode-strapped wiring with higher small-signal gain and predominantly even-order harmonics at low-to-moderate
   drive). Then sweep **6AS6 Bias** across `0.100`–`0.600 mA` (for example comparing `0.250 mA` against `0.450 mA` at
   higher **Drive**) to hear how the operating point shifts level, saturation amount, and harmonic balance, and step
   **6AS6 Filter** (`Filter`) from **`Off`** to **`7k`** (soft) and **`4k`** (dark) to smooth bright upper harmonics.
3. **Compare two settings (generic host or #105 Dev / A-B view):**
   - *Generic host interface (builds without #105):* Switch **Valve** from `6AS6 DK` to `12AX7 DK` (**turn Output down
     first**, because `12AX7 DK` runs hotter) and back to compare the two stages—per-path controls remain saved while
     inactive—or save two presets in your DAW and switch between them.
   - *When the #105 custom editor is included:* Click **`Dev`** in the top-right header, click **`Copy A → B`**, adjust
     **Slot B** (for example, switch to `T`, change **6AS6 Bias**, or set **Valve** to `12AX7 DK` after lowering
     **Output**), then click between **Slot A** and **Slot B** to audition the difference.

---

## Controls

Gyre wraps two circuit-modelled valve stages behind one **Valve** selector: the primary **6AS6 DK** pentode stage
(default) and a legacy **12AX7 DK** triode stage included in v0.1 for comparison. Shared controls always act on the
active path; per-path controls remain saved when inactive so switching paths and back restores your sound.

| Control | Path | Range / options | Default |
|---|---|---|---|
| **Drive** | Both | `0.00`–`8.00 ×` | `1.00×` |
| **Output** | Both | `0.00`–`4.00 ×` | `1.00×` |
| **Quality** | Both | `Eco` / `Standard` / `HQ` | `Standard` |
| **Bypass** (*POWER*) | Both | `Off` (active) / `On` (bypassed) | `Off` |
| **Valve** (*Engine*) | Both | `6AS6 DK` / `12AX7 DK` | `6AS6 DK` |
| **6AS6 Bias** | 6AS6 | `0.100`–`0.600 mA` (`T` capped at `0.350 mA`) | `0.450 mA` |
| **Mode** (*Character* / *6AS6 Mode*) | 6AS6 | `P1` / `T` / `P2 (experimental)` | `P1` |
| **Filter** (*6AS6 Filter*) | 6AS6 | `Off` / `4k` / `7k` | `Off` |
| **6AS6 Maths** (host parameter ID 9) | 6AS6 | `Fast` / `Exact` | `Fast` |
| **12AX7 Bias** | 12AX7 | `0.50`–`2.00 × Rk` | `1.00 × Rk` |

*(Italicised labels in parentheses—such as `POWER`, `Engine`, and `Character`—apply to builds that include the #105
custom editor; builds without #105 display the host parameter names directly.)*

### Shared controls

- **Drive (`0.00–8.00 ×`, default `1.00×`):** Linear input gain before the valve stage (20 ms smooth ramp). Low settings
  keep the stage clean; pushing Drive higher drives the valve harder into saturation and compression. *(The reference
  level: `0 dBFS` at `1.00×` feeds `1 V` into the stage, and `8.00×` feeds `8 V`.)*
- **Output (`0.00–4.00 ×`, default `1.00×`):** Linear post-stage trim / makeup gain (20 ms smooth ramp). Use it to match
  bypassed loudness as you change Drive, Mode, or Valve. *(The two valve paths are level-matched at their defaults: at
  Drive and Output `1.00×`, quiet signals come out of `6AS6 DK` (P1, `0.450 mA`) and `12AX7 DK` at the level they went
  in, within 0.1 dB. Other Bias and Mode settings keep their own gain. Driven hard, `6AS6 DK` compresses less and plays
  louder than `12AX7 DK`: a full-scale input at Drive `8.00×` comes out about 11 dB louder, above full scale, so trim
  it with Output.)*
- **Quality (`Eco` / `Standard` / `HQ`, default `Standard`):** Internal oversampling, to keep the aliasing from the
  valve's distortion out of the audio band.
  - On **`6AS6 DK`** each setting is a target *internal* sample rate, so the factor falls as your project's sample rate
    rises and the cost per second of audio stays about the same:

    | Quality | 44.1 / 48 kHz | 88.2 / 96 kHz | 176.4 / 192 kHz | Aliasing |
    |---|---|---|---|---|
    | `Eco` | 8× | 4× | 2× | Lowest CPU. Not held to the inaudibility target: strongly driven high notes can leave audible aliasing. |
    | `Standard` (default) | 16× | 8× | 4× | Every alias product inaudible for inputs below 20 kHz, across the supported `P1` and `T` settings (as measured: see below). |
    | `HQ` | 32× | 16× | 8× | The same target with about 18.5 dB to spare on the test tones up to 19,997 Hz (at least 18.46 dB measured there; above them it is not claimed: at 44.1 kHz, 19,999 Hz reads 18.33 dB, #217). Heavy CPU: a mixdown / render setting. |

    "Inaudible" here is a stated, measured target, not a listening test: every alias product below −100 dBFS and at
    least 10 dB under the threshold of hearing, with a full-scale sine at 105 dB SPL (details in
    `prototypes/fullstage/dk6as6/RESULTS.md`, "Quality tiers (#113)"). `P2 (experimental)` is not covered.
    **Where it was measured:** at 44.1 and 48 kHz on every supported `P1` / `T` setting, at 2 and 8 V drive, in every
    Filter position, on 29 test tones from 1 kHz up to 19.997 kHz. At 88.2, 96, 176.4 and 192 kHz only the two hardest
    settings were spot-checked, on 7 tones. An unusual rate between 44.1 and 48 kHz runs the 44.1 kHz filter design
    (#214). It was measured at 44,101, 46,000 and 47,999 Hz, where `Standard` and `HQ` meet the target on the same
    tones. Before that fix, 44,101 Hz aliased audibly even at `Standard`. Other rates in that range rely on the filter
    design rule, not on a measurement. **Rates below 44.1 kHz (for example 22.05 or 32 kHz) carry no aliasing claim.**
    There the filter rolls off above about 45 % of the sample rate, and harmonics just above half the sample rate can
    alias audibly at any Quality.
  - On **`12AX7 DK`**: `Eco` runs 4× (with pre-warped valve capacitances), `Standard` runs 8×, and `HQ` runs 16×, at
    any sample rate.
  - Quality changes rebuild in the background and transition with a brief 5 ms fade out / 5 ms fade in without
    changing the latency reported to your DAW.
- **Bypass (`Off` / `On`, default `Off`; shown as `POWER` in the #105 editor header):** Click-free 10 ms crossfade
  between the processed signal and the dry input delayed by the plugin's exact reported latency, keeping bypass
  time-aligned.
  - **VST 3:** Exposes `Bypass` as the designated VST 3 bypass parameter (`kIsBypass`), so host bypass and the plugin's
    `Bypass` control drive the same parameter.
  - **AU v2:** Has two independent bypass inputs—your host's AU bypass (for example, the DAW device bypass) and the
    plugin's `Bypass` parameter—combined with logical OR. Turning **either** one on selects the dry signal, and **both
    must be off** to hear processing.
  - In builds with the #105 custom editor, the **POWER** lamp in the header controls the `Bypass` parameter (lit when
    active, off when bypassed).
- **Valve (`6AS6 DK` / `12AX7 DK`, default `6AS6 DK`; labelled `Engine` in the #105 editor's User view Settings
  popover):** Selects the active valve stage.
  - **`6AS6 DK` (default):** Dual-control pentode distortion stage with **6AS6 Bias**, **Mode**, and **Filter**.
  - **`12AX7 DK` (v0.1 legacy comparison):** Single 12AX7 common-cathode triode stage with **12AX7 Bias** (6AS6 Mode
    and Filter are inactive while on this path).
  - Switching paths rebuilds in the background with a 5 ms fade out / 5 ms fade in. At the defaults both paths play quiet
    signals at the same level; at heavy Drive lower **Output** before switching from `12AX7 DK` to `6AS6 DK`, which
    is louder there.

### 6AS6 controls (active when Valve = `6AS6 DK`)

- **6AS6 Bias (`0.100–0.600 mA`, default `0.450 mA`; `6AS6 Bias (mA)` in AU):** Sets the target DC cathode current,
  shifting the valve's operating point. Lower current (toward `0.100 mA`) reduces small-signal gain and output level,
  while higher current (toward `0.600 mA`) increases gain. Distortion amount and even/odd harmonic balance depend on both
  **6AS6 Bias** and **Drive** rather than increasing monotonically at lower current (for example, in `P1` at moderate
  drive, THD dips near `0.250 mA` where even harmonics cancel out and rises at both lower and higher currents). Moves
  smoothly over a 20 ms ramp; rapid wide moves produce a natural low-frequency operating-point thump, as in a real valve
  stage.
  - **Triode (`T`) bias cap:** In `T` mode, the effective cathode current is capped at **`0.350 mA`** (the top of `T`'s
    supported envelope: above it, the grid-current onset at heavy drive aliases audibly at `Standard`). Moving the host
    parameter above `0.350 mA` runs at `0.350 mA` in `T` (indicated as `(T cap)` in the #105 editor) and retains your
    setting if you switch back to `P1`.
- **Mode (`P1` / `T` / `P2 (experimental)`, default `P1`; shown as `6AS6 Mode` in host lists and `Character` in the #105
  editor's User view):** Selects the 6AS6 wiring:
  - **`P1` (Pentode — default):** Standard pentode connection across the full `0.100–0.600 mA` bias range. Distortion
    amount and harmonic balance are drive- and bias-dependent: even harmonics can exceed odd harmonics at low-to-moderate
    drive (including at the default `0.450 mA`), while odd harmonics become more prominent near `0.250 mA` at moderate
    drive and at higher drive levels.
  - **`T` (Triode):** Triode-strapped connection with higher small-signal gain than `P1` and predominantly even-order
    harmonics across low-to-moderate drive (at heavy drive near the top of its bias range, grid clipping brings odd
    harmonics up alongside even harmonics). Effective bias is capped at `0.350 mA`.
  - **`P2 (experimental)`:** Experimental alternative pentode wiring producing much heavier distortion and strong
    second-harmonic / frequency-doubling overtones across the bias range once driven (not limited to low bias; drive
    threshold and harmonic balance vary with **6AS6 Bias** and **Drive**). **Experimental:** P2 is a modelling hypothesis
    in the weakest region of the datasheet fit and lies outside the validated envelope. It is selectable via your host's
    generic parameter list or automation, the **`P2 Extreme (experimental)`** factory preset, and in **Dev view** when
    the #105 custom editor is included (hidden from User view's Character selector; if active while viewing User view,
    the Character readout notes that P2 came from a preset or the dev view).
  - Mode changes run live via a 27.5 ms single-voice transition (a brief fade through a clean stand-in while the new
    wiring settles); at heavy Drive, coupling states settle over roughly 0.1 s.
- **Filter (`Off` / `4k` / `7k`, default `Off`; `6AS6 Filter` in host lists):** Gentle 12 dB/oct post-distortion
  low-pass filter placed after the valve stage (15 ms click-free crossfade):
  - **`Off` (open):** Unfiltered full bandwidth.
  - **`7k` (soft):** Gently smooths harsh upper harmonics while keeping air and presence.
  - **`4k` (dark):** Stronger high-frequency roll-off for warm, focused midrange distortion.
  - *(In the #105 editor's User view the selector is ordered by brightness: `OFF` → `7k` → `4k`.)*
- **6AS6 Maths (`Fast` / `Exact`, default `Fast`; host parameter ID 9):** How the valve equations are computed.
  **`Fast`** uses fast vector maths and is the default. **`Exact`** uses the standard maths library, as the reference
  model does, and costs noticeably more CPU, especially at HQ. The two sound the same: their difference measured about
  −205 dB below the signal. Switching is instant and click-free, with no latency change. Sessions and presets saved
  before this parameter existed load with `Fast`.

### 12AX7 controls (active when Valve = `12AX7 DK`)

- **12AX7 Bias (`0.50–2.00 × Rk`, default `1.00 × Rk`):** Scales the 12AX7 stage's cathode resistor (`1.00` = 1.5 kΩ),
  shifting the operating point and harmonic balance over a 20 ms smooth ramp. In the #105 editor's User view, the single
  **Bias** knob automatically controls `12AX7 Bias` whenever the legacy 12AX7 engine is selected; in Dev view and host
  parameter lists it has its own dedicated control. Reference validation covers `1.0` and `1.5`; `0.5` and `2.0` work
  cleanly but are not separately reference-validated.

---

## Editor Views: User View and Dev / A-B View *(requires #105)*

> **Availability note (#105):** The custom editor described below is implemented separately in **#105**. Builds without
> #105—including the current generic-wrapper AU and VST 3 builds—do not include a custom window and instead show your
> host's generic parameter list with all nine controls directly (including `12AX7 Bias` and `P2 (experimental)`).

When the #105 custom editor is included, it provides two layouts tailored to different tasks:

### Switching between views

- Click **`User`** or **`Dev`** in the segmented toggle at the top-right of the plugin header.
- You can also click the **Settings** gear icon (next to `User / Dev`) and choose **`Open dev view`**.

### User view

The default layout (1000 × 600 at 100 % zoom), focused on fast musical dialing:

- **Preset bar:** The `◀ name ▶` bar at the top shows the factory preset your settings match, or `Custom` once you
  change anything. Click the name for the preset menu (the experimental preset carries an orange `EXPERIMENTAL` badge),
  or use the arrows to step through the presets. See [Presets](#presets).
- **Main controls:** **Drive**, **Character** (`TRIODE` / `PENTODE` for 6AS6 `T` / `P1`; `P2` only from Dev view or its
  experimental preset), **Bias**
  (`6AS6 Bias` with the `T`-cap zone above `0.350 mA` marked, or `12AX7 Bias` when Legacy 12AX7 is active), **Filter**
  (`OFF` / `7k` / `4k`), **Output**, and **POWER** (Bypass) in the top-right header.
- **Meters:** An analog-style **VU meter** (display calibration `0 VU = −18 dBFS RMS`, switchable between **In** and
  **Out**) and a stereo **Peak L R** LED ladder with numeric peak readout.
- **Settings popover (gear icon):** Sets **Quality**, **Engine** (`6AS6` / `Legacy 12AX7`, v0.1 only), **Window** zoom
  (`75%`–`200%`), and **Meter** source (`Out` / `In`); displays read-only Resampler and Latency info; and links to
  **Open dev view** and **About & licences**.
- **Control gestures & keyboard focus:** Drag vertically on knobs (hold **Shift** for fine adjustment), double-click any
  knob to reset it to its default, or use the scroll wheel for small steps. Clicking or dragging controls leaves keyboard
  focus with your DAW, so Space, Cmd-Z, and computer-MIDI keys continue to work normally.

### Dev / A-B view

A wider workbench layout (1200 × 800 at 100 % zoom) for side-by-side comparisons and live engine inspection:

- **A/B slots (`Slot A` and `Slot B`):** Each slot holds a complete snapshot of every parameter except Bypass (`Valve`,
  `Mode` including **`P2 exp`**, `6AS6 Bias`, `12AX7 Bias`, `Quality`, `Filter`, `Drive`, and `Output`), plus a per-slot
  **Notes** text field.
  - Click **`Slot A`** or **`Slot B`** in the toolbar to choose which slot you are **Listening** to. Controls in the
    listening slot edit the live plugin; controls in the standby slot edit that slot's snapshot quietly so you can stage
    an alternative setup before switching. Parameters that differ from Slot A are highlighted on Slot B.
  - Use **`Copy A → B`**, **`Copy B → A`**, and **`Swap`** to copy or exchange slot configurations. Because v0.1 runs
    one engine, switching between slots that differ in **Valve** or **Quality** triggers the normal background rebuild
    and crossfade.
  - Clicking a **Notes** field lets you type notes for that slot; press **Esc** or click outside the field to return
    keyboard focus to your DAW.
- **Diagnostics panel:**
  - **Levels:** Real-time input and output L/R peak and RMS dBFS bars.
  - **Solver:** Live Newton solver statistics since stage reset (mean/max iterations per sample, non-converged count,
    restarts, out-of-law count, non-finite inputs/outputs, recoveries).
  - **Engine:** Active valve, mode, bias (flagging `experimental` when `P2` is running), oversampling factor, internal
    sample rate, resampler, reported latency, and the **Key focus** mode selector (`0`–`3`; default `3` keeps DAW keys
    active unless typing in a Notes field).
  - **Coming later:** Greyed-out roadmap items not yet implemented in v0.1.
- **State note:** Dev view A/B slots and Notes are per-instance UI scratch state. Your DAW project saves the active
  plugin parameters (covering both valve paths).

---

## Presets

### Factory presets

Gyre has six factory presets. Every new instance opens on **`Init`**.

| # | Preset | Valve | Mode | Bias | Filter | Drive | Output | Character |
|---|---|---|---|---|---|---|---|---|
| 0 | **`Init`** (the default) | `6AS6 DK` | `P1` | `0.450 mA` | `Off` | `1.00×` | `1.00×` | The initial defaults; raise Drive to taste |
| 1 | **`Warm Triode Glue`** | `6AS6 DK` | `T` | `0.350 mA` | `7k` | `2.00×` | `1.20×` | Even-harmonic triode warmth with softened highs (`T` at its `0.350 mA` cap) |
| 2 | **`Pentode Crunch`** | `6AS6 DK` | `P1` | `0.300 mA` | `Off` | `4.00×` | `0.80×` | Driven pentode grit for drums, bass, and synths; adjust Bias to shift harmonic balance |
| 3 | **`Low-Bias Dark`** | `6AS6 DK` | `P1` | `0.150 mA` | `4k` | `6.00×` | `1.00×` | Lower-gain low-current operating point driven into the dark `4k` filter (adjust Output to match level) |
| 4 | **`12AX7 Triode (legacy)`** | `12AX7 DK` | — | `1.00 × Rk` | — | `2.00×` | `0.50×` | Single-triode drive on the legacy path (lower Output for higher gain) |
| 5 | **`P2 Extreme (experimental)`** | `6AS6 DK` | `P2 (experimental)` | `0.250 mA` | `4k` | `5.00×` | `1.00×` | **Experimental:** heavy distortion and frequency-doubling overtones; outside the validated envelope |

- **What a preset sets:** the sound, meaning **Valve**, **Mode**, **6AS6 Bias**, **Filter**, **12AX7 Bias**, **Drive**
  and **Output**. On a 6AS6 preset `12AX7 Bias` goes to `1.00 × Rk`; on the 12AX7 preset the 6AS6 controls go to their
  defaults (`P1`, `0.450 mA`, `Off`). A preset leaves **Quality**, **6AS6 Maths** and **Bypass** (POWER) as you set
  them, so choosing a preset never changes your CPU setting or turns the plugin on or off.
- **Where the values come from:** `Init` is every control's default: the 6AS6 path at `Standard` quality is Gyre's
  default (decided in #143). The other five are the suggested starting points from earlier versions of this manual.
  They are starting points for auditioning, not measured or listening-tested voicings, and none is calibrated to
  hardware. They are not level-matched either: adjust **Output** to compare with the bypassed signal.
- **Choosing a preset:**
  - **AU:** your host's preset menu lists the six presets as factory presets. Hosts that show AU presets save the
    preset's name with your session.
  - **VST 3:** the presets are the plugin's program list, "Factory Presets", shown by hosts that support VST 3 program
    lists. They are also a host parameter named **`Preset`**, which hosts cannot automate (automate the controls
    themselves). A session reopens showing the preset it was saved on, with your saved values.
  - **Custom editor (#105):** click the name in the `◀ name ▶` bar for the preset menu, or step with the arrows. The
    bar names the preset your settings match, and reads `Custom` once you change anything.
- **Saving your own:** use your host's preset or session saving as before. A saved preset or session stores every
  control (both valve paths, Quality, Maths and Bypass) and loads exactly as saved; loading one never applies a factory
  preset over it.

---

## Good to Know (v0.1 Limits)

- **Constant latency:** Gyre reports `131` samples at `44.1 kHz` (~2.97 ms), `83` samples at `48 kHz` (~1.73 ms) and
  `82` samples at `96 kHz`, regardless of active Valve or Quality, so switching never invalidates host delay
  compensation.
- **CPU headroom:** On `6AS6 DK` at 48 kHz on an Apple M1, stereo, 64-sample buffer, Fast maths, one instance took
  about 27 % of the buffer's time at `Eco`, 55 % at `Standard` and 109 % at `HQ` (measured 26 Dec 2026). `HQ`
  therefore cannot keep up in real time on that machine: use it for offline renders / bounces. A larger buffer does
  not change the per-second cost.
- **Sample rates:** Model validation against circuit references is centred on `48 kHz` (plus `44.1 kHz` aliasing and
  T-mode checks). Other host sample rates run cleanly but are not yet fully reference-validated.

---

## Licences & Notices

Gyre is inspired by classic valve distortion units; it is not affiliated with, endorsed by, or an emulation of any
commercial hardware or plugin manufacturer.

Gyre's own source code is released under the MIT licence (`LICENSE`). Third-party notices and licence texts (Steinberg
VST 3 SDK, Apple AudioUnitSDK, adapted SciPy `brentq`, and CHOC WebView where included) are distributed in
`THIRD_PARTY_NOTICES.md` and `licenses/`.

VST is a registered trademark of Steinberg Media Technologies GmbH.
