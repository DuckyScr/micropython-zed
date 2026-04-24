"""MicroPython MCP server.

Exposes MCP tools that talk to a USB-connected MicroPython device via
`mpremote`. Invoked as an MCP context server by the Zed extension
(see ../src/lib.rs).

Runtime deps (pip): mcp, pyserial, mpremote
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Any

import serial.tools.list_ports
from mcp.server import Server
from mcp.server.stdio import stdio_server
import mcp.types as types


# USB vendor IDs for boards that commonly run MicroPython. Not exhaustive,
# and not used to *exclude* — unknown VIDs still show up in list_devices,
# they just aren't flagged as likely MicroPython.
KNOWN_VIDS: dict[int, str] = {
    0x303A: "Espressif ESP32 family (S2/S3/C3/C6 native USB)",
    0x2E8A: "Raspberry Pi (Pico / Pico W / Pico 2)",
    0x10C4: "Silicon Labs CP210x (ESP32/ESP8266 dev boards)",
    0x1A86: "WCH CH340/CH341 (ESP8266 clones, cheap ESP32)",
    0x0403: "FTDI USB-serial (generic)",
    0x0D28: "BBC micro:bit",
    0xF055: "MicroPython pyboard (old USB VID)",
    0x0483: "STMicroelectronics (Pyboard-class STM32)",
    0x04D8: "Microchip (WiPy / CircuitPython)",
    0x239A: "Adafruit (CircuitPython-first, often MP-compatible)",
    0x16C0: "Van Ooijen Technische Informatica (Teensy-class)",
}

DEFAULT_BAUDRATE = int(os.environ.get("MPY_BAUDRATE", "115200"))
DEFAULT_PORT_ENV = os.environ.get("MPY_DEFAULT_PORT") or None


# ─── Port discovery ──────────────────────────────────────────────────────


@dataclass
class PortInfo:
    device: str
    vid: int | None
    pid: int | None
    manufacturer: str | None
    description: str | None
    serial_number: str | None

    @property
    def likely_micropython(self) -> bool:
        return self.vid in KNOWN_VIDS

    @property
    def label(self) -> str:
        if self.vid in KNOWN_VIDS:
            return KNOWN_VIDS[self.vid]
        return self.description or "(unknown)"

    def to_dict(self) -> dict[str, Any]:
        return {
            "port": self.device,
            "vid": f"0x{self.vid:04x}" if self.vid is not None else None,
            "pid": f"0x{self.pid:04x}" if self.pid is not None else None,
            "manufacturer": self.manufacturer,
            "description": self.description,
            "serial_number": self.serial_number,
            "likely_micropython": self.likely_micropython,
            "label": self.label,
        }


def scan_ports() -> list[PortInfo]:
    out: list[PortInfo] = []
    for p in serial.tools.list_ports.comports():
        # Skip pure-Bluetooth and macOS debug consoles — they're never MP.
        if any(junk in p.device for junk in ("Bluetooth", "debug-console")):
            continue
        out.append(
            PortInfo(
                device=p.device,
                vid=p.vid,
                pid=p.pid,
                manufacturer=p.manufacturer,
                description=p.description,
                serial_number=p.serial_number,
            )
        )
    return out


def autodetect_port() -> str:
    likely = [p for p in scan_ports() if p.likely_micropython]
    if not likely:
        # Fall back to any non-junk USB-serial; single-candidate is safe.
        likely = [p for p in scan_ports() if p.device.startswith(("/dev/cu.usb", "/dev/ttyUSB", "/dev/ttyACM", "COM"))]
    if not likely:
        raise RuntimeError(
            "No USB serial device detected. Plug in a MicroPython board or "
            "set `default_port` in the extension settings."
        )
    if len(likely) > 1:
        names = ", ".join(p.device for p in likely)
        raise RuntimeError(
            f"Multiple candidate devices found: {names}. "
            "Set `default_port` or pass `port` explicitly."
        )
    return likely[0].device


def resolve_port(explicit: str | None) -> str:
    if explicit:
        return explicit
    if DEFAULT_PORT_ENV:
        return DEFAULT_PORT_ENV
    return autodetect_port()


# ─── mpremote wrapper ────────────────────────────────────────────────────


class MpremoteError(RuntimeError):
    pass


def _find_mpremote() -> str:
    path = shutil.which("mpremote")
    if path:
        return path
    # Fall back to `python -m mpremote` using the same interpreter.
    return ""


def mpremote(port: str, *args: str, timeout: float = 30.0) -> tuple[int, str, str]:
    """Run `mpremote connect <port> <args...>` and capture output."""
    mp = _find_mpremote()
    if mp:
        cmd = [mp, "connect", port, *args]
    else:
        cmd = [sys.executable, "-m", "mpremote", "connect", port, *args]
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            text=False,
        )
    except FileNotFoundError as e:
        raise MpremoteError(
            "`mpremote` is not installed. Run: pip3 install --user mpremote"
        ) from e
    except subprocess.TimeoutExpired:
        return 124, "", f"mpremote timed out after {timeout}s (port {port})"
    return (
        r.returncode,
        r.stdout.decode("utf-8", errors="replace"),
        r.stderr.decode("utf-8", errors="replace"),
    )


def _fail(msg: str) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=f"ERROR: {msg}")]


def _ok(msg: str) -> list[types.TextContent]:
    return [types.TextContent(type="text", text=msg)]


# ─── MCP server ──────────────────────────────────────────────────────────

server: Server = Server("micropython")


@server.list_tools()
async def _list_tools() -> list[types.Tool]:
    port_prop = {
        "type": "string",
        "description": "Serial port (e.g. /dev/cu.usbmodem1101). Omit to auto-detect.",
    }
    return [
        types.Tool(
            name="list_devices",
            description=(
                "Scan USB serial ports and return every candidate, flagging "
                "which ones look like MicroPython-capable boards. Use this "
                "first to discover what's connected."
            ),
            inputSchema={"type": "object", "properties": {}},
        ),
        types.Tool(
            name="device_info",
            description="Query the device for sys.implementation, platform, free memory, and CPU frequency.",
            inputSchema={"type": "object", "properties": {"port": port_prop}},
        ),
        types.Tool(
            name="list_files",
            description="List files and directories on the device at `path` (default `/`).",
            inputSchema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "default": "/"},
                    "port": port_prop,
                },
            },
        ),
        types.Tool(
            name="read_file",
            description="Read a UTF-8 text file from the device.",
            inputSchema={
                "type": "object",
                "required": ["path"],
                "properties": {"path": {"type": "string"}, "port": port_prop},
            },
        ),
        types.Tool(
            name="write_file",
            description="Create or overwrite a file on the device with the given text content.",
            inputSchema={
                "type": "object",
                "required": ["path", "content"],
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                    "port": port_prop,
                },
            },
        ),
        types.Tool(
            name="delete_file",
            description="Delete a file on the device.",
            inputSchema={
                "type": "object",
                "required": ["path"],
                "properties": {"path": {"type": "string"}, "port": port_prop},
            },
        ),
        types.Tool(
            name="mkdir",
            description="Create a directory on the device.",
            inputSchema={
                "type": "object",
                "required": ["path"],
                "properties": {"path": {"type": "string"}, "port": port_prop},
            },
        ),
        types.Tool(
            name="rmdir",
            description="Remove an empty directory on the device.",
            inputSchema={
                "type": "object",
                "required": ["path"],
                "properties": {"path": {"type": "string"}, "port": port_prop},
            },
        ),
        types.Tool(
            name="run_code",
            description=(
                "Execute MicroPython source on the device and return stdout + stderr. "
                "Pass `mount_dir` to expose a local directory as /remote on the device "
                "for the duration of the run, so imports from that dir work live."
            ),
            inputSchema={
                "type": "object",
                "required": ["code"],
                "properties": {
                    "code": {"type": "string"},
                    "mount_dir": {
                        "type": "string",
                        "description": "Local directory to mount at /remote on the device (live; not copied to flash).",
                    },
                    "port": port_prop,
                },
            },
        ),
        types.Tool(
            name="run_file",
            description=(
                "Run a local .py file on the device. Pass `mount_dir` to also mount a "
                "local directory at /remote for the duration of the run — good for "
                "multi-file projects where the script imports siblings. This does NOT "
                "write to device flash; use `push_file`/`push_dir` for that."
            ),
            inputSchema={
                "type": "object",
                "required": ["path"],
                "properties": {
                    "path": {"type": "string"},
                    "mount_dir": {
                        "type": "string",
                        "description": "Local directory to mount at /remote during execution.",
                    },
                    "port": port_prop,
                },
            },
        ),
        types.Tool(
            name="push_file",
            description=(
                "Copy a local file to a path on the device's flash. Use this (not "
                "write_file) when you have a local path and don't want to pipe the "
                "whole content through the assistant."
            ),
            inputSchema={
                "type": "object",
                "required": ["local_path", "device_path"],
                "properties": {
                    "local_path": {"type": "string"},
                    "device_path": {"type": "string", "description": "Absolute path on the device, e.g. /main.py"},
                    "port": port_prop,
                },
            },
        ),
        types.Tool(
            name="push_dir",
            description=(
                "Recursively copy a local directory to the device's flash. The directory "
                "itself is created at `device_path`."
            ),
            inputSchema={
                "type": "object",
                "required": ["local_path", "device_path"],
                "properties": {
                    "local_path": {"type": "string"},
                    "device_path": {"type": "string", "description": "Target parent path on the device, e.g. /"},
                    "port": port_prop,
                },
            },
        ),
        types.Tool(
            name="reset",
            description="Reset the device. `mode` is 'soft' (default, REPL-level) or 'hard' (machine.reset).",
            inputSchema={
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["soft", "hard"], "default": "soft"},
                    "port": port_prop,
                },
            },
        ),
    ]


@server.call_tool()
async def _call_tool(name: str, arguments: dict[str, Any]) -> list[types.TextContent]:
    arguments = arguments or {}
    try:
        if name == "list_devices":
            ports = [p.to_dict() for p in scan_ports()]
            if not ports:
                return _ok("No USB serial devices found.")
            return _ok(json.dumps(ports, indent=2))

        # Every remaining tool needs a resolved port.
        port = resolve_port(arguments.get("port"))

        if name == "device_info":
            code = (
                "import sys,gc,os\n"
                "d={'platform':sys.platform,'version':sys.version,"
                "'implementation':str(sys.implementation),"
                "'free_mem':gc.mem_free(),'alloc_mem':gc.mem_alloc()}\n"
                "try:\n import machine\n d['freq']=machine.freq()\nexcept Exception as e: d['freq']=None\n"
                "try: d['uname']=str(os.uname())\nexcept Exception: pass\n"
                "print(d)\n"
            )
            rc, out, err = mpremote(port, "exec", code)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(f"port: {port}\n{out.strip()}")

        if name == "list_files":
            path = arguments.get("path") or "/"
            rc, out, err = mpremote(port, "fs", "ls", path)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(out.strip() or f"(empty) {path}")

        if name == "read_file":
            path = arguments["path"]
            rc, out, err = mpremote(port, "fs", "cat", path)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(out)

        if name == "write_file":
            path = arguments["path"]
            content = arguments["content"]
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", suffix=".mpy_upload", delete=False
            ) as f:
                f.write(content)
                tmp = f.name
            try:
                remote = path if path.startswith(":") else f":{path}"
                rc, out, err = mpremote(port, "fs", "cp", tmp, remote)
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(f"wrote {len(content)} bytes → {port}:{path}")

        if name == "delete_file":
            path = arguments["path"]
            rc, out, err = mpremote(port, "fs", "rm", path)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(f"deleted {path}")

        if name == "mkdir":
            path = arguments["path"]
            rc, out, err = mpremote(port, "fs", "mkdir", path)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(f"mkdir {path}")

        if name == "rmdir":
            path = arguments["path"]
            rc, out, err = mpremote(port, "fs", "rmdir", path)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(f"rmdir {path}")

        if name == "run_code":
            code = arguments["code"]
            mount_dir = arguments.get("mount_dir")
            chain = []
            if mount_dir:
                chain += ["mount", os.path.abspath(os.path.expanduser(mount_dir))]
            chain += ["exec", code]
            rc, out, err = mpremote(port, *chain, timeout=120)
            body = out or ""
            if err:
                # mpremote writes its mount-banner to stderr; treat it as info noise
                body += ("\n" if body and not body.endswith("\n") else "") + err
            if rc != 0 and not body.strip():
                body = f"(exit {rc})"
            return _ok(body.rstrip() or "(no output)")

        if name == "run_file":
            mount_dir = arguments.get("mount_dir")
            local = os.path.abspath(os.path.expanduser(arguments["path"]))
            if not os.path.exists(local):
                return _fail(f"local file not found: {local}")
            chain = []
            if mount_dir:
                chain += ["mount", os.path.abspath(os.path.expanduser(mount_dir))]
            chain += ["run", local]
            rc, out, err = mpremote(port, *chain, timeout=180)
            body = out or ""
            if err:
                body += ("\n" if body and not body.endswith("\n") else "") + err
            if rc != 0 and not body.strip():
                body = f"(exit {rc})"
            return _ok(body.rstrip() or "(no output)")

        if name == "push_file":
            local = os.path.abspath(os.path.expanduser(arguments["local_path"]))
            device = arguments["device_path"]
            if not os.path.isfile(local):
                return _fail(f"not a file: {local}")
            remote = device if device.startswith(":") else f":{device}"
            rc, out, err = mpremote(port, "fs", "cp", local, remote, timeout=60)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            size = os.path.getsize(local)
            return _ok(f"pushed {local} → {port}:{device} ({size} bytes)")

        if name == "push_dir":
            local = os.path.abspath(os.path.expanduser(arguments["local_path"]))
            device = arguments["device_path"]
            if not os.path.isdir(local):
                return _fail(f"not a directory: {local}")
            remote = device if device.startswith(":") else f":{device}"
            rc, out, err = mpremote(port, "fs", "cp", "-r", local, remote, timeout=180)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(f"pushed dir {local} → {port}:{device}\n{out.strip()}")

        if name == "reset":
            mode = (arguments.get("mode") or "soft").lower()
            cmd = "soft-reset" if mode == "soft" else "reset"
            rc, out, err = mpremote(port, cmd, timeout=10)
            if rc != 0:
                return _fail((err or out).strip() or f"exit {rc}")
            return _ok(f"{mode} reset → {port}")

        return _fail(f"unknown tool: {name}")

    except MpremoteError as e:
        return _fail(str(e))
    except RuntimeError as e:
        return _fail(str(e))
    except Exception as e:  # noqa: BLE001 — last-resort catch for MCP stability
        return _fail(f"{type(e).__name__}: {e}")


async def main() -> None:
    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
