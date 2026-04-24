# MicroPython for Zed

Work with MicroPython devices (ESP32 family, RP2040/Pico, Pyboard, micro:bit,
CircuitPython boards) from inside [Zed](https://zed.dev). The extension auto-
detects a connected board over USB and exposes it to Zed's AI assistant via
the Model Context Protocol (MCP).

Think of it as a small, AI-native slice of Thonny: list files on the board,
read and edit them, run code, reset — but driven through the Zed assistant
rather than a dedicated UI pane.

## Why MCP and not a custom panel?

Zed's extension API (as of `zed_extension_api` 0.7) is WASM with no hooks for
custom UI. It does expose language servers, slash commands, debug adapters,
and **context servers (MCP)**. MCP is the right seam here: tools the
assistant can call are far more flexible than a fixed REPL pane, and they
compose — "read `main.py`, fix the traceback, push it back, run it" is a
single prompt.

## Install

### 1. Install the Python bridge

```sh
pip3 install --user "mcp>=1.0" pyserial mpremote
```

On macOS/Homebrew Python 3.11+ you may need `--break-system-packages`:

```sh
pip3 install --user --break-system-packages "mcp>=1.0" pyserial mpremote
```

Confirm:

```sh
python3 -c "import mcp, serial" && mpremote --help >/dev/null && echo OK
```

### 2. Install the Zed extension (dev mode)

```sh
git clone https://github.com/adamragac/micropython-zed
# or just point Zed at this directory
```

In Zed: open the command palette (`cmd-shift-p`) → `zed: extensions` → click
**Install Dev Extension** → pick the `micropython-zed` directory. Zed
compiles the WASM and registers the context server.

### 3. Configure (optional)

Open the Zed assistant settings and find the **MicroPython** context server.
Defaults work for most setups; override only if needed:

```jsonc
{
  "python_path": "python3",       // interpreter with mcp/pyserial/mpremote
  "default_port": null,            // e.g. "/dev/cu.usbmodem1101", "COM3"
  "baudrate": 115200
}
```

Set `python_path` to the interpreter where you installed the deps — on macOS
that's usually `/opt/homebrew/bin/python3`.

## Tools exposed to the assistant

| Tool | What it does |
|---|---|
| `list_devices` | Scan USB serial ports; flag MicroPython-capable boards |
| `device_info` | `sys.implementation`, platform, free RAM, CPU freq, `os.uname()` |
| `list_files` | `ls` a path on the device |
| `read_file` | Read a file from the device |
| `write_file` | Overwrite a file on the device |
| `delete_file` | Remove a file |
| `mkdir` / `rmdir` | Directory ops |
| `run_code` | Exec Python on the device, stream stdout/stderr back |
| `run_file` | Run a local `.py` on the device (`mpremote run`) |
| `push_file` | Copy a local file into the device's flash |
| `push_dir` | Recursively copy a local directory into the device's flash |
| `reset` | Soft or hard reset |

Every file/exec tool takes an optional `port` argument. Omit it to use the
auto-detected port (or `default_port` if set).

### Mount vs. push — two ways to iterate

- **Mount (live, no flash writes)** — `run_file` and `run_code` accept a
  `mount_dir` argument. The extension runs `mpremote mount <dir> run …`,
  which exposes your local directory at `/remote` on the device (and makes
  it the CWD). Imports resolve against the mount, so multi-file projects
  work without copying anything. Nothing persists across resets. Perfect
  for tight edit-run loops — you edit locally in Zed, hit run, the board
  sees the change immediately.
- **Push (commit to flash)** — `push_file` / `push_dir` copy to the
  device's actual filesystem. Use this when the code is stable and you
  want it to survive resets / run as `boot.py` / `main.py`.

A common workflow the assistant can drive for you:

> "Mount this project on the board and run main.py. If it works, push
> main.py and helper.py to the device flash."

## Try it

With a board plugged in, ask the assistant:

> List my connected MicroPython devices, then show me what's on the board's
> filesystem.

Or:

> Write a `blink.py` to the board that flashes GPIO 2 at 1 Hz, then run it.

## Troubleshooting

- **"failed to access /dev/cu.usbmodem..."** — another program has the port
  open. Close Thonny, `screen`, `minicom`, Arduino IDE, or `mpremote repl`.
  On macOS: `lsof /dev/cu.usbmodem*` shows the holder.
- **"No USB serial device detected"** — the board isn't enumerating. Try a
  different cable (data, not charge-only), replug, or press the BOOT/RESET
  buttons.
- **Wrong Python picked up** — set `python_path` to the interpreter that has
  `mcp`, `pyserial`, `mpremote` installed. `which python3` to find it.
- **Multiple boards plugged in** — the extension refuses to guess. Set
  `default_port` or pass `port` in the tool call.

## Architecture

```
┌──────────────────┐    MCP stdio      ┌────────────────────┐
│  Zed assistant   │ ───── JSON-RPC ─▶ │  server/server.py  │
│  (WASM ext)      │ ◀──── tool call ─ │  (Python)          │
└──────────────────┘                    └─────────┬──────────┘
                                                  │ subprocess
                                                  ▼
                                          ┌───────────────┐
                                          │   mpremote    │
                                          └───────┬───────┘
                                                  │ serial
                                                  ▼
                                         ┌────────────────┐
                                         │ MicroPython    │
                                         │ device (USB)   │
                                         └────────────────┘
```

The WASM extension's only job is to spawn `server/server.py` with the right
env and return the `Command` to Zed. All device work happens in Python.

## Development

```sh
# build the wasm
rustup target add wasm32-wasip1
cargo build --target wasm32-wasip1 --release

# drive the MCP server directly (no Zed required)
python3 server/_smoke_test.py
```

The smoke test speaks the MCP protocol over stdio and exercises
`initialize`, `tools/list`, `list_devices`, `device_info`, `list_files`, and
`run_code`. Great for iterating on the server without reloading Zed.

## License

Apache-2.0.
