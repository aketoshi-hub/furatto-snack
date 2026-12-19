"""外部サイトへの取得（GitHub Actions 上で動かす）。"""
from __future__ import annotations
import json, time, urllib.request, urllib.parse, urllib.error

UA = "furatto-snack-collector/0.1"
_last: dict[str, float] = {}


def get(url: str, delay: float = 3.0, timeout: int = 90, tries: int = 4, data: bytes | None = None, ua: str = UA) -> bytes:
    host = urllib.parse.urlparse(url).netloc
    for i in range(tries):
        wait = _last.get(host, 0) + delay - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[host] = time.time()
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as ex:
            if ex.code == 404:
                raise
            if i == tries - 1:
                raise
            time.sleep(10 * (i + 1) + (60 if ex.code in (429, 503, 504) else 0))
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(10 * (i + 1))
    raise RuntimeError("unreachable")


def load(path, default):
    try:
        return json.load(open(path, encoding="utf-8"))
    except FileNotFoundError:
        return default


def dump(path, obj):
    import os
    os.makedirs(os.path.dirname(str(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
