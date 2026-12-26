"""在 Ubuntu VM 上從 Lab 8 設定建立專題 MN 的設定副本。"""

import argparse
import os
from ipaddress import IPv4Address
from pathlib import Path


SOURCE = (
    Path.home() / "org.eclipse.om2m/org.eclipse.om2m.site.mn-cse"
    / "target/products/mn-cse/linux/gtk/x86_64/configuration/config.ini"
)
RUNTIME = Path(__file__).resolve().parents[1] / "runtime"


def prepare(index):
    destination = RUNTIME / f"mn{index}/configuration/config.ini"
    existing = destination.exists()
    source = destination if existing else SOURCE
    lines = source.read_text(encoding="latin-1").splitlines()
    # Lab 8 runs the IN and Docker on the same Ubuntu VM.
    key = "org.eclipse.om2m.remoteCseAddress"
    remote = next((line.split("=", 1)[1] for line in lines if line.startswith(key + "=")), "")
    address = IPv4Address(os.environ.get("VM_IP", remote))
    if address.is_loopback or address.is_unspecified:
        raise ValueError("請設定容器可連線的 VM_IP")
    changes = {
        key: str(address),
        "org.eclipse.om2m.cseBaseId": f"perf-mn{index}",
        "org.eclipse.om2m.cseBaseName": f"perf-name{index}",
        "org.eclipse.om2m.cseBaseAddress": str(address),
        "org.eclipse.equinox.http.jetty.http.port": str(8290 + index),
    }
    for key, value in changes.items():
        matches = [i for i, line in enumerate(lines) if line.startswith(key + "=")]
        if len(matches) != 1:
            raise SystemExit(f"{source} 應有且只有一筆 {key}")
        if existing and lines[matches[0]] != f"{key}={value}":
            raise SystemExit(f"{destination} 的 {key} 不符合預期，已停止")
        lines[matches[0]] = f"{key}={value}"

    if existing:
        print(f"已核對 {destination}")
        return

    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with destination.open("x", encoding="latin-1") as output:
        output.write("\n".join(lines) + "\n")
    print(f"已建立 {destination}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, choices=(1, 2, 4), default=1)
    args = parser.parse_args()
    for index in range(1, args.count + 1):
        prepare(index)


if __name__ == "__main__":
    main()
