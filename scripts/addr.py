"""スナックの都道府県・市区町村を、国土地理院の逆ジオコーダで補う（GitHub Actions 上で動かす）。

入力: data/spots.json（lat/lng）  出力: data/addr.json {"lat,lng": [都道府県, 市区町村, 町字]}
"""
from __future__ import annotations
import json, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from net import get, load, dump  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data"


def muni():
    js = get("https://maps.gsi.go.jp/js/muni.js", delay=1).decode("utf-8")
    out = {}
    for code, val in re.findall(r'MUNI_ARRAY\["(\d+)"\]\s*=\s*\'([^\']+)\'', js):
        p = val.split(",")
        out[str(int(code))] = (p[1], p[3].replace("　", ""))
    return out


def main():
    spots = load(D / "spots.json", [])
    cache = load(D / "addr.json", {})
    M = muni()
    dump(D / "muni.json", sorted({f"{a}|{b}" for a, b in M.values()}))
    t0 = time.time()
    n = 0
    for s in spots:
        k = f'{s["lat"]:.5f},{s["lng"]:.5f}'
        if k in cache:
            continue
        if time.time() - t0 > 100 * 60:
            break
        try:
            j = json.loads(get(f"https://mreversegeocoder.gsi.go.jp/reverse-geocoder/LonLatToAddress?lat={s['lat']}&lon={s['lng']}", delay=0.25))
            r = j.get("results") or {}
            m = M.get(str(int(r.get("muniCd") or 0)))
            cache[k] = [m[0], m[1], r.get("lv01Nm", "").replace("－", "")] if m else ["", "", ""]
        except Exception as ex:
            print("ERR", k, ex, flush=True)
        n += 1
        if n % 200 == 0:
            dump(D / "addr.json", cache)
            print(n, flush=True)
    dump(D / "addr.json", cache)
    print("addr", len(cache))


if __name__ == "__main__":
    main()
