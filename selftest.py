"""Rychly test logiky (bez Windowsu a bez GUI). Bezi aj v CI pred zostavenim .exe."""
import sys

sys.argv = ["selftest", "--demo"]
import datetime  # noqa: E402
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
cal = {810: 3250, 785: 3150}                                                     # zakladne 2 body
assert g.STOCK == {"mv": 1050, "pl": 50, "clk": 1450}, g.STOCK
assert g.STOCK_SMU_MV == 950 and g.STOCK_EFF == {"mv": 950, "pl": 50, "clk": 1450, "soc": 1050, "socclk": 1267, "mem": 750}  # realny strop GFX (pole 590)
assert g.read_fields(base) == {"mv": 810, "pl": 45, "clk": 1400}
assert g.apply_fields(base, 810, 45, 1400, cal) == base                          # bez zmeny = identita
assert changed(base, g.apply_fields(base, 785, 45, 1400, cal)) == {              # -25 mV (overene na realnych exportoch)
    238: (810, 785), 246: (810, 785), 254: (810, 785), 590: (3250, 3150)}
assert changed(base, g.apply_fields(base, 810, 40, 1300, cal)) == {              # power limit + takt
    494: (45, 40), 510: (45, 40), 816: (1400, 1300)}
assert changed(base, g.apply_fields(base, 810, 70, 1650, cal)) == {              # OC hranice povolene
    494: (45, 70), 510: (45, 70), 816: (1400, 1650)}
assert g.is_risky(1500, 1400, 1450) and not g.is_risky(50, 45, 50) and g.is_risky(55, 45, 50)

# nekalibrovane napatie sa odmietne, kalibrovane (zachytene) sa prijme
assert raises(g.apply_fields, base, 835, 45, 1400, cal)
t835 = bytearray(base)
for o in g.V_OFFS:
    g.put16(t835, o, 835)
g.put16(t835, g.LINK_OFF, 3350)                                                   # umela hodnota pre test
mv, v, f = g.capture_point(bytes(t835), base)
assert (mv, v) == (835, 3350) and f == {"mv": 835, "pl": 45, "clk": 1400, "soc": 800, "socclk": 900, "mem": 736}
t1350 = bytearray(base)
g.put16(t1350, g.CLK_OFF, 1350)                                                    # MPT: len max takt GFX
assert g.capture_point(bytes(t1350), base) == (810, 3250, {"mv": 810, "pl": 45, "clk": 1350, "soc": 800, "socclk": 900, "mem": 736})
t_soc = bytearray(t1350)
for o in g.V_OFFS:
    g.put16(t_soc, o, 1050)
g.put16(t_soc, g.LINK_OFF, 4200)
g.put16(t_soc, g.SOC_OFF, 4200)                                                   # MPT: aj Max Voltage SoC 1050
assert g.capture_point(bytes(t_soc), base) == (1050, 4200, {"mv": 1050, "pl": 45, "clk": 1350, "soc": 1050,
                                                               "socclk": 900, "mem": 736})
# takt SoC (880) a max takt pamate (900, Memory DPM 3)
assert g.read_extra(base) == {"soc": 800, "socclk": 900, "mem": 736}
assert g.read_extra(g._unpack(g.STOCK_B64)) == {"soc": 1050, "socclk": 1267, "mem": 750}
assert g.STOCK_EFF["socclk"] == 1267 and g.STOCK_EFF["mem"] == 750
assert changed(base, g.apply_fields(base, 810, 45, 1400, cal, socclk=1000, mem=850)) == {880: (900, 1000), 900: (736, 850)}
assert raises(g.apply_fields, base, 810, 45, 1400, cal, None, 1275) and raises(g.apply_fields, base, 810, 45, 1400, cal, None, None, 960)
assert raises(g.apply_fields, base, 810, 45, 1400, cal, None, None, 730)              # pod DPM 2 (736)
assert g.mem_values(base)[:3] == [736, 750, 760] and g.mem_values(base)[-1] == 950 and 1267 in g.socclk_values()
assert g.is_risky(760, 736, 750) and not g.is_risky(750, 736, 750) and not g.is_risky(1267, 900, 1267)
assert g.clk_values()[-2:] == [1650, 1665] and g.apply_fields(base, 810, 45, 1665, cal)[g.CLK_OFF] == 1665 % 256
t_mem = g.apply_fields(base, 810, 45, 1400, cal, socclk=1100, mem=800)                # MPT: takt SoC + pamat
assert g.capture_point(t_mem, base)[2] == {"mv": 810, "pl": 45, "clk": 1400, "soc": 800, "socclk": 1100, "mem": 800}
# napatie SoC (bajt 592, Q2): samostatny posuvnik 700-1050 po 25 mV
assert g.read_soc(base) == 800 and g.STOCK_SOC_MV == 1050 and g.STOCK_EFF["soc"] == 1050
assert changed(base, g.apply_fields(base, 810, 45, 1400, cal, 750)) == {592: (3200, 3000)}
assert g.apply_fields(base, 810, 45, 1400, cal, None) == base and g.apply_fields(base, 810, 45, 1400, cal, 800) == base
assert raises(g.apply_fields, base, 810, 45, 1400, cal, 760) and raises(g.apply_fields, base, 810, 45, 1400, cal, 1075)
assert g.u16(base, g.SOC_OFF) == 3200 and g.u16(g._unpack(g.STOCK_B64), g.SOC_OFF) == 4200
t_other = bytearray(t1350)
g.put16(t_other, 814, 300)                                                         # MPT zmenil aj neznamy bajt (GFX min)
try:
    g.capture_point(bytes(t_other), base)
    raise AssertionError("mal odmietnut")
except ValueError as e:
    assert "814: 500→300" in str(e), e
cal[mv] = v
assert g.apply_fields(base, 835, 45, 1400, cal)[g.LINK_OFF:g.LINK_OFF + 2] == (3350).to_bytes(2, "little")

# zachytenie odmietne tabulku s cudzimi zmenami / mimo rozsah
bad = bytearray(t835)
bad[1170] ^= 1                                                                    # krivka AVFS
assert raises(g.capture_point, bytes(bad), base)
oor = bytearray(base)
for o in g.V_OFFS:
    g.put16(oor, o, 1100)
assert raises(g.capture_point, bytes(oor), base)

# hranice
for args in ((810, 71, 1400), (810, 19, 1400), (810, 45, 1700), (810, 45, 1675), (810, 45, 1425), (810, 45, 650), (1055, 45, 1400),
             (695, 45, 1400)):
    assert raises(g.apply_fields, base, *args, cal), args
assert changed(base, g.apply_fields(base, 810, 20, 700, cal)) == {494: (45, 20), 510: (45, 20), 816: (1400, 700)}

# oranzova len nad tovarenskou AJ odporucanou hodnotou
assert not g.is_risky(50, 45, 50) and g.is_risky(51, 45, 50)          # 50 W = stock, nie OC
assert not g.is_risky(1450, 1400, 1450) and g.is_risky(1500, 1400, 1450)
assert not g.is_risky(900, 810, 1050)

# vzorec pola 590: napatie zaokruhlene na krok 6.25 mV (x4); zapne sa az pri >= 4 bodoch, ktore vsetky sedia
real = {810: 3250, 785: 3150, 800: 3200}                                          # zachytene na realnej karte
assert all(g.link_ceil(m) == v == g.link_round(m) for m, v in real.items())
assert 800 * 4 + 10 != real[800]                                                  # stary vzorec 4*mV+10 neplati
c = dict(real)
assert g.formula_variants(c) == ["ceil", "round"] and not g.formula_verified(c)
assert g.mv_values(c) == [785, 800, 810] and g.next_capture(c) == 790
assert g.formula_expected(790) == "3175 / 3150" and g.formula_expected(730) == "2925"
c[730] = 2925                                                                     # 4. bod, smer este nerozhodnuty
assert g.formula_verified(c) and g.formula_variants(c) == ["ceil", "round"]
assert g.link_value(700, c) == 2800 and g.link_value(705, c) == 2825 and raises(g.link_value, 790, c)
assert 715 not in g.mv_values(c) and 700 in g.mv_values(c)
c[790] = 3175                                                                     # rozhodne: nahor
assert g.formula_variants(c) == ["ceil"] and g.link_value(715, c) == 2875 and len(g.mv_values(c)) == 71
assert changed(base, g.apply_fields(base, 755, 45, 1400, c))[g.LINK_OFF] == (3250, 3025)
bad_c = {**c, 760: 3000}
assert not g.formula_verified(bad_c) and raises(g.link_value, 755, bad_c)
c = {**real, 730: 2925, 790: 3175}
# predvolena kalibracia z realnej karty: 790 -> 3150 = zaokruhlenie na najblizsi krok, vsetko odomknute
assert g.formula_variants(g.CALIB_DEFAULT) == ["round"] and g.formula_verified(g.CALIB_DEFAULT)
assert len(g.mv_values(g.CALIB_DEFAULT)) == 71 and g.link_value(730, g.CALIB_DEFAULT) == 2925
assert g.link_value(950, g.CALIB_DEFAULT) == 3800 == g.u16(g._unpack(g.STOCK_B64), g.LINK_OFF)  # sedi s VBIOS
assert raises(g.link_value, 1055, g.CALIB_DEFAULT) and not g.is_risky(950, 810, g.STOCK_SMU_MV)
assert g.is_risky(955, 810, g.STOCK_SMU_MV) and g.link_value(1050, g.CALIB_DEFAULT) == 4200   # OC napatie
assert g.link_value(700, g.CALIB_DEFAULT) == 2800 and g.link_value(795, g.CALIB_DEFAULT) == 3175
for _, mv_, pl_, clk_, soc_, socclk_, mem_ in g.PRESETS:                 # predvolby su platne, vratane SoC/pamate
    t_ = g.apply_fields(base, mv_, pl_, clk_, c, soc_, socclk_, mem_)
    assert g.read_extra(t_) == {"soc": 800, "socclk": 900, "mem": 736}
assert [p_[0] for p_ in g.PRESETS] == ["pre_perf", "pre_rec", "pre_eco", "pre_quiet"]
assert g.PRESETS[1][1:] == (810, 45, 1400, 800, 900, 736)                       # Odporucany = cely overeny stav
assert g.apply_fields(base, *g.PRESETS[1][1:4], c, *g.PRESETS[1][4:]) == base     # = presne odporucana tabulka
assert g.next_lower_mv(810, cal) == 785 and g.next_lower_mv(785, {810: 3250, 785: 3150}) is None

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
             ("TESTS", "tests.json"), ("REGSTATE", "regstate.json")):
    setattr(g, n, tmp / f if f else tmp)
g.STABLE_SECS = 100
g.time.sleep = lambda s: None
S = g._demo_sys
AC, BAT = {"mv": 810, "pl": 45, "clk": 1400}, {"mv": 785, "pl": 30, "clk": 1000, "soc": 750, "socclk": 800, "mem": 736}

g.write_json(g.PROFILE, {"mv": 785, "pl": 40, "clk": 1300})                       # stary format = siet
assert g.load_profiles() == {"ac": {"mv": 785, "pl": 40, "clk": 1300}, "battery": None, "auto": False}
pr = {"ac": AC, "battery": BAT, "auto": True}
assert g.profile_for(pr, "battery") == ("battery", BAT) and g.profile_for(pr, "ac") == ("ac", AC)
assert g.profile_for({**pr, "auto": False}, "battery") == ("ac", AC)
assert g.profile_for({**pr, "battery": None}, "battery") == ("ac", AC)
assert g.profile_for({"ac": None, "battery": None, "auto": False}, "ac") == (None, None)
g.save_profiles(pr)
assert g.load_profiles() == pr

# stav tabuliek pri starte / po navrate do okna (zmena v MPT mimo appky)
stock_t = g._unpack(g.STOCK_B64)
REC6 = {"mv": 810, "pl": 45, "clk": 1400, "soc": 800, "socclk": 900, "mem": 736}
assert g.table_vals(None) == g.STOCK_EFF and g.table_vals(base) == REC6
assert g.table_vals(stock_t) == g.STOCK_EFF                                       # VBIOS 1050 v 238.. -> strop SMU 950
assert g.other_offsets(base, base) == [] and g.other_offsets(None, base) == [] and g.other_offsets(stock_t, base)
mine = g.apply_fields(base, 785, 40, 1300, cal)
mpt = g.apply_fields(base, 800, 35, 1350, {**cal, 800: 3200}, 775, 850, 750)                    # "zapisane v MPT"
b64 = lambda t: g.base64.b64encode(g.zlib.compress(t)).decode()                   # noqa: E731
st = g.table_state(None, base, {}, 0)
assert (st["k"], st["ext"], st["temp"], st["run"], st["show"]) == ("st_fact", False, False, None, g.STOCK_EFF)
st = g.table_state(base, base, {"w": g.tsha(base)}, 0)
assert (st["k"], st["ext"], st["show"]) == ("st_rec", False, REC6)
st = g.table_state(mine, base, {"w": g.tsha(mine)}, 0)
assert (st["k"], st["ext"], st["show"]["mv"], st["show"]["pl"]) == ("st_custom", False, 785, 40)
st = g.table_state(mpt, base, {"w": g.tsha(base)}, 0)                              # MPT po appke -> ext
assert st["ext"] and st["show"] == {"mv": 800, "pl": 35, "clk": 1350, "soc": 775, "socclk": 850, "mem": 750}
assert g.table_state(mpt, base, {}, 0)["ext"] is False                            # bez zaznamu (prvy start verzie)
assert g.table_state(None, base, {"w": g.tsha(base)}, 0)["ext"]                    # MPT "Delete SPPT"
rs = {"w": g.tsha(base), "run": b64(mine), "rt": 500.0}
st = g.table_state(base, base, rs, 100.0)                                         # docasne hodnoty bezia
assert st["temp"] and st["run"] is None and st["show"]["mv"] == 785 and st["reg"] == REC6
st = g.table_state(base, base, rs, 600.0)                                         # medzitym restart PC
assert not st["temp"] and st["show"] == REC6
st = g.table_state(mpt, base, rs, 100.0)                                          # MPT zapis pocas behu
assert st["ext"] and not st["temp"] and st["run"]["mv"] == 785 and st["show"]["mv"] == 800
st = g.table_state(base, base, {"w": g.tsha(base), "run": None, "rt": 500.0}, 100.0)   # bezi VBIOS, v registri odp.
assert st["temp"] and st["show"] == g.STOCK_EFF
# zaznam robia samotne zapisy a restart GPU (demo register)
g._demo_reg["t"] = base
g.apply_live("0000", base, mine, True)                                            # docasne: register spat na zaklad
rs = g.read_json(g.REGSTATE)
assert rs["w"] == g.tsha(base) and g._unpack(rs["run"]) == mine
st = g.table_state(g.read_table("0000"), base, rs, g.boot_time())
assert st["temp"] and st["show"]["mv"] == 785
g._demo_reg["t"] = mpt                                                            # MPT zapise priamo do registra
st = g.table_state(g.read_table("0000"), base, g.read_json(g.REGSTATE), g.boot_time())
assert st["ext"] and st["show"]["pl"] == 35 and st["run"]["pl"] == 40
g.delete_table("0000")
assert g.read_json(g.REGSTATE)["w"] == "none"
g.restart_gpu()
assert g.read_json(g.REGSTATE)["run"] is None
assert "810 mV / 45 W / 1400 MHz" in g.vals_text(REC6)
g._demo_reg["t"] = None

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
assert ag.step(now=1116) == "applied:battery" and g.read_json(g.PENDING)["socclk"] == 800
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
for k in ("notice_crash", "notice_tdr", "notice_drv", "pend_ok", "test_pass", "test_tick", "f_off", "f_on", "f_part", "slot_saved",
          "power_switch", "pw_now", "slot_none"):
    g.tr(k, p="x", old="a", new="b", mv=1, pl=2, clk=3, m=4, s=5, sum="", extra="", pts="", need=4, slot="x", src="y", r="x", next=790, left=1, n=4)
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

# meracie skripty: odhad aktivneho nastavenia z logu a kontroly
import measure as ms  # noqa: E402
B_, S_ = {"mv": 810, "pl": 45, "clk": 1400}, {"mv": 1050, "pl": 50, "clk": 1450}
lines = ["2026-11-30 08:00:00 apply 700/20/700 temp=True slot=ac restart=True",           # pred startom Windowsu
         "2026-11-30 10:00:00 apply 785/40/1300 temp=True slot=ac restart=True",
         "2026-11-30 10:05:00 test 760/40/1300 tdr 30s {}"]
boot = datetime.datetime(2026, 11, 30, 9).timestamp()
assert ms.guess_active(lines[:2], boot, B_, B_, S_)[0] == {"mv": 785, "pl": 40, "clk": 1300}
assert ms.guess_active(lines, boot, B_, B_, S_)[0] == B_                                   # TDR -> zaklad
assert ms.guess_active(lines[:1], boot, B_, B_, S_)[0] == B_                               # pred bootom = neplati
assert ms.guess_active(lines + ["2026-11-30 10:06:00 stock test restart=True"], boot, B_, B_, S_)[0] == S_
assert ms.guess_active(lines + ["2026-11-30 10:06:00 factory restore restart=True"], boot, B_, B_, S_)[0] == S_
assert ms.guess_active(lines + ["2026-11-30 10:07:00 agent: battery {'mv': 730, 'pl': 30, 'clk': 1000} restart OK"],
                       boot, B_, B_, S_)[0] == {"mv": 730, "pl": 30, "clk": 1000}
rows_ = [{"phase": "load", "src": "src_adl", "volt": 0.79, "clk": 1290, "pw": 39.8, "activity": 97}] * 20
chk = dict((k, v) for k, v, _ in ms.checks(ms.summarize(rows_), {"mv": 800, "pl": 40, "clk": 1300}))
assert chk == {"zataz": "OK", "napätie": "OK", "takt": "OK", "power limit": "OK"}, chk
chk = dict((k, v) for k, v, _ in ms.checks(ms.summarize(rows_), {"mv": 760, "pl": 50, "clk": 1250}))   # 0.79 V > 760+25 mV
assert chk == {"zataz": "OK", "napätie": "NAD", "takt": "NAD", "power limit": "NEDOSIAHNUTÝ"}, chk
assert ms.parse_expect("800/40/1400") == {"mv": 800, "pl": 40, "clk": 1400} and ms.parse_expect("x") is None

# prikazy bez okna konzoly: vsetky volania idu cez run_hidden (okrem explorer na otvorenie priecinka)
import inspect  # noqa: E402
import subprocess as sp  # noqa: E402
src = inspect.getsource(g)
assert src.count("subprocess.run(") == 1 and "creationflags=NO_WINDOW" in src
assert g.NO_WINDOW == getattr(sp, "CREATE_NO_WINDOW", 0)
calls = []
orig_run = sp.run
sp.run = lambda *a, **k: calls.append(k) or sp.CompletedProcess(a[0], 0, "", "")
g.run_hidden(["x"])
sp.run = orig_run
assert calls[0]["creationflags"] == g.NO_WINDOW and calls[0]["capture_output"] is True

# ikona: .ico so vsetkymi velkostami (16-256) a PNG pre tray
ico = g.asset("icon.ico").read_bytes()
assert ico[:4] == b"\x00\x00\x01\x00"
sizes = sorted((ico[6 + 16 * i] or 256) for i in range(int.from_bytes(ico[4:6], "little")))
assert sizes == [16, 20, 24, 32, 40, 48, 64, 128, 256], sizes
assert g.asset("icon.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
# temy: rovnake kluce, ikony pre kazdu temu, ulozenie v config.json
assert set(g.THEMES) == {"blue", "red"} and all(set(t) == set(g.THEME_KEYS) for t in g.THEMES.values())
for t in g.THEMES.values():
    assert g.asset(t["ICON"] + ".ico").exists() and g.asset(t["ICON"] + ".png").exists()
g.apply_theme("red")
assert g.ACC == "#ff4d4f" and g.ICON == "icon_red" and g.AMB == "#fbbf24" and g.GOOD == "#4ade80"
assert g.BG == g.THEMES["blue"]["BG"] and g.SEL == "#c42b31"                     # paleta ako WMF: meni sa len akcent
g.apply_theme("blue")
assert g.ACC == "#4cc2ff"
g.THEME, g.LANG = "red", "en"
g.save_config()
g.THEME, g.LANG = "blue", "sk"
g.load_config()
assert (g.THEME, g.LANG) == ("red", "en")
g.CONFIG.write_text('{"lang": "sk", "theme": "zelena"}')
g.load_config()
assert g.THEME == "red" and g.LANG == "sk"                                       # neznama tema sa ignoruje
g.THEME = "blue"

# vyhladene kreslenie (Pillow): spravne rozmery, hladke hrany, prstenec vybranej bodky
try:
    import PIL  # noqa: F401
    have_pil = True
except ImportError:
    have_pil = False
if have_pil:
    im = g.render_gauge(300, 60, "#1a1d23", [(18, 282, 32, "#2e333f"), (18, 150, 32, "#4cc2ff")], [18, 150, 282],
                        "#8b93a1", (200, 32, "#e8eaed"), (120, 32, "#4ade80"), (150, 32, 9, "#4cc2ff", "#111317"))
    assert im.size == (300, 60) and im.mode == "RGB"
    assert im.getpixel((150, 32)) == (0x4c, 0xc2, 0xff)                           # stred gulicky
    edge = {im.getpixel((150 + 9, 32 + dy)) for dy in range(-4, 5)}               # okraj gulicky: medzifarby
    assert len(edge) > 2, edge
    sp = g.render_spark(200, 72, [(6, 60), (100, 20), (194, 40)], "#4cc2ff", "#1a1d23")
    assert sp.size == (200, 72) and sp.getpixel((100, 70)) != (0x1a, 0x1d, 0x23)   # prechod pod ciarou
    assert sp.getpixel((100, 5)) == (0x1a, 0x1d, 0x23)                             # nad ciarou pozadie
    assert g.render_spark(200, 72, [], "#4cc2ff", "#1a1d23").getpixel((100, 36)) == (0x1a, 0x1d, 0x23)
    dot = g.render_dot(24, "#ff4d4f", "#232731", ring="#ffffff")
    assert dot.getpixel((12, 12)) == (0xff, 0x4d, 0x4f) and dot.getpixel((12, 2))[0] > 200   # stred + prstenec
    px = g.render_dot(24, "#ff4d4f", "#232731").getpixel((12, 2))                 # bez prstenca: pozadie (+- prekmit)
    assert all(abs(a_ - b_) <= 4 for a_, b_ in zip(px, (0x23, 0x27, 0x31))), px

# moznost A: pevny ram (bez WS_THICKFRAME) s maximalizaciou; velkost podla pracovnej plochy
WS_DEFAULT = 0x16CF0000                                   # bezne Tk okno: CAPTION|SYSMENU|THICKFRAME|MIN|MAX|...
assert g.frame_style(WS_DEFAULT) & g.WS_THICKFRAME == 0 and g.frame_style(WS_DEFAULT) & g.WS_MAXIMIZEBOX
assert g.frame_style(WS_DEFAULT & ~g.WS_MAXIMIZEBOX) & g.WS_MAXIMIZEBOX                # maximalizacia sa doplni
assert g.frame_style(g.frame_style(WS_DEFAULT)) == g.frame_style(WS_DEFAULT)          # idempotentne
assert g.fit_size((1040, 940), (3072, 1872), 2.0) == (1040, 896)                        # 1536x960 pri 200 %, panel uloh
assert g.fit_size((1040, 940), (3584, 2192), 2.0) == (1040, 940)                        # 1792x1120 pri 200 %
assert g.fit_size((1040, 940), (1920, 1040), 1.0) == (1040, 940)
assert g.lock_window_frame(object()) is False and g.work_area() is None                  # demo / mimo Windows

g.LANG = "en"
assert "calibrated" in g.tr("e_mv", mv=835)
print("selftest OK")
