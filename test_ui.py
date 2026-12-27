"""Drive the real editor offscreen, with no system network or settings changes."""
import os
import time
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
import dns
import editor as ui
import test_doh
from test_dns import UID, DEV, OLD, NEW
from PyQt5.QtTest import QTest


class Wizard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app, cls.colors = ui.application()

    def setUp(self):
        self.backend = test_doh.TestDoH()
        self.backend.setUp()
        self.addCleanup(self.backend.doCleanups)
        self.dialog = self.enterContext(patch.object(dns, "dialog", side_effect=AssertionError("Unexpected Zenity")))
        self.window = ui.Editor(self.colors)
        self.window.resize(650, 660)
        self.window.show()
        self.addCleanup(self.cleanup)
        self.wait()
        self.assertEqual(self.window.title, "Choose your DNS settings")

    def cleanup(self):
        if self.window.waiting:
            self.window.respond(False)
        self.wait()
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.dialog.assert_not_called()

    def wait(self):
        until = time.monotonic() + 4
        while self.window.job and not self.window.waiting:
            self.assertLess(time.monotonic(), until, self.window.title)
            QTest.qWait(5)
        for _ in range(3):
            self.app.processEvents()

    def choose(self, value):
        option = self.window.content.findChild(ui.Choice, value)
        self.assertTrue(option.isVisible())
        QTest.mouseClick(option, ui.Qt.LeftButton)
        self.wait()
        self.assertTrue(option.isChecked())

    def forward(self, count=1):
        for _ in range(count):
            QTest.mouseClick(self.window.primary, ui.Qt.LeftButton)
            self.wait()

    def texts(self):
        return "\n".join(l.text() for l in self.window.content.findChildren(ui.QLabel) if l.isVisible())

    def fill(self, key, value):
        self.window.content.findChild(ui.QLineEdit, key).setText(value)

    def test_round_trip(self):
        w = self.window
        self.forward()
        self.assertFalse(w.custom.isVisible())
        w.combo.setCurrentIndex(w.combo.findData("Quad9-11"))
        self.forward()
        self.assertFalse(w.fallback_box.isVisible())
        self.forward()
        self.assertIn("2620:fe::11", self.texts())
        self.assertIn("9.9.9.11", self.texts())
        self.assertIn("Off", self.texts())
        self.assertIsNone(self.backend.relay)
        self.forward()
        self.assertIn("DNS is working", self.texts())
        self.assertEqual(self.backend.listeners[-1], "::1")
        w.refresh()
        self.wait()
        self.assertEqual(w.title, "DNS relay connected")
        self.forward()
        self.assertIn("Passed", self.texts())
        w.back()
        self.wait()
        stop = next(b for b in w.footer.findChildren(ui.QPushButton) if b.text()=="Stop DoH")
        stop.click()
        self.assertTrue(dns.session_file(UID).exists())
        self.forward()
        self.assertFalse(dns.session_file(UID).exists())
        self.assertEqual(w.mode, "doh")

    def test_back_preserves_custom_and_opt_in(self):
        w = self.window
        self.forward()
        self.choose("other")
        self.forward()
        self.assertTrue(w.error.isVisible())
        self.fill("url", "https://dns.example/query")
        self.fill("ips", "192.0.2.1, 2001:db8::1")
        self.forward()
        self.choose("plain")
        self.forward()
        self.assertTrue(w.error.isVisible())
        self.fill("plain", "192.0.2.2")
        self.forward()
        self.assertIn("192.0.2.2", self.texts())
        QTest.keyClick(w, ui.Qt.Key_Escape)
        self.assertTrue(w.fallback_box.isVisible())
        w.back()
        self.assertTrue(w.custom.isVisible())
        self.assertEqual(w.content.findChild(ui.QLineEdit, "ips").text(), "192.0.2.1, 2001:db8::1")
        self.forward()
        self.choose("off")
        self.forward()
        self.assertNotIn("192.0.2.2", self.texts())
        self.assertIsNone(w.fallback)
        self.assertIsNone(self.backend.relay)

    def test_no_ipv6(self):
        self.backend.link = "192.0.2.1/24\nfe80::1/64"
        self.forward(3)
        self.assertIn("IPv6 DoH", self.texts())
        self.assertIn("Skipped", self.texts())

    def test_decline_install(self):
        with patch.object(dns, "proxy_path", return_value=None):
            self.forward(4)
            self.assertTrue(self.window.waiting)
            self.assertEqual(self.window.primary.text(), "Install dnsproxy")
            self.window.back()
            self.wait()
            self.assertIsNone(self.backend.relay)
            self.backend.run.assert_not_called()

    def test_partial_failure_requires_consent(self):
        self.backend.transport.side_effect = lambda binary, url, address: ":" not in address
        self.forward(4)
        self.assertIn("failed for IPv6", self.texts())
        self.assertIsNone(self.backend.relay)
        self.forward()
        self.assertIn("Failed · Retrying", self.texts())

    def test_manual(self):
        self.choose("custom")
        self.forward()
        self.fill("servers", "192.0.2.1 192.0.2.2 2001:db8::1")
        with patch.object(dns, "apply", return_value="OK") as apply:
            self.forward()
            apply.assert_not_called()
            self.forward()
            apply.assert_called_once_with(UID, DEV, OLD, NEW)

    def test_restore_and_automatic(self):
        self.backend.profile.update(NEW)
        dns.save(dns.STATE / (UID + ".json"), OLD)
        self.window.refresh()
        self.wait()
        for mode in ("auto", "undo"):
            self.choose(mode)
            self.forward()
            self.assertIn("automatic", self.texts())
            self.window.back()

    def test_narrow_window(self):
        w = self.window
        w.resize(440, 540)
        self.forward()
        self.choose("Cloudflare")
        self.assertLessEqual(w.content.width(), w.scroll.viewport().width())
        self.forward(2)
        self.assertLessEqual(w.content.width(), w.scroll.viewport().width())
        self.assertTrue(w.primary.isVisible())
        self.assertIn("2606:4700:4700::1111", self.texts())

    def test_no_link(self):
        with patch.object(dns, "active", return_value=[]):
            self.window.refresh()
            self.wait()
            self.assertEqual(self.window.primary.text(), "Network settings")
            self.backend.run.assert_not_called()
