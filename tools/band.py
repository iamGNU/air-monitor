"""The whole 2.4 GHz band, as hackrf_sweep sees it: the sweep reader, how busy each part of the band is, and where
the Wi-Fi and Bluetooth channels sit. Used by the band view (ui_band.py); no Qt here.

hackrf_sweep prints CSV lines, each covering 5 MHz of one sweep (the lines of a sweep arrive interleaved):
    date, time, hz_low, hz_high, hz_bin_width, num_samples, dB, dB, ...
"""
import numpy as np

F_LO, F_HI = 2400e6, 2500e6          # what the view shows
ISM_HI = 2483.5e6                    # the 2.4 GHz band ends here (2400-2483.5 MHz is allowed almost everywhere)
BIN_HZ = 250_000                     # asked for; hackrf_sweep rounds its FFT size, giving 238 kHz
BUSY_DB = 12.0                       # "busy": this far above the band's noise floor (a sweep is one FFT per
FLOOR_PCT = 25                       # bin, so noise alone often pokes 6-8 dB above this percentile; 12 dB keeps
                                     # empty parts of the band under 1 % busy)
WIFI = {n: 2407e6 + 5e6 * n for n in range(1, 14)}         # Wi-Fi channel centres; each is 20 MHz wide
WIFI_WIDE = 20e6
WIFI_COMMON = (1, 6, 11)             # the three that don't overlap: most Wi-Fi uses one of them
BLE_ADV = (2402e6, 2426e6, 2480e6)   # Bluetooth LE's three advertising ("calling") channels


def sweep_command(lna, vga, exe="hackrf_sweep"):
    return [exe, "-f", f"{F_LO / 1e6:.0f}:{F_HI / 1e6:.0f}", "-w", str(BIN_HZ), "-l", str(int(lna)),
            "-g", str(int(vga)), "-a", "0"]


class SweepParser:
    """Turns hackrf_sweep's output into whole sweeps on a fixed grid from F_LO to F_HI (dB, NaN where nothing
    was measured). feed() takes text as it arrives, in any pieces, and returns the sweeps it completed."""

    def __init__(self):
        self.partial = ""
        self.bin_hz = None
        self.freqs = None                # bin centres (Hz)
        self.row = None
        self.lowest = None               # a sweep starts again when this line comes round

    def _grid(self, bin_hz):
        self.bin_hz = bin_hz
        n = int(round((F_HI - F_LO) / bin_hz))
        self.freqs = F_LO + (np.arange(n) + 0.5) * bin_hz
        self.row = np.full(n, np.nan)

    def feed(self, text):
        lines = (self.partial + text).split("\n")
        self.partial = lines.pop()
        out = []
        for line in lines:
            f = line.split(",")
            if len(f) < 7:
                continue
            try:
                lo, bin_hz = float(f[2]), float(f[4])
                vals = np.array(f[6:], float)
            except ValueError:
                continue
            if bin_hz <= 0:
                continue
            if self.bin_hz is None:
                self._grid(bin_hz)
            if self.lowest is None or lo < self.lowest:
                self.lowest = lo
            elif lo == self.lowest and not np.isnan(self.row).all():      # back at the start: a sweep is done
                out.append(self.row)
                self.row = np.full(len(self.row), np.nan)
            i = int(round((lo - F_LO) / self.bin_hz))
            j0, j1 = max(i, 0), min(i + len(vals), len(self.row))
            if j1 > j0:
                self.row[j0:j1] = vals[j0 - i:j1 - i]
        return out


class Occupancy:
    """How often each bin is busy: more than BUSY_DB above that sweep's noise floor (its FLOOR_PCT percentile)."""

    def __init__(self, freqs):
        self.freqs = np.asarray(freqs)
        self.hits = np.zeros(len(self.freqs))
        self.sweeps = 0

    def add(self, row):
        floor = np.nanpercentile(row, FLOOR_PCT)
        self.hits += row > floor + BUSY_DB                    # bins not measured (NaN) count as quiet
        self.sweeps += 1

    def share(self):
        return self.hits / max(self.sweeps, 1)

    def busy(self, lo, hi):
        """Share of the time (0-1) the span lo..hi Hz was busy (its bins' average)."""
        sel = (self.freqs > lo) & (self.freqs < hi)
        return float(self.share()[sel].mean()) if sel.any() else 0.0

    def quiet_spots(self, width, n=3, lo=F_LO, hi=ISM_HI, margin=0.5e6, step=0.25e6):
        """The n least busy places for a channel this wide inside lo..hi (keeping margin from the edges), at least
        two channel widths apart: [(centre Hz, share 0-1)], quietest first."""
        centres = np.arange(lo + width / 2 + margin, hi - width / 2 - margin + 1, step)
        scored = sorted((self.busy(c - width / 2, c + width / 2), c) for c in centres)
        out = []
        for share, c in scored:
            if all(abs(c - o) >= 2 * width for o, _ in out):
                out.append((float(c), share))
            if len(out) == n:
                break
        return out


def wifi_channels(f, bw):
    """The Wi-Fi channels overlapping the span f +- bw/2, the commonly used ones first."""
    hit = [n for n, c in WIFI.items() if abs(c - f) < (WIFI_WIDE + bw) / 2]
    return sorted(hit, key=lambda n: (n not in WIFI_COMMON, n))


def wifi_words(f, bw):
    """'inside Wi-Fi channel 6, one of the three most Wi-Fi uses', in plain words."""
    hit = wifi_channels(f, bw)
    if not hit:
        return "outside the Wi-Fi channels"
    if hit[0] in WIFI_COMMON:
        return f"inside Wi-Fi channel {hit[0]}, one of the three that most Wi-Fi uses"
    names = " and ".join(str(n) for n in hit[:2])
    return f"inside Wi-Fi channel{'s' if len(hit) > 1 else ''} {names}"
