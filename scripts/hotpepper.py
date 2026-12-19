"""ホットペッパーグルメ Webサービス（リクルート公式API）から、スナックを取る。

Cloudflare Pages のビルドで毎回動かす（環境変数 HOTPEPPER_KEY）。規約で情報は24時間以内に更新する決まりなので
保存（コミット）はせず、ビルドのたびに取り直す。キーがないときは何もしない。
出力: data/hotpepper.json（.gitignore）
"""
from __future__ import annotations
import json, os, re, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "hotpepper.json"
API = "https://webservice.recruit.co.jp/hotpepper"
SNACK = re.compile(r"(スナック|ｽﾅｯｸ|snack)", re.I)
FIELDS = ("karaoke", "english", "card", "non_smoking", "private_room", "free_drink", "free_food", "charter", "midnight",
          "show", "band", "tv", "wifi", "parking", "capacity", "child", "pet", "course", "lunch", "barrierfree",
          "other_memo", "shop_detail_memo", "budget_memo", "catch", "access", "mobile_access", "station_name", "open", "close")


def call(path, **q):
    q["key"] = os.environ["HOTPEPPER_KEY"]
    q["format"] = "json"
    url = f"{API}/{path}/v1/?" + urllib.parse.urlencode(q)
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "furatto-snack/0.1"}), timeout=30) as r:
                return json.load(r)["results"]
        except Exception:
            if i == 3:
                raise
            time.sleep(2 * (i + 1))


def main():
    if not os.environ.get("HOTPEPPER_KEY"):
        print("HOTPEPPER_KEY なし。スキップ")
        OUT.unlink(missing_ok=True)
        return
    areas = [a["code"] for a in call("large_area").get("large_area", [])]
    shops = {}
    for code in areas:
        start = 1
        while True:
            r = call("gourmet", keyword="スナック", large_area=code, count=100, start=start)
            got = r.get("shop", [])
            for s in got:
                genre = s.get("genre") or {}
                hay = " ".join([s.get("name", ""), s.get("name_kana", ""), genre.get("catch", ""), s.get("catch", "")])
                if not SNACK.search(hay):
                    continue  # 説明文の「スナック感覚で」などだけで当たった店は外す
                if re.search(r"スナック(菓子|感覚)", hay) and not SNACK.search(s.get("name", "")):
                    continue
                d = {"id": s["id"], "name": s.get("name", ""), "kana": s.get("name_kana", ""), "address": s.get("address", ""),
                     "lat": float(s.get("lat") or 0), "lng": float(s.get("lng") or 0), "genre": genre.get("name", ""),
                     "genre_catch": genre.get("catch", ""), "url": (s.get("urls") or {}).get("pc", ""),
                     "budget": (s.get("budget") or {}).get("name", ""), "budget_avg": (s.get("budget") or {}).get("average", ""),
                     "pref": (s.get("large_service_area") or {}).get("name", ""), "area": (s.get("middle_area") or {}).get("name", ""),
                     "small_area": (s.get("small_area") or {}).get("name", ""),
                     "photo": ((s.get("photo") or {}).get("pc") or {}).get("l", ""),
                     "photo_s": ((s.get("photo") or {}).get("pc") or {}).get("m", "")}
                for k in FIELDS:
                    if s.get(k):
                        d[k] = s[k]
                shops[s["id"]] = d
            avail = int(r.get("results_available") or 0)
            start += 100
            if start > avail or not got:
                break
    OUT.parent.mkdir(parents=True, exist_ok=True)
    json.dump(list(shops.values()), open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print("hotpepper", len(shops))


if __name__ == "__main__":
    main()
