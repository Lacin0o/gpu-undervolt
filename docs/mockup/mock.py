"""Nahlad okna (docs/screenshot_*.png): python mock.py blue|red core|soc out.html, potom headless Chrome
   --window-size=1040,940 --screenshot. Rozlozenie, texty a farby podla gpu_undervolt.py (v0.10)."""
import math
import sys

THEMES = {
    "blue": dict(BG="#111317", CARD="#1a1d23", CARD2="#232731", TXT="#e8eaed", DIM="#8b93a1", ACC="#4cc2ff",
                 ACC_D="#1f5a78", ACC_T="#04141c", ACC_H="#2a7fb0", AMB="#fbbf24", AMB_D="#6b5418", GOOD="#4ade80",
                 SP_TEMP="#ff8a65", SP_CLK="#4cc2ff", SP_PW="#4ade80", SP_V="#fbbf24"),
    "red": dict(BG="#111317", CARD="#1a1d23", CARD2="#232731", TXT="#e8eaed", DIM="#8b93a1", ACC="#ff4d4f",
                ACC_D="#6e1d22", ACC_T="#ffffff", ACC_H="#c42b31", AMB="#fbbf24", AMB_D="#6b5418", GOOD="#4ade80",
                SP_TEMP="#ff8a65", SP_CLK="#ff4d4f", SP_PW="#4ade80", SP_V="#fbbf24"),
}


def gauge(t, w, vals, rec, stock, value, step_ticks=False):
    """SVG posuvnika ako Gauge.draw(): drah 6 px, y=32, okraj 18, znacky stock/odporucane/min/max."""
    lo, hi = min(min(vals), rec, stock), max(max(vals), rec, stock)
    span = w - 36
    x = lambda v: 18 + (v - lo) / (hi - lo) * span  # noqa: E731
    warn = max(rec, stock)
    oc = value > warn
    y = 32
    side = lambda xx, b: b + ("w" if xx < 60 else "e" if xx > w - 60 else "")  # noqa: E731
    anc = {"s": ("middle", y - 20), "sw": ("start", y - 20), "se": ("end", y - 20),
           "n": ("middle", y + 23), "nw": ("start", y + 23), "ne": ("end", y + 23)}
    o = [f'<svg width="{w}" height="60" xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, Inter, sans-serif">',
         f'<line x1="{x(lo)}" y1="{y}" x2="{x(hi)}" y2="{y}" stroke="#2e333f" stroke-width="6" stroke-linecap="round"/>',
         f'<line x1="{x(min(vals))}" y1="{y}" x2="{x(min(warn, max(vals)))}" y2="{y}" stroke="{t["ACC_D"]}" stroke-width="6" stroke-linecap="round"/>']
    if max(vals) > warn:
        o.append(f'<line x1="{x(warn)}" y1="{y}" x2="{x(max(vals))}" y2="{y}" stroke="{t["AMB_D"]}" stroke-width="6" stroke-linecap="round"/>')
    if step_ticks:
        for a in vals:
            o.append(f'<line x1="{x(a)}" y1="{y-6}" x2="{x(a)}" y2="{y+6}" stroke="{t["DIM"]}" stroke-width="1"/>')
    col = t["AMB"] if oc else t["ACC"]
    o.append(f'<line x1="{x(lo)}" y1="{y}" x2="{x(value)}" y2="{y}" stroke="{col}" stroke-width="6" stroke-linecap="round"/>')

    def text(xx, a, s, fill):
        ta, yy = anc[a]
        o.append(f'<text x="{xx}" y="{yy}" text-anchor="{ta}" font-size="11" fill="{fill}">{s}</text>')
    sx, bx = x(stock), x(rec)
    o.append(f'<line x1="{sx}" y1="{y-12}" x2="{sx}" y2="{y+12}" stroke="{t["TXT"]}" stroke-width="2"/>')
    text(sx, side(sx, "s"), f"stock {stock}", t["TXT"])
    o.append(f'<polygon points="{bx-5},{y+12} {bx+5},{y+12} {bx},{y+5}" fill="{t["GOOD"]}"/>')
    text(bx, side(bx, "n"), f"recommended {rec}", t["GOOD"])
    for xe, s, a in ((x(min(vals)), f"min {min(vals)}", "w"), (x(max(vals)), f"max {max(vals)}", "e")):
        if abs(bx - xe) > 95:
            text(xe, "n" + a, s, t["DIM"])
        elif abs(sx - xe) > 95:
            text(xe, "s" + a, s, t["DIM"])
    vx = x(value)
    o.append(f'<circle cx="{vx}" cy="{y}" r="9" fill="{col}" stroke="{t["BG"]}" stroke-width="3"/>')
    o.append("</svg>")
    return "".join(o)


def card(t, name, unit, vals, rec, stock, value, ticks=False):
    risky = value > max(rec, stock)
    d = value - stock
    pct = d / stock * 100
    delta = f"{d:+d} {unit} vs stock ({pct:+.0f} %)" + ("&nbsp;&nbsp; ⚠ above factory and recommended (risk)" if risky else "")
    dcol = t["AMB"] if risky else t["GOOD"] if d < 0 else t["DIM"]
    return f'''<div class="card"><div class="ctop"><span class="cname">{name}</span>
      <span class="cval" style="color:{t["AMB"] if risky else t["ACC"]}">{value} {unit}</span></div>
      {gauge(t, 566, vals, rec, stock, value, ticks)}
      <div class="delta" style="color:{dcol}">{delta}</div></div>'''


def spark(t, title, value, color, seed, amp, base, n=120):
    w, h = 362, 72
    pts = []
    vals = [base + amp * (math.sin(i / 22 + seed) * 0.75 + math.sin(i / 7.3 + seed * 2) * 0.18
                          + math.sin(i / 2.1 + seed * 3) * 0.07) for i in range(n)]
    lo, hi = min(vals), max(vals)
    for i, v in enumerate(vals):
        pts.append(f"{6 + i * (w - 12) / (n - 1):.1f},{h - 6 - (v - lo) / (hi - lo) * (h - 34):.1f}")
    return f'''<svg width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, Inter, sans-serif">
      <text x="4" y="15" font-size="13" fill="{t["DIM"]}">{title}</text>
      <text x="{w-4}" y="22" text-anchor="end" font-size="21" font-weight="700" fill="{t["TXT"]}">{value}</text>
      <polyline points="{' '.join(pts)}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/></svg>'''


def page(t, tab, log, test_label="", test_running=False, title_suffix=""):
    sel = "red" if t is THEMES["red"] else "blue"
    dots = "".join(f'<b class="dot{" on" if k == sel else ""}" style="--c:{c}"></b>'
                   for k, c in (("red", "#ff4d4f"), ("blue", "#4cc2ff")))
    if tab == "core":
        cards = (card(t, "GFX voltage", "mV", list(range(700, 1051, 5)), 810, 950, 800)
                 + card(t, "Power limit", "W", list(range(20, 71)), 45, 50, 45)
                 + card(t, "GFX max clock", "MHz", sorted(set(range(700, 1666, 50)) | {1665}), 1400, 1450, 1400, True))
    else:
        cards = (card(t, "SoC voltage", "mV", list(range(700, 1051, 25)), 800, 1050, 800, True)
                 + card(t, "SoC max clock", "MHz", sorted(set(range(600, 1268, 25)) | {900, 1267}), 900, 1267, 900)
                 + card(t, "Memory max clock", "MHz", [736, 750] + list(range(760, 951, 10)), 736, 750, 850))
    seg = lambda labels, sel, extra="": "".join(  # noqa: E731
        f'<span class="seg{" on" if l == sel else ""}" {extra}>{l}</span>' for l in labels)
    btn = lambda label, kind="": f'<span class="btn {kind}">{label}</span>'  # noqa: E731
    return f'''<!DOCTYPE html><html><head><meta charset="utf-8"><style>
    * {{ box-sizing: border-box; }}
    body {{ margin:0; background:{t["BG"]}; color:{t["TXT"]}; font-family:"Segoe UI", Inter, sans-serif; width:1040px; }}
    .head {{ display:flex; align-items:center; padding:18px 22px 6px; }}
    .title {{ font-size:30px; font-weight:700; flex:1; letter-spacing:-0.2px; }}
    .pill {{ background:{t["CARD"]}; border-radius:12px; padding:5px 12px; font-size:14px; margin-left:8px; }}
    .pill i {{ font-style:normal; font-size:11px; margin-left:4px; }}
    .dots {{ display:inline-flex; gap:4px; background:{t["CARD2"]}; border-radius:10px; padding:4px 6px; margin-left:8px; }}
    .dot {{ width:22px; height:22px; border-radius:50%; position:relative; display:inline-block; }}
    .dot:after {{ content:""; position:absolute; left:4px; top:4px; width:14px; height:14px; border-radius:50%; background:var(--c); }}
    .dot.on {{ box-shadow: inset 0 0 0 1.5px #fff; }}
    .segs {{ display:inline-flex; background:{t["CARD2"]}; border-radius:10px; padding:3px; margin-left:8px; }}
    .seg {{ padding:4px 12px; font-size:14px; border-radius:8px; color:{t["TXT"]}; }}
    .seg.on {{ background:{t["ACC_H"]}; color:#fff; }}
    .sub {{ color:{t["DIM"]}; font-size:13.5px; padding:0 24px; }}
    .body {{ display:flex; gap:12px; padding:8px 22px; }}
    .left {{ flex:3; }} .right {{ flex:2; background:{t["CARD"]}; border-radius:16px; padding:14px 14px 12px; }}
    .tabs {{ display:flex; background:{t["CARD2"]}; border-radius:7px; padding:2px; margin-bottom:4px; }}
    .tabs .seg {{ flex:1; text-align:center; }}
    .card {{ background:{t["CARD"]}; border-radius:16px; margin:6px 0; padding:8px 0 6px; }}
    .ctop {{ display:flex; justify-content:space-between; align-items:center; padding:0 16px; }}
    .cname {{ color:{t["DIM"]}; font-size:16px; }} .cval {{ font-size:26px; font-weight:700; }}
    .card svg {{ display:block; margin:2px 10px 0; }}
    .delta {{ font-size:13.5px; padding:0 18px; }}
    .presets {{ display:flex; align-items:center; gap:4px; margin:6px 0 0 6px; color:{t["DIM"]}; font-size:13.5px; }}
    .presets .p {{ background:{t["CARD2"]}; color:{t["TXT"]}; border-radius:14px; padding:5px 13px; }}
    .note {{ color:{t["DIM"]}; font-size:12.5px; margin:5px 8px 0; line-height:1.35; }}
    .lt {{ font-size:17px; font-weight:700; margin:0 2px 4px; }}
    .src {{ color:{t["DIM"]}; font-size:12.5px; margin:4px 2px 10px; }}
    .prof {{ background:{t["CARD2"]}; border-radius:12px; padding:8px 10px; }}
    .ph {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:4px; }}
    .ph b {{ font-size:15px; }}
    .sw {{ display:inline-flex; align-items:center; gap:7px; font-size:13px; }}
    .sw i {{ width:36px; height:18px; border-radius:9px; background:{t["ACC"]}; position:relative; display:inline-block; }}
    .sw i:after {{ content:""; position:absolute; right:2px; top:2px; width:14px; height:14px; border-radius:7px; background:#fff; }}
    .sw.off i {{ background:#4a4d55; }} .sw.off i:after {{ right:auto; left:2px; }}
    .row {{ display:flex; align-items:center; gap:6px; margin:3px 0; font-size:13.5px; }}
    .row .n {{ flex:1; }} .v {{ color:{t["DIM"]}; font-size:12.5px; line-height:1.3; margin:0 0 6px 2px; }}
    .mini {{ background:{t["CARD"]}; border-radius:12px; padding:3px 12px; font-size:12.5px; }}
    .pw {{ color:{t["DIM"]}; font-size:12.5px; margin-top:4px; }}
    .ctl {{ background:{t["CARD"]}; border-radius:16px; margin:4px 22px 6px; padding:12px 16px 14px; }}
    .ctlrow {{ display:flex; justify-content:space-between; align-items:center; margin:2px 0 8px; font-size:14px; }}
    .btns {{ display:flex; gap:10px; margin-top:6px; }}
    .btn {{ flex:1; text-align:center; background:{t["CARD2"]}; border-radius:18px; padding:9px 4px; font-weight:700; font-size:14.5px; white-space:nowrap; }}
    .btn.main {{ background:{t["ACC"]}; color:{t["ACC_T"]}; }} .btn.test {{ background:{t["ACC_D"]}; }}
    .log {{ background:{t["CARD"]}; border-radius:12px; margin:0 22px 16px; padding:9px 12px; height:96px;
            font-family:Consolas, "DejaVu Sans Mono", monospace; font-size:12px; color:{t["DIM"]}; line-height:1.45; }}
    </style></head><body>
    <div class="head"><span class="title">Radeon Pro 5500M{title_suffix}</span>
      <span class="pill">Radeon only <i style="color:{t["GOOD"]}">●</i></span><span class="pill">AC power <i style="color:{t["GOOD"]}">●</i></span>
      <span class="pill">admin <i style="color:{t["GOOD"]}">●</i></span>
      <span class="dots">{dots}</span><span class="segs">{seg(["EN", "SK"], "EN")}</span></div>
    <div class="sub">Recommended: 810 mV · 45 W · 1400 MHz &nbsp; | &nbsp; Stock (VBIOS, SMU cap): 950 mV · 50 W · 1450 MHz &nbsp; | &nbsp; Selected: 800 mV · 45 W · 1400 MHz</div>
    <div class="body"><div class="left">
      <div class="tabs">{seg(["GFX core", "SoC &amp; memory"], "GFX core" if tab == "core" else "SoC &amp; memory")}</div>
      {cards}
      <div class="presets">Presets:&nbsp;<span class="p">Performance</span><span class="p">Recommended</span><span class="p">Efficient</span><span class="p">Quiet</span></div>
      <div class="note">Performance 1450 MHz/850 mV/50 W – not verified, run a stability test · Recommended 1400/810 · Efficient 1000/730 · Quiet 700/700 – verified on a real card.</div>
      <div class="note">Voltage: field 590 = voltage rounded to the nearest 6.25 mV step, confirmed by 4 points – every value in 5 mV steps is available.</div>
    </div><div class="right">
      <div class="lt">Live values</div>
      {spark(t, "GPU temperature", "67 °C" if test_running else "63 °C", t["SP_TEMP"], 0.3, 4, 63)}
      {spark(t, "GFX clock", "1382 MHz", t["SP_CLK"], 1.1, 40, 1360)}
      {spark(t, "Power", "41 W" if test_running else "39 W", t["SP_PW"], 2.0, 3, 39)}
      {spark(t, "Core voltage", "0.794 V", t["SP_V"], 2.7, 0.01, 0.79)}
      <div class="src">Source: AMD driver (ADL) – no HWiNFO needed.</div>
      <div class="prof"><div class="ph"><b>Profiles</b><span class="sw"><i></i>Switch with power source</span></div>
        <div class="row"><span class="n">🔌 AC</span><span class="mini">Load</span><span class="mini">Save</span></div>
        <div class="v">800 mV · 45 W · 1400 MHz<br>SoC 800 mV / 900 MHz · mem 736 MHz</div>
        <div class="row"><span class="n">🔋 Battery</span><span class="mini">Load</span><span class="mini">Save</span></div>
        <div class="v">730 mV · 30 W · 1000 MHz<br>SoC 800 mV / 900 MHz · mem 736 MHz</div>
        <div class="pw">Power: AC</div></div>
    </div></div>
    <div class="ctl">
      <div class="ctlrow"><span class="sw"><i></i>Temporary (safe): put the original table back into the registry after the GPU restart</span>
        <span>Test length (min): <span class="segs">{seg(["3", "5", "10", "20"], "5")}</span></span></div>
      <div class="ctlrow"><span class="sw"><i></i>Apply the profile at login and switch it in the background (Task Scheduler)</span>
        <b style="color:{t["ACC"]}">{test_label}</b></div>
      <div class="btns">{btn("Apply", "main")}{btn("Stop test" if test_running else "Stability test", "test")}{btn("Restore recommended")}{btn("Restore factory")}{btn("Import from MPT")}{btn("Backup folder")}</div>
    </div>
    <div class="log">{log}</div></body></html>'''


LOG_CORE = ("Card key: 0000. Backups: C:\\Users\\lacin\\gpu_undervolt_backup<br>"
            "Applied 800 mV / 45 W / 1400 MHz, SoC 800 mV / 900 MHz, memory 736 MHz (temporary). GPU restart: OK<br>"
            "Saved as the 🔌 AC profile: 800 mV / 45 W / 1400 MHz.<br>"
            "Profile 800 mV / 45 W / 1400 MHz has run 3 min without a driver crash – confirmed for apply at login.")
LOG_SOC = ("Testing 800 mV / 45 W / 1400 MHz for 5 min. Start a load now (a game or benchmark, e.g. Unigine Superposition) and keep it running.<br>"
           "⚠ Memory OC 850 MHz: watch for artifacts and flicker; the stability test only catches driver crashes, not memory errors.")

if __name__ == "__main__":
    theme, tab, out = sys.argv[1], sys.argv[2], sys.argv[3]
    t = THEMES[theme]
    html = page(t, "core", LOG_CORE) if tab == "core" else page(t, "soc", LOG_SOC, "Test: 3:12 left · max 71 °C", True)
    open(out, "w", encoding="utf-8").write(html)
