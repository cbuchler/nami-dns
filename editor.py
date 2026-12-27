"""One-window DNS setup and session management for namiOS."""
import ipaddress
import json
import os
import threading

import dns
import qt_runtime
qt_runtime.load()
from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QFont, QPalette, QColor
from PyQt5.QtWidgets import (QApplication, QButtonGroup, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                             QVBoxLayout, QWidget)
from appearance import Choice, Selector, DARK, LIGHT, STYLE, emblem, label


class Cancelled(Exception):
    pass


class Job(QThread):
    """NetworkManager and the relay can block. Only the GUI thread touches widgets."""
    question = pyqtSignal(str, str)

    def __init__(self, work):
        super().__init__()
        self.work = work
        self.answer = threading.Event()
        self.error = None
        self.cancelled = False

    def confirm(self, message, action):
        self.answer.clear()
        self.question.emit(message, action)
        self.answer.wait()
        if self.cancelled:
            raise Cancelled()

    def run(self):
        try:
            self.value = self.work(self.confirm)
        except Cancelled:
            self.cancelled = True
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


def networks():
    return [(u, d, dns.nm("-g", "connection.id", "connection", "show", "uuid", u))
            for u, d in dns.active()]


def inspect_link(uid, dev):
    path = dns.session_file(uid)
    if path.exists():
        session = json.loads(path.read_text())
        if "boot" not in session or session["boot"] == dns.boot_id():
            _, listeners = dns.relay_info(session)
            routed = bool(set(dns.link_servers(dev)).intersection(listeners))
            return session, routed, None
        path.unlink()
    old = dns.read(uid)
    if not dns.supported(old):
        raise dns.Error("This connection has no supported IP configuration.")
    return None, False, old


def button(text, call, style=""):
    b = QPushButton(text)
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda: call())
    return b


class Editor(QWidget):
    def __init__(self, colors):
        super().__init__()
        self.colors = colors
        self.job = None
        self.waiting = False
        self.setObjectName("editor")
        self.setWindowTitle("DNS Servers")
        self.setMinimumSize(440, 400)
        self.resize(650, min(660, QApplication.primaryScreen().availableGeometry().height() - 70))
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.root.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.root.addWidget(self.scroll, 1)
        self.footer = None
        self.refresh()

    def closeEvent(self, event):
        if self.job:
            event.ignore()
            if self.waiting:
                self.respond(False)
        else:
            super().closeEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if self.back:
                self.back()
            else:
                self.close()
        elif event.key() in (Qt.Key_Return, Qt.Key_Enter) and isinstance(self.focusWidget(), QPushButton):
            self.focusWidget().click()
        else:
            super().keyPressEvent(event)

    def page(self, icon, title, caption):
        self.back = None
        old = self.scroll.takeWidget()
        if old:
            old.hide()
            old.deleteLater()
        if self.footer:
            self.root.removeWidget(self.footer)
            self.footer.hide()
            self.footer.deleteLater()
            self.footer = None
        self.content = QWidget()
        self.content.setObjectName("page")
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(28, 16, 28, 20)
        layout.addStretch()
        panel = QWidget()
        panel.setMaximumWidth(536)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(panel, 100)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()
        self.body = QVBoxLayout(panel)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(8)
        art = QLabel()
        art.setPixmap(emblem(icon, self.colors))
        art.setAlignment(Qt.AlignCenter)
        self.body.addWidget(art)
        self.body.addWidget(label(title, "heading", True))
        self.body.addWidget(label(caption, "sub", True))
        self.body.addSpacing(10)
        self.error = label("", "warning")
        self.error.hide()
        self.title = title

    def actions(self, action, call, back=None, step=None, extra=None, left_text=None):
        self.back = back
        if self.scroll.widget() is None:
            self.body.addWidget(self.error)
            self.scroll.setWidget(self.content)
            self.scroll.verticalScrollBar().setValue(0)
        self.footer = QWidget()
        self.footer.setObjectName("footer")
        bar = QHBoxLayout(self.footer)
        bar.setContentsMargins(24, 16, 24, 16)
        left = button(left_text or ("Back" if back else "Cancel"), back or self.close)
        left.setMinimumWidth(112)
        bar.addWidget(left)
        bar.addStretch()
        if step:
            index, count = step
            for i in range(count):
                dot = QLabel()
                dot.setFixedSize(18 if i == index-1 else 7, 7)
                color = self.colors["accent" if i < index else "edge"]
                dot.setStyleSheet(f"background: {color}; border-radius: 3px")
                bar.addWidget(dot)
            hint = QLabel(f"Step {index} of {count}")
            hint.setObjectName("small")
            bar.addWidget(hint)
        if extra:
            bar.addWidget(button(*extra))
        bar.addStretch()
        self.primary = button(action, call, "primary")
        self.primary.setMinimumWidth(112)
        bar.addWidget(self.primary)
        self.root.addWidget(self.footer)

    def rows(self, items):
        card = QFrame()
        card.setObjectName("card")
        stack = QVBoxLayout(card)
        stack.setContentsMargins(17, 4, 17, 4)
        stack.setSpacing(0)
        for i, (name, value) in enumerate(items):
            if i:
                line = QFrame()
                line.setObjectName("line")
                stack.addWidget(line)
            row = QHBoxLayout()
            row.setContentsMargins(0, 10, 0, 10)
            key = label(name, "sub")
            key.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
            key.setFixedWidth(128)
            row.setSpacing(10)
            row.addWidget(key)
            text = label(value, "strong")
            text.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            row.addWidget(text, 1)
            stack.addLayout(row)
        self.body.addWidget(card)

    def choices(self, field, choices, changed=None):
        group = QButtonGroup(self.content)
        if field == "provider":
            grid = QGridLayout()
            grid.setSpacing(9)
            self.body.addLayout(grid)
        for i, (value, icon, title, detail) in enumerate(choices):
            item = Choice(self.colors, icon, title, detail)
            item.setObjectName(value)
            group.addButton(item)
            item.setChecked(value == getattr(self, field))
            def select(on, key=value):
                if on:
                    setattr(self, field, key)
                    self.error.hide()
                    if changed:
                        changed()
            item.toggled.connect(select)
            if field == "provider":
                grid.addWidget(item, i // 2, i % 2)
            else:
                self.body.addWidget(item)

    def field(self, name, title, hint, layout=None):
        target = self.body if layout is None else layout
        target.addWidget(label(title, "strong"))
        entry = QLineEdit(getattr(self, name))
        entry.setObjectName(name)
        entry.setAccessibleName(title)
        entry.setPlaceholderText(hint)
        def changed(text):
            setattr(self, name, text)
            self.error.hide()
        entry.textChanged.connect(changed)
        entry.returnPressed.connect(lambda: self.primary.click())
        target.addWidget(entry)
        return entry

    def notice(self, text):
        self.error.setText(text)
        self.error.show()
        self.body.activate()
        self.scroll.ensureWidgetVisible(self.error)
        # Re-evaluate after Qt lays out newly visible validation text.
        QTimer.singleShot(0, self.show_error)

    def show_error(self):
        if self.error.isVisible():
            self.scroll.ensureWidgetVisible(self.error)

    def busy(self, title):
        self.page("globe", title, "Please wait a moment.")
        meter = QProgressBar()
        meter.setRange(0, 0)
        self.body.addWidget(meter)
        self.scroll.setWidget(self.content)

    def work(self, title, work, done, back):
        if self.job:
            return
        job = self.job = Job(work)
        self.busy(title)
        def finished():
            self.job = None
            job.deleteLater()
            if job.cancelled:
                back()
            elif job.error:
                self.page("warning", "Couldn’t finish this step", job.error)
                if back == self.refresh:
                    self.actions("Try again", self.refresh)
                else:
                    self.actions("Reload networks", self.refresh, back)
            else:
                done(job.value)
        job.question.connect(self.ask)
        job.finished.connect(finished)
        job.start()

    def ask(self, message, action):
        self.waiting = True
        install = action == "Install dnsproxy"
        self.page("server" if install else "warning",
                  "Set up the local relay?" if install else "Check your DNS connection", message)
        self.actions(action, lambda: self.respond(True), lambda: self.respond(False))

    def respond(self, yes):
        self.waiting = False
        self.job.cancelled = not yes
        self.busy("Setting up DNS…" if yes else "Going back…")
        self.job.answer.set()

    def refresh(self):
        self.work("Finding networks…", lambda _: networks(), self.networks_ready, self.refresh)

    def settings(self):
        self.work("Opening Network settings…", lambda _: dns.open_network_settings(),
                  lambda _: self.close(), self.refresh)

    def networks_ready(self, links):
        self.links = links
        if not links:
            self.page("globe", "Connect to a network", "Join Wi-Fi or plug in Ethernet to get started.")
            self.actions("Network settings", self.settings, self.refresh, left_text="Refresh")
        elif len(links) == 1:
            self.open_link(links[0])
        else:
            self.page("globe", "Choose a network", "Which connection would you like to edit?")
            self.network = "0"
            self.choices("network", [(str(i), "globe", n, d) for i, (_, d, n) in enumerate(links)])
            self.actions("Continue", lambda: self.open_link(links[int(self.network)]))

    def open_link(self, link):
        self.uid, self.dev, name = link
        self.network_name = f"{name}  ·  {self.dev}"
        self.work("Reading DNS settings…", lambda _: inspect_link(self.uid, self.dev),
                  self.loaded, self.refresh)

    def loaded(self, data):
        self.session, self.routed, self.old = data
        if self.session:
            self.session_page()
            return
        self.mode = "doh"
        self.provider = "Quad9"
        self.policy = "Quad9"
        self.url = "https://"
        self.ips = self.plain = ""
        self.fallback_mode = "off"
        self.servers = ", ".join(self.old[f+".dns"] for f in dns.supported(self.old) if self.old[f+".dns"])
        self.backup = dns.STATE / (self.uid + ".json")
        self.home()

    def home(self):
        self.page("globe", "Choose your DNS settings", self.network_name)
        options = [("doh", "lock", "DNS over HTTPS", "Encrypt lookups until you reconnect or restart."),
                   ("custom", "sliders", "Custom DNS servers", "Save IPv4 or IPv6 addresses for this network.")]
        if any(self.old[f+".method"] != "manual" for f in dns.supported(self.old)):
            options.append(("auto", "auto", "Automatic DNS", "Use the servers supplied by this network."))
        if self.backup.exists():
            options.append(("undo", "undo", "Restore previous settings", "Go back to the last saved DNS configuration."))
        self.choices("mode", options, self.update_steps)
        self.body.addSpacing(4)
        self.body.addWidget(label("Saved   ·   " + dns.describe(self.old).replace("\n", "    ·    "), "small", True))
        self.body.addWidget(button("Open Wi-Fi && Network settings  ↗", self.settings, "link"))
        self.update_steps()

    def update_steps(self):
        if self.footer:
            self.root.removeWidget(self.footer)
            self.footer.hide()
            self.footer.deleteLater()
        self.count = {"doh": 4, "custom": 3}.get(self.mode, 2)
        self.actions("Continue" if self.count > 2 else "Review", self.next_mode,
                     self.refresh if len(self.links) > 1 else None, (1, self.count))

    def next_mode(self):
        if self.mode == "doh":
            self.providers()
        elif self.mode == "custom":
            self.manual()
        else:
            self.review_saved()

    def manual(self):
        self.page("sliders", "Set your DNS servers", self.network_name)
        self.field("servers", "IPv4 or IPv6 addresses", "192.0.2.1, 2001:db8::1")
        self.body.addWidget(label("Separate addresses with commas or spaces. Automatic DNS and search domains will be ignored for both enabled IP families.", "small"))
        self.actions("Review", self.review_saved, self.home, (2, 3))

    def review_saved(self):
        try:
            new = (dns.restored(self.backup, self.old) if self.mode == "undo" else
                   dns.proposed(self.old, self.servers if self.mode == "custom" else None))
        except (dns.Error, OSError, ValueError) as exc:
            self.notice(str(exc))
            return
        if new == self.old:
            self.notice("These settings are already saved.")
            return
        self.page("server", "Review your DNS settings", self.network_name)
        self.rows([("Saved", dns.describe(self.old)), ("New", dns.describe(new))])
        self.body.addWidget(label("This saves the profile for everyone who uses this network, including after a restart. VPN and Tailscale rules can take priority.", "sub"))
        if self.mode == "auto" and any(self.old[k] == "manual" for k in dns.METHODS):
            self.body.addWidget(label("A manually addressed connection may have no automatic DNS servers.", "warning"))
        self.actions("Apply DNS", lambda: self.work("Saving settings…", lambda _: dns.apply(self.uid, self.dev, self.old, new),
                     self.saved, self.refresh), self.manual if self.mode == "custom" else self.home, (self.count, self.count))

    def saved(self, message):
        self.page("check", "DNS settings saved", message)
        self.actions("Done", self.close, self.refresh, left_text="Edit again")

    def providers(self):
        self.page("shield", "Choose a provider", "Who should handle your encrypted DNS lookups?")
        self.choices("provider", [
            ("Quad9", "shield", "Quad9", ""),
            ("Cloudflare", "cloud", "Cloudflare", ""),
            ("Google", "globe", "Google", ""),
            ("other", "sliders", "Custom", "")], self.provider_options)
        self.quad = QWidget()
        box = QVBoxLayout(self.quad)
        box.setContentsMargins(0, 6, 0, 0)
        box.addWidget(label("Quad9 filtering", "strong"))
        self.combo = Selector()
        self.combo.setAccessibleName("Quad9 filtering")
        for key, name in dns.QUAD9_LABELS.items():
            self.combo.addItem(name.split(" · ")[-1], key)
        self.combo.setCurrentIndex(self.combo.findData(self.policy))
        self.combo.currentIndexChanged.connect(lambda: setattr(self, "policy", self.combo.currentData()))
        box.addWidget(self.combo)
        box.addWidget(label("ECS shares part of your IP address to find nearby servers. It adds no filtering.", "small"))
        self.body.addWidget(self.quad)
        self.custom = QWidget()
        box = QVBoxLayout(self.custom)
        box.setContentsMargins(0, 6, 0, 0)
        self.field("url", "HTTPS URL", "https://dns.example/dns-query", box)
        self.field("ips", "Provider IP addresses", "192.0.2.1, 2001:db8::1", box)
        box.addWidget(label("Include both families for dual-stack DoH. Leave blank for an IP-based URL. Avoid secret URLs.", "small"))
        self.body.addWidget(self.custom)
        self.provider_options()
        self.actions("Continue", self.provider_next, self.home, (2, 4))

    def provider_options(self):
        self.quad.setVisible(self.provider == "Quad9")
        self.custom.setVisible(self.provider == "other")

    def provider_next(self):
        key = self.policy if self.provider == "Quad9" else self.provider
        try:
            self.endpoint, self.candidates = (dns.custom_provider(self.url.strip(), self.ips)
                                              if key == "other" else dns.PROVIDERS[key])
        except dns.Error as exc:
            self.notice(str(exc))
            return
        self.provider_title = dns.QUAD9_LABELS.get(key, "Custom" if key == "other" else key)
        self.fallback_page()

    def fallback_page(self):
        self.page("lock", "If encrypted DNS fails", "Choose what happens when the provider can’t be reached.")
        self.choices("fallback_mode", [
            ("off", "lock", "Keep DNS encrypted only", "Lookups may fail until HTTPS is available again."),
            ("plain", "server", "Allow plaintext fallback", "Retry failed lookups with a server you choose.")], self.fallback_options)
        self.fallback_box = QWidget()
        box = QVBoxLayout(self.fallback_box)
        box.setContentsMargins(0, 8, 0, 0)
        self.field("plain", "Fallback address", "One IPv4 or IPv6 address", box)
        box.addWidget(label("The network could force fallback by blocking HTTPS, then read or change your requests. Filtering may differ.", "warning"))
        self.body.addWidget(self.fallback_box)
        self.fallback_options()
        self.actions("Review", self.check_link, self.providers, (3, 4))

    def fallback_options(self):
        self.fallback_box.setVisible(self.fallback_mode == "plain")

    def check_link(self):
        try:
            self.fallback = dns.fallback_address(self.plain) if self.fallback_mode == "plain" else None
        except dns.Error as exc:
            self.notice(str(exc))
            return
        self.work("Checking IP addresses…", lambda _: dns.link_versions(self.dev, self.old),
                  self.review, self.fallback_page)

    def review(self, versions):
        possible = tuple(ip for ip in self.candidates if ipaddress.ip_address(ip).version in versions)
        if not possible:
            self.providers()
            self.notice("No provider addresses match this connection.")
            return
        if self.fallback and ipaddress.ip_address(self.fallback).version not in versions:
            self.fallback_page()
            self.notice("Choose a fallback address reachable on this connection.")
            return
        self.page("shield", "Review DNS over HTTPS", self.network_name)
        rows = [("Provider", self.provider_title), ("Endpoint", self.endpoint)]
        for version, addrs in dns.group_by_family(self.candidates).items():
            value = ", ".join(addrs) or "No provider address supplied"
            if version not in versions:
                value = "Skipped · Unavailable on this network"
            rows.append((f"IPv{version} DoH", value))
        rows += [("Plaintext fallback", self.fallback or "Off"),
                 ("Applies to", "Everyone on this connection")]
        self.rows(rows)
        if self.fallback:
            self.body.addWidget(label("Fallback uses port 53. The network can read or change those queries.", "warning"))
        self.body.addWidget(label("We’ll test each available path with example.com. You may need to authorize the relay. DoH ends on reconnect, restart or Stop DoH. VPN and Tailscale rules can take priority.", "small"))
        def start(confirm):
            return dns.start_doh(self.uid, self.dev, self.old, self.endpoint, possible,
                                 self.fallback, confirm=confirm)
        self.actions("Enable DoH", lambda: self.work("Setting up encrypted DNS…", start,
                     self.results, self.fallback_page), self.fallback_page, (4, 4))

    def results(self, result):
        selected, failed = result
        self.page("warning" if failed else "check",
                  "Some HTTPS tests failed" if failed else "DNS is working", dns.test_result(self.fallback))
        rows = []
        for address in selected:
            family = f"IPv{ipaddress.ip_address(address).version}"
            status = "Failed · Retrying" if family in failed else "Passed"
            rows.append((family + " DoH", f"{status}   {address}"))
        rows.append(("Plaintext fallback", self.fallback or "Off"))
        self.rows(rows)
        self.body.addWidget(label("Reopen DNS Servers to test or stop this session.", "sub", True))
        self.actions("Done", self.close, self.refresh, left_text="Manage DNS")

    def session_page(self):
        session = self.session
        self.fallback = session.get("fallback")
        self.page("lock" if self.routed else "auto",
                  "DNS relay connected" if self.routed else "Your DNS session ended", self.network_name)
        rows = [("Provider", dns.provider_details(session["url"]))]
        for v, addresses in dns.group_by_family(session.get("upstreams", [])).items():
            if addresses:
                rows.append((f"IPv{v} DoH", ", ".join(addresses)))
        rows.append(("Plaintext fallback", self.fallback or "Off"))
        self.rows(rows)
        self.body.addWidget(button("Open Wi-Fi && Network settings  ↗", self.settings, "link"))
        if self.routed:
            if not session.get("upstreams"):
                self.body.addWidget(label("Legacy session. Stop and re-enable DoH to use dual stack.", "small"))
            self.actions("Test DNS", lambda: self.work("Testing DNS…",
                         lambda confirm: dns.retest_session(self.dev, session, confirm), self.results,
                         self.session_page), self.refresh if len(self.links) > 1 else None,
                         extra=("Stop DoH", self.stop_page), left_text="Back" if len(self.links) > 1 else "Close")
        else:
            self.body.addWidget(label("Clean up the unused relay to edit this network again.", "sub", True))
            self.actions("Clean up relay", self.stop, self.refresh if len(self.links) > 1 else None)

    def stop_page(self):
        self.page("auto", "Stop DNS over HTTPS?", self.network_name)
        self.body.addWidget(label("This reapplies the saved profile and resets other temporary changes on this device.", "sub", True))
        self.actions("Stop DoH", self.stop, self.session_page)

    def stop(self):
        self.work("Stopping the relay…", lambda _: dns.finish_doh(self.uid, self.dev, self.session),
                  lambda _: self.refresh(), self.refresh)


def application():
    if os.getenv("QT_QPA_PLATFORM") == "offscreen":
        os.environ["QT_QPA_PLATFORMTHEME"] = "none"
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(["nami-dns"])
    app.setDesktopFileName("nami-dns")
    app.setApplicationName("DNS Servers")
    colors = DARK if app.palette().window().color().lightness() < 128 else LIGHT
    app.setStyle("Fusion")
    app.setFont(QFont("Geist"))
    apply_colors(app, colors)
    return app, colors


def apply_colors(app, colors):
    palette = app.palette()
    for role, name in [(QPalette.Window, "bg"), (QPalette.Base, "paper"), (QPalette.Button, "paper"),
                       (QPalette.WindowText, "ink"), (QPalette.ButtonText, "ink"), (QPalette.Text, "ink")]:
        palette.setColor(role, QColor(colors[name]))
    app.setPalette(palette)
    app.setStyleSheet(STYLE % colors)


def run():
    app, colors = application()
    window = Editor(colors)
    window.show()
    app.exec_()
