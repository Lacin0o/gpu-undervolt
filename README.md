<p align="center">
  <img src="assets/icon.png" width="96" alt="GPU Undervolt icon">
</p>

<h1 align="center">GPU Undervolt / OC</h1>

<p align="center">
  <b>Undervolt, underclock and overclock for the Radeon Pro 5500M in the MacBook Pro 16" 2019 (A2141) under Boot Camp</b><br>
  one window instead of MorePowerTool + registry exports · EN / SK · blue / red theme
</p>

<p align="center">
  <a href="https://github.com/Lacin0o/gpu-undervolt/actions/workflows/build.yml"><img src="https://github.com/Lacin0o/gpu-undervolt/actions/workflows/build.yml/badge.svg" alt="Build EXE"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6" alt="Windows 10 | 11">
  <img src="https://img.shields.io/badge/driver-project--falcon-ff3b45" alt="driver project-falcon">
  <img src="https://img.shields.io/badge/python-3.9%2B-3776AB" alt="Python 3.9+">
</p>

<p align="center">
  <img src="docs/screenshot_core.png" width="860" alt="GPU Undervolt - GFX core tab">
</p>

The tool edits the **soft PowerPlay table** (`PP_PhmSoftPowerPlayTable` in the registry) that the
[project-falcon](https://github.com/icywire/project-falcon) driver reads - the same thing MorePowerTool's *Write SPPT* does,
but only in fields verified on a real card, with safety nets, profiles and live readings. **Nothing is flashed**: deleting
the table (*Restore factory*) always brings back the original BIOS behaviour.

> Lower voltage at the same clock = fewer watts and degrees. On a 50 W laptop GPU that usually means **higher sustained
> clocks, lower temperatures and quieter fans** - e.g. 1400 MHz at 800 mV instead of the factory 950 mV.

---

## Contents
- [What you get](#what-you-get)
- [Screenshots](#screenshots)
- [Values and limits](#values-and-limits)
- [Quick start](#quick-start)
- [How to](#how-to)
- [Safety and recovery](#safety-and-recovery)
- [t2-gmux-uefi (iGPU / dGPU)](#t2-gmux-uefi-igpu--dgpu)
- [Technical notes](#technical-notes)
- [Building](#building)
- [Slovensky](#slovensky)

## What you get

| Feature | What it does |
|---|---|
| 🎚️ **Two tabs of sliders** | *GFX core* (voltage, power limit, clock) and *SoC & memory* (SoC voltage, SoC clock, memory clock). Every slider shows **min / max**, **stock** (factory) and **recommended** marks; **amber = OC** (above both factory and recommended) and asks for confirmation |
| ⚡ **Presets** | Performance · Recommended · Efficient · Quiet - each sets all six values incl. the verified SoC 800 mV / 900 MHz and memory 736 MHz |
| 🔌🔋 **Profiles AC / battery** | *Apply* saves into the profile of the current power source; optional automatic switching 5 s after plugging / unplugging |
| 🛰️ **Background agent** | Task Scheduler at login: applies the profile and keeps switching it after the window is closed (also on battery) |
| 🧪 **Stability test** | 3-20 min, watches AMD driver resets (TDR) and whether the GPU was really loaded, then suggests the next lower voltage |
| 📈 **Live values** | temperature, GFX clock, power, core voltage **directly from the AMD driver (ADL)**; HWiNFO only as a fallback |
| 📥 **Import from MPT** | change values in MorePowerTool, *Write SPPT*, press *Import* - sliders take them over, the registry is reset automatically; unknown bytes are listed instead of silently imported |
| 🔎 **Table state check** | on start (and when you switch back to the window) the app reads the registry and sets the sliders to what is really there - recommended, factory, custom or **changed outside the app** (e.g. MPT). It also tells you when the driver still runs different (temporary) values until a GPU/PC restart |
| 🛟 **Safety nets** | temporary mode, crash protection for apply-at-login, driver-change check, *Restore factory*, `original.reg` for Safe Mode |
| 🖥️ **t2-gmux aware** | detects Radeon-only / Intel + Radeon / Intel-only; never powers on a switched-off Radeon |
| 🗂️ **Tray + themes** | minimizing hides the window to the tray (tooltip with live values); blue or red accent (same palette as WMF Control) |
| ✨ **Smooth UI** | anti-aliased sliders and charts (Pillow), only the changed part is redrawn, fast drags are merged into one redraw; the window appears fully built |
| 🪟 **Fixed window** | 1040 × 940 (shrinks to fit the screen); edges cannot be dragged - live resizing is what makes Tk stutter - but **maximize** (button, double-click the title bar) works |
| 📏 **A/B measurement** | `measure_ab.bat` records idle + load before and after a change and compares them |

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/screenshot_soc.png" alt="SoC & memory tab"><br>
      <sub><b>SoC & memory</b> - memory OC in amber, stability test running, warning in the log</sub></td>
    <td width="50%"><img src="docs/screenshot_red.png" alt="Red theme"><br>
      <sub><b>Red theme</b> - two colour dots next to <i>EN / SK</i>; amber (risk) and green (recommended) stay the same</sub></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="docs/tray.png" width="560" alt="Tray"><br>
      <sub><b>Tray</b> - minimizing hides the window; the tooltip shows temperature, clock and power</sub></td>
  </tr>
</table>

<sub>Screenshots are UI previews of v0.10 rendered from the app's layout, texts and colours
(`docs/mockup/`); the values shown are examples.</sub>

## Values and limits

| Slider | Range | Recommended | Stock | Amber (OC) | PowerPlay field |
|---|---|---|---|---|---|
| GFX voltage | 700-1050 mV | 810 | **950** (SMU cap) | > 950 | 238 / 246 / 254 + 590 |
| Power limit | 20-70 W | 45 | 50 | > 50 | 494 / 510 |
| GFX max clock | 700-1665 MHz | 1400 | 1450 | > 1450 | 816 |
| SoC voltage | 700-1050 mV (25 mV steps) | 800 | 1050 | - | 592 |
| SoC max clock | 600-1267 MHz | 900 | 1267 | - | 880 |
| Memory max clock | 736-950 MHz | 736 | 750 | > 750 | 900 (DPM 3) |

- **Why "stock 950 mV" when MPT shows 1050?** The VBIOS allows *setting* up to 1050 mV, but the SMU table caps GFX at
  950 mV (field 590 = 3800 = 950 × 4). 955-1050 mV is therefore real overvolting.
- **Upper limits** come from the VBIOS: 1665 MHz is the Overdrive GFX limit, 950 MHz the Overdrive memory limit.
  70 W is enough - *TDC Limit GFX* 60 A (unchanged) caps the GFX rail at roughly 57-63 W at 0.95-1.05 V anyway.
- **SoC is its own rail** (memory controller, fabric, display). project-falcon lowered SoC clock to 900 MHz, which is why
  800 mV is enough; the app warns about SoC clock > 900 MHz at ≤ 800 mV and about every memory OC.

**Presets** (each also sets SoC 800 mV / 900 MHz and memory 736 MHz):

| Preset | GFX | Power | Clock | Status |
|---|---|---|---|---|
| Performance | 850 mV | 50 W | 1450 MHz | not verified yet - run a stability test |
| Recommended | 810 mV | 45 W | 1400 MHz | = the recommended table |
| Efficient | 730 mV | 30 W | 1000 MHz | verified on a real card |
| Quiet | 700 mV | 20 W | 700 MHz | verified on a real card |

## Quick start

**Download:** GitHub Actions builds `GpuUndervolt.exe` on every push to `main` -
**Actions → latest run → Artifacts → GpuUndervolt-exe**. A tag `v*` creates a Release with the exe.
The exe is unsigned, so SmartScreen may complain - build it yourself from source if in doubt.

**From source** (Windows, run as administrator):
```bat
pip install -r requirements.txt          :: customtkinter, pystray, pillow
python gpu_undervolt.py                  :: asks for admin rights
python gpu_undervolt.py --demo           :: preview without touching the registry
python selftest.py                       :: logic tests (also run in CI)
```

**First steps:** press *Recommended* → *Apply*. The live values should say *Source: AMD driver (ADL)*.
Then try a preset or your own values with *Stability test* before saving them into a profile.

## How to

<details>
<summary><b>Tune an undervolt</b></summary>

1. Pick a clock (e.g. 1400 MHz) and a voltage, keep *Temporary (safe)* on.
2. *Stability test* 5-10 min with a benchmark running **on the Radeon** (Unigine Superposition, 3DMark, FurMark).
3. Passed and the GPU was loaded → the app suggests the next lower voltage. Driver reset (TDR) → it restores
   recommended automatically; go back up 10-25 mV.
4. *Apply* saves the values into the AC (or battery) profile.
</details>

<details>
<summary><b>Profiles and the background agent</b></summary>

- *Save* / *Load* per profile, *Switch with power source* on, then enable
  *Apply the profile at login and switch it in the background*.
- The agent starts ~30 s after login, applies the profile for the current power source and switches it on plug / unplug.
  While the window is open the window does the switching.
- It applies **nothing** if the previous apply was never confirmed stable (PC crashed), if the driver crashed after
  applying, if the driver version changed, or in t2-gmux Intel-only mode - the window tells you why next time.
</details>

<details>
<summary><b>Import from MorePowerTool</b></summary>

Set GFX voltage, power limit, GFX max clock, SoC voltage / clock or *Memory DPM 3* in MPT, click **Write SPPT**
(no restart) and press **Import from MPT**. Values go to the sliders and the registry is reset to recommended.
If MPT changed bytes the app does not know, the import is refused and lists them (`offset: old→new`).
</details>

<details>
<summary><b>Measure before / after (A/B)</b></summary>

Double-click **`measure_ab.bat`** (needs Python 3.9+, no packages):
1. measurement **A** - snapshot, 15 s idle, then start a benchmark when asked (10 s ramp + 120 s load)
2. change the setting in the app (*Apply*), close the benchmark, press a key
3. measurement **B**, comparison and `measure_results_*.zip` in `%USERPROFILE%\gpu_undervolt_backup`

Checks under load: voltage max ≤ set mV, clock p95 ≤ set MHz, power vs. limit (*not reached* = the GPU never hit the
limit, so it could not show). Manual: `py measure.py run A --note "45W"`, `py measure.py compare A B`, `py measure.py pack`.
</details>

## Safety and recovery

| Situation | What happens / what to do |
|---|---|
| **Temporary (safe)** on (default) | after each *Apply* the recommended table goes back into the registry → a reboot always starts on recommended |
| Temporary off | your values stay in the registry and apply from boot; if they are unstable, boot Safe Mode and double-click `original.reg` |
| Driver crash (TDR) during a test / after apply | recommended is restored automatically, the profile is blocked for the next login |
| PC crashed after apply | the next login applies nothing and the window says why |
| **Restore factory** | deletes the custom table - the original BIOS values apply permanently (warns if apply-at-login is on) |
| Backups | `%USERPROFILE%\gpu_undervolt_backup` - `original.bin`, `original.reg`, `log.txt`, `profile.json`, `tests.json` |

> ⚠️ This tool writes to the registry and restarts the graphics driver. It does not flash anything, but over-volting and
> over-clocking are at your own risk. The GPU restart makes the screen flicker for a moment.

## t2-gmux-uefi (iGPU / dGPU)

Works with [t2-gmux-uefi](https://github.com/Osaul4ik/t2-gmux-uefi); the mode is shown in the header:

| Mode | Behaviour |
|---|---|
| **Radeon only** (standard Boot Camp, mode 1) | everything as usual |
| **Intel + Radeon** (mode 2) | everything works; only AMD driver resets count as TDR; run the benchmark on the Radeon (*Settings → Display → Graphics → High performance*) |
| **Intel only** (modes 3/4, Radeon off) | Apply, tests, restore and profile switching are locked and the agent does nothing - the Radeon must not be powered on from Windows. *Import from MPT* (registry only) still works |

## Technical notes

<details>
<summary><b>PowerPlay table fields (1674 B, verified by comparing the stock BIOS with project-falcon)</b></summary>

| Offset | Meaning | Stock | Recommended |
|---|---|---|---|
| 238 / 246 / 254 | Maximum Voltage GFX (mV) | 1050 | 810 |
| 494 / 510 | Power limit (W) | 50 | 45 |
| 586 / 588 | SMU Min Voltage GFX / SoC (Q2 = mV × 4) | 2800 / 2800 | 2800 / 2800 |
| 590 | SMU Max Voltage GFX (Q2) | 3800 = 950 mV | 3250 = 812.5 mV |
| 592 | SMU Max Voltage SoC (Q2) | 4200 = 1050 mV | 3200 = 800 mV |
| 814 / 816 | GFX min / max clock (MHz) | 300 / 1450 | 500 / 1400 |
| 880 | SoC max clock (MHz) | 1267 | 900 |
| 894-900 | Memory DPM 0-3 (MHz) | 95 / 496 / 736 / 750 | 95 / 496 / 736 / 736 |
| 226-250 / 258 | Overdrive GFX / memory max clock | 1665 / 950 | same |
| 526 / 530 | TDC limit SoC / GFX (A) | 10 / 60 | same |

**Field 590** is the voltage rounded to the **nearest 6.25 mV regulator (VID) step**, × 4: 785 → 3150, 790 → 3150,
800 → 3200, 810 → 3250 (captured from MPT on a real card; 1050 → 4200). The app uses the formula once ≥ 4 captured
points confirm it, and every *Import from MPT* re-checks it.
</details>

<details>
<summary><b>Files and command line</b></summary>

| File | Purpose |
|---|---|
| `gpu_undervolt.py` | the app (`--demo` preview, `--agent` background agent) |
| `measure.py`, `measure_ab.bat` | A/B measurement |
| `selftest.py` | logic tests, run in CI before the exe is built |
| `assets/` | icons (`icon.ico`, `icon_red.ico`, SVG sources) |
| `docs/` | screenshots and their sources (`docs/mockup/`) |
</details>

## Building

```bat
build_exe.bat
```
installs `requirements.txt` + PyInstaller and builds `dist\GpuUndervolt.exe` with the icon, the assets and the tray
backend (`--icon assets\icon.ico --add-data "assets;assets" --hidden-import pystray._win32`). The same runs in
GitHub Actions; `git tag v0.10.0 && git push origin v0.10.0` publishes a Release.

## Slovensky

Okienkový nástroj na undervolt, underclock a overclock grafiky **Radeon Pro 5500M** v MacBooku Pro 16" 2019 (A2141)
pod Boot Campom s ovládačom project-falcon. Upravuje len overené polia PowerPlay tabuľky v registri - **nič nenahráva
do BIOS-u**, *Obnoviť továrenské* vždy vráti pôvodný stav.

- dve záložky posuvníkov (*Jadro GFX*, *SoC a pamäť*) s vyznačeným min/max, stock a odporúčaným; oranžová = OC
- predvoľby Výkon / Odporúčaný / Úsporný / Tichý, profily **Sieť / Batéria** s automatickým prepínaním
- agent na pozadí po prihlásení, test stability s kontrolou pádu ovládača, živé hodnoty priamo z ovládača AMD
- pri štarte (a po návrate do okna) kontrola tabuľky v registri - posuvníky vždy ukazujú skutočný stav, aj po zmene v MPT
- import z MorePowerTool, meranie pred/po (`measure_ab.bat`), podpora t2-gmux-uefi, ikona v lište, modrá / červená téma

Spustenie: `pip install -r requirements.txt`, potom `python gpu_undervolt.py` (ako správca) alebo hotové `.exe`
z GitHub Actions. Jazyk (EN / SK) aj tému (farebné bodky) prepneš v hlavičke okna.

---

<sub>Not affiliated with AMD or Apple. Radeon is a trademark of Advanced Micro Devices, Inc. MorePowerTool is by
Igor's Lab. Use at your own risk.</sub>
