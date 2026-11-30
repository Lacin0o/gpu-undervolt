"""
Meranie pred/po (A/B) pre GPU Undervolt - Radeon Pro 5500M (A2141, Boot Camp).

Staci Python 3.9+ (python.org), ziadne balicky. Spusta sa z priecinka appky (vedla gpu_undervolt.py).
Najjednoduchsie: dvojklik na measure_ab.bat (sprievodca A -> zmena v appke -> B -> porovnanie -> zip).

Rucne:
  py measure.py run A              stav + 15 s necinnost + 10 s nabeh + 120 s zataz (pocas zataze bezi benchmark)
  ... v appke zmen nastavenie a daj Pouzit ...
  py measure.py run B
  py measure.py compare A B        porovnanie (aj do suboru compare_A_B.txt)
  py measure.py pack               zip so vsetkym na poslanie
  py measure.py snapshot X         len stav, bez merania

Volby pre run: --idle 15 --load 120 --expect 800/40/1400 --note "text" --yes (bez cakania na Enter)
Vysledky: %USERPROFILE%\\gpu_undervolt_backup\\measure\\<nazov>\\
"""
import argparse
import csv
import datetime
import json
import platform
import re
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gpu_undervolt as g  # noqa: E402

VERSION = "1.0"
OUT = g.DIR / "measure"
METRICS = (("temp", "Teplota GPU", "°C", "{:.0f}"), ("hotspot", "Hot spot", "°C", "{:.0f}"),
           ("clk", "Takt GFX", "MHz", "{:.0f}"), ("volt", "Napätie GFX", "V", "{:.3f}"),
           ("pw", "Príkon (ASIC)", "W", "{:.1f}"), ("activity", "Vyťaženie GFX", "%", "{:.0f}"),
           ("memclk", "Takt pamäte", "MHz", "{:.0f}"))
ADL_COLS = [g.PMLOG_NAMES[i] for i in sorted(g.PMLOG_NAMES)]


def now_s():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- stav (snapshot)
def fields_or_none(t):
    try:
        f = g.read_fields(t)
        f["link590"] = g.u16(t, g.LINK_OFF)
        f.update(g.read_extra(t))
        return f
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def guess_active(lines, boot, start_state, base, stock):
    """Co je podla log.txt prave aktivne v ovladaci (od posledneho startu Windowsu)."""
    st, why = dict(start_state), "stav registra pri starte Windowsu"
    fmt = lambda f: {k: f[k] for k in ("mv", "pl", "clk")}  # noqa: E731
    for ln in lines:
        try:
            ts = datetime.datetime.strptime(ln[:19], "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            continue
        if ts < boot:
            continue
        m = (re.search(r" apply (\d+)/(\d+)/(\d+) .*restart=True", ln)
             or re.search(r" test (\d+)/(\d+)/(\d+) (?:pass|stop) ", ln)
             or re.search(r"agent: \w+ \{'mv': (\d+), 'pl': (\d+), 'clk': (\d+)\} restart OK", ln)
             or re.search(r"apply-profile \{'mv': (\d+), 'pl': (\d+), 'clk': (\d+)\}: restart OK", ln))
        if m:
            st, why = dict(zip(("mv", "pl", "clk"), map(int, m.groups()[:3]))), ln[20:].strip()
        elif re.search(r" test \d+/\d+/\d+ tdr |TDR po uplatneni|restore -> odporucane restart=True", ln):
            st, why = fmt(base), ln[20:].strip()
        elif "stock test restart=True" in ln or "factory restore restart=True" in ln:
            st, why = fmt(stock), ln[20:].strip()
    return st, why


def snapshot(label, note=""):
    key = g.find_gpu_key()
    snap = {"label": label, "time": now_s(), "note": note, "measure_version": VERSION,
            "windows": platform.platform(), "python": platform.python_version(), "gpu_key": key,
            "display_mode": g.display_mode(), "power_source": g.power_source()}
    if key is None:
        snap["error"] = "karta 5500M sa v registri nenasla"
        return snap
    snap["driver_version"] = g.driver_version(key)
    base = g.load_base(key)
    bf = fields_or_none(base)
    stock = dict(g.STOCK_EFF)   # napatie: realny strop SMU 950 mV
    try:
        reg = g.read_table(key)
        rf = fields_or_none(reg)
        state = "odporucane (zaklad)" if reg == base else "vlastna tabulka"
    except FileNotFoundError:
        rf, state = None, "stock (ziadna SPPT v registri)"
    snap.update(registry=rf, registry_state=state, base=bf, stock=stock)
    boot = g.boot_time()
    snap["boot"] = datetime.datetime.fromtimestamp(boot).strftime("%Y-%m-%d %H:%M:%S")
    try:
        lines = (g.DIR / "log.txt").read_text(encoding="utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        lines = []
    start = rf if isinstance(rf, dict) and "mv" in rf else stock
    act, why = guess_active(lines, boot, {k: start[k] for k in ("mv", "pl", "clk")}, bf, stock)
    snap.update(active_guess=act, active_from=why, log_tail=lines[-40:])
    snap.update(profiles=g.load_profiles(), pending=g.read_json(g.PENDING), calibration=g.load_calib(),
                tdr_24h=g.tdr_since(time.time() - 86400))
    return snap


# ---------------------------------------------------------------- zaznam
def sample(live):
    d, st = live.read()
    row = {"src": st}
    if d:
        row.update({k: d.get(k) for k in ("temp", "clk", "pw", "volt")})
    if st == "src_adl" and not g.DEMO:
        raw = g.parse_pmlog_raw(live.adl.buf.raw) or {}
        for i, v in raw.items():
            if i in g.PMLOG_NAMES:
                row[g.PMLOG_NAMES[i]] = v
        row["activity"] = raw.get(19)
        row["hotspot"] = raw.get(27)
        row["memclk"] = raw.get(2)
    elif g.DEMO and d:
        row.update(activity=95.0 if d["clk"] > 1000 else 5.0, hotspot=(d.get("temp") or 0) + 12, memclk=1500.0)
    return row


def stats(vals):
    v = sorted(x for x in vals if isinstance(x, (int, float)))
    if not v:
        return None
    pick = lambda q: v[min(len(v) - 1, int(round(q * (len(v) - 1))))]  # noqa: E731
    return {"n": len(v), "min": v[0], "avg": sum(v) / len(v), "p50": pick(.5), "p95": pick(.95), "max": v[-1]}


def summarize(rows):
    out = {}
    for ph in ("idle", "load"):
        pr = [r for r in rows if r["phase"] == ph]
        out[ph] = {m: stats([r.get(m) for r in pr]) for m, *_ in METRICS}
        out[ph]["sources"] = sorted({r["src"] for r in pr})
    return out


def checks(summ, exp):
    """Overenie, ci sa nastavenie prejavilo (pod zatazou)."""
    L, res = summ["load"], []
    act = (L.get("activity") or {}).get("avg")
    clk = L.get("clk") or {}
    loaded = act >= 80 if act is not None else (clk.get("avg") or 0) >= 0.85 * exp["clk"] if exp else None
    res.append(("zataz", "OK" if loaded else "?" if loaded is None else "SLABÁ",
                f"vyťaženie GFX {act:.0f} %" if act is not None else "vyťaženie sa nedá zistiť"))
    if not exp:
        return res
    v = L.get("volt")
    if v:
        ok = v["max"] <= exp["mv"] / 1000 + 0.025
        res.append(("napätie", "OK" if ok else "NAD", f"max {v['max']:.3f} V pri nastavení {exp['mv']} mV"))
    if clk:
        ok = clk["p95"] <= exp["clk"] + 25
        res.append(("takt", "OK" if ok else "NAD", f"p95 {clk['p95']:.0f} MHz pri nastavení max {exp['clk']} MHz"))
    p = L.get("pw")
    if p:
        if p["avg"] > exp["pl"] + 1.5:
            res.append(("power limit", "NAD", f"priemer {p['avg']:.1f} W pri limite {exp['pl']} W"))
        elif p["p95"] < exp["pl"] * 0.9:
            res.append(("power limit", "NEDOSIAHNUTÝ",
                        f"p95 {p['p95']:.1f} W < {exp['pl']} W – limit sa neuplatnil, lebo ho GPU nedosiahla"))
        else:
            res.append(("power limit", "OK", f"priemer {p['avg']:.1f} W, p95 {p['p95']:.1f} W pri limite {exp['pl']} W"))
    return res


def fmt_stat(s, f):
    return "–" if not s else f"{f.format(s['avg'])} / {f.format(s['max'])}"


def report(snap, summ, chk, exp, tdr):
    a = [f"=== Meranie {snap['label']}  ({snap['time']}) ===", f"Poznámka: {snap.get('note') or '–'}",
         f"Režim grafiky: {snap.get('display_mode')} · napájanie: {snap.get('power_source')} · "
         f"ovládač: {snap.get('driver_version')}",
         f"Register: {snap.get('registry_state')} {snap.get('registry') or ''}",
         f"Očakávané aktívne: {exp} ({'zadané ručne' if snap.get('expect_manual') else snap.get('active_from')})",
         f"TDR počas merania: {tdr}", "", f"{'veličina':<16}{'nečinnosť ø/max':>20}{'záťaž ø/max':>20}"]
    for m, name, unit, f in METRICS:
        a.append(f"{name + ' [' + unit + ']':<16}{fmt_stat(summ['idle'].get(m), f):>20}{fmt_stat(summ['load'].get(m), f):>20}")
    a += ["", "Kontroly (záťaž):"] + [f"  {k:<12} {v:<13} {t}" for k, v, t in chk]
    a.append(f"Zdroj hodnôt: {', '.join(summ['load']['sources'])}")
    return "\n".join(a)


def parse_expect(s):
    m = re.fullmatch(r"(\d+)/(\d+)/(\d+)", s or "")
    return dict(zip(("mv", "pl", "clk"), map(int, m.groups()))) if m else None


def run(label, idle, load, warm, note, expect, yes):
    d = OUT / label
    if d.exists():
        d.rename(OUT / f"{label}_old_{datetime.datetime.now():%H%M%S}")
    d.mkdir(parents=True)
    print(f"Meranie {label}: zisťujem stav…")
    snap = snapshot(label, note)
    exp = parse_expect(expect)
    snap["expect_manual"] = bool(exp)
    exp = exp or snap.get("active_guess")
    snap["expected"] = exp
    (d / "snapshot.json").write_text(json.dumps(snap, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"  aktívne podľa logu: {exp}  ({snap.get('active_from')})")
    if snap.get("display_mode") == "igpu":
        print("  Radeon je vypnutý (t2-gmux iGPU) – merať sa nedá.")
        return 2
    live, rows, t_start = g.Live(), [], time.time()
    cols = ["t", "phase", "src", "temp", "hotspot", "clk", "volt", "pw", "activity", "memclk"] + ADL_COLS
    f = open(d / "samples.csv", "w", newline="", encoding="utf-8")
    w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
    w.writeheader()

    def rec(phase, secs, msg):
        end = time.time() + secs
        while time.time() < end:
            r = sample(live)
            r.update(t=round(time.time() - t_start, 1), phase=phase)
            rows.append(r)
            w.writerow(r)
            f.flush()
            sh = lambda k, fm: "–" if r.get(k) is None else fm.format(r[k])  # noqa: E731
            print(f"\r  [{msg} {int(end - time.time()):>3} s] {sh('clk', '{:.0f}')} MHz  {sh('volt', '{:.3f}')} V  "
                  f"{sh('pw', '{:.1f}')} W  {sh('temp', '{:.0f}')} °C  GFX {sh('activity', '{:.0f}')} %   ",
                  end="", flush=True)
            time.sleep(max(0.0, 1 - (time.time() - t_start) % 1))
        print()

    try:
        print(f"Necháj GPU v pokoji (zatvor hry/videá). Nečinnosť {idle} s.")
        if not yes:
            input("  Enter = začať… ")
        rec("idle", idle, "nečinnosť")
        print("Teraz spusti benchmark na Radeone (napr. Unigine Superposition alebo FurMark, okno/1080p) "
              "a nechaj ho bežať.")
        if not yes:
            input("  Keď beží, stlač Enter… ")
        rec("warmup", warm, "nábeh")
        rec("load", load, "záťaž")
    except KeyboardInterrupt:
        print("\n  Prerušené – vyhodnocujem, čo sa namerali.")
    finally:
        f.close()
    tdr = g.tdr_since(t_start)
    summ = summarize(rows)
    chk = checks(summ, exp)
    res = {"label": label, "expected": exp, "tdr": tdr, "summary": summ,
           "checks": [{"what": a, "result": b, "detail": c} for a, b, c in chk]}
    (d / "summary.json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    txt = report(snap, summ, chk, exp, tdr)
    (d / "report.txt").write_text(txt, encoding="utf-8")
    print("\n" + txt + f"\n\nUložené: {d}")
    print("Benchmark môžeš vypnúť.")
    return 0


# ---------------------------------------------------------------- porovnanie, balik
def load_run(label):
    d = OUT / label
    return (json.loads((d / "summary.json").read_text(encoding="utf-8")),
            json.loads((d / "snapshot.json").read_text(encoding="utf-8")))


def compare(a, b):
    (sa, na), (sb, nb) = load_run(a), load_run(b)
    out = [f"=== Porovnanie {a} → {b} ===",
           f"{a}: {sa['expected']}  ({na.get('note') or '–'})", f"{b}: {sb['expected']}  ({nb.get('note') or '–'})",
           f"TDR: {a} {sa['tdr']} · {b} {sb['tdr']}", "",
           f"{'záťaž':<22}{a + ' ø':>11}{b + ' ø':>11}{'Δ':>10}{'Δ %':>8}   {a + ' max':>10}{b + ' max':>10}"]
    for m, name, unit, f in METRICS:
        x, y = sa["summary"]["load"].get(m), sb["summary"]["load"].get(m)
        if not x or not y:
            out.append(f"{name + ' [' + unit + ']':<22}{'–':>11}{'–':>11}")
            continue
        dv = y["avg"] - x["avg"]
        pct = f"{dv / x['avg'] * 100:+.1f}" if x["avg"] else "–"
        out.append(f"{name + ' [' + unit + ']':<22}{f.format(x['avg']):>11}{f.format(y['avg']):>11}"
                   f"{('+' if dv >= 0 else '') + f.format(dv):>10}{pct:>8}   {f.format(x['max']):>10}{f.format(y['max']):>10}")
    ea, eb = sa["expected"] or {}, sb["expected"] or {}
    out += ["", "Zmena nastavenia: " + ", ".join(
        f"{k} {ea.get(k)}→{eb.get(k)}" for k in ("mv", "pl", "clk") if ea.get(k) != eb.get(k)) or "žiadna"]
    for run_, s in ((a, sa), (b, sb)):
        out.append(f"Kontroly {run_}: " + "; ".join(f"{c['what']} {c['result']}" for c in s["checks"]))
    txt = "\n".join(out)
    (OUT / f"compare_{a}_{b}.txt").write_text(txt, encoding="utf-8")
    print(txt + f"\n\nUložené: {OUT / f'compare_{a}_{b}.txt'}")
    return 0


def pack():
    z = g.DIR / f"measure_results_{datetime.datetime.now():%Y%m%d_%H%M}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        if OUT.exists():
            for p in OUT.rglob("*"):
                if p.is_file():
                    zf.write(p, p.relative_to(g.DIR))
        for n in ("log.txt", "profile.json", "calibration.json", "tests.json", "driver.json", "pending.json"):
            p = g.DIR / n
            if p.exists():
                zf.write(p, n)
    print(f"Hotovo – pošli tento súbor: {z}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Meranie pred/po pre GPU Undervolt")
    sp = ap.add_subparsers(dest="cmd", required=True)
    r = sp.add_parser("run")
    r.add_argument("label")
    r.add_argument("--idle", type=int, default=15)
    r.add_argument("--warmup", type=int, default=10)
    r.add_argument("--load", type=int, default=120)
    r.add_argument("--note", default="")
    r.add_argument("--expect", default="", help="mv/pl/clk, napr. 800/40/1400 (inak podla log.txt)")
    r.add_argument("--yes", action="store_true")
    s = sp.add_parser("snapshot")
    s.add_argument("label")
    c = sp.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    sp.add_parser("pack")
    args, _ = ap.parse_known_args(argv)   # --demo prepusti gpu_undervolt
    OUT.mkdir(parents=True, exist_ok=True)
    if args.cmd == "run":
        if not re.fullmatch(r"[\w-]{1,30}", args.label):
            sys.exit("Názov merania: len písmená, čísla, - a _ (napr. A, B, 40W).")
        return run(args.label, args.idle, args.load, args.warmup, args.note, args.expect, args.yes)
    if args.cmd == "snapshot":
        snap = snapshot(args.label)
        (OUT / f"snapshot_{args.label}.json").write_text(json.dumps(snap, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({k: snap.get(k) for k in ("display_mode", "registry_state", "registry", "active_guess",
                                                   "active_from", "driver_version")}, indent=2, ensure_ascii=False))
        return 0
    if args.cmd == "compare":
        return compare(args.a, args.b)
    return pack()


if __name__ == "__main__":
    if not g.DEMO and sys.platform != "win32":
        sys.exit("Iba Windows (alebo --demo).")
    sys.exit(main())
