# Q1Q3 map workshop

Convert **Quake III Arena / Quake Live** maps into editable **Quake / QuakeWorld MAP + WAD2** files, optionally rebuilding a standard **BSP29** with `qbsp`, `vis`, and `light`.

The CLI and local web menu use the same Python pipeline. Every conversion produces a manual-fix report: a successful compile is **not** a guarantee that a map is playable or faithful to its source. The original application is preserved in `legacy/`; only its module headers have been standardized.

## Start the Docker web menu

Install Docker Desktop with Linux containers, then run from this directory:

```powershell
docker compose up --build -d
```

Open **http://localhost:8080**. Upload a `.bsp`, `.map`, or `.pk3`, add texture/shader PK3s, choose whether to compile, and download the result ZIP. For multi-map packages, enter the map basename, such as `q3dm6`.

The menu shows upload progress, queued/running status, completed stages, elapsed job/stage time, and recent compiler output. Patch and face processing use actual work counters. Indexing, native compilation and ZIP packaging use an indeterminate activity bar when no reliable percentage is available. The stage bar counts completed steps, **not** estimated remaining time: full VIS can take much longer than several earlier steps combined.

Progress and the last 8 KiB of native tool output are polled every 1.5 seconds; an advancing clock does not claim that a quiet compiler is producing output. Connection failures are shown and retried. Jobs remain running until their ZIP is fully written; partial ZIPs are never offered for download. Reopening the page automatically selects a queued/running job when available.

For quicker previews, leave full VIS unchecked and consider reducing curve subdivisions or maximum texture size. These settings affect output quality/detail, not just UI responsiveness.

The image builds these tools from pinned source revisions:

| Tool                     | Purpose                                    | Source                                                                |
|--------------------------|--------------------------------------------|-----------------------------------------------------------------------|
| NetRadiant-custom q3map2 | Q3 BSP46 / QL BSP47 → Valve 220 MAP        | [Garux/netradiant-custom](https://github.com/Garux/netradiant-custom) |
| ericw-tools              | MAP → Quake BSP29, visibility and lighting | [ericwa/ericw-tools](https://github.com/ericwa/ericw-tools)           |

The first build needs internet access and a C++ toolchain build; allow several minutes. `Dockerfile` exposes `Q3MAP2_REF`, `ERICW_REF`, and `BUILD_JOBS` build arguments. Source revisions are pinned; Python packages and the base image use compatible ranges/tags, not a fully locked environment.

### Supply your own game assets

No commercial maps or textures are supplied. Only use and redistribute content you have permission to use.

For repeated work, create an `assets` directory beside `compose.yaml`. Put your own base/custom PK3s there, or use:

```text
assets\
  textures\
    base_wall\
      example.tga
  scripts\
    example.shader
```

Compose mounts this directory **read-only**. Uploads and job results live in the `workshop-data` Docker volume and survive container recreation. Download anything important before deleting that volume; jobs are not automatically expired.

Inside a source directory, PK3s load in sorted filename order, then loose files override them. Later supplied asset sources override earlier sources. The input PK3 has highest priority. Image/shader lookup is case-insensitive.

Combined uploads per job are limited to 512 MiB. Use the mounted library for large asset collections. Archives are limited to 100,000 entries, 256 MiB per entry, and 2 GiB unpacked; encrypted archives and unsafe member paths are rejected.

```powershell
docker compose logs -f workshop
docker compose down
```

**Local service only:** Compose binds to `127.0.0.1`. There is no authentication or hardened sandbox for the native compilers; do not expose this service publicly or feed it untrusted maps. Jobs run serially, with at most four queued/running jobs. Interrupted jobs are marked failed on restart, not silently resumed.

## CLI

Python 3.11+:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\q1q3.exe --help
```

MAP conversion and WAD generation do not require external tools. BSP import requires **NetRadiant-custom's q3map2**; compiling also requires **ericw-tools**. Install their native Windows releases and either add the executable directories to `PATH`, provide explicit command options, or set:

```powershell
$env:Q1Q3_Q3MAP2 = 'C:\Tools\NetRadiant\q3map2.exe'
$env:Q1Q3_QBSP = 'C:\Tools\ericw\qbsp.exe'
$env:Q1Q3_VIS = 'C:\Tools\ericw\vis.exe'
$env:Q1Q3_LIGHT = 'C:\Tools\ericw\light.exe'
```

`doctor` checks executable discovery; a conversion verifies that the tools actually run.

```powershell
.\.venv\Scripts\q1q3.exe doctor
.\.venv\Scripts\q1q3.exe inspect 'C:\Maps\arena.pk3' --map-name arena

.\.venv\Scripts\q1q3.exe convert 'C:\Maps\arena.pk3' `
  --assets 'C:\Games\Quake3\baseq3' `
  --output '.\output\arena-first' --compile

.\.venv\Scripts\q1q3.exe convert 'C:\Maps\arena.map' `
  --assets '.\assets' --mapping '.\my-overrides.csv' `
  --output '.\output\arena-editable'

.\.venv\Scripts\q1q3.exe serve --data '.\data' --assets '.\assets'
```

Input paths with spaces are supported. Output directories must be new or empty: reruns cannot accidentally overwrite hand-edited work.

Useful conversion options:

| Option                                   | Default                    | Effect                                          |
|------------------------------------------|----------------------------|-------------------------------------------------|
| `--assets PATH`                          | none                       | Directory or PK3; repeat for additional sources |
| `--map-name NAME`                        | automatic if unambiguous   | Select a map basename from a PK3                |
| `--mapping FILE`                         | bundled legacy names       | Override names using `source;target` CSV        |
| `--compile`                              | off                        | Run `qbsp`, `vis`, then `light`                 |
| `--full-vis`                             | off                        | Full visibility instead of fast preview VIS     |
| `--max-texture-size`                     | 256                        | Power-of-two limit: 32, 64, 128, 256, or 512    |
| `--patch-subdivisions`                   | 4                          | 1–8 subdivisions per quadratic patch span       |
| `--patch-thickness`                      | 2                          | Curve brush thickness in map units              |
| `--keep-patches`                         | off                        | Tessellate curved patches instead of omitting them |
| `--timeout`                              | 600                        | Maximum seconds for each external tool          |
| `--q3map2`, `--qbsp`, `--vis`, `--light` | PATH/environment           | Explicit executable paths                       |

CLI exit code `0` means conversion finished, **including** results needing manual attention; `1` means failure, and argument errors use `2`. Automation must also inspect `report.json`. A leak, missing portal file, failed compiler, timeout, or non-BSP29 output fails the compile and preserves available MAP/WAD/logs.

The container also supports CLI work without starting the web menu:

```powershell
docker compose run --rm workshop doctor
```

### Logging

Timestamped progress, tool start/finish times, warnings and failures are logged to **stderr** at `INFO` level by default. CLI JSON/results remain on stdout. In Docker, follow them with `docker compose logs -f workshop`.

Use the global `--log-level` option **before** the subcommand for more detail or quieter output:

```powershell
.\.venv\Scripts\q1q3.exe --log-level DEBUG convert '.\arena.pk3' --output '.\output\arena-debug'
docker compose run --rm workshop --log-level DEBUG doctor
```

`DEBUG` includes resolved executable paths, full command arguments, working directories and finding examples. Native compiler/decompiler stdout and stderr are still preserved in each job's numbered stage `.log` files, included in the download ZIP. Console progress is separate from those raw tool logs; it is not a live stream of every native output line.

## What is automated?

| Area            | Automated work                                                                                  | Remaining work                                                                        |
|-----------------|-------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| Geometry        | BSP decompilation; axial and Valve 220 MAP parsing; editor groups flattened                     | Decompilation is lossy; rendered mesh/model surfaces and flares are not rebuilt       |
| Curves          | Omit quadratic `patchDef2` surfaces by default; `--keep-patches` tessellates them into brushes   | Rebuild omitted curves manually; check tessellated curves for seams, thickness and brush counts |
| Textures        | PK3/folder lookup, simple shader image selection, short collision-safe WAD names                | Complex shader stacks, animated/emissive effects and alpha surfaces need re-authoring |
| UVs             | Keep explicit projections; compensate offsets/scales for image resizing; derive patch UV axes   | UVs absent or incorrectly recovered by the decompiler cannot be restored exactly      |
| WAD             | WAD2 MIPTEX, four mip levels, Quake palette, power-of-two dimensions                            | Palette loss is unavoidable; fullbright output is deliberately suppressed             |
| Utility volumes | Common clip/skip/hint translation; remove bot/weapon-only clip and recognized non-solid volumes | Q3 collision/content rules differ; unknown utility shaders require review             |
| Gameplay        | Common spawn, pickup, weapon and teleport mappings; unsupported entities reported               | Weapon balance, CTF/mod entities, jump pads, movers, triggers and target chains       |

When writing the MAP, texture offsets are snapped to the nearest multiple of two (ties away from zero), scales within 0.000001 of a value with up to three decimal places are cleaned up, and axis components within 0.00001 of zero are set to zero unless that would collapse an axis or make independent axes parallel. Snapping offsets can shift textures by up to one texel.
| Build           | BSP29, VIS, lighting; compiler logs; leak/portal checks                                         | In-engine testing and QuakeWorld client/server limits                                 |

The bundled CSV migrates the legacy texture naming table. Overrides look like:

```text
Q3TEX;Q1TEX
base_wall/example;MY_WALL
liquids/example;*water_example
```

Names must be 1–15 supported ASCII texture characters. A leading `#` is accepted as the legacy spelling of Quake's `*` liquid prefix. Different materials requesting the same name are disambiguated and reported. The one legacy name containing spaces was normalized to underscores.

Example gameplay approximations include railgun → super nailgun, plasma/machinegun → nailgun, Q3 shotgun → super shotgun, and mega health → Quake mega health. Q3 spawnflags are cleared rather than misinterpreted as Quake flags. Unsupported point entities are omitted; unsupported brush entities become static geometry, except unsupported triggers, which are omitted instead of creating invisible walls. The report records these changes. Current mappings are defined in `q1q3\entities.py`.

Recognized shader images are selected from `qer_editorimage`, ordinary map stages, the first animation frame, or fallback light/sky imagery. This is a visual approximation, **not** a Q3 shader interpreter. Sky images are only provisional two-layer-format textures. Missing images get conspicuous checkerboards and report entries, not silent omissions.

MAP input currently supports axial planes, Valve 220 projections, and `patchDef2`. Brush primitives (`brushDef`/`brushDef3`), `patchDef3`, and other map dialects fail explicitly; export a supported MAP format from NetRadiant first.

## Outputs and the manual-fix loop

Each job produces:

```text
arena.map                 Editable Quake MAP, referring to the adjacent WAD
arena.wad                 WAD2 textures for editors and qbsp
arena.bsp                 Only when compilation succeeds
texture-mapping.csv       Resolved names, reusable as --mapping overrides
textures\                 Resized RGB PNGs for inspection (not a complete engine texture pack)
original\source.map       Unmodified imported/exported MAP text
report.json               Structured metrics, per-texture/entity changes, issues and tool stages
report.txt                Human-readable manual-fix checklist
01-q3map2.log             Stage logs; subsequent filenames depend on stages run
```

Compiler sidecars such as `.prt`, `.lit`, `.log`, and leak pointfiles are retained when generated. Liquid preview filenames use `#` in place of `*` for Windows compatibility; the actual MAP/WAD keeps `*`.

1. Convert with the original shaders and as many matching texture assets as possible.
2. Read `report.txt`. Fix missing images/name overrides and rerun into a **new** directory when needed.
3. Open the converted MAP with its adjacent WAD in [TrenchBroom](https://trenchbroom.github.io/) or NetRadiant. Review curved surfaces, origin brushes, static models, utility volumes and gameplay entities.
4. Compile edited files directly with ericw-tools to avoid applying Q3 entity rules to an already hand-finished Quake map. Use full VIS for release.
5. Test the BSP in your actual QuakeWorld client **and server**. Supply the `.bsp` under your game's `maps` directory; the WAD is an editor/compiler input, not a required runtime download.

BSP2 is not automatically enabled when a complex conversion exceeds BSP29 limits. Reduce geometry/curve subdivisions or make deliberate engine-target changes outside this pipeline. A structurally valid BSP29 alone does not establish compatibility with every stock QuakeWorld limit.

## Why these tools?

[Elzair/q3map2](https://github.com/Elzair/q3map2) is a possible starting point, but q3map2 is only the **import/decompile** half of this workflow. The chosen NetRadiant-custom fork explicitly supports Quake Live, has a native BSP47 game definition, and exports Valve 220 projections. There is no need to pretend a QL map is Enemy Territory or rewrite its BSP version.

[ericw-tools](https://ericwa.github.io/ericw-tools/) handles the Quake-specific BSP, collision hull, VIS and lighting stages. TrenchBroom or NetRadiant remains useful for the corrections that cannot safely be inferred from compiled Q3 geometry.

## Development and current evidence

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[test]'
.\.venv\Scripts\python.exe -m pytest -q
```

The progress UI has dependency-free JavaScript tests, runnable with Node.js:

```powershell
node --test .\tests\workshop.test.js
```

`tests\integration.py` can run inside the built image with `tests` mounted at `/checks` and an empty writable directory mounted at `/work`:

```text
python /checks/integration.py /work
```

It generates original synthetic room/texture fixtures including a curve, water, player clip and a teleport volume, compiles both Q3 BSP46 and QL BSP47, packages them into PK3s, converts each back to MAP/WAD, rebuilds BSP29 with all three ericw stages, and verifies that water contents survive and a leaked room fails before VIS/light.

The initial implementation was exercised on these synthetic fixtures, including a curved patch, and the web upload/download workflow. **No representative real-world map corpus or in-engine gameplay assessment has been performed yet.** The reports provide per-map counts; there is no claimed percentage of manual work eliminated.

External tools retain their own licenses (including GPL obligations). Their source revisions are recorded in `Dockerfile`; review redistribution requirements before publishing images or converted assets.

See [CHANGELOG.md](CHANGELOG.md).
