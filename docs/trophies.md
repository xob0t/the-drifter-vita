# PS Vita Trophies

The Drifter on PS Vita ships a local PS Vita trophy set (`DRFT00001_00`, `large` policy: 1 Platinum + 18 trophies, 1,020 points) powered by `vita-port-kit`'s trophy packer (`vitakit.trophies`), native plugin (`DrifterTrophy.suprx`), and managed runtime (`kit:compat/Trophies.cs` + `kit:compat/PowerWatch.cs`).

## Requirements on PS Vita

- **PS Vita on retail firmware (HENkaku / Ensō)**: install the [NoTrpDrm](https://github.com/Rinnegatamante/NoTrpDrm) taiHEN plugin under `*main` in `ur0:tai/config.txt` and reboot.
  - NoTrpDrm disables the firmware's NP communication-signature check and `TROPHY.TRP` signature check so unsigned homebrew trophy packs work.
  - **NoNpDrm is not a substitute** — it does not patch trophy signature checks.
  - Without NoTrpDrm, trophy setup fails with `0x8055160c` or `0x80551617`; `DrifterCompat.Trophies` logs one `DRIFTER_TROPHY disabled: ...` line and disables trophies for the session so gameplay is unaffected.
- **Vita3K**: accepts unsigned trophy packs directly with no plugin required.
- **Local-only / PSN caution**: homebrew trophy sets are not registered on Sony's servers. Treat them as local-only and do not sync a console containing homebrew trophy databases with a live PlayStation Network account.

## What is mapped

All 18 Steam achievements for app `1170570` (whose Steam API names `Ch1`..`Breath` match the keys passed to `SystemAchievements::Unlock`) are fetched at build time into `work/trophies/cache/` and paired with the Platinum trophy (`id = 0`, *Master Drifter*, unlocked automatically by the PS Vita firmware when trophies `1..18` are unlocked).

- **`port.toml [trophies]`** keeps only the structure (`policy = "large"`, `[trophies.platinum]`) and explicit grade overrides (`[trophies.overrides]`) preserving the shipped 1,020-point set: **9 Gold (810) + 5 Silver (150) + 4 Bronze (60) = 1,020 points** (Sony's `large` target range is 950–1,050).
- **`trophies.lock`** locks the shipped key→ID order (`Ch1..Ch8` = `1..8`, `End` = `9`, `ButcherHat` = `10`, `Eat` = `11`, `Tea` = `12`, `Petrol` = `13`, `Crypt` = `14`, `Deaths` = `15`, `Brick` = `16`, `Squeeze` = `17`, `Breath` = `18`).
- Achievement names, descriptions, hidden flags (including `Breath`, marked hidden on Steam), and icons are fetched from Steam on the user's machine at build time and are not committed or redistributed by this repository.

**Keep IDs stable once shipped:** the PS Vita trophy database indexes unlocks by integer `id` (`0..127`), not by key.

### Icons

No trophy PNGs are committed in this repository; resolved icons are written into `work/trophies/resolved/` at build time:

- **Trophies `1..18` (`TROP001.PNG`..`TROP018.PNG`, 240×240 RGBA)**: fetched from Steam's public achievement icon CDN and resized with Lanczos resampling.
- **Set banner (`ICON0.PNG`, 320×176 RGBA)**: composed from the game's LiveArea/store art (`work/livearea/store/capsule.jpg`) fetched at build time.
- **Platinum (`TROP000.PNG`, 240×240 RGBA) and offline fallbacks**: drawn deterministically at build time by `vitakit.trophy_icons`. Offline builds with no cache fall back to generated placeholders and `port.toml`/`trophies.lock` text with a clear log line instead of failing.

## How it is wired

1. **Rewriter pass (`RouteAchievements` in `tools/downgrade/rewriter/Patches.cs`, registered in `tools/downgrade/DowngradeAssemblies.cs`)**:
   - Prepends `DrifterCompat.Trophies.Unlock(name)` to `SystemAchievements::Unlock(string)` in `Recovered.Drifter.dll`.
   - `SystemAchievements::OnPostRestore()` also calls `Unlock(...)` for every entry in `E.Settings.m_unlockedAchievments`, so loading a save that already unlocked achievements replays those unlocks into the PS Vita trophy database (with already-unlocked trophies deduplicated in `DrifterCompat.Trophies`).
   - Unknown keys are ignored by the runtime map (`Media/Plugins/trophies.tsv`) and logged once.
   - On Windows builds, `DrifterCompat.Trophies.Unlock` is a no-op.
2. **Compat library (`DrifterCompat.dll`)**:
   - Compiles `kit:compat/PowerWatch.cs` and `kit:compat/Trophies.cs` (rendered with `Drifter` names from `port.toml [assets]`), bridged by `tools/downgrade/compat/TrophiesBridge.cs`.
   - `TrophiesBootstrap.Install()` runs at `BeforeSceneLoad` on PS Vita, starting `PowerWatch.Install()` (sleep/resume RTC wake hold) and then `Trophies.Install()`.
   - Passing `-drifter-trophies off` in `ux0:data/drifter/args.txt` disables trophy initialization and unlocks for a test run.
3. **Build outputs**:
   - `sce_sys/trophy/DRFT00001_00/TROPHY.TRP` — v2 unencrypted trophy pack.
   - `Media/Plugins/trophies.tsv` — runtime key-to-ID map (`np_comm_id\tDRFT00001_00`, then `<id>\t<key>`).
   - `Media/Plugins/DrifterTrophy.suprx` and `DrifterTrophy.suprx.b.suprx` — native PRX wrapping `SceNpTrophy` and `SceNpTrophySetupDialog`.
   - `ApplicationInfo.cpp` (editor-free builder) / `PlayerSettings.PSVita` (`--unity` editor build) sets `DRFT00001_00` and the trophy pack path. `NP_COMMUNICATION_ID` is intentionally omitted from `sce_sys/param.sfo`.

## Testing

### Local checks (no console)

```powershell
# Populate Steam cache (work/trophies/cache/), build TROPHY.TRP + trophies.tsv, and verify (including psp2pubcmd)
uv run python -m vitakit.trophies fetch
uv run python -m vitakit.trophies build
uv run python -m vitakit.trophies verify work/trophies/TROPHY.TRP

# Full PS Vita build (runs fetch+build automatically, plus DrifterTrophy.suprx)
uv run tools/downgrade/pipeline.py all --platform vita
```

### Vita3K and console verification checklist

1. **Setup dialog**: launch a freshly installed VPK; confirm the system trophy setup dialog runs once on first boot, logs `DRIFTER_TROPHY setup started (DRFT00001_00, 18 mapped)` followed by `DRIFTER_TROPHY ready (DRFT00001_00, <N> already unlocked)`, and registers **The Drifter** in the Trophies app with `icon0.png` and 19 entries.
2. **Unlock toast**: trigger an achievement in gameplay (e.g. `Brick` or `Ch1`); confirm the PS Vita trophy notification toast appears and `DRIFTER_TROPHY unlocked #0XX (<key>)` is logged.
3. **Restore on load**: load a save containing previously unlocked achievements in `m_unlockedAchievments`; confirm `OnPostRestore()` unlocks missing trophies once and does not re-toast already-unlocked ones on subsequent loads.
4. **Platinum**: unlock all 18 regular trophies (`1..18`) and confirm the firmware automatically awards trophy `#000` (*Master Drifter*).
5. **Without NoTrpDrm (retail PS Vita only)**: launch with NoTrpDrm disabled; confirm setup fails gracefully with `0x8055160c` or `0x80551617`, logs one `DRIFTER_TROPHY disabled: ... (install NoTrpDrm under *main for retail firmware)` line, and gameplay continues normally.
6. **Opt-out flag**: launch with `-drifter-trophies off` in `ux0:data/drifter/args.txt` and confirm `DRIFTER_TROPHY disabled: -drifter-trophies off` is logged.
