# Moving The Drifter onto `vita-port-kit`

Copied from `vita-port-kit/docs/migration.md` (The Drifter section) as the record of what moved to the kit and what stayed in this port.

## The Drifter (the-drifter-vita)

### port.toml

```toml
[game]
name = "The Drifter"
slug = "drifter"
exe = "TheDrifter.exe"
steam_folder = "The Drifter"
steam_app_id = "1170570"
gog_folder = "The Drifter"
env_prefix = "DRIFTER"
source_unity = "2020.3.49f1"

[target]
unity = "2018.2.19f1"

[assets]
prefix = "Drifter"
game_assembly = "Recovered.Drifter"

[builder]
content_id = "IV0000-DRFT00001_00-THEDRIFTERVITA00"
imported_order = "guid"
hooks = "tools/builder/port_hooks.py"
# short_title defaults to [game] name, "The Drifter"

[downgrade]
assemblies_suffix = false
uscsandbox_patches = ["swizzle"]

[vita]
title_id = "DRFT00001"
data_folder = "drifter"

[setup]
# vita = "builder" (the default): the builder makes the PS Vita player

[paths]
# the defaults: the PS Vita build's deepest file is 137 characters below the repository

[doctor]
gog_id = "1629486561"
first_build_gb = { windows = 10, il2cpp = 12, vita = 15 }
rebuild_gb = { windows = 3, il2cpp = 4, vita = 5 }

[doctor.game_code]
"fc939732d5d9c86a187352a43f60cbc1fefe17bc79ea7d277c9de8e6c51ae334" = "Steam"
"87860bbb5b316d6ee67a5106baa12f3536002e4ef56d7e1e24926bb589407d91" = "GOG 1.1.5"

[livearea]
module = "livearea"
```

### pyproject.toml

Depends on `vitakit` pinned in `[tool.uv.sources]` to `https://github.com/xob0t/vita-port-kit` at commit `59ac8d784e1dab85876b0cf9f699247646ab3952` (use `uv run --with-editable <kit checkout> ...` to test against a local kit checkout without changing the pin), plus the packages the port's own tools import directly (`numpy`, `pillow`, `unitypy==1.25.3`); drops the packages `vitakit` brings (`dnfile`, `lz4`, `pycryptodome`, `pyelftools`, `pyyaml`, `quicktex`, `rich`, `soundfile`, `truststore`).

### Shims and modules

- Shims: `tools/setup.py`, `build.py`, `tools/downgrade/lock.py`, `tools/downgrade/common.py`, `tools/builder/make.py`; `tools/downgrade/doctor.py`, `tools/downgrade/progress.py`, `tools/downgrade/winapi.py` deleted.
- `tools/downgrade/livearea.py` stays (`[livearea] module`): its `SOURCES`, k-means `indexed` and `compose` (Mick's face, the sunset, the logo gate and the full-colour splash), with `cover`, `logo_gate`, `fetch` and `generate` from `vitakit.downgrade.livearea`.
- `tools/downgrade/vita.py` wraps `vitakit.downgrade.vita` (which provides `keep_awake()` and `KEEP_AWAKE_SECONDS`), adding only the parity probe's `screenshot` command and `-diag` default build.
- `tools/downgrade/keep_awake.py` delegates user-hold detection (`is_person`) to `vitakit.downgrade.lock.user_holder`.
- PS Vita trophies (`[trophies]` in `port.toml`, `kit:compat/PowerWatch.cs` + `kit:compat/Trophies.cs` bridged by `compat/TrophiesBridge.cs`, `RouteAchievements` in `rewriter/Patches.cs`, and `DrifterTrophy.suprx` via `PIPELINE.native_plugins`): see [trophies.md](trophies.md).

### tools/downgrade: C#, C, patches and scripts

Counts: 2 deleted (a), 3 deleted with a define or opt-in (b), 44 kept (c), 1 split (d).

- Deleted, the kit's rendered copy replaces it: `StubAssembly.cs`, `node_util_compat.js`.
- Deleted, and the pipeline passes something instead:
  - `native/clock/build.py`: the pipeline runs the kit's build with `--sources clock.c` and copies `outputs(names)` (it imported its own `build()` and `FILES`)
  - `native/clock/clock.c`: built by the kit's `native/clock/build.py` with `--sources clock.c`
  - `patches/uscsandbox-swizzle.patch`: the pipeline applies this patch only (`[downgrade] uscsandbox_patches = ["swizzle"]`)
- Kept: `Compat2018.cs`, `DowngradeAssemblies.cs`, `compat/Allocs.cs`, `compat/ApiShims.cs`, `compat/Audio.cs`, `compat/Clock.cs`, `compat/Crt.cs`, `compat/CrtCompare.cs`, `compat/EffectShapes.cs`, `compat/EffectSprites.cs`, `compat/Engine.cs`, `compat/FastFields.cs`, `compat/Noise.cs`, `compat/PathMath.cs`, `compat/Platform.cs`, `compat/RepeatedCalls.cs`, `compat/Saves.cs`, `compat/ScriptCache.cs`, `compat/ScriptCosts.cs`, `compat/Scriptables.cs`, `compat/StoredSaves.cs`, `compat/UnloadedRoomRefs.cs`, `compat/Walking.cs`, `diag/Checks.cs` (the parity probe `DrifterDiag`), `diag/Diag.cs`, `diag/Experiments.cs`, `diag/InjectDiag.cs`, `diag/Remote.cs`, `diag/Run.cs`, `diag/Timers.cs`, `rewriter/Allocs.cs`, `rewriter/Controls.cs`, `rewriter/Gameplay.cs`, `rewriter/Patches.cs`, `rewriter/Redirect.cs`, `rewriter/ScriptCosts.cs`, `rewriter/Walking.cs`, `shaders/CrtSinglePass.shader.in`, `shaders/DrifterEffectBee.shader`, `shaders/DrifterEffectSprite.shader`, `shaders/WaterMask.shader`, `vita_steps.sh`, `vitalike_build.sh`, `vitalike_calibrate.sh`.
- Split, the kit's file plus the port's remainder at the same path:
  - `unity/DowngradeBuild.cs`: kit `unity/DowngradeBuild.cs`, remainder [`tools/downgrade/unity/DowngradeBuild.cs`](../tools/downgrade/unity/DowngradeBuild.cs)
- `StubAssembly` compiles from the kit's files (`source('StubAssembly.cs')`), with no defines.

### tools/builder

- Deletes all of `tools/builder` (64 files, the Windows target included: `python -m vitakit.builder.build --platform windows`, `python -m vitakit.builder.windows`).
- Keeps `tools/builder/make.py` as a shim and adds `tools/builder/port_hooks.py` (registering `package` only).
- `check_managers` takes `--editor-added DrifterCompat.CrtImageEffect` for what the old one set aside.

### Pipeline subclass

Its pipeline is the oldest (no separate `code`, `link` and `quickcode` stages; the cache server; the probe injection), so `tools/downgrade/pipeline.py` stays for now, using `vitakit.downgrade.doctor.preflight` and importing the kit's generic functions (`compile_csharp`, `reproducible_assembly`, `sync_tree`, `package_vita`, `vita_app_files`, `patcher_usse`, `source`) in place of its copies and exposing `PIPELINE = Drifter()`:

```python
from vitakit.downgrade.pipeline import Pipeline


class Drifter(Pipeline):
    rip_settings = RIP_SETTINGS
    kit_editor_scripts = ['unity/DowngradeBuild.cs']
    native_plugins_built = {'clock': []}
    native_clock_sources = ('clock.c',)


PIPELINE = Drifter()
```

### Stays in the port

- `asset_rules.py` (missing classes, mixer, atlases, upstream shaders), `shader_rules.py`'s game parts, `crt_shader.py`, `fastnoise.py` (with its webgl-noise notice), `vitalike.py`, `vita_glyphs.py`, `vita_controls_art.py`, `effect_strips.py`, `heartbeats.py`, the diag tools.

### What behaves differently

- Shared tools live in `%LOCALAPPDATA%\vita-port-kit` (`VITA_PORT_KIT_HOME` overrides it), not `tools/external`; `pipeline.py clean` deletes only this port's work files and unpacked build.
- The shared console device lock (`vita-device`) moved from `~/.t3/vita-device.lock` to `%LOCALAPPDATA%\vita-port-kit\vita-device.lock` (`VITA_DEVICE_LOCK` overrides it).
- Console address resolution checks `DRIFTER_VITA_HOST` and then the shared `VITA_HOST` (extra per-port fallbacks can be listed in `[vita] host_fallbacks`, which this port does not need).
- The folder-depth limit for PS Vita builds is 121 characters instead of 72 (Unity's files are in the shared home, not under the repository).
- The PS Vita SDK defaults to `%LOCALAPPDATA%\vita-port-kit\psp2-sdk\sdk` (or `SCE_PSP2_SDK_DIR`, or an existing `C:\vitasdk`).
- `rewritten_folder` without `-vita` (`assemblies_suffix = false`); a GOG fallback now in `default_game`.
- The app version (`param.sfo` `APP_VER` / `PlayerSettings.PSVita.appVersion`) comes from the latest `vMAJOR.MINOR.PATCH` git tag (`vitakit.version`: e.g. `v1.4.4` -> `01.44`) instead of always `01.00`. Release ZIPs built with `git archive` expand `VERSION` via `VERSION export-subst` in `.gitattributes`.
- `package_vita` patches GXM's shader patcher USSE memory (`patcher_usse`: 512 KB -> 1 MB) in `eboot.bin`, writes reproducible VPK zip headers, and writes atomically via `.part`.
- `DrifterCompat.dll`, `DowngradeAssemblies.exe` and `StubAssembly.exe` compile into `work/bin/` via `compile_csharp` (reproducible PE timestamp, MVID and `<PrivateImplementationDetails>` GUID).
- The builder: everything Huntdown and the later ports changed (sprite sheets, cubemaps and AssetBundles, built-in material property sheets, connect managers, Resources container order, RuntimeInitializeOnLoad sorted by name, LZ4 r131 shader blobs when gcc is on PATH, PCM clips, IL2CPP path check before data, progress display).
- `DowngradeBuild` gains the kit's scene filter, code stage, `-vitaAppVersion` and `DOWNGRADE_STEP` lines; `node_util_compat.js` is the kit's (identical).
- `vita.py` gains the kit's console-side sync record (`ux0:app/DRFT00001/drifter-sync.json`), device and build locks, perf-checked quits, symbol retention, `files`, `args --show`, `log --prev` and `crashes --dump`.
