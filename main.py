import sys
import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
from PySide6.QtUiTools import QUiLoader
from PySide6.QtCore import QFile

UI_FILE = "tab34.ui"  

def synth_ecg(t, bpm=72):
    beat = 60.0 / bpm
    phase = (t % beat) / beat
    th = [0.18, 0.46, 0.50, 0.54, 0.75]
    a  = [0.12, -0.15, 1.0, -0.25, 0.30]
    b  = [0.04, 0.015, 0.015, 0.015, 0.06]
    y = np.zeros_like(t)
    for ai, bi, thi in zip(a, b, th):
        y += ai * np.exp(-((phase - thi) ** 2) / (2 * bi * bi))
    return y

def add_plot(container, title, x, y):
    if container is None:
        return
    if container.layout() is None:
        container.setLayout(QVBoxLayout())
    container.layout().setContentsMargins(0, 0, 0, 0)
    pw = pg.PlotWidget(title=title)
    pw.setBackground("w")
    pw.plot(x, y, pen=pg.mkPen("b", width=1))
    container.layout().addWidget(pw)

app = QApplication(sys.argv)
loader = QUiLoader()
f = QFile(UI_FILE); f.open(QFile.ReadOnly)
win = loader.load(f); f.close()
win.resize(800, 480)

fs = 250
t = np.arange(0, 4, 1 / fs)
ecg = synth_ecg(t)

# Tab 3 - ECG sintetis dummy
add_plot(win.findChild(QWidget, "plotGen"), "ECG Sintetis (dummy)", t, ecg)

# Tab 4 - anomali ST elevation dummy
anom = ecg.copy()
ph = (t % (60/72)) / (60/72)
anom[(ph > 0.55) & (ph < 0.72)] += 0.35
add_plot(win.findChild(QWidget, "plotQRS"), "Anomali QRS (dummy)", t, anom)

win.show()
sys.exit(app.exec())