"""A 自己測試用：在單台 MN 上建最小資源（AE、DATA、N 個訂閱）。

正式實驗的資源樹、ACP、enc 由 B 的 system/scripts 負責，這支只是讓 A
在 B 的環境完成前，能先用 Lab 的 MN 測自己的程式。名稱照 README 介面約定。

用法：
    py -3.10 measurement/dev_setup.py --subs 10      # 建 AE、DATA、sub_0001..sub_0010
    py -3.10 measurement/dev_setup.py --clean        # 刪掉 PERF_WRITER（連同底下全部）
"""
import argparse
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import AE_NAME, CNT_NAME, CSE_PATH, data_url, env, headers, mn_urls, sub_name  # noqa: E402


def post(url, ty, body):
    r = requests.post(url, json=body, headers=headers(ty=ty), timeout=10)
    ok = "OK" if r.status_code in (201, 409) else "失敗"
    print(f"  {ok} {r.status_code} {url} {'(已存在)' if r.status_code == 409 else ''}")
    if r.status_code not in (201, 409):
        print("   ", r.text[:300])
        if "verification" in r.text:
            print("    → OM2M 連不到接收端：receiver.py 有先開嗎？RECEIVER_NU 填對了嗎？")
    return r


def setup(mn, n_subs, nu):
    cse = f"{mn}{CSE_PATH}"
    post(cse, 2, {"m2m:ae": {"rn": AE_NAME, "api": "perf.writer", "rr": False}})
    post(f"{cse}/{AE_NAME}", 3, {"m2m:cnt": {"rn": CNT_NAME, "mni": 100}})
    for i in range(1, n_subs + 1):
        # nu 後面接訂閱名稱，接收端從網址路徑就知道是哪個訂閱送來的
        post(data_url(mn), 23, {"m2m:sub": {"rn": sub_name(i), "nu": [nu.rstrip("/") + "/" + sub_name(i)], "nct": 1}})


def clean(mn):
    r = requests.delete(f"{mn}{CSE_PATH}/{AE_NAME}", headers=headers(), timeout=10)
    print(f"  {r.status_code} 刪除 {mn}{CSE_PATH}/{AE_NAME}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--subs", type=int, default=0, help="要建的訂閱數")
    ap.add_argument("--clean", action="store_true")
    args = ap.parse_args()
    for mn in mn_urls():
        print(mn)
        if args.clean:
            clean(mn)
        else:
            setup(mn, args.subs, env("RECEIVER_NU"))


if __name__ == "__main__":
    main()
