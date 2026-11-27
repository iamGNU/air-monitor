import configparser
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import desktop_entry as de  # noqa: E402


def parse(text):
    cp = configparser.RawConfigParser(interpolation=None, comment_prefixes=("#",))
    cp.optionxform = str
    cp.read_string(text)
    return cp["Desktop Entry"]


class Entry(unittest.TestCase):
    def test_icons_exist(self):
        self.assertTrue(os.path.isfile(de.ICON_SVG))
        with open(de.ICON_PNG, "rb") as f:
            self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")

    def test_points_at_this_copy(self):
        e = parse(de.entry_text())
        self.assertEqual(e["Name"], "Air Monitor")
        self.assertEqual(e["Exec"], os.path.join(de.ROOT, "air-monitor"))
        self.assertEqual(e["Icon"], de.ICON_SVG)
        self.assertEqual(e["Terminal"], "false")

    def test_awkward_folder_names(self):
        e = parse(de.entry_text("/home/a b/50% $x"))
        self.assertEqual(e["Exec"], '"/home/a b/50%% \\\\$x/air-monitor"')   # quoted, % doubled, $ escaped twice
        self.assertEqual(e["Icon"], "/home/a b/50% $x/tools/icons/air-monitor.svg")

    def test_install(self):
        with tempfile.TemporaryDirectory() as home:
            path = de.install(data_home=home, platform="linux")
            self.assertEqual(path, os.path.join(home, "applications", "air-monitor.desktop"))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), de.entry_text())
            os.utime(path, (0, 0))
            self.assertEqual(de.install(data_home=home, platform="linux"), path)
            self.assertEqual(os.stat(path).st_mtime, 0)                   # unchanged: not rewritten
            with open(path, "w", encoding="utf-8") as f:
                f.write("[Desktop Entry]\nExec=/old/place/air-monitor\n")
            de.install(data_home=home, platform="linux")                   # the folder moved: refreshed
            with open(path, encoding="utf-8") as f:
                self.assertEqual(f.read(), de.entry_text())
            self.assertEqual(os.listdir(os.path.dirname(path)), ["air-monitor.desktop"])

    def test_not_on_other_systems(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertIsNone(de.install(data_home=home, platform="win32"))
            self.assertIsNone(de.install(data_home=home, platform="darwin"))
            self.assertEqual(os.listdir(home), [])

    def test_unwritable(self):
        with tempfile.TemporaryDirectory() as home:
            blocker = os.path.join(home, "applications")
            open(blocker, "w").close()                                      # a file where the folder should be
            self.assertIsNone(de.install(data_home=home, platform="linux"))


if __name__ == "__main__":
    unittest.main()
