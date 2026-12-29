# Demo 流程（約 8 分鐘）

現場用 20 秒的實際對照，展示「1 台 MN 撐不住 50 個訂閱，分層成 4 台就不會失敗」，其餘用圖表說明。結論和數據來源見 [final-report.md](final-report.md)。

## Demo 前（提早 15 分鐘）

**1. 開 VM，啟動 IN 和 4 台 MN**（VM 終端機）

```bash
cd ~/org.eclipse.om2m/org.eclipse.om2m.site.in-cse/target/products/in-cse/linux/gtk/x86_64
sudo systemd-run --unit=om2m-in --uid=om2m --working-directory=$PWD /bin/bash -c "tail -f /dev/null | sh start.sh"
cd ~/om2m-sub-latency/system && sudo docker compose --profile four up -d
```

如果出現 `Unit om2m-in.service already exists`，先執行 `sudo systemctl reset-failed om2m-in`，再重打第二行。

**2. 確認都正常**（Windows，專案根目錄；`.env` 要是 B 環境的設定）

```bash
for n in 1 2 3 4; do curl -s -o /dev/null -w "mn$n %{http_code}\n" -H "X-M2M-Origin: admin:admin" http://127.0.0.1:829$n/~/perf-mn$n/perf-name$n/PERF_WRITER/DATA; done
```

4 台都回 200 才算好。MN 剛啟動要等 30～60 秒。

**3. 先預跑一次下方的現場對照**，讓 JVM 暖機，也順便確認沒問題。

**4. 準備好要開的畫面**：
- 簡報或 `docs/final-report.md`
- `results/figures/` 裡的四張圖
- Windows 終端機，停在專案根目錄

## 流程

簡報：`docs/Group5_Final_訂閱規模與寫入延遲.pptx`（每頁的講者備註就是講稿）。

| 時間 | 內容 | 畫面 |
|---|---|---|
| 0:00–1:00 | **問題**：Lab 每個 container 只有 2～3 個訂閱，真實系統有數百個。訂閱多了，寫入端會不會被拖垮？三個問題 Q1～Q3 | 簡報 |
| 1:00–2:30 | **架構**：IN + 4 台 MN（docker compose）、Nginx RR、負載產生器、接收端；三種部署的差別（切訂閱 vs 切寫入） | 報告第 2 節的架構圖和表 |
| 2:30–4:00 | **現場對照**（下節），邊跑邊講：同樣 50 個訂閱、50 筆寫入 | 終端機 |
| 4:00–5:30 | **Q1、Q2**：延遲隨訂閱數線性上升，到 50 個開始大量 HTTP 500；原因是執行緒池上限 50；失敗的寫入其實已經存進去了（通知比預期多 9 倍） | `latency_vs_subs.png` |
| 5:30–6:30 | **Q3**：分層消除失敗、吞吐量最高 27 倍；RR 成功率 43%→98% 但吞吐量只有 1.25 倍；500 訂閱仍全部失敗 | `deployment_compare.png`、`rr-comparison.png` |
| 6:30–7:15 | **關鍵驗證**：CPU 沒用滿 → 不是算力問題；同一台 MN 只把上限 50 改成 100，100 訂閱成功率 45.7%→99.7%。「加 MN 變快」其實是「池子變多」 | `cpu_vs_subs.png`、`pool_compare.png` |
| 7:15–8:00 | **成功標準檢核**（誠實列出未達成的兩項和原因）、部署建議與未來工作 | 報告第 6、8 節 |

## 現場對照（約 20 秒）

Windows 終端機，專案根目錄：

```bash
# 1 台 MN 扛 50 個訂閱
py -3.10 measurement/run_sweep.py --prefix demo_single --subs 50 --runs 1 --count 50 --warmup 5 --drain 5 --subs-http 1
# 同樣 50 個訂閱，分給 4 台
py -3.10 measurement/run_sweep.py --prefix demo_layer4 --subs 50 --runs 1 --count 50 --warmup 5 --drain 5 --subs-http 4 --layered 4
```

彩排時的結果：

| | 成功 | 吞吐量 |
|---|---|---|
| 1 台 | 26 / 50 | 4.3 筆/秒 |
| 4 台 | 50 / 50 | 35.8 筆/秒 |

要講的重點：
- 1 台時，近一半的寫入回 HTTP 500。但接收端仍收到了這些寫入的部分通知，表示資料已經存進去了。
- 分成 4 台後，每台只有 12～13 個訂閱，遠低於執行緒池上限 50，所以全部成功。

**Demo 完要把現場資料移走**，不然之後重跑 `analyze.py` 時，會把 demo 組混進正式統計：

```bash
mkdir -p results/raw/archive_demo && mv results/raw/*_demo_* results/raw/archive_demo/
```

## 備案

- **MN 沒回應或 VM 卡住**：不要現場修，直接改用 `results/sweep1_nocpu/` 和 `results/figures/` 的圖講。上面的彩排結果也可以直接引用。
- **跑出來的數字和彩排不同**：正常，VM 狀態會影響延遲。重點是「1 台有失敗、4 台沒有」這個差異。

## 可能被問的問題

| 問題 | 回答方向 |
|---|---|
| 為什麼 500 訂閱全部失敗？ | 分層後每台仍有 125～250 個訂閱，超過 `CoreExecutor` 執行緒池上限 50。B 的正式實驗中，上限調到 100 後，單台 125 訂閱的成功率從 17% 升到 81%，但還沒到全部成功；要撐 500 個需要更高的上限或不同主機。 |
| 調高上限會改善，不是理所當然嗎？ | 事後看是。我們的貢獻是**定位**：證明瓶頸是執行緒池而不是 CPU（CPU 沒用滿、只改上限失敗就消失），並指出同一台機器上多開 MN 有效，本質上就是增加池子的總容量。部署建議因此從「不夠就加機器」變成「先算每台的訂閱數和池子上限」。 |
| 為什麼上限 50、50 訂閱在 B 的實驗幾乎全部成功，在 A 的量測卻失敗 42%？ | B 每寫一筆會等通知收完才寫下一筆，A 是連續寫入不等通知。失敗取決於同一時間在池子裡的通知數，所以兩邊的絕對數字不能直接比，只能各自內部比較。 |
| 為什麼 RR 沒有線性成長？ | 4 台 MN 共用同一台 VM 的 2 vCPU，增加後端不會增加運算資源。要放到不同主機才能驗證線性擴充。 |
| 為什麼兩次 sweep 的分層延遲差很多？ | 第一次執行前，VM 剛經歷多次 guest 服務停擺且未重開；確切原因沒查明。所以我們只把「失敗率、吞吐量的改善」當作穩定結論，延遲改善幅度只說觀察到的範圍。 |
| 為什麼不用 enc 拆開比對和送通知？ | Lab 8 版本的 OM2M 不處理 enc 條件，原始碼標為 TODO，改用執行緒池日誌、通知數量、延遲關係佐證。 |
| HTTP 500 的寫入資料去哪了？ | OM2M 先提交 cin 才送通知，所以資料已經存進去了。寫入端如果看到 500 就重送，會造成重複資料。 |
| 時間怎麼量的？ | 負載產生器和接收端在同一台主機，用同一個高精度時鐘（Windows 的 `time.time()` 解析度只有約 15 ms，不夠用）。 |
