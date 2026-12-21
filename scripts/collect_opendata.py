"""自治体のオープンデータ「食品等営業許可・届出一覧」からスナックを拾う（GitHub Actions で動かす）。

- CKAN のカタログ（BODIK・東京都・e-Gov データポータル）で営業許可の一覧を探し、CSV を落とす
- 施設名に「スナック」とある飲食店だけを残す。製造・販売の許可や、有効期限が切れたものは外す
- 緯度経度が無い行は国土地理院の住所検索で位置を出す
- 出力 data/opendata.json（出典の自治体・データ名・ライセンス付き）
"""
from __future__ import annotations
import csv, datetime, hashlib, io, json, re, sys, urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from net import get, load, dump

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "opendata.json"
GEO = ROOT / "data" / "raw" / "od_geo.json"   # 住所→位置のキャッシュ

CKAN = [
    "https://data.bodik.jp/api/3/action/",
    "https://catalog.data.metro.tokyo.lg.jp/api/3/action/",
    "https://data.e-gov.go.jp/data/api/action/",
]
QUERIES = ["食品等営業許可", "食品営業許可", "営業許可 飲食店", "food_business"]
# カタログに無いが自治体が公開している一覧
DIRECT = [
    {"org": "山梨県", "title": "食品等営業許可・届出一覧", "license": "CC BY 4.0",
     "page": "https://www.pref.yamanashi.jp/eisei-ykm/itiranhyou1.html",
     "url": "https://www.pref.yamanashi.jp/documents/23776/190004_food_business_all.csv"},
]

PREF_RE = re.compile(r"^(北海道|東京都|京都府|大阪府|.{2,3}県)")
SNACK = re.compile(r"(スナック|ｽﾅｯｸ|すなっく|SNACK)", re.I)
NOT_BAR = re.compile(r"(スナック菓子|菓子|製造|販売|コーナー|ｺｰﾅｰ|売店|自動販売)")
TYPE_NG = re.compile(r"(製造|販売|処理|調理機能を有する自動|菓子|冷凍|添加物|食肉|魚介|乳|集団給食|届出)")


def ckan_packages():
    seen = {}
    for base in CKAN:
        for q in QUERIES:
            start = 0
            while True:
                url = base + "package_search?" + urllib.parse.urlencode({"q": q, "rows": 1000, "start": start})
                try:
                    r = json.loads(get(url, delay=1.0, timeout=120))["result"]
                except Exception as ex:
                    print("NG", url, ex, flush=True)
                    break
                for p in r["results"]:
                    t = (p.get("title") or "") + " " + (p.get("name") or "")
                    if not re.search(r"(営業許可|food_business|食品等営業)", t, re.I):
                        continue
                    seen.setdefault(p["id"], (base, p))
                start += 1000
                if start >= r["count"]:
                    break
    print("datasets", len(seen), flush=True)
    for base, p in seen.values():
        org = ((p.get("organization") or {}).get("title") or "").strip()
        page = base.split("/api/")[0].replace("/data/api", "/data") + "/dataset/" + p["name"]
        for res in p.get("resources", []):
            u = res.get("url") or ""
            fmt = (res.get("format") or "").lower()
            if fmt == "csv" or u.lower().split("?")[0].endswith(".csv"):
                yield {"org": org, "title": p.get("title", ""), "license": p.get("license_title") or "",
                       "page": page, "url": u}


def decode(b):
    for enc in ("utf-8-sig", "cp932", "utf-16"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def col(head, *keys, ng=()):
    for k in keys:
        for i, h in enumerate(head):
            if k in h and not any(n in h for n in ng):
                return i
    return None


def parse_date(v):
    v = (v or "").strip()
    m = re.search(r"(\d{4})\D(\d{1,2})\D(\d{1,2})", v) or re.search(r"^(\d{4})(\d{2})(\d{2})$", v)
    if m:
        try:
            return datetime.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    m = re.search(r"(令和|平成)(\d+|元)年(\d+)月(\d+)日", v)
    if m:
        y = 1 if m[2] == "元" else int(m[2])
        y += 2018 if m[1] == "令和" else 1988
        try:
            return datetime.date(y, int(m[3]), int(m[4]))
        except ValueError:
            return None
    return None


def rows_from(src, text):
    rows = list(csv.reader(io.StringIO(text)))
    hi = next((i for i, r in enumerate(rows[:10]) if any(("名称" in c or "屋号" in c) for c in r)), None)
    if hi is None:
        return
    head = [c.strip() for c in rows[hi]]
    i_name = col(head, "施設の名称", "施設名称", "屋号", "名称", ng=("営業者", "法人", "代表", "申請者", "ﾌﾘｶﾞﾅ", "フリガナ", "カナ"))
    i_addr = col(head, "施設所在地", "施設の所在地", "施設住所", "所在地", "住所", ng=("営業者", "法人", "申請者", "代表"))
    i_type = col(head, "営業の種類", "業種", "営業種別", "許可の種類")
    i_lat, i_lng = col(head, "緯度"), col(head, "経度")
    i_end = col(head, "有効期間の終了", "有効期限", "許可期限", "終了日", "満了")
    i_stop = col(head, "廃止", "廃業")
    if i_name is None:
        return
    today = datetime.date.today()
    for r in rows[hi + 1:]:
        if len(r) <= i_name:
            continue
        g = lambda i: (r[i].strip() if i is not None and i < len(r) else "")
        name = g(i_name)
        if not SNACK.search(name) or NOT_BAR.search(name):
            continue
        typ = g(i_type)
        if typ and (TYPE_NG.search(typ) and "飲食店" not in typ):
            continue
        if g(i_stop):
            continue
        end = parse_date(g(i_end))
        if end and end < today:
            continue
        try:
            lat, lng = float(g(i_lat)), float(g(i_lng))
            if not (20 < lat < 46 and 122 < lng < 154):
                lat = lng = None
        except ValueError:
            lat = lng = None
        yield {"name": re.sub(r"\s+", " ", name), "addr": g(i_addr), "type": typ, "lat": lat, "lng": lng,
               "end": end.isoformat() if end else "", "org": src["org"], "title": src["title"],
               "license": src["license"], "page": src["page"]}


def full_addr(a, org):
    a = re.sub(r"\s+", "", a or "")
    if not a or PREF_RE.match(a):
        return a
    org = re.sub(r"(保健所|保健福祉事務所|衛生課).*$", "", org)
    if org and not a.startswith(org):
        return org + a
    return a


def geocode(a, cache):
    if a in cache:
        return cache[a]
    q = re.sub(r"(\d+)[ー－‐−-](\d+).*$", r"\1-\2", a)  # 建物名などを落とす
    try:
        r = json.loads(get("https://msearch.gsi.go.jp/address-search/AddressSearch?q=" + urllib.parse.quote(q), delay=1.0))
    except Exception:
        r = []
    v = None
    if r:
        lng, lat = r[0]["geometry"]["coordinates"]
        v = [round(lat, 6), round(lng, 6), r[0]["properties"].get("title", "")]
    cache[a] = v
    return v


def main():
    srcs = list(DIRECT) + list(ckan_packages())
    print("csv files", len(srcs), flush=True)
    got, done = {}, set()
    for src in srcs:
        if src["url"] in done:
            continue
        done.add(src["url"])
        try:
            text = decode(get(src["url"], delay=1.0, timeout=120, tries=2))
        except Exception as ex:
            print("NG", src["url"], ex, flush=True)
            continue
        n = 0
        for x in rows_from(src, text):
            x["addr"] = full_addr(x["addr"], x["org"])
            key = re.sub(r"\s", "", x["name"]) + "|" + re.sub(r"\s", "", x["addr"])
            if key not in got or (x["end"] > got[key]["end"]):
                got[key] = x
            n += 1
        if n:
            print(f"{n:4d} {src['org']} {src['title']}", flush=True)
    cache = load(GEO, {})
    out = []
    for key, x in got.items():
        if x["lat"] is None:
            v = geocode(x["addr"], cache)
            if not v:
                continue
            x["lat"], x["lng"] = v[0], v[1]
            x["geo"] = "gsi"
        x["id"] = "g" + hashlib.md5(key.encode()).hexdigest()[:10]
        out.append(x)
    out.sort(key=lambda x: (x["addr"], x["name"]))
    dump(GEO, cache)
    dump(OUT, out)
    print("snacks", len(out))


if __name__ == "__main__":
    main()
