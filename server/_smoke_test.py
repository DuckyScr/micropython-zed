"""End-to-end smoke test: drives server.py over stdio as an MCP client would."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent
SERVER = HERE / "server.py"


def _fmt(msg: dict) -> bytes:
    return (json.dumps(msg) + "\n").encode()


def _read_msg(proc: subprocess.Popen, timeout: float = 10.0) -> dict | None:
    """Read one line-delimited JSON message from the server's stdout."""
    line = proc.stdout.readline()  # type: ignore[union-attr]
    if not line:
        return None
    return json.loads(line.decode("utf-8"))


def request(proc: subprocess.Popen, method: str, params: dict | None = None, *, rpc_id: int) -> dict:
    msg = {"jsonrpc": "2.0", "id": rpc_id, "method": method}
    if params is not None:
        msg["params"] = params
    proc.stdin.write(_fmt(msg))  # type: ignore[union-attr]
    proc.stdin.flush()  # type: ignore[union-attr]
    while True:
        resp = _read_msg(proc)
        if resp is None:
            raise RuntimeError(f"server closed stdout before response to {method}")
        # skip notifications / other messages
        if resp.get("id") == rpc_id:
            return resp


def notify(proc: subprocess.Popen, method: str, params: dict | None = None) -> None:
    msg = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        msg["params"] = params
    proc.stdin.write(_fmt(msg))  # type: ignore[union-attr]
    proc.stdin.flush()  # type: ignore[union-attr]


def main() -> int:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-u", str(SERVER)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    try:
        # 1. initialize
        init = request(
            proc,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "smoke-test", "version": "0.0.0"},
            },
            rpc_id=1,
        )
        print("initialize:", json.dumps(init.get("result", {}).get("serverInfo", {})))

        notify(proc, "notifications/initialized")

        # 2. tools/list
        tools = request(proc, "tools/list", {}, rpc_id=2)
        names = [t["name"] for t in tools["result"]["tools"]]
        print(f"tools ({len(names)}):", ", ".join(names))

        # 3. list_devices — works without any live board
        ldev = request(
            proc,
            "tools/call",
            {"name": "list_devices", "arguments": {}},
            rpc_id=3,
        )
        print("\n--- list_devices ---")
        for c in ldev["result"]["content"]:
            print(c["text"])

        # 4. device_info — real USB round-trip (may fail if port is busy)
        dinfo = request(
            proc,
            "tools/call",
            {"name": "device_info", "arguments": {}},
            rpc_id=4,
        )
        print("\n--- device_info ---")
        for c in dinfo["result"]["content"]:
            print(c["text"])

        # 5. list_files on the device root
        lf = request(
            proc,
            "tools/call",
            {"name": "list_files", "arguments": {"path": "/"}},
            rpc_id=5,
        )
        print("\n--- list_files / ---")
        for c in lf["result"]["content"]:
            print(c["text"])

        # 6. run_code: trivial expression
        rc = request(
            proc,
            "tools/call",
            {"name": "run_code", "arguments": {"code": "print(2+40)"}},
            rpc_id=6,
        )
        print("\n--- run_code(print(2+40)) ---")
        for c in rc["result"]["content"]:
            print(c["text"])

    finally:
        try:
            proc.stdin.close()  # type: ignore[union-attr]
        except Exception:
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")  # type: ignore[union-attr]
        if stderr.strip():
            print("\n--- server stderr ---\n" + stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
