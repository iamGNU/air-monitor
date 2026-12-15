"""Smoke test for the window, drawn offscreen: the demo, the details view and replaying a recording.
Packet logs and saved choices go to a temp folder, never to logs/ or the user's settings."""
import os
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import air_monitor as am  # noqa: E402
import demo_capture  # noqa: E402
import test_band  # noqa: E402  (sweeps as hackrf_sweep prints them)

try:
    from pyqtgraph.Qt import QtCore, QtWidgets
    import air_monitor_ui as ui
except ImportError:                                   # PyQt6 or pyqtgraph not installed
    ui = None


def packet(seq=None, kind="ok", t=0.0, data=None):
    """A decoded packet as the receiver reports it; by default a v0.1 counter packet (0xA5 + 16-bit counter)."""
    data = bytes([0xA5, seq & 255, seq >> 8]) if data is None else data
    return dict(kind=kind, stream_s=t, wall=time.time(), level_db=-20.0, snr_db=12.0, data=data, dt_ms=97.0,
                dur_ms=2.8, length=len(data), crc_ok=kind == "ok", header_ok=True, cfo_khz=-38.0, sync=(8, 16))


def wait_for(cond, timeout):
    end = time.time() + timeout
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return cond()


@unittest.skipIf(ui is None, "PyQt6 / pyqtgraph not installed")
class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls.c = ui.setup_app(cls.app, "light")
        cls.logs, am.LOGS = am.LOGS, cls.tmp.name
        cls.notify, ui.notify = ui.notify, lambda *a: cls.notes.append(a[1:])   # no real notifications
        cls.notes = []

    @classmethod
    def tearDownClass(cls):
        am.LOGS = cls.logs
        ui.notify = cls.notify
        cls.tmp.cleanup()

    def window(self, *argv):
        args = am.parser().parse_args([*argv, "--settings", os.path.join(self.tmp.name, "settings.ini")])
        w = ui.Main(args, self.c)
        w.show()
        self.addCleanup(lambda: (w.stop(), w.close()))
        return w

    def test_icon(self):
        self.assertEqual(self.app.desktopFileName(), "air-monitor")      # matches the menu entry's file name
        self.assertFalse(self.app.windowIcon().isNull())
        self.assertFalse(self.window().windowIcon().isNull())

    def test_clear_button(self):
        w = self.window("--demo", "--no-details")
        g = {b: b.geometry() for b in (w.tour_btn, w.clear_btn, w.btn)}
        self.assertTrue(g[w.tour_btn].right() < g[w.clear_btn].left() < g[w.clear_btn].right() < g[w.btn].left())
        self.assertNotIn("Clear", [a.text() for a in w.more_btn.menu().actions()])   # the button replaces it
        self.assertFalse(w.clear_btn.isEnabled(), "nothing to clear on the start page")
        w.start()
        self.assertTrue(w.clear_btn.isEnabled())
        self.assertTrue(wait_for(lambda: w.table.rowCount() >= 2 and w.count["ok"] >= 2, 40))
        w.toggle()                                                       # stopped: Clear still empties it all
        w.clear_btn.click()
        self.assertEqual((w.count["ok"], w.table.rowCount(), w.tiles["ok"].v.text()), (0, 0, "0"))
        self.assertTrue(all(v != v for v in w.wf.flat), "the waterfall is empty (NaN)")
        self.assertIsNone(w.img.image)
        self.assertEqual(len(w.tl_t), 0)

    def test_tour_from_the_start_page(self):
        from pyqtgraph.Qt import QtCore, QtTest
        w = self.window("--no-details")
        self.assertEqual((w.source, w.stack.currentIndex()), ("hackrf", 0))
        w.tour_btn.click()
        self.assertEqual((w.source, w.stack.currentIndex()), ("demo", 1), "the demo plays during the tour")
        self.assertTrue(wait_for(lambda: w.tour is not None, 5))
        t = w.tour
        titles = [st.title for st in t.steps]
        self.assertEqual(titles, ["Is it working?", "The numbers", "What's on the air", "The whole band",
                                  "Packets", "History", "Messages", "Sensitivity", "Details",
                                  "Start, stop and more"])                                     # no Spectrum
        w.activateWindow()
        t.setFocus()
        QtTest.QTest.keyClick(t, QtCore.Qt.Key.Key_Space)               # Space moves the tour on ...
        self.assertEqual(t.i, 1)
        self.assertIsNotNone(w.worker, "... and doesn't stop the demo")
        QtTest.QTest.keyClick(t, QtCore.Qt.Key.Key_Left)
        self.assertEqual(t.i, 0)
        for _ in titles:
            self.assertTrue(w.centralWidget().rect().contains(t.card.geometry()), t.title.text())
            self.assertTrue(t.hole().intersects(t.rect()), t.title.text())   # the part is on screen
            t.go(+1)
        self.assertIsNone(w.tour)
        self.assertEqual((w.source, w.stack.currentIndex()), ("hackrf", 0), "back to the start page")
        self.assertIsNone(w.worker)
        self.assertEqual((w.count["ok"], w.table.rowCount()), (0, 0), "nothing left over from the demo")
        self.assertFalse(w.clear_btn.isEnabled())

    def test_tour_text_fits(self):
        from pyqtgraph.Qt import QtGui
        w = self.window("--demo", "--details")
        w.start()
        font = self.app.font()
        self.addCleanup(self.app.setFont, font)
        for size in (9, 11, 13, 15):                                     # small to large desktop fonts
            f = QtGui.QFont(font)
            f.setPointSize(size)
            self.app.setFont(f)
            w.start_tour()
            t = w.tour
            for st in t.steps:
                QtWidgets.QApplication.processEvents()
                need = t.text.heightForWidth(t.text.width())
                self.assertGreaterEqual(t.text.height(), need, f"{size} pt: {st.title}: text squeezed")
                self.assertGreaterEqual(t.text.y(), t.title.geometry().bottom(), f"{size} pt: {st.title}")
                self.assertTrue(w.centralWidget().rect().contains(t.card.geometry()), f"{size} pt: {st.title}")
                t.go(+1)
            self.assertIsNone(w.tour)

    def test_tour_while_listening(self):
        w = self.window("--demo", "--details")
        w.start()
        w.start_tour()
        t = w.tour
        self.assertIn("Spectrum", [st.title for st in t.steps])
        from pyqtgraph.Qt import QtCore, QtTest
        QtTest.QTest.keyClick(t, QtCore.Qt.Key.Key_Escape)              # Esc skips the rest
        self.assertIsNone(w.tour)
        self.assertEqual((w.source, w.stack.currentIndex()), ("demo", 1), "the demo keeps playing")
        self.assertIsNotNone(w.worker)

    def test_closeup(self):
        import pyqtgraph as pg
        w = self.window("--demo", "--no-details")
        w.start()
        self.assertTrue(wait_for(lambda: w.table.rowCount() >= 3, 40))
        w.show_closeup(0)                                                # a click on the newest message
        d = w.closeup_dlg
        self.assertTrue(d.isVisible() and d.card.isVisible())
        self.assertIn(w.table.item(0, 3).text(), d.head.text())
        names = [it.textItem.toPlainText() for it in d.parts if isinstance(it, pg.TextItem)]
        self.assertEqual(names, ["Preamble", "Sync word", "Start", "Header", "Data"])
        self.assertIsNotNone(d.img.image)
        w.closeups.clear()                                               # an old message: its picture is gone
        w.show_closeup(0)
        self.assertEqual(d.head.text(), "No close-up for this packet")
        self.assertFalse(d.card.isVisible())
        keep, ui.KEEP_CLOSEUPS = ui.KEEP_CLOSEUPS, 3                     # only the last few are kept
        self.addCleanup(setattr, ui, "KEEP_CLOSEUPS", keep)
        self.assertTrue(wait_for(lambda: len(w.closeups) == 3 and w.next_id >= w.table.rowCount(), 10))
        w.show_closeup(0)
        self.assertTrue(d.card.isVisible())
        w.clear_btn.click()
        self.assertEqual(len(w.closeups), 0)
        d.close()

    def band_view(self, command=None):
        import ui_band
        d = ui_band.BandView(None, self.c, 16, 20, command=command)
        self.addCleanup(d.done, 0)
        return d

    def test_band_view(self):
        d = self.band_view()
        d.show()
        text = test_band.busy_band(sweeps=230)
        step = len(text) // 23
        for k in range(23):                                               # 100 ms of sweeps per piece
            d.feed(text[k * step:(k + 1) * step])
            d.tick()
        self.assertGreaterEqual(d.sweeps, 200)
        self.assertIsNotNone(d.img.image)
        self.assertEqual(d.status.head.text(), "Your channel (2440 MHz) is busy 50 % of the time")
        detail = d.status.detail.text()
        self.assertIn("inside Wi-Fi channel 6", detail)
        self.assertIn("Quieter places for it: ", detail)
        heights = d.bars.opts["height"]
        self.assertAlmostEqual(heights[40], 50, delta=3)                  # 2440-2441 MHz
        self.assertLess(heights[75], 2)                                   # 2475-2476 MHz: quiet
        d.occ.hits[:] = 0                                                 # a quiet band: nowhere is better
        d.ticks = 0
        d.feed(test_band.sweep_lines(lambda f: -72.0) * 2)
        d.tick()
        self.assertTrue(d.status.detail.text().endswith("No place in the band is much quieter right now."))

    def test_band_view_errors(self):
        d = self.band_view(["no-such-program-hackrf_sweep"])
        d.start()
        self.assertEqual(d.status.head.text(), "HackRF software isn't installed")
        self.assertFalse(d.retry.isHidden())
        fail = "import sys; sys.stderr.write('hackrf_open() failed: HACKRF_ERROR_NOT_FOUND (-5)\\n'); sys.exit(1)"
        d = self.band_view([sys.executable, "-c", fail])
        d.start()
        self.assertTrue(wait_for(lambda: d.status.head.text() == "HackRF not found", 10), d.status.head.text())
        self.assertIn("press Try again", d.status.detail.text())
        self.assertFalse(d.retry.isHidden())

    def test_band_view_stops_the_sweep(self):
        feed = (f"import sys, time; sys.stdout.write(open({test_band.REAL!r}).read()); sys.stdout.flush(); "
                f"time.sleep(60)")
        d = self.band_view([sys.executable, "-c", feed])
        d.start()
        self.assertTrue(wait_for(lambda: d.sweeps >= 3, 10))
        proc = d.proc
        t = time.time()
        d.done(0)                                                          # Close
        self.assertLess(time.time() - t, 3)
        self.assertEqual(proc.state(), QtCore.QProcess.ProcessState.NotRunning)
        self.assertEqual(d.status.head.text(), "Looking across 2400–2500 MHz…")   # no error for a normal close

    def test_band_view_pauses_listening(self):
        import ui_band
        w = self.window("--demo", "--no-details")
        seen = []
        start, run = ui_band.BandView.start, ui_band.BandView.exec
        ui_band.BandView.start = lambda d: None
        ui_band.BandView.exec = lambda d: seen.append(w.worker is None)
        self.addCleanup(setattr, ui_band.BandView, "start", start)
        self.addCleanup(setattr, ui_band.BandView, "exec", run)
        w.band_btn.click()                                                 # not listening: stays that way
        self.assertEqual(seen, [True])
        self.assertIsNone(w.worker)
        w.start()
        session = w.session
        w.band_btn.click()                                                 # listening: paused, then carries on
        self.assertEqual(seen, [True, True])
        self.assertIsNotNone(w.worker)
        self.assertIs(w.session, session)
        self.assertIn("See the whole 2.4 GHz band", [a.text() for a in w.more_btn.menu().actions()])

    def test_demo(self):
        w = self.window("--demo", "--no-details")
        self.assertEqual(w.stack.currentIndex(), 0, "welcome page before Start")
        w.start()
        self.assertTrue(wait_for(lambda: w.status.headline == "Link is working", 40), w.status)
        self.assertTrue(wait_for(lambda: w.table.rowCount() >= 3, 10))
        messages = [w.table.item(r, 3).text() for r in range(w.table.rowCount())]
        self.assertTrue(any(m.startswith("node-") for m in messages), messages)
        self.assertGreater(int(w.tiles["ok"].v.text()), 0)
        # sensitivity and recording only apply to the live HackRF
        self.assertFalse(any(b.isEnabled() for b in w.sens.buttons()))
        self.assertFalse(w.act_rec.isEnabled())
        # details on and off
        self.assertTrue(w.table.isColumnHidden(len(ui.COLS) - 1))
        w.set_details(True, save=False)
        self.assertFalse(w.table.isColumnHidden(len(ui.COLS) - 1))
        self.assertTrue(all(x.isVisible() for x in w.detail_widgets))
        w.set_details(False, save=False)
        self.assertTrue(w.table.isColumnHidden(len(ui.COLS) - 1))
        self.assertFalse(any(x.isVisible() for x in w.detail_widgets))
        self.assertTrue(wait_for(lambda: len(w.c_hist.getData()[0] or []) > 0, 10), "history drawn")
        w.toggle()                                                       # the user presses Stop
        self.assertEqual(w.status.headline, "Stopped")
        self.assertTrue(w.status.detail.startswith("Session: "), w.status.detail)
        self.assertTrue(w.status_card.link.isVisibleTo(w) and w.status_card.link.text() == "View summary")
        self.assertIsNone(w.last_session.summary_path, "the demo is not logged")

    def test_replay_to_the_end(self):
        w = self.window("--file", demo_capture.ensure(), "--fast", "--no-details")
        before = set(os.listdir(self.tmp.name))
        w.start()
        self.assertTrue(wait_for(lambda: w.status.headline == "Recording finished", 60), w.status)
        self.assertEqual(w.count, {"ok": 23, "bad": 1, "other": 3})
        logs = [f for f in set(os.listdir(self.tmp.name)) - before if f.startswith("air_") and f.endswith(".csv")]
        self.assertEqual(len(logs), 1, logs)
        with open(os.path.join(self.tmp.name, logs[0])) as f:
            self.assertEqual(len(f.readlines()), 1 + 27)
        with open(w.last_session.summary_path) as f:                    # saved beside the packet log
            text = f.read()
        self.assertIn("Packets read:  23", text)
        self.assertIn("Damaged:       1", text)
        self.assertIn(logs[0], text)

    def test_counter_packets_and_loss(self):
        w = self.window("--no-details")                                  # live HackRF source, not started
        w.begin_session()
        w.stack.setCurrentIndex(1)
        for i, (seq, kind) in enumerate([(100, "ok"), (101, "ok"), (None, "bad"), (103, "ok"), (106, "ok")]):
            w.add_packet(packet(seq if seq is not None else 0, kind, t=0.1 * i))
        w.now = 0.5
        w.refresh()
        self.assertEqual(w.table.item(0, 3).text(), "Packet #106")
        bad = w.tiles["bad"]
        self.assertEqual(bad.title.text(), "Lost")
        self.assertEqual(bad.v.text(), "42.9 %")                         # #100-#106: 3 of 7 lost
        self.assertEqual(bad.cap.text(), "1 damaged · 2 not heard")
        self.assertEqual((w.session.ok, w.session.bad, w.session.not_heard), (4, 1, 2))

    def test_waits_for_the_hackrf(self):
        w = self.window("--no-details")
        w.begin_session()
        w.on_error("hackrf_open() failed: HackRF not found (-5)")       # e.g. unplugged
        w.refresh()
        self.assertTrue(w.waiting and w.retry_timer.isActive())
        self.assertEqual((w.status.level, w.status.headline), ("warn", "HackRF not found"))
        self.assertIn("by itself", w.status.detail)
        self.assertEqual(w.btn.text(), "■  Stop")
        w.toggle()                                                       # Stop cancels the waiting...
        self.assertFalse(w.waiting or w.retry_timer.isActive())
        self.assertEqual(w.btn.text(), "▶  Start")
        self.assertEqual((w.status.level, w.status.headline), ("bad", "HackRF not found"))   # ...says why
        self.assertIn("press Start", w.status.detail)
        # an error the user has to fix is not waited for
        w.on_error("hackrf_transfer: not installed (not found on the PATH)")
        self.assertFalse(w.waiting)


if __name__ == "__main__":
    unittest.main()
