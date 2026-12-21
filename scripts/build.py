"""スナックのデータから静的サイトを public/ に作る。

  python3 scripts/build.py            # 一般公開
  python3 scripts/build.py --private  # 検索エンジンに載せない試作

入力
- data/spots.json   OSMのスナック（Actionsで集める）
- data/addr.json    緯度経度→都道府県・市区町村（国土地理院）
- data/muni.json    市区町村の一覧（ホットペッパーの住所を切り分ける用）
- data/hotpepper.json  ホットペッパーのスナック（Cloudflareのビルドで毎回取る。無ければ使わない）
- data/opendata.json  自治体の食品営業許可オープンデータから拾ったスナック（collect_opendata.py）
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import re
import shutil
import sys
import urllib.parse
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from content_en import ARTICLES, CITIES, GLOSSARY, SHOW_CARD  # noqa: E402
from content_ja import GUIDE_JA  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "public"
DATA = ROOT / "data"
SITE_URL = "https://furatto-snack.pages.dev"
SITE_NAME = "ふらっとスナック"
SITE_EN = "SNACK OTAKU"
TAGLINE = "知らない街で、今夜の一軒を。全国スナック検索"
PUBLIC = "--private" not in sys.argv

PREFS = ["北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県",
         "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県", "静岡県", "愛知県", "三重県",
         "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県", "山口県", "徳島県",
         "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県", "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県"]
PREFS_EN = ["Hokkaido", "Aomori", "Iwate", "Miyagi", "Akita", "Yamagata", "Fukushima", "Ibaraki", "Tochigi", "Gunma", "Saitama",
            "Chiba", "Tokyo", "Kanagawa", "Niigata", "Toyama", "Ishikawa", "Fukui", "Yamanashi", "Nagano", "Gifu", "Shizuoka",
            "Aichi", "Mie", "Shiga", "Kyoto", "Osaka", "Hyogo", "Nara", "Wakayama", "Tottori", "Shimane", "Okayama", "Hiroshima",
            "Yamaguchi", "Tokushima", "Kagawa", "Ehime", "Kochi", "Fukuoka", "Saga", "Nagasaki", "Kumamoto", "Oita", "Miyazaki",
            "Kagoshima", "Okinawa"]
AREAS = [("北海道", "Hokkaido", [1]), ("東北", "Tohoku", [2, 3, 4, 5, 6, 7]), ("関東", "Kanto", [8, 9, 10, 11, 12, 13, 14]),
         ("甲信越・北陸", "Koshinetsu & Hokuriku", [19, 20, 15, 16, 17, 18]), ("東海", "Tokai", [22, 23, 21, 24]),
         ("近畿", "Kansai", [25, 26, 27, 28, 29, 30]), ("中国", "Chugoku", [31, 32, 33, 34, 35]),
         ("四国", "Shikoku", [36, 37, 38, 39]), ("九州・沖縄", "Kyushu & Okinawa", [40, 41, 42, 43, 44, 45, 46, 47])]

# 絞り込みの目印（ビット）。app.js と同じ並び
F_KARAOKE, F_EN, F_CARD, F_NOSMOKE, F_PHOTO, F_PRIVATE, F_FREEDRINK, F_LATE, F_SMOKE, F_HP, F_ENPAGE = (1 << i for i in range(11))


def e(x):
    return "" if x is None else html.escape(str(x))


def load(p, default):
    try:
        return json.load(open(p, encoding="utf-8"))
    except FileNotFoundError:
        return default


def walkdir(lat, lng):
    return f"https://www.google.com/maps/dir/?api=1&destination={lat},{lng}&travelmode=walking"


def gmap(name, lat, lng):
    return f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(name)}%20{lat}%2C{lng}"


def dist(a, b):
    dy = (a["lat"] - b["lat"]) * 111000
    dx = (a["lng"] - b["lng"]) * 111000 * math.cos(math.radians(a["lat"]))
    return math.hypot(dx, dy)


def gsearch(q, lat=None, lng=None):
    base = "https://www.google.com/maps/search/" + urllib.parse.quote(q)
    return base + (f"/@{lat},{lng},15z" if lat is not None else "")


GBTN = ('<a class="btn" style="flex:none;background:#fff7d1;border-color:#f1dd8a" target="_blank" rel="noopener" href="{u}">'
        '🔎 {t}</a>')


def walk_min(m):
    return max(1, round(m * 1.25 / 80))


DAYS = {"Mo": "月", "Tu": "火", "We": "水", "Th": "木", "Fr": "金", "Sa": "土", "Su": "日", "PH": "祝"}


def oh_ja(v):
    """OSMの opening_hours をざっくり日本語に。"""
    if not v:
        return ""
    s = v
    for k, d in DAYS.items():
        s = re.sub(rf"\b{k}\b", d, s)
    s = s.replace("off", "休み").replace("closed", "休み").replace(";", "／").replace(",", "・")
    return s


def oh_late(v):
    return bool(re.search(r"-(2[4-9]|0[1-5]):", v or ""))


# ---------- データを1つの形にそろえる ----------

def muni_index():
    m = load(DATA / "muni.json", [])
    by = defaultdict(list)
    for x in m:
        p, c = x.split("|")
        by[p].append(c)
    for p in by:
        by[p].sort(key=len, reverse=True)
    return by


def split_addr(addr, M):
    m = re.match(r"(北海道|東京都|京都府|大阪府|.{2,3}県)", addr or "")
    if not m:
        return "", ""
    p = m.group(1)
    rest = addr[len(p):]
    for c in M.get(p, []):
        if rest.startswith(c):
            return p, c
    m2 = re.match(r"(.+?郡.+?[町村]|.+?市.+?区|.+?[市区町村])", rest)
    return p, (m2.group(1) if m2 else "")


def price_max(label):
    nums = [int(x.replace(",", "")) for x in re.findall(r"\d[\d,]*", label or "")]
    return max(nums) if nums else 0


def from_osm(t, addr):
    a = addr.get(f'{t["lat"]:.5f},{t["lng"]:.5f}') or ["", "", ""]
    pref = a[0] or t.get("addr:province", "")
    city = a[1] or t.get("addr:city", "")
    town = a[2] if len(a) > 2 else ""
    s = {"id": t["id"], "src": "osm", "name": t["name"], "lat": t["lat"], "lng": t["lng"], "pref": pref, "city": city,
         "addr": t.get("addr:full") or (pref + city + town + (t.get("addr:block_number") or "") +
                                         ("-" + t["addr:housenumber"] if t.get("addr:housenumber") else "")),
         "name_en": t.get("name:en") or t.get("name:ja-Latn", ""), "kana": t.get("name:ja-Hira", "")}
    s["hours"] = oh_ja(t.get("opening_hours", ""))
    s["phone"] = t.get("phone") or t.get("contact:phone", "")
    s["web"] = t.get("website") or t.get("contact:website") or t.get("url", "")
    s["sns"] = t.get("contact:instagram") or t.get("contact:facebook") or t.get("contact:twitter") or ""
    s["floor"] = t.get("addr:floor") or t.get("level", "")
    k = t.get("karaoke")
    s["karaoke"] = True if k in ("yes", "only") else (False if k == "no" else None)
    sm = t.get("smoking", "")
    s["smoking"] = {"no": "禁煙", "yes": "喫煙できる", "separated": "分煙", "isolated": "分煙", "outside": "店の外で"}.get(sm, "")
    pay = []
    if t.get("payment:credit_cards") == "yes" or any(t.get(f"payment:{x}") == "yes" for x in ("visa", "jcb", "mastercard")):
        pay.append("カード")
    if t.get("payment:paypay") == "yes":
        pay.append("PayPay")
    if t.get("payment:cash") == "only":
        pay = ["現金のみ"]
    s["pay"] = "・".join(pay)
    s["english"] = t.get("language:en") == "yes" or t.get("english") == "yes"
    s["seats"] = t.get("capacity") or t.get("seats", "")
    s["charge"] = t.get("charge") or t.get("fee", "")
    s["late"] = oh_late(t.get("opening_hours"))
    s["desc"] = t.get("description", "")
    return s


def yes(v):
    return bool(v) and not str(v).startswith(("なし", "利用不可", "不可", "営業していない", "禁煙席なし")) and "なし" != v


def from_hp(h, M):
    p, c = split_addr(h["address"], M)
    s = {"id": "h" + h["id"], "src": "hp", "hp_id": h["id"], "name": h["name"], "kana": h.get("kana", ""), "lat": h["lat"],
         "lng": h["lng"], "pref": p or h.get("pref", ""), "city": c, "addr": h["address"], "hp_url": h.get("url", ""),
         "photo": h.get("photo", ""), "photo_s": h.get("photo_s", ""), "catch": h.get("catch", "") or h.get("genre_catch", ""),
         "genre": h.get("genre", ""), "station": h.get("station_name", ""), "access": h.get("mobile_access") or h.get("access", "")}
    s["hours"] = h.get("open", "")
    s["holiday"] = h.get("close", "")
    s["price"] = h.get("budget", "")
    s["price_avg"] = h.get("budget_avg", "")
    s["menu"] = h.get("budget_memo", "")
    s["memo"] = " ".join(x for x in (h.get("shop_detail_memo", ""), h.get("other_memo", "")) if x)
    s["karaoke"] = True if str(h.get("karaoke", "")).startswith("あり") else (False if h.get("karaoke") else None)
    s["english"] = str(h.get("english", "")).startswith("あり")
    s["pay"] = "カード" if str(h.get("card", "")).startswith("利用可") else ("現金のみ" if h.get("card") else "")
    s["smoking"] = h.get("non_smoking", "")
    s["private"] = str(h.get("private_room", "")).startswith("あり")
    s["freedrink"] = h.get("free_drink", "") if str(h.get("free_drink", "")).startswith("あり") else ""
    s["late"] = str(h.get("midnight", "")).startswith("営業している")
    s["charter"] = h.get("charter", "")
    s["show"] = h.get("show", "") if str(h.get("show", "")).startswith("あり") else ""
    s["seats"] = h.get("capacity", "")
    s["course"] = h.get("course", "") if str(h.get("course", "")).startswith("あり") else ""
    return s


def from_od(x, M):
    p, c = split_addr(x["addr"], M)
    if not p:  # 「佐世保市…」のように県が無い住所は、市区町村名から県を当てる
        hit = {(pp, cc) for pp, cs in M.items() for cc in cs if x["addr"].startswith(cc)}
        if not hit:
            m = re.match(r"(.+?市)(.+?区)?", x["addr"])
            if m:
                hit = {(pp, m.group(0)) for pp, cs in M.items() for cc in cs if cc.startswith(m.group(1))}
        if len({h[0] for h in hit}) == 1:
            p, c = sorted(hit, key=lambda h: -len(h[1]))[0]
    return {"id": x["id"], "src": "od", "name": x["name"], "lat": x["lat"], "lng": x["lng"], "pref": p, "city": c,
            "addr": x["addr"], "od_org": x.get("org", ""), "od_title": x.get("title", ""), "od_license": x.get("license", ""),
            "od_page": x.get("page", ""), "approx": x.get("geo") == "gsi"}


def norm(n):
    return re.sub(r"(スナック|ｽﾅｯｸ|snack|\s|　|・|＆|&|ー|-)", "", n or "", flags=re.I).lower()


def build_data():
    addr = load(DATA / "addr.json", {})
    M = muni_index()
    osm = [from_osm(t, addr) for t in load(DATA / "spots.json", [])]
    hp = [from_hp(h, M) for h in load(DATA / "hotpepper.json", []) if h.get("lat")]
    # 同じ店（近くて名前が似ている）はホットペッパー側に寄せて1つに
    grid = defaultdict(list)
    for s in osm:
        grid[(round(s["lat"], 2), round(s["lng"], 2))].append(s)
    used = set()
    for h in hp:
        best = None
        for dx in (-0.01, 0, 0.01):
            for dy in (-0.01, 0, 0.01):
                for o in grid.get((round(h["lat"] + dy, 2), round(h["lng"] + dx, 2)), []):
                    if o["id"] in used:
                        continue
                    d = dist(o, h)
                    nh, no = norm(h["name"]), norm(o["name"])
                    if d < 120 and nh and no and (nh in no or no in nh):
                        if not best or d < best[0]:
                            best = (d, o)
        if best:
            o = best[1]
            used.add(o["id"])
            for k, v in o.items():
                if k not in ("id", "src") and v not in ("", None, False) and h.get(k) in ("", None, False):
                    h[k] = v
            h["osm_id"] = o["id"]
    spots = hp + [o for o in osm if o["id"] not in used]
    # 自治体の営業許可データ：すでに載っている店（近くて名前が似ている）は足さない
    g2 = defaultdict(list)
    for s in spots:
        g2[(round(s["lat"], 2), round(s["lng"], 2))].append(s)
    for x in load(DATA / "opendata.json", []):
        o = from_od(x, M)
        nx = norm(o["name"])
        dup = False
        for dx in (-0.01, 0, 0.01):
            for dy in (-0.01, 0, 0.01):
                for t in g2.get((round(o["lat"] + dy, 2), round(o["lng"] + dx, 2)), []):
                    nt = norm(t["name"])
                    if nx and nt and (nx in nt or nt in nx) and dist(o, t) < (400 if o["approx"] else 150):
                        dup = True
        if not dup:
            spots.append(o)
            g2[(round(o["lat"], 2), round(o["lng"], 2))].append(o)
    for s in spots:
        s["price_max"] = price_max(s.get("price"))
        if s["pref"] not in PREFS:
            s["pref"] = ""
        f = 0
        f |= F_KARAOKE if s.get("karaoke") else 0
        f |= F_EN if s.get("english") else 0
        f |= F_CARD if "カード" in (s.get("pay") or "") else 0
        f |= F_NOSMOKE if re.search(r"^(全面禁煙|禁煙)$", s.get("smoking") or "") else 0
        f |= F_SMOKE if re.search(r"(喫煙|禁煙席なし|分煙|一部禁煙)", s.get("smoking") or "") else 0
        f |= F_PHOTO if s.get("photo") else 0
        f |= F_PRIVATE if s.get("private") else 0
        f |= F_FREEDRINK if s.get("freedrink") else 0
        f |= F_LATE if s.get("late") else 0
        f |= F_HP if s["src"] == "hp" else 0
        s["flags"] = f
    spots.sort(key=lambda s: (PREFS.index(s["pref"]) if s["pref"] else 99, s["city"], -bool(s.get("photo")), s.get("kana") or s["name"]))
    return spots


FAC = [("station", "🚉 駅", "🚉 Station", 1000), ("conv", "🏪 コンビニ", "🏪 Convenience store", 500),
       ("hotel", "🏨 ホテル・宿", "🏨 Hotel", 800), ("ramen", "🍜 シメのラーメン", "🍜 Late-night ramen", 600),
       ("atm", "🏧 ATM・銀行", "🏧 ATM / bank", 500), ("taxi", "🚕 タクシー乗り場", "🚕 Taxi stand", 800),
       ("karaoke", "🎤 カラオケボックス", "🎤 Karaoke box", 600), ("bath", "♨ 銭湯・温泉", "♨ Bathhouse", 1000),
       ("police", "👮 交番", "👮 Police box", 800)]
FAC_DEF = {"atm": ("ATM", "ATM"), "taxi": ("タクシー乗り場", "Taxi stand"), "police": ("交番", "Police box"), "conv": ("コンビニ", "Convenience store")}


def load_facilities():
    import gzip
    grid = defaultdict(list)
    for f in sorted((DATA / "raw" / "osm").glob("f-*.json.gz")):
        for k, nm, en, la, lo in json.load(gzip.open(f, "rt", encoding="utf-8")):
            if k == "ramen" and re.search(r"(うどん|饂飩|そば|蕎麦|丸亀|製麺|はなまる|udon|soba)", nm or "", re.I):
                continue
            grid[(int(la * 100), int(lo * 100))].append((k, nm, en, la, lo))
    return grid


def nearby_fac(s, grid):
    gy, gx = int(s["lat"] * 100), int(s["lng"] * 100)
    by = defaultdict(list)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            for k, nm, en, la, lo in grid.get((gy + dy, gx + dx), []):
                d = dist(s, {"lat": la, "lng": lo})
                by[k].append((d, nm, en, la, lo))
    out = {}
    for k, _j, _e, r in FAC:
        seen, l = set(), []
        for x in sorted(by.get(k, [])):
            if x[0] > r:
                break
            key = x[1] or f"{x[3]:.4f}"
            if key in seen:
                continue
            seen.add(key)
            l.append(x)
            if len(l) == 3:
                break
        if l:
            out[k] = l
    return out


def fac_html(nf, en=False):
    if not nf:
        return ('<p class="muted">No data for this area yet.</p>' if en else '<p class="muted">この辺りの施設の情報はまだありません。</p>')
    parts = []
    for k, j, e_, _r in FAC:
        if k not in nf:
            continue
        lis = ""
        for d, nm, en_n, la, lo in nf[k]:
            label = (en and en_n) or nm or FAC_DEF.get(k, ("", ""))[1 if en else 0]
            mins = f"{walk_min(d)} min" if en else f"徒歩{walk_min(d)}分"
            lis += f'<li><a target="_blank" rel="noopener" href="{walkdir(la, lo)}">{e(label)}</a><span>{mins}</span></li>'
        parts.append(f'<div class="near-cat"><b>{e_ if en else j}</b><ul>{lis}</ul></div>')
    return "".join(parts)


def mood(s, en=False):
    """ふんいきの目印。データにあるものだけ。"""
    out = []
    J = not en
    if s.get("karaoke"):
        out.append("🎤 カラオケあり" if J else "🎤 Karaoke")
    elif s.get("karaoke") is False:
        out.append("🎙 カラオケなし（しゃべり中心）" if J else "🎙 No karaoke (talk bar)")
    if s.get("english"):
        out.append("🌏 英語OK" if J else "🌏 English OK")
    if s.get("late"):
        out.append("🌙 深夜も営業" if J else "🌙 Open late")
    seats = str(s.get("seats") or "")
    if seats.isdigit():
        n = int(seats)
        if n <= 12:
            out.append(f"🪑 こぢんまり（{n}席）" if J else f"🪑 Tiny ({n} seats)")
        elif n >= 30:
            out.append(f"🛋 広め（{n}席）" if J else f"🛋 Spacious ({n} seats)")
    if s.get("private"):
        out.append("🚪 個室あり" if J else "🚪 Private room")
    if s.get("freedrink"):
        out.append("🍺 飲み放題あり" if J else "🍺 All-you-can-drink")
    if s.get("show"):
        out.append("🎶 ショー・ライブあり" if J else "🎶 Live show")
    if "カード" in (s.get("pay") or ""):
        out.append("💳 カード可" if J else "💳 Cards OK")
    if "現金のみ" in (s.get("pay") or ""):
        out.append("💴 現金のみ" if J else "💴 Cash only")
    sm = s.get("smoking") or ""
    if re.search(r"^(全面禁煙|禁煙)$", sm):
        out.append("🚭 禁煙" if J else "🚭 Non-smoking")
    elif re.search(r"(喫煙|禁煙席なし)", sm):
        out.append("🚬 たばこOK" if J else "🚬 Smoking OK")
    if s.get("charter") and str(s["charter"]).startswith("貸切可"):
        out.append("🎉 貸切できる" if J else "🎉 Private hire")
    return out


# ---------- HTML の部品 ----------

CSS = """
:root{--bg:#fffaf3;--card:#fff;--ink:#2b2233;--ink2:#6b6070;--line:#eadfd3;--pink:#e2457a;--violet:#6a4cc2;--neon:#ff3d7f;
--gold:#f3b33d;--teal:#11a39b;--night:#1d1530;--night2:#2c2147}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.75 "Hiragino Sans","Noto Sans JP",system-ui,sans-serif}
a{color:var(--violet)}img{max-width:100%}
header.top{background:var(--night);color:#fff;padding:10px 16px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;position:sticky;top:0;z-index:1000}
header.top .logo{color:#fff;text-decoration:none;font-weight:800;font-size:19px;letter-spacing:.04em}
header.top .logo span{color:var(--neon);text-shadow:0 0 8px #ff3d7f88}
header.top nav{margin-left:auto;display:flex;gap:14px;font-size:14px}header.top nav a{color:#e9defc;text-decoration:none}
.wrap{max-width:980px;margin:0 auto;padding:0 16px}
.hero{background:radial-gradient(120% 140% at 20% 0%,#3b2a66 0%,var(--night) 60%);color:#fff;padding:34px 0 30px}
.hero h1{font-size:clamp(24px,6vw,40px);line-height:1.35;margin:0 0 8px}
.hero h1 em{font-style:normal;color:var(--neon);text-shadow:0 0 12px #ff3d7fa0}
.hero p{color:#ddd3f0;margin:0 0 18px}
.bigbtn{display:inline-flex;align-items:center;gap:8px;background:var(--neon);color:#fff;font-weight:800;font-size:18px;padding:14px 22px;border-radius:999px;text-decoration:none;border:0;cursor:pointer;box-shadow:0 6px 20px #ff3d7f55}
.bigbtn.sub{background:#fff;color:var(--night);box-shadow:none}
.search{display:flex;gap:6px;margin-top:14px;max-width:560px}.search input{flex:1;font-size:16px;padding:12px 14px;border-radius:12px;border:0}
.search button{font-size:16px;padding:0 16px;border-radius:12px;border:0;background:var(--gold);font-weight:700;color:var(--night)}
h2{font-size:21px;margin:30px 0 10px;border-left:6px solid var(--neon);padding-left:10px;line-height:1.4}
.muted{color:var(--ink2);font-size:14px}
.areas{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:10px}
.area{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 14px}
.area b{display:block;font-size:14px;color:var(--ink2);margin-bottom:4px}
.area a{display:inline-block;margin:2px 8px 2px 0;text-decoration:none;font-weight:600}
.area a small{color:var(--ink2);font-weight:400}
.feat{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:10px}
.feat div{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 14px;font-size:14px}
.feat div b{display:block;font-size:16px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:12px;margin:12px 0}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden;display:flex;flex-direction:row}
.card .ph{flex:0 0 104px;min-height:104px;align-self:stretch;background:linear-gradient(135deg,#3b2a66,#7a3a7a);display:flex;align-items:center;justify-content:center;font-size:34px;color:#fff;overflow:hidden;text-decoration:none}
.card .ph img{width:100%;height:100%;object-fit:cover}
.card .bd{min-width:0;padding:8px 12px 10px;flex:1;display:flex;flex-direction:column;gap:4px}
.card h3{margin:0;font-size:16px;line-height:1.4}.card h3 a{color:var(--ink);text-decoration:none}
.card .meta{font-size:13px;color:var(--ink2)}.card .dist{font-weight:800;color:var(--pink)}
.chips{display:flex;flex-wrap:wrap;gap:4px;margin:4px 0}
.chip{font-size:12px;background:#f5eefc;color:#4b3592;border-radius:999px;padding:2px 9px;white-space:nowrap}
.chip.p{background:#fff1d6;color:#7a4b00}
.btns{display:flex;gap:6px;margin-top:auto;padding-top:6px}
.btn{flex:1;text-align:center;font-size:14px;font-weight:700;padding:8px 6px;border-radius:10px;text-decoration:none;border:1px solid var(--line);color:var(--ink);background:#fff}
.btn.walk{background:var(--teal);border-color:var(--teal);color:#fff}
.filters{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:10px 12px;margin:12px 0;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.filters select,.filters input[type=search]{font-size:15px;padding:6px 8px;border-radius:8px;border:1px solid var(--line);background:#fff}
.filters label{font-size:14px;white-space:nowrap}
.filters .grp{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
#map{height:340px;border-radius:14px;margin:12px 0;border:1px solid var(--line)}
.notice{background:#fff7d1;border:1px solid #f1dd8a;color:#5c4b00;font-size:13px;border-radius:10px;padding:8px 12px;margin:12px 0}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:8px;margin:14px 0}
.tile{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 10px}
.tile .k{font-size:12px;color:var(--ink2)}.tile .v{font-weight:700;line-height:1.5;word-break:break-word}
.tile .v small{font-weight:400;font-size:12px;color:var(--ink2);display:block}
.shop-ph{border-radius:16px;overflow:hidden;margin:14px 0 4px}.shop-ph img{display:block;width:100%;max-height:420px;object-fit:cover}
figcaption{font-size:12px;color:var(--ink2)}
.actions{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:8px;margin:14px 0}
.actions .btn{padding:12px 8px;font-size:15px}
.near-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:8px}
.near-cat{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:8px 12px}
.near-cat b{font-size:14px}.near-cat ul{margin:4px 0 0;padding-left:0;list-style:none;font-size:14px}
.near-cat li{display:flex;justify-content:space-between;gap:8px;border-top:1px dashed var(--line);padding:3px 0}
.near-cat li a{text-decoration:none}
.citylist a{display:inline-block;margin:3px 10px 3px 0;text-decoration:none;font-weight:600}.citylist small{color:var(--ink2);font-weight:400}
.crumb{font-size:13px;margin:14px 0 0;color:var(--ink2)}.crumb a{color:var(--ink2)}
article.guide{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:6px 20px 16px;margin:16px 0}
article.guide h2{margin-top:22px}
footer{margin-top:40px;background:var(--night);color:#cfc5e6;font-size:13px;padding:22px 0 30px}footer a{color:#fff}
.en-band{background:linear-gradient(90deg,#ff3d7f,#6a4cc2);color:#fff;border-radius:16px;padding:16px 18px;margin:24px 0;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.en-band a{color:#fff;font-weight:800}
.more{display:block;margin:10px auto;font-size:15px;padding:10px 20px;border-radius:999px;border:1px solid var(--line);background:#fff;cursor:pointer}
.status{font-size:14px;color:var(--ink2);margin:6px 0}
.leaflet-container{font:inherit}
body.en .hero{background:radial-gradient(120% 140% at 80% 0%,#6a1d4f 0%,#1d1530 60%)}
.otaku{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:12px}
.otaku a{display:block;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px 16px;text-decoration:none;color:var(--ink)}
.otaku a b{display:block;font-size:17px;color:var(--night)}.otaku a span{font-size:14px;color:var(--ink2)}
.otaku a i{font-style:normal;font-size:28px}
dl.gloss dt{font-weight:800;margin-top:12px}dl.gloss dt span{font-weight:400;color:var(--ink2);margin-left:6px}dl.gloss dd{margin:2px 0 0 0}
"""


def page(path, title, body, desc="", lang="ja", canonical=True, extra_head="", noindex=False):
    en = lang == "en"
    url = SITE_URL + path
    robots = '<meta name="robots" content="noindex">' if (not PUBLIC or noindex) else ""
    nav = ('<a href="/en/near/">Near me</a><a href="/en/#cities">Cities</a><a href="/en/guide/">Guide</a><a href="/">日本語</a>'
           if en else '<a href="/near/">近くで探す</a><a href="/guide/">はじめての人へ</a><a href="/en/">English</a>')
    logo = (f'<a class="logo" href="/en/"><span>SNACK</span> OTAKU</a>' if en else f'<a class="logo" href="/">ふらっと<span>スナック</span></a>')
    foot = ("""<footer><div class="wrap">
<p>Data: © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a> (ODbL) /
<a href="http://webservice.recruit.co.jp/" target="_blank" rel="noopener">Powered by HotPepper Web Service</a> / municipal open data (food business licences) / Map tiles: GSI Japan.</p>
<p>Information may be old or wrong. Please check with the bar before you go. We take no responsibility for any trouble.</p>
<p>Run by <a href="https://www.mirai-agency.com/" target="_blank" rel="noopener">Mirai Agency Inc.</a> · <a href="/about/">About</a></p></div></footer>"""
            if en else """<footer><div class="wrap">
<p>データ：© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>（ODbL）／
<a href="http://webservice.recruit.co.jp/" target="_blank" rel="noopener">Powered by ホットペッパー Webサービス</a>／自治体の食品営業許可オープンデータ（出典は各店のページ）／地図：国土地理院</p>
<p>掲載の情報は古かったり違っていることがあります。行く前にお店へ確かめてください。掲載情報によるトラブルの責任は負えません。</p>
<p>運営：<a href="https://www.mirai-agency.com/" target="_blank" rel="noopener">未来エージェンシー株式会社</a>　<a href="/about/">このサイトについて</a></p></div></footer>""")
    alt = ""
    return f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title>
<meta name="description" content="{e(desc or TAGLINE)}">{robots}{alt}
{'<link rel="canonical" href="' + e(url) + '">' if canonical else ''}
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc or TAGLINE)}">
<meta property="og:type" content="website"><meta property="og:url" content="{e(url)}"><meta name="theme-color" content="#1d1530">
<link rel="icon" href="/favicon.svg" type="image/svg+xml"><style>{CSS}</style>{extra_head}</head>
<body class="{'en' if en else 'ja'}"><header class="top">{logo}<nav>{nav}</nav></header>
{body}
{foot}</body></html>"""


def write(path, text):
    p = OUT / path.lstrip("/")
    if path.endswith("/"):
        p = p / "index.html"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def surl(s):
    return f"/s/{s['id']}/"


def aurl(pref, city=None):
    n = PREFS.index(pref) + 1
    if not city:
        return f"/area/{n}/"
    return f"/area/{n}/" + hashlib.md5(city.encode("utf-8")).hexdigest()[:8] + "/"


def card(s, en=False):
    link = f"/en/s/{s['id']}/" if en and s["flags"] & F_ENPAGE else surl(s)
    ph = (f'<img src="{e(s["photo_s"] or s["photo"])}" alt="" loading="lazy">' if s.get("photo") else "🍸")
    chips = "".join(f'<span class="chip">{e(c)}</span>' for c in mood(s, en)[:4])
    if s.get("price"):
        chips = f'<span class="chip p">💰 {e(s["price"])}</span>' + chips
    where = e(s["city"] or s["pref"])
    if en:
        where = e(PREFS_EN[PREFS.index(s["pref"])] if s["pref"] in PREFS else "") + (" · " + where if where else "")
    det = "Details (JP)" if en else "くわしく"
    wk = "🚶 Walk there" if en else "🚶 歩いて行く"
    return f"""<div class="card"><a class="ph" href="{link}">{ph}</a><div class="bd">
<h3><a href="{link}">{e(s["name"])}</a></h3>{f'<div class="meta">{e(s["name_en"])}</div>' if en and s.get("name_en") else ''}
<div class="meta">{where}{(" ・ " + e(s["station"])) if s.get("station") else ""}</div>
<div class="chips">{chips}</div>
<div class="btns"><a class="btn" href="{link}">{"Details" if link.startswith("/en/") else det}</a><a class="btn walk" href="{walkdir(s['lat'], s['lng'])}" target="_blank" rel="noopener">{wk}</a></div>
</div></div>"""


NOTICE = ('<div class="notice">⚠ 情報は古かったり違っていることがあります。営業日・料金はお店に確かめてから。'
          'はじめての店では、入る前に「いくらですか？」と聞いて大丈夫です。</div>')
NOTICE_EN = ('<div class="notice">⚠ Info may be outdated or wrong. Prices and hours change. '
             'At the door, it is fine to ask “Ikura desu ka?” (How much is it?) before you sit down.</div>')


def leaflet_head():
    return '<link rel="stylesheet" href="/static/leaflet/leaflet.css"><script src="/static/leaflet/leaflet.js" defer></script>'


# ---------- 店のページ ----------

def shop_page(s, near, nf=None):
    tiles = []

    def tile(k, v, sub=""):
        if v:
            tiles.append(f'<div class="tile"><div class="k">{k}</div><div class="v">{v}{f"<small>{sub}</small>" if sub else ""}</div></div>')
    tile("💰 ねだんの目安", e(s.get("price")) or "未登録", "ホットペッパー掲載の予算" if s.get("price") else "入る前に聞くのが安心")
    tile("🕗 営業時間", e(s.get("hours")) or "未登録")
    tile("📅 定休日", e(s.get("holiday")))
    k = s.get("karaoke")
    tile("🎤 カラオケ", "あり" if k else ("なし" if k is False else "未登録"),
         "機種（DAM・JOYSOUNDなど）は店で確認" if k else "")
    tile("💳 支払い", e(s.get("pay")))
    tile("🚬 たばこ", e(s.get("smoking")))
    tile("🪑 席数", e(f'{s["seats"]}席' if str(s.get("seats") or "").isdigit() else s.get("seats")))
    tile("🏢 階", e(s.get("floor")))
    tile("🚉 最寄り・行き方", e(s.get("station")), e(s.get("access")))
    tile("📍 住所", e(s.get("addr")))
    tile("💵 チャージ", e(s.get("charge")))
    chips = "".join(f'<span class="chip">{e(c)}</span>' for c in mood(s))
    menu = []
    if s.get("menu"):
        menu.append(f"<p>💴 料金のメモ：{e(s['menu'])}</p>")
    if s.get("freedrink"):
        menu.append(f"<p>🍺 飲み放題：{e(s['freedrink'])}</p>")
    if s.get("course"):
        menu.append(f"<p>🍽 コース：{e(s['course'])}</p>")
    if s.get("memo"):
        menu.append(f"<p>📝 {e(s['memo'])}</p>")
    if s.get("desc"):
        menu.append(f"<p>📝 {e(s['desc'])}</p>")
    menu_html = ("<h2>メニュー・料金</h2>" + "".join(menu) + '<p class="muted">掲載元の情報です。今の値段はお店で確かめてください。</p>') if menu else (
        '<h2>メニュー・料金</h2><p class="muted">まだ登録がありません。スナックはセット料金（1時間いくら）＋ボトルやカラオケ代、という店が多いです。'
        '<a href="/guide/">はじめての人へ</a>に相場の目安をまとめました。</p>')
    acts = [f'<a class="btn walk" href="{walkdir(s["lat"], s["lng"])}" target="_blank" rel="noopener">🚶 歩いて道案内</a>',
            f'<a class="btn" href="{gmap(s["name"], s["lat"], s["lng"])}" target="_blank" rel="noopener">🗺 Googleマップ</a>']
    if s.get("phone"):
        acts.append(f'<a class="btn" href="tel:{e(re.sub(r"[^0-9+]", "", s["phone"]))}">📞 電話する</a>')
    if s.get("hp_url"):
        acts.append(f'<a class="btn" href="{e(s["hp_url"])}" target="_blank" rel="noopener">🔥 ホットペッパーで見る</a>')
    if s.get("web"):
        acts.append(f'<a class="btn" href="{e(s["web"])}" target="_blank" rel="noopener">🌐 お店のサイト</a>')
    if s.get("sns"):
        acts.append(f'<a class="btn" href="{e(s["sns"] if s["sns"].startswith("http") else "https://" + s["sns"])}" target="_blank" rel="noopener">📱 SNS</a>')
    photo = (f'<figure class="shop-ph"><img src="{e(s["photo"])}" alt="{e(s["name"])}"><figcaption>画像提供：ホットペッパー グルメ</figcaption></figure>'
             if s.get("photo") else "")
    nb = "".join(f'<li><a href="{surl(o)}">{e(o["name"])}</a><span>徒歩{walk_min(d)}分</span></li>' for d, o in near)
    crumb = f'<div class="crumb"><a href="/">トップ</a> › '
    if s["pref"]:
        crumb += f'<a href="{aurl(s["pref"])}">{e(s["pref"])}</a> › '
        if s["city"]:
            crumb += f'<a href="{aurl(s["pref"], s["city"])}">{e(s["city"])}</a> › '
    crumb += f'{e(s["name"])}</div>'
    src = "ホットペッパー グルメ" if s["src"] == "hp" else "OpenStreetMap"
    if s.get("osm_id") and s["src"] == "hp":
        src += "・OpenStreetMap"
    od_note = ""
    if s["src"] == "od":
        lic = f"（{e(s['od_license'])}）" if s.get("od_license") else ""
        src = f'{e(s["od_org"])}「<a href="{e(s["od_page"])}" target="_blank" rel="noopener">{e(s["od_title"])}</a>」{lic}を加工して作成'
        od_note = ('<p class="notice">'
                   '📋 自治体が公開している食品営業許可の一覧から載せた店です。わかるのは店名と住所まで。'
                   '今も営業しているかは、行く前にGoogleマップなどで確かめてください。'
                   + ('位置は住所から出したおおよその場所です。' if s.get("approx") else '') + '</p>')
    body = f"""<div class="wrap">{crumb}{photo}
<h1 style="margin:10px 0 2px;font-size:26px;line-height:1.4">{e(s["name"])}</h1>
<div class="muted">{e(s["pref"])}{e(s["city"])}{(" ・ " + e(s["genre"])) if s.get("genre") else ""}</div>
{f'<p>{e(s["catch"])}</p>' if s.get("catch") else ''}
<div class="chips">{chips}</div>
<p class="status" id="here">📍 <button class="btn" style="flex:none;padding:4px 10px" onclick="here()">ここから何分？</button></p>
<div class="actions">{''.join(acts)}</div>
{od_note}{NOTICE}
<div class="tiles">{''.join(tiles)}</div>
{menu_html}
<h2>地図</h2><div id="map"></div>
<h2>近くの施設・店</h2><p class="muted">駅・コンビニ・ホテル・シメのラーメン・ATMなど。名前を押すと徒歩ルートが開きます（OpenStreetMapより）。</p>
<div id="near" class="near-list">{fac_html(nf)}</div>
<h2>近くのスナック</h2>{f'<div class="near-cat"><ul>{nb}</ul></div>' if nb else ''}
<p>{GBTN.format(u=gsearch("スナック", s["lat"], s["lng"]), t="この辺りのスナックをGoogleマップでも見る")}</p>
<p class="muted" style="margin-top:20px">情報のもと：{src}。間違いや閉店に気づいたら<a href="/about/#fix">こちら</a>から教えてください。</p>
</div>
<script>window.SHOP={{lat:{s["lat"]},lng:{s["lng"]},name:{json.dumps(s["name"], ensure_ascii=False)}}};window.LANG="ja";</script>
<script src="/static/shop.js" defer></script>"""
    title = f'{s["name"]}（{s["city"] or s["pref"]}のスナック）｜{SITE_NAME}'
    desc = f'{s["pref"]}{s["city"]}のスナック「{s["name"]}」。' + "・".join(x for x in [
        ("予算" + s["price"]) if s.get("price") else "", ("カラオケあり" if s.get("karaoke") else ""),
        ("営業 " + s["hours"][:30]) if s.get("hours") else ""] if x) + "。歩いての道案内、近くのコンビニ・駅・ホテルも。"
    return page(surl(s), title, body, desc, extra_head=leaflet_head())


# ---------- 一覧ページ ----------

def list_body(items, en=False, limit=400):
    shown = items[:limit]
    more = "" if len(items) <= limit else f'<p class="muted">ほか {len(items) - limit} 軒。<a href="/near/">地図と絞り込み</a>で探せます。</p>'
    return f'<div class="cards">{"".join(card(s, en) for s in shown)}</div>{more}'


def pref_page(pref, items, cities):
    n = PREFS.index(pref) + 1
    cl = "".join(f'<a href="{aurl(pref, c)}">{e(c)} <small>{len(v)}</small></a>' for c, v in cities)
    top = sorted(items, key=lambda s: (-bool(s.get("photo")), -len(mood(s))))[:24]
    body = f"""<div class="wrap"><div class="crumb"><a href="/">トップ</a> › {e(pref)}</div>
<h1 style="font-size:26px;margin:10px 0">{e(pref)}のスナック <small class="muted">{len(items)}軒</small></h1>
<p><a class="bigbtn" href="/near/?pref={n}">🗺 地図で{e(pref)}をさがす</a></p>
<p>{GBTN.format(u=gsearch("スナック " + pref), t=f"{pref}のスナックをGoogleマップでも見る")}</p>
<h2>市区町村からさがす</h2><div class="citylist">{cl}</div>
<h2>{e(pref)}のスナック（写真・情報の多い順）</h2>{list_body(top)}
{NOTICE}</div>"""
    return page(aurl(pref), f"{pref}のスナック {len(items)}軒｜{SITE_NAME}", body,
                f"{pref}のスナック{len(items)}軒。市区町村から、今いる場所から。ねだん・カラオケ・営業時間・歩いての道案内。")


def city_page(pref, city, items):
    n = PREFS.index(pref) + 1
    body = f"""<div class="wrap"><div class="crumb"><a href="/">トップ</a> › <a href="{aurl(pref)}">{e(pref)}</a> › {e(city)}</div>
<h1 style="font-size:26px;margin:10px 0">{e(city)}のスナック <small class="muted">{len(items)}軒</small></h1>
<p><a class="bigbtn" href="/near/?pref={n}&q={urllib.parse.quote(city)}">🗺 地図で見る・絞り込む</a></p>
<p>{GBTN.format(u=gsearch("スナック " + pref + city), t=f"{city}のスナックをGoogleマップでも見る")}</p>
<p class="muted">このサイトに載っていない店も、Googleマップならたいてい出てきます。</p>
{NOTICE}{list_body(items)}</div>"""
    return page(aurl(pref, city), f"{city}（{pref}）のスナック {len(items)}軒｜{SITE_NAME}", body,
                f"{pref}{city}のスナック{len(items)}軒。ねだん・カラオケ・営業時間・写真・歩いての道案内・近くのコンビニやホテル。")


# ---------- 探すページ（現在地・絞り込み・地図） ----------

def app_page(en=False):
    if en:
        body = """<div class="wrap"><h1 style="font-size:24px;margin:14px 0 4px">Find a snack bar near you</h1>
<p class="muted">Allow location to sort by walking distance. Or pick a prefecture.</p>
<p><button class="bigbtn" id="locate">📍 Use my location</button></p>
<div class="filters"><div class="grp"><input type="search" id="q" placeholder="Name / city / station" style="width:200px">
<select id="pref"><option value="">All Japan</option>PREFOPTS</select>
<select id="radius"><option value="500">within 500 m</option><option value="1000" selected>within 1 km</option><option value="3000">within 3 km</option><option value="0">any distance</option></select>
<select id="price"><option value="0">Any price</option><option value="3000">≤ ¥3,000</option><option value="5000">≤ ¥5,000</option><option value="7000">≤ ¥7,000</option></select></div>
<div class="grp"><label><input type="checkbox" data-f="1"> Karaoke</label><label><input type="checkbox" data-f="2"> English OK</label>
<label><input type="checkbox" data-f="4"> Cards</label><label><input type="checkbox" data-f="8"> Non-smoking</label>
<label><input type="checkbox" data-f="16"> With photo</label><label><input type="checkbox" data-f="128"> Open late</label></div></div>
<div id="map"></div><p class="status" id="status"></p>
<p><a id="gmore" hidden class="btn" style="background:#fff7d1;border-color:#f1dd8a" target="_blank" rel="noopener" href="#">🔎 See every snack bar around here on Google Maps</a></p>
<div class="cards" id="list"></div><button class="more" id="more" hidden>Show more</button>
NOTICE</div>""".replace("NOTICE", NOTICE_EN)
        opts = "".join(f'<option value="{i + 1}">{p}</option>' for i, p in enumerate(PREFS_EN))
    else:
        body = """<div class="wrap"><h1 style="font-size:24px;margin:14px 0 4px">近くのスナックをさがす</h1>
<p class="muted">現在地を使うと、歩いて近い順に並びます。都道府県や駅・店名からも探せます。</p>
<p><button class="bigbtn" id="locate">📍 現在地から探す</button></p>
<div class="filters"><div class="grp"><input type="search" id="q" placeholder="店名・市区町村・駅" style="width:200px">
<select id="pref"><option value="">全国</option>PREFOPTS</select>
<select id="radius"><option value="500">500m以内</option><option value="1000" selected>1km以内</option><option value="3000">3km以内</option><option value="0">距離を問わない</option></select>
<select id="price"><option value="0">ねだん：指定なし</option><option value="3000">〜3,000円</option><option value="5000">〜5,000円</option><option value="7000">〜7,000円</option></select></div>
<div class="grp"><label><input type="checkbox" data-f="1"> カラオケあり</label><label><input type="checkbox" data-f="2"> 英語OK</label>
<label><input type="checkbox" data-f="4"> カード可</label><label><input type="checkbox" data-f="8"> 禁煙</label><label><input type="checkbox" data-f="256"> たばこOK</label>
<label><input type="checkbox" data-f="16"> 写真あり</label><label><input type="checkbox" data-f="128"> 深夜も営業</label><label><input type="checkbox" data-f="64"> 飲み放題</label></div></div>
<div id="map"></div><p class="status" id="status"></p>
<p><a id="gmore" hidden class="btn" style="background:#fff7d1;border-color:#f1dd8a" target="_blank" rel="noopener" href="#">🔎 このあたりのスナックをGoogleマップでも見る（載っていない店も出ます）</a></p>
<div class="cards" id="list"></div><button class="more" id="more" hidden>もっと見る</button>
NOTICE</div>""".replace("NOTICE", NOTICE)
        opts = "".join(f'<option value="{i + 1}">{p}</option>' for i, p in enumerate(PREFS))
    body = body.replace("PREFOPTS", opts)
    body += f'<script>window.LANG="{"en" if en else "ja"}";window.PREFS={json.dumps(PREFS_EN if en else PREFS, ensure_ascii=False)};</script><script src="/static/app.js" defer></script>'
    if en:
        return page("/en/near/", f"Find a snack bar near you | {SITE_EN}", body, "Japanese snack bars near you, sorted by walking distance. Karaoke, English-friendly, price filters.", lang="en", extra_head=leaflet_head())
    return page("/near/", f"近くのスナックをさがす（現在地・地図）｜{SITE_NAME}", body,
                "今いる場所から、歩いて近いスナックを。ねだん・カラオケ・英語OK・禁煙などで絞り込み。", extra_head=leaflet_head())


# ---------- トップ ----------

def top_page(spots, by_pref):
    areas = []
    for name, _en, nums in AREAS:
        links = "".join(f'<a href="{aurl(PREFS[n - 1])}">{PREFS[n - 1]} <small>{len(by_pref.get(PREFS[n - 1], []))}</small></a>'
                        for n in nums if by_pref.get(PREFS[n - 1]))
        if links:
            areas.append(f'<div class="area"><b>{name}</b>{links}</div>')
    pics = [s for s in spots if s.get("photo")][:6] or spots[:6]
    body = f"""<section class="hero"><div class="wrap">
<h1>知らない街の夜、<br><em>ふらっと</em>一軒。</h1>
<p>出張先、旅先、乗り換えの街。全国 {len(spots):,} 軒のスナックから、今いる場所の近くを歩いて行ける順に。</p>
<a class="bigbtn" href="/near/">📍 いま近くのスナックを探す</a>
<form class="search" action="/near/"><input type="search" name="q" placeholder="駅名・街の名前・店名（例：国分町、中洲）"><button>探す</button></form>
</div></section>
<div class="wrap">
<h2>エリアからさがす</h2><div class="areas">{''.join(areas)}</div>
<h2>このサイトでできること</h2><div class="feat">
<div><b>📍 現在地から</b>歩いて近い順。何分で着くかも出ます。</div>
<div><b>🚶 歩いて道案内</b>ボタンひとつでGoogleマップの徒歩ルートへ。</div>
<div><b>💰 ねだんで絞る</b>3千円まで、5千円まで。予算の載っている店だけ。</div>
<div><b>🎤 カラオケ・ふんいき</b>カラオケの有無、席数、たばこ、カード、深夜営業。</div>
<div><b>📷 写真・メニュー</b>写真と料金メモがある店はそのまま見られます。</div>
<div><b>🏪 近くの施設</b>駅、コンビニ、ホテル、シメのラーメン、ATM、タクシー乗り場。</div>
</div>
<h2>写真で見る</h2>{list_body(pics)}
<div class="en-band">🌏 <div><b>For visitors from abroad:</b> Snack bars are Japan's tiniest, warmest bars. Read the otaku guide — <a href="/en/">SNACK OTAKU (English)</a></div></div>
<h2>はじめてのスナック</h2><p>入り方、料金のしくみ、カラオケの作法。<a href="/guide/">はじめての人へ</a>にまとめました。</p>
{NOTICE}</div>"""
    return page("/", f"{SITE_NAME}｜全国スナック検索（現在地・ねだん・カラオケ・歩いて道案内）", body,
                f"全国{len(spots):,}軒のスナックを、今いる場所から歩いて近い順に。ねだん・カラオケ・写真・メニュー・近くのコンビニやホテルまで。")


def guide_page():
    body = f'<div class="wrap"><div class="crumb"><a href="/">トップ</a> › はじめての人へ</div><article class="guide">{GUIDE_JA}</article>{NOTICE}</div>'
    return page("/guide/", f"はじめてのスナック：入り方・料金のしくみ・カラオケの作法｜{SITE_NAME}", body,
                "初めての街でスナックに入るときの入り方、セット料金・ボトル・カラオケ代のしくみ、常連さんとの付き合い方。")


def about_page():
    body = f"""<div class="wrap"><article class="guide">
<h1 style="font-size:24px">このサイトについて</h1>
<p>ふらっとスナックは、全国のスナックを「今いる場所から歩いて行ける順」に探すためのサイトです。運営は<a href="https://www.mirai-agency.com/" target="_blank" rel="noopener">未来エージェンシー株式会社</a>。</p>
<h2>データのもと</h2>
<p>店の位置と名前は <a href="https://www.openstreetmap.org/" target="_blank" rel="noopener">OpenStreetMap</a>（© OpenStreetMap contributors、ODbL）と、
<a href="http://webservice.recruit.co.jp/" target="_blank" rel="noopener">ホットペッパー Webサービス</a>から。写真・予算・カラオケの有無などはホットペッパー掲載店だけに付いています（画像提供：ホットペッパー グルメ）。
このほか、都道府県・市が公開している「食品等営業許可・届出一覧」（オープンデータ）から、店名に「スナック」とある飲食店を足しています。出典の自治体とデータ名は各店のページに書いています。
近くの施設はOpenStreetMapのデータです。地図は国土地理院の地図です。</p>
<h2 id="fix">間違い・閉店・掲載の取り下げ</h2>
<p>閉店や間違い、お店の方で掲載をやめたい場合は、<a href="https://www.mirai-agency.com/" target="_blank" rel="noopener">未来エージェンシーのサイト</a>のお問い合わせからご連絡ください。OpenStreetMapの情報は、誰でも<a href="https://www.openstreetmap.org/" target="_blank" rel="noopener">OpenStreetMap</a>で直せます。直した内容は毎月1回このサイトに反映します。</p>
<h2>ご注意</h2><p>営業時間・料金・カラオケの有無は変わります。行く前にお店に確かめてください。掲載情報によるトラブルの責任は負いかねます。お酒は20歳になってから。飲んだら運転しないでください。</p>
</article></div>"""
    return page("/about/", f"このサイトについて｜{SITE_NAME}", body)


# ---------- 英語（海外向け・オタク解説） ----------

def en_top(spots, by_pref):
    arts = "".join(f'<a href="/en/guide/{a["slug"]}/"><i>{a["icon"]}</i><b>{e(a["title"])}</b><span>{e(a["lead"])}</span></a>' for a in ARTICLES)
    areas = []
    for _ja, en, nums in AREAS:
        links = "".join(f'<a href="/en/area/{n}/">{PREFS_EN[n - 1]} <small>{len(by_pref.get(PREFS[n - 1], []))}</small></a>'
                        for n in nums if by_pref.get(PREFS[n - 1]))
        if links:
            areas.append(f'<div class="area"><b>{en}</b>{links}</div>')
    en_ok = [s for s in spots if s.get("english")][:6]
    cities = "".join(f'<a href="/en/city/{c["slug"]}/"><i>{c["icon"]}</i><b>{e(c["name"])} <small class="muted">{len(c["items"])} bars</small></b><span>{e(c["lead"])}</span></a>' for c in CITIES)
    body = f"""<section class="hero"><div class="wrap">
<h1>The tiny bars where Japan<br><em>sings</em> after dark.</h1>
<p>A <i>sunakku</i> (snack bar) is a room for ten people, one host called “Mama”, a karaoke machine and a bottle with your name on it.
Japan has something like 100,000 of them. This is the deep-dive guide — and a map of {len(spots):,} of them.</p>
<a class="bigbtn" href="/en/near/">📍 Find one near me</a> <a class="bigbtn sub" href="/en/guide/what-is-a-snack/">What is a snack bar?</a>
</div></section><div class="wrap">
<h2 id="cities">Snack bars in the cities you are visiting</h2><div class="otaku">{cities}</div>
<h2>The Otaku Guide</h2><div class="otaku">{arts}<a href="/en/glossary/"><i>📖</i><b>Snack Bar Glossary</b><span>Mama, chii-mama, bottle keep, ohako, ichigen-san… every word you will hear inside.</span></a></div>
{('<h2>English-friendly snack bars</h2>' + list_body(en_ok, en=True)) if en_ok else ''}
<h2>Browse by prefecture</h2><div class="areas">{''.join(areas)}</div>
{NOTICE_EN}</div>"""
    return page("/en/", f"{SITE_EN} — The Otaku Guide to Japan's Snack Bars (+ map)", body,
                "Everything about Japanese snack bars (sunakku): Mama-san, set charge, bottle keep, karaoke etiquette, how to walk in — and a map of thousands of them.", lang="en")


def en_article(a):
    nav = "".join(f'<a href="/en/guide/{x["slug"]}/">{x["icon"]} {e(x["title"])}</a>' for x in ARTICLES if x is not a)
    body = f"""<div class="wrap"><div class="crumb"><a href="/en/">SNACK OTAKU</a> › <a href="/en/guide/">Guide</a> › {e(a["title"])}</div>
<article class="guide"><h1 style="font-size:26px;line-height:1.35">{a["icon"]} {e(a["title"])}</h1><p class="muted">{e(a["lead"])}</p>{a["html"]}</article>
<p><a class="bigbtn" href="/en/near/">📍 Find a snack bar near me</a></p>
<h2>Keep reading</h2><div class="otaku" style="grid-template-columns:repeat(auto-fill,minmax(220px,1fr))">{nav.replace('<a ', '<a style="padding:10px 14px" ')}</div></div>"""
    return page(f'/en/guide/{a["slug"]}/', f'{a["title"]} | {SITE_EN}', body, a["lead"], lang="en")


def en_guide_index():
    arts = "".join(f'<a href="/en/guide/{a["slug"]}/"><i>{a["icon"]}</i><b>{e(a["title"])}</b><span>{e(a["lead"])}</span></a>' for a in ARTICLES)
    body = f'<div class="wrap"><h1 style="font-size:26px;margin:16px 0">The Otaku Guide to Snack Bars</h1><div class="otaku">{arts}<a href="/en/glossary/"><i>📖</i><b>Glossary</b><span>Words you will hear inside.</span></a></div></div>'
    return page("/en/guide/", f"Guide | {SITE_EN}", body, "Deep-dive articles about Japanese snack bar culture.", lang="en")


def en_glossary():
    dl = "".join(f'<dt>{e(w)} <span>{e(j)}</span></dt><dd>{d}</dd>' for w, j, d in GLOSSARY)
    body = f'<div class="wrap"><div class="crumb"><a href="/en/">SNACK OTAKU</a> › Glossary</div><article class="guide"><h1 style="font-size:26px">Snack Bar Glossary</h1><p class="muted">The words you will hear between the door and the last song.</p><dl class="gloss">{dl}</dl></article></div>'
    return page("/en/glossary/", f"Snack Bar Glossary (Mama, bottle keep, ohako…) | {SITE_EN}", body,
                "Japanese snack bar vocabulary explained: mama, chii-mama, set, bottle keep, otoshi, ohako, ichigen-san and more.", lang="en")


def show_card():
    rows = "".join(f'<tr><td style="padding:8px;border-bottom:1px solid #eee;font-size:18px;font-weight:700">{e(j)}</td>'
                   f'<td style="padding:8px;border-bottom:1px solid #eee;font-size:13px;color:#6b6070">{e(x)}</td></tr>' for j, x in SHOW_CARD)
    return ('<h2>Show this to the Mama</h2><p class="muted">Point at a line. The Japanese is written politely for you.</p>'
            f'<table style="width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--line);border-radius:12px">{rows}</table>')


def en_shop_page(s, near, nf=None):
    tiles = []

    def tile(k, v, sub=""):
        if v:
            tiles.append(f'<div class="tile"><div class="k">{k}</div><div class="v">{v}{f"<small>{sub}</small>" if sub else ""}</div></div>')
    pe = PREFS_EN[PREFS.index(s["pref"])] if s["pref"] in PREFS else ""
    tile("💰 Budget", e(s.get("price", "").replace("～", " – ").replace("円", " yen")) or "Not listed", "from HotPepper" if s.get("price") else "Ask at the door: “Ikura desu ka?”")
    tile("🕗 Hours", e(s.get("hours")) or "Not listed", "in Japanese" if re.search(r"[ぁ-んァ-ン一-龥]", s.get("hours") or "") else "")
    tile("📅 Closed", e(s.get("holiday")), "in Japanese" if s.get("holiday") else "")
    k = s.get("karaoke")
    tile("🎤 Karaoke", "Yes" if k else ("No" if k is False else "Not listed"))
    tile("🌏 English", "Yes" if s.get("english") else "")
    pay = s.get("pay") or ""
    tile("💳 Payment", "Cards OK" if "カード" in pay else ("Cash only" if "現金のみ" in pay else ""))
    sm = s.get("smoking") or ""
    tile("🚬 Smoking", "Non-smoking" if re.search(r"^(全面禁煙|禁煙)$", sm) else ("Smoking allowed" if sm else ""))
    tile("🪑 Seats", e(s["seats"]) if str(s.get("seats") or "").isdigit() else "")
    tile("🚉 Station", e(s.get("station")))
    tile("📍 Address (JP)", e(s.get("addr")))
    chips = "".join(f'<span class="chip">{e(c)}</span>' for c in mood(s, en=True))
    acts = [f'<a class="btn walk" href="{walkdir(s["lat"], s["lng"])}" target="_blank" rel="noopener">🚶 Walk there</a>',
            f'<a class="btn" href="{gmap(s["name"], s["lat"], s["lng"])}" target="_blank" rel="noopener">🗺 Google Maps</a>']
    if s.get("phone"):
        acts.append(f'<a class="btn" href="tel:{e(re.sub(r"[^0-9+]", "", s["phone"]))}">📞 Call</a>')
    if s.get("hp_url"):
        acts.append(f'<a class="btn" href="{e(s["hp_url"])}" target="_blank" rel="noopener">🔥 HotPepper (JP)</a>')
    if s.get("web"):
        acts.append(f'<a class="btn" href="{e(s["web"])}" target="_blank" rel="noopener">🌐 Website</a>')
    photo = (f'<figure class="shop-ph"><img src="{e(s["photo"])}" alt="{e(s["name"])}"><figcaption>Photo: HotPepper Gourmet</figcaption></figure>'
             if s.get("photo") else "")
    memo = " ".join(x for x in (s.get("menu"), s.get("freedrink"), s.get("memo")) if x)
    nb = "".join(f'<li><a href="{"/en/s/" + o["id"] + "/" if o["flags"] & F_ENPAGE else surl(o)}">{e(o["name"])}</a><span>{walk_min(d)} min</span></li>' for d, o in near)
    body = f"""<div class="wrap"><div class="crumb"><a href="/en/">SNACK OTAKU</a> › <a href="/en/area/{PREFS.index(s["pref"]) + 1 if s["pref"] else ''}/">{pe}</a> › {e(s["name"])}</div>{photo}
<h1 style="margin:10px 0 2px;font-size:26px;line-height:1.4">{e(s["name"])}</h1>
{f'<div class="muted">{e(s["name_en"])}</div>' if s.get("name_en") else ''}
<div class="muted">{e(s["city"])}, {pe} · the sign will be in Japanese: <b>{e(s["name"])}</b></div>
<div class="chips">{chips}</div>
<p class="status" id="here">📍 <button class="btn" style="flex:none;padding:4px 10px" onclick="here()">How far from me?</button></p>
<div class="actions">{''.join(acts)}</div>{NOTICE_EN}
<div class="tiles">{''.join(tiles)}</div>
{f'<h2>Price notes (Japanese)</h2><p lang="ja">{e(memo)}</p><p class="muted">Copied from the listing. Prices change — ask at the door.</p>' if memo else ''}
{show_card()}
<h2>Map</h2><div id="map"></div>
<h2>Nearby</h2><p class="muted">Station, convenience store, hotel, late-night ramen, ATM, taxi stand. Tap a name for walking directions (from OpenStreetMap).</p>
<div id="near" class="near-list">{fac_html(nf, en=True)}</div>
<h2>More snack bars nearby</h2>{f'<div class="near-cat"><ul>{nb}</ul></div>' if nb else ''}
<p>{GBTN.format(u=gsearch("スナック", s["lat"], s["lng"]), t="See every snack bar around here on Google Maps")}</p>
{'<p class="muted">Listed from a municipal food-business licence list (' + e(s.get("od_org","")) + '). We only know the name and address; check Google Maps to see if it is still open.</p>' if s["src"] == "od" else ''}
<p class="muted" style="margin-top:20px"><a href="{surl(s)}">日本語ページ</a> · New to snack bars? Read <a href="/en/guide/walking-in/">Walking in as a first-timer</a>.</p></div>
<script>window.SHOP={{lat:{s["lat"]},lng:{s["lng"]},name:{json.dumps(s["name"], ensure_ascii=False)}}};window.LANG="en";</script>
<script src="/static/shop.js" defer></script>"""
    return page(f"/en/s/{s['id']}/", f'{s["name"]} — snack bar in {s["city"] or pe}, {pe} | {SITE_EN}', body,
                f'Snack bar {s["name"]} in {pe}, Japan. Karaoke, budget, hours, walking directions, nearby station and hotels.', lang="en",
                extra_head=leaflet_head())


def en_city_page(c):
    items = c["items"]
    lat, lng = c["center"]
    dl = "".join(f'<a class="btn" style="flex:none" href="/en/near/?c={la},{lo}&r=600">📍 {e(n)}</a>' for n, la, lo in c["districts"])
    body = f"""<section class="hero"><div class="wrap"><h1>{c["icon"]} Snack bars in <em>{e(c["name"])}</em></h1><p>{e(c["lead"])}</p>
<a class="bigbtn" href="/en/near/?c={lat},{lng}&r={c["radius"]}">🗺 Map of {len(items)} bars</a></div></section>
<div class="wrap"><p>{GBTN.format(u=gsearch("スナック", lat, lng), t="See every snack bar here on Google Maps")}</p><h2>Jump to a district</h2><div style="display:flex;flex-wrap:wrap;gap:6px">{dl}</div>
<article class="guide">{c["html"]}</article>
<h2>Snack bars in {e(c["name"])}</h2><p class="muted">English-friendly and bars with photos first. Names are shown in Japanese, as on the signboard.</p>
{list_body(items, en=True, limit=200)}
{show_card()}{NOTICE_EN}</div>"""
    return page(f'/en/city/{c["slug"]}/', f'Snack bars in {c["name"]}, Japan — local guide & map | {SITE_EN}', body,
                f'Where to find a Japanese snack bar in {c["name"]}: districts, manners, prices, and a map of {len(items)} bars with walking directions.', lang="en")


def en_pref(n, items):
    pe = PREFS_EN[n - 1]
    top = sorted(items, key=lambda s: (-bool(s.get("english")), -bool(s.get("photo")), -len(mood(s))))[:120]
    body = f"""<div class="wrap"><div class="crumb"><a href="/en/">SNACK OTAKU</a> › {pe}</div>
<h1 style="font-size:26px;margin:10px 0">Snack bars in {pe} <small class="muted">{len(items)}</small></h1>
<p><a class="bigbtn" href="/en/near/?pref={n}">🗺 Map & filters</a></p>{NOTICE_EN}
<p class="muted">Bar names are in Japanese — that is how they appear on the signboard, so it helps to match them on the street.</p>
{list_body(top, en=True)}</div>"""
    return page(f"/en/area/{n}/", f"Snack bars in {pe}, Japan ({len(items)}) | {SITE_EN}", body,
                f"{len(items)} snack bars in {pe}, Japan. Karaoke, price, English-friendly, walking directions.", lang="en")


# ---------- 全体 ----------

def main():
    spots = build_data()
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    shutil.copytree(ROOT / "site" / "static", OUT / "static")
    for f in (ROOT / "site" / "root").glob("*"):
        shutil.copy(f, OUT / f.name)

    by_pref = defaultdict(list)
    for s in spots:
        if s["pref"]:
            by_pref[s["pref"]].append(s)
    # 近くのスナック（同じ0.01度マスとまわり）
    grid = defaultdict(list)
    for s in spots:
        grid[(int(s["lat"] * 100), int(s["lng"] * 100))].append(s)
    for c in CITIES:
        c["items"] = sorted((x for x in spots if dist(x, {"lat": c["center"][0], "lng": c["center"][1]}) <= c["radius"]),
                            key=lambda x: (-bool(x.get("english")), -bool(x.get("photo")), -len(mood(x))))
        for x in c["items"]:
            x["flags"] |= F_ENPAGE
    for x in spots:
        if x.get("english"):
            x["flags"] |= F_ENPAGE
    fgrid = load_facilities()
    urls = ["/", "/near/", "/guide/", "/about/", "/en/", "/en/near/", "/en/guide/", "/en/glossary/"]
    for s in spots:
        gy, gx = int(s["lat"] * 100), int(s["lng"] * 100)
        cand = [(dist(s, o), o) for dy in (-1, 0, 1) for dx in (-1, 0, 1) for o in grid.get((gy + dy, gx + dx), []) if o is not s]
        near = sorted((c for c in cand if c[0] < 1000), key=lambda c: c[0])[:8]
        nf = nearby_fac(s, fgrid)
        write(surl(s), shop_page(s, near, nf))
        urls.append(surl(s))
        if s["flags"] & F_ENPAGE:
            write(f"/en/s/{s['id']}/", en_shop_page(s, near, nf))
            urls.append(f"/en/s/{s['id']}/")
    for pref, items in by_pref.items():
        bc = defaultdict(list)
        for s in items:
            bc[s["city"] or "その他"].append(s)
        cities = sorted(bc.items(), key=lambda kv: -len(kv[1]))
        write(aurl(pref), pref_page(pref, items, cities))
        urls.append(aurl(pref))
        for c, v in cities:
            write(aurl(pref, c), city_page(pref, c, v))
            urls.append(aurl(pref, c))
        n = PREFS.index(pref) + 1
        write(f"/en/area/{n}/", en_pref(n, items))
        urls.append(f"/en/area/{n}/")
    write("/", top_page(spots, by_pref))
    write("/near/", app_page())
    write("/en/near/", app_page(en=True))
    write("/guide/", guide_page())
    write("/about/", about_page())
    write("/en/", en_top(spots, by_pref))
    write("/en/guide/", en_guide_index())
    write("/en/glossary/", en_glossary())
    for c in CITIES:
        write(f'/en/city/{c["slug"]}/', en_city_page(c))
        urls.append(f'/en/city/{c["slug"]}/')
    for a in ARTICLES:
        write(f'/en/guide/{a["slug"]}/', en_article(a))
        urls.append(f'/en/guide/{a["slug"]}/')
    write("/404.html", page("/404.html", f"ページが見つかりません｜{SITE_NAME}",
                            '<div class="wrap"><h1>ページが見つかりません</h1><p>閉店などで消えたお店かもしれません。<a href="/near/">近くのスナックを探す</a></p></div>', noindex=True))

    # 探すページ用のデータ（軽く）
    rows = []
    for s in spots:
        rows.append([s["id"], s["name"], round(s["lat"], 5), round(s["lng"], 5), PREFS.index(s["pref"]) + 1 if s["pref"] else 0,
                     s["city"], s["price_max"], s["flags"], s.get("photo_s") or "", s.get("station") or "", s.get("price") or "",
                     s.get("name_en") or ""])
    (OUT / "data").mkdir(exist_ok=True)
    (OUT / "data" / "s.json").write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    if PUBLIC:
        sm = "".join(f"<url><loc>{e(SITE_URL + u)}</loc></url>" for u in urls)
        (OUT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{sm}</urlset>', encoding="utf-8")
        (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n", encoding="utf-8")
    else:
        (OUT / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    c = defaultdict(int)
    for s in spots:
        c[s["src"]] += 1
    print(f"spots {len(spots)} (hotpepper {c['hp']}, osm {c['osm']}, opendata {c['od']}), pages {len(urls)}")


if __name__ == "__main__":
    main()
