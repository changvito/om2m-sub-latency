# measurement/ — A 量測端

- `load_generator/`：負載產生器（Python），對 DATA 寫入 cin，記錄每筆寫入延遲；支援並行寫入數
- `receiver/`：通知接收端，記錄通知送達時間
- `analysis/`：計算 p50 / p95 / p99、吞吐量，畫圖輸出到 `results/figures/`

原始量測資料寫到 `results/raw/`（不進 git）。
