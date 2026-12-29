#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

wait_for_mn() {
    for attempt in {1..45}; do
        if python3 scripts/subscriptions.py >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    echo "mn1 did not become ready" >&2
    return 1
}

restore() {
    sudo docker compose --profile four up -d
    wait_for_mn
}

sudo -v
trap restore EXIT
sudo docker compose --profile four stop mn2 mn3 mn4
for size in 50 100 200; do
    echo "Testing mn1 with pool size $size"
    POOL_SIZE="$size" docker compose -f docker-compose.yml -f pool.yml config |
        sudo docker compose -p om2m-perf -f - up -d --force-recreate --no-deps mn1
    wait_for_mn
    sudo docker compose logs --no-color mn1 | grep -F "maxThreadPoolSize=$size"
    python3 scripts/pool_trial.py "$size"
    sudo docker compose logs --no-color mn1 | grep -c RejectedExecutionException || true
    free -m
done
