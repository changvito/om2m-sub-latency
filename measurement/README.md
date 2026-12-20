# measurement/ — A 量測端

| 檔案 | 用途 |
|---|---|
| `load_generator/load_gen.py` | 對 DATA 並行寫入 cin，記錄每筆寫入延遲 → `results/raw/write_<tag>.csv` |
| `receiver/receiver.py` | 接收訂閱通知，記錄送達延遲 → `results/raw/notify_<tag>.csv` |
| `analysis/analyze.py` | 算 p50 / p95 / p99、吞吐量、通知延遲 → `results/summary.csv`、`results/figures/` |
| `analysis/make_fake_data.py` | 產生假資料，測試 analyze.py 用 |
| `run_sweep.py` | **自動跑一整組量測**（每個訂閱數 × 每次：開接收端 → 建訂閱 → 寫入 → 等通知收完 → 清掉） |
| `dev_setup.py` | A 自己測試用：在單台 MN 建 AE / DATA / N 個訂閱（正式實驗的資源樹由 B 負責） |
| `common.py` | 共用設定（讀 `.env`、資源路徑、高精度時鐘） |

需要的套件：`py -3.10 -m pip install requests numpy matplotlib`

## 設定

複製根目錄的 `.env.example` 成 `.env`，A 會用到：

- `MN_URLS`：MN 位址，多台用逗號分隔（多台時寫入會輪流送）
- `DISPATCHER_URL`：B 的 Nginx 分派器（加 `--dispatcher` 時使用）
- `ORIGINATOR`：寫入用的身分（B 的 ACP 做好後改成 PERF_WRITER 的身分）
- `RECEIVER_PORT`：接收端在本機開的 port
- `RECEIVER_NU`：訂閱的 nu，要是 **MN 那邊連得到** 的接收端網址

## 自動跑整組（建議）

```
py -3.10 measurement/run_sweep.py                    # 基準組：0/10/50/100/500 訂閱 × 3 次，每次 200 筆
py -3.10 measurement/run_sweep.py --prefix mn2       # 換部署方式時加前綴
py -3.10 measurement/analysis/analyze.py             # 跑完統計、畫圖
```

## 手動跑一次量測的流程（以 100 個訂閱、第 1 次為例）

```
# 1. 先開接收端（OM2M 建訂閱時會先打接收端驗證，沒開會失敗；量完按 Ctrl+C 結束才會存檔）
py -3.10 measurement/receiver/receiver.py --tag subs100_run1

# 2. 建訂閱（B 的環境還沒好之前，用 dev_setup 在 Lab 的 MN 上建）
py -3.10 measurement/dev_setup.py --subs 100

# 3. 寫入量測
py -3.10 measurement/load_generator/load_gen.py --tag subs100_run1 --count 1000 --concurrency 4

# 4. 換訂閱數前先清掉
py -3.10 measurement/dev_setup.py --clean

# 5. 全部量完後統計、畫圖
py -3.10 measurement/analysis/analyze.py
```

`--tag` 的命名規則是 `subs<訂閱數>_run<次>`，要區分部署方式就加前綴，例如 `mn2_subs100_run1`、`rr4_subs100_run1`。analyze.py 會依前綴分組畫在同一張圖。

## 注意

- 負載產生器和接收端要在**同一台電腦**跑，通知延遲是用兩邊的時間相減。
- 原始資料 `results/raw/` 不進 git；要分享數據就 commit `results/summary.csv` 和圖。
- 用假資料測完要刪掉 `results/raw/*fake*.csv`。
