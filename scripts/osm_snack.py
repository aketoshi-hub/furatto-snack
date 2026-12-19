"""Geofabrik の地域別OSMデータから、スナックを抜き出す（GitHub Actions 上で動かす）。

  python3 scripts/osm_snack.py kanto   → data/raw/osm/r-kanto.json.gz

名前に「スナック」「Snack」を含む飲み屋、または bar=snack などのタグが付いた店。
「スナックコーナー」「スナック菓子」のような軽食・お菓子の店は外す。
データは © OpenStreetMap contributors（ODbL）。
"""
from __future__ import annotations
import gzip, json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "raw" / "osm"
FILTERS = ["nwr/amenity", "nwr/shop", "nwr/bar", "nwr/leisure", "nwr/building=commercial,retail"]

WORD = re.compile(r"(スナック|ｽﾅｯｸ|スナツク|snack)", re.I)
NOT = re.compile(r"(スナックコーナー|スナック菓子|スナックフード|snack ?corner|snack ?food|スナックショップ|フードコート|"
                 r"スナックバー.*(ＳＡ|SA|PA|ＰＡ)|サービスエリア|パーキングエリア)", re.I)
OK_AMENITY = {"bar", "pub", "nightclub", "karaoke_box", "biergarten", "", "restaurant", "cafe"}
BAD_SHOP = {"confectionery", "convenience", "supermarket", "bakery", "kiosk", "vending_machine", "deli", "chemist"}
DROP_PREFIX = ("name:", "alt_name:", "old_name:", "source", "note", "fixme", "FIXME", "tiger:", "is_in", "ref:",
               "official_name:", "short_name:", "brand:", "operator:", "building", "roof:", "height", "addr:")


def wanted(t: dict) -> bool:
    a, sh = t.get("amenity", ""), t.get("shop", "")
    if t.get("bar") == "snack" or t.get("cuisine") == "snack_bar":
        return a in ("bar", "pub", "nightclub", "")
    name = " ".join(t.get(k, "") for k in ("name", "name:ja", "name:en", "alt_name", "brand"))
    if not WORD.search(name) or NOT.search(name):
        return False
    if a not in OK_AMENITY or sh in BAD_SHOP:
        return False
    if a in ("restaurant", "cafe") and not re.search(r"(スナック|ｽﾅｯｸ)", name):
        return False
    if t.get("highway") or t.get("railway"):
        return False
    return True


def centroid(g):
    pts = []

    def walk(c):
        if isinstance(c[0], (int, float)):
            pts.append(c)
        else:
            for x in c:
                walk(x)
    walk(g["coordinates"])
    if not pts:
        return None
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)


def main():
    region = sys.argv[1]
    pbf = Path(f"/tmp/{region}.osm.pbf")
    if not pbf.exists():
        url = f"https://download.geofabrik.de/asia/japan/{region}-latest.osm.pbf"
        print("download", url, flush=True)
        for _ in range(6):
            r = subprocess.run(["curl", "-fL", "--retry", "8", "--retry-all-errors", "-C", "-", "-o", str(pbf), url])
            if r.returncode == 0:
                break
    subprocess.run(["osmium", "tags-filter", "-O", "-o", f"/tmp/{region}-f.osm.pbf", str(pbf), *FILTERS], check=True)
    subprocess.run(["osmium", "export", "-O", "-f", "geojsonseq", "--add-unique-id=type_id", "-o", f"/tmp/{region}.geojsonseq",
                    f"/tmp/{region}-f.osm.pbf"], check=True)
    uniq = {}
    with open(f"/tmp/{region}.geojsonseq", encoding="utf-8") as f:
        for line in f:
            line = line.strip().lstrip("\x1e")
            if not line:
                continue
            ft = json.loads(line)
            t = ft.get("properties") or {}
            uid = ft.get("id") or ""
            if not uid or not wanted(t):
                continue
            c = centroid(ft["geometry"])
            if not c:
                continue
            if uid[0] == "a":
                num = int(uid[1:])
                uid = ("w" if num % 2 == 0 else "r") + str(num // 2)
            if uid in uniq:
                continue
            tags = {k: v for k, v in t.items() if not k.startswith(DROP_PREFIX) or k in ("name:ja", "name:en", "name:ja-Hira",
                    "name:ja-Latn", "addr:full", "addr:city", "addr:province", "addr:quarter", "addr:neighbourhood",
                    "addr:block_number", "addr:housenumber", "addr:floor", "level")}
            uniq[uid] = {"osm": uid, "lat": round(c[0], 6), "lng": round(c[1], 6), **tags}
    OUT.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT / f"r-{region}.json.gz", "wt", encoding="utf-8") as f:
        json.dump(list(uniq.values()), f, ensure_ascii=False)
    print(region, len(uniq))


if __name__ == "__main__":
    main()
