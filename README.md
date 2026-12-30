# OM2M 訂閱規模與寫入延遲

量測 OM2M 訂閱數增加時的寫入延遲與失敗情形，並比較多 MN 分層部署、Nginx Round Robin 與執行緒池設定調整。

期末報告：[final-report.md](docs/final-report.md) ｜ 最終簡報：[Group5_Final_訂閱規模與寫入延遲.pptx](docs/Group5_Final_訂閱規模與寫入延遲.pptx) ｜ Demo：[demo.md](docs/demo.md)

---

## 專案結構

```text
.
├── measurement/          # A：負載產生、通知接收、統計與分析
├── system/               # B：多 MN 部署、資源樹、訂閱與 Nginx
├── results/              # 彙整數據與圖表（原始 CSV 不納入 Git）
├── docs/                 # 提案、期末報告、簡報與重現說明
├── .env.example          # 環境變數範本，不含實際密碼
└── README.md
```

---

## 使用方式

### 1. 準備環境

實際部署在 VMware Ubuntu VM，使用 Docker Compose V2。IN-CSE 沿用 OM2M Lab 8 環境。Windows 用於程式編寫與 Git 版本控制。環境需求、設定方式及完整操作步驟請參考 [B 系統部署說明](system/README.md)。

### 2. 啟動系統端

先在 Ubuntu VM 啟動 Lab 8 的 IN-CSE，再於另一個 VM 終端機進入 `system/`。首次部署需指定 VM 的 IPv4 位址並產生 MN 設定，之後建立多 MN、資源樹與測試訂閱。

```bash
cd ~/om2m-sub-latency/system
export VM_IP=$(hostname -I | awk '{print $1}')
# 確認這是 Windows 與 MN 容器都能連線的 Ubuntu VM 位址
python3 scripts/prepare_mn.py --count 4
sudo docker compose --profile four up -d
python3 scripts/setup_tree.py --count 4
python3 scripts/subscriptions.py --count 4 --subs 10
```

訂閱模式切換、清除方式、Round Robin 與執行緒池測試指令，請依 [B 系統部署說明](system/README.md) 操作。

### 3. 執行量測與查看結果

A 端負載產生器、通知接收器和實驗參數整理在 [量測端說明](docs/A-measurement.md)。報告展示順序與操作流程請看 [Demo 流程](docs/demo.md)。彙整數據和圖表位於 `results/`。

---

## 主要結果

- 單台 MN 的序列寫入測試中，執行緒池上限從 50 提高到 100 後，100 個訂閱的成功率由 45.7% 提升至 99.7%，125 個訂閱由 17.0% 提升至 80.7%。本測試未同步採集 CPU 樣本，不能據此判定 CPU 是否為瓶頸，也不能證明調整上限可取代增加 MN。
- Round Robin 並行度 8 時，四個後端的成功率高於單一後端，成功吞吐量約為 1.25 倍，未達近線性擴充。
- 個別測試中，HTTP 500 回應仍可能對應到已提交並可讀回的資料。應分別核對 HTTP 回應、資料落庫與通知狀態，避免盲目重送。

完整數據、限制與分析請見 [期末報告](docs/final-report.md) 及 [系統端實驗紀錄](docs/B-system.md)。

---

## 專題成員

| 學號 | 分工 |
|---|---|
| P76151767 | A 系統量測：負載產生、通知接收與數據分析 |
| P76151068 | B 系統部署：Docker Compose 多 MN、資源樹、訂閱與 Round Robin |

---

## 授權

本專案目前未附 License 檔案，尚未指定重用或散布條款。
