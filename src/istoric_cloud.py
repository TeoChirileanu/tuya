"""Descarcă istoricul de evenimente din Tuya Cloud (contor + centrală) în
data/cloud/<cheie>.json, incremental (doar ce e mai nou decât ultimul eveniment
salvat). Doar citire. Plafon de pagini + pauză între cereri (cota cloud).

    python src/istoric_cloud.py [zile=1] [max_pagini=200]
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


def fetch(cl, dev_id, codes, start, end, max_pages):
    """Evenimente [t_ms, code, value] din [start, end], cele mai noi primele."""
    out, rk = [], None
    for page in range(max_pages):
        q = {"type": "7", "start_time": start, "end_time": end, "size": 100}
        if codes:
            q["codes"] = codes
        if rk:
            q["start_row_key"] = rk
        r = cl.cloudrequest(f"/v1.0/devices/{dev_id}/logs", query=q)
        if not r.get("success"):
            print("  eroare:", r.get("code"), r.get("msg"))
            break
        res = r["result"]
        out += [[l["event_time"], l["code"], l["value"]] for l in res["logs"]]
        if not res.get("has_next"):
            return out, True
        rk = res.get("next_row_key") or res.get("current_row_key")
        time.sleep(0.4)
    return out, False


def main():
    zile = float(sys.argv[1]) if len(sys.argv) > 1 else 1
    max_pages = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    os.makedirs(OUT, exist_ok=True)
    devs = {d["name"]: d["id"] for d in
            json.load(open(os.path.join(ROOT, "config", "devices.json")))}
    cl = cloud()
    end = int(time.time() * 1000)
    for key, (name, codes) in SURSE.items():
        path = os.path.join(OUT, key + ".json")
        old = json.load(open(path)) if os.path.exists(path) else []
        want = end - int(zile * 86400_000)
        first = min((e[0] for e in old), default=None)
        last = max((e[0] for e in old), default=0)
        new, complet = fetch(cl, devs[name], codes, max(want, last + 1), end, max_pages)
        if complet and first and want < first:      # completează și înapoi în timp
            more, complet = fetch(cl, devs[name], codes, want, first - 1, max_pages)
            new += more
        ev = sorted({(e[0], e[1]): e for e in old + new}.values())
        json.dump(ev, open(path, "w"), separators=(",", ":"))
        print(f"{key}: +{len(new)} evenimente (total {len(ev)})"
              + ("" if complet else f" — OPRIT la {max_pages} pagini, mai rulează"))


if __name__ == "__main__":
    main()
