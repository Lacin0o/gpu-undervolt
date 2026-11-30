"""
GPU Undervolt / OC v0.4.1 - Radeon Pro 5500M (A2141, Boot Camp, driver project-falcon)

Edits only power-play-table fields verified from register exports:
  GFX voltage (238/246/254 + linked field 590), power limit (494, 510), GFX max clock (816).
"stock" = factory values from your VBIOS, "recommended" = the working state from project-falcon.
Voltages other than 810/785 mV are only accepted after you capture them from MorePowerTool
(field 590 is not linear in voltage - see README).

Run (as admin):  pip install customtkinter  then  python gpu_undervolt.py
Preview without registry:  python gpu_undervolt.py --demo
EXE: see build_exe.bat / GitHub Actions workflow.
"""
import base64
import ctypes
import datetime
import json
import math
import queue
import struct
import subprocess
import sys
import threading
import time
import zlib
from collections import deque
from pathlib import Path

DEMO = "--demo" in sys.argv

CLASS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
VALUE = "PP_PhmSoftPowerPlayTable"
TABLE_LEN = 1674
V_OFFS, LINK_OFF = (238, 246, 254), 590
PL_OFFS, CLK_OFF = (494, 510), 816
ALLOWED_OFFS = set(V_OFFS) | {LINK_OFF} | set(PL_OFFS) | {CLK_OFF}
MV_LO, MV_HI = 700, 900            # napatie akceptovane v appke (stock max vo VBIOS je 1050 mV)
PL_MIN, PL_MAX = 30, 55            # stock 50 W
CLK_MIN, CLK_MAX, CLK_STEP = 1000, 1500, 50   # stock 1450 MHz
CALIB_DEFAULT = {810: 3250, 785: 3150}        # napatie (mV) -> hodnota pola 590 (overene)
DIR = Path.home() / "gpu_undervolt_backup"
PROFILE, CALIB_FILE, CONFIG = DIR / "profile.json", DIR / "calibration.json", DIR / "config.json"
TASK = "GpuUndervolt"

STOCK_B64 = "eNrrYuNhYHzE+IqDgWGHFQNDLQMISDPAQSEDMmAEYi4gXsXKwPCZhYHBjgVCg/A7JgjNwgrBWswMOIEO0CADNBzPAKFNGCHyIIwLNAAxHxDLMRAGjWwILMWCSW8DulMEqC5MGIJTgOw8IGZC8jMMpxCJ0f0Kw3uYMGmQepD9ExghWBLINsLhF0lo+BOikQEwZhl2vz+92okN01x0PkivDdj/mQzTGIqhEBX8KQCGBdCd3kAIA0u5lnJ9AMIbfBkCDWARJrgc7wNfuz/3lu0tmaFuDxFvsAeJ8zxVseu5zWH30JXdnpGRBbs4UL1S5yT7vaYbbL6XKuxTN2ywl7V4bgsSN5ZOsT/xntcOpMermtn+1ppddiDxXbei7P/cc7Mr819n/yKL+YDhzENgc6oXxNrv5mews3Q9blvBvQSo74AdE5I7kQEucR3GVawvmHFDA8bPLKh8O5YNSBBdPp7hA+MDpndM6OImjCwo9uhg8LWYFZDgBUbK4CrWzyzvmOxYPgMhCysLqxbQRAYmZqD7fzOC4lWDy4MXBDuEJURB8AsjCIJCBKiOgREYWNGQhMbExBLIYIyScycwYkIuBhMOE44w4XgGBWZGBhyBjQe88Vlok3fguU2x3lGb4uQq2whLkz2Jhy/bEKt/ChCisNkYSAaM4PLHjSQ9pwm4ZSQDADjL0hU="   # tovarenska tabulka z VBIOS (zlib+base64)
REPO_B64 = "eNrrYuNhYHzE+IqDgWGHFQNDLQMISDPAQSEDMmAEYi4gXsXKwPCZhYHBjgVCg/A7JgjNwgrBWswMOIEO0CADNBzPAKFNGCHyIIwLNAAxHxDLgdwEBBC3QRlooJENgUFuQqe3AbEIUF2YMASnANl5QMyE5GcYTiESo/sVhvcwYdIg9SD7JzBCsCSQbYTD35LQ8CdEIwNgzDLsfn96tRPQv7pocuh8kF4bsP8zGaYxFEMhKvhTAApzBgZvIISBpVxLuT4A4SaeBp4GsAgTXI73ga/dn3vL9pbMULeHiDfYg8R5nqrY9dzmsHvoym7PyMiCXRyoXqlzkv1e0w0230sV9qkbNtjLWjy3BYkbS6fYn3jPawfS41XNbH9rzS47kPiuW1H2f+652ZX5r7N/kcV8wHDmIbA51Qti7XfzM9hZuh63reBeAtR3wI4JyZ3IAJf4F8YK1hfMuKEB42cWVL4dywYkaMDYgqI+nuED4wOmB0zo+kwYWVDs0cHgazErIMELjJTBVayfWd4x2bF8BkIWVhZWLaCJDEzMQPf/ZgTFqwaXBy8IdghLiILgF0YQBIUIUB0DIzCwoiEJjYmJJZDBGCUbTmDEhFwMJhwmHGHC8QwKzIxIiQWkMcJyy17NmH5bruvKNrjy/xufhTZ5B57bFOsdtSlOrrKNsDTZk3j4sg0DkWAKEKKw2RhIBozg8seNJD2nCbhlJAMAPr7W2A=="     # overeny funkcny stav z repozitara (zlib+base64)

# ---------------------------------------------------------------- jazyk / language
STR = {
    "sk": {
        "e_len": "Neočakávaná dĺžka tabuľky: {n} B (očakávané {exp}).",
        "e_equal": "Polia, ktoré majú byť rovnaké, sa líšia.",
        "e_vals": "Neočakávané hodnoty v tabuľke: {f}",
        "e_mv": "Napätie {mv} mV nie je kalibrované. Pridaj ho cez „Zachytiť z MPT“.",
        "e_pl": "Power limit: {lo}-{hi} W.",
        "e_clk": "Takt: {lo}-{hi} MHz po {st} MHz.",
        "e_calib": "Tabuľka v registri nesedí s kalibráciou napätia.",
        "e_cap_range": "Napätie mimo {lo}-{hi} mV – zachytenie zrušené.",
        "e_cap_other": "Tabuľka obsahuje aj iné zmeny než napätie/power limit/takt – zachytenie zrušené.",
        "admin_yes": "● správca", "admin_no": "● bez práv správcu",
        "sub": "Odporúčané: {rmv} mV · {rpl} W · {rclk} MHz   |   Stock (VBIOS): {smv} mV · {spl} W · {sclk} MHz   |   Vybrané: {mv} mV · {pl} W · {clk} MHz",
        "p_mv": "Napätie GFX", "p_pl": "Power limit", "p_clk": "Max takt GFX",
        "g_stock": "stock", "g_rec": "odporúčané",
        "delta": "{d:+d} {u} oproti stock ({p:+.0f} %)", "oc_tag": "   ⚠ OC (nad odporúčané)",
        "live": "Živé hodnoty", "l_temp": "Teplota GPU", "l_clk": "Takt GFX", "l_pw": "Príkon", "l_volt": "Napätie jadra",
        "src_adl": "Zdroj: ovládač AMD (ADL) – HWiNFO netreba.",
        "hw_none": "Živé hodnoty nedostupné: ovládač AMD ich neposkytol a HWiNFO nebeží. Spusti HWiNFO64, nechaj otvorené okno Sensors a zapni Settings → Shared Memory Support. Podrobnosti v log.txt.",
        "hw_stale": "HWiNFO beží, ale zdieľaná pamäť sa neaktualizuje – vo free verzii sa vypína po 12 h (znova ju zapni v Settings) alebo je zavreté okno Sensors.",
        "hw_ok": "Zdroj: HWiNFO (názvy senzorov sú v log.txt).",
        "hw_nosens": "HWiNFO beží, ale senzor AMD GPU sa nenašiel (zoznam senzorov je v log.txt).",
        "hw_nomatch": "HWiNFO vidí GPU, ale nespoznal som názvy hodnôt – pošli log.txt.",
        "sw_temp": "Dočasne (bezpečné): po reštarte GPU vrátiť pôvodnú tabuľku do registra",
        "sw_auto": "Uplatniť profil po prihlásení (úloha v Plánovači)",
        "b_apply": "Použiť", "b_restore": "Obnoviť odporúčané", "b_stock": "Test: továrenské",
        "b_folder": "Priečinok záloh", "b_capture": "Zachytiť z MPT",
        "pre_lbl": "Predvoľby:", "pre_rec": "Odporúčané", "pre_m25": "−25 mV", "pre_cool": "Chladnejší", "pre_oc": "Mierny OC",
        "pre_note": "(overené je len Odporúčané)",
        "help_cap": "Nové napätie (aj pre OC): v MPT nastav Max voltage GFX, daj Write SPPT, tu stlač „Zachytiť z MPT“ a hneď „Obnoviť odporúčané“.",
        "k_found": "Kľúč karty: {key}. Zálohy: {dir}", "demo": "   [DEMO – nič sa nezapisuje]",
        "no_admin": "Nespustené ako správca – zápis do registra nepôjde.", "no_gpu": "Karta 5500M sa v registri nenašla.",
        "load_fail": "Načítanie zlyhalo: {e}",
        "working": "… pracujem (obraz môže na pár sekúnd zablikať)",
        "applied": "Použité {mv} mV / {pl} W / {clk} MHz ({mode}). Reštart GPU: {r}",
        "m_temp": "dočasne", "m_perm": "trvalo", "r_ok": "OK", "r_fail": "ZLYHAL (použi restart64-gpu.exe)",
        "stock_done": "Továrenské hodnoty (SPPT zmazaná, potom vrátený základ). Reštart GPU: {r}. Po teste daj Použiť.",
        "restore_done": "Obnovený odporúčaný stav. Reštart GPU: {r}",
        "auto_on": "Uplatnenie po prihlásení: zapnuté ({r})", "auto_off": "Uplatnenie po prihlásení: vypnuté ({r})",
        "err": "Chyba: {e}",
        "cap_ok": "Zachytené: {mv} mV → pole 590 = {v}. Teraz klikni „Obnoviť odporúčané“ (a vráť hodnoty v MPT).",
        "oc_title": "Hodnoty nad odporúčané",
        "oc_text": "Zvolil si hodnoty nad odporúčané (OC). Vyššie napätie/takt/príkon zvyšuje teplotu a môže spôsobiť pád ovládača.\n\nDočasný režim chráni pred sivou obrazovkou po reštarte, ale pád počas behu nie.\n\nPokračovať?",
    },
    "en": {
        "e_len": "Unexpected table length: {n} B (expected {exp}).",
        "e_equal": "Fields that should be identical differ.",
        "e_vals": "Unexpected values in table: {f}",
        "e_mv": "Voltage {mv} mV is not calibrated. Add it with \"Capture from MPT\".",
        "e_pl": "Power limit: {lo}-{hi} W.",
        "e_clk": "Clock: {lo}-{hi} MHz in {st} MHz steps.",
        "e_calib": "The registry table does not match the voltage calibration.",
        "e_cap_range": "Voltage outside {lo}-{hi} mV - capture cancelled.",
        "e_cap_other": "The table contains changes other than voltage/power limit/clock - capture cancelled.",
        "admin_yes": "● admin", "admin_no": "● not admin",
        "sub": "Recommended: {rmv} mV · {rpl} W · {rclk} MHz   |   Stock (VBIOS): {smv} mV · {spl} W · {sclk} MHz   |   Selected: {mv} mV · {pl} W · {clk} MHz",
        "p_mv": "GFX voltage", "p_pl": "Power limit", "p_clk": "GFX max clock",
        "g_stock": "stock", "g_rec": "recommended",
        "delta": "{d:+d} {u} vs stock ({p:+.0f} %)", "oc_tag": "   ⚠ OC (above recommended)",
        "live": "Live values", "l_temp": "GPU temperature", "l_clk": "GFX clock", "l_pw": "Power", "l_volt": "Core voltage",
        "src_adl": "Source: AMD driver (ADL) – no HWiNFO needed.",
        "hw_none": "No live values: the AMD driver did not provide them and HWiNFO is not running. Start HWiNFO64, keep the Sensors window open and enable Settings → Shared Memory Support. Details in log.txt.",
        "hw_stale": "HWiNFO is running but shared memory is not updating – the free version turns it off after 12 h (re-enable it in Settings) or the Sensors window is closed.",
        "hw_ok": "Source: HWiNFO (sensor names are in log.txt).",
        "hw_nosens": "HWiNFO is running but no AMD GPU sensor was found (sensor list is in log.txt).",
        "hw_nomatch": "HWiNFO sees the GPU but the value names were not recognised – send log.txt.",
        "sw_temp": "Temporary (safe): put the original table back into the registry after the GPU restart",
        "sw_auto": "Apply profile at login (Task Scheduler)",
        "b_apply": "Apply", "b_restore": "Restore recommended", "b_stock": "Test: factory (stock)",
        "b_folder": "Backup folder", "b_capture": "Capture from MPT",
        "pre_lbl": "Presets:", "pre_rec": "Recommended", "pre_m25": "−25 mV", "pre_cool": "Cooler", "pre_oc": "Mild OC",
        "pre_note": "(only Recommended is verified)",
        "help_cap": "New voltage (also for OC): set Max voltage GFX in MPT, click Write SPPT, press \"Capture from MPT\" here, then immediately \"Restore recommended\".",
        "k_found": "Card key: {key}. Backups: {dir}", "demo": "   [DEMO - nothing is written]",
        "no_admin": "Not running as admin - registry writes will fail.", "no_gpu": "5500M card not found in the registry.",
        "load_fail": "Loading failed: {e}",
        "working": "… working (the screen may flicker for a few seconds)",
        "applied": "Applied {mv} mV / {pl} W / {clk} MHz ({mode}). GPU restart: {r}",
        "m_temp": "temporary", "m_perm": "permanent", "r_ok": "OK", "r_fail": "FAILED (use restart64-gpu.exe)",
        "stock_done": "Factory values (SPPT deleted, then the original restored). GPU restart: {r}. Press Apply after the test.",
        "restore_done": "Recommended state restored. GPU restart: {r}",
        "auto_on": "Apply at login: enabled ({r})", "auto_off": "Apply at login: disabled ({r})",
        "err": "Error: {e}",
        "cap_ok": "Captured: {mv} mV → field 590 = {v}. Now click \"Restore recommended\" (and revert the values in MPT).",
        "oc_title": "Values above recommended",
        "oc_text": "You selected values above the recommended ones (OC). Higher voltage/clock/power raises temperature and can crash the driver.\n\nTemporary mode protects against a grey screen after reboot, but not against a crash while running.\n\nContinue?",
    },
}
LANG = "sk"


def tr(k, **kw):
    s = STR.get(LANG, STR["sk"]).get(k) or STR["sk"][k]
    return s.format(**kw) if kw else s


def detect_lang():
    try:
        if sys.platform == "win32":
            import locale
            lid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "sk" if locale.windows_locale.get(lid, "").lower().startswith(("sk", "cs")) else "en"
    except Exception:
        pass
    return "sk"


def load_config():
    global LANG
    LANG = detect_lang()
    try:
        c = json.loads(CONFIG.read_text())
        if c.get("lang") in STR:
            LANG = c["lang"]
    except Exception:
        pass


def save_config():
    DIR.mkdir(exist_ok=True)
    CONFIG.write_text(json.dumps({"lang": LANG}))


# ---------------------------------------------------------------- cista logika
def _unpack(s):
    return zlib.decompress(base64.b64decode(s))


def u16(b, o):
    return int.from_bytes(b[o:o + 2], "little")


def put16(b, o, v):
    b[o:o + 2] = int(v).to_bytes(2, "little")


def read_fields(t):
    if len(t) != TABLE_LEN:
        raise ValueError(tr("e_len", n=len(t), exp=TABLE_LEN))
    mv, pl = {u16(t, o) for o in V_OFFS}, {u16(t, o) for o in PL_OFFS}
    if len(mv) != 1 or len(pl) != 1:
        raise ValueError(tr("e_equal"))
    f = {"mv": mv.pop(), "pl": pl.pop(), "clk": u16(t, CLK_OFF)}
    if not (600 <= f["mv"] <= 1200 and 10 <= f["pl"] <= 200 and 300 <= f["clk"] <= 3000):
        raise ValueError(tr("e_vals", f=f))
    return f


STOCK = read_fields(_unpack(STOCK_B64))


def pl_values():
    return list(range(PL_MIN, PL_MAX + 1))


def clk_values():
    return list(range(CLK_MIN, CLK_MAX + 1, CLK_STEP))


def load_calib():
    c = dict(CALIB_DEFAULT)
    try:
        for k, v in json.loads(CALIB_FILE.read_text()).items():
            if MV_LO <= int(k) <= MV_HI and 0 <= int(v) < 65536:
                c[int(k)] = int(v)
    except Exception:
        pass
    return c


def save_calib(c):
    DIR.mkdir(exist_ok=True)
    CALIB_FILE.write_text(json.dumps({str(k): v for k, v in sorted(c.items())}))


def check_targets(mv, pl, clk, calib):
    if mv not in calib:
        raise ValueError(tr("e_mv", mv=mv))
    if pl not in pl_values():
        raise ValueError(tr("e_pl", lo=PL_MIN, hi=PL_MAX))
    if clk not in clk_values():
        raise ValueError(tr("e_clk", lo=CLK_MIN, hi=CLK_MAX, st=CLK_STEP))


def apply_fields(base, mv, pl, clk, calib):
    """Nova tabulka = base + zmeny; ostatne bajty sa nemenia."""
    check_targets(mv, pl, clk, calib)
    cur = read_fields(base)
    if cur["mv"] in calib and u16(base, LINK_OFF) != calib[cur["mv"]]:
        raise ValueError(tr("e_calib"))
    new = bytearray(base)
    for o in V_OFFS:
        put16(new, o, mv)
    put16(new, LINK_OFF, calib[mv])
    for o in PL_OFFS:
        put16(new, o, pl)
    put16(new, CLK_OFF, clk)
    return bytes(new)


def capture_point(table, base):
    """Z tabulky zapisanej cez MPT vyberie (napatie, hodnota pola 590); odmietne cudzie zmeny."""
    f = read_fields(table)
    if not MV_LO <= f["mv"] <= MV_HI:
        raise ValueError(tr("e_cap_range", lo=MV_LO, hi=MV_HI))
    for o in range(0, TABLE_LEN - 1, 2):
        if table[o:o + 2] != base[o:o + 2] and o not in ALLOWED_OFFS:
            raise ValueError(tr("e_cap_other"))
    return f["mv"], u16(table, LINK_OFF)


def reg_text(key, table):
    return ("Windows Registry Editor Version 5.00\r\n\r\n"
            f"[HKEY_LOCAL_MACHINE\\{CLASS}\\{key}]\r\n"
            f'"{VALUE}"=hex:{",".join(f"{x:02x}" for x in table)}\r\n')


# ---------------------------------------------------------------- Windows (v --demo simulovane)
_demo_reg = {"t": None}


def find_gpu_key():
    if DEMO:
        return "0000"
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, CLASS) as root:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(root, i)
            except OSError:
                return None
            i += 1
            if not name.isdigit():
                continue
            try:
                with winreg.OpenKey(root, name) as k:
                    if "5500M" in winreg.QueryValueEx(k, "DriverDesc")[0]:
                        return name
            except OSError:
                continue


def read_table(key):
    if DEMO:
        if _demo_reg["t"] is None:
            raise FileNotFoundError
        return _demo_reg["t"]
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{CLASS}\\{key}") as k:
        return bytes(winreg.QueryValueEx(k, VALUE)[0])


def write_table(key, data):
    if DEMO:
        _demo_reg["t"] = bytes(data)
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{CLASS}\\{key}", 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, VALUE, 0, winreg.REG_BINARY, bytes(data))


def delete_table(key):
    if DEMO:
        _demo_reg["t"] = None
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, f"{CLASS}\\{key}", 0, winreg.KEY_SET_VALUE) as k:
        winreg.DeleteValue(k, VALUE)


def ps(cmd):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def restart_gpu():
    if DEMO:
        time.sleep(0.6)
        return True, ""
    code, out = ps("$d = Get-PnpDevice -Class Display | Where-Object { $_.FriendlyName -match '5500M' } "
                   "| Select-Object -First 1; if (-not $d) { exit 2 }; pnputil /restart-device $d.InstanceId")
    return code == 0, out


def wait_gpu_ready(timeout=40):
    if DEMO:
        return True
    end = time.time() + timeout
    while time.time() < end:
        _, out = ps("(Get-PnpDevice -Class Display | Where-Object { $_.FriendlyName -match '5500M' }).Status")
        if "OK" in out:
            time.sleep(5)
            return True
        time.sleep(2)
    return False


def load_base(key):
    """Odporucany (overeny) stav. Pri prvom spusteni sa ulozi original.bin + original.reg pre Safe Mode."""
    DIR.mkdir(exist_ok=True)
    orig = DIR / "original.bin"
    if orig.exists():
        return orig.read_bytes()
    try:
        cur = read_table(key)
    except FileNotFoundError:
        cur = _unpack(REPO_B64)
    read_fields(cur)
    orig.write_bytes(cur)
    (DIR / "original.reg").write_bytes(b"\xff\xfe" + reg_text(key, cur).encode("utf-16-le"))
    return cur


def apply_live(key, base, new, temporary):
    """Zapis (alebo zmazanie, ak new is None) -> restart GPU -> (docasne) vratenie zakladnej tabulky."""
    if new is None:
        delete_table(key)
    else:
        write_table(key, new)
    ok, out = False, ""
    try:
        ok, out = restart_gpu()
        if ok:
            wait_gpu_ready()
    finally:
        if temporary:
            write_table(key, base)
    return ok, out


def log(msg):
    DIR.mkdir(exist_ok=True)
    with open(DIR / "log.txt", "a", encoding="utf-8") as f:
        f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def is_admin():
    if DEMO:
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def autostart(enable):
    if DEMO:
        return True
    if not enable:
        return subprocess.run(["schtasks", "/Delete", "/TN", TASK, "/F"], capture_output=True, text=True).returncode == 0
    if getattr(sys, "frozen", False):  # zabalene do .exe (PyInstaller)
        tr_ = f'"{sys.executable}" --apply-profile'
    else:
        exe = Path(sys.executable)
        exe = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
        tr_ = f'"{exe}" "{Path(__file__).resolve()}" --apply-profile'
    r = subprocess.run(["schtasks", "/Create", "/TN", TASK, "/SC", "ONLOGON", "/DELAY", "0000:30",
                        "/RL", "HIGHEST", "/F", "/TR", tr_], capture_output=True, text=True)
    return r.returncode == 0


def apply_profile():
    try:
        key = find_gpu_key()
        base = load_base(key)
        p = json.loads(PROFILE.read_text())
        ok, _ = apply_live(key, base, apply_fields(base, p["mv"], p["pl"], p["clk"], load_calib()), temporary=True)
        log(f"apply-profile {p}: restart {'OK' if ok else 'FAIL'}")
    except Exception as e:  # noqa: BLE001
        log(f"apply-profile error: {e}")


# ---------------------------------------------------------------- live hodnoty: ovladac AMD (ADL), zaloha HWiNFO
PMLOG_N = 256                                         # ADL_PMLOG_MAX_SENSORS
PMLOG = {"clk": 1, "temp": 8, "volt": 21, "pw": 23}   # GFXCLK, TEMPERATURE_EDGE, GFX_VOLTAGE, ASIC_POWER (ADL_PMLOG_SENSORS)
PMLOG_BUF = 4 + 8 * PMLOG_N + 64


def parse_pmlog(raw):
    """ADLPMLogDataOutput {int size; {int supported; int value} sensors[256]} -> {temp, clk, pw, volt}.
    Poradie size/sensors sa overi podla priznakov 'supported' (musia byt 0/1). None = nespoznane."""
    for start in (4, 0):
        pairs = [struct.unpack_from("<ii", raw, start + 8 * i) for i in range(PMLOG_N)]
        if all(s in (0, 1) for s, _ in pairs) and any(s for s, _ in pairs):
            break
    else:
        return None
    out = {k: float(pairs[i][1]) for k, i in PMLOG.items() if pairs[i][0]}
    if "volt" in out:
        out["volt"] = out["volt"] / 1000 if out["volt"] > 10 else out["volt"]   # ADL dava mV
    if "temp" in out and not -20 < out["temp"] < 150:
        del out["temp"]
    return out


class Adl:
    """Senzory priamo z ovladaca AMD (atiadlxx.dll) - netreba HWiNFO."""

    RETRY = 10

    def __init__(self):
        self.dll = self.ctx = self.idx = None
        self.next_try, self.err_logged = 0.0, set()
        self.buf = ctypes.create_string_buffer(PMLOG_BUF)

    def _fail(self, msg):
        if msg not in self.err_logged:
            self.err_logged.add(msg)
            log(f"ADL: {msg}")
        self.idx = None
        self.next_try = time.time() + self.RETRY
        return None

    def _query(self, i):
        ctypes.memset(self.buf, 0, PMLOG_BUF)
        r = self.dll.ADL2_New_QueryPMLogData_Get(self.ctx, i, self.buf)
        return parse_pmlog(self.buf.raw) if r >= 0 else None

    def _init(self):
        if self.dll is None:
            try:
                self.dll = ctypes.CDLL("atiadlxx.dll" if struct.calcsize("P") == 8 else "atiadlxy.dll")
                malloc = ctypes.cdll.msvcrt.malloc
                malloc.restype, malloc.argtypes = ctypes.c_void_p, [ctypes.c_size_t]
                cbt = ctypes.WINFUNCTYPE(ctypes.c_void_p, ctypes.c_int)
                self._cb = cbt(lambda n: malloc(n))  # referencia musi zostat nazive
                self.dll.ADL2_Main_Control_Create.argtypes = [cbt, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)]
                self.dll.ADL2_New_QueryPMLogData_Get.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
                self.dll.ADL2_Adapter_NumberOfAdapters_Get.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
            except (OSError, AttributeError) as e:
                self.dll = None
                return self._fail(f"kniznica/funkcia nedostupna: {e}")
        if self.ctx is None:
            ctx = ctypes.c_void_p()
            r = self.dll.ADL2_Main_Control_Create(self._cb, 1, ctypes.byref(ctx))
            if r < 0:
                return self._fail(f"ADL2_Main_Control_Create = {r}")
            self.ctx = ctx
        n = ctypes.c_int()
        self.dll.ADL2_Adapter_NumberOfAdapters_Get(self.ctx, ctypes.byref(n))
        for i in range(n.value):
            if self._query(i):
                self.idx = i
                log(f"ADL: adapter {i} z {n.value}, PMLog OK")
                return True
        return self._fail(f"ziadny z {n.value} adapterov nevratil PMLog data")

    def read(self):
        if sys.platform != "win32":
            return None
        try:
            if self.idx is None:
                if time.time() < self.next_try or not self._init():
                    return None
            d = self._query(self.idx)
            # po restarte GPU (pnputil) moze byt kontext neplatny -> o chvilu znova inicializovat
            return d if d else self._fail("dotaz zlyhal (restart GPU?)")
        except Exception as e:  # noqa: BLE001
            return self._fail(f"chyba: {e}")


def pick_hwinfo(rows):
    """rows = [(label, unit, value)] senzorov AMD GPU -> {temp, clk, pw, volt} podla priorit nazvov."""
    def first(cond, prefer=()):
        cands = [(l.lower(), v) for l, u, v in rows if cond(l.lower(), u)]
        for p in prefer:
            for l, v in cands:
                if p in l:
                    return v
        return cands[0][1] if cands else None

    no = lambda l, *w: not any(x in l for x in w)  # noqa: E731
    found = {
        "temp": first(lambda l, u: "temp" in l and u.endswith("C") and no(l, "hot", "junction", "mem", "vr", "liquid"),
                      ("gpu temperature", "edge")),
        "clk": first(lambda l, u: "clock" in l and u.lower() == "mhz" and no(l, "mem", "soc", "video", "vclk", "dclk", "fclk"),
                     ("gpu clock", "gfx")),
        "pw": first(lambda l, u: "power" in l and u == "W" and no(l, "limit"), ("asic", "ppt", "total", "gpu power")),
        "volt": first(lambda l, u: "voltage" in l and u == "V" and no(l, "mem", "soc", "vddci", "mvdd"),
                      ("core", "vddc", "gfx")),
    }
    return {k: v for k, v in found.items() if v is not None}


class Hwinfo:
    """HWiNFO Shared Memory (Global\\HWiNFO_SENS_SM2). read() -> (data | None, stavovy kluc)."""
    SIG = 0x53695748  # 'HWiS'
    STALE = 30        # s bez aktualizacie = HWiNFO uz zdielanu pamat neplni (12 h limit free verzie, zavrete Sensors)

    def __init__(self):
        self.h = self.p = None
        self.logged = set()

    def _log_once(self, tag, msg):
        if tag not in self.logged:
            self.logged.add(tag)
            log(msg)

    def _open(self):
        k = ctypes.windll.kernel32
        k.OpenFileMappingW.restype = ctypes.c_void_p
        k.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        k.MapViewOfFile.restype = ctypes.c_void_p
        k.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        h = k.OpenFileMappingW(4, 0, "Global\\HWiNFO_SENS_SM2")
        if not h:
            self._log_once("open", f"HWiNFO: OpenFileMapping zlyhalo (GetLastError={k.GetLastError()})")
            return False
        p = k.MapViewOfFile(h, 4, 0, 0, 0)
        if not p:
            k.CloseHandle(ctypes.c_void_p(h))
            return False
        self.h, self.p = h, p
        return True

    def close(self):
        try:
            k = ctypes.windll.kernel32
            if self.p:
                k.UnmapViewOfFile(ctypes.c_void_p(self.p))
            if self.h:
                k.CloseHandle(ctypes.c_void_p(self.h))
        except Exception:
            pass
        self.h = self.p = None

    def read(self):
        if sys.platform != "win32":
            return None, "hw_none"
        try:
            if not self.p and not self._open():
                return None, "hw_none"
            hdr = struct.unpack("<IIIqIIIIII", ctypes.string_at(self.p, 44))
            if hdr[0] != self.SIG:
                self.close()
                return None, "hw_none"
            if abs(time.time() - hdr[3]) > self.STALE:
                self._log_once("stale", f"HWiNFO: data stare {time.time() - hdr[3]:.0f} s")
                self.close()            # drzat stary handle by navzdy ukazovalo zamrznute hodnoty
                return None, "hw_stale"
            _, _, _, _, so, ss, sn, ro, rs, rn = hdr
            buf = ctypes.string_at(self.p, max(so + ss * sn, ro + rs * rn))
            dec = lambda b: b.split(b"\0")[0].decode("cp1252", "replace")  # noqa: E731
            names = [dec(buf[so + i * ss + 8:so + i * ss + 136]) for i in range(sn)]
            self._log_once("names", "HWiNFO senzory: " + " | ".join(names))
            amd = {i for i, n in enumerate(names) if any(s in n.lower() for s in ("radeon", "5500m", "navi"))}
            if not amd:
                return None, "hw_nosens"
            rows = []
            for i in range(rn):
                b = ro + i * rs
                if struct.unpack_from("<I", buf, b + 4)[0] in amd:
                    rows.append((dec(buf[b + 140:b + 268]) or dec(buf[b + 12:b + 140]), dec(buf[b + 268:b + 284]),
                                 struct.unpack_from("<d", buf, b + 284)[0]))
            self._log_once("rows", "HWiNFO hodnoty AMD:\n  " + "\n  ".join(f"{l} [{u}] = {v:.3f}" for l, u, v in rows))
            out = pick_hwinfo(rows)
            return (out, "hw_ok") if out else (None, "hw_nomatch")
        except Exception as e:  # noqa: BLE001
            self._log_once(f"err{e}", f"HWiNFO chyba: {e}")
            self.close()
            return None, "hw_none"


class Live:
    """Najprv ovladac AMD (ADL), ak nedava data, tak HWiNFO. read() -> (data | None, stavovy kluc)."""

    def __init__(self):
        self.adl, self.hw, self.t0 = Adl(), Hwinfo(), time.time()

    def read(self):
        if DEMO:
            t = time.time() - self.t0
            return ({"temp": 62 + 6 * math.sin(t / 7) + 1.5 * math.sin(t * 1.7), "clk": 1330 + 60 * math.sin(t / 3),
                     "pw": 38 + 5 * math.sin(t / 4), "volt": 0.78 + 0.01 * math.sin(t)}, "src_adl")
        d = self.adl.read()
        if d:
            return d, "src_adl"
        return self.hw.read()


# ---------------------------------------------------------------- GUI
BG, CARD, CARD2 = "#111317", "#1a1d23", "#232731"
TXT, DIM = "#e8eaed", "#8b93a1"
ACC, ACC_D, AMB, AMB_D = "#4cc2ff", "#1f5a78", "#fbbf24", "#6b5418"
GOOD, WARN = "#4ade80", "#fbbf24"
FONT = "Segoe UI"


def run_gui():
    import tkinter as tk
    from tkinter import messagebox
    import customtkinter as ctk

    load_config()

    class Gauge(tk.Canvas):
        """Posuvnik: povolene hodnoty (znacky), stock z VBIOS, odporucana hodnota a aktualna volba."""

        def __init__(self, master, lo, hi, get_vals, rec, stock):
            super().__init__(master, height=74, bg=CARD, highlightthickness=0, cursor="hand2")
            self.lo, self.hi, self.get_vals, self.rec, self.stock = lo, hi, get_vals, rec, stock
            self.value, self.on_change = rec, None
            self.bind("<Configure>", lambda e: self.draw())
            self.bind("<Button-1>", self._mouse)
            self.bind("<B1-Motion>", self._mouse)

        def _span(self):
            return max(self.winfo_width(), 60) - 36

        def x(self, v):
            return 18 + (v - self.lo) / (self.hi - self.lo) * self._span()

        def _mouse(self, e):
            v = self.lo + (e.x - 18) / self._span() * (self.hi - self.lo)
            self.set(min(self.get_vals(), key=lambda a: abs(a - v)), True)

        def set(self, v, notify=False):
            self.value = v
            self.draw()
            if notify and self.on_change:
                self.on_change()

        def draw(self):
            self.delete("all")
            vals, y = sorted(self.get_vals()), 44
            self.create_line(self.x(self.lo), y, self.x(self.hi), y, fill=CARD2, width=6, capstyle="round")
            lo_v, hi_v = vals[0], vals[-1]
            self.create_line(self.x(lo_v), y, self.x(min(self.rec, hi_v)), y, fill=ACC_D, width=6, capstyle="round")
            if hi_v > self.rec:
                self.create_line(self.x(self.rec), y, self.x(hi_v), y, fill=AMB_D, width=6, capstyle="round")
            if len(vals) <= 40:
                for a in vals:
                    self.create_line(self.x(a), y - 6, self.x(a), y + 6, fill=DIM, width=1)
            oc = self.value > self.rec
            self.create_line(self.x(self.lo), y, self.x(self.value), y, fill=AMB if oc else ACC, width=6, capstyle="round")
            sx = self.x(self.stock)
            self.create_line(sx, y - 12, sx, y + 12, fill=TXT, width=2)
            self.create_text(sx, y - 20, text=f"{tr('g_stock')} {self.stock}", fill=TXT, font=(FONT, 9),
                             anchor="s" if sx < self.winfo_width() - 60 else "se")
            bx = self.x(self.rec)
            self.create_polygon(bx - 5, y + 12, bx + 5, y + 12, bx, y + 5, fill=GOOD, outline="")
            self.create_text(bx, y + 14, text=f"{tr('g_rec')} {self.rec}", fill=GOOD, font=(FONT, 9), anchor="n")
            vx = self.x(self.value)
            self.create_oval(vx - 9, y - 9, vx + 9, y + 9, fill=AMB if oc else ACC, outline=BG, width=3)

    class Spark(tk.Canvas):
        def __init__(self, master, color, fmt="{:.0f}"):
            super().__init__(master, height=86, bg=CARD, highlightthickness=0)
            self.title_key, self.unit, self.color, self.fmt = "", "", color, fmt
            self.vals = deque(maxlen=120)
            self.bind("<Configure>", lambda e: self.draw())

        def push(self, v):
            if v is not None:
                self.vals.append(v)
            self.draw()

        def draw(self):
            self.delete("all")
            w, h = max(self.winfo_width(), 80), 86
            self.create_text(4, 4, text=tr(self.title_key), fill=DIM, font=(FONT, 10), anchor="nw")
            if not self.vals:
                self.create_text(w - 4, 4, text="–", fill=DIM, font=(FONT, 16, "bold"), anchor="ne")
                return
            self.create_text(w - 4, 2, text=f"{self.fmt.format(self.vals[-1])} {self.unit}", fill=TXT,
                             font=(FONT, 16, "bold"), anchor="ne")
            lo, hi = min(self.vals), max(self.vals)
            if hi - lo < 1e-6:
                lo, hi = lo - 1, hi + 1
            n, pts = len(self.vals), []
            for i, v in enumerate(self.vals):
                pts += [6 + i * (w - 12) / max(n - 1, 1), h - 8 - (v - lo) / (hi - lo) * (h - 42)]
            if len(pts) >= 4:
                self.create_line(*pts, fill=self.color, width=2, smooth=True)

    key = find_gpu_key()
    q, live = queue.Queue(), Live()
    calib = load_calib()
    ctk.set_appearance_mode("dark")
    app = ctk.CTk(fg_color=BG)
    app.title("GPU Undervolt")
    app.geometry("1040x940")
    app.minsize(1000, 900)
    texts = []  # funkcie, ktore po zmene jazyka znova nastavia texty

    def retext():
        for f in texts:
            f()

    # --- hlavicka
    head = ctk.CTkFrame(app, fg_color="transparent")
    head.pack(fill="x", padx=22, pady=(18, 6))
    ctk.CTkLabel(head, text="Radeon Pro 5500M", font=(FONT, 26, "bold"), text_color=TXT).pack(side="left")

    def on_lang(v):
        global LANG
        LANG = v.lower()
        save_config()
        retext()

    seg = ctk.CTkSegmentedButton(head, values=["SK", "EN"], command=on_lang, width=90, selected_color="#2a7fb0",
                                 selected_hover_color="#2a7fb0", text_color=TXT, unselected_color=CARD2)
    seg.set(LANG.upper())
    seg.pack(side="right", padx=(10, 0))
    pill = ctk.CTkLabel(head, text="", font=(FONT, 12), fg_color=CARD, corner_radius=12, padx=12, pady=4)
    pill.pack(side="right")
    texts.append(lambda: pill.configure(text=tr("admin_yes") if is_admin() else tr("admin_no"),
                                        text_color=GOOD if is_admin() else WARN))
    sub = ctk.CTkLabel(app, text="", font=(FONT, 12), text_color=DIM)
    sub.pack(anchor="w", padx=24)

    body = ctk.CTkFrame(app, fg_color="transparent")
    body.pack(fill="both", expand=True, padx=16, pady=8)
    body.columnconfigure(0, weight=3)
    body.columnconfigure(1, weight=2)
    left = ctk.CTkFrame(body, fg_color="transparent")
    left.grid(row=0, column=0, sticky="nsew", padx=6)
    right = ctk.CTkFrame(body, fg_color=CARD, corner_radius=16)
    right.grid(row=0, column=1, sticky="nsew", padx=6)

    # --- zakladny (odporucany) stav
    try:
        rec = read_fields(load_base(key))
        load_err = ""
    except Exception as e:  # noqa: BLE001
        rec, load_err = {"mv": 810, "pl": 45, "clk": 1400}, str(e)

    gauges = {}

    def refresh_sub():
        if not gauges:
            return
        sub.configure(text=tr("sub", rmv=rec["mv"], rpl=rec["pl"], rclk=rec["clk"], smv=STOCK["mv"], spl=STOCK["pl"],
                              sclk=STOCK["clk"], mv=gauges["mv"].value, pl=gauges["pl"].value, clk=gauges["clk"].value))

    def make_card(k, unit, lo, hi, get_vals):
        f = ctk.CTkFrame(left, fg_color=CARD, corner_radius=16)
        f.pack(fill="x", pady=6)
        top = ctk.CTkFrame(f, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        name = ctk.CTkLabel(top, text="", font=(FONT, 14), text_color=DIM)
        name.pack(side="left")
        val = ctk.CTkLabel(top, text="", font=(FONT, 26, "bold"), text_color=ACC)
        val.pack(side="right")
        delta = ctk.CTkLabel(f, text="", font=(FONT, 12), text_color=DIM, anchor="w")
        g = Gauge(f, lo, hi, get_vals, rec[k], STOCK[k])
        g.pack(fill="x", padx=10, pady=(2, 0))
        delta.pack(fill="x", padx=18, pady=(0, 10))
        gauges[k] = g

        def upd():
            v = g.value
            name.configure(text=tr("p_" + k))
            val.configure(text=f"{v} {unit}", text_color=AMB if v > rec[k] else ACC)
            d = v - STOCK[k]
            txt = tr("delta", d=d, u=unit, p=d / STOCK[k] * 100) + (tr("oc_tag") if v > rec[k] else "")
            delta.configure(text=txt, text_color=WARN if v > rec[k] or d > 0 else GOOD if d < 0 else DIM)
            g.draw()
        g.on_change = lambda: (upd(), refresh_sub())
        texts.append(upd)
        texts.append(refresh_sub)

    make_card("mv", "mV", 700, STOCK["mv"], lambda: sorted(calib))
    make_card("pl", "W", 25, 60, pl_values)
    make_card("clk", "MHz", 900, 1550, clk_values)

    # --- predvolby
    pre = ctk.CTkFrame(left, fg_color="transparent")
    pre.pack(fill="x", pady=(4, 0))
    pre_lbl = ctk.CTkLabel(pre, text="", font=(FONT, 12), text_color=DIM)
    pre_lbl.pack(side="left", padx=(6, 6))
    texts.append(lambda: pre_lbl.configure(text=tr("pre_lbl")))

    def preset(mv, pl, clk):
        for k, v in (("mv", mv), ("pl", pl), ("clk", clk)):
            if v in gauges[k].get_vals():
                gauges[k].set(v, True)

    for tk_, vals in (("pre_rec", (rec["mv"], rec["pl"], rec["clk"])), ("pre_m25", (785, rec["pl"], rec["clk"])),
                      ("pre_cool", (785, 40, 1350)), ("pre_oc", (rec["mv"], 50, 1450))):
        bt = ctk.CTkButton(pre, text="", width=96, height=28, corner_radius=14, fg_color=CARD2, hover_color=ACC_D,
                           command=lambda v=vals: preset(*v))
        bt.pack(side="left", padx=2)
        texts.append(lambda b=bt, t=tk_: b.configure(text=tr(t)))
    note = ctk.CTkLabel(left, text="", font=(FONT, 11), text_color=DIM, anchor="w")
    note.pack(fill="x", padx=8, pady=(2, 0))
    texts.append(lambda: note.configure(text=tr("pre_note")))
    helpl = ctk.CTkLabel(left, text="", font=(FONT, 11), text_color=DIM, anchor="w", justify="left", wraplength=560)
    helpl.pack(fill="x", padx=8, pady=(8, 0))
    texts.append(lambda: helpl.configure(text=tr("help_cap")))

    # --- zive hodnoty
    live_t = ctk.CTkLabel(right, text="", font=(FONT, 15, "bold"), text_color=TXT)
    live_t.pack(anchor="w", padx=16, pady=(14, 2))
    texts.append(lambda: live_t.configure(text=tr("live")))
    sparks = {"temp": Spark(right, "#ff8a65"), "clk": Spark(right, ACC), "pw": Spark(right, GOOD), "volt": Spark(right, WARN, "{:.3f}")}
    for k, (tk_, unit) in {"temp": ("l_temp", "°C"), "clk": ("l_clk", "MHz"), "pw": ("l_pw", "W"), "volt": ("l_volt", "V")}.items():
        sparks[k].title_key, sparks[k].unit = tk_, unit
        sparks[k].pack(fill="x", padx=14, pady=4)
        texts.append(sparks[k].draw)
    hwlab = ctk.CTkLabel(right, text="", font=(FONT, 11), text_color=DIM, wraplength=330, justify="left")
    hwlab.pack(anchor="w", padx=16, pady=(2, 12))
    hw_state = {"k": "hw_none"}
    texts.append(lambda: hwlab.configure(text=tr(hw_state["k"])))

    # --- ovladanie
    ctl = ctk.CTkFrame(app, fg_color=CARD, corner_radius=16)
    ctl.pack(fill="x", padx=22, pady=(4, 6))
    temp = ctk.CTkSwitch(ctl, text="", progress_color=ACC, font=(FONT, 12))
    temp.select()
    temp.grid(row=0, column=0, columnspan=5, sticky="w", padx=16, pady=(12, 4))
    auto = ctk.CTkSwitch(ctl, text="", progress_color=ACC, font=(FONT, 12), command=lambda: toggle_auto())
    auto.grid(row=1, column=0, columnspan=5, sticky="w", padx=16, pady=(4, 8))
    texts.append(lambda: temp.configure(text=tr("sw_temp")))
    texts.append(lambda: auto.configure(text=tr("sw_auto")))
    btns = []
    for c in range(5):
        ctl.columnconfigure(c, weight=1)

    def mkbtn(col, key_, cmd, **kw):
        bt = ctk.CTkButton(ctl, text="", command=cmd, height=36, corner_radius=18, font=(FONT, 13, "bold"), **kw)
        bt.grid(row=2, column=col, padx=6, pady=(4, 14), sticky="ew")
        btns.append(bt)
        texts.append(lambda: bt.configure(text=tr(key_)))

    box = ctk.CTkTextbox(app, height=96, fg_color=CARD, text_color=DIM, font=("Consolas", 11), corner_radius=12)
    box.pack(fill="x", padx=22, pady=(0, 16))

    def say(m):
        q.put(m)

    def busy(on):
        for bt in btns:
            bt.configure(state="disabled" if on else "normal")

    def work(fn):
        busy(True)
        say(tr("working"))

        def run():
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                say(tr("err", e=e))
            q.put(("done", None))
        threading.Thread(target=run, daemon=True).start()

    def r_txt(ok):
        return tr("r_ok") if ok else tr("r_fail")

    def do_apply():
        mv, pl, clk = (gauges[k].value for k in ("mv", "pl", "clk"))
        tmp = bool(temp.get())
        if (mv > rec["mv"] or pl > rec["pl"] or clk > rec["clk"]) and not messagebox.askokcancel(tr("oc_title"), tr("oc_text")):
            return

        def fn():
            base = load_base(key)
            ok, out = apply_live(key, base, apply_fields(base, mv, pl, clk, calib), tmp)
            DIR.mkdir(exist_ok=True)
            PROFILE.write_text(json.dumps({"mv": mv, "pl": pl, "clk": clk}))
            log(f"apply {mv}/{pl}/{clk} temp={tmp} restart={ok}")
            say(tr("applied", mv=mv, pl=pl, clk=clk, mode=tr("m_temp") if tmp else tr("m_perm"), r=r_txt(ok)))
            if out:
                say(out)
        work(fn)

    def do_stock():
        def fn():
            ok, _ = apply_live(key, load_base(key), None, True)
            log(f"stock test restart={ok}")
            say(tr("stock_done", r=r_txt(ok)))
        work(fn)

    def do_restore():
        def fn():
            write_table(key, load_base(key))
            ok, _ = restart_gpu()
            say(tr("restore_done", r=r_txt(ok)))
        work(fn)

    def do_capture():
        try:
            mv, v = capture_point(read_table(key), load_base(key))
            calib[mv] = v
            save_calib(calib)
            log(f"capture {mv} mV -> {v}")
            say(tr("cap_ok", mv=mv, v=v))
            gauges["mv"].draw()
        except Exception as e:  # noqa: BLE001
            say(tr("err", e=e))

    def toggle_auto():
        on = bool(auto.get())
        say(tr("auto_on" if on else "auto_off", r=r_txt(autostart(on))))

    def open_dir():
        DIR.mkdir(exist_ok=True)
        if not DEMO:
            subprocess.Popen(["explorer", str(DIR)])

    mkbtn(0, "b_apply", do_apply, fg_color=ACC, text_color="#04141c", hover_color="#7fd3ff")
    mkbtn(1, "b_restore", do_restore, fg_color=CARD2, hover_color=ACC_D)
    mkbtn(2, "b_stock", do_stock, fg_color=CARD2, hover_color=ACC_D)
    mkbtn(3, "b_capture", do_capture, fg_color=CARD2, hover_color=ACC_D)
    mkbtn(4, "b_folder", open_dir, fg_color=CARD2, hover_color=ACC_D)

    def pump():
        try:
            while True:
                m = q.get_nowait()
                if isinstance(m, tuple) and m[0] == "done":
                    busy(False)
                else:
                    box.insert("end", m + "\n")
                    box.see("end")
        except queue.Empty:
            pass
        app.after(150, pump)

    def poll():
        data, hw_state["k"] = live.read()
        hwlab.configure(text=tr(hw_state["k"]))
        for k, s in sparks.items():
            s.push(data.get(k) if data else None)
        app.after(1000, poll)

    retext()
    if load_err:
        say(tr("load_fail", e=load_err))
    if not is_admin():
        say(tr("no_admin"))
    if key is None:
        say(tr("no_gpu"))
    else:
        say(tr("k_found", key=key, dir=DIR) + (tr("demo") if DEMO else ""))
    pump()
    poll()
    app.mainloop()


if __name__ == "__main__":
    if not DEMO:
        if sys.platform != "win32":
            sys.exit("This tool runs on Windows only (use --demo for a preview).")
        if not is_admin():
            args = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
            ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, " ".join(f'"{a}"' for a in args), None, 1)
            sys.exit()
    if "--apply-profile" in sys.argv:
        apply_profile()
    else:
        run_gui()
