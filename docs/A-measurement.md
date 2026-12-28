# 量測端：訂閱規模與分層部署

量測端 P76151767。系統環境見 [B-system.md](B-system.md)。本文記錄量測工具、方法，以及單一 MN 與分層部署的比較結果。

## 量測工具

工具都在 `measurement/`。

| 工具 | 作用 |
|---|---|
| `load_generator/load_gen.py` | 對 DATA 寫入 cin，內容為 `序號\|送出時間` 補齊到 64 字元。記錄每筆的延遲、HTTP 狀態，以及回應中的 `X-Upstream` |
| `receiver/receiver.py` | 接收通知，依序號換算「送出 → 收到通知」的通知延遲。訂閱名稱放在 `nu` 的路徑中，用來辨識是哪一個訂閱 |
| `subs_http.py` | 以 HTTP 批次建立、清除、核對訂閱，並可依 MN 數把訂閱平均分配 |
| `run_sweep.py` | 依序執行：啟動接收端、建立訂閱、寫入、等候通知收完、清除訂閱 |
| `analysis/analyze.py` | 計算 p50 / p95 / p99、吞吐量、失敗率與通知收齊率，並畫圖 |

時間戳記使用 Windows 的 `GetSystemTimePreciseAsFileTime`，因為 `time.time()` 的解析度約 15 ms，不夠精確。暖機寫入的序號為負數，不列入統計。

## 實驗設計

- **群組**：`single` 寫入 1 台 MN；`layer2`、`layer4` 輪流寫入 2 台、4 台 MN。訂閱總數固定，平均分到各台，例如總數 100 時，layer4 每台 25 個。
- **訂閱總數**：0、10、50、100、500。
- **每組**：重複 3 輪；每輪暖機 20 筆、正式寫入 200 筆，並行度 1；寫完後等候 10 秒收通知。
- **寫入方式**：直接寫入各 MN，不經 Nginx。RR 的分派結果見 B-system.md。
- **環境**：所有 MN 跑在同一台 2 vCPU 的 VM 上，負載產生器與接收端在主機上。

分層部署下，每筆寫入只觸發該台 MN 上的訂閱，所以「每筆寫入預期收到的通知數」= 該台的訂閱數。比較時，應同時看延遲、成功率與吞吐量。

## 結果

![延遲、吞吐量、通知延遲、失敗率](../results/figures/latency_vs_subs.png)

![部署比較](../results/figures/deployment_compare.png)

數值為 3 輪平均。p95 只計算成功的寫入。完整數據見 `results/summary.csv`，與 single 的比較見 `results/comparison.csv`。

| 訂閱總數 | single p95 / 吞吐 / 失敗率 | layer2 | layer4 |
|---:|---|---|---|
| 0 | 12 ms / 119 筆/s / 0% | 34 ms / 56 / 0% | 53 ms / 45 / 0% |
| 10 | 43 ms / 32 / 0.2% | 64 ms / 26 / 0% | 73 ms / 20 / 0.3% |
| 50 | 155 ms / 8.3 / **41.3%** | 200 ms / 7.7 / 0.2% | 140 ms / 13.5 / **0%** |
| 100 | 224 ms* / 0.6 / **95.5%** | 303 ms / 4.8 / 7.5% | 209 ms / 7.4 / **0.2%** |
| 500 | — / — / 100% | — / — / 100% | — / — / 99.8% |

\* single 在 100 訂閱時只有約 5% 的寫入成功，這個 p95 的樣本數很少。

### Q1：訂閱數增加，寫入延遲怎麼成長

single 的成功寫入 p95 從 0 訂閱的 12 ms，增加到 10 訂閱的 43 ms、50 訂閱的 155 ms，大致隨訂閱數線性上升。吞吐量則從 119 筆/s 掉到 8.3 筆/s。

訂閱數達到 50 時，開始出現大量 HTTP 500；100 時失敗 95.5%；500 時全部失敗。

### Q2：慢在比對還是送通知

Lab 8 的 OM2M 不處理 enc 條件（見 B-system.md），因此無法用「有訂閱但不送通知」的對照組直接分開兩段耗時。現有證據都指向「送通知」：

1. **失敗原因**：HTTP 500 來自 `CoreExecutor` 執行緒池（上限 50）拒絕 `NotificationWorker`。單台訂閱數接近 50 時開始失敗，和這個上限吻合。
2. **通知比預期多**：失敗的寫入其實已經寫進資料庫。OM2M 先提交 cin、才送通知，所以回 HTTP 500 的寫入，部分通知仍會送出。single 在 100 訂閱時，成功寫入預期 2,700 份通知，實際收到 25,287 份；50 訂閱時預期 17,600 份，實際收到 20,953 份。HTTP 失敗不等於資料遺失，兩者應分開計算。
3. **延遲和通知延遲同步上升**：寫入延遲包含 MN 派發通知的時間，兩者的 p95 很接近。

### Q3：分層部署能改善多少

- **成功率與吞吐量**：分層後每台的訂閱數低於 50，幾乎不再失敗。50 訂閱時，layer4 失敗率 0%、吞吐量為 single 的 1.63 倍；100 訂閱時，失敗率從 95.5% 降到 0.2%，吞吐量為 12.7 倍。
- **延遲**：原訂標準「p95 降低 ≥ 30%」**沒有達成**。layer4 在 50、100 訂閱時，p95 只比 single 低 10%、7%。layer2 反而比 single 高。訂閱數少時，分層更慢，0 訂閱時 p95 為 single 的 3～4 倍。原因如下：
  - 所有 MN 共用同一台 VM 的 2 vCPU，增加 MN 不會增加運算資源，只多了切換成本；
  - single 的 p95 只計算成功的請求，失敗的請求被排除後，數字看起來偏低。
- **500 訂閱**：每台仍有 125～250 個訂閱，超過執行緒池上限，所有群組都失敗。單靠分層無法撐住這個規模，需要同時調高 OM2M 的執行緒池上限，或把 MN 放到不同主機。

## 限制

- 所有容器共用一台 2 vCPU / 4 GB 的 VM，絕對數值只適用於這個環境。
- 並行度固定為 1；並行寫入的結果見 B 的 RR 量測。
- CPU：主 sweep 沒有同時記錄 CPU，因為經 VBoxManage guestcontrol 取資料會拖垮 VM。改用 `vm_stats_server.py` 在 VM 內讀取 `docker stats`、由主機以 HTTP 輪詢。

## 重現

```bash
# .env 設好 MN_URLS、ORIGINATOR、ADMIN_ORIGINATOR、RECEIVER_NU（範本見 .env.example）
py -3.10 measurement/run_sweep.py --prefix single --subs-http 1
py -3.10 measurement/run_sweep.py --prefix layer2 --subs-http 2 --layered 2
py -3.10 measurement/run_sweep.py --prefix layer4 --subs-http 4 --layered 4
py -3.10 measurement/analysis/analyze.py
```
