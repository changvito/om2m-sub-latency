"""A 量測端共用：讀 .env、路徑、oneM2M 請求工具。"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RAW_DIR = REPO / "results" / "raw"
FIG_DIR = REPO / "results" / "figures"


def _make_now():
    """高精度的牆上時間（epoch 秒）。Windows 的 time.time() 精度約 15ms，
    不夠量通知延遲，改用 GetSystemTimePreciseAsFileTime（微秒等級）。"""
    if os.name != "nt":
        import time
        return time.time
    import ctypes
    ft = ctypes.c_ulonglong()
    get = ctypes.windll.kernel32.GetSystemTimePreciseAsFileTime

    def now():
        get(ctypes.byref(ft))
        return ft.value / 1e7 - 11644473600  # FILETIME(1601 起，100ns) → Unix epoch

    return now


now = _make_now()


def load_env(path=REPO / ".env"):
    """讀 repo 根目錄的 .env（KEY=VALUE），不覆蓋已存在的環境變數。"""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def env(key, default=None):
    load_env()
    val = os.environ.get(key, default)
    if val is None:
        raise SystemExit(f"缺少設定 {key}：請在 .env 填入（範本見 .env.example）")
    return val


def mn_urls():
    """MN_URLS 可用逗號分隔多台。每台可以只寫主機（套用預設 CSE 路徑），
    也可以寫完整 CSE 路徑，例如 B 環境的
    http://127.0.0.1:8291/~/perf-mn1/perf-name1,http://127.0.0.1:8292/~/perf-mn2/perf-name2"""
    return [u.strip().rstrip("/") for u in env("MN_URLS").split(",") if u.strip()]


def headers(ty=None):
    h = {
        "X-M2M-Origin": env("ORIGINATOR", "admin:admin"),
        "Accept": "application/json",
    }
    if ty is not None:
        h["Content-Type"] = f"application/json;ty={ty}"
    return h


# 資源路徑：依 README「介面約定」
CSE_PATH = "/~/mn-cse/mn-name"  # 預設路徑：Lab 的 MN，以及 B 的 Nginx 分派器對外的路徑
AE_NAME = "PERF_WRITER"
CNT_NAME = "DATA"


def cse_url(mn):
    """網址已含 CSE 路徑（有 /~/）就照用，否則接上預設路徑。"""
    return mn if "/~/" in mn else f"{mn}{CSE_PATH}"


def data_url(mn):
    return f"{cse_url(mn)}/{AE_NAME}/{CNT_NAME}"


def mn_index(addr):
    """從網址或 X-Upstream（例如 172.18.0.2:8291）認出是 B 環境的第幾台 MN；認不出回傳 None。"""
    import re
    m = re.search(r":829(\d)\b", addr or "")
    return int(m[1]) if m else None


def sub_name(i):
    return f"sub_{i:04d}"
