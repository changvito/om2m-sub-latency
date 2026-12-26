"""產生假的量測資料，用來在還沒有真實數據時測試 analyze.py。

    py -3.10 measurement/analysis/make_fake_data.py
    py -3.10 measurement/analysis/analyze.py --group fake
測完記得刪掉 results/raw/*fake*.csv，免得混進真實數據。
"""
import csv
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import RAW_DIR  # noqa: E402

rng = np.random.default_rng(0)
RAW_DIR.mkdir(parents=True, exist_ok=True)
for subs in (0, 10, 50, 100, 500):
    for run in (1, 2, 3):
        t = time.time()
        base = 5 + subs * 0.08  # 假設延遲隨訂閱數線性成長
        lat = rng.lognormal(np.log(base), 0.35, 1000)
        with open(RAW_DIR / f"write_fake_subs{subs}_run{run}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["seq", "target", "t_send", "latency_ms", "status"])
            for i, l in enumerate(lat):
                w.writerow([i, "fake", f"{t:.6f}", f"{l:.3f}", 201])
                t += l / 1000
print(f"假資料寫到 {RAW_DIR}")
