"""在專題 MN 建立量測資源。於 Ubuntu VM 執行。"""

import argparse
from pathlib import Path

import requests


WRITER = "CPERF_WRITER"


def setting(index, name):
    config = Path(__file__).resolve().parents[1] / f"runtime/mn{index}/configuration/config.ini"
    for line in config.read_text(encoding="latin-1").splitlines():
        if line.startswith(f"org.eclipse.om2m.{name}="):
            return line.split("=", 1)[1].replace(r"\:", ":")
    raise ValueError(f"{config} 缺少 {name}")


def admin_origin(index):
    return setting(index, "adminRequestingEntity")


def request(url, origin, ty=None, payload=None):
    headers = {"X-M2M-Origin": origin, "Accept": "application/json"}
    if ty is not None:
        headers["Content-Type"] = f"application/json;ty={ty}"
    return requests.request("POST" if ty else "GET", url, headers=headers,
                            json=payload, timeout=15, allow_redirects=False)


def ensure(parent, admin, kind, ty, attrs, creator=None, inherited=()):
    url = parent + "/" + attrs["rn"]
    result = request(url, admin)
    if result.status_code == 404:
        created = request(parent, creator or admin, ty, {kind: attrs})
        if created.status_code not in (200, 201, 409):
            raise RuntimeError(f"{url} 建立失敗 HTTP {created.status_code}")
        result = request(url, admin)
    result.raise_for_status()
    resource = result.json()[kind]
    for key in attrs:
        if key == "acpi":
            actual = set(resource.get(key, []))
            required = set(attrs[key])
            if required <= actual <= required.union(inherited):
                continue
        if resource.get(key) != attrs[key]:
            raise ValueError(f"{url} 的 {key} 不符合預期，請先檢查既有資源")
    print(url, resource["ri"])
    return resource


def setup(index):
    base = f"http://127.0.0.1:829{index}/~/perf-mn{index}/perf-name{index}"
    admin = admin_origin(index)
    root = request(base, admin)
    root.raise_for_status()
    if root.json()["m2m:cb"]["csi"] != f"perf-mn{index}":
        raise ValueError(f"MN 身分不符：{base}")

    manager = {"acor": [admin], "acop": 63}
    writer = {"acor": [WRITER], "acop": 1}
    policy = ensure(base, admin, "m2m:acp", 1, {
        "rn": "PERF_ACP", "pv": {"acr": [manager, writer]},
        "pvs": {"acr": [manager]},
    })
    acpi = [policy["ri"]]
    ae = ensure(base, admin, "m2m:ae", 2, {
        "rn": "PERF_WRITER", "api": "Nperf.writer", "rr": False, "acpi": acpi,
    }, creator=WRITER, inherited=root.json()["m2m:cb"]["acpi"])
    if ae["aei"] != WRITER:
        raise ValueError("AE 身分不符")
    ensure(base + "/PERF_WRITER", admin, "m2m:cnt", 3, {
        "rn": "DATA", "mni": 100, "acpi": acpi,
    }, inherited=ae["acpi"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, choices=(1, 2, 4), default=1)
    args = parser.parse_args()
    for index in range(1, args.count + 1):
        setup(index)
