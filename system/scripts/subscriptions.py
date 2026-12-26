"""Manage only labelled experiment subscriptions on the Ubuntu VM."""

import argparse
import os
import re
from urllib.parse import urlsplit

import requests

from setup_tree import admin_origin, request


LABEL = "om2m-perf"


def inventory(url, admin):
    response = request(url + "?fu=1&ty=23", admin)
    response.raise_for_status()
    prefix = urlsplit(url).path[2:] + "/"
    subscriptions = {}
    for path in response.json()["m2m:uril"]:
        name = path.rsplit("/", 1)[-1]
        if path != prefix + name or not re.fullmatch(r"sub_\d{4}", name):
            raise ValueError(f"Unexpected subscription: {path}")
        result = request(url + "/" + name, admin)
        result.raise_for_status()
        sub = result.json()["m2m:sub"]
        if LABEL not in sub.get("lbl", []) or sub["rn"] != name:
            raise ValueError(f"Unmanaged subscription: {path}")
        subscriptions[name] = sub
    return subscriptions


def verify(existing, desired):
    for name in existing.keys() & desired.keys():
        for field in ("nu", "nct"):
            if existing[name].get(field) != desired[name][field]:
                raise ValueError(f"{name}: different {field}, inspect before resetting")


def sync(index, total, receiver, offset=0):
    url = f"http://127.0.0.1:829{index}/~/perf-mn{index}/perf-name{index}/PERF_WRITER/DATA"
    admin = admin_origin(index)
    existing = inventory(url, admin)
    if total is None:
        print(f"mn{index}: {len(existing)} subscriptions")
        return len(existing)

    desired = {}
    for number in range(offset + 1, offset + total + 1):
        name = f"sub_{number:04d}"
        desired[name] = {"rn": name, "lbl": [LABEL], "nct": 1,
                         "nu": [receiver.rstrip("/") + "/" + name]}
    verify(existing, desired)
    for name in sorted(desired.keys() - existing.keys()):
        result = request(url, admin, 23, {"m2m:sub": desired[name]})
        if result.status_code not in (200, 201):
            raise RuntimeError(f"mn{index} create {name}: HTTP {result.status_code}")
    for name in sorted(existing.keys() - desired.keys()):
        result = requests.delete(url + "/" + name, headers={"X-M2M-Origin": admin},
                                 timeout=15, allow_redirects=False)
        if result.status_code not in (200, 204, 404):
            raise RuntimeError(f"mn{index} delete {name}: HTTP {result.status_code}")
    actual = inventory(url, admin)
    verify(actual, desired)
    if actual.keys() != desired.keys():
        raise RuntimeError(f"mn{index}: expected {total}, found {len(actual)}")
    print(f"mn{index}: verified {total} subscriptions", flush=True)
    return len(actual)


def deploy(count, total, receiver, layered=False):
    verified = 0
    if layered and total is not None:
        share, remainder = divmod(total, count)
    for index in range(1, count + 1):
        if layered and total is not None:
            size = share + int(index <= remainder)
            # Each MN owns a distinct contiguous range of subscription IDs.
            verified += sync(index, size, receiver, offset=verified)
        else:
            verified += sync(index, total, receiver)
    print(f"Total across {count} MNs: {verified}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, choices=(1, 2, 4), default=1)
    parser.add_argument("--subs", type=int, help="target per MN or layered total; omit to inspect")
    parser.add_argument("--layered", action="store_true",
                        help="divide --subs across the selected MNs using distinct IDs")
    parser.add_argument("--nu", default=os.getenv("RECEIVER_NU"))
    args = parser.parse_args()
    if args.subs is not None and not 0 <= args.subs <= 500:
        parser.error("--subs must be 0..500")
    if args.subs:
        target = urlsplit(args.nu or "")
        if target.scheme not in ("http", "https") or not target.hostname or target.query or target.fragment:
            parser.error("Provide a receiver base URL via --nu or RECEIVER_NU")
    deploy(args.count, args.subs, args.nu, args.layered)
