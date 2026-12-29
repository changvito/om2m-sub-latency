# 訂閱越多，寫入越慢？

OM2M 訂閱規模對寫入延遲的量測、瓶頸分析，與 Docker 分層部署 / Round Robin 最佳化。
Group 5｜Term Project（方向 ③ 效能與擴充性）

提案投影片：[docs/Group5_Proposal_訂閱規模與寫入延遲_RR.pptx](docs/Group5_Proposal_訂閱規模與寫入延遲_RR.pptx)

**期末報告：[docs/final-report.md](docs/final-report.md)**　｜　簡報：[docs/Group5_Final_訂閱規模與寫入延遲.pptx](docs/Group5_Final_訂閱規模與寫入延遲.pptx)　｜　Demo 流程：[docs/demo.md](docs/demo.md)　｜　量測端：[docs/A-measurement.md](docs/A-measurement.md)　｜　系統端：[docs/B-system.md](docs/B-system.md)

## 結論

1. **寫入變慢後會掉下懸崖**：單一 MN 的 p95 從 0 訂閱的 14 ms 增加到 50 訂閱的 135 ms；單台訂閱一超過約 50，就開始大量 HTTP 500（100 訂閱失敗 95%，500 訂閱全部失敗）。
2. **瓶頸是軟體設定，不是算力**：失敗來自 OM2M `CoreExecutor` 執行緒池（上限 50）拒絕通知工作，此時 CPU 只用了 100～120%（滿載 200%）。同一台 MN 只把上限改成 100，100 訂閱的成功率就從 45.7% 升到 99.7%。
3. **「加 MN 變快」其實是「池子變多」**：4 台 MN 跑在同一台 2 vCPU 的 VM 上，100 訂閱時失敗率 95%→0%、吞吐量 27 倍，因為每台的訂閱數降到上限以下。RR 同理：成功率 43%→98%，吞吐量只有 1.25 倍。
4. **HTTP 500 不代表沒寫入**：OM2M 先寫入 cin 才派發通知，回 500 的資料其實已經存進去，客戶端盲目重送會造成重複資料。

**部署建議**：先讓每台 MN 的訂閱數低於執行緒池上限；不夠時先調上限，再把 MN 放到不同主機。

![執行緒池上限 50 vs 100](results/figures/pool_compare.png)

![部署比較](results/figures/deployment_compare.png)

| 提案的成功標準 | 結果 |
|---|---|
| 0→500 訂閱延遲曲線（含誤差範圍） | ✅ |
| enc 比較分辨瓶頸 | ⚠️ Lab 8 不支援，改用執行緒池日誌與通知數佐證 |
| 分層：500 訂閱時 p95 降低 ≥ 30% | ❌ 500 訂閱各組皆失敗（50 / 100 訂閱時降 36～56%，重複實驗只降 7～10%） |
| RR：吞吐量近線性成長 | ❌ 1.25 倍 |

## 要回答的問題

- Q1 訂閱數增加，寫入延遲怎麼成長？
- Q2 慢在「比對」還是「送通知」？
- Q3 enc 過濾、分層部署、Round Robin 能改善多少？

## 分工

| | 負責人 | 資料夾 | 內容 |
|---|---|---|---|
| **A 量測端** | P76151767 | [`measurement/`](measurement/) | 負載產生器、接收端、統計分位數、畫圖；RR：並行寫入壓測、各 MN CPU 與分派均勻度 |
| **B 系統端** | P76151068 | [`system/`](system/) | compose 多 MN、資源樹與 ACP、enc、分層部署；RR：Nginx 分派器、各 MN 同步建訂閱、健康檢查 |
| 兩人一起 | | [`results/`](results/)、`docs/` | 瓶頸分析、三種部署比較、書面報告 |

## 資料夾結構

```
docs/                提案、報告、規格筆記
measurement/   (A)   load_generator/  receiver/  analysis/
system/        (B)   docker-compose、nginx/、scripts/（建資源樹、ACP、訂閱）
results/             raw/（原始 CSV，不進 git）  figures/（圖表）
```

## 介面約定（A 與 B 對接的地方）

A 的程式只依賴下面這些，改動時請先在 issue 講一聲：

| 項目 | 實際值（B 的環境） |
|---|---|
| 第 i 台 MN（i = 1～4） | `http://<vm>:829i/~/perf-mn<i>/perf-name<i>` |
| Nginx 分派器 | `http://<vm>:8300/~/mn-cse/mn-name/PERF_WRITER/DATA`（只開放這個路徑） |
| 資源樹 | `PERF_ACP`、`PERF_WRITER`（AE）、`DATA`（cnt，mni=100） |
| 寫入身分 | `CPERF_WRITER`（ACP 只給 CREATE，不用 admin:admin） |
| 訂閱 | `sub_0001` … `sub_0500`，標籤 `om2m-perf`，`nu` = 接收端網址 + `/sub_XXXX` |
| 實際處理的 MN | 經 Nginx 時看回應標頭 `X-Upstream`（`…:829i` 就是第 i 台） |
| CPU 監測的容器名稱 | `om2m-perf-mn<i>-1` |

位址、身分、在 VM 執行 B 腳本的指令都寫在 `.env`（範本見 `.env.example`）。

## 協作流程

1. 不直接 push 到 `main`。各自開分支：A 用 `a/<功能>`，B 用 `b/<功能>`（例如 `a/load-generator`、`b/compose-multi-mn`）。
2. 做完開 Pull Request，請另一人看過再合併。
3. 開始工作前先 `git pull`，減少衝突。
4. 工作項目用 GitHub Issues 追蹤，標 `A` / `B` label。

## 時程

| 週 | 目標 |
|---|---|
| W15 | 環境 + 腳本：compose 多 MN + Nginx、負載與接收程式 |
| W16 | 基準量測：0→500 訂閱，每組 3 次 |
| W17 | 改善 + 審查：enc、分層、Round Robin；進度審查 |
| W18 | Demo + 報告：數據、GitHub README |
