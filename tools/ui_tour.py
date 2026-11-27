"""The guided tour: dims the window except one part at a time, and explains that part in a sentence or two.

    tour = Tour(window.centralWidget(), [Step(widget_or_widgets, "Title", "Text"), ...], accent)
    tour.start()                      # Back / Next / Skip, ←/→, Enter, Space, Esc; finished() when done or skipped

Steps whose widgets are all hidden are skipped, so one list fits the simple view and the details view.
"""
import collections

from pyqtgraph.Qt import QtCore, QtGui, QtWidgets

Qt = QtCore.Qt
Step = collections.namedtuple("Step", "targets title text")
PAD = 6                                       # space around the highlighted part
CARD_W = 360
KEYS = (Qt.Key.Key_Escape, Qt.Key.Key_Right, Qt.Key.Key_Left, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)


def _named(widget, name):
    widget.setObjectName(name)                # styled by the window's stylesheet
    return widget


class Tour(QtWidgets.QWidget):
    finished = QtCore.pyqtSignal()

    def __init__(self, parent, steps, accent="#2563eb"):
        super().__init__(parent)
        self.all_steps = list(steps)
        self.steps = []
        self.accent = QtGui.QColor(accent)
        self.i = 0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.card = _named(QtWidgets.QFrame(self), "card")
        self.card.setFixedWidth(CARD_W)
        v = QtWidgets.QVBoxLayout(self.card)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(8)
        self.title = _named(QtWidgets.QLabel(), "headline")
        self.text = QtWidgets.QLabel()
        self.text.setWordWrap(True)
        v.addWidget(self.title)
        v.addWidget(self.text)
        row = QtWidgets.QHBoxLayout()
        self.count = _named(QtWidgets.QLabel(), "hint")
        row.addWidget(self.count)
        row.addStretch(1)
        self.skip = _named(QtWidgets.QPushButton("Skip tour"), "link")
        self.back = QtWidgets.QPushButton("Back")
        self.next = _named(QtWidgets.QPushButton("Next"), "primary")
        for b in (self.skip, self.back, self.next):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            row.addWidget(b)
        v.addLayout(row)
        self.skip.clicked.connect(self.finish)
        self.back.clicked.connect(lambda: self.go(-1))
        self.next.clicked.connect(lambda: self.go(+1))
        parent.installEventFilter(self)
        self.hide()

    # ----- control
    def visible_steps(self):
        out = []
        for st in self.all_steps:
            ws = st.targets if isinstance(st.targets, (list, tuple)) else [st.targets]
            ws = [w for w in ws if w is not None and w.isVisible()]
            if ws:
                out.append(Step(ws, st.title, st.text))
        return out

    def start(self):
        self.steps = self.visible_steps()
        if not self.steps:
            self.finish()
            return
        self.i = 0
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        self.place()

    def go(self, d):
        if self.i + d >= len(self.steps):
            self.finish()
            return
        self.i = max(0, self.i + d)
        self.place()

    def finish(self):
        self.parentWidget().removeEventFilter(self)
        self.hide()
        self.finished.emit()
        self.deleteLater()

    # ----- drawing
    def hole(self):
        rect = QtCore.QRect()
        for w in self.steps[self.i].targets:
            r = QtCore.QRect(w.mapTo(self.parentWidget(), QtCore.QPoint(0, 0)), w.size())
            rect = r if rect.isNull() else rect.united(r)
        return rect.adjusted(-PAD, -PAD, PAD, PAD)

    def place(self):
        st = self.steps[self.i]
        self.title.setText(st.title)
        self.text.setText(st.text)
        self.count.setText(f"{self.i + 1} of {len(self.steps)}")
        self.back.setEnabled(self.i > 0)
        self.next.setText("Done" if self.i == len(self.steps) - 1 else "Next")
        lay = self.card.layout()                           # the height the wrapped text needs at the card's width
        lay.invalidate()                                   # (adjustSize guesses it, and with larger fonts the
        self.card.resize(CARD_W, lay.totalHeightForWidth(CARD_W))    # text ends up squeezed under the title)
        h, area, cw, ch = self.hole(), self.rect(), self.card.width(), self.card.height()
        x = min(max(h.center().x() - cw // 2, 12), area.width() - cw - 12)
        if h.bottom() + 12 + ch <= area.height():          # below the part, else above, else over it
            y = h.bottom() + 12
        elif h.top() - 12 - ch >= 0:
            y = h.top() - 12 - ch
        else:
            y = max(12, min(h.center().y() - ch // 2, area.height() - ch - 12))
        self.card.move(x, y)
        self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        full = QtGui.QPainterPath()
        full.addRect(QtCore.QRectF(self.rect()))
        hole = QtGui.QPainterPath()
        hole.addRoundedRect(QtCore.QRectF(self.hole()), 10, 10)
        p.fillPath(full.subtracted(hole), QtGui.QColor(0, 0, 0, 150))
        p.setPen(QtGui.QPen(self.accent, 2))
        p.drawPath(hole)
        p.end()

    # ----- input
    def eventFilter(self, obj, ev):
        if ev.type() == QtCore.QEvent.Type.Resize and self.isVisible():
            self.setGeometry(self.parentWidget().rect())
            self.place()
        return False

    def event(self, ev):
        if ev.type() == QtCore.QEvent.Type.ShortcutOverride and ev.key() in KEYS:
            ev.accept()                                    # these keys move the tour, not the window's shortcuts
            return True                                    # (Space would otherwise start or stop listening)
        return super().event(ev)

    def keyPressEvent(self, ev):
        key = ev.key()
        if key == Qt.Key.Key_Escape:
            self.finish()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.go(+1)
        elif key == Qt.Key.Key_Left:
            self.go(-1)

    def mousePressEvent(self, ev):                         # clicks outside the card don't reach the window
        ev.accept()
