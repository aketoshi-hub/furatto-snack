# ふらっとスナック（全国スナック検索）＋ SNACK OTAKU（英語）

- 公開: https://furatto-snack.pages.dev
- ビルド: `python3 scripts/hotpepper.py; python3 scripts/build.py` → `public/`（Cloudflare Pages、環境変数 HOTPEPPER_KEY）
- データ: OSM（.github/workflows/osm.yml が Geofabrik から集めて data/spots.json、住所は国土地理院）＋ホットペッパー（ビルドのたびに取得、コミットしない）
- 近くの施設は店ページを開いたときにブラウザから Overpass API で読む
- © OpenStreetMap contributors（ODbL）／Powered by ホットペッパー Webサービス
