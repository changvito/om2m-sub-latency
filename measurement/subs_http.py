"""直接用 HTTP 管理 B 環境的量測訂閱，規則與 B 的 system/scripts/subscriptions.py 相同：
名稱 sub_XXXX、標籤 om2m-perf、nct=1、nu = 接收端網址 + /sub_XXXX；分層時每台 MN 拿連續的一段編號，
前面幾台多分 1 個。只動有 om2m-perf 標籤的訂閱，不碰 PERF_WRITER / ACP。

和 subscriptions.py 的差別：從量測端直接連 MN（不必進 VM 執行），身分用 .env 的 ADMIN_ORIGINATOR。

    py -3.10 measurement/subs_http.py --mns 1 --subs 100           # 100 個全在第 1 台
    py -3.10 measurement/subs_http.py --mns 4 --subs 500 --layered # 500 個分給 4 台（125×4）
    py -3.10 measurement/subs_http.py --subs 0                     # 清掉 MN_URLS 所有台的量測訂閱
"""
import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import data_url, env, mn_urls, sub_name  # noqa: E402

LABEL = "om2m-perf"
TIMEOUT = 60  # 大量訂閱的量測剛結束時，MN 還在消化通知，回應會很慢


def admin_headers(ty=None):
    h = {"X-M2M-Origin": env("ADMIN_ORIGINATOR"), "Accept": "application/json"}
    if ty:
        h["Content-Type"] = f"application/json;ty={ty}"
    return h


def call(method, url, **kw):
    """遇到逾時或連線錯誤就等一下重試（MN 忙的時候）。"""
    for attempt in range(1, 6):
        try:
            return requests.request(method, url, timeout=TIMEOUT, **kw)
        except requests.RequestException as e:
            if attempt == 5:
                raise
            print(f"    {method} 失敗（{type(e).__name__}），{10 * attempt} 秒後重試", flush=True)
            time.sleep(10 * attempt)


def existing(mn):
    """回傳這台 DATA 底下有 om2m-perf 標籤的訂閱名稱。"""
    r = call("GET", data_url(mn) + f"?fu=1&ty=23&lbl={LABEL}", headers=admin_headers())
    r.raise_for_status()
    return {p.rsplit("/", 1)[-1] for p in r.json().get("m2m:uril", [])}


def clear(mn):
    names = existing(mn)
    for name in sorted(names):
        r = call("DELETE", f"{data_url(mn)}/{name}", headers=admin_headers())
        if r.status_code not in (200, 204, 404):
            raise RuntimeError(f"{mn} 刪除 {name}：HTTP {r.status_code}")
    return len(names)


def create(mn, names, nu):
    for name in names:
        body = {"m2m:sub": {"rn": name, "lbl": [LABEL], "nct": 1, "nu": [f"{nu}/{name}"]}}
        r = call("POST", data_url(mn), headers=admin_headers(23), json=body)
        if r.status_code not in (200, 201):
            msg = r.text[:200]
            hint = "（接收端有先開嗎？）" if "verification" in r.text.lower() else ""
            raise RuntimeError(f"{mn} 建立 {name}：HTTP {r.status_code} {msg}{hint}")


def plan(total, mns, layered):
    """回傳 {第幾台: [訂閱名稱...]}"""
    if not layered:
        return {1: [sub_name(i) for i in range(1, total + 1)]}
    share, rem = divmod(total, mns)
    out, start = {}, 1
    for i in range(1, mns + 1):
        size = share + int(i <= rem)
        out[i] = [sub_name(n) for n in range(start, start + size)]
        start += size
    return out


def set_subs(total, mns=1, layered=False, nu=None):
    urls = mn_urls()
    with ThreadPoolExecutor(len(urls)) as ex:  # 先清掉所有台
        list(ex.map(clear, urls))
    if total:
        nu = (nu or env("RECEIVER_NU")).rstrip("/")
        p = plan(total, mns, layered)
        with ThreadPoolExecutor(len(p)) as ex:
            list(ex.map(lambda kv: create(urls[kv[0] - 1], kv[1], nu), p.items()))
        for i, names in p.items():  # 核對數量
            got = existing(urls[i - 1])
            if got != set(names):
                raise RuntimeError(f"mn{i}：應有 {len(names)} 個，實際 {len(got)} 個")
        return {i: len(v) for i, v in p.items()}
    return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subs", type=int, required=True, help="訂閱總數（0 = 全部清掉）")
    ap.add_argument("--mns", type=int, default=1, help="用前幾台 MN（MN_URLS 的順序）")
    ap.add_argument("--layered", action="store_true", help="把總數平均分給這幾台")
    args = ap.parse_args()
    if args.mns > len(mn_urls()):
        ap.error(f"MN_URLS 只有 {len(mn_urls())} 台")
    print(set_subs(args.subs, args.mns, args.layered) or "已清除")


if __name__ == "__main__":
    main()
