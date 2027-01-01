"""The history and the tray panel in Qt Widgets (PySide6). Lists, fields and buttons are Qt's own, so they can be read aloud."""
import sys
import time

from PIL.ImageQt import ImageQt
from PySide6.QtCore import QAbstractListModel, QEasingCurve, QPointF, QRect, QRectF, QSize, Qt, QVariantAnimation, Signal, QObject
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QTextLayout, QTextOption
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QLabel, QLineEdit, QListView, QPushButton, QStyle,
                               QStyledItemDelegate, QWidget)

import draw
import win
from sample import ACTIONS, RAIL, find

STARTED = time.time()
ROW, GAP = 86, 8


def pixmap(picture):
    return QPixmap.fromImage(ImageQt(picture.convert("RGBA")))


def font(size, weight=QFont.Weight.Normal):
    made = QFont("Segoe UI")
    made.setPixelSize(size)
    made.setWeight(weight)
    return made


def paint_pane(painter, rect, radius, fill, dark, rim=True):
    """Qt draws smooth and see-through shapes itself, at any size and any scale."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(*fill))
    painter.drawRoundedRect(rect, radius, radius)
    if rim:
        strong, weak, medium = win.LOOK[dark]["rim"]
        slope = QLinearGradient(QPointF(rect.topLeft()), QPointF(rect.bottomRight()))
        for at, value in ((0, strong), (.38, weak), (.62, weak), (1, medium)):
            slope.setColorAt(at, QColor(255, 255, 255, value))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(slope, 1))
        painter.drawRoundedRect(QRectF(rect).adjusted(.5, .5, -.5, -.5), radius, radius)


class Model(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.rows = []

    def show(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, _parent=None):
        return len(self.rows)

    def data(self, index, role):
        row = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return row["text"]
        if role == Qt.ItemDataRole.AccessibleDescriptionRole:
            return row["note"]
        return row if role == Qt.ItemDataRole.UserRole else None


class Row(QStyledItemDelegate):
    def __init__(self, dark, height=ROW, lines=2, radius=22, gap=GAP):
        super().__init__()
        self.dark, self.colors = dark, win.LOOK[dark]
        self.height, self.lines, self.radius, self.gap = height, lines, radius, gap
        self.words, self.small = font(15, QFont.Weight.Medium), font(13)
        self.badges = {kind: pixmap(draw.badge(kind, dark)) for kind in ("text", "link")}
        self.badges["image"] = pixmap(draw.landscape())
        self.pins = {on: pixmap(draw.icon("pin", 20, win.rgb(self.colors["tint" if on else "muted"]))) for on in (True, False)}

    def sizeHint(self, option, _index):
        return QSize(100, self.height + self.gap)

    def paint(self, painter, option, index):
        row, rect = index.data(Qt.ItemDataRole.UserRole), option.rect.adjusted(0, 0, 0, -self.gap)
        painter.save()
        chosen = option.state & QStyle.StateFlag.State_Selected
        paint_pane(painter, rect, self.radius, self.colors["tile2" if chosen else "tile"], self.dark)
        badge, middle = self.badges[row["kind"]], rect.center().y() + 1
        painter.drawPixmap(rect.left() + 12, middle - badge.height() // 2, badge)
        left = rect.left() + 24 + badge.width()
        layout = QTextLayout(row["text"], self.words)
        layout.setTextOption(QTextOption(Qt.AlignmentFlag.AlignLeft))
        layout.beginLayout()
        places, width = [], rect.right() - 46 - left
        while len(places) < self.lines:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            places.append((line.textStart(), line.textLength()))
        layout.endLayout()
        texts = [row["text"][start:start + length] for start, length in places]
        metrics = QFontMetrics(self.words)
        if places and sum(places[-1]) < len(row["text"]):
            texts[-1] = metrics.elidedText(row["text"][places[-1][0]:], Qt.TextElideMode.ElideRight, width)
        top = middle - (21 * len(texts) + 19) // 2
        painter.setFont(self.words)
        painter.setPen(QColor(self.colors["ink"]))
        for number, text in enumerate(texts):
            painter.drawText(left, top + 21 * number + 16, text)
        painter.setFont(self.small)
        painter.setPen(QColor(self.colors["muted"]))
        painter.drawText(left, top + 21 * len(texts) + 14, row["note"])
        painter.drawPixmap(rect.right() - 36, middle - 10, self.pins[row["pinned"]])
        painter.restore()


class Pane(QWidget):
    def __init__(self, parent, place, radius, fill, dark, rim=True):
        super().__init__(parent)
        self.setGeometry(*place)
        self.radius, self.fill, self.dark, self.rim = radius, fill, dark, rim
        self.frames = None

    def paintEvent(self, _event):
        painter = QPainter(self)
        paint_pane(painter, self.rect(), self.radius, self.fill, self.dark, self.rim)
        if self.frames:
            self.frames.tick()


def label(parent, text, x, y, made, color, width=None):
    words = QLabel(text, parent)
    words.setTextFormat(Qt.TextFormat.PlainText)  # Otherwise Qt would read a copied <b> as a command.
    words.setFont(made)
    words.setStyleSheet(f"color:{color};background:transparent")
    words.move(x, y)
    if width:
        words.setWordWrap(True)
        words.setFixedWidth(width)
    words.adjustSize()
    return words


class Rows(QListView):
    def __init__(self, parent):
        super().__init__(parent)
        self.frames = win.Frames("scroll")

    def paintEvent(self, event):
        super().paintEvent(event)
        self.frames.tick()


def rows_view(parent, place, delegate, rows):
    view = Rows(parent)
    view.setGeometry(*place)
    model = Model()
    model.show(rows)
    view.setModel(model)
    view.setItemDelegate(delegate)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setFrameShape(QListView.Shape.NoFrame)
    view.setStyleSheet("QListView{background:transparent;outline:0}")
    view.viewport().setAutoFillBackground(False)
    view.setUniformItemSizes(True)
    return view, model


class History(QWidget):
    def __init__(self, options):
        super().__init__()
        dark = self.dark = options.dark
        colors = self.colors = win.LOOK[dark]
        self.setWindowTitle(win.TITLE)
        self.setFixedSize(win.WIDTH, win.HEIGHT)
        wall = draw.wall(win.WIDTH, win.HEIGHT, dark)
        self.wall = pixmap(wall)
        half, body, small = font(15, QFont.Weight.DemiBold), font(15), font(13)
        label(self, "ClipCascade", 60, 25, half, colors["ink"])
        self.drop = Pane(self, (10, 116, 170, 46), 16, colors["tile2"], dark, rim=False)
        self.drop.frames = win.Frames("drop")
        for number, (name, text) in enumerate(RAIL):
            button = QPushButton(text, self)
            button.setGeometry(10, 70 + 46 * number, 170, 46)
            button.setFont(half)
            button.setIconSize(QSize(22, 22))
            # Everything for both states is there from the start: changing a style sheet later costs 60 ms and the drop stumbles.
            pictures = QIcon()
            for on, state in ((True, QIcon.State.On), (False, QIcon.State.Off)):
                pictures.addPixmap(pixmap(draw.icon(name, 22, win.rgb(colors["tint" if on else "muted"]))), QIcon.Mode.Normal, state)
            button.setIcon(pictures)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setChecked(number == 1)
            button.setStyleSheet("QPushButton{border:0;text-align:left;padding-left:14px;background:transparent;color:%s}"
                                 "QPushButton:checked{color:%s}" % (colors["muted"], colors["tint"]))
            button.clicked.connect(lambda _=False, number=number: self.choose(number))
        self.slide = QVariantAnimation(self, duration=450)
        curve = QEasingCurve(QEasingCurve.Type.BezierSpline)
        curve.addCubicBezierSegment(QPointF(.3, 1.3), QPointF(.45, 1), QPointF(1, 1))
        self.slide.setEasingCurve(curve)
        self.slide.valueChanged.connect(lambda y: self.drop.move(10, round(y)))
        label(self, "Lịch sử sao chép", 218, 18, font(27, QFont.Weight.Bold), colors["ink"])
        Pane(self, (218, 68, 230, 50), 25, colors["well"], dark, rim=False)
        Pane(self, (221, 71, 112, 44), 22, colors["tile2"], dark, rim=False)
        label(self, "Lịch sử", 252, 82, half, colors["ink"])
        label(self, "Mẫu câu", 362, 82, half, colors["muted"])
        Pane(self, (458, 68, 486, 50), 25, colors["tile"], dark)
        glass = QLabel(self)
        glass.setPixmap(pixmap(draw.icon("search", 20, win.rgb(colors["muted"]))))
        glass.move(476, 83)
        self.field = QLineEdit(self)
        self.field.setGeometry(504, 74, 424, 38)
        self.field.setFont(body)
        self.field.setPlaceholderText("Tìm kiếm")
        self.field.setAccessibleName("Tìm kiếm")
        self.field.setStyleSheet(f"QLineEdit{{background:transparent;border:0;color:{colors['ink']}}}")
        self.view, self.model = rows_view(self, (218, 134, 404, win.HEIGHT - 134), Row(dark), find(""))
        self.view.setAccessibleName("Lịch sử sao chép")
        self.view.setStyleSheet(
            "QListView{background:transparent;outline:0}QScrollBar:vertical{background:transparent;width:8px}"
            "QScrollBar::handle:vertical{background:%s;border-radius:4px;min-height:40px}"
            "QScrollBar::add-line,QScrollBar::sub-line{height:0}QScrollBar::add-page,QScrollBar::sub-page{background:none}"
            % ("rgba(67,83,107,110)" if not dark else "rgba(198,208,224,110)"))
        self.field.textChanged.connect(self.search)
        Pane(self, (628, 134, 316, 388), 26, colors["tile"], dark)
        self.chosen = label(self, "", 646, 150, body, colors["ink"], 280)
        self.note = label(self, "", 646, 208, small, colors["muted"], 280)
        copy = QPushButton("  Sao chép", self)
        copy.setGeometry(646, 240, 280, 48)
        copy.setFont(half)
        copy.setIcon(QIcon(pixmap(draw.icon("copy", 20, (255, 255, 255)))))
        copy.setStyleSheet("QPushButton{color:#fff;border:0;border-radius:24px;background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
                           f"stop:0 {colors['accent2']},stop:.62 {colors['accent']})}}")
        for number, (name, text) in enumerate(ACTIONS):
            act = QPushButton("  " + text, self)
            act.setGeometry(646, 296 + 52 * number, 280, 48)
            act.setFont(body)
            color = colors["bad" if name == "trash" else "tint"]
            act.setIcon(QIcon(pixmap(draw.icon(name, 22, win.rgb(color)))))
            act.setIconSize(QSize(22, 22))
            act.setStyleSheet(f"QPushButton{{color:{color if name == 'trash' else colors['ink']};border:0;text-align:left;padding-left:12px;background:transparent}}")
        self.search()
        self.handle = int(self.winId())
        win.dress(self.handle, dark, caption=wall.getpixel((400, 0)))

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self.wall)
        painter.fillRect(self.rect(), QColor(*self.colors["pane"]))
        painter.fillRect(QRect(189, 0, 1, self.height()), QColor(*self.colors["line"]))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        slope = QLinearGradient(0, 19, 0, 53)
        slope.setColorAt(0, QColor(self.colors["accent2"]))
        slope.setColorAt(.62, QColor(self.colors["accent"]))
        painter.setBrush(slope)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(16, 19, 34, 34, 11, 11)
        painter.drawPixmap(22, 25, pixmap(draw.icon("logo", 22, (255, 255, 255))))

    def choose(self, number):
        self.slide.stop()
        self.slide.setStartValue(float(self.drop.y()))
        self.slide.setEndValue(70.0 + 46 * number)
        self.slide.start()

    def search(self, query=""):
        rows = find(query)
        self.model.show(rows)
        if rows:
            self.view.setCurrentIndex(self.model.index(0))
            self.chosen.setText(rows[0]["text"])
            self.chosen.adjustSize()
            self.note.setText(rows[0]["note"])

    def bring(self):
        win.fit(self.handle, *win.PLACE, win.WIDTH, win.HEIGHT)
        self.move(*win.PLACE)
        self.show()
        self.raise_()
        self.activateWindow()
        win.to_front(self.handle)
        self.field.setFocus()
        self.field.selectAll()


class Tray(QWidget):
    def __init__(self, options):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.options, self.ground = options, None
        dark = self.dark = options.dark
        colors = self.colors = win.LOOK[dark]
        self.setWindowTitle(win.TRAY_TITLE)
        if options.tray == "acrylic":
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(*win.TRAY)
        half, small = font(15, QFont.Weight.DemiBold), font(13)
        ball = Pane(self, (14, 14, 48, 48), 24, win.rgb(colors["ok"]) + (60,), dark)
        picture = QLabel(ball)
        picture.setPixmap(pixmap(draw.icon("sync", 24, win.rgb(colors["ok"]))))
        picture.move(12, 12)
        label(self, "Đã kết nối", 74, 17, half, colors["ink"])
        label(self, "2 thiết bị khác", 74, 40, small, colors["muted"])
        self.button(302, 16, 44, 44, "pause", "Tạm dừng 15 phút", 22, colors["ink"])
        view, self.model = rows_view(self, (14, 74, 332, 192), Row(dark, 56, 1, 18), find("")[2:5])
        view.setAccessibleName("Vừa chép")
        for number, at in enumerate((2, 3, 1, 4)):
            self.button(30 + 83 * number, 272, 52, 46, *RAIL[at], 18, colors["tint"])
            words = label(self, RAIL[at][1], 0, 324, small, colors["ink"])
            words.move(56 + 83 * number - words.width() // 2, 324)
        self.handle = int(self.winId())
        win.dress(self.handle, dark, backdrop=win.ACRYLIC if options.tray == "acrylic" else None)

    def button(self, x, y, width, height, name, text, radius, color):
        Pane(self, (x, y, width, height), radius, self.colors["tile"], self.dark)
        button = QPushButton(self)
        button.setGeometry(x, y, width, height)
        button.setIcon(QIcon(pixmap(draw.icon(name, 22, win.rgb(color)))))
        button.setIconSize(QSize(22, 22))
        button.setAccessibleName(text)
        button.setStyleSheet("QPushButton{border:0;background:transparent}")

    def paintEvent(self, _event):
        painter = QPainter(self)
        if self.ground is not None:
            painter.drawPixmap(0, 0, self.ground)
            painter.fillRect(self.rect(), QColor(*self.colors["pane"]))

    def bring(self):
        if self.options.tray == "still":
            self.ground = pixmap(win.behind_tray())
        self.move(*win.tray_place())
        self.show()
        self.raise_()
        self.activateWindow()
        win.to_front(self.handle)


class Bridge(QObject):
    event = Signal(str)


def main():
    options = win.options()
    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    history, tray, bridge = History(options), Tray(options), Bridge()
    actions = {"show": history.bring, "tray": tray.bring, "hide": lambda: (history.hide(), tray.hide())}
    bridge.event.connect(lambda name: actions[name]())
    for name in actions:
        win.on_event(name, lambda name=name: bridge.event.emit(name))
    if not options.hidden:
        history.bring()
    app.processEvents()
    print(f"drawn {time.time() - STARTED:.3f} s after the first line", flush=True)
    app.exec()


if __name__ == "__main__":
    main()
