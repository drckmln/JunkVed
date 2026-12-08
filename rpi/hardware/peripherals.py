"""QCitizen scanner and ESC/POS receipt transports for the Raspberry Pi."""

import select
import time
import unicodedata


def scan_id(value):
    value = value.strip()
    return value if 1 <= len(value) <= 128 and value.isascii() and value.isprintable() else None


class SerialQRScanner:
    def __init__(self, port, baud):
        import serial
        self.conn = serial.Serial(port, baud, timeout=0.25)
        self.pending = bytearray()

    def scan(self):
        self.pending.extend(self.conn.read_until(b"\n", size=256))
        if len(self.pending) > 256:
            self.pending.clear()
            return None
        if not self.pending.endswith(b"\n"):
            return None
        result = scan_id(self.pending.decode("ascii", errors="replace"))
        self.pending.clear()
        return result

    def close(self):
        self.conn.close()


class HIDQRScanner:
    """Read the dedicated Linux HID scanner without depending on window focus."""

    def __init__(self, path):
        from evdev import InputDevice, ecodes
        self.device = InputDevice(path)
        self.keys = ecodes
        self.buffer = ""
        self.shift = set()
        self.last_key = 0.0
        try:
            self.device.grab()
        except OSError:
            self.device.close()
            raise

    def scan(self):
        if not select.select([self.device], [], [], 0.25)[0]:
            return None
        scanned = None
        for event in self.device.read():
            if event.type != self.keys.EV_KEY:
                continue
            key = self.keys.KEY.get(event.code, "")
            if key in ("KEY_LEFTSHIFT", "KEY_RIGHTSHIFT"):
                if event.value:
                    self.shift.add(key)
                else:
                    self.shift.discard(key)
            elif event.value == 1 and isinstance(key, str):
                now = time.monotonic()
                if now - self.last_key > 1:
                    self.buffer = ""
                self.last_key = now
                if key in ("KEY_ENTER", "KEY_KPENTER"):
                    scanned = scan_id(self.buffer) or scanned
                    self.buffer = ""
                    continue
                name = key.removeprefix("KEY_")
                pairs = {"MINUS": "-_", "DOT": ".>", "SLASH": "/?", "SPACE": "  ",
                         "EQUAL": "=+", "COMMA": ",<", "SEMICOLON": ";:", "BACKSLASH": "\\|"}
                if len(name) == 1 and name.isalpha():
                    self.buffer += name if self.shift else name.lower()
                elif len(name) == 1 and name.isdigit():
                    self.buffer += ")!@#$%^&*("[int(name)] if self.shift else name
                elif name in pairs:
                    self.buffer += pairs[name][bool(self.shift)]
                else:
                    self.buffer += "\0"  # Don't look up a partially decoded ID.
                if len(self.buffer) > 128:
                    self.buffer = "\0"
        return scanned

    def close(self):
        self.device.close()


class PiCameraCapture:
    def __init__(self, width, height):
        from picamera2 import Picamera2
        self.camera = Picamera2()
        try:
            # Picamera2's RGB888 layout is BGR in the captured NumPy array.
            self.camera.configure(self.camera.create_video_configuration(
                main={"size": (width, height), "format": "RGB888"}
            ))
            self.camera.start()
        except Exception:
            self.camera.close()
            raise

    def read(self):
        return True, self.camera.capture_array("main")

    def release(self):
        self.camera.close()


def print_escpos_receipt(data, *, device, serial_port, baud):
    from escpos.printer import File, Serial
    printer = File(device, auto_flush=False) if device else Serial(
        devfile=serial_port, baudrate=baud, timeout=2
    )
    # Use the printer's default character table; not all 58 mm printers support Unicode.
    plain = unicodedata.normalize("NFKD", data["citizen_name"]).encode("ascii", "ignore").decode()
    name = "".join(char for char in plain if char.isprintable())
    label = data["bottle_category"].replace("_", " ").title().replace("Pet", "PET")
    lines = ["JUNKVEND", "MATA Compound, Brgy. Culiat", f"Machine: {data['machine_id']}",
             f"Ref: {data['reference_no']}", data["timestamp"], f"Resident: {name}",
             f"Category: {label}", f"Weight: {data['weight_g']:.1f} g",
             f"Fixed value: PHP {data['unit_value']:.2f}", f"Earned: PHP {data['credited_amount']:.2f}",
             f"Balance: PHP {data['new_balance']:.2f}", "Thank you for recycling!", "", "", ""]
    try:
        printer.text("\n".join(lines))
    finally:
        printer.close()
