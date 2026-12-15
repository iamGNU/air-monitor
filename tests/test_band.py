"""The whole-band view's numbers (tools/band.py): reading hackrf_sweep, how busy, Wi-Fi channels."""
import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
import band  # noqa: E402

REAL = os.path.join(HERE, "data", "hackrf_sweep.csv")    # 3 sweeps and the start of a 4th, from a HackRF Pro
BIN = 20e6 / 84                                          # what hackrf_sweep makes of -w 250000


def sweep_lines(levels, t="12:00:00.000000"):
    """One sweep as hackrf_sweep prints it: 5 MHz lines, interleaved like the real thing. levels(f_hz) -> dB."""
    starts = []
    for base in range(int(band.F_LO), int(band.F_HI), 20_000_000):
        starts += [base, base + 10_000_000, base + 5_000_000, base + 15_000_000]
    out = []
    for lo in starts:
        vals = [levels(lo + (j + 0.5) * BIN) for j in range(21)]
        out.append(f"2026-11-27, {t}, {lo}, {lo + 5_000_000}, {BIN:.2f}, 84, " +
                   ", ".join(f"{v:.2f}" for v in vals))
    return "\n".join(out) + "\n"


def busy_band(sweeps=200, seed=1):
    """Noise at -72 dB, Wi-Fi channel 6 busy every other sweep, Bluetooth at 2402 MHz now and then."""
    rng = np.random.default_rng(seed)
    text = []
    for k in range(sweeps):
        wifi, ble = k % 2 == 0, k % 10 == 0

        def levels(f):
            v = -72 + rng.normal(0, 1)
            if wifi and abs(f - band.WIFI[6]) < 9e6:
                v = -40 + rng.normal(0, 1)
            if ble and abs(f - 2402e6) < 0.6e6:
                v = -45
            return v
        text.append(sweep_lines(levels))
    return "".join(text)


class Parser(unittest.TestCase):
    def test_real_hackrf_sweep_output(self):
        with open(REAL) as f:
            text = f.read()
        p = band.SweepParser()
        rows = []
        for i in range(0, len(text), 777):                       # arrives in pieces, mid-line
            rows += p.feed(text[i:i + 777])
        self.assertEqual(len(rows), 3)
        self.assertAlmostEqual(p.bin_hz, BIN, places=1)
        self.assertEqual(len(p.freqs), 420)
        for r in rows:
            self.assertFalse(np.isnan(r).any())
            self.assertTrue(((r > -110) & (r < 0)).all())

    def test_places_each_line(self):
        text = sweep_lines(lambda f: -100 + (f - band.F_LO) / 1e6)  # the level tells where a value belongs
        junk = "\n\ngarbage\n1, 2\n2026-11-27, 12:00:00, x, y, z, 84, 1, 2\n"
        p = band.SweepParser()
        rows = p.feed(text + junk + sweep_lines(lambda f: 0))      # the next sweep's start ends the first
        self.assertEqual(len(rows), 1)
        self.assertTrue(np.allclose(rows[0], -100 + (p.freqs - band.F_LO) / 1e6, atol=0.01))

    def test_command(self):
        self.assertEqual(band.sweep_command(16, 20), ["hackrf_sweep", "-f", "2400:2500", "-w", "250000", "-l", "16",
                                                       "-g", "20", "-a", "0"])


class Busy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = band.SweepParser()
        rows = p.feed(busy_band())
        cls.occ = band.Occupancy(p.freqs)
        for r in rows:
            cls.occ.add(r)

    def test_shares(self):
        self.assertAlmostEqual(self.occ.busy(2439.2e6, 2440.8e6), 0.5, delta=0.02)      # inside Wi-Fi 6
        self.assertLess(self.occ.busy(2470e6, 2480e6), 0.01)                           # quiet
        self.assertAlmostEqual(self.occ.busy(2401.8e6, 2402.2e6), 0.1, delta=0.02)     # Bluetooth

    def test_quiet_spots(self):
        bw = 1.625e6
        spots = self.occ.quiet_spots(bw)
        self.assertEqual(len(spots), 3)
        for c, share in spots:
            self.assertLess(share, 0.01)
            self.assertTrue(band.F_LO + bw / 2 <= c <= band.ISM_HI - bw / 2, c)    # a whole channel in the band
            self.assertGreater(abs(c - band.WIFI[6]), 9e6 + bw / 2)                   # not in busy Wi-Fi
        cs = [c for c, _ in spots]
        self.assertTrue(all(abs(a - b) >= 2 * bw for a in cs for b in cs if a != b))

    def test_missing_bins_are_not_busy(self):
        occ = band.Occupancy(np.arange(10.0))
        row = np.full(10, -70.0)
        row[3] = np.nan
        occ.add(row)
        self.assertEqual(occ.share()[3], 0)


class WiFi(unittest.TestCase):
    def test_channels(self):
        self.assertEqual(band.wifi_channels(2440e6, 1.625e6), [6, 5, 7, 8])
        self.assertIn("Wi-Fi channel 6, one of the three", band.wifi_words(2440e6, 1.625e6))
        self.assertEqual(band.wifi_words(2483e6, 0.2e6), "outside the Wi-Fi channels")
        self.assertEqual(band.wifi_words(2477e6, 1.625e6), "inside Wi-Fi channels 12 and 13")


if __name__ == "__main__":
    unittest.main()
