# system/ — B 系統端

- `docker-compose.yml`：一次開多個 MN-CSE（1 / 2 / 4 個）
- `nginx/`：Round Robin 分派器設定與健康檢查
- `scripts/`：建立資源樹（PERF_ACP、PERF_WRITER、DATA mni=100）、批次建立 / 刪除訂閱、enc 設定

IN-CSE 沿用 Lab 8 的 VM 環境。
