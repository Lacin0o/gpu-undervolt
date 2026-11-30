# GPU Undervolt / OC (Radeon Pro 5500M, A2141, Boot Camp)

Windowed tool (SK/EN switch) for undervolt, power limit and max clock of the Radeon Pro 5500M
with the [project-falcon](https://github.com/icywire/project-falcon) driver. Okienkovy nastroj (SK/EN).

![preview](docs/preview_en.png)

## Features
- **stock** = factory values from the VBIOS (1050 mV, 50 W, 1450 MHz); **recommended** = the working state
  from project-falcon (810 mV, 45 W, 1400 MHz) - highlighted in green
- sliders also allow **OC** (power limit up to 55 W, clock up to 1500 MHz, calibrated voltages up to 900 mV);
  anything above recommended is shown in amber and needs confirmation
- **safe mode**: after the GPU restart the original table is put back into the registry, so a bad value
  cannot block the login (a crash while running is still possible)
- backups + `original.reg` (double-click in Safe Mode) in `%USERPROFILE%\gpu_undervolt_backup`
- live values (temperature, GFX clock, power, core voltage) read **directly from the AMD driver (ADL)**;
  HWiNFO is only a fallback. For HWiNFO enable *Settings -> Shared Memory Support* and keep the Sensors window
  open - the free version switches it off after 12 h. The source and any problem are shown in the app and
  written to `log.txt`

## Voltage calibration (why "Capture from MPT")
Besides the three voltage fields, the table has a linked field (offset 590) that is **not linear** in voltage
(810 mV -> 3250, 785 mV -> 3150, but stock 1050 mV -> 3800). Only 810 and 785 mV are verified, so other voltages
are offered only after you capture them yourself:
1. In MorePowerTool set *Maximum Voltage GFX* (nothing else), click *Write SPPT* (do not reboot).
2. Press **Capture from MPT** in this app, then immediately **Restore recommended**.
The point is stored in `calibration.json`. Voltage above 900 mV is refused.

## Download .exe
GitHub Actions builds it on every push to `main`: **Actions -> latest run -> Artifacts -> GpuUndervolt-exe**.
Tag `v0.4.0` (`git tag v0.4.0 && git push origin v0.4.0`) creates a Release with the .exe.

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
