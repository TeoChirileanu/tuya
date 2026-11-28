"""Descarcă istoricul de evenimente din Tuya Cloud (contor + centrală) în
data/cloud/<cheie>.json, incremental (doar ce e mai nou decât ultimul eveniment
salvat). Doar citire. Plafon de pagini + pauză între cereri (cota cloud).
Dacă plafonul oprește descărcarea la mijloc, intervalul rămas se ține minte în
data/cloud/<cheie>.gaps.json și se completează la rularea următoare.

    python src/istoric_cloud.py [zile=1] [max_pagini=200] [surse=contor,centrala]
"""
import json
import os
import sys
import time

import tinytuya

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "cloud")

# cheie fișier -> (nume în devices.json, filtru coduri sau None = tot)
SURSE = {
    "contor": ("Contor Chiril", "phase_a,phase_b,phase_c"),
    "centrala": ("Centrala Chiril", None),   # DP nestandard: filtrul nu e acceptat
}


def cloud():
    c = json.load(open(os.path.join(ROOT, "config", "tinytuya.json")))
    return tinytuya.Cloud(apiRegion=c["apiRegion"], apiKey=c["apiKey"],
                          apiSecret=c["apiSecret"])


RATE_LIMIT = 40000309


def fetch(cl, dev_id, codes, start, end, max_pages):
    """Evenimente [t_ms, code, value] din [start, end], cele mai noi primele.
    Întoarce (evenimente, complet, pagini_folosite)."""
    out, rk, page, retry = [], None, 0, 0
    while page < max_pages:
        q = {"type": "7", "start_time": start, "end_time": end, "size": 100}
        if codes:
            q["codes"] = codes
        if rk:
            q["start_row_key"] = rk
        r = cl.cloudrequest(f"/v1.0/devices/{dev_id}/logs", query=q)
        page += 1
        if not r.get("success"):
            if r.get("code") == RATE_LIMIT and retry < 3:
                retry += 1
                print(f"  limită de rată, aștept {20 * retry} s")
                time.sleep(20 * retry)
                continue
            print("  eroare:", r.get("code"), r.get("msg"))
            break
        retry = 0
        res = r["result"]
        out += [[l["event_time"], l["code"], l["value"]] for l in res["logs"]]
        if not res.get("has_next"):
            return out, True, page
        rk = res.get("next_row_key") or res.get("current_row_key")
        time.sleep(0.6)
    return out, False, page


def main():
    zile = float(sys.argv[1]) if len(sys.argv) > 1 else 1
    max_pages = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    surse = sys.argv[3].split(",") if len(sys.argv) > 3 else list(SURSE)
    os.makedirs(OUT, exist_ok=True)
    devs = {d["name"]: d["id"] for d in
            json.load(open(os.path.join(ROOT, "config", "devices.json")))}
    cl = cloud()
    end = int(time.time() * 1000)
    for key in surse:
        name, codes = SURSE[key]
        path = os.path.join(OUT, key + ".json")
        gpath = os.path.join(OUT, key + ".gaps.json")
        old = json.load(open(path)) if os.path.exists(path) else []
        gaps = json.load(open(gpath)) if os.path.exists(gpath) else []
        want = end - int(zile * 86400_000)
        first = min((e[0] for e in old), default=None)
        last = max((e[0] for e in old), default=0)
        # de descărcat: întâi cele mai noi, apoi golurile rămase, apoi înapoi în timp
        todo = [[max(want, last + 1), end]] + gaps
        if first and want < first:
            todo.append([want, first - 1])
        new, rest, budget = [], [], max_pages
        for a, b in todo:
            if budget <= 0:
                rest.append([a, b])
                continue
            got, complet, used = fetch(cl, devs[name], codes, a, b, budget)
            budget -= used
            new += got
            if not complet:      # s-a oprit la mijloc: rămâne [a, cel mai vechi primit]
                rest.append([a, min((e[0] for e in got), default=b)])
        ev = sorted({(e[0], e[1]): e for e in old + new}.values())
        json.dump(ev, open(path, "w"), separators=(",", ":"))
        json.dump(rest, open(gpath, "w"))
        print(f"{key}: +{len(new)} evenimente (total {len(ev)})"
              + (f" — RĂMAS de descărcat: {len(rest)} interval(e)" if rest else ""))


if __name__ == "__main__":
    main()
