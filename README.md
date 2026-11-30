# GPU Undervolt / OC (Radeon Pro 5500M, A2141, Boot Camp)

Windowed tool (SK/EN switch) for undervolt, power limit and max clock of the Radeon Pro 5500M
with the [project-falcon](https://github.com/icywire/project-falcon) driver. Okienkovy nastroj (SK/EN).

![preview](docs/preview_en.png)

## Features
- **stock** = factory values from the VBIOS (1050 mV, 50 W, 1450 MHz); **recommended** = the working state
  from project-falcon (810 mV, 45 W, 1400 MHz) - highlighted in green
- sliders: voltage 700-900 mV (calibrated), power limit 20-55 W, clock 700-1500 MHz.
  **Amber = risk** only when a value is above **both** factory and recommended (50 W / 1450 MHz are factory,
  so they are not amber); only then the app asks for confirmation
- **presets** from a real card: Performance 1400 MHz / 800 mV, Efficient 1000 MHz / 730 mV,
  Quiet 700 MHz / 700 mV (voltages must be calibrated, see below)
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
Besides the three voltage fields, the table has a linked field (offset 590). The verified points fit
**590 = 4 x mV + 10** (810 mV -> 3250, 785 mV -> 3150; likely MaxVoltageGfx in Q2 = mV x 4). Stock 3800 (= 950 mV)
is the factory SMU limit, not a point written by MPT. Until the formula is confirmed, a voltage is offered only
after you capture it:
1. In MorePowerTool set *Maximum Voltage GFX* (nothing else), click *Write SPPT* (do not reboot).
2. Press **Capture from MPT** in this app, then immediately **Restore recommended**.
The point is stored in `calibration.json` and the app says whether it matches the formula. Once at least
**4 points all match**, every voltage in 5 mV steps (700-900 mV) becomes available; a single mismatch turns
the formula off. Voltage above 900 mV is refused.

## Download .exe
GitHub Actions builds it on every push to `main`: **Actions -> latest run -> Artifacts -> GpuUndervolt-exe**.
Tag `v0.6.0` (`git tag v0.6.0 && git push origin v0.6.0`) creates a Release with the .exe.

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
