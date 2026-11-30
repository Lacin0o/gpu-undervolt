"""Rychly test logiky (bez Windowsu a bez GUI). Bezi aj v CI pred zostavenim .exe."""
import sys

sys.argv = ["selftest", "--demo"]
import gpu_undervolt as g  # noqa: E402


def changed(a, b):
    return {o: (g.u16(a, o), g.u16(b, o)) for o in range(0, len(a), 2) if a[o:o + 2] != b[o:o + 2]}


def raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


# jazyky: rovnaka sada klucov
assert set(g.STR["sk"]) == set(g.STR["en"]), set(g.STR["sk"]) ^ set(g.STR["en"])

base = g._unpack(g.REPO_B64)
cal = dict(g.CALIB_DEFAULT)
assert g.STOCK == {"mv": 1050, "pl": 50, "clk": 1450}, g.STOCK
assert g.read_fields(base) == {"mv": 810, "pl": 45, "clk": 1400}
assert g.apply_fields(base, 810, 45, 1400, cal) == base                          # bez zmeny = identita
assert changed(base, g.apply_fields(base, 785, 45, 1400, cal)) == {              # -25 mV (overene na realnych exportoch)
    238: (810, 785), 246: (810, 785), 254: (810, 785), 590: (3250, 3150)}
assert changed(base, g.apply_fields(base, 810, 40, 1300, cal)) == {              # power limit + takt
    494: (45, 40), 510: (45, 40), 816: (1400, 1300)}
assert changed(base, g.apply_fields(base, 810, 55, 1500, cal)) == {              # OC hranice povolene
    494: (45, 55), 510: (45, 55), 816: (1400, 1500)}

# nekalibrovane napatie sa odmietne, kalibrovane (zachytene) sa prijme
assert raises(g.apply_fields, base, 835, 45, 1400, cal)
t835 = bytearray(base)
for o in g.V_OFFS:
    g.put16(t835, o, 835)
g.put16(t835, g.LINK_OFF, 3350)                                                   # umela hodnota pre test
mv, v = g.capture_point(bytes(t835), base)
assert (mv, v) == (835, 3350)
cal[mv] = v
assert g.apply_fields(base, 835, 45, 1400, cal)[g.LINK_OFF:g.LINK_OFF + 2] == (3350).to_bytes(2, "little")

# zachytenie odmietne tabulku s cudzimi zmenami / mimo rozsah
bad = bytearray(t835)
bad[1170] ^= 1                                                                    # krivka AVFS
assert raises(g.capture_point, bytes(bad), base)
oor = bytearray(base)
for o in g.V_OFFS:
    g.put16(oor, o, 1000)
assert raises(g.capture_point, bytes(oor), base)

# hranice
for args in ((810, 56, 1400), (810, 19, 1400), (810, 45, 1550), (810, 45, 1425), (810, 45, 650), (1050, 45, 1400),
             (700, 45, 1400)):
    assert raises(g.apply_fields, base, *args, cal), args
assert changed(base, g.apply_fields(base, 810, 20, 700, cal)) == {494: (45, 20), 510: (45, 20), 816: (1400, 700)}

# oranzova len nad tovarenskou AJ odporucanou hodnotou
assert not g.is_risky(50, 45, 50) and g.is_risky(51, 45, 50)          # 50 W = stock, nie OC
assert not g.is_risky(1450, 1400, 1450) and g.is_risky(1500, 1400, 1450)
assert not g.is_risky(900, 810, 1050)

# vzorec pola 590 (4*mV+10): zapne sa az pri >= 4 bodoch, ktore vsetky sedia
c = dict(g.CALIB_DEFAULT)
assert all(v == g.link_formula(m) for m, v in c.items()) and not g.formula_verified(c)
assert g.mv_values(c) == [785, 810]
c.update({800: 3210, 730: 2930})
assert g.formula_verified(c) and g.link_value(755, c) == 3030 and 700 in g.mv_values(c)
assert raises(g.link_value, 757, c) and raises(g.link_value, 905, c)
assert changed(base, g.apply_fields(base, 755, 45, 1400, c))[g.LINK_OFF] == (3250, 3030)
bad_c = {**c, 760: 3000}
assert not g.formula_verified(bad_c) and raises(g.link_value, 755, bad_c)
for _, mv_, pl_, clk_ in g.PRESETS:                                   # predvolby su platne (s overenym vzorcom)
    if mv_ is not None:
        g.apply_fields(base, mv_, pl_, clk_, c)
assert g.next_lower_mv(810, cal) == 785 and g.next_lower_mv(785, dict(g.CALIB_DEFAULT)) is None

# vyhodnotenie testu stability
smp = [{"temp": 60 + i % 5, "clk": 1390, "pw": 40} for i in range(30)]
r = g.evaluate_test(smp, 45, 1400)
assert r["loaded"] is True and r["max_temp"] == 64 and r["avg_clk"] == 1390
assert g.evaluate_test([{"temp": 45, "clk": 300, "pw": 6}] * 30, 45, 1400)["loaded"] is False
assert g.evaluate_test([], 45, 1400)["loaded"] is None

# profily siet/bateria a agent na pozadi (demo, docasny priecinok)
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402
tmp = Path(tempfile.mkdtemp())
for n, f in (("DIR", ""), ("PROFILE", "profile.json"), ("CALIB_FILE", "calibration.json"), ("CONFIG", "config.json"),
             ("PENDING", "pending.json"), ("NOTICE", "notice.json"), ("DRIVER_FILE", "driver.json"),
             ("TESTS", "tests.json")):
    setattr(g, n, tmp / f if f else tmp)
g.STABLE_SECS = 100
g.time.sleep = lambda s: None
S = g._demo_sys
AC, BAT = {"mv": 810, "pl": 45, "clk": 1400}, {"mv": 785, "pl": 30, "clk": 1000}

g.write_json(g.PROFILE, {"mv": 785, "pl": 40, "clk": 1300})                       # stary format = siet
assert g.load_profiles() == {"ac": {"mv": 785, "pl": 40, "clk": 1300}, "battery": None, "auto": False}
pr = {"ac": AC, "battery": BAT, "auto": True}
assert g.profile_for(pr, "battery") == ("battery", BAT) and g.profile_for(pr, "ac") == ("ac", AC)
assert g.profile_for({**pr, "auto": False}, "battery") == ("ac", AC)
assert g.profile_for({**pr, "battery": None}, "battery") == ("ac", AC)
assert g.profile_for({"ac": None, "battery": None, "auto": False}, "ac") == (None, None)
g.save_profiles(pr)
assert g.load_profiles() == pr

# rezim grafiky (t2-gmux)
assert g.classify_display([("OK", "AMD Radeon Pro 5500M")]) == "dgpu"
assert g.classify_display([("OK", "Intel(R) UHD Graphics 630"), ("OK", "AMD Radeon Pro 5500M")]) == "hybrid"
assert g.classify_display([("OK", "Intel(R) UHD Graphics 630"), ("Error", "AMD Radeon Pro 5500M")]) == "igpu"
assert g.classify_display([("OK", "Intel(R) UHD Graphics 630")]) == "igpu"
assert g.classify_display([]) is None
assert g.Agent("0000", "igpu").step(now=10) == "igpu"                             # Radeon vypnuty: nic

S.update(power="ac", gui=False, boot=0.0, mode="dgpu")
ag = g.Agent("0000", "dgpu")
assert ag.step(now=1000) == "applied:ac" and g.read_json(g.PENDING)["slot"] == "ac"
assert g.read_table("0000") == base                                                # docasny rezim
assert ag.step(now=1050) == "verify"
assert ag.step(now=1101) == "confirmed" and not g.PENDING.exists()
assert ag.step(now=1105) == "idle"
S["power"] = "battery"                                                             # odpojenie adaptera
assert ag.step(now=1110) == "debounce" and ag.step(now=1112) == "debounce"
assert ag.step(now=1116) == "applied:battery"
assert ag.step(now=1220) == "confirmed"
S.update(gui=True, power="ac")                                                     # okno otvorene: prepina okno
assert ag.step(now=1300) == "gui"
S["gui"] = False
assert ag.step(now=1310) == "idle"                                                 # zdroj zosynchronizovany
g.save_profiles({**pr, "auto": False})
S["power"] = "battery"
assert ag.step(now=1320) == "debounce" and ag.step(now=1326) == "idle"             # bez auto: nic
g.save_profiles(pr)

g.mark_pending(AC, t=500)                                                          # pad v predoslom behu
S["boot"] = 900
ag = g.Agent("0000", "dgpu")
assert ag.step(now=2000) == "crash" and g.read_json(g.NOTICE)["k"] == "notice_crash"
assert ag.step(now=2010) == "blocked"
g.NOTICE.unlink()
g.mark_pending(AC, t=1990)                                                         # okno prave overuje (tento beh)
ag = g.Agent("0000", "dgpu")
assert ag.step(now=2000) == "wait"
g.clear_pending()
g._demo_tdr["n"] = 1                                                               # ovladac spadne po uplatneni
S["power"] = "ac"
assert ag.step(now=2000) == "applied:ac" and ag.step(now=2101) == "tdr"
assert g.read_json(g.NOTICE)["k"] == "notice_tdr" and g.PENDING.exists() and ag.step(now=2200) == "blocked"
g.NOTICE.unlink(); g.clear_pending(); g._demo_tdr["n"] = 0
g.write_json(g.DRIVER_FILE, {"v": "31.0.old"})                                     # zmeneny ovladac
assert g.Agent("0000", "dgpu").step(now=3000) == "driver"
assert g.read_json(g.NOTICE) == {"k": "notice_drv", "old": "31.0.old", "new": "demo"}
g.accept_driver("0000")
assert g.driver_change("0000") is None
assert g.autostart(True) and g.task_exists() and g.autostart(False) and not g.task_exists()
g.add_test_result({"mv": 800})
assert g.read_json(g.TESTS) == [{"mv": 800}]
for k in ("notice_crash", "notice_tdr", "notice_drv", "pend_ok", "test_pass", "test_tick", "f_off", "slot_saved",
          "power_switch", "pw_now", "slot_none"):
    g.tr(k, p="x", old="a", new="b", mv=1, pl=2, clk=3, m=4, s=5, sum="", extra="", pts="", need=4, slot="x", src="y")
assert raises(g.read_fields, base[:-1])
# live hodnoty: ADL PMLog (obe mozne poradia struktury) a vyber z HWiNFO
import struct  # noqa: E402


def pmlog(sensors, size_first=True):
    pairs = [(0, 0)] * g.PMLOG_N
    for i, v in sensors.items():
        pairs[i] = (1, v)
    body = b"".join(struct.pack("<ii", *p) for p in pairs)
    raw = (struct.pack("<i", 0) + body) if size_first else (body + struct.pack("<i", 0))
    return raw + bytes(g.PMLOG_BUF - len(raw))


want = {"clk": 1380.0, "temp": 64.0, "volt": 0.806, "pw": 41.0}
for sf in (True, False):
    assert g.parse_pmlog(pmlog({1: 1380, 8: 64, 21: 806, 23: 41, 2: 1500}, sf)) == want, sf
assert g.parse_pmlog(bytes(g.PMLOG_BUF)) is None                                   # nic podporovane
assert g.parse_pmlog(pmlog({1: 1380})) == {"clk": 1380.0}

rows = [("GPU Temperature", "°C", 63.0), ("GPU Hot Spot Temperature", "°C", 80.0), ("GPU Memory Temperature", "°C", 70.0),
        ("GPU Memory Clock", "MHz", 1500.0), ("GPU SoC Clock", "MHz", 900.0), ("GPU Clock", "MHz", 1390.0),
        ("GPU Core Voltage (VDDCR_GFX)", "V", 0.806), ("GPU Memory Voltage (MVDDC)", "V", 1.35),
        ("GPU Power Limit", "W", 50.0), ("GPU ASIC Power", "W", 39.5)]
assert g.pick_hwinfo(rows) == {"temp": 63.0, "clk": 1390.0, "volt": 0.806, "pw": 39.5}, g.pick_hwinfo(rows)
assert g.pick_hwinfo([("GPU Hot Spot Temperature", "°C", 80.0)]) == {}
assert g.Live().read()[1] == "src_adl"                                             # demo

g.LANG = "en"
assert "calibrated" in g.tr("e_mv", mv=835)
print("selftest OK")
