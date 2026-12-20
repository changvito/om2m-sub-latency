"""通知接收端：收 OM2M 的訂閱通知，記錄送達時間。

用法：
    py -3.10 measurement/receiver/receiver.py --tag subs100_run1

每筆寫入的 cin 內容是 "seq|送出時間(epoch 秒)"（由 load_gen.py 產生），
接收端收到通知時記下收到時間，相減就是通知送達延遲。
負載產生器和接收端要跑在同一台電腦，時間才可比。
"""
import argparse
import csv
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import RAW_DIR, env, now  # noqa: E402

PAYLOAD = re.compile(r"(-?\d+)\|(\d+\.\d+)")
SUB = re.compile(r"(sub_\d{4})")


class Recorder:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.f = open(path, "w", newline="", encoding="utf-8")
        self.w = csv.writer(self.f)
        self.w.writerow(["seq", "sub", "t_send", "t_recv", "notify_ms"])
        self.count = 0
        self.last = now()  # 最後一次收到通知的時間，用來判斷通知收完沒

    def add(self, seq, sub, t_send, t_recv):
        with self.lock:
            self.w.writerow([seq, sub, f"{t_send:.6f}", f"{t_recv:.6f}",
                             f"{(t_recv - t_send) * 1000:.3f}"])
            self.count += 1
            self.last = now()
            if self.count % 500 == 0:
                self.f.flush()

    def close(self):
        with self.lock:
            self.f.close()


def make_handler(rec):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            t_recv = now()
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            text = body.decode("utf-8", errors="replace")
            m = PAYLOAD.search(text)
            if m and int(m.group(1)) < 0:  # 暖機寫入（seq=-1），不記錄
                pass
            elif m:  # 一般通知；沒有 payload 的是建立訂閱時的驗證請求（vrq），直接回 200
                s = SUB.search(self.path) or SUB.search(text)  # nu 路徑帶訂閱名稱
                rec.add(int(m.group(1)), s.group(1) if s else "", float(m.group(2)), t_recv)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):  # 不要每筆都印，會拖慢接收
            pass

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True, help="這次量測的名稱，例如 subs100_run1")
    ap.add_argument("--port", type=int, default=int(env("RECEIVER_PORT", "9000")))
    args = ap.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out = RAW_DIR / f"notify_{args.tag}.csv"
    rec = Recorder(out)
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(rec))
    print(f"接收端在 port {args.port}，寫到 {out}（Ctrl+C 結束）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        rec.close()
        print(f"共收到 {rec.count} 筆通知")


if __name__ == "__main__":
    main()
