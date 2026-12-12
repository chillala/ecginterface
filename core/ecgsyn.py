"""
core/ecgsyn.py
Generator ECG sintetis model McSharry (dynamical model) + integrator RK4.
Hasil port dari referensi 12-lead (nafilaac) yang aslinya ditulis dalam C
untuk STM32; di sini disederhanakan ke 1-lead dan dibersihkan untuk Python.

Dipakai oleh:
  - Tab 3 (Generate ECG Synthetic)  -> generate(...) dari parameter pengguna
  - Tab 4 (QRS Variation)           -> generate(condition=...) + KETERANGAN
"""

import numpy as np

_PI = np.pi

# Parameter dasar PQRST (set standar McSharry), sudut dalam derajat.
# Urutan: P, Q, R, S, T
_BASE_THETA = [-70.0, -15.0, 0.0, 15.0, 100.0]
_BASE_A     = [1.2, -5.0, 30.0, -7.5, 0.75]
_BASE_B     = [0.25, 0.10, 0.10, 0.10, 0.40]

# Daftar kondisi (cocok dengan item ComboBox di Tab 4)
CONDITIONS = [
    "Normal sinus rhythm",
    "Sinus tachycardia",
    "Sinus bradycardia",
    "AV block derajat 1",
    "Long QT",
    "Short QT",
    "ST elevation (STEMI)",
    "ST depression (iskemia)",
    "Peaked T (hiperkalemia)",
    "T inversion (iskemia)",
]

# Heart rate default tiap kondisi (bpm)
_DEFAULT_HR = {
    "Sinus tachycardia": 120,
    "Sinus bradycardia": 45,
}

# Keterangan indikasi untuk panel Tab 4 (edukatif, bukan diagnosis klinis)
KETERANGAN = {
    "Normal sinus rhythm":
        "Kondisi: Normal sinus rhythm\n\n"
        "Ciri sinyal:\n- Gelombang P, QRS, T normal\n- Irama teratur 60-100 bpm\n\n"
        "Keterangan: irama jantung normal.",
    "Sinus tachycardia":
        "Kondisi: Sinus tachycardia\n\n"
        "Ciri sinyal:\n- Bentuk normal\n- Laju > 100 bpm\n\n"
        "Kemungkinan indikasi:\ndemam, nyeri, aktivitas, hipertiroid.",
    "Sinus bradycardia":
        "Kondisi: Sinus bradycardia\n\n"
        "Ciri sinyal:\n- Bentuk normal\n- Laju < 60 bpm\n\n"
        "Kemungkinan indikasi:\natlet terlatih, gangguan nodus SA.",
    "AV block derajat 1":
        "Kondisi: AV block derajat 1\n\n"
        "Ciri sinyal:\n- Interval PR memanjang (> 0,20 s)\n- Gelombang P jauh dari QRS\n\n"
        "Kemungkinan indikasi:\nperlambatan konduksi nodus AV.",
    "Long QT":
        "Kondisi: Long QT\n\n"
        "Ciri sinyal:\n- Interval QT memanjang\n- Gelombang T mundur dan melebar\n\n"
        "Kemungkinan indikasi:\nefek obat, gangguan elektrolit, kelainan bawaan.",
    "Short QT":
        "Kondisi: Short QT\n\n"
        "Ciri sinyal:\n- Interval QT memendek\n- Gelombang T lebih awal\n\n"
        "Kemungkinan indikasi:\nhiperkalsemia, kelainan genetik.",
    "ST elevation (STEMI)":
        "Kondisi: ST elevation (STEMI)\n\n"
        "Ciri sinyal:\n- Segmen ST terangkat di atas garis dasar\n- Gelombang T cenderung melebar\n- Kompleks QRS relatif normal\n\n"
        "Kemungkinan indikasi:\nsumbatan arteri koroner akut (serangan jantung).\n\n"
        "Catatan: visualisasi edukatif, bukan alat diagnosis klinis.",
    "ST depression (iskemia)":
        "Kondisi: ST depression (iskemia)\n\n"
        "Ciri sinyal:\n- Segmen ST turun di bawah garis dasar\n\n"
        "Kemungkinan indikasi:\niskemia miokard / angina.",
    "Peaked T (hiperkalemia)":
        "Kondisi: Peaked T (hiperkalemia)\n\n"
        "Ciri sinyal:\n- Gelombang T tinggi dan lancip\n\n"
        "Kemungkinan indikasi:\nkadar kalium serum tinggi.",
    "T inversion (iskemia)":
        "Kondisi: T inversion (iskemia)\n\n"
        "Ciri sinyal:\n- Gelombang T terbalik (negatif)\n\n"
        "Kemungkinan indikasi:\niskemia / strain miokard.",
}


def _preset(condition):
    """Kembalikan (theta_rad, a, b) untuk sebuah kondisi.
    Kondisi tertentu menambah gelombang Gaussian ekstra (mis. elevasi ST)."""
    th = list(_BASE_THETA)
    a = list(_BASE_A)
    b = list(_BASE_B)
    extra = []  # (theta_deg, a, b) tambahan

    if condition == "AV block derajat 1":
        th[0] = -110.0                      # P mundur -> PR memanjang
    elif condition == "Long QT":
        th[4] = 130.0; b[4] = 0.50          # T mundur + melebar
    elif condition == "Short QT":
        th[4] = 80.0                        # T lebih awal
    elif condition == "ST elevation (STEMI)":
        extra.append((55.0, 3.0, 0.5))      # bump ST naik (antara S dan T)
    elif condition == "ST depression (iskemia)":
        extra.append((55.0, -2.0, 0.5))     # ST turun
    elif condition == "Peaked T (hiperkalemia)":
        a[4] = 1.8; b[4] = 0.20             # T tinggi lancip
    elif condition == "T inversion (iskemia)":
        a[4] = -0.75                        # T terbalik

    th = th + [e[0] for e in extra]
    a = a + [e[1] for e in extra]
    b = b + [e[2] for e in extra]
    return np.radians(np.asarray(th, float)), np.asarray(a, float), np.asarray(b, float)


def default_hr(condition):
    return _DEFAULT_HR.get(condition, 60)


def preset_pqrst(condition):
    """Kembalikan 5 baris (wave, theta_deg, a, b) P-Q-R-S-T untuk ditampilkan
    di tabel parameter (hanya tampilan)."""
    th, a, b = _preset(condition)
    deg = np.degrees(th)
    names = ["P", "Q", "R", "S", "T"]
    rows = []
    for i in range(5):
        rows.append((names[i], round(float(deg[i]), 1),
                     round(float(a[i]), 2), round(float(b[i]), 2)))
    return rows


def generate(condition="Normal sinus rhythm", hr=None, fs=256, duration=10.0,
             resp_freq=0.25, resp_amp=0.0, noise=0.0,
             theta=None, a=None, b=None):
    """
    Hasilkan sinyal ECG sintetis.

    Parameter:
      condition : nama kondisi (lihat CONDITIONS) -> memilih set parameter PQRST
      hr        : heart rate (bpm); None -> default kondisi
      fs        : sampling frequency (Hz)
      duration  : durasi sinyal (detik)
      resp_freq : frekuensi napas (Hz) untuk modulasi baseline
      resp_amp  : amplitudo modulasi napas (0 = baseline datar)
      noise     : amplitudo noise acak (0 = tanpa noise)
      theta,a,b : jika diisi, pakai parameter PQRST kustom (theta dalam derajat)
                  -> override 'condition'. Dipakai Tab 3 dari input pengguna.

    Mengembalikan: (t, ecg) dua array numpy.
    """
    if hr is None:
        hr = default_hr(condition)

    if theta is None:
        theta, a, b = _preset(condition)
    else:
        theta = np.radians(np.asarray(theta, float))
        a = np.asarray(a, float)
        b = np.asarray(b, float)

    omega = 2.0 * _PI * hr / 60.0
    dt = 1.0 / fs
    n = int(round(duration * fs))
    t = np.arange(n) * dt
    out = np.empty(n)

    x, y, z = 1.0, 0.0, 0.0

    def deriv(x, y, z, tt):
        alpha = 1.0 - np.sqrt(x * x + y * y)
        th = np.arctan2(y, x)
        dth = np.mod(th - theta + _PI, 2.0 * _PI) - _PI   # bungkus ke [-pi, pi]
        z0 = resp_amp * np.sin(2.0 * _PI * resp_freq * tt)  # baseline napas
        dz = -np.sum(a * dth * np.exp(-(dth * dth) / (2.0 * b * b))) - (z - z0)
        return (alpha * x - omega * y,
                alpha * y + omega * x,
                dz)

    for i in range(n):
        tt = i * dt
        k1 = deriv(x, y, z, tt)
        k2 = deriv(x + 0.5*dt*k1[0], y + 0.5*dt*k1[1], z + 0.5*dt*k1[2], tt + 0.5*dt)
        k3 = deriv(x + 0.5*dt*k2[0], y + 0.5*dt*k2[1], z + 0.5*dt*k2[2], tt + 0.5*dt)
        k4 = deriv(x + dt*k3[0],     y + dt*k3[1],     z + dt*k3[2],     tt + dt)
        x += dt/6.0 * (k1[0] + 2*k2[0] + 2*k3[0] + k4[0])
        y += dt/6.0 * (k1[1] + 2*k2[1] + 2*k3[1] + k4[1])
        z += dt/6.0 * (k1[2] + 2*k2[2] + 2*k3[2] + k4[2])
        out[i] = z

    if noise > 0:
        out = out + noise * np.random.randn(n)

    return t, out


if __name__ == "__main__":
    # uji cepat
    for c in CONDITIONS:
        t, s = generate(c, fs=256, duration=5)
        print(f"{c:28s} n={len(s)} min={s.min():6.2f} max={s.max():6.2f}")
