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

All 18 achievements from the game's `Assets/GameObject/SystemAchievements.prefab` (with the `&NNNN ` localization ID prefix stripped) are mapped in `port.toml` under `[trophies]`, plus a Platinum trophy (`id = 0`, unlocked automatically by the PS Vita firmware when trophies `1..18` are unlocked):

| ID | Key | Grade | Pts | Name | Detail |
|---:|---|:---:|---:|---|---|
| 0 | *(auto)* | P | 0 | Master Drifter | Unlock every trophy in The Drifter. |
| 1 | `Ch1` | B | 15 | Welcoming Party | Complete chapter 1 |
| 2 | `Ch2` | B | 15 | Deceased Estate | Complete chapter 2 |
| 3 | `Ch3` | B | 15 | From Out The Grave | Complete chapter 3 |
| 4 | `Ch4` | B | 15 | The Hunter Hunted | Complete chapter 4 |
| 5 | `Ch5` | S | 30 | Chains That Bind | Complete chapter 5 |
| 6 | `Ch6` | S | 30 | Best Laid Plans | Complete chapter 6 |
| 7 | `Ch7` | S | 30 | Rogue Hypothesis | Complete chapter 7 |
| 8 | `Ch8` | S | 30 | A Lesson In History | Complete chapter 8 |
| 9 | `End` | G | 90 | The Drifter | Complete the final chapter |
| 10 | `ButcherHat` | G | 90 | Noggin' | See what's under the Bucket Butcher's hat |
| 11 | `Eat` | G | 90 | Stuff Your Gob | Eat all the food at Annie's house |
| 12 | `Tea` | G | 90 | Fancy A Cuppa? | Offer tea to everyone |
| 13 | `Petrol` | G | 90 | Misspent Youth | Reminisce with Bill over a can of petrol |
| 14 | `Crypt` | G | 90 | Crypt Keeper | Escape the crypt without dying |
| 15 | `Deaths` | G | 90 | Cat Like Reflexes | Beat the game in 9 lives |
| 16 | `Brick` | S | 30 | Violent Mind | Consider braining the caretaker |
| 17 | `Squeeze` | G | 90 | A Bit Moreish | Go back for more squeeze 3 times |
| 18 | `Breath` | G | 90 | Gratuitous Reference | I can hold my breath for ten minutes! |

**Total:** 9 Gold (810) + 5 Silver (150) + 4 Bronze (60) = **1,020 points** (Sony's `large` target range is 950–1,050).

**Keep IDs stable once shipped:** the PS Vita trophy database indexes unlocks by integer `id` (`0..127`), not by key.

### Icons

The PC game does not ship per-achievement icon art in its exported Unity assets (`GuiAchievement.prefab` displays text only). Placeholder icons committed under `assets/trophies/` (`icon0.png` 320×176, `platinum.png` and `01-ch1.png`..`18-breath.png` 240×240) are procedurally generated with Pillow using the port's noir twilight/crimson/amber palette; no copyrighted Steam CDN icons or store images are included.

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
# Validate port.toml [trophies], build TROPHY.TRP + trophies.tsv, and verify (including psp2pubcmd if installed)
uv run python -m vitakit.trophies build
uv run python -m vitakit.trophies verify work/trophies/TROPHY.TRP

# Full PS Vita build (includes TROPHY.TRP, trophies.tsv, and DrifterTrophy.suprx)
uv run tools/downgrade/pipeline.py all --platform vita
```

### Vita3K and console verification checklist

1. **Setup dialog**: launch a freshly installed VPK; confirm the system trophy setup dialog runs once on first boot, logs `DRIFTER_TROPHY setup started (DRFT00001_00, 18 mapped)` followed by `DRIFTER_TROPHY ready (DRFT00001_00, <N> already unlocked)`, and registers **The Drifter** in the Trophies app with `icon0.png` and 19 entries.
2. **Unlock toast**: trigger an achievement in gameplay (e.g. `Brick` or `Ch1`); confirm the PS Vita trophy notification toast appears and `DRIFTER_TROPHY unlocked #0XX (<key>)` is logged.
3. **Restore on load**: load a save containing previously unlocked achievements in `m_unlockedAchievments`; confirm `OnPostRestore()` unlocks missing trophies once and does not re-toast already-unlocked ones on subsequent loads.
4. **Platinum**: unlock all 18 regular trophies (`1..18`) and confirm the firmware automatically awards trophy `#000` (*Master Drifter*).
5. **Without NoTrpDrm (retail PS Vita only)**: launch with NoTrpDrm disabled; confirm setup fails gracefully with `0x8055160c` or `0x80551617`, logs one `DRIFTER_TROPHY disabled: ... (install NoTrpDrm under *main for retail firmware)` line, and gameplay continues normally.
6. **Opt-out flag**: launch with `-drifter-trophies off` in `ux0:data/drifter/args.txt` and confirm `DRIFTER_TROPHY disabled: -drifter-trophies off` is logged.
