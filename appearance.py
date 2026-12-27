"""Artwork, colors and native controls for the DNS editor."""
from PyQt5.QtCore import Qt, QByteArray, QRectF, QSize
from PyQt5.QtGui import QPainter, QPixmap, QColor
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import QComboBox, QRadioButton, QLabel, QHBoxLayout, QVBoxLayout, QSizePolicy

LIGHT = dict(bg="#f7f8fb", paper="#ffffff", ink="#1c2435", muted="#576276",
             edge="#dce1ea", accent="#315bd6", tint="#ecf1ff", hover="#f2f5fc",
             warning="#974812", warnbg="#fff1df", shadow="#b4c6ff")
DARK = dict(bg="#181b22", paper="#222732", ink="#f2f4fa", muted="#b2bdd2",
            edge="#3b4352", accent="#9bb6ff", tint="#273658", hover="#2a3140",
            warning="#ffcc8f", warnbg="#443327", shadow="#465585")

STYLE = """
QWidget { color: %(ink)s; font-size: 15px; }
QWidget#editor, QWidget#page, QScrollArea, QScrollArea > QWidget > QWidget { background: %(bg)s; }
QLabel { background: transparent; }
QLabel#heading { font-size: 27px; font-weight: 700; }
QLabel#sub { color: %(muted)s; }
QLabel#small { color: %(muted)s; font-size: 13px; }
QLabel#strong { font-weight: 600; }
QLabel#warning { color: %(warning)s; background: %(warnbg)s; border-radius: 10px; padding: 12px; font-size: 14px; }
QFrame#card { border: 1px solid %(edge)s; background: %(paper)s; border-radius: 15px; }
QFrame#line { background: %(edge)s; max-height: 1px; min-height: 1px; }
QWidget#footer { border-top: 1px solid %(edge)s; background: %(paper)s; }
QPushButton, QComboBox, QLineEdit { background: %(paper)s; border: 1px solid %(edge)s; border-radius: 10px;
                                   padding: 9px 14px; min-height: 20px; selection-background-color: #315bd6; selection-color: white; }
QPushButton { font-weight: 600; }
QPushButton:hover, QComboBox:hover { background: %(hover)s; }
QPushButton#primary { background: #315bd6; color: white; border: 1px solid #315bd6; }
QPushButton#primary:hover { background: #274cbd; }
QPushButton#link { background: transparent; color: %(accent)s; font-size: 14px; border-color: transparent; }
QPushButton#link:hover { background: %(tint)s; }
QLineEdit:focus, QComboBox:focus, QPushButton:focus, QPushButton#link:focus { border-color: %(accent)s; }
QPushButton#primary:focus { border: 2px solid %(ink)s; padding: 8px 13px; }
QPushButton:pressed, QPushButton#primary:pressed { background: #203d96; color: white; }
QComboBox::drop-down { border: none; width: 32px; }
QComboBox QAbstractItemView { background: %(paper)s; color: %(ink)s; selection-background-color: #315bd6; selection-color: white; }
QProgressBar { background: %(edge)s; border-radius: 3px; max-height: 6px; min-height: 6px; }
QProgressBar::chunk { background: %(accent)s; border-radius: 3px; }
QScrollBar:vertical { width: 8px; background: transparent; }
QScrollBar::handle:vertical { background: %(edge)s; border-radius: 4px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
"""
ICONS = {
    "lock": '<rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
    "sliders": '<path d="M3 7h3m5 0h10M3 17h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/>',
    "auto": '<path d="M4 10a8.2 8.2 0 0 1 14-4l2 2m0-5v5h-5M20 14a8.2 8.2 0 0 1-14 4l-2-2m0 5v-5h5"/>',
    "undo": '<path d="M3 4v6h6M3 10a9 9 0 1 1 2 8M12 7v5l3 2"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
    "shield": '<path d="m12 2 8 3v6q0 7-8 11-8-4-8-11V5z"/><path d="m8 12 3 3 5-6"/>',
    "cloud": '<path d="M7 18a5 5 0 0 1-1-10 6.5 6.5 0 0 1 12 2 4 4 0 0 1 0 8z"/>',
    "server": '<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h1M7 17.5h1"/>',
    "check": '<path d="m5 12 5 5 9-10"/>',
    "warning": '<path d="M12 5v9m0 4v1"/>'}


def picture(svg, w, h):
    image = QPixmap(w * 2, h * 2)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    image.setDevicePixelRatio(2)
    return image


def emblem(icon, colors):
    # A small stack of translucent network layers, one symbol per task.
    return picture(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 104">
    <defs>
      <linearGradient id="glass" x1="0" y1="0" x2="1" y2="1">
        <stop stop-color="#7cbbff"/><stop offset=".45" stop-color="#497dfa"/><stop offset="1" stop-color="#5336c2"/>
      </linearGradient>
    </defs>
    <g fill="none" stroke="{colors['shadow']}" stroke-width="1.5">
      <path d="M74 54H31l-9-9M135 54h33l9 9M65 70H40m95-32h25"/>
      <circle cx="20" cy="43" r="3"/><circle cx="180" cy="65" r="3"/>
      <circle cx="37" cy="70" r="2.5"/><circle cx="163" cy="38" r="2.5"/>
    </g>
    <g fill="#819ffb"><path d="m46 24 2 6 6 2-6 2-2 6-2-6-6-2 6-2zM154 69l1.5 5 5 1.5-5 1.5-1.5 5-1.5-5-5-1.5 5-1.5z"/></g>
    <rect x="66" y="22" width="68" height="68" rx="19" fill="#8099fc" opacity=".28" transform="rotate(-19 100 56)"/>
    <rect x="66" y="20" width="68" height="68" rx="19" fill="#7fb5ff" opacity=".56" transform="rotate(13 100 54)"/>
    <rect x="66" y="15" width="68" height="68" rx="19" fill="url(#glass)" stroke="#97bcff"/>
    <g transform="translate(78 27) scale(1.83)" fill="none" stroke="white" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">{ICONS[icon]}</g>
    </svg>''', 180, 94)


def label(text, style="", center=False):
    item = QLabel()
    item.setTextFormat(Qt.PlainText)
    item.setText(text)
    item.setObjectName(style)
    item.setWordWrap(True)
    item.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    if center:
        item.setAlignment(Qt.AlignCenter)
    return item


class Selector(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(self.palette().windowText().color())
        x, y = self.width() - 21, self.height() // 2
        p.drawLine(x - 5, y - 2, x, y + 3)
        p.drawLine(x, y + 3, x + 5, y - 2)
        p.end()


class Choice(QRadioButton):
    """The full row is clickable. Qt handles focus, arrow keys and accessible state."""
    def __init__(self, colors, icon, title, detail):
        super().__init__()
        self.colors = colors
        self.setAccessibleName(title)
        self.setAccessibleDescription(detail)
        self.setCursor(Qt.PointingHandCursor)
        row = QHBoxLayout(self)
        row.setContentsMargins(17, 12, 48, 12)
        row.setSpacing(14)
        art = QLabel()
        art.setPixmap(picture(f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none"
        stroke="{colors["accent"]}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{ICONS[icon]}</svg>''', 24, 24))
        self.art = art
        row.addWidget(art)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(title, "strong"))
        if detail:
            text.addWidget(label(detail, "small"))
        row.addLayout(text, 1)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.setMinimumHeight(66 if detail else 52)

    def sizeHint(self):
        return QSize(240, self.minimumHeight())

    def minimumSizeHint(self):
        return QSize(150, self.minimumHeight())

    def resizeEvent(self, event):
        self.art.setVisible(self.width() >= 211)
        super().resizeEvent(event)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        scheme = self.colors
        p.setPen(QColor(scheme["accent" if on or self.hasFocus() else "edge"]))
        p.setBrush(QColor(scheme["tint" if on else "hover" if self.underMouse() else "paper"]))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 13, 13)
        if self.hasFocus():
            p.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), 11, 11)
        x, y = self.width() - 29, self.height() // 2
        p.setPen(QColor(scheme["accent" if on else "muted"]))
        p.setBrush(QColor(scheme["paper"]))
        p.drawEllipse(x-9, y-9, 18, 18)
        if on:
            p.setBrush(QColor(scheme["accent"]))
            p.drawEllipse(x-5, y-5, 10, 10)
        p.end()
