"""畫執行緒池上限 50 vs 100 的比較圖（資料來自 B 的實驗，見 docs/B-system.md「執行緒池上限實驗」）。

原始 CSV 不進 git，這裡直接用 B 文件表格中的彙總數字。

用法：
    py -3.10 measurement/analysis/plot_pool.py
輸出：
    results/figures/pool_compare.png
"""
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

plt.rcParams["font.sans-serif"] = ["Microsoft JhengHei", "Noto Sans CJK TC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import FIG_DIR  # noqa: E402

SUBS = [50, 100, 125]
# 每個條件 3 輪 × 100 筆 = 300 筆寫入
SUCCESS = {50: [299, 137, 51], 100: [300, 299, 242]}
# 通知收齊：收到 / 應收（300 × 訂閱數）
NOTIFY = {50: [14861, 24070, 23157], 100: [15000, 29982, 36520]}
P95 = {50: [56.3, 73.4, 82.3], 100: [60.5, 76.3, 80.9]}
COLORS = {50: "#C2513F", 100: "#2A8C82"}


def main():
    x = np.arange(len(SUBS))
    w = 0.36
    fig, axes = plt.subplots(1, 3, figsize=(13, 4))
    panels = [
        ("寫入成功率 (%)", {p: [v / 3 for v in SUCCESS[p]] for p in SUCCESS}, "{:.1f}"),
        ("通知收齊率 (%)", {p: [v / (300 * s) * 100 for v, s in zip(NOTIFY[p], SUBS)] for p in NOTIFY}, "{:.1f}"),
        ("成功寫入 p95 (ms)", P95, "{:.0f}"),
    ]
    for ax, (title, data, fmt) in zip(axes, panels):
        for i, pool in enumerate((50, 100)):
            bars = ax.bar(x + (i - 0.5) * w, data[pool], w, color=COLORS[pool], label=f"上限 {pool}")
            for b, v in zip(bars, data[pool]):
                ax.text(b.get_x() + b.get_width() / 2, v, fmt.format(v), ha="center", va="bottom", fontsize=8)
        ax.set_title(title)
        ax.set_xticks(x, [f"{s} 訂閱" for s in SUBS])
        ax.spines[["top", "right"]].set_visible(False)
        if "%" in title:
            ax.set_ylim(0, 110)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=2, fontsize=10, frameon=False)
    fig.suptitle("單台 MN：只把 CoreExecutor 執行緒池上限從 50 改成 100（每條件 300 筆，序列寫入）")
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    out = FIG_DIR / "pool_compare.png"
    fig.savefig(out, dpi=150)
    print(out)


if __name__ == "__main__":
    main()
