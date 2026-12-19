"""data/raw/osm/r-*.json.gz をまとめて data/spots.json を作る（同じ店の重複を外す）。"""
from __future__ import annotations
import gzip, json, math, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data"
KEEP = ("opening_hours", "phone", "contact:phone", "website", "contact:website", "url", "karaoke", "smoking", "payment:cash",
        "payment:credit_cards", "payment:visa", "payment:jcb", "payment:mastercard", "payment:paypay", "image", "wikimedia_commons",
        "wikidata", "level", "addr:floor", "addr:full", "addr:housenumber", "addr:block_number", "addr:quarter",
        "addr:neighbourhood", "addr:city", "addr:province", "name:en", "name:ja-Latn", "name:ja-Hira", "description",
        "operator", "amenity", "bar", "cuisine", "charge", "fee", "check_date", "start_date", "drink:beer", "drink:wine",
        "drink:sake", "drink:shochu", "drink:whisky", "food", "outdoor_seating", "wheelchair", "reservation", "air_conditioning",
        "capacity", "seats", "contact:instagram", "contact:facebook", "contact:twitter", "language:en", "english")


def dist(a, b):
    dy = (a["lat"] - b["lat"]) * 111000
    dx = (a["lng"] - b["lng"]) * 111000 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)


def norm(n):
    n = re.sub(r"(スナック|ｽﾅｯｸ|snack|\s|　|・|＆|&)", "", n, flags=re.I)
    return n.lower()


def main():
    out, seen = [], {}
    for f in sorted((D / "raw" / "osm").glob("r-*.json.gz")):
        for t in json.load(gzip.open(f, "rt", encoding="utf-8")):
            name = t.get("name") or t.get("name:ja") or ""
            if not name:
                continue
            s = {"id": "o" + t["osm"], "name": name, "lat": t["lat"], "lng": t["lng"]}
            s.update({k: t[k] for k in KEEP if t.get(k)})
            key = norm(name)
            dup = next((o for o in seen.get(key, []) if dist(o, s) < 60), None)
            if dup:
                for k, v in s.items():
                    dup.setdefault(k, v)
                continue
            seen.setdefault(key, []).append(s)
            out.append(s)
    out.sort(key=lambda s: s["id"])
    with open(D / "spots.json", "w", encoding="utf-8") as fp:
        json.dump(out, fp, ensure_ascii=False, indent=0, sort_keys=True)
        fp.write("\n")
    print("spots", len(out))


if __name__ == "__main__":
    main()
