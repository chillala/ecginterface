"""
core/dsp.py
Perancangan & penerapan filter digital untuk Tab 2 (Filter).
Mendukung LPF / HPF / BPF / BSF, metode FIR dan IIR (Butterworth),
plus mode Cascade (HPF lalu LPF = band-pass), dan perhitungan
respon frekuensi |H(f)|.

Konvensi cutoff:
  - LPF : lewatkan di bawah  Cutoff High  (pakai f_high)
  - HPF : lewatkan di atas   Cutoff Low   (pakai f_low)
  - BPF : lewatkan antara    Cutoff Low .. Cutoff High
  - BSF : tolak   antara     Cutoff Low .. Cutoff High
  - Cascade : HPF(Cutoff Low) kemudian LPF(Cutoff High)
"""

import numpy as np
from scipy import signal


def _clamp_cutoffs(fs, f_low, f_high):
    nyq = fs / 2.0
    lo = float(np.clip(f_low, 0.1, nyq * 0.99))
    hi = float(np.clip(f_high, lo + 0.1, nyq * 0.99))
    return lo, hi, nyq


def _iir_order(order):
    """Slider 1..101 -> orde Butterworth 2..8 (angka besar bikin IIR tak stabil)."""
    return int(np.clip(round(order / 10.0) + 1, 2, 8))


def _fir_taps(order):
    n = int(order)
    if n % 2 == 0:
        n += 1               # jumlah tap harus ganjil
    return max(3, n)


def _one_stage(ftype, method, fs, fc, order):
    """Kembalikan (b, a) satu tahap filter. fc: skalar atau (lo, hi)."""
    nyq = fs / 2.0
    if method == "FIR":
        ntaps = _fir_taps(order)
        if ftype == "LPF":
            b = signal.firwin(ntaps, fc / nyq)
        elif ftype == "HPF":
            b = signal.firwin(ntaps, fc / nyq, pass_zero=False)
        elif ftype == "BPF":
            b = signal.firwin(ntaps, [fc[0] / nyq, fc[1] / nyq], pass_zero=False)
        elif ftype == "BSF":
            b = signal.firwin(ntaps, [fc[0] / nyq, fc[1] / nyq], pass_zero=True)
        return b, np.array([1.0])
    else:  # IIR Butterworth
        o = _iir_order(order)
        if ftype == "LPF":
            b, a = signal.butter(o, fc / nyq, btype="low")
        elif ftype == "HPF":
            b, a = signal.butter(o, fc / nyq, btype="high")
        elif ftype == "BPF":
            b, a = signal.butter(o, [fc[0] / nyq, fc[1] / nyq], btype="band")
        elif ftype == "BSF":
            b, a = signal.butter(o, [fc[0] / nyq, fc[1] / nyq], btype="bandstop")
        return b, a


def _stages(ftype, method, fs, f_low, f_high, order):
    lo, hi, nyq = _clamp_cutoffs(fs, f_low, f_high)
    if method == "Cascade":
        return [_one_stage("HPF", "IIR", fs, lo, order),
                _one_stage("LPF", "IIR", fs, hi, order)]
    if ftype in ("LPF", "HPF"):
        fc = hi if ftype == "LPF" else lo
        return [_one_stage(ftype, method, fs, fc, order)]
    else:  # BPF / BSF
        return [_one_stage(ftype, method, fs, (lo, hi), order)]


def filter_signal(sig, fs, ftype, method, f_low, f_high, order):
    """Terapkan filter ke sinyal (zero-phase, filtfilt). Kembalikan sinyal hasil."""
    sig = np.asarray(sig, float)
    out = sig.copy()
    for b, a in _stages(ftype, method, fs, f_low, f_high, order):
        padlen = 3 * max(len(a), len(b))
        if len(out) > padlen:
            out = signal.filtfilt(b, a, out)
        else:
            out = signal.lfilter(b, a, out)
    # pengaman: kalau desain tak stabil utk parameter ini, kembalikan sinyal asli
    ref = np.max(np.abs(sig)) + 1e-9
    if (not np.all(np.isfinite(out))) or (np.max(np.abs(out)) > 50 * ref):
        return sig
    return out


def frequency_response(fs, ftype, method, f_low, f_high, order, npts=1024):
    """Hitung respon frekuensi gabungan. Kembalikan (f_Hz, magnitude_dB)."""
    nyq = fs / 2.0
    w = np.linspace(0, nyq, npts)
    H = np.ones(npts, dtype=complex)
    for b, a in _stages(ftype, method, fs, f_low, f_high, order):
        _, h = signal.freqz(b, a, worN=w, fs=fs)
        H *= h
    mag_db = 20.0 * np.log10(np.abs(H) + 1e-9)
    return w, mag_db


def estimate_bpm(sig, fs):
    """Perkirakan BPM dari sinyal ECG (sudah difilter) via deteksi puncak R.
    Kembalikan nilai BPM (float) atau None kalau tak bisa dihitung."""
    sig = np.asarray(sig, float)
    if len(sig) < fs * 2:
        return None
    thr = np.mean(sig) + 1.5 * np.std(sig)
    peaks, _ = signal.find_peaks(sig, height=thr, distance=int(0.3 * fs))
    if len(peaks) < 2:
        return None
    rr = np.diff(peaks) / float(fs)          # interval antar-R (detik)
    rr = rr[(rr > 0.3) & (rr < 2.0)]         # buang yang tak masuk akal
    if len(rr) == 0:
        return None
    return 60.0 / np.median(rr)


if __name__ == "__main__":
    fs = 500
    t = np.arange(0, 2, 1 / fs)
    x = np.sin(2 * np.pi * 5 * t) + 0.5 * np.sin(2 * np.pi * 80 * t)
    for ft in ("LPF", "HPF", "BPF", "BSF"):
        for m in ("FIR", "IIR"):
            y = filter_signal(x, fs, ft, m, 1, 40, 31)
            f, mag = frequency_response(fs, ft, m, 1, 40, 31)
            print(f"{ft}-{m}: out std={y.std():.3f}  magflen={len(f)}")
    y = filter_signal(x, fs, "BPF", "Cascade", 1, 40, 31)
    print("Cascade ok, out std=", round(y.std(), 3))
