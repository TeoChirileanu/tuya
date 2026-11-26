"""Pagina docs/chiril/centrala/ — corelare tensiune (contor) cu centrala electrică.

Date: data/cloud/contor.json + data/cloud/centrala.json (din istoric_cloud.py).
Conținutul (grafice + tabel) e criptat AES-GCM cu cheie PBKDF2 din parolă
(config/parola_centrala.txt, gitignored) și decriptat în browser (WebCrypto).

    python src/istoric_cloud.py 1 && python src/gen_centrala.py
"""
import base64
import bisect
import html
import json
import os
from datetime import datetime

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

import gen_pagina as g

CLOUD = os.path.join(g.ROOT, "data", "cloud")
OUT = os.path.join(g.DOCS, "chiril", "centrala", "index.html")
ITER = 250_000
LOAD_KW = 8.0          # peste asta: casa trage din plin (centrala încălzește)
EL_KW = 8.5            # o rezistență a centralei, putere nominală la 230 V (măsurat)
EL_MIN = 5.0           # kW nominal pe fază peste care rezistența e considerată pornită
# P1 = rezistența de pe L3, P2 = L2+L3, P3 = L1+L2+L3 (observat din contor)
MODE_RO = {"eco": "eco", "comfortable": "confort"}
RING = ' stroke="var(--crit)" stroke-width="1.5"'
TR_OP = {0: 0, 1: 0.07, 2: 0.14, 3: 0.24}
PH = ("L1", "L2", "L3")
COL = {"L1": "var(--s1)", "L2": "var(--s2)", "L3": "var(--s3)", "T": "var(--crit)"}


def dec_phase(s):
    b = base64.b64decode(s)
    return (int.from_bytes(b[0:2], "big") / 10, int.from_bytes(b[2:5], "big") / 1000,
            int.from_bytes(b[5:8], "big"))


def samples():
    """Citiri contor: fazele raportate la câteva secunde distanță -> un rând."""
    ev = json.load(open(os.path.join(CLOUD, "contor.json")))
    out, cur = [], None
    for t, code, val in ev:
        if cur is None or t - cur["t"] > 60_000 or code in cur:
            cur = {"t": t}
            out.append(cur)
        cur[code] = dec_phase(val)
    return [s for s in out if all(k in s for k in ("phase_a", "phase_b", "phase_c"))]


def step(ev, code, conv):
    pts = [(t, conv(v)) for t, c, v in ev if c == code]
    times = [p[0] for p in pts]

    def at(t):
        i = bisect.bisect_right(times, t) - 1
        return pts[i][1] if i >= 0 else None
    return pts, at


def fit(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if not sxx:
        return None
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return my - b * mx, b


def ticks_time(t0, t1, width):
    span_h = (t1 - t0) / 3600_000
    stepn = next(s for s in (1, 2, 3, 6, 12, 24, 48, 96, 168) if span_h / s <= 10)
    st = stepn * 3600_000
    first = (t0 // st + 1) * st
    return [(t, datetime.fromtimestamp(t / 1000)) for t in range(int(first), int(t1), st)], stepn


def build():
    S = samples()
    cev = json.load(open(os.path.join(CLOUD, "centrala.json")))
    t_start = max(S[0]["t"], cev[0][0])
    S = [s for s in S if s["t"] >= t_start]
    sw_pts, sw_at = step(cev, "switch", lambda v: v == "true")
    tc_pts, tc_at = step(cev, "temp_current", int)
    _, mode_at = step(cev, "mode", str)

    rows = []
    for s in S:
        ph = [s["phase_a"], s["phase_b"], s["phase_c"]]
        kw = sum(p[2] for p in ph) / 1000
        # rezistive: conductanța A/V nu depinde de tensiune -> putere nominală la 230 V
        pn = [(a / v * 230 * 230 / 1000) if v else 0 for v, a, _ in ph]
        el = [x >= EL_MIN for x in pn]
        # putere centrală: rezistența la tensiunea reală, dar nu peste ce măsoară faza
        ckw = sum(min(ph[i][2] / 1000, EL_KW * (ph[i][0] / 230) ** 2)
                  for i in range(3) if el[i])
        rows.append({"t": s["t"], "V": [p[0] for p in ph], "A": [p[1] for p in ph],
                     "kw": kw, "on": sw_at(s["t"]), "T": tc_at(s["t"]),
                     "mode": MODE_RO.get(mode_at(s["t"]), mode_at(s["t"])),
                     "tr": sum(el), "ckw": ckw, "el": el,
                     "P": [p[2] / 1000 for p in ph]})
    t0, t1 = rows[0]["t"], rows[-1]["t"]

    # ---- statistici ----
    heavy = [r for r in rows if r["on"] and r["kw"] >= LOAD_KW]
    idle = [r for r in rows if r["kw"] < 3]
    def mean(v): return sum(v) / len(v) if v else float("nan")
    vmin_h = min(((min(r["V"][:2]), r) for r in heavy), key=lambda x: x[0], default=None)
    l3max = max(((r["V"][2], r) for r in rows), key=lambda x: x[0])
    fits = {p: fit([r["kw"] for r in rows], [r["V"][i] for r in rows]) for i, p in enumerate(PH)}

    # ---- grafic 1: tensiuni + putere + centrala, axă comună ----
    W, ML, MR = 920, 52, 70
    def x(t): return ML + (t - t0) / max(1, t1 - t0) * (W - ML - MR)
    svg = [f'<svg viewBox="0 0 {W} 560" width="100%" role="img" '
           'aria-label="Tensiuni pe faze, putere totală și centrala">']
    # benzi: treapta activă a centralei (fiecare citire ține până la următoarea)
    for r, nx in zip(rows, rows[1:]):
        if r["tr"]:
            svg.append(f'<rect x="{x(r["t"]):.1f}" y="10" width="{max(1, x(nx["t"]) - x(r["t"])):.1f}" '
                       f'height="510" fill="var(--s2)" opacity="{TR_OP[r["tr"]]}">'
                       f'<title>P{r["tr"]} · {r["mode"] or ""}</title></rect>')
    # etichete treaptă deasupra panoului de putere (doar la schimbare)
    prev, last_x = None, -99
    for r in rows:
        if r["tr"] != prev and r["tr"] and x(r["t"]) - last_x >= 22:
            last_x = x(r["t"])
            svg.append(f'<text class="tick" x="{x(r["t"]) + 2:.1f}" y="328" fill="var(--s2)">P{r["tr"]}</text>')
        prev = r["tr"]
    # panou V: y 10..290, 130..280 V
    def yv(v): return 10 + (280 - min(max(v, 130), 280)) / 150 * 280
    for v in range(140, 281, 20):
        svg.append(f'<line x1="{ML}" x2="{W - MR}" y1="{yv(v):.1f}" y2="{yv(v):.1f}" stroke="var(--grid)"/>'
                   f'<text class="tick" x="{ML - 6}" y="{yv(v) + 4:.1f}" text-anchor="end">{v}</text>')
    svg.append(f'<rect x="{ML}" y="{yv(253):.1f}" width="{W - ML - MR}" height="{yv(207) - yv(253):.1f}" fill="var(--band)"/>')
    for v, dash, lab in ((253, "", "253 V"), (207, "", "207 V"), (195.5, ' stroke-dasharray="5 4"', "195,5 V")):
        svg.append(f'<line x1="{ML}" x2="{W - MR}" y1="{yv(v):.1f}" y2="{yv(v):.1f}" stroke="var(--crit)"{dash} opacity="0.6"/>'
                   f'<text class="lim" x="{W - MR + 4}" y="{yv(v) + 4:.1f}">{lab}</text>')
    for i, p in enumerate(PH):
        pts = " ".join(f"{x(r['t']):.1f},{yv(r['V'][i]):.1f}" for r in rows)
        svg.append(f'<polyline points="{pts}" fill="none" stroke="{COL[p]}" stroke-width="1.6"/>')
    # panou kW + temp: y 320..520
    def yk(k): return 520 - min(k, 20) / 20 * 200
    def yt(c): return 520 - min(max(c, 0), 100) / 100 * 200
    for k in range(0, 21, 5):
        svg.append(f'<line x1="{ML}" x2="{W - MR}" y1="{yk(k):.1f}" y2="{yk(k):.1f}" stroke="var(--grid)"/>'
                   f'<text class="tick" x="{ML - 6}" y="{yk(k) + 4:.1f}" text-anchor="end">{k}</text>'
                   f'<text class="tick" x="{W - MR + 4}" y="{yk(k) + 4:.1f}">{k * 5}°</text>')
    area = (f"{x(t0):.1f},{yk(0):.1f} " + " ".join(f"{x(r['t']):.1f},{yk(r['kw']):.1f}" for r in rows)
            + f" {x(t1):.1f},{yk(0):.1f}")
    svg.append(f'<polygon points="{area}" fill="var(--s1)" opacity="0.25" stroke="var(--s1)"/>')
    tpts = " ".join(f"{x(t):.1f},{yt(c):.1f}" for t, c in tc_pts if t0 <= t <= t1)
    svg.append(f'<polyline points="{tpts}" fill="none" stroke="{COL["T"]}" stroke-width="1.2"/>')
    svg.append(f'<text class="tick" x="{ML}" y="314">putere totală casă [kW] (albastru) · '
               'temperatură apă centrală [°C] (roșu) · fundal portocaliu = treapta centralei (mai închis = mai multe rezistențe)</text>')
    ticks, stepn = ticks_time(t0, t1, W)
    fmt = "%H:%M" if stepn < 24 else "%d.%m"
    for t, d in ticks:
        lab = d.strftime("%d.%m %H:%M") if d.hour == 0 or stepn >= 24 else d.strftime(fmt)
        svg.append(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="520" y2="525" stroke="var(--axis)"/>'
                   f'<text class="tick" x="{x(t):.1f}" y="540" text-anchor="middle">{lab}</text>')
    for i, p in enumerate(PH):
        svg.append(f'<text class="dlab" x="{ML + 10 + i * 46}" y="28" fill="{COL[p]}">{p}</text>')
    svg.append("</svg>")

    # ---- grafice pe faze: V (stânga), A și kW (dreapta), rezistența centralei pe fundal ----
    def phase_panel(i):
        p, PHH, top, bot = PH[i], 250, 22, 222
        def yv(v): return top + (280 - min(max(v, 130), 280)) / 150 * (bot - top)
        def ya(a): return bot - min(a, 40) / 40 * (bot - top)        # 0..40 A
        def yw(k): return bot - min(k, 10) / 10 * (bot - top)        # 0..10 kW
        o = [f'<svg viewBox="0 0 {W} {PHH}" width="100%" role="img" aria-label="Faza {p}">']
        for r, nx in zip(rows, rows[1:]):
            if r["el"][i]:
                o.append(f'<rect x="{x(r["t"]):.1f}" y="{top}" width="{max(1, x(nx["t"]) - x(r["t"])):.1f}" '
                         f'height="{bot - top}" fill="var(--s2)" opacity="0.16"/>')
        for v in range(140, 281, 20):
            o.append(f'<line x1="{ML}" x2="{W - MR}" y1="{yv(v):.1f}" y2="{yv(v):.1f}" stroke="var(--grid)"/>'
                     f'<text class="tick" x="{ML - 6}" y="{yv(v) + 4:.1f}" text-anchor="end">{v}</text>')
        for k in range(0, 11, 2):
            o.append(f'<text class="tick" x="{W - MR + 4}" y="{yw(k) + 4:.1f}">{k * 4}A {k}kW</text>')
        for v, dash in ((253, ""), (207, ""), (195.5, ' stroke-dasharray="5 4"')):
            o.append(f'<line x1="{ML}" x2="{W - MR}" y1="{yv(v):.1f}" y2="{yv(v):.1f}" '
                     f'stroke="var(--crit)"{dash} opacity="0.5"/>')
        area = (f"{x(t0):.1f},{bot} " + " ".join(f"{x(r['t']):.1f},{ya(r['A'][i]):.1f}" for r in rows)
                + f" {x(t1):.1f},{bot}")
        o.append(f'<polygon points="{area}" fill="var(--muted)" opacity="0.28"/>')
        o.append('<polyline points="' + " ".join(f"{x(r['t']):.1f},{yw(r['P'][i]):.1f}" for r in rows)
                 + '" fill="none" stroke="var(--ink2)" stroke-width="1.2" stroke-dasharray="4 3"/>')
        o.append('<polyline points="' + " ".join(f"{x(r['t']):.1f},{yv(r['V'][i]):.1f}" for r in rows)
                 + f'" fill="none" stroke="{COL[p]}" stroke-width="2"/>')
        for r in rows:
            d = datetime.fromtimestamp(r["t"] / 1000)
            bad = not (g.V_LO <= r["V"][i] <= g.V_HI)
            o.append(f'<circle cx="{x(r["t"]):.1f}" cy="{yv(r["V"][i]):.1f}" r="{3.2 if bad else 2.4}" '
                     f'fill="{COL[p]}"{RING if bad else ""}>'
                     f'<title>{p} {d:%d.%m %H:%M} · {f1(r["V"][i])} V · {f1(r["A"][i])} A · '
                     f'{f1(r["P"][i])} kW · rezistență {"pornită" if r["el"][i] else "oprită"} · '
                     f'P{r["tr"]} {r["mode"] or ""}</title></circle>')
        for t, d in ticks:
            lab = d.strftime("%d.%m %H:%M") if d.hour == 0 or stepn >= 24 else d.strftime(fmt)
            o.append(f'<text class="tick" x="{x(t):.1f}" y="{bot + 18}" text-anchor="middle">{lab}</text>')
        o.append(f'<text class="dlab" x="{ML}" y="14" fill="{COL[p]}">{p}</text>'
                 f'<text class="tick" x="{ML + 28}" y="14">— tensiune [V] (linie colorată) · curent [A] '
                 '(gri plin) · putere [kW] (gri punctat) · portocaliu = rezistența centralei pe '
                 f'{p} pornită</text></svg>')
        return "".join(o)
    def f1(v): return g.fnum(v, 1)
    panels = "".join(phase_panel(i) for i in range(3))

    # ---- grafic 2: V în funcție de putere (dispersie + dreaptă) ----
    SW, SH, sl, sb = 920, 360, 52, 40
    def sx(k): return sl + min(k, 20) / 20 * (SW - sl - 120)
    def sy(v): return 10 + (280 - min(max(v, 130), 280)) / 150 * (SH - 10 - sb)
    sc = [f'<svg viewBox="0 0 {SW} {SH}" width="100%" role="img" aria-label="Tensiune vs putere">']
    for v in range(140, 281, 20):
        sc.append(f'<line x1="{sl}" x2="{SW - 120}" y1="{sy(v):.1f}" y2="{sy(v):.1f}" stroke="var(--grid)"/>'
                  f'<text class="tick" x="{sl - 6}" y="{sy(v) + 4:.1f}" text-anchor="end">{v}</text>')
    for k in range(0, 21, 2):
        sc.append(f'<text class="tick" x="{sx(k):.1f}" y="{SH - sb + 16}" text-anchor="middle">{k}</text>')
    sc.append(f'<text class="tick" x="{(SW - 120) / 2:.0f}" y="{SH - 4}" text-anchor="middle">putere totală casă [kW]</text>')
    sc.append(f'<line x1="{sl}" x2="{SW - 120}" y1="{sy(195.5):.1f}" y2="{sy(195.5):.1f}" stroke="var(--crit)" stroke-dasharray="5 4"/>')
    sc.append(f'<line x1="{sl}" x2="{SW - 120}" y1="{sy(253):.1f}" y2="{sy(253):.1f}" stroke="var(--crit)" opacity="0.6"/>')
    for i, p in enumerate(PH):
        for r in rows:
            sc.append(f'<circle cx="{sx(r["kw"]):.1f}" cy="{sy(r["V"][i]):.1f}" r="2.5" fill="{COL[p]}" opacity="0.55"/>')
    used = []
    for i, p in enumerate(PH):
        f = fits[p]
        if f:
            a, b = f
            y20 = a + b * 18
            ly = sy(y20) + 4
            while any(abs(ly - u) < 14 for u in used):   # etichete fără suprapunere
                ly += 14
            used.append(ly)
            sc.append(f'<line x1="{sx(0):.1f}" y1="{sy(a):.1f}" x2="{sx(18):.1f}" y2="{sy(y20):.1f}" '
                      f'stroke="{COL[p]}" stroke-width="2"/>'
                      f'<text class="dlab" x="{SW - 114}" y="{ly:.1f}" fill="{COL[p]}">'
                      f'{p}: {b:+.1f} V/kW</text>')
    sc.append("</svg>")

    # ---- tabel ----
    def vtd(v):
        return f"<td class='bad'>{f1(v)}</td>" if not (g.V_LO <= v <= g.V_HI) else f"<td>{f1(v)}</td>"
    trs = []
    for r in reversed(rows):
        d = datetime.fromtimestamp(r["t"] / 1000)
        per = "".join(vtd(r["V"][i]) + f"<td>{f1(r['A'][i])}</td><td class='sep'>{f1(r['P'][i])}</td>"
                      for i in range(3))
        trs.append(f"<tr><td>{d:%d.%m.%Y %H:%M}</td>{per}<td>{f1(r['kw'])}</td>"
                   f"<td>{('P' + str(r['tr'])) if r['tr'] else ('oprită' if not r['on'] else '—')}</td>"
                   f"<td>{html.escape(r['mode'] or '')}</td><td>{f1(r['ckw']) if r['tr'] else ''}</td>"
                   f"<td>{r['T'] if r['T'] is not None else ''}</td></tr>")

    grp = {}
    for r in rows:
        grp.setdefault((r["tr"], r["mode"] or "—"), []).append(r)
    gtr = []
    for (tr, md), rs in sorted(grp.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        allv = [v for r in rs for v in r["V"]]
        sub = sum(1 for v in allv if v < g.V_ABS_LO)
        gtr.append(f"<tr><td>{'P' + str(tr) if tr else 'fără rezistențe'}</td><td>{html.escape(md)}</td>"
                   f"<td>{len(rs)}</td>"
                   + "".join(vtd(mean([r['V'][i] for r in rs])) for i in range(3))
                   + f"<td class='{'bad' if min(allv) < g.V_ABS_LO else ''}'>{f1(min(allv))}</td>"
                   f"<td class='{'bad' if max(allv) > g.V_HI else ''}'>{f1(max(allv))}</td>"
                   + "".join(f"<td>{f1(mean([r['A'][i] for r in rs]))} A<br>"
                             f"<span class='note'>{f1(mean([r['P'][i] for r in rs]))} kW</span></td>"
                             for i in range(3))
                   + f"<td>{f1(mean([r['kw'] for r in rs]))}</td>"
                   f"<td>{f1(mean([r['ckw'] for r in rs])) if tr else ''}</td>"
                   f"<td>{100 * sub / len(allv):.0f}%</td></tr>")

    def dt(t): return datetime.fromtimestamp(t / 1000)
    tiles = f"""<div class="tiles">
  <div class="tile"><div class="v bad">{f1(mean([min(r['V'][:2]) for r in heavy]))} V</div>
    <div class="l">tensiune medie L1/L2 cu centrala pornită și casa ≥ {LOAD_KW:.0f} kW ({len(heavy)} citiri)</div></div>
  <div class="tile"><div class="v">{f1(mean([min(r['V'][:2]) for r in idle]))} V</div>
    <div class="l">tensiune medie L1/L2 cu consum &lt; 3 kW ({len(idle)} citiri)</div></div>
  <div class="tile"><div class="v bad">{f1(vmin_h[0]) if vmin_h else '–'} V</div>
    <div class="l">minim L1/L2 sub sarcină{f" — {dt(vmin_h[1]['t']):%d.%m %H:%M}, {f1(vmin_h[1]['kw'])} kW" if vmin_h else ''}</div></div>
  <div class="tile"><div class="v{' bad' if l3max[0] > g.V_HI else ''}">{f1(l3max[0])} V</div>
    <div class="l">maxim L3 — {dt(l3max[1]['t']):%d.%m %H:%M}, casa {f1(l3max[1]['kw'])} kW</div></div>
</div>"""

    body = f"""{tiles}
<div class="card">
<h2 style="font-size:18px;margin:0 0 10px">Tensiuni, consum și centrala în timp</h2>
{''.join(svg)}
<p class="note">Sus: tensiunile pe faze (banda verde = 207–253 V, linia punctată = 195,5 V
minim absolut). Jos: puterea totală trasă de casă (contor) și temperatura apei din
centrală. Fundalul portocaliu arată treapta centralei: P1 deschis, P2 mediu, P3 închis.</p>
</div>
<div class="card">
<h2 style="font-size:18px;margin:0 0 10px">Pe fiecare fază: tensiune, curent, putere</h2>
{panels}
<p class="note">Când rezistența centralei de pe o fază pornește (fundal portocaliu),
curentul pe faza aceea sare la ~25–37 A și tensiunea cade. Treci cu mouse-ul peste puncte
pentru valorile exacte.</p>
</div>
<div class="card">
<h2 style="font-size:18px;margin:0 0 10px">Pe trepte de putere și mod</h2>
<table><thead><tr><th>Treaptă</th><th>Mod</th><th>Citiri</th><th>L1 medie</th><th>L2 medie</th>
<th>L3 medie</th><th>Minim</th><th>Maxim</th><th>L1 A / kW</th><th>L2 A / kW</th>
<th>L3 A / kW</th><th>Casă [kW]</th><th>Centrală [kW]</th>
<th>Valori &lt; 195,5 V</th></tr></thead>
<tbody>{''.join(gtr)}</tbody></table>
<p class="note">Treapta e dedusă din contor: fiecare rezistență a centralei (~{g.fnum(EL_KW)} kW la
230 V) apare pe câte o fază — P1 = L3, P2 = L2+L3, P3 = L1+L2+L3. Puterea centralei e
estimată la tensiunea reală: o rezistență dă doar P·(U/230)², deci la 160 V scoate ~48%
din putere. Treapta maximă setată în centrală (P1–P3) nu se păstrează în istoricul cloud
(acum: P3); modul eco/confort da.</p>
</div>
<div class="card">
<h2 style="font-size:18px;margin:0 0 10px">Tensiunea în funcție de consum</h2>
{''.join(sc)}
<p class="note">Fiecare punct = o citire a contorului (fazele separat). Dreapta = regresie
liniară; panta arată câți volți pierde faza pentru fiecare kW consumat. O rețea în
regulă are pante mici (sub ~1 V/kW); pante mari pe L1/L2 împreună cu creșterea L3
indică impedanță mare a rețelei / a nulului.</p>
</div>
<div class="card">
<h2 style="font-size:18px;margin:0 0 10px">Citiri (cele mai recente primele)</h2>
<table class="ph"><thead>
<tr><th></th><th colspan="3" style="color:var(--s1)">L1</th><th colspan="3" style="color:var(--s2)">L2</th>
<th colspan="3" style="color:var(--s3)">L3</th><th colspan="5"></th></tr>
<tr><th>Data / ora</th><th>V</th><th>A</th><th class="sep">kW</th><th>V</th><th>A</th><th class="sep">kW</th>
<th>V</th><th>A</th><th class="sep">kW</th><th>Casă kW</th><th>Treaptă</th><th>Mod</th><th>Centrală kW</th><th>Apă °C</th></tr></thead>
<tbody>{''.join(trs)}</tbody></table>
</div>"""
    sub = (f"Contor trifazat + centrala electrică, {dt(t0):%d.%m.%Y %H:%M} – {dt(t1):%d.%m.%Y %H:%M} "
           f"· {len(rows)} citiri · date din Tuya Cloud")
    return body, sub


def encrypt(text, password):
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITER).derive(password.encode())
    ct = AESGCM(key).encrypt(iv, text.encode(), None)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {"salt": b64(salt), "iv": b64(iv), "ct": b64(ct), "iter": ITER}


UNLOCK_JS = """
(function () {
  var P = PAYLOAD, f = document.getElementById('lock'), msg = document.getElementById('msg');
  function u8(s) { return Uint8Array.from(atob(s), function (c) { return c.charCodeAt(0); }); }
  async function open(pw) {
    var k = await crypto.subtle.importKey('raw', new TextEncoder().encode(pw), 'PBKDF2', false, ['deriveKey']);
    var key = await crypto.subtle.deriveKey({ name: 'PBKDF2', salt: u8(P.salt), iterations: P.iter, hash: 'SHA-256' },
      k, { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
    var pt = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: u8(P.iv) }, key, u8(P.ct));
    document.getElementById('content').innerHTML = new TextDecoder().decode(pt);
    f.style.display = 'none';
    try { sessionStorage.setItem('pw-centrala', pw); } catch (e) {}
  }
  f.addEventListener('submit', function (e) {
    e.preventDefault(); msg.textContent = 'se deschide…';
    open(f.pw.value).catch(function () { msg.textContent = 'parolă greșită'; });
  });
  var s = null; try { s = sessionStorage.getItem('pw-centrala'); } catch (e) {}
  if (s) open(s).catch(function () {});
})();
"""


def main():
    body, sub = build()
    pw = open(os.path.join(g.ROOT, "config", "parola_centrala.txt"), encoding="utf-8").read().strip()
    payload = json.dumps(encrypt(body, pw))
    page = f"""<!doctype html>
<html lang="ro">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Chiril — centrala și tensiunea</title>
<style>{g.CSS}
#lock input {{ font: inherit; padding: 6px 10px; border-radius: 6px; border: 1px solid var(--ring);
  background: var(--page); color: var(--ink); }}
#lock button {{ font: inherit; padding: 6px 14px; border-radius: 6px; cursor: pointer;
  border: 1px solid var(--ring); background: var(--s1); color: #fff; }}
table.ph td, table.ph th {{ padding: 5px 6px; }}
td {{ white-space: nowrap; }}
.sep {{ border-right: 1px solid var(--axis); }}</style>
</head>
<body>
<main>
<p class="note"><a href="../">← Calitatea tensiunii — Chiril</a></p>
<h1>Centrala electrică și scăderea tensiunii — Chiril</h1>
<p class="sub">{sub}</p>
<form id="lock" class="card">
  <label>Parolă: <input type="password" name="pw" autofocus autocomplete="current-password"></label>
  <button>Deschide</button> <span id="msg" class="note"></span>
</form>
<div id="content"></div>
</main>
<script>const PAYLOAD = {payload};
{UNLOCK_JS}</script>
</body>
</html>
"""
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w", encoding="utf-8", newline="\n").write(page)
    print(OUT, len(page) // 1024, "KB")
    # previzualizare necriptată pentru verificare locală (în afara docs/)
    prev = os.path.join(CLOUD, "preview_centrala.html")
    open(prev, "w", encoding="utf-8").write(page.replace('<div id="content"></div>',
                                                         f'<div id="content">{body}</div>'))


if __name__ == "__main__":
    main()
