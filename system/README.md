# system/ — B 系統端

- `docker-compose.yml`：一次開多個 MN-CSE（1 / 2 / 4 個）
- `nginx/`：Round Robin 分派器設定與健康檢查
- `scripts/`：建立資源樹（PERF_ACP、PERF_WRITER、DATA mni=100）、批次建立 / 刪除訂閱、驗證 enc 支援程度

IN-CSE 沿用 Lab 8 的 VM 環境。

## Ubuntu VM 操作

在 Lab 8 IN-CSE 目錄執行 `sh start.sh`，保留該終端機。另開 SSH 到
`~/om2m-sub-latency/system`。以下指令使用 VM 既有的 `om2m-mncse:lab8`、
Docker Compose V2、Python 3.8+ 和 requests。Lab 8 的 IN 和 Docker 在同一台 VM，
來源設定為 `~/org.eclipse.om2m/org.eclipse.om2m.site.mn-cse/target/products/mn-cse/linux/gtk/x86_64/configuration/config.ini`。
第一次執行前設定 VM_IP 為 Windows 和容器都能連線的 Ubuntu IPv4，未指定時沿用來源的 remoteCseAddress。
已有的設定只會核對，不會覆寫。勿提交 runtime 下的設定與帳密。

```bash
export VM_IP=$(hostname -I | awk '{print $1}')
echo "$VM_IP"  # 確認是 VMware 網卡的位址，必要時手動指定
python3 scripts/prepare_mn.py --count 4
sudo docker compose --profile four up -d
# 等待四台完成註冊後執行
python3 scripts/setup_tree.py --count 4
python3 scripts/subscriptions.py --count 4
```

單台省略 profile，兩台用 `--profile two`。縮減規模前先清除本輪訂閱，
再用 `sudo docker compose --profile four stop mn3 mn4` 縮至兩台，
需要單台時再停 mn2。資料卷保留。避免讓執行中的分派器指向已停用節點。

## 訂閱與量測對接

先開 A 的接收端。將下方 RECEIVER_NU 改為 MN 可連到的接收端網址。
下例假設接收端也在 Ubuntu VM。負載產生器和接收端應在同一台主機。

```bash
export RECEIVER_NU=http://${VM_IP}:9000
# RR 每台 10 個相同訂閱
python3 scripts/subscriptions.py --count 4 --subs 10
# 查核，再清除專題標記的訂閱
python3 scripts/subscriptions.py --count 4
python3 scripts/subscriptions.py --count 4 --subs 0
# 分層總共 10 個，各台 3、3、2、2 個
python3 scripts/subscriptions.py --count 4 --subs 10 --layered
python3 scripts/subscriptions.py --count 4 --subs 0
```

每次切換接收端或模式先清除上一組訂閱。分層預期通知數按每筆實際目標 MN
的訂閱數加總。HTTP 500 也可能在資料提交後才發生，請分開統計回應、落庫與通知。

## Nginx Round Robin

```bash
sudo docker compose -f docker-compose.yml -f rr.yml up -d --no-deps dispatcher
python3 scripts/check_failover.py
```

預設四台。若要切換至兩台，先啟動 mn1、mn2，再執行下列指令。單台改用 1。

```bash
MN_COUNT=2 docker compose -f docker-compose.yml -f rr.yml config | sudo docker compose -p om2m-perf -f - up -d --no-deps dispatcher
```

`/health` 只檢查 Nginx。後端使用被動失敗檢測，故障測試限四台，
會暫停再啟動 mn4，使用 GET 驗證。已送出的 POST 可能失敗，避免自動重送造成重複寫入。

A 分支 `7a38b58` 的負載程式可在接收端啟動和訂閱建立後，從專案根目錄執行：

```bash
export ORIGINATOR=CPERF_WRITER
export DISPATCHER_URL=http://${VM_IP}:8300
python3 measurement/load_generator/load_gen.py --dispatcher --tag rr4_subs10_run1 --warmup 4 --count 40 --concurrency 4
```

RR 使用 `/~/mn-cse/mn-name/PERF_WRITER/DATA`，依回應的 X-Upstream 埠辨識 MN。
直連第 i 台使用 `http://<vm-ip>:829{i}/~/perf-mn{i}/perf-name{i}/PERF_WRITER/DATA`，
i 為 1 到 4。A 的 common.py 仍固定路徑，直連需另行對接。
現有 run_sweep.py 會呼叫 dev_setup.py 刪除 PERF_WRITER，正式環境請分開執行接收與負載工具。

## 重現測試及已知限制

使用 A 分支工具時，先在量測主機的專案根目錄另開終端執行
`python3 measurement/receiver/receiver.py --port 9000 --tag rr4_subs10_run1`。
在 VM 設好 RECEIVER_NU 並建立訂閱後，再執行上方負載指令。量測端也須設定 VM_IP。
等待通知收完再清除訂閱，最後用 Ctrl+C 關閉接收端。每輪請使用不同 tag。

實測四台 RR，每台兩個訂閱，暖機 4 筆，並行度 4。正式寫入 40 筆均為 HTTP 201，
各台 10 筆，80 份通知的序號、訂閱名、送出時間皆吻合。此為功能驗證，尚待正式吞吐量比較。

以下診斷從 VM 的 system 目錄執行。先清空本輪訂閱，停止其他負載，保留 IN 運作。
兩個測試皆使用 VM 的 19001 埠，請分開執行。測試寫入會計入 DATA 的 100 筆上限。

- `python3 scripts/check_enc.py` 測試無條件、net=[1]、net=[3]。Lab 8 三組皆回傳 201，
  查詢皆無 enc，每組 3 筆寫入都收到 3 份通知。這個版本無法藉此隔離比對成本。
- `bash scripts/run_pool.sh` 從四台部署開始，暫停 mn2～mn4，重建 mn1 比較執行緒上限 50 和 100，
  結束時恢復四台。每個訂閱數暖機 1 筆、記錄 3 筆。CSV 保存在 VM 的 results/raw。
  125 訂閱時，50 組成功 2/3、三秒內收到 359/375 份通知；100 組成功 3/3、收到 375/375。
  樣本量小，僅供診斷。日誌出現 RejectedExecutionException，ContentInstanceController
  先提交交易再呼叫 Notifier，所以收到 HTTP 500 時應先查核資料，避免重複寫入。
