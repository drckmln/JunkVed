"""Request/reply UART link. Never retry a motor or servo command automatically."""

import json
import math
import time
import uuid


class HardwareFault(RuntimeError):
    pass


class ESP32Link:
    def __init__(self, port, baud, *, serial_conn=None):
        if serial_conn is None:
            import serial
            serial_conn = serial.Serial(port, baud, timeout=0.15, write_timeout=1)
        self.serial = serial_conn

    def request(self, cmd, expected, *, timeout=4, **args):
        request_id = uuid.uuid4().hex[:12]
        packet = json.dumps({"cmd": cmd, "id": request_id, **args}).encode("ascii") + b"\n"
        try:
            if self.serial.write(packet) != len(packet):
                raise HardwareFault(f"ESP32 incomplete write for {cmd}")
            deadline = time.monotonic() + timeout
            buffer = b""
            while time.monotonic() < deadline:
                frame = self.serial.read_until(b"\n", size=512)
                buffer += frame
                if len(buffer) > 1024:
                    buffer = b""
                    continue
                if not buffer.endswith(b"\n"):
                    continue
                raw, buffer = buffer, b""
                try:
                    reply = json.loads(raw)
                except (UnicodeError, ValueError):
                    continue
                if not isinstance(reply, dict) or reply.get("id") != request_id:
                    continue
                if reply.get("event") == "ERROR":
                    raise HardwareFault(f"ESP32 {cmd}: {reply.get('msg', 'command failed')}")
                if reply.get("event") != expected:
                    raise HardwareFault(f"ESP32 unexpected reply to {cmd}: {reply.get('event')}")
                return reply
        except OSError as exc:
            raise HardwareFault(f"ESP32 connection failed during {cmd}: {exc}") from exc
        raise HardwareFault(f"ESP32 timed out during {cmd}")

    def number(self, cmd, expected, field):
        value = self.request(cmd, expected).get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise HardwareFault(f"Invalid ESP32 reading: {field}")
        return float(value)

    def close(self):
        self.serial.close()
