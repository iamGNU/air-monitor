"""The packet close-up: one LoRa packet drawn large, chirp by chirp, with its parts named.

    dlg = CloseUp(main_window, colours)
    dlg.show_packet(info)     # info: dict(cu, time, label, msg, snr_db, level_db, length) from the window, or None

The picture comes from air_monitor.packet_closeup (made in the receiver process for every LoRa packet).
"""
import pyqtgraph as pg
from pyqtgraph.Qt import QtCore, QtWidgets

import air_monitor as am
import link_health as lh

Qt = QtCore.Qt
CAPTION = ("Each slanted line is one <b>chirp</b>: the radio sweeps across the whole channel. The identical chirps "
           "at the start (<b>preamble</b>) let a receiver lock on; then the <b>sync word</b> and the reversed chirps "
           "mark the <b>start</b>. In the <b>header</b> and <b>data</b> every chirp starts at a different height: "
           "that height is the data.")


class CloseUp(QtWidgets.QDialog):
    def __init__(self, parent, c):
        super().__init__(parent)
        import air_monitor_ui as ui                       # its helpers; imported here, as it imports this file
        self.c = c
        self.setWindowTitle("Packet close-up")
        self.resize(960, 500)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(8)
        self.head = ui.named(QtWidgets.QLabel(), "headline")
        self.head.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sub = ui.named(QtWidgets.QLabel(), "muted")
        v.addWidget(self.head)
        v.addWidget(self.sub)

        self.plot = ui.plot(c)
        self.plot.getAxis("left").setWidth(64)
        lo, hi = (am.CH - am.BW / 2) / 1e6, (am.CH + am.BW / 2) / 1e6
        self.plot.getAxis("left").setTicks([[(lo, f"{lo:.2f}"), (am.CH / 1e6, f"{am.CH / 1e6:.2f}"),
                                             (hi, f"{hi:.2f}")]])                # the channel: edges and centre
        self.img = pg.ImageItem()
        self.img.setColorMap(pg.colormap.get("viridis"))
        self.plot.addItem(self.img)
        edge = pg.mkPen(255, 255, 255, 170, width=1, style=Qt.PenStyle.DashLine)
        for f in (am.CH - am.BW / 2, am.CH + am.BW / 2):                  # the channel's edges
            self.plot.addItem(pg.InfiniteLine(f / 1e6, angle=0, pen=edge, movable=False))
        self.parts = []                                    # the plot items naming the packet's parts
        self.card, lay = ui.card("The packet", "time in ms → · frequency in MHz ↑ · brighter = stronger")
        self.card.setToolTip(ui.tip("A spectrogram of your channel while this packet was on the air: time runs "
                                    "left to right, frequency bottom to top, and brighter means stronger."))
        lay.addWidget(self.plot, 1)
        v.addWidget(self.card, 1)
        self.note = ui.named(QtWidgets.QLabel(), "muted")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        self.caption = QtWidgets.QLabel(CAPTION)
        self.caption.setWordWrap(True)
        v.addWidget(self.caption)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        v.addLayout(row)

    def show_packet(self, info):
        for it in self.parts:
            self.plot.removeItem(it)
        self.parts = []
        if info is None:
            self.head.setText("No close-up for this packet")
            self.sub.setText("")
            self.note.setText("Close-ups are kept for the last 200 packets. Click a newer one.")
            self.note.show()
            self.card.hide()
            return
        self.head.setText(f"{info['label']} · {info['time']} · {info['msg']}")
        bits = [f"{lh.quality_rating(info['snr_db']).word} (SNR {info['snr_db']:.1f} dB)",
                f"level {info['level_db']:.1f} dBFS"]
        if info["length"] is not None:
            bits.append(f"{info['length']} bytes")
        self.sub.setText(" · ".join(bits))
        cu = info["cu"]
        if cu is None:
            self.note.setText("There is no picture of this packet.")
            self.note.show()
            self.card.hide()
            return
        self.card.show()
        self.img.setImage(cu["img"], autoLevels=False, levels=(0, 255))
        self.img.setRect(QtCore.QRectF(cu["x0_ms"], cu["f_lo_mhz"], cu["ms"], cu["f_hi_mhz"] - cu["f_lo_mhz"]))
        self.plot.setXRange(cu["x0_ms"], cu["x0_ms"] + cu["ms"], padding=0)
        self.plot.setYRange(cu["f_lo_mhz"], cu["f_hi_mhz"], padding=0)
        span = cu["f_hi_mhz"] - cu["f_lo_mhz"]
        for i, (name, a, b) in enumerate(cu["parts"]):
            region = pg.LinearRegionItem((a, b), movable=False, brush=pg.mkBrush(255, 255, 255, 30 if i % 2 else 0),
                                         pen=pg.mkPen(255, 255, 255, 110))
            label = pg.TextItem(name, color=(255, 255, 255), anchor=(0.5, 0), fill=pg.mkBrush(0, 0, 0, 140))
            label.setPos((a + b) / 2, cu["f_hi_mhz"] - (0.13 * span if i % 2 else 0))   # staggered: short parts
            for it in (region, label):
                self.plot.addItem(it)
                self.parts.append(it)
        self.note.setText("" if cu["parts"] else "Couldn't find the parts of this packet (it was damaged).")
        self.note.setVisible(bool(self.note.text()))
