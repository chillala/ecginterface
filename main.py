import sys
import time
from collections import deque

import numpy as np
import pyqtgraph as pg

from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QPushButton, QAbstractButton,
    QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QSlider,
    QTableWidget, QTableWidgetItem, QAbstractItemView, QHeaderView,
    QSizePolicy, QGroupBox
)
from PySide6.QtUiTools import QUiLoader
from PySide6.QtCore import QFile, QTimer, Qt, QObject, QEvent
from PySide6.QtGui import QShortcut, QKeySequence, QIcon

from core import ecgsyn, dsp, acquire

UI_FILE = "tab34.ui"

# ---- Konfigurasi ESP32 ----
SERIAL_PORT = "auto"
SERIAL_BAUD = 115200
FS_ESP = 250

# ---- Ikon tombol zoom (taruh file di folder icons/) ----
ZOOM_ICON = "icons/zoom.png"   # kaca pembesar
PAN_ICON = "icons/move.png"    # panah 4 arah

# gaya tombol: putih default, biru saat fokus/dipilih
PLAIN_BTN = (
    "QPushButton{background:#FFFFFF;color:#1E293B;border:1px solid #CBD5E1;"
    "border-radius:5px;padding:2px 8px;}"
    "QPushButton:focus{background:#2563EB;color:#FFFFFF;border:1px solid #1D4ED8;}"
)
SEL_BTN = ("QPushButton{background:#2563EB;color:#FFFFFF;"
           "border:1px solid #1D4ED8;border-radius:5px;}")
UNSEL_BTN = (
    "QPushButton{background:#FFFFFF;color:#1E293B;border:1px solid #CBD5E1;"
    "border-radius:5px;}"
    "QPushButton:focus{border:2px solid #1D4ED8;}"
)
ICON_BTN = (
    "QPushButton{background:#FFFFFF;border:1px solid #CBD5E1;border-radius:4px;}"
    "QPushButton:focus{background:#2563EB;border:1px solid #1D4ED8;}"
)

plots = {}     # nama wadah -> PlotWidget

STATE = {
    "mode": "nav",            # "nav" | "zoom" | "pan"
    "vb": None,               # ViewBox yang sedang dikontrol
    "last_nav": 0.0,
    "btn_prev": 1, "jsw_prev": 1,
    "running": False,         # akuisisi ECG Tab 1
    "ticks": 0,
    "live_last": 0.0,
}


# ==================================================
# GRAFIK + TOMBOL ZOOM/PAN DI POJOK
# ==================================================
class CornerButtons(QObject):
    """Menata 2 tombol (zoom, pan) di pojok kanan bawah wadah grafik,
    dan memposisikan ulang saat wadah berubah ukuran."""
    def __init__(self, cont, b_zoom, b_pan):
        super().__init__(cont)
        self.cont = cont
        self.b_zoom = b_zoom
        self.b_pan = b_pan
        cont.installEventFilter(self)
        self.reposition()

    def reposition(self):
        w, h = self.cont.width(), self.cont.height()
        sz, m = 26, 4
        self.b_pan.setGeometry(w - sz - m, h - sz - m, sz, sz)
        self.b_zoom.setGeometry(w - 2 * sz - 2 * m, h - sz - m, sz, sz)
        self.b_zoom.raise_()
        self.b_pan.raise_()

    def eventFilter(self, obj, ev):
        if ev.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.reposition()
        return False


def _corner_button(parent, icon_path, fallback):
    b = QPushButton(parent)
    ic = QIcon(icon_path)
    if not ic.isNull():
        b.setIcon(ic)
    else:
        b.setText(fallback)          # cadangan kalau file ikon tak ada
    b.setFixedSize(26, 26)
    b.setFocusPolicy(Qt.StrongFocus)
    b.setStyleSheet(ICON_BTN)
    b.setToolTip("Zoom" if fallback == "Z" else "Geser")
    return b


def add_plot(win, name):
    cont = win.findChild(QWidget, name)
    if cont is None:
        print("[warn] wadah tidak ditemukan:", name)
        return None
    if cont.layout() is None:
        cont.setLayout(QVBoxLayout())
    cont.layout().setContentsMargins(0, 0, 0, 0)
    cont.layout().setSpacing(0)

    pw = pg.PlotWidget()
    pw.setBackground("#FFFFFF")
    pw.showGrid(x=True, y=True, alpha=0.3)
    pw.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    cont.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    cont.layout().addWidget(pw, 1)
    plots[name] = pw

    vb = pw.getPlotItem().getViewBox()
    b_zoom = _corner_button(cont, ZOOM_ICON, "Z")
    b_pan = _corner_button(cont, PAN_ICON, "P")
    b_zoom._ecg_mode = "zoom"; b_zoom._ecg_vb = vb
    b_pan._ecg_mode = "pan";  b_pan._ecg_vb = vb
    cont._corner_keeper = CornerButtons(cont, b_zoom, b_pan)  # simpan referensi
    return pw


# ==================================================
# ZOOM / PAN
# ==================================================
def enter_mode(mode, vb):
    STATE["mode"] = mode
    STATE["vb"] = vb
    vb.disableAutoRange()


def exit_mode(reset=False):
    vb = STATE["vb"]
    if reset and vb is not None:
        vb.enableAutoRange()
    STATE["mode"] = "nav"
    STATE["vb"] = None


def zoom_vb(vb, factor):
    vb.scaleBy((factor, factor))


def pan_vb(vb, fx, fy):
    xr, yr = vb.viewRange()
    dx = (xr[1] - xr[0]) * 0.15 * fx
    dy = (yr[1] - yr[0]) * 0.15 * fy
    vb.translateBy(x=dx, y=dy)


# ==================================================
# NAVIGASI FOKUS (joystick)
# ==================================================
FOCUS_TYPES = (QAbstractButton, QComboBox, QLineEdit, QSpinBox,
               QDoubleSpinBox, QSlider, QTableWidget)


def focusable_widgets(tabw):
    cur = tabw.currentWidget()
    if cur is None:
        return []
    return [w for w in cur.findChildren(QWidget)
            if isinstance(w, FOCUS_TYPES)
            and w.isVisible() and w.isEnabled()
            and w.focusPolicy() != Qt.NoFocus]


def move_focus(win, tabw, forward=True):
    ws = focusable_widgets(tabw)
    if not ws:
        return
    cur = win.focusWidget()
    idx = ws.index(cur) if cur in ws else -1
    ws[(idx + (1 if forward else -1)) % len(ws)].setFocus()


def activate_focused(win):
    w = win.focusWidget()
    if w is None:
        return
    if hasattr(w, "_ecg_mode"):          # tombol zoom / pan di grafik
        enter_mode(w._ecg_mode, w._ecg_vb)
    elif isinstance(w, QComboBox):
        w.setCurrentIndex((w.currentIndex() + 1) % max(1, w.count()))
    elif isinstance(w, QAbstractButton):
        w.click()
    elif isinstance(w, QSlider):
        w.setValue(w.value() + max(1, w.singleStep()))


def handle_input(win, tabw, s):
    now = time.time()
    ok = (STATE["btn_prev"] == 1 and s["btn"] == 0) or \
         (STATE["jsw_prev"] == 1 and s["jsw"] == 0)
    STATE["btn_prev"] = s["btn"]
    STATE["jsw_prev"] = s["jsw"]
    mode = STATE["mode"]

    if mode == "zoom":
        if now - STATE["last_nav"] >= 0.25:
            if s["jy"] < 1000:
                zoom_vb(STATE["vb"], 0.8); STATE["last_nav"] = now      # zoom in
            elif s["jy"] > 3000:
                zoom_vb(STATE["vb"], 1.25); STATE["last_nav"] = now     # zoom out
            elif s["jx"] < 1000 or s["jx"] > 3000:
                exit_mode(reset=False); STATE["last_nav"] = now         # keluar, tahan view
        if ok:
            exit_mode(reset=True)                                       # keluar + full view
        return

    if mode == "pan":
        if now - STATE["last_nav"] >= 0.2:
            if s["jy"] < 1000:
                pan_vb(STATE["vb"], 0, 1); STATE["last_nav"] = now
            elif s["jy"] > 3000:
                pan_vb(STATE["vb"], 0, -1); STATE["last_nav"] = now
            elif s["jx"] < 1000:
                pan_vb(STATE["vb"], -1, 0); STATE["last_nav"] = now
            elif s["jx"] > 3000:
                pan_vb(STATE["vb"], 1, 0); STATE["last_nav"] = now
        if ok:
            exit_mode(reset=False)
        return

    # --- mode navigasi biasa ---
    if now - STATE["last_nav"] >= 0.35:
        if s["jx"] < 1000:
            tabw.setCurrentIndex(max(0, tabw.currentIndex() - 1)); STATE["last_nav"] = now
        elif s["jx"] > 3000:
            tabw.setCurrentIndex(min(tabw.count() - 1, tabw.currentIndex() + 1)); STATE["last_nav"] = now
        elif s["jy"] < 1000:
            move_focus(win, tabw, False); STATE["last_nav"] = now
        elif s["jy"] > 3000:
            move_focus(win, tabw, True); STATE["last_nav"] = now
    if ok:
        activate_focused(win)


# ==================================================
# TAB 1: LIVE MEASUREMENT
# ==================================================
def apply_live_filter(arr, mode):
    if mode.startswith("Raw"):
        return arr
    if mode == "LPF":
        return dsp.filter_signal(arr, FS_ESP, "LPF", "IIR", 0.5, 40.0, 31)
    if mode == "HPF":
        return dsp.filter_signal(arr, FS_ESP, "HPF", "IIR", 0.5, 40.0, 31)
    if mode.startswith("BPF"):
        return dsp.filter_signal(arr, FS_ESP, "BPF", "FIR", 0.5, 40.0, 31)
    if mode == "Cascade":
        return dsp.filter_signal(arr, FS_ESP, "BPF", "Cascade", 0.5, 40.0, 31)
    return arr


def setup_live(win):
    STATE["buf"] = deque([0.0] * (FS_ESP * 4), maxlen=FS_ESP * 4)
    STATE["lbl_bpm"] = win.findChild(QWidget, "label_16")
    STATE["lbl_stat"] = win.findChild(QWidget, "label_19")
    STATE["mode_combo"] = win.findChild(QWidget, "comboBox_4")
    STATE["raw_curve"] = plots["widget_2"].plot([], [], pen=pg.mkPen("#1565c0", width=1))
    STATE["filt_curve"] = plots["widget_3"].plot([], [], pen=pg.mkPen("#1d9e75", width=1))

    def start():
        STATE["running"] = True
        if not STATE["dev"].is_open():
            STATE["dev"].open()

    def stop():
        STATE["running"] = False

    for name, fn in (("pushButton_4", start), ("pushButton_5", stop)):
        w = win.findChild(QWidget, name)
        if w is not None:
            w.clicked.connect(fn)

    if STATE["mode_combo"] is not None:
        STATE["mode_combo"].currentIndexChanged.connect(lambda _=None: redraw_live())

    # tutorial singkat
    tut = win.findChild(QWidget, "textEdit_2")
    if tut is not None:
        tut.setPlainText(
            "1. Tekan START untuk mulai membaca ECG dari ESP32.\n"
            "2. Pilih Mode Filter di dropdown.\n"
            "3. Joystick: kiri/kanan ganti tab, atas/bawah pindah tombol, OK pilih.\n"
            "4. Tombol zoom di pojok grafik: OK untuk masuk mode zoom."
        )


def redraw_live():
    buf = STATE.get("buf")
    if buf is None:
        return
    arr = np.asarray(buf, float)
    arr = arr - np.mean(arr)                       # (#1) pusatkan baseline
    tx = np.arange(len(arr)) / FS_ESP
    STATE["raw_curve"].setData(tx, arr)
    mode = STATE["mode_combo"].currentText() if STATE["mode_combo"] else "Raw"
    STATE["filt_curve"].setData(tx, apply_live_filter(arr, mode))
    bp = dsp.filter_signal(arr, FS_ESP, "BPF", "IIR", 0.5, 40.0, 31)
    bpm = dsp.estimate_bpm(bp, FS_ESP)
    if bpm:
        STATE["lbl_bpm"].setText(str(int(round(bpm))))


# ==================================================
# TAB 2: FILTER
# ==================================================
def setup_filter(win):
    sb = win.findChild(QWidget, "spinBox")
    dlo = win.findChild(QWidget, "doubleSpinBox")
    dhi = win.findChild(QWidget, "doubleSpinBox_2")
    sld = win.findChild(QWidget, "horizontalSlider")
    lblord = win.findChild(QWidget, "label_24")
    cmb_type = win.findChild(QWidget, "comboBox_2")
    fstate = {"method": "FIR"}

    cache = {}

    def get_input(fs):
        if cache.get("fs") != fs:
            t, clean = ecgsyn.generate("Normal sinus rhythm", hr=72, fs=fs, duration=4)
            rng = np.random.default_rng(1)
            noisy = (clean
                     + 0.08 * np.sin(2 * np.pi * 0.3 * t)
                     + 0.05 * np.sin(2 * np.pi * 50.0 * t)
                     + 0.01 * rng.standard_normal(len(t)))
            cache["fs"] = fs
            cache["data"] = (t, noisy)
        return cache["data"]

    def apply():
        fs = sb.value()
        order = sld.value()
        lblord.setText(str(order))
        ft = cmb_type.currentText() if cmb_type else "LPF"
        m = fstate["method"]
        t, noisy = get_input(fs)
        y = dsp.filter_signal(noisy, fs, ft, m, dlo.value(), dhi.value(), order)
        f, mag = dsp.frequency_response(fs, ft, m, dlo.value(), dhi.value(), order)
        plots["widget_4"].clear(); plots["widget_4"].plot(t, noisy, pen=pg.mkPen("#9e9e9e", width=1))
        plots["widget_5"].clear(); plots["widget_5"].plot(t, y, pen=pg.mkPen("#1d9e75", width=1))
        pw = plots["widget_6"]; pw.clear()
        pw.plot(f, mag, pen=pg.mkPen("#d85a30", width=2))
        pw.setLabel("bottom", "Frek (Hz)"); pw.setLabel("left", "Mag (dB)")
        # spektrum frekuensi ECG (FFT sinyal input)
        pw2 = plots.get("widget_8")
        if pw2 is not None:
            n = len(noisy)
            sp = np.abs(np.fft.rfft(noisy)) / n
            fr = np.fft.rfftfreq(n, 1.0 / fs)
            pw2.clear(); pw2.plot(fr, sp, pen=pg.mkPen("#534AB7", width=1))
            pw2.setLabel("bottom", "Frek (Hz)"); pw2.setLabel("left", "Magnitudo")

    btns_method = {}
    for name, m in (("pushButton_9", "FIR"), ("pushButton_17", "IIR"), ("pushButton_18", "Cascade")):
        w = win.findChild(QWidget, name)
        if w is not None:
            btns_method[m] = w

    def restyle_methods():
        for m, w in btns_method.items():
            w.setStyleSheet(SEL_BTN if m == fstate["method"] else UNSEL_BTN)

    def set_method(m):
        fstate["method"] = m
        restyle_methods()
        apply()

    for m, w in btns_method.items():
        w.clicked.connect(lambda _=None, mm=m: set_method(mm))

    def reset():
        sb.setValue(500); dlo.setValue(0.5); dhi.setValue(40.0); sld.setValue(31)
        if cmb_type:
            cmb_type.setCurrentIndex(0)
        fstate["method"] = "FIR"
        restyle_methods()
        apply()

    sld.valueChanged.connect(lambda _=None: apply())
    if cmb_type:
        cmb_type.currentIndexChanged.connect(lambda _=None: apply())
    ap = win.findChild(QWidget, "pushButton_7")
    rs = win.findChild(QWidget, "pushButton_8")
    if ap:
        ap.setStyleSheet(PLAIN_BTN)
        ap.clicked.connect(apply)
    if rs:
        rs.setStyleSheet(PLAIN_BTN)
        rs.clicked.connect(reset)
    restyle_methods()
    apply()


# ==================================================
# TAB: MORPHOLOGY (objectName tab_4)
# ==================================================
def _keterangan_html(cond):
    teks = ecgsyn.KETERANGAN.get(cond, cond)
    baris = []
    bold_next = False                              # bold baris nama penyakit
    for ln in teks.split("\n"):
        s = ln.strip()
        if s == "":
            bold_next = False
            baris.append("")
        elif s.startswith("Kondisi:") or s.endswith(":"):
            baris.append("<b>%s</b>" % ln)         # judul / header
            bold_next = s.startswith("Kemungkinan indikasi")
        elif bold_next:
            baris.append("<b>%s</b>" % ln)         # nama penyakit/indikasi
        else:
            baris.append(ln)
    return "<br>".join(baris)


def setup_morphology(win):
    combo = win.findChild(QWidget, "comboBox")
    txt = win.findChild(QWidget, "textEdit")
    overlay = win.findChild(QWidget, "checkBox_2")
    # perkecil font keterangan (di .ui ter-set 23pt)
    txt.setStyleSheet("QTextEdit{font-size:11pt; background:#FFFFFF; color:#334155;"
                      "border:1px solid #CBD5E1; border-radius:5px;}")

    def update():
        cond = combo.currentText()
        txt.setHtml(_keterangan_html(cond))
        pw = plots["widget"]; pw.clear()
        t, s = ecgsyn.generate(cond, fs=256, duration=4)
        if overlay.isChecked():
            tn, sn = ecgsyn.generate("Normal sinus rhythm", fs=256, duration=4)
            pw.plot(tn, sn, pen=pg.mkPen("#9e9e9e", width=1))
        pw.plot(t, s, pen=pg.mkPen("#c62828", width=1))

    combo.currentIndexChanged.connect(lambda _=None: update())
    overlay.stateChanged.connect(lambda _=None: update())
    combo.setCurrentText("ST elevation (STEMI)")
    update()


# ==================================================
# TAB: GENERATE ECG (objectName tab_3)
# ==================================================
def setup_generate(win):
    spHR = win.findChild(QWidget, "spinBox_7")
    spFs = win.findChild(QWidget, "spinBox_3")
    spDur = win.findChild(QWidget, "spinBox_4")
    spResp = win.findChild(QWidget, "spinBox_5")
    spNoise = win.findChild(QWidget, "spinBox_6")
    combo = win.findChild(QWidget, "comboBox_3")
    tbl = win.findChild(QWidget, "tableWidget")

    # atur rentang + default spinbox (semua integer)
    spHR.setRange(30, 220); spHR.setValue(60)
    spFs.setRange(50, 2000); spFs.setValue(256)
    spDur.setRange(1, 60); spDur.setValue(10)
    spResp.setRange(0, 40); spResp.setValue(12)      # napas per menit
    spNoise.setRange(0, 50); spNoise.setValue(0)     # level noise (dibagi 1000)
    lab = win.findChild(QWidget, "label_9")           # satuan f napas
    if lab is not None:
        lab.setText("/min")

    # tabel: kecil + tidak bisa diedit (#6)
    tbl.setColumnCount(3)
    tbl.setRowCount(5)
    tbl.setHorizontalHeaderLabels(["θ", "a", "b"])
    tbl.setVerticalHeaderLabels(["P", "Q", "R", "S", "T"])
    tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    tbl.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    tbl.setFocusPolicy(Qt.NoFocus)
    tbl.verticalHeader().setDefaultSectionSize(22)
    tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    tbl.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    tbl.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def fill_table(cond):
        for r, (_, th, a, b) in enumerate(ecgsyn.preset_pqrst(cond)):
            for c, v in enumerate((th, a, b)):
                it = QTableWidgetItem(str(v))
                it.setFlags(Qt.ItemIsEnabled)    # tidak bisa diedit
                tbl.setItem(r, c, it)

    def do_generate():
        cond = combo.currentText()
        resp_freq = spResp.value() / 60.0            # napas/min -> Hz
        noise_amp = spNoise.value() / 1000.0
        t, s = ecgsyn.generate(cond, hr=spHR.value(), fs=spFs.value(),
                               duration=spDur.value(), resp_freq=resp_freq,
                               resp_amp=0.0, noise=noise_amp)
        pw = plots["widget_7"]; pw.clear()
        pw.plot(t, s, pen=pg.mkPen("#1565c0", width=1))

    def reset():
        spHR.setValue(60); spFs.setValue(256); spDur.setValue(10)
        spResp.setValue(12); spNoise.setValue(0)
        combo.setCurrentIndex(0)
        fill_table(combo.currentText())
        do_generate()

    combo.currentIndexChanged.connect(lambda _=None: (fill_table(combo.currentText()), do_generate()))
    bgen = win.findChild(QWidget, "pushButton")
    brst = win.findChild(QWidget, "pushButton_2")
    if bgen:
        bgen.setStyleSheet(PLAIN_BTN)
        bgen.clicked.connect(do_generate)
    if brst:
        brst.setStyleSheet(PLAIN_BTN)
        brst.clicked.connect(reset)

    fill_table(combo.currentText())
    do_generate()


# ==================================================
# MAIN
# ==================================================
def main():
    app = QApplication(sys.argv)
    app.setStyleSheet("""
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
        QPushButton:focus, QRadioButton:focus, QCheckBox:focus,
        QSlider:focus, QTableWidget:focus {
            border: 2px solid #1D4ED8;
        }
    """)

    loader = QUiLoader()
    f = QFile(UI_FILE)
    if not f.open(QFile.ReadOnly):
        print("[error] File UI tidak ditemukan:", UI_FILE)
        return
    win = loader.load(f)
    f.close()
    if win is None:
        print("[error] Gagal memuat tampilan")
        return

    tabw = win.findChild(QWidget, "tabWidget")

    # grafik + tombol zoom di tiap kotak
    for nm in ("widget_2", "widget_3", "widget_4", "widget_5",
               "widget_6", "widget_8", "widget", "widget_7"):
        add_plot(win, nm)

    # serial (joystick + ECG) dibuka global, selalu dibaca
    STATE["dev"] = acquire.SerialECG(SERIAL_PORT, SERIAL_BAUD)
    STATE["dev"].open()

    setup_live(win)
    setup_filter(win)
    setup_morphology(win)
    setup_generate(win)

    lbl_stat = STATE.get("lbl_stat")

    def update_status():
        if lbl_stat is None:
            return
        if STATE["dev"].is_open():
            lbl_stat.setText("● Connected" + (" (START)" if STATE["running"] else ""))
        else:
            lbl_stat.setText("● Disconnected")

    reconnect = {"t": 0.0}

    def on_tick():
        dev = STATE["dev"]
        if not dev.is_open():
            if time.time() - reconnect["t"] > 2.0:   # coba sambung ulang tiap 2 dtk
                dev.open()
                reconnect["t"] = time.time()
                update_status()
            return
        samples = dev.read_all()
        if not samples:
            return
        if STATE["running"]:
            for s in samples:
                ecg = s["ecg"]
                if ecg == -1:
                    STATE["buf"].append(STATE["live_last"])
                else:
                    v = float(ecg - 2048)
                    STATE["buf"].append(v)
                    STATE["live_last"] = v
            STATE["ticks"] += 1
            if STATE["ticks"] % 3 == 0:
                redraw_live()
        handle_input(win, tabw, samples[-1])        # joystick selalu aktif

    timer = QTimer(win)
    timer.timeout.connect(on_tick)
    timer.start(30)

    # status awal + update berkala
    update_status()
    st_timer = QTimer(win)
    st_timer.timeout.connect(update_status)
    st_timer.start(1000)

    QShortcut(QKeySequence("Escape"), win).activated.connect(win.close)

    win.showFullScreen()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
