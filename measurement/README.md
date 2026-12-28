# measurement/ — A 量測端

| 檔案 | 用途 |
|---|---|
| `load_generator/load_gen.py` | 對 DATA 並行寫入 cin，記錄每筆寫入延遲 → `results/raw/write_<tag>.csv` |
| `receiver/receiver.py` | 接收訂閱通知，記錄送達延遲 → `results/raw/notify_<tag>.csv` |
| `analysis/analyze.py` | 算 p50 / p95 / p99、吞吐量、通知延遲、CPU、分派均勻度；跟基準組比較 → `results/summary.csv`、`results/comparison.csv`、`results/figures/` |
| `analysis/make_fake_data.py` | 產生假資料，測試 analyze.py 用 |
| `run_sweep.py` | **自動跑一整組量測**（每個訂閱數 × 每次：開接收端 → 建訂閱 → 寫入 → 等通知收完 → 清掉） |
| `cpu_monitor.py` | 量測期間記錄各 MN 容器的 CPU / 記憶體 → `results/raw/cpu_<tag>.csv`（約每秒一筆） |
| `vm_stats_server.py` | 放在跑 Docker 的 VM 裡執行，用 HTTP 提供最新的 docker stats，cpu_monitor 以 `STATS_CMD=curl ...` 輪詢（建議用這個） |
| `vm_stats.sh` | 舊方式：給 cpu_monitor 整段記錄模式用（要經 guestcontrol） |
| `subs_http.py` | 直接用 HTTP 建 / 清 B 環境的訂閱（規則同 B 的 subscriptions.py：sub_XXXX、標籤 om2m-perf、分層分配） |
| `dev_setup.py` | A 自己測試用：在單台 MN 建 AE / DATA / N 個訂閱（正式實驗的資源樹由 B 負責） |
| `common.py` | 共用設定（讀 `.env`、資源路徑、高精度時鐘） |

需要的套件：`py -3.10 -m pip install requests numpy matplotlib`

## 設定

複製根目錄的 `.env.example` 成 `.env`，A 會用到：

- `MN_URLS`：MN 位址，多台用逗號分隔（多台時寫入會輪流送）；可只寫主機，或寫完整 CSE 路徑（B 的 MN 要寫完整路徑）
- `DISPATCHER_URL`：B 的 Nginx 分派器（加 `--dispatcher` 時使用）
- `ORIGINATOR`：寫入用的身分（B 的環境是 `CPERF_WRITER`，Lab 的單台 MN 是 `admin:admin`）
- `ADMIN_ORIGINATOR`：subs_http.py 管理訂閱用的身分（VM 裡 MN 設定檔的 adminRequestingEntity）
- `STATS_START_CMD` / `STATS_FETCH_CMD`（或 `STATS_CMD`）：CPU 監測。Docker 在 VM 裡時用前者，並先把 `vm_stats.sh` 複製進 VM
- `RECEIVER_PORT`：接收端在本機開的 port
- `RECEIVER_NU`：訂閱的 nu，要是 **MN 那邊連得到** 的接收端網址

## 自動跑整組（建議）

```
py -3.10 measurement/run_sweep.py                    # 基準組：0/10/50/100/500 訂閱 × 3 次，每次 200 筆
py -3.10 measurement/run_sweep.py --prefix mn2       # 換部署方式時加前綴
py -3.10 measurement/run_sweep.py --subs 100 --concurrency 1 2 4 8   # 並行寫入壓測
py -3.10 measurement/run_sweep.py --prefix rr4 --dispatcher --cpu    # RR：送給 Nginx，同時記錄 CPU
py -3.10 measurement/analysis/analyze.py             # 跑完統計、畫圖
```

## 在 B 的環境量測（多台 MN + Nginx）

前提：VM 裡已照 `system/README.md` 開好 4 台 MN、跑過 `setup_tree.py`、Nginx 分派器在跑，
VirtualBox 已轉送 8291～8294、8300；`.env` 照 `.env.example` 的 B 環境範例填好。

- 一律經過 Nginx（`--dispatcher`），各組條件才一致；基準組就是 Nginx 只開 1 台後端。
- 訂閱用 `--subs-http N` 從量測端直接以 HTTP 建，規則跟 B 的 `subscriptions.py` 一樣，**不會**像 dev_setup.py 一樣刪掉 PERF_WRITER。
- **量測中不要用 `VBoxManage guestcontrol` 進 VM**（我們踩過的坑）：
  - 把 `docker stats` 經 guestcontrol 即時傳回 → guest 服務吃掉 VM 30～60% CPU，MN 失去回應
  - 每輪都進 VM 建訂閱或取 CPU → VM 忙的時候 guest 服務整個停擺，只能重開 VM
  - 所以訂閱走 HTTP；CPU 改由 VM 內的 `vm_stats_server.py` 提供，主機用 HTTP 輪詢，完全不經 guestcontrol
- 換組之前在 VM 的 `system/` 切換 Nginx 後端數（N = 1、2、4）：
  `MN_COUNT=N docker compose -f docker-compose.yml -f rr.yml config | sudo docker compose -p om2m-perf -f - up -d --no-deps dispatcher`

```
# 基準：Nginx 1 台後端，訂閱全在 mn1
py -3.10 measurement/run_sweep.py --dispatcher --cpu --prefix single --subs-http 1
# 分層：Nginx 2 / 4 台後端，訂閱總數平均分給各台
py -3.10 measurement/run_sweep.py --dispatcher --cpu --prefix layer2 --layered 2 --subs-http 2
py -3.10 measurement/run_sweep.py --dispatcher --cpu --prefix layer4 --layered 4 --subs-http 4
py -3.10 measurement/analysis/analyze.py      # 有 single 組時自動當作比較基準
```

每次量測會多存一個 `meta_<tag>.json`，記錄部署方式；分層時 analyze.py 依 `X-Upstream`
找出每筆寫入實際送到哪台 MN，用那台的訂閱數算應收通知數。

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

## 分析輸出怎麼看

- `summary.csv`：每次量測一列。`notify_n` < `notify_expected` 代表通知沒收齊；`dispatch` 是各台 MN 分到幾筆，`dispatch_cv` 越接近 0 越平均。
- `comparison.csv`：各組跟 baseline 比，`p95_reduction_pct` 對照成功標準「500 訂閱時 p95 降低 ≥ 30%」，`throughput_ratio` 對照「吞吐量隨 MN 數近線性成長」（例如 rr4 應該接近 4 倍）。
- 跑完 analyze.py 終端機也會列出寫入失敗、通知沒收齊的量測，正式報告前要確認。

## 需要 B 配合的地方

- **分派均勻度**：B 的 Nginx 已在回應加上 `X-Upstream`，load_gen.py 會記錄到 `upstream` 欄位。
- **CPU 監測**：MN 容器名稱要能從 `docker stats` 看出是哪台（B 的是 `om2m-perf-mn<i>-1`）。analyze.py 只平均有分到寫入的 MN。

## 注意

- 負載產生器和接收端要在**同一台電腦**跑，通知延遲是用兩邊的時間相減。
- 原始資料 `results/raw/` 不進 git；要分享數據就 commit `results/summary.csv` 和圖。
- 用假資料測完要刪掉 `results/raw/*fake*.csv`。
