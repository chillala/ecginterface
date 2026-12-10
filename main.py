import sys
import time
from collections import deque

import numpy as np
import pyqtgraph as pg

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QTableWidgetItem,
    QSizePolicy,
    QAbstractButton,
    QComboBox,
    QLineEdit,
    QSpinBox,
    QDoubleSpinBox,
    QSlider,
    QTableWidget
)

from PySide6.QtUiTools import QUiLoader
from PySide6.QtCore import QFile, QTimer, Qt
from PySide6.QtGui import QShortcut, QKeySequence

from core import ecgsyn, dsp, acquire

UI_FILE = "tab34.ui"

# ---- Konfigurasi ESP32 ----
SERIAL_PORT = "auto"           
SERIAL_BAUD = 115200
FS_ESP = 250                   # HARUS sama dengan sampling rate di firmware ESP32

PR_QT = {
    "Normal sinus rhythm": ("0.16", "0.40"),
    "AV block derajat 1": ("0.28", "0.40"),
    "Long QT": ("0.16", "0.52"),
    "Short QT": ("0.16", "0.32"),
}

plots = {}


def add_plot(win, container_name, title=""):
    cont = win.findChild(QWidget, container_name)
    if cont is None:
        print("[warn] wadah tidak ditemukan:", container_name)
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
    plots[container_name] = pw
    return pw

# TAB 1: LIVE MEASUREMENT (baca ESP32)
def setup_live(win):
    lbl_bpm = win.findChild(QWidget, "label_16")      # angka BPM
    lbl_stat = win.findChild(QWidget, "label_19")     # status koneksi
    tabw = win.findChild(QWidget, "tabWidget")
    pw_raw = plots["widget_2"]
    pw_filt = plots["widget_3"]

    dev = acquire.SerialECG(SERIAL_PORT, SERIAL_BAUD)
    buf = deque([0.0] * (FS_ESP * 4), maxlen=FS_ESP * 4)   # tampung 4 detik
    state = {"last_nav": 0.0, "last": 0.0, "ticks": 0,
             "btn_prev": 1, "jsw_prev": 1}

    timer = QTimer(win)
    raw_curve = pw_raw.plot([], [], pen=pg.mkPen("#1565c0", width=1))
    filt_curve = pw_filt.plot([], [], pen=pg.mkPen("#1d9e75", width=1))

    def redraw():
        arr = np.asarray(buf, float)
        tx = np.arange(len(arr)) / FS_ESP
        raw_curve.setData(tx, arr)
        # filter band-pass 0.5-40 Hz untuk grafik "Filtered" + hitung BPM
        filt = dsp.filter_signal(arr, FS_ESP, "BPF", "IIR", 0.5, 40.0, 31)
        filt_curve.setData(tx, filt)
        bpm = dsp.estimate_bpm(filt, FS_ESP)
        if bpm:
            lbl_bpm.setText(str(int(round(bpm))))

    #navigasi konsol
    FOCUS_TYPES = (QAbstractButton, QComboBox, QLineEdit, QSpinBox,
                   QDoubleSpinBox, QSlider, QTableWidget)

    def focusable_widgets():
        cur = tabw.currentWidget()
        if cur is None:
            return []
        return [w for w in cur.findChildren(QWidget)
                if isinstance(w, FOCUS_TYPES)
                and w.isVisible() and w.isEnabled()
                and w.focusPolicy() != Qt.NoFocus]

    def move_focus(forward=True):
        ws = focusable_widgets()
        if not ws:
            return
        cur = win.focusWidget()
        idx = ws.index(cur) if cur in ws else -1
        ws[(idx + (1 if forward else -1)) % len(ws)].setFocus()

    def activate_focused():
        w = win.focusWidget()
        if isinstance(w, QComboBox):
            w.setCurrentIndex((w.currentIndex() + 1) % max(1, w.count()))
        elif isinstance(w, QAbstractButton):          
            w.click()
        elif isinstance(w, QSlider):
            w.setValue(w.value() + max(1, w.singleStep()))

    def navigate(sample):
        now = time.time()
        # arah joystick 
        if now - state["last_nav"] >= 0.35:
            jx, jy = sample["jx"], sample["jy"]
            if jx < 1000:                     
                tabw.setCurrentIndex(max(0, tabw.currentIndex() - 1))
                state["last_nav"] = now
            elif jx > 3000:                   
                tabw.setCurrentIndex(min(tabw.count() - 1, tabw.currentIndex() + 1))
                state["last_nav"] = now
            elif jy < 1000:                   
                move_focus(False)
                state["last_nav"] = now
            elif jy > 3000:                   
                move_focus(True)
                state["last_nav"] = now
        if state["btn_prev"] == 1 and sample["btn"] == 0:
            activate_focused()
        if state["jsw_prev"] == 1 and sample["jsw"] == 0:
            activate_focused()
        state["btn_prev"] = sample["btn"]
        state["jsw_prev"] = sample["jsw"]

    def tick():
        samples = dev.read_all()
        if not samples:
            if not dev.is_open():             # koneksi putus
                lbl_stat.setText("● " + (dev.error or "Terputus"))
                timer.stop()
            return
        for s in samples:
            ecg = s["ecg"]
            if ecg == -1:                     # elektroda lepas: tahan nilai terakhir
                buf.append(state["last"])
            else:
                v = float(ecg - 2048)        
                buf.append(v)
                state["last"] = v
        lbl_stat.setText("● Connected: " + str(dev.port))
        state["ticks"] += 1
        if state["ticks"] % 3 == 0:           
            redraw()
        navigate(samples[-1])

    timer.timeout.connect(tick)

    def start():
        if not dev.is_open():
            if not dev.open():
                lbl_stat.setText("● " + dev.error)
                return
        lbl_stat.setText("● Connected: " + str(dev.port))
        timer.start(30)                       

    def stop():
        timer.stop()
        lbl_stat.setText("● Berhenti")

    def wire(name, fn):
        w = win.findChild(QWidget, name)
        if w is not None:
            w.clicked.connect(fn)

    wire("pushButton_4", start)   
    wire("pushButton_5", stop)    

    lbl_stat.setText("● Belum terhubung (tekan START)")
    redraw()

# TAB 2: FILTER ECG
def setup_tab2(win):
    sb = win.findChild(QWidget, "spinBox")
    dlo = win.findChild(QWidget, "doubleSpinBox")
    dhi = win.findChild(QWidget, "doubleSpinBox_2")
    sld = win.findChild(QWidget, "horizontalSlider")
    lblord = win.findChild(QWidget, "label_24")

    def method():
        if win.findChild(QWidget, "radioButton_7").isChecked():
            return "IIR"
        if win.findChild(QWidget, "radioButton_8").isChecked():
            return "Cascade"
        return "FIR"

    def ftype():
        if win.findChild(QWidget, "radioButton_10").isChecked():
            return "HPF"
        if win.findChild(QWidget, "radioButton_11").isChecked():
            return "BPF"
        if win.findChild(QWidget, "radioButton_12").isChecked():
            return "BSF"
        return "LPF"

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
        ft, m = ftype(), method()
        t, noisy = get_input(fs)
        y = dsp.filter_signal(noisy, fs, ft, m, dlo.value(), dhi.value(), order)
        f, mag = dsp.frequency_response(fs, ft, m, dlo.value(), dhi.value(), order)
        plots["widget_4"].clear()
        plots["widget_4"].plot(t, noisy, pen=pg.mkPen("#9e9e9e", width=1))
        plots["widget_5"].clear()
        plots["widget_5"].plot(t, y, pen=pg.mkPen("#1d9e75", width=1))
        pw = plots["widget_6"]
        pw.clear()
        pw.plot(f, mag, pen=pg.mkPen("#d85a30", width=2))
        pw.setLabel("bottom", "Frek (Hz)")
        pw.setLabel("left", "Mag (dB)")

    def reset():
        sb.setValue(500)
        dlo.setValue(0.5)
        dhi.setValue(40.0)
        sld.setValue(31)
        win.findChild(QWidget, "radioButton_6").setChecked(True)
        win.findChild(QWidget, "radioButton_9").setChecked(True)
        apply()

    sld.valueChanged.connect(lambda _=None: apply())
    win.findChild(QWidget, "pushButton_7").clicked.connect(apply)
    win.findChild(QWidget, "pushButton_8").clicked.connect(reset)
    apply()

# TAB 3: GENERATE ECG SYNTHETIC
def setup_tab3(win):
    win.findChild(QWidget, "lineEdit").setText("60")
    win.findChild(QWidget, "lineEdit_2").setText("256")
    win.findChild(QWidget, "lineEdit_3").setText("10")
    win.findChild(QWidget, "lineEdit_4").setText("0.25")
    win.findChild(QWidget, "lineEdit_5").setText("0.0")

    tbl = win.findChild(QWidget, "tableWidget")
    tbl.setColumnCount(3)
    tbl.setRowCount(5)
    tbl.setHorizontalHeaderLabels(["theta", "a", "b"])
    tbl.setVerticalHeaderLabels(["P", "Q", "R", "S", "T"])
    base = [(-70, 1.2, 0.25), (-15, -5.0, 0.1), (0, 30, 0.1),
            (15, -7.5, 0.1), (100, 0.75, 0.4)]
    for r, (th, a, b) in enumerate(base):
        for c, v in enumerate((th, a, b)):
            tbl.setItem(r, c, QTableWidgetItem(str(v)))

    def do_generate():
        try:
            hr = float(win.findChild(QWidget, "lineEdit").text())
            fs = float(win.findChild(QWidget, "lineEdit_2").text())
            dur = float(win.findChild(QWidget, "lineEdit_3").text())
            resp = float(win.findChild(QWidget, "lineEdit_4").text())
            noise = float(win.findChild(QWidget, "lineEdit_5").text())
        except ValueError:
            return
        th, a, b = [], [], []
        try:
            for r in range(5):
                th.append(float(tbl.item(r, 0).text()))
                a.append(float(tbl.item(r, 1).text()))
                b.append(float(tbl.item(r, 2).text()))
        except (ValueError, AttributeError):
            return
        resp_amp = 0.05 if win.findChild(QWidget, "checkBox").isChecked() else 0.0
        t, s = ecgsyn.generate(hr=hr, fs=fs, duration=dur, resp_freq=resp,
                               resp_amp=resp_amp, noise=noise, theta=th, a=a, b=b)
        pw = plots["widget_7"]
        pw.clear()
        pw.plot(t, s, pen=pg.mkPen("#1565c0", width=1))

    win.findChild(QWidget, "pushButton").clicked.connect(do_generate)
    do_generate()

# TAB 4: QRS VARIATION
def setup_tab4(win):
    combo = win.findChild(QWidget, "comboBox")
    txt = win.findChild(QWidget, "textEdit")
    overlay = win.findChild(QWidget, "checkBox_2")

    def update_qrs():
        cond = combo.currentText()
        txt.setPlainText(ecgsyn.KETERANGAN.get(cond, cond))
        pr, qt = PR_QT.get(cond, ("0.16", "0.40"))
        win.findChild(QWidget, "lineEdit_6").setText(pr)
        win.findChild(QWidget, "lineEdit_7").setText(qt)
        pw = plots["widget"]
        pw.clear()
        t, s = ecgsyn.generate(cond, fs=256, duration=4)
        if overlay.isChecked():
            tn, sn = ecgsyn.generate("Normal sinus rhythm", fs=256, duration=4)
            pw.plot(tn, sn, pen=pg.mkPen("#9e9e9e", width=1))
        pw.plot(t, s, pen=pg.mkPen("#c62828", width=1))

    combo.currentIndexChanged.connect(update_qrs)
    overlay.stateChanged.connect(update_qrs)
    win.findChild(QWidget, "pushButton_3").clicked.connect(update_qrs)
    combo.setCurrentText("ST elevation (STEMI)")
    update_qrs()

# MAIN PROGRAM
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
        print("[error] Gagal memuat tampilan Qt Designer")
        return

    add_plot(win, "widget_2")
    add_plot(win, "widget_3")
    add_plot(win, "widget_4")
    add_plot(win, "widget_5")
    add_plot(win, "widget_6")
    add_plot(win, "widget_7")
    add_plot(win, "widget")

    setup_live(win)
    setup_tab2(win)
    setup_tab3(win)
    setup_tab4(win)

    shortcut_keluar = QShortcut(QKeySequence("Escape"), win)
    shortcut_keluar.activated.connect(win.close)

    win.showFullScreen()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()