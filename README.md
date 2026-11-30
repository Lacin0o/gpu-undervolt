# GPU Undervolt / OC (Radeon Pro 5500M, A2141, Boot Camp)

Windowed tool (SK/EN switch) for undervolt, power limit and max clock of the Radeon Pro 5500M
with the [project-falcon](https://github.com/icywire/project-falcon) driver. Okienkovy nastroj (SK/EN).

![preview](docs/preview_en.png)

## Features
- **stock** = factory values from the VBIOS (950 mV effective GFX cap, 50 W, 1450 MHz); **recommended** = the working state
  from project-falcon (810 mV, 45 W, 1400 MHz) - highlighted in green
- sliders in two tabs, each showing min/max, factory (stock) and recommended marks:
  - **GFX core**: voltage 700-1050 mV, power limit 20-70 W, clock 700-1665 MHz (1665 = VBIOS Overdrive limit)
  - **SoC & memory**: SoC voltage 700-1050 mV, SoC max clock 600-1267 MHz (field 880; falcon 900, stock 1267),
    memory max clock = Memory DPM 3 (field 900) 736-950 MHz (falcon 736, stock 750, Overdrive limit 950)
  - **amber = OC** (needs confirmation): above 950 mV / 50 W / 1450 MHz / memory 750 MHz. Warnings: SoC clock above
    900 MHz at SoC <= 800 mV, SoC below 800 mV, any memory OC (the stability test does not catch memory errors)
  - power limit 70 W is enough: *TDC Limit GFX* 60 A (unchanged) caps the GFX rail at ~57-63 W at 0.95-1.05 V **950 mV is the real factory GFX cap**:
  MPT shows *Maximum Voltage GFX* 1050 mV from the VBIOS, but the SMU table limits GFX to 950 mV (field 590 = 3800);
  the neighbouring field 592 is *Maximum Voltage SoC* (stock 1050, recommended 800 - checked in MPT)
  **Amber = risk** only when a value is above **both** factory and recommended (50 W / 1450 MHz are factory,
  so they are not amber); only then the app asks for confirmation
- **presets**: Performance 1450 MHz / 850 mV / 50 W (factory clock and power at low voltage - *not verified yet*,
  run a stability test), Recommended 1400 / 810 / 45 (= the recommended table), Efficient 1000 / 730 / 30, Quiet 700 / 700 / 20 (verified on a
  real card). Every preset also sets the verified SoC 800 mV / 900 MHz and memory 736 MHz (project-falcon values
  the points were verified with)
- **SoC voltage** slider (field 592, SMU *Maximum Voltage SoC*): 700-1050 mV in 25 mV steps (exact regulator steps),
  recommended 800, factory 1050. A separate rail (memory controller, fabric, display) - it does not follow GFX
  automatically; set by presets to the verified 800 mV, saved in profiles, imported from MPT
- **stability test** (3/5/10/20 min): applies the values temporarily, watches for driver resets
  (TDR, Event Log ID 4101) and whether the GPU was actually loaded, then suggests the next lower voltage.
  History in `tests.json`
- **safe mode**: after the GPU restart the original table is put back into the registry, so a bad value
  cannot block the login
- **profiles for AC and battery**: *Apply* saves the values into the profile of the current power source
  (AC unless switching is on); *Save*/*Load* per profile. With *Switch with power source* on, the profile
  changes automatically 5 s after plugging/unplugging - by the open window, or by the background agent
- **background agent** (Task Scheduler, at login): applies the profile for the current power source and switches
  it later. Unlike the old `schtasks` task it also runs on battery and has no time limit. It does nothing while
  the app window is open. Turning the switch on re-registers an old task automatically
- **crash protection**: a profile is confirmed only after 3 min without a driver crash (or a normal app close).
  If the PC crashed, the driver reset (TDR), or the driver version changed, nothing is applied at the next
  login and the app tells you why
- **Restore factory**: deletes the custom PowerPlay table from the registry, so the driver permanently (also after
  a reboot) uses every value from the original BIOS; asks for confirmation and warns if apply-at-login is on
- backups + `original.reg` (double-click in Safe Mode) in `%USERPROFILE%\gpu_undervolt_backup`
- live values (temperature, GFX clock, power, core voltage) read **directly from the AMD driver (ADL)**;
  HWiNFO is only a fallback. For HWiNFO enable *Settings -> Shared Memory Support* and keep the Sensors window
  open - the free version switches it off after 12 h. The source and any problem are shown in the app and
  written to `log.txt`

## t2-gmux-uefi (iGPU / dGPU)
The app detects the graphics mode at start (shown in the header):
- **Radeon only** (standard Boot Camp, t2-gmux mode 1) - everything works as usual
- **Intel + Radeon** (t2-gmux mode 2) - everything works; the AMD class key number may differ, so `original.reg`
  is rewritten for the current key. Only AMD driver resets count as TDR. For the stability test the benchmark
  must run on the Radeon (Settings -> System -> Display -> Graphics -> High performance)
- **Intel only** (t2-gmux modes 3/4, Radeon powered off) - t2-gmux warns not to power the Radeon on from Windows,
  so Apply, tests, restore and profile switching are locked and the agent does nothing. *Capture from MPT*
  (registry only) still works. The GPU restart itself also refuses a Radeon that is not present and OK

## Voltage calibration (why "Capture from MPT")
Besides the three voltage fields, the table has a linked field (offset 590): the voltage **rounded to the
6.25 mV regulator (VID) step, in Q2 (x4)** - 810 mV -> 812.5 -> 3250, 785 -> 787.5 -> 3150, 800 -> 3200
(captured on a real card; the earlier 4 x mV + 10 guess was disproved by 800 mV). Stock 3800 (= 950 mV) is the
factory SMU limit, not a point written by MPT. A voltage is offered once captured, or by the formula once at
least **4 captured points all match**. Until a point decides whether MPT rounds **up** or **to nearest**
(e.g. 790 mV: 3175 vs 3150), only voltages where both give the same value are offered; the app suggests
which voltage to capture next.
1. In MorePowerTool set *Maximum Voltage GFX* (nothing else), click *Write SPPT* (do not reboot).
2. Press **Import from MPT** in this app: voltage, power limit and clock go to the sliders and the registry is reset
   to recommended automatically. If MPT changed other bytes too, the import is refused and lists them (offset old->new).
   *Maximum Voltage SoC* is imported to the SoC slider (SMU voltage fields: 586/588 = min GFX/SoC,
   590 = max GFX, 592 = max SoC).
The point is stored in `calibration.json` and the app says whether it matches the formula; a single mismatch
turns the formula off. Voltage above 1050 mV (the VBIOS setting limit) is refused; 955-1050 mV is OC above the factory SMU cap.

## Measuring before/after (A/B)
`measure.py` (plain Python 3.9+, no packages) records what the GPU really does, so you can check that a change
(voltage, clock, power limit) took effect. Easiest: double-click **`measure_ab.bat`** in the app folder:
1. measurement **A**: state snapshot + 15 s idle + 10 s ramp + 120 s load (start a benchmark on the Radeon when asked)
2. change the setting in the app (*Apply*), close the benchmark, press a key
3. measurement **B**, then the comparison and a `measure_results_*.zip` in `%USERPROFILE%\gpu_undervolt_backup` to send

Each run saves `snapshot.json` (registry, driver, graphics mode, what is active according to `log.txt`),
`samples.csv` (1 s samples incl. all ADL sensors), `summary.json` and `report.txt` with checks under load:
voltage max <= set mV, clock p95 <= set MHz, power vs. limit (*not reached* = the GPU never hit the limit, so it
could not show). Manual: `py measure.py run A --note "45W"`, `py measure.py compare A B`, `py measure.py pack`;
`--expect 800/40/1400` overrides the values guessed from the log.

## Download .exe
GitHub Actions builds it on every push to `main`: **Actions -> latest run -> Artifacts -> GpuUndervolt-exe**.
Tag `v0.7.0` (`git tag v0.7.0 && git push origin v0.7.0`) creates a Release with the .exe.

## Run from source
```
pip install -r requirements.txt
python gpu_undervolt.py          # as administrator
python gpu_undervolt.py --demo   # preview without touching the registry
python selftest.py               # logic tests
```

## Warning
Writes to the registry and restarts the graphics driver; use at your own risk. No BIOS flashing.
The .exe is unsigned, so SmartScreen/antivirus may flag it - build it yourself from this source if in doubt.
