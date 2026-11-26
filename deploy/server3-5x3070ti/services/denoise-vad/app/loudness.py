"""Peak −1 dBFS va integrated LUFS −16. summarizatsiya-v2 loudness.py dan."""

from __future__ import annotations

import numpy as np


def _k_weight_sos(sample_rate: int) -> np.ndarray:
    from scipy.signal import tf2sos

    sr = float(sample_rate)
    f0, g_db, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
    k = np.tan(np.pi * f0 / sr)
    vh = 10 ** (g_db / 20.0)
    vb = vh**0.4996667741545416
    a0 = 1.0 + k / q + k * k
    b0, b1, b2 = (vh + vb * k / q + k * k) / a0, 2.0 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0
    a1, a2 = 2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0
    sos1 = tf2sos([b0, b1, b2], [1.0, a1, a2])

    f1, q1 = 38.13547087602444, 0.5003270373238773
    k1 = np.tan(np.pi * f1 / sr)
    a0_2 = 1.0 + k1 / q1 + k1 * k1
    b0_2, b1_2, b2_2 = 1.0 / a0_2, -2.0 / a0_2, 1.0 / a0_2
    a1_2, a2_2 = 2.0 * (k1 * k1 - 1.0) / a0_2, (1.0 - k1 / q1 + k1 * k1) / a0_2
    sos2 = tf2sos([b0_2, b1_2, b2_2], [1.0, a1_2, a2_2])
    return np.vstack([sos1, sos2])


def measure_lufs(audio: np.ndarray, sample_rate: int) -> float:
    from scipy.signal import sosfilt

    mono = np.asarray(audio, dtype=np.float64).reshape(-1)
    if mono.size < max(16, int(sample_rate * 0.05)):
        return -70.0
    weighted = sosfilt(_k_weight_sos(int(sample_rate)), mono)
    block = max(1, int(0.4 * sample_rate))
    hop = max(1, int(0.1 * sample_rate))
    powers = [
        float(np.mean(weighted[i : i + block] ** 2))
        for i in range(0, mono.size - block + 1, hop)
    ]
    if not powers:
        ms = float(np.mean(weighted * weighted))
        return -70.0 if ms < 1e-12 else float(-0.691 + 10.0 * np.log10(ms))
    abs_thresh = 10 ** ((-70.0 + 0.691) / 10.0)
    gated = [p for p in powers if p > abs_thresh]
    if not gated:
        return -70.0
    rel = float(np.mean(gated)) * (10 ** (-1.0))
    gated2 = [p for p in gated if p > rel] or gated
    mean2 = float(np.mean(gated2))
    if mean2 < 1e-12:
        return -70.0
    return float(-0.691 + 10.0 * np.log10(mean2))


def peak_ceiling(audio: np.ndarray, peak_dbfs: float) -> np.ndarray:
    mono = np.asarray(audio, dtype=np.float32).reshape(-1)
    if mono.size == 0:
        return mono
    peak = float(np.max(np.abs(mono)))
    target = float(10.0 ** (peak_dbfs / 20.0))
    if peak <= target or peak < 1e-12:
        return mono
    return (mono * (target / peak)).astype(np.float32)


def normalize_loudness(
    audio: np.ndarray,
    sample_rate: int,
    *,
    target_lufs: float,
    peak_dbfs: float,
) -> tuple[np.ndarray, dict]:
    mono = np.asarray(audio, dtype=np.float32).reshape(-1)
    if mono.size == 0:
        return mono, {"lufs_in": None, "lufs_out": None, "gain_db": 0.0}
    lufs_in = measure_lufs(mono, sample_rate)
    if lufs_in <= -70.0:
        out = peak_ceiling(mono, peak_dbfs)
        return out, {"lufs_in": round(lufs_in, 2), "lufs_out": round(measure_lufs(out, sample_rate), 2), "gain_db": 0.0}
    gain_db = float(np.clip(target_lufs - lufs_in, -24.0, 24.0))
    gained = (mono * (10.0 ** (gain_db / 20.0))).astype(np.float32)
    out = peak_ceiling(gained, peak_dbfs)
    return out, {
        "lufs_in": round(lufs_in, 2),
        "lufs_out": round(measure_lufs(out, sample_rate), 2),
        "gain_db": round(gain_db, 2),
        "target_lufs": target_lufs,
        "target_peak_dbfs": peak_dbfs,
    }
