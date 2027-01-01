**Gyre v0.1 test pre-release.** Gyre is a modelling saturation plugin inspired by analog tube stages, as an Audio
Unit (AU v2) and a VST 3 effect for macOS 11 or later, universal (Apple silicon and Intel). This is a test build for
feedback, not a finished product.

> **Ad-hoc signed only.** The plugins have no Apple Developer ID signature and are **not notarized**, so macOS
> Gatekeeper does not trust them by default. Check the checksum, and follow the Gatekeeper step below.

## Downloads

- `@NAME@.zip`: `Gyre.component`, `Gyre.vst3`, the user manual (`gyre-user-manual.txt`,
  `gyre-user-manual.md`), `INSTALL.txt`, `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses/`.
- `@NAME@.zip.sha256`: its SHA-256 checksum.

Both plugins passed the project's CI checks before upload: the Audio Unit validator (`auval`), the VST 3 SDK's
validator, pluginval at strictness 10, the null tests through both formats, the reference-level test through the
VST 3, and `codesign --verify --deep --strict`.

## Install

`INSTALL.txt` in the zip has the full steps. In short:

1. Put the zip and the `.sha256` file in one folder, open Terminal there and run
   `shasum -a 256 -c @NAME@.zip.sha256`. It must print `OK`.
2. Unzip (double-click in Finder, or `ditto -x -k @NAME@.zip .`).
3. Quit your host. Copy `Gyre.component` to `~/Library/Audio/Plug-Ins/Components/` and `Gyre.vst3` to
   `~/Library/Audio/Plug-Ins/VST3/` (or the same folders under `/Library/Audio/Plug-Ins/` for all users, with an
   administrator password).
4. Gatekeeper: remove the download quarantine from the two installed plugins only:
   ```
   xattr -dr com.apple.quarantine ~/Library/Audio/Plug-Ins/Components/Gyre.component
   xattr -dr com.apple.quarantine ~/Library/Audio/Plug-Ins/VST3/Gyre.vst3
   ```
   Or, after macOS has blocked Gyre once, click **Open Anyway** in System Settings › Privacy & Security and restart
   the host. On macOS 15 and later, Control-click › Open no longer bypasses Gatekeeper.
5. Start the host and rescan plugins. Gyre is listed under "MAP project" (Distortion).

`gyre-user-manual.txt` covers the controls, the factory presets and a quick start.

## Licence

Gyre is MIT-licensed. The plugins are built with third-party SDKs and headers under their own licences; see
`THIRD_PARTY_NOTICES.md` and `licenses/` in the zip.
