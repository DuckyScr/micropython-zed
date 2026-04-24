# MicroPython for Zed

This extension lets the Zed AI assistant talk to a MicroPython device (ESP32,
RP2040/Pico, Pyboard, micro:bit, etc.) connected over USB.

## Prerequisites

Install the Python bridge the extension uses:

```sh
pip3 install --user "mcp>=1.0" pyserial mpremote
```

Verify `python3` and `mpremote` are on your `$PATH`:

```sh
python3 --version
mpremote --help
```

## Settings

- **python_path** — absolute or `$PATH`-resolvable path to a Python 3
  interpreter with the deps above. Defaults to `python3`.
- **default_port** — serial port to use by default (e.g.
  `/dev/cu.usbmodem1101`, `COM3`). Leave unset to auto-detect.
- **baudrate** — serial baud rate. Defaults to `115200`.

## What you get

The assistant gains these tools (via MCP):

- `list_devices` — scan USB serial ports and flag MicroPython-capable boards
- `device_info` — uname, platform, free memory
- `list_files`, `read_file`, `write_file`, `delete_file`, `mkdir`, `rmdir`
- `run_code` — exec Python on the device
- `run_file` — run a local `.py` on the device
- `reset` — soft or hard reset

## Troubleshooting

- **Port busy**: close Thonny / screen / minicom / arduino-cli before using
  the extension. Only one process can hold the serial port.
- **No device detected**: unplug/replug; confirm the board enumerates with
  `ls /dev/cu.usb*` (macOS) or Device Manager (Windows).
- **Wrong Python**: set `python_path` to the interpreter where you installed
  `mcp` + `mpremote` (e.g. `/opt/homebrew/bin/python3`).
