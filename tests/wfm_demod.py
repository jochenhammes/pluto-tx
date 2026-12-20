"""Offline WFM stereo demodulator for tests and on-air checks of `pluto-cli tx wfm`."""
import numpy as np

MPX_RATE = 192_000


def _lowpass(x, fs, cutoff):
    spectrum = np.fft.rfft(x)
    spectrum[np.fft.rfftfreq(len(x), 1 / fs) > cutoff] = 0
    return np.fft.irfft(spectrum, len(x))


def discriminate(iq, fs):
    """IQ -> instantaneous frequency in Hz at MPX_RATE; fs must be an integer multiple of it.
    Returns (frequency without its mean, carrier offset)."""
    step = int(round(fs / MPX_RATE))
    spectrum = np.fft.fft(iq)
    freqs = np.fft.fftfreq(len(iq), 1 / fs)
    power = np.abs(spectrum) ** 2
    spectrum[np.abs(freqs) > 250_000] = 0  # room for the signal and some oscillator offset
    x = np.fft.ifft(spectrum)
    f = np.angle(x[1:] * np.conj(x[:-1])) * fs / (2 * np.pi)
    f = _lowpass(f, fs, 90_000)[::step]
    offset = float(np.mean(f))
    return f - offset, offset


def tone(x, hz, fs=MPX_RATE):
    """Complex amplitude of the tone at hz."""
    n = np.arange(len(x))
    w = np.hanning(len(x))
    return 2 * np.sum(x * w * np.exp(-2j * np.pi * hz * n / fs)) / np.sum(w)


def decode(mpx):
    """(left, right, pilot amplitude) in the units of mpx; the pilot's phase locks the subcarrier."""
    pilot = tone(mpx, 19_000)
    n = np.arange(len(mpx))
    theta = 2 * np.pi * 19_000 * n / MPX_RATE + np.angle(pilot) + np.pi / 2  # pilot = |p| sin(theta)
    mid = _lowpass(mpx, MPX_RATE, 16_000)
    side = _lowpass(2 * mpx * np.sin(2 * theta), MPX_RATE, 16_000)
    return mid + side, mid - side, abs(pilot)
