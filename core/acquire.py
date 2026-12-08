"""
core/acquire.py
Pembaca data serial dari ESP32 + auto-deteksi port.
Format tiap baris yang dikirim ESP32:  ecg,jx,jy,jsw,btn
  ecg : nilai ADC 12-bit (0..4095); -1 = elektroda lepas
  jx  : joystick sumbu X (0..4095, tengah ~2048)
  jy  : joystick sumbu Y (0..4095, tengah ~2048)
  jsw : tombol joystick (0/1)
  btn : tombol OK       (0/1)

Tahan banting: kalau pyserial belum terpasang atau tak ada port,
aplikasi tetap jalan (tinggal tidak ada data).
"""

import time

# kata kunci chip USB-UART yang lazim pada board ESP32 (CP2102 di DevKitC, dll)
_LIKELY = ("cp210", "ch340", "ch910", "ft232", "silicon labs",
           "wch", "usb-serial", "usb serial", "uart", "esp32")


def list_ports():
    """Daftar port serial yang ada. Kosong kalau pyserial belum ada."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    return list(list_ports.comports())


def _looks_like_esp(port_info):
    s = " ".join([port_info.description or "", port_info.manufacturer or "",
                  port_info.hwid or ""]).lower()
    return any(k in s for k in _LIKELY)


def find_port(baud=115200, probe=True):
    """Cari port ESP32 otomatis.
    probe=True: buka tiap kandidat dan cek apakah datanya berformat
    'ecg,jx,jy,jsw,btn' (5 angka). Kembalikan nama port atau None."""
    ports = list_ports()
    if not ports:
        return None
    # dahulukan port yang deskripsinya cocok chip USB-UART
    cand = sorted(ports, key=lambda p: 0 if _looks_like_esp(p) else 1)

    if not probe:
        return cand[0].device

    try:
        import serial
    except ImportError:
        return None

    for p in cand:
        try:
            with serial.Serial(p.device, baud, timeout=0.2) as sp:
                sp.reset_input_buffer()
                deadline = time.time() + 1.5          # maks 1,5 dtk per port
                while time.time() < deadline:
                    parts = sp.readline().split(b",")
                    if len(parts) >= 5:
                        try:
                            [int(x) for x in parts[:5]]
                            return p.device            # format cocok -> ini dia
                        except ValueError:
                            continue
        except Exception:
            continue

    # tak ada yang lolos probe -> pakai kandidat chip USB-UART pertama (kalau ada)
    for p in cand:
        if _looks_like_esp(p):
            return p.device
    return None


class SerialECG:
    def __init__(self, port="auto", baud=115200, timeout=0.05):
        self.port = port          # "auto" = deteksi otomatis
        self.baud = baud
        self.timeout = timeout
        self.ser = None
        self.error = ""

    def open(self):
        """Buka port (deteksi otomatis bila port='auto'). True kalau berhasil."""
        try:
            import serial
        except ImportError:
            self.error = "pyserial belum terpasang (pip install pyserial)"
            return False

        port = self.port
        if port in (None, "", "auto", "AUTO"):
            port = find_port(self.baud, probe=True)
            if not port:
                self.error = "ESP32 tidak terdeteksi (cek kabel USB / tutup Serial Monitor)"
                return False
            self.port = port

        try:
            self.ser = serial.Serial(port, self.baud, timeout=self.timeout)
            self.error = ""
            return True
        except Exception as e:
            self.ser = None
            self.error = "gagal buka %s: %s" % (port, e)
            return False

    def is_open(self):
        return self.ser is not None and getattr(self.ser, "is_open", False)

    def close(self):
        try:
            if self.is_open():
                self.ser.close()
        except Exception:
            pass
        self.ser = None

    def read_all(self):
        """Baca semua baris tersedia (non-blocking).
        Kembalikan list of dict: {ecg, jx, jy, jsw, btn}."""
        out = []
        if not self.is_open():
            return out
        try:
            while self.ser.in_waiting:
                parts = self.ser.readline().split(b",")
                if len(parts) < 5:
                    continue
                try:
                    ecg, jx, jy, jsw, btn = (int(p) for p in parts[:5])
                except ValueError:
                    continue
                out.append({"ecg": ecg, "jx": jx, "jy": jy,
                            "jsw": jsw, "btn": btn})
        except Exception as e:
            self.error = "koneksi terputus: %s" % e
            self.close()
        return out
