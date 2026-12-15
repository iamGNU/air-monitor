"""The band view: the whole 2.4 GHz band (2400-2500 MHz) live from hackrf_sweep, with the Wi-Fi channels, Bluetooth's
calling channels and your LoRa channel marked, how busy each part is, and quieter places for your channel.

    dlg = BandView(main_window, colours, lna, vga)
    dlg.start()               # runs hackrf_sweep; the HackRF must be free (the window stops listening first)
    dlg.exec()                # closing it stops hackrf_sweep and waits until the HackRF is free again

The numbers (sweep reading, how busy, Wi-Fi channels) are in band.py.
"""
import re
import shutil

import numpy as np
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

import air_monitor as am
import band
import link_health as lh

Qt = QtCore.Qt
ROW_MS = 100                     # one waterfall row: the sweeps of 100 ms, averaged (busier = brighter)
ROWS = 200                       # 20 s
SUMMARY_SWEEPS = 200             # sweeps (about 2 s) before saying how busy your channel is
SPAN_DB = 50                     # the spectrum shows the noise floor up to this far above it


def pct(share):
    return "under 1 %" if share < 0.005 else f"{100 * share:.0f} %"


class BandView(QtWidgets.QDialog):
    def __init__(self, parent, c, lna, vga, command=None):
        super().__init__(parent)
        import air_monitor_ui as ui                       # its helpers; imported here, as it imports this file
        self.c = c
        self.command = command or band.sweep_command(lna, vga)
        self.setWindowTitle("The whole 2.4 GHz band")
        self.resize(1100, 780)
        self.parser = band.SweepParser()
        self.occ = self.peak = self.wf = None
        self.acc, self.n_acc = None, 0                    # the sum of this row's sweeps (dB), and how many
        self.sweeps, self.ticks = 0, 0
        self.proc, self.err, self.closing = None, b"", False
        self.lo_ch, self.hi_ch = (am.CH - am.BW / 2) / 1e6, (am.CH + am.BW / 2) / 1e6

        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(10)
        self.status = ui.StatusCard(c)
        v.addWidget(self.status)

        self.spec = ui.plot(c)
        self.spec.setXRange(band.F_LO / 1e6, band.F_HI / 1e6, padding=0)
        self.c_peak = self.spec.plot(pen=pg.mkPen("#e0a030", width=1))
        self.c_now = self.spec.plot(pen=pg.mkPen("#3a8fd8", width=1))
        f, lay = ui.card("Spectrum", "now, on average (blue), and the highest so far (orange) · MHz")
        f.setToolTip(ui.tip("Everything the HackRF hears from 2400 to 2500 MHz. The shaded boxes are the three "
                            "Wi-Fi channels most networks use; the dotted lines are Bluetooth's calling channels; "
                            "green is your LoRa channel."))
        lay.addWidget(self.spec, 1)
        v.addWidget(f, 2)

        self.wfw = ui.plot(c)
        self.img = pg.ImageItem()
        self.img.setColorMap(pg.colormap.get("viridis"))
        self.wfw.addItem(self.img)
        self.wfw.setXLink(self.spec)
        self.wfw.setYRange(0, ROWS, padding=0)
        self.wfw.getAxis("left").setTicks([[(ROWS - 8, "now"), (ROWS / 2, "10 s ago"), (12, "20 s ago")]])
        self.wfw.getAxis("left").setWidth(64)
        self.spec.getAxis("left").setWidth(64)
        f, lay = ui.card("What's on the air", "last 20 s · newest at the top · brighter = stronger · MHz")
        f.setToolTip(ui.tip("A waterfall of the whole band: each row is 100 ms, newest at the top. The busier a "
                            "frequency, the brighter it is: wide bright bands are Wi-Fi networks."))
        lay.addWidget(self.wfw, 1)
        v.addWidget(f, 4)

        self.busyw = ui.plot(c)
        self.busyw.setXLink(self.spec)
        self.busyw.setYRange(0, 105, padding=0)
        self.busyw.getAxis("left").setTicks([[(0, "0"), (50, "50 %")]])
        self.busyw.getAxis("left").setWidth(64)
        self.mhz = np.arange(band.F_LO / 1e6, band.F_HI / 1e6) + 0.5
        own = (self.mhz + 0.5 > self.lo_ch) & (self.mhz - 0.5 < self.hi_ch)
        self.bar_brushes = [pg.mkBrush(c["accent"] if o else c["muted"]) for o in own]
        self.bars = pg.BarGraphItem(x=self.mhz, height=np.zeros(len(self.mhz)), width=0.8,
                                    brushes=self.bar_brushes, pen=None)
        self.busyw.addItem(self.bars)
        f, lay = ui.card("How busy", "share of the time each MHz was in use, since this view opened · "
                                     "your channel in blue")
        lay.addWidget(self.busyw, 1)
        v.addWidget(f, 1)

        for p in (self.spec, self.wfw, self.busyw):          # fixed views: the band, always
            p.getViewBox().disableAutoRange()
            p.setXRange(band.F_LO / 1e6, band.F_HI / 1e6, padding=0)
        self.marks()
        hint = ui.named(QtWidgets.QLabel(
            "Bright = busy. The wide bright bands are Wi-Fi networks; the dotted lines mark Bluetooth's calling "
            "channels. Listening on your channel is paused while this view is open. To move to a quieter place, the nodes "
            "and air-monitor.toml must both change."), "hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.retry = QtWidgets.QPushButton("Try again")
        self.retry.clicked.connect(self.start)
        self.retry.hide()
        close = ui.named(QtWidgets.QPushButton("Close"), "primary")
        close.clicked.connect(self.accept)
        row.addWidget(self.retry)
        row.addWidget(close)
        v.addLayout(row)

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(ROW_MS)
        self.timer.timeout.connect(self.tick)

    # ----- marks: your channel, Wi-Fi, Bluetooth, the end of the band
    def marks(self):
        green = pg.mkBrush(46, 157, 79, 70)
        for p in (self.spec, self.wfw, self.busyw):
            p.addItem(pg.LinearRegionItem((band.ISM_HI / 1e6, band.F_HI / 1e6), movable=False,
                                          brush=pg.mkBrush(128, 128, 128, 50), pen=pg.mkPen(None)))
        self.spec.addItem(pg.LinearRegionItem((self.lo_ch, self.hi_ch), movable=False, brush=green,
                                              pen=pg.mkPen(None)))
        edge = pg.mkPen(255, 255, 255, 170, width=1, style=Qt.PenStyle.DashLine)
        for x in (self.lo_ch, self.hi_ch):
            self.wfw.addItem(pg.InfiniteLine(x, angle=90, pen=edge, movable=False))
        self.wifi_boxes = []
        see_through = QtGui.QColor(self.c["accent"])
        see_through.setAlpha(28)
        for n in band.WIFI_COMMON:
            centre = band.WIFI[n] / 1e6
            box = pg.LinearRegionItem((centre - 10, centre + 10), movable=False, pen=pg.mkPen(None),
                                      brush=pg.mkBrush(see_through))
            self.spec.addItem(box)
            self.wifi_boxes.append(box)
        dots = pg.mkPen(self.c["muted"], width=1, style=Qt.PenStyle.DotLine)
        for f in band.BLE_ADV:
            for p in (self.spec, self.wfw):
                p.addItem(pg.InfiniteLine(f / 1e6, angle=90, pen=dots, movable=False))
        self.labels = []                                  # placed once the level of the band is known

    def place_labels(self, top):
        """Name the marks along the top of the spectrum (top: its highest level shown)."""
        def label(text, x, colour=(255, 255, 255)):
            it = pg.TextItem(text, color=colour, anchor=(0.5, 0), fill=pg.mkBrush(0, 0, 0, 120))
            it.setPos(x, top)
            self.spec.addItem(it)
            self.labels.append(it)
        for n in band.WIFI_COMMON:
            label(f"Wi-Fi {n}", band.WIFI[n] / 1e6)
        label("outside the band", (band.ISM_HI + band.F_HI) / 2e6)
        it = pg.TextItem("your channel", color=(255, 255, 255), anchor=(0.5, 1), fill=pg.mkBrush(0, 0, 0, 120))
        it.setPos(am.CH / 1e6, top - SPAN_DB - 5)          # at the bottom, under the Wi-Fi names
        self.spec.addItem(it)
        self.labels.append(it)
        wl = pg.TextItem("your channel", color=(255, 255, 255), anchor=(0.5, 0), fill=pg.mkBrush(0, 0, 0, 120))
        wl.setPos(am.CH / 1e6, ROWS)
        self.wfw.addItem(wl)
        self.labels.append(wl)

    # ----- hackrf_sweep
    def start(self):
        self.retry.hide()
        exe = shutil.which(self.command[0])
        if exe is None:
            self.status.set(lh.Status(
                "bad", "HackRF software isn't installed",
                "The band view needs hackrf_sweep, one of the HackRF tools. Install them (sudo apt install hackrf, "
                "or on Windows see the README), then press Try again.", None))
            self.retry.show()
            return
        self.err, self.closing = b"", False
        self.proc = QtCore.QProcess(self)
        self.proc.readyReadStandardOutput.connect(self.read_out)
        self.proc.readyReadStandardError.connect(self.read_err)
        self.proc.finished.connect(self.proc_ended)
        self.proc.errorOccurred.connect(self.proc_failed)
        self.proc.start(exe, self.command[1:])
        self.timer.start()
        self.status.set(lh.Status("idle", "Looking across 2400–2500 MHz…",
                                  "The HackRF sweeps the whole band about a hundred times a second.", None))

    def stop(self):
        """Stop hackrf_sweep and wait until it has let go of the HackRF."""
        self.closing = True
        self.timer.stop()
        p, self.proc = self.proc, None
        if p is not None and p.state() != QtCore.QProcess.ProcessState.NotRunning:
            p.terminate()                                 # hackrf_sweep closes the HackRF on SIGTERM
            if not p.waitForFinished(2000):
                p.kill()
                p.waitForFinished(1000)

    def done(self, result):                               # Close, Esc and the window's close button all end here
        self.stop()
        super().done(result)

    def read_out(self):
        if self.proc is not None:
            self.feed(bytes(self.proc.readAllStandardOutput()).decode(errors="replace"))

    def read_err(self):
        if self.proc is not None:
            self.err = (self.err + bytes(self.proc.readAllStandardError()))[-4000:]

    def proc_ended(self, *_):
        if not self.closing:
            self.failed(self.err.decode(errors="replace").strip() or "hackrf_sweep stopped")

    def proc_failed(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart and not self.closing:
            self.failed(f"hackrf_sweep could not start: {self.proc.errorString() if self.proc else ''}")

    def failed(self, raw):
        self.timer.stop()
        self.proc = None
        head, detail = lh.friendly_error(raw)
        detail = re.sub(r"\b[Tt]hen press Start( again)?\.", lambda m: m.group(0)[0] + "hen press Try again.",
                        detail)
        self.status.set(lh.Status("bad", head, detail, None), tech=raw)
        self.retry.show()

    # ----- data
    def feed(self, text):
        for row in self.parser.feed(text):
            if self.occ is None:
                self.first(row)
            self.occ.add(row)
            self.acc = row.copy() if self.acc is None else self.acc + row
            self.n_acc += 1
            self.peak = row.copy() if self.peak is None else np.fmax(self.peak, row)
            self.sweeps += 1

    def first(self, row):
        """The first sweep: set up the grid, and the levels shown from its noise floor."""
        self.freqs = self.parser.freqs / 1e6
        self.occ = band.Occupancy(self.parser.freqs)
        self.wf = np.full((ROWS, len(self.freqs)), np.nan, np.float32)
        self.wf_rect = QtCore.QRectF(band.F_LO / 1e6, 0, (band.F_HI - band.F_LO) / 1e6, ROWS)
        self.floor = float(np.nanpercentile(row, band.FLOOR_PCT))
        self.spec.setYRange(self.floor - 6, self.floor + SPAN_DB, padding=0)
        self.spec.getAxis("left").setTicks([[(self.floor, "noise"), (self.floor + 20, "+20 dB"),
                                             (self.floor + 40, "+40 dB")]])
        self.place_labels(self.floor + SPAN_DB)

    def tick(self):
        """Every ROW_MS: a new waterfall row; every second: the busy chart and what it means."""
        if self.acc is None:
            return
        now = self.acc / self.n_acc
        self.acc, self.n_acc = None, 0
        self.wf = np.roll(self.wf, 1, axis=0)
        self.wf[0] = now
        self.img.setImage(self.wf[::-1].T, autoLevels=False, levels=(self.floor - 3, self.floor + 30))
        self.img.setRect(self.wf_rect)
        self.c_now.setData(self.freqs, now)
        self.c_peak.setData(self.freqs, self.peak)
        self.ticks += 1
        if self.ticks % 10 == 1:
            self.summarise()

    def summarise(self):
        share = self.occ.share()
        per_mhz = [100 * share[(self.freqs >= m - 0.5) & (self.freqs < m + 0.5)].mean() for m in self.mhz]
        self.bars.setOpts(height=per_mhz)
        if self.sweeps < SUMMARY_SWEEPS:
            return
        f, bw = am.CH, am.BW
        own = self.occ.busy(f - bw / 2, f + bw / 2)
        quiet = [(q, s) for q, s in self.occ.quiet_spots(bw)          # only clearly quieter places
                 if own - s >= 0.05 and s <= own / 2 and abs(q - f) > bw]
        detail = f"It is {band.wifi_words(f, bw)}."
        if quiet:
            detail += " Quieter places for it: " + ", ".join(f"{q / 1e6:.1f} MHz ({pct(s)})" for q, s in quiet) + "."
        else:
            detail += " No place in the band is much quieter right now."
        level = "ok" if own < 0.1 else "warn"
        self.status.set(lh.Status(level, f"Your channel ({f / 1e6:g} MHz) is busy {pct(own)} of the time", detail,
                                  None))
