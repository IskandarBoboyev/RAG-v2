"""Butterworth bandpass — studio radio_prefilter (120–3800 Hz, 2-tartib)."""

from __future__ import annotations

import numpy as np

from app.config import BANDPASS_HIGH_HZ, BANDPASS_LOW_HZ, BANDPASS_ORDER


def butterworth_bandpass(audio: np.ndarray, sample_rate: int) -> np.ndarray:
    from scipy.signal import butter, sosfilt

    mono = np.asarray(audio, dtype=np.float32).reshape(-1)
    if mono.size == 0:
        return mono
    sr = int(sample_rate)
    nyq = 0.5 * sr
    lo = max(10.0, min(float(BANDPASS_LOW_HZ), nyq * 0.45))
    hi = max(lo + 20.0, min(float(BANDPASS_HIGH_HZ), nyq * 0.98))
    sos = butter(int(BANDPASS_ORDER), [lo / nyq, hi / nyq], btype="bandpass", output="sos")
    return sosfilt(sos, mono.astype(np.float64)).astype(np.float32)
