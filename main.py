import sys
import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout,
                               QTableWidgetItem)
from PySide6.QtUiTools import QUiLoader
from PySide6.QtCore import QFile

from core import ecgsyn, dsp

UI_FILE = "tab34.ui"   

# Nilai PR/QT indikatif untuk ditampilkan di Tab 4 (detik)
PR_QT = {
    "Normal sinus rhythm": ("0.16", "0.40"),
    "AV block derajat 1":  ("0.28", "0.40"),
    "Long QT":             ("0.16", "0.52"),
    "Short QT":            ("0.16", "0.32"),
}

plots = {}   # simpan PlotWidget per nama wadah


def add_plot(win, container_name, title=""):
    """Pasang PlotWidget pyqtgraph ke dalam wadah QWidget bernama container_name."""
    cont = win.findChild(QWidget, container_name)
    if cont is None:
        print("[warn] wadah tidak ditemukan:", container_name)
        return None
    if cont.layout() is None:
        cont.setLayout(QVBoxLayout())
    cont.layout().setContentsMargins(0, 0, 0, 0)
    pw = pg.PlotWidget(title=title)
    pw.setBackground("w")
    pw.showGrid(x=True, y=True, alpha=0.3)
    cont.layout().addWidget(pw)
    plots[container_name] = pw
    return pw


# ---------- Tab 3: Generate ECG Synthetic ----------
def setup_tab3(win):
    # isi nilai default parameter global
    win.findChild(QWidget, "lineEdit").setText("60")     # Heart rate
    win.findChild(QWidget, "lineEdit_2").setText("256")  # Fs
    win.findChild(QWidget, "lineEdit_3").setText("10")   # Durasi
    win.findChild(QWidget, "lineEdit_4").setText("0.25") # f napas
    win.findChild(QWidget, "lineEdit_5").setText("0.0")  # Amplitudo noise

    # isi tabel parameter PQRST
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
        # baca parameter PQRST dari tabel
        th, a, b = [], [], []
        for r in range(5):
            th.append(float(tbl.item(r, 0).text()))
            a.append(float(tbl.item(r, 1).text()))
            b.append(float(tbl.item(r, 2).text()))
        resp_amp = 0.05 if win.findChild(QWidget, "checkBox").isChecked() else 0.0
        t, s = ecgsyn.generate(hr=hr, fs=fs, duration=dur, resp_freq=resp,
                               resp_amp=resp_amp, noise=noise,
                               theta=th, a=a, b=b)
        pw = plots["widget_7"]
        pw.clear()
        pw.plot(t, s, pen=pg.mkPen("#1565c0", width=1))

    win.findChild(QWidget, "pushButton").clicked.connect(do_generate)       # GENERATE
    do_generate()  # tampilkan satu hasil saat start


# ---------- Tab 4: QRS Variation ----------
def setup_tab4(win):
    combo = win.findChild(QWidget, "comboBox")
    txt = win.findChild(QWidget, "textEdit")
    overlay = win.findChild(QWidget, "checkBox_2")

    def update_qrs():
        cond = combo.currentText()
        # keterangan
        txt.setPlainText(ecgsyn.KETERANGAN.get(cond, cond))
        # PR / QT
        pr, qt = PR_QT.get(cond, ("0.16", "0.40"))
        win.findChild(QWidget, "lineEdit_6").setText(pr)
        win.findChild(QWidget, "lineEdit_7").setText(qt)
        # grafik
        pw = plots["widget"]
        pw.clear()
        t, s = ecgsyn.generate(cond, fs=256, duration=4)
        if overlay.isChecked():
            tn, sn = ecgsyn.generate("Normal sinus rhythm", fs=256, duration=4)
            pw.plot(tn, sn, pen=pg.mkPen("#9e9e9e", width=1))
        pw.plot(t, s, pen=pg.mkPen("#c62828", width=1))

    combo.currentIndexChanged.connect(update_qrs)
    overlay.stateChanged.connect(update_qrs)
    win.findChild(QWidget, "pushButton_3").clicked.connect(update_qrs)  # Apply
    combo.setCurrentText("ST elevation (STEMI)")
    update_qrs()


# ---------- Tab 2: Filter (fungsional) ----------
def setup_tab2(win):
    sb = win.findChild(QWidget, "spinBox")           # Sampling (Hz)
    dlo = win.findChild(QWidget, "doubleSpinBox")    # Cutoff Low
    dhi = win.findChild(QWidget, "doubleSpinBox_2")  # Cutoff High
    sld = win.findChild(QWidget, "horizontalSlider") # Order / Taps
    lblord = win.findChild(QWidget, "label_24")      # tampilan nilai order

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
        # ECG + derau: baseline wander 0.3 Hz + jala-jala 50 Hz + noise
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
        win.findChild(QWidget, "radioButton_6").setChecked(True)   # FIR
        win.findChild(QWidget, "radioButton_9").setChecked(True)   # LPF
        apply()

    sld.valueChanged.connect(lambda _=None: apply())
    win.findChild(QWidget, "pushButton_7").clicked.connect(apply)   # APPLY
    win.findChild(QWidget, "pushButton_8").clicked.connect(reset)   # RESET
    apply()

def setup_dummy(win):
    t, raw = ecgsyn.generate("Normal sinus rhythm", hr=72, fs=250, duration=4, noise=0.01)
    _, clean = ecgsyn.generate("Normal sinus rhythm", hr=72, fs=250, duration=4)
    if plots.get("widget_2"):
        plots["widget_2"].plot(t, raw, pen=pg.mkPen("#1565c0", width=1))
    if plots.get("widget_3"):
        plots["widget_3"].plot(t, clean, pen=pg.mkPen("#1d9e75", width=1))


def main():
    app = QApplication(sys.argv)
    # highlight fokus untuk navigasi konsol/encoder (tanpa touchscreen)
    app.setStyleSheet("""
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
        QPushButton:focus, QRadioButton:focus, QCheckBox:focus,
        QSlider:focus, QTableWidget:focus {
            border: 2px solid #1D4ED8;
        }
    """)

    loader = QUiLoader()
    f = QFile(UI_FILE)
    f.open(QFile.ReadOnly)
    win = loader.load(f)
    f.close()

    add_plot(win, "widget_2", "RAW ECG")
    add_plot(win, "widget_3", "Filtered ECG")
    add_plot(win, "widget_4", "Input ECG")
    add_plot(win, "widget_5", "Filtered ECG")
    add_plot(win, "widget_6", "Frequency Response")
    add_plot(win, "widget_7", "ECG Sintetis")
    add_plot(win, "widget", "Gelombang QRS/Interval")

    setup_dummy(win)
    setup_tab2(win)
    setup_tab3(win)
    setup_tab4(win)

    win.showFullScreen()              
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
