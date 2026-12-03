
import sys
import numpy as np
import pyqtgraph as pg

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QTableWidgetItem,
    QSizePolicy
)

from PySide6.QtUiTools import QUiLoader
from PySide6.QtCore import QFile

from core import ecgsyn, dsp


UI_FILE = "tab34.ui"


# Nilai PR/QT indikatif untuk Tab 4 (detik)
PR_QT = {
    "Normal sinus rhythm": ("0.16", "0.40"),
    "AV block derajat 1": ("0.28", "0.40"),
    "Long QT": ("0.16", "0.52"),
    "Short QT": ("0.16", "0.32"),
}


# Menyimpan PlotWidget berdasarkan nama wadah
plots = {}


# ==================================================
# FUNGSI MEMBUAT GRAFIK
# ==================================================

def add_plot(win, container_name, title=""):

    cont = win.findChild(QWidget, container_name)

    if cont is None:
        print("[warn] wadah tidak ditemukan:", container_name)
        return None

    if cont.layout() is None:
        cont.setLayout(QVBoxLayout())

    cont.layout().setContentsMargins(0, 0, 0, 0)
    cont.layout().setSpacing(0)

    # Grafik tanpa judul internal
    pw = pg.PlotWidget()

    # Warna dan grid grafik
    pw.setBackground("#FFFFFF")
    pw.showGrid(x=True, y=True, alpha=0.3)

    # Grafik mengikuti ukuran wadah
    pw.setSizePolicy(
        QSizePolicy.Policy.Expanding,
        QSizePolicy.Policy.Expanding
    )

    cont.setSizePolicy(
        QSizePolicy.Policy.Expanding,
        QSizePolicy.Policy.Expanding
    )

    # Memenuhi area wadah
    cont.layout().addWidget(pw, 1)

    plots[container_name] = pw

    return pw


# ==================================================
# TAB 3: GENERATE ECG SYNTHETIC
# ==================================================

def setup_tab3(win):

    # Parameter global
    win.findChild(QWidget, "lineEdit").setText("60")
    win.findChild(QWidget, "lineEdit_2").setText("256")
    win.findChild(QWidget, "lineEdit_3").setText("10")
    win.findChild(QWidget, "lineEdit_4").setText("0.25")
    win.findChild(QWidget, "lineEdit_5").setText("0.0")

    # Tabel parameter PQRST
    tbl = win.findChild(QWidget, "tableWidget")

    tbl.setColumnCount(3)
    tbl.setRowCount(5)

    tbl.setHorizontalHeaderLabels(["theta", "a", "b"])
    tbl.setVerticalHeaderLabels(["P", "Q", "R", "S", "T"])

    base = [
        (-70, 1.2, 0.25),
        (-15, -5.0, 0.1),
        (0, 30, 0.1),
        (15, -7.5, 0.1),
        (100, 0.75, 0.4)
    ]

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

        # Membaca parameter PQRST
        th, a, b = [], [], []

        try:
            for r in range(5):
                th.append(float(tbl.item(r, 0).text()))
                a.append(float(tbl.item(r, 1).text()))
                b.append(float(tbl.item(r, 2).text()))

        except (ValueError, AttributeError):
            return

        resp_amp = (
            0.05
            if win.findChild(QWidget, "checkBox").isChecked()
            else 0.0
        )

        t, s = ecgsyn.generate(
            hr=hr,
            fs=fs,
            duration=dur,
            resp_freq=resp,
            resp_amp=resp_amp,
            noise=noise,
            theta=th,
            a=a,
            b=b
        )

        pw = plots["widget_7"]

        pw.clear()
        pw.plot(
            t,
            s,
            pen=pg.mkPen("#1565c0", width=1)
        )

    win.findChild(QWidget, "pushButton").clicked.connect(do_generate)

    # Menampilkan grafik awal
    do_generate()


# ==================================================
# TAB 4: QRS VARIATION
# ==================================================

def setup_tab4(win):

    combo = win.findChild(QWidget, "comboBox")
    txt = win.findChild(QWidget, "textEdit")
    overlay = win.findChild(QWidget, "checkBox_2")

    def update_qrs():

        cond = combo.currentText()

        # Keterangan kondisi ECG
        txt.setPlainText(
            ecgsyn.KETERANGAN.get(cond, cond)
        )

        # Parameter PR dan QT
        pr, qt = PR_QT.get(
            cond,
            ("0.16", "0.40")
        )

        win.findChild(QWidget, "lineEdit_6").setText(pr)
        win.findChild(QWidget, "lineEdit_7").setText(qt)

        # Grafik QRS
        pw = plots["widget"]

        pw.clear()

        t, s = ecgsyn.generate(
            cond,
            fs=256,
            duration=4
        )

        # Overlay sinyal normal
        if overlay.isChecked():

            tn, sn = ecgsyn.generate(
                "Normal sinus rhythm",
                fs=256,
                duration=4
            )

            pw.plot(
                tn,
                sn,
                pen=pg.mkPen("#9e9e9e", width=1)
            )

        # Sinyal kondisi terpilih
        pw.plot(
            t,
            s,
            pen=pg.mkPen("#c62828", width=1)
        )

    combo.currentIndexChanged.connect(update_qrs)
    overlay.stateChanged.connect(update_qrs)

    win.findChild(QWidget, "pushButton_3").clicked.connect(update_qrs)

    combo.setCurrentText("ST elevation (STEMI)")

    update_qrs()


# ==================================================
# TAB 2: FILTER ECG
# ==================================================

def setup_tab2(win):

    sb = win.findChild(QWidget, "spinBox")
    dlo = win.findChild(QWidget, "doubleSpinBox")
    dhi = win.findChild(QWidget, "doubleSpinBox_2")
    sld = win.findChild(QWidget, "horizontalSlider")
    lblord = win.findChild(QWidget, "label_24")

    # Metode filter
    def method():

        if win.findChild(QWidget, "radioButton_7").isChecked():
            return "IIR"

        if win.findChild(QWidget, "radioButton_8").isChecked():
            return "Cascade"

        return "FIR"

    # Jenis filter
    def ftype():

        if win.findChild(QWidget, "radioButton_10").isChecked():
            return "HPF"

        if win.findChild(QWidget, "radioButton_11").isChecked():
            return "BPF"

        if win.findChild(QWidget, "radioButton_12").isChecked():
            return "BSF"

        return "LPF"

    cache = {}

    # Membuat sinyal ECG dengan noise
    def get_input(fs):

        if cache.get("fs") != fs:

            t, clean = ecgsyn.generate(
                "Normal sinus rhythm",
                hr=72,
                fs=fs,
                duration=4
            )

            rng = np.random.default_rng(1)

            noisy = (
                clean
                + 0.08 * np.sin(2 * np.pi * 0.3 * t)
                + 0.05 * np.sin(2 * np.pi * 50.0 * t)
                + 0.01 * rng.standard_normal(len(t))
            )

            cache["fs"] = fs
            cache["data"] = (t, noisy)

        return cache["data"]

    # Proses filter
    def apply():

        fs = sb.value()
        order = sld.value()

        lblord.setText(str(order))

        ft = ftype()
        m = method()

        t, noisy = get_input(fs)

        y = dsp.filter_signal(
            noisy,
            fs,
            ft,
            m,
            dlo.value(),
            dhi.value(),
            order
        )

        f, mag = dsp.frequency_response(
            fs,
            ft,
            m,
            dlo.value(),
            dhi.value(),
            order
        )

        # Grafik input ECG
        plots["widget_4"].clear()

        plots["widget_4"].plot(
            t,
            noisy,
            pen=pg.mkPen("#9e9e9e", width=1)
        )

        # Grafik filtered ECG
        plots["widget_5"].clear()

        plots["widget_5"].plot(
            t,
            y,
            pen=pg.mkPen("#1d9e75", width=1)
        )

        # Grafik frequency response
        pw = plots["widget_6"]

        pw.clear()

        pw.plot(
            f,
            mag,
            pen=pg.mkPen("#d85a30", width=2)
        )

        pw.setLabel("bottom", "Frek (Hz)")
        pw.setLabel("left", "Mag (dB)")

    # Reset parameter filter
    def reset():

        sb.setValue(500)
        dlo.setValue(0.5)
        dhi.setValue(40.0)
        sld.setValue(31)

        win.findChild(QWidget, "radioButton_6").setChecked(True)
        win.findChild(QWidget, "radioButton_9").setChecked(True)

        apply()

    sld.valueChanged.connect(lambda _: apply())

    win.findChild(QWidget, "pushButton_7").clicked.connect(apply)
    win.findChild(QWidget, "pushButton_8").clicked.connect(reset)

    apply()


# ==================================================
# TAB 1: LIVE MEASUREMENT
# ==================================================

def setup_dummy(win):

    t, raw = ecgsyn.generate(
        "Normal sinus rhythm",
        hr=72,
        fs=250,
        duration=4,
        noise=0.01
    )

    _, clean = ecgsyn.generate(
        "Normal sinus rhythm",
        hr=72,
        fs=250,
        duration=4
    )

    if plots.get("widget_2"):

        plots["widget_2"].plot(
            t,
            raw,
            pen=pg.mkPen("#1565c0", width=1)
        )

    if plots.get("widget_3"):

        plots["widget_3"].plot(
            t,
            clean,
            pen=pg.mkPen("#1d9e75", width=1)
        )


# ==================================================
# MAIN PROGRAM
# ==================================================

def main():

    app = QApplication(sys.argv)

    # Highlight fokus untuk navigasi konsol
    app.setStyleSheet("""
        QLineEdit:focus,
        QComboBox:focus,
        QSpinBox:focus,
        QDoubleSpinBox:focus,
        QPushButton:focus,
        QRadioButton:focus,
        QCheckBox:focus,
        QSlider:focus,
        QTableWidget:focus {
            border: 2px solid #1D4ED8;
        }
    """)

    # Membaca file Qt Designer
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

    # Membuat grafik pada setiap tab
    add_plot(win, "widget_2")
    add_plot(win, "widget_3")

    add_plot(win, "widget_4")
    add_plot(win, "widget_5")
    add_plot(win, "widget_6")

    add_plot(win, "widget_7")

    add_plot(win, "widget")

    # Menjalankan fungsi setiap tab
    setup_dummy(win)
    setup_tab2(win)
    setup_tab3(win)
    setup_tab4(win)

    # Menampilkan aplikasi
    win.showFullScreen()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
