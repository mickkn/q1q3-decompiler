# Changelog

## [0.3.0] - 2026-12-27

### Added

- Standalone MAP texture projection cleaner with an option to overwrite an existing output file.

### Changed

- Snap texture offsets to multiples of two and clean floating-point noise from scales and near-zero axis components in MAP output. Offsets can shift by up to one texel.

## [0.2.0] - 2026-12-23

### Added

- `--keep-patches` to tessellate curved patches into brushes; omitted patches are reported for manual rebuilding.

### Changed

- Omit curved patches by default and make BSP compilation opt-in in the web menu.

### Fixed

- Keep generated patch brush faces in Valve 220 syntax so decompiled maps do not mix MAP face formats.

## [0.1.0] - 2026-12-22

### Fixed

- Keep jobs active until ZIP packaging finishes, publish completed archives atomically, and prevent stale polling responses from replacing the selected job.

### Added

- Live upload and job progress indicators, actual patch/face counters, stage lists, elapsed timers, and bounded compiler log tails in the web menu.
- Honest indeterminate activity for native tools and packaging, automatic active-job selection, and visible polling/reconnection errors.
- Standardized file, details, date, and author module headers across application, test, and legacy Python files.
- Timestamped console logging for conversion progress, asset counts, findings, native tool execution/timings, failures, and web job lifecycle events.
- Global `--log-level` CLI option, including debug command/executable details; logs use stderr without changing stdout results.
- Shared Python conversion pipeline with `q1q3 convert`, `inspect`, `doctor`, and `serve` commands.
- Local web menu for uploads, conversion settings, queued jobs, reports, and downloadable artifact ZIPs.
- Docker Compose setup with persistent job storage, a read-only asset library, localhost-only exposure, and a non-root service.
- Source-built, revision-pinned NetRadiant-custom q3map2 and ericw-tools in the image.
- Native Quake III BSP46 and Quake Live BSP47 detection and Valve 220 decompilation.
- PK3 map selection, case-insensitive asset lookup, ordered asset overrides, and simple shader image resolution.
- Structural axial/Valve 220 MAP parsing, texture-only face edits, and UV compensation when images are resized.
- Quadratic patch tessellation into thin closed brushes with interpolated texture coordinates.
- WAD2 miptextures with four mip levels, Quake palette conversion, and suppression of accidental fullbright pixels.
- Common Quake entity mappings, utility brush handling, and explicit findings for unsupported features.
- Optional BSP29 compilation with per-stage logs/timeouts and leak/portal checks.
- JSON/text manual-fix reports, reusable texture mapping CSVs, and visible missing-texture placeholders.
- Conversion/web regression tests and an integration runner generating original Q3/QL fixtures.

### Changed

- Migrated the legacy texture naming table into package data without changing files under `legacy/`.
- Interpret legacy `#` liquid prefixes as Quake `*` prefixes; use portable filenames for image previews.
- Normalize the legacy `COPY OF MRC_GWA` texture name to `COPY_OF_MRC_GWA`.
- Replace broad text substitution and shell command strings with structured face edits and argument-list subprocess calls.
- Detect Quake Live explicitly instead of retrying failed Q3 imports with an Enemy Territory profile.
- Preserve failed jobs and partial output rather than reporting failed decompilation as successful.
- Refuse non-empty output directories to protect previous conversions and hand edits.

### Known limitations

- Conversion is best-effort: curves, shaders, sky, mesh/model rendering, collision and gameplay may need substantial manual work.
- Unsupported brush-primitive MAP formats fail explicitly; unsupported gameplay is reported rather than silently treated as equivalent.
- Fast VIS is the preview default; full VIS is opt-in. BSP2 fallback is intentionally disabled as a QuakeWorld compatibility policy.
- Local trusted use only: no authentication or hardened native-tool sandbox.
- Synthetic Q3/QL conversion and compilation exercised; representative real-map and in-engine validation remain outstanding.
