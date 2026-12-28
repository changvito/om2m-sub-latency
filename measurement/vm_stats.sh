#!/usr/bin/env bash
# 在「跑 Docker 的那台機器」（例如 VM）上記錄容器 CPU / 記憶體，給 cpu_monitor.py 的 start/fetch 模式用。
# 量測期間資料寫在本機檔案，不經過遠端連線回傳，避免監測本身拖慢被量的系統。
#   vm_stats.sh start <容器名...>   開始在背景記錄（docker stats 串流，約每秒一筆）
#   vm_stats.sh stop                停止並把紀錄印到 stdout
# 需要 sudo 時，密碼由環境變數 SUDO_PASS 提供（不寫在檔案裡）。
set -eu
OUT=/tmp/perf-stats.txt
UNIT=perf-stats
sudo_() { if [ -n "${SUDO_PASS:-}" ]; then echo "$SUDO_PASS" | sudo -S -p '' "$@"; else sudo "$@"; fi; }

case "${1:-}" in
  start)
    shift
    sudo_ systemctl stop "$UNIT" 2>/dev/null || true
    sudo_ rm -f "$OUT"
    sudo_ systemd-run --quiet --unit="$UNIT" --collect /bin/sh -c \
      "exec timeout 1800 docker stats --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}}' $* > $OUT 2>&1"
    ;;
  stop)
    sudo_ systemctl stop "$UNIT" 2>/dev/null || true
    sudo_ cat "$OUT" 2>/dev/null || true
    ;;
  *)
    echo "usage: $0 start <container...> | stop" >&2
    exit 2
    ;;
esac
