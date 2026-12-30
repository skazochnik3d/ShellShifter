"""Lessons: a cap beside a function dims the screen, keeps the row of the function lit and shows a short clip."""
import base64
import math
from maya import cmds
try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
import uv_straight_language as language
# Every launch reloads this module: isinstance needs its current classes, not the imported names.
import uv_straight_preview as preview
from uv_straight_preview import DisplayButtonFeedback, display_motion_enabled

ENABLED = 'shellShifterLessons'
SEEN = 'shellShifterLessonsSeen'
# key: name, English text, Russian text. The clips are in uv_straight_tutorial_clips.
LESSONS = {
    'unwrap': ('Unwrap Mesh',
        'Unwraps the whole mesh. Select edges for the seams and press Unwrap Mesh. Add more edges and press again: the old seams stay.',
        'Разворачивает весь меш. Выдели рёбра для швов и нажми Unwrap Mesh. Добавь ещё рёбра и нажми снова: старые швы останутся.'),
    'straighten': ('Straighten',
        'Straightens curved shells into even strips, also strips with triangles. Select them and press Straighten.',
        'Выпрямляет изогнутые шеллы в ровные ленты, в том числе полоски с треугольниками. Выдели их и нажми Straighten.'),
    'stack': ('Stack',
        'Stacks matching shells, even rotated ones and ones of another size. Select them and press Stack.',
        'Складывает одинаковые шеллы стопкой, даже повёрнутые и разного размера. Выдели их и нажми Stack.'),
    'transfer': ('Transfer',
        'Copies UVs and seams from one mesh to others. Select the mesh with good UVs, Shift-click the others and press Transfer.',
        'Переносит UV и швы с одного меша на другие. Выдели меш с хорошей развёрткой, с Shift остальные и нажми Transfer.'),
    'manual': ('Manual Pins',
        'Pins the selected points or edges so that Unfold makes them straight. H pin: horizontally, V pin: vertically.',
        'Закрепляет выделенные точки или рёбра, чтобы Unfold сделал их ровными. H pin: по горизонтали, V pin: по вертикали.'),
    'pins': ('Auto Pins',
        'Pins a side of a shell so that Unfold makes it straight. Turn on Auto H/V, click the first edge, then Shift-click the last one.',
        'Закрепляет край шелла, чтобы Unfold сделал его ровным. Включи Auto H/V, кликни первое ребро, потом с Shift последнее.'),
    'done': ('Done UVs',
        'Paints finished meshes green, so you see what is left to unwrap. Select a mesh and press Mark Done UVs. The mark is saved in the scene.',
        'Красит готовые меши зелёным: сразу видно, что ещё не развёрнуто. Выдели меш и нажми Mark Done UVs. Пометка хранится в сцене.'),
    'tile': ('Tile 1001',
        'Chooses the tile for packing. Press the button and click a tile in the UV Editor: Pack UVs puts the selected shells there.',
        'Выбирает тайл для упаковки. Нажми кнопку и кликни тайл в UV Editor: Pack UVs уложит выделенные шеллы в него.'),
    'other': ('Pack to Other',
        'Fits the selected shells into the free space of the tile. The shells already there do not move.',
        'Укладывает выделенные шеллы в свободное место тайла. Те, что там уже лежат, не сдвигаются.'),
    'square': ('To Square / To Rectangle',
        'To Square stretches the selected shells from half of the tile to the full square, To Rectangle squeezes them back. For UV Area: Half.',
        'To Square растягивает выделенные шеллы с половины тайла на весь квадрат, To Rectangle сжимает обратно. Для UV Area: Half.'),
    'texel': ('Texel Groups',
        'Every group has its own texel density. Select shells and press + in the row of a group: they take its density at once.',
        'У каждой группы свой тексель. Выдели шеллы и нажми + в строке группы: они сразу получат её тексель.'),
    'shell': ('Shell Groups',
        'Keeps shells together when packing. A: the whole group is one block. R: the shells stay close but are placed one by one.',
        'Держит шеллы вместе при упаковке. A: вся группа одним блоком. R: шеллы рядом, но укладываются по отдельности.'),
    'tiles': ('Group Tiles',
        'Shows a colored square for every group. Drop a shell into it: the shell joins the group and is packed with the others at once.',
        'Показывает цветной квадрат для каждой группы. Брось в него шелл: он войдёт в группу и сразу уложится с остальными.'),
    'keep': ('Keep Texel Groups',
        'Keeps the texel density of the groups when packing. Without it Pack UVs enlarges the shells to fill the tile. If they do not fit, all shrink evenly.',
        'Сохраняет тексель групп при упаковке. Без него Pack UVs увеличит шеллы на весь тайл. Если не помещаются, все уменьшатся одинаково.'),
    'textures': ('Texture Transfer',
        'Moves the textures to the new layout. Turn it on before packing, and after Pack UVs press Transfer & Connect Textures.',
        'Переносит текстуры на новую раскладку. Включи до упаковки, а после Pack UVs нажми Transfer & Connect Textures.'),
    'butterfly': ('Fix Butterfly',
        'Cuts a shell that is folded over and still sewn along the fold. The borders get selected, the UVs stay in place.',
        'Разрезает шелл, который сложился пополам и остался сшитым по сгибу. Границы выделяются, UV остаются на месте.'),
    'cleanup': ('UV Sets Cleanup',
        'Collects the good shells of all UV sets in map1 and deletes the extra sets. Select meshes and press Clean Up Extra UV Sets.',
        'Собирает хорошие шеллы из всех UV-сетов в map1 и удаляет лишние сеты. Выдели меши и нажми Clean Up Extra UV Sets.'),
    'overlaps': ('Find Overlaps',
        'Finds the extra copies in stacks of shells. Select shells, press the button, then move the copies to the next tile with the arrows.',
        'Находит лишние копии в стопках шеллов. Выдели шеллы, нажми кнопку, потом сдвинь копии стрелками в соседний тайл.'),
    'originals': ('Originals',
        'Chooses the mesh that stays in place. Select it and press Set: Find Overlaps takes only the copies, an arrow moves them.',
        'Выбирает, какой меш останется на месте. Выдели его и нажми Set: Find Overlaps возьмёт только копии, стрелка их сдвинет.'),
}


def enabled():
    return bool(cmds.optionVar(query=ENABLED)) if cmds.optionVar(exists=ENABLED) else True


def seen():
    return set(str(cmds.optionVar(query=SEEN)).split(',')) if cmds.optionVar(exists=SEEN) else set()


def refresh():
    """The docked palette and the popup show the same state."""
    for widget in QtWidgets.QApplication.allWidgets():
        if hasattr(widget, 'tutorial'):
            widget.tutorial.refresh()


def cap_path():
    path = QtGui.QPainterPath()
    path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*p) for p in ((9, 3.5), (1.8, 7), (9, 10.5), (16.2, 7), (9, 3.5))]))
    path.moveTo(4.7, 8.6)
    path.lineTo(4.7, 12.3)
    path.cubicTo(5.9, 13.5, 7.3, 14, 9, 14)
    path.cubicTo(10.7, 14, 12.1, 13.5, 13.3, 12.3)
    path.lineTo(13.3, 8.6)
    path.moveTo(16.2, 7)
    path.lineTo(16.2, 11.3)
    return path


class Cap(QtWidgets.QAbstractButton):
    """A graduation cap: a badge on the corner of a button, or a plain icon inside a row or the header."""
    def __init__(self, parent, size, *, badge=False):
        super().__init__(parent)
        self.badge = badge
        self.seen = False
        self.shown = 1.
        self.setFixedSize(*size)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.TabFocus)
        self.setAttribute(QtCore.Qt.WA_Hover)
        DisplayButtonFeedback(self)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        center = QtCore.QRectF(self.rect()).center()
        painter.translate(center)
        painter.setOpacity(self.shown)
        painter.scale(.8 + .2 * self.shown, .8 + .2 * self.shown)
        hover, on = self.underMouse(), self.isChecked()
        size = 11 if self.badge else 18 if self.isCheckable() else 16
        if self.badge:
            box, radius = QtCore.QRectF(-8, -8, 16, 16), 5.5
            fill, border = ('#3a3a3a', '#5c5c5c') if self.seen else ('#2d405c', '#5576a6')
            fill, color = '#3f6094' if hover else fill, '#a4a4a4' if self.seen else '#ffffff'
        else:
            box, radius = QtCore.QRectF(-center.x(), -center.y(), self.width(), self.height()).adjusted(.5, .5, -.5, -.5), 8
            fill, border = ('#2d405c', '#5576a6') if on else ('#14ffffff', None) if hover else (None, None)
            color = '#ffffff' if on else '#8c8c8c' if self.seen or self.isCheckable() else '#8fb6ee'
        if self.hasFocus():
            border = '#96bbef'
        painter.setPen(QtGui.QColor(border) if border else QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(fill) if fill else QtCore.Qt.NoBrush)
        painter.drawRoundedRect(box, radius, radius)
        painter.scale(size / 18, size / 18)
        painter.translate(-9, -9)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.setPen(QtGui.QPen(QtGui.QColor(color), 1.5, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
        painter.drawPath(cap_path())
        painter.end()


class LessonsButton(Cap):
    """The cap in the header shows or hides the caps beside the functions."""
    def __init__(self, parent, height=27):
        super().__init__(parent, (27, height))
        self.setObjectName('shellshifterLessons')
        self.setCheckable(True)
        self.setChecked(enabled())
        self.setToolTip('Tutorials: lesson icons next to functions')
        self.setAccessibleName('Tutorials')
        self.clicked.connect(self.save)

    def save(self, checked):
        cmds.optionVar(intValue=(ENABLED, int(checked)))
        refresh()


class Tutorial(QtCore.QObject):
    """The caps of one palette. `rows` maps a lesson to the widgets that stay lit in it."""
    def __init__(self, window, rows):
        super().__init__(window)
        self.window, self.rows = window, rows
        self.lesson = None
        self.caps = {}
        self.fade = QtCore.QVariantAnimation(self)
        self.fade.setEasingCurve(QtCore.QEasingCurve.OutQuint)
        self.fade.valueChanged.connect(self.set_shown)
        self.shown = float(enabled())
        for key, widgets in rows.items():
            name = LESSONS[key][0]
            badge = isinstance(widgets[-1], QtWidgets.QPushButton) and not isinstance(widgets[0], QtWidgets.QLabel)
            host = widgets[0].parentWidget()
            while badge and not host.property('displayCard') and not isinstance(host, preview.CollapsibleSection):
                host = host.parentWidget()  # A badge sticks out of the row of its button.
            cap = Cap(host, (24, 24) if badge else (28, 28), badge=badge)
            cap.setObjectName('lesson_' + key)
            cap.setToolTip('Lesson: ' + name)
            cap.setAccessibleName('Lesson: ' + name)
            cap.clicked.connect(lambda checked=False, key=key: self.open(key))
            self.caps[key] = cap
            for widget in widgets:
                while widget is not host:
                    widget.installEventFilter(self)
                    widget = widget.parentWidget()
        self.refresh()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QtCore.QEvent.Move, QtCore.QEvent.Resize, QtCore.QEvent.ShowToParent, QtCore.QEvent.HideToParent):
            self.place()
        elif (kind in (QtCore.QEvent.MouseButtonRelease, QtCore.QEvent.KeyRelease) and isinstance(watched, preview.DisplaySwitch) and
                watched.isDown() and not watched.isChecked() and enabled()):
            key = next(key for key, widgets in self.rows.items() if watched in widgets)
            if key not in seen():
                # The first turn-on opens the lesson; its button turns the switch on.
                watched.setDown(False)
                watched.released.emit()
                QtCore.QTimer.singleShot(0, lambda: self.open(key, turn_on=True))
                return True
        return False

    def place(self):
        for key, cap in self.caps.items():
            widgets = self.rows[key]
            row = QtCore.QRect()
            for widget in widgets:
                row |= QtCore.QRect(widget.mapTo(cap.parentWidget(), QtCore.QPoint()), widget.size())
            right = row.x() + row.width()
            cap.move(*((right - 16, row.y() - 9) if cap.badge else
                       (right - (59 if isinstance(widgets[0], preview.DisplaySwitch) else 26), row.y() - 1)))
            cap.setVisible(self.shown > 0 and widgets[0].isVisibleTo(cap.parentWidget()))

    def refresh(self):
        watched, on = seen(), enabled()
        for key, cap in self.caps.items():
            cap.seen = key in watched
            cap.update()
        button = self.window.findChild(LessonsButton)
        if button is not None:
            button.setChecked(on)
        self.fade.stop()
        if self.shown != on and self.window.isVisible() and display_motion_enabled():
            self.fade.setDuration(180 if on else 105)
            self.fade.setStartValue(self.shown)
            self.fade.setEndValue(float(on))
            self.fade.start()
        else:
            self.set_shown(float(on))

    def set_shown(self, value):
        self.shown = value
        for cap in self.caps.values():
            cap.shown = value
            cap.update()
        self.place()

    def open(self, key, turn_on=False):
        if self.lesson is not None or not self.rows[key][0].isVisible():
            return
        self.window.palette_height.scroll.ensureWidgetVisible(self.rows[key][0], 0, 12)
        self.lesson = Lesson(self, key, turn_on)

    def stop(self):
        if self.lesson is not None:
            self.lesson.finish()


def spring(t):
    """A damped spring that goes about 6 % over the target once."""
    return 1. if t >= 1 else 1 - math.exp(-6.5 * t) * (math.cos(7.3 * t) + .89 * math.sin(7.3 * t))


class Lesson(QtWidgets.QWidget):
    """A transparent layer over the screen of the palette; it paints the dimming, the light and the card."""
    BLUE = ('QPushButton { min-height: 0; padding: 0 17px; font-size: 13px; color: #ffffff; background: #3f6094;'
            ' border: 1px solid #3f6094; border-top-color: #6488bd; border-radius: 9px; }'
            'QPushButton:hover { background: #4a6ea6; } QPushButton:focus { border-color: #96bbef; }')
    GRAY = ('QPushButton { min-height: 0; padding: 0 17px; font-size: 13px; color: #ffffff; background: #262626;'
            ' border: 1px solid #6a6a6a; border-radius: 10px; } QPushButton:hover { background: #333333; }')

    def __init__(self, tutorial, key, turn_on):
        super().__init__(tutorial.window, QtCore.Qt.Tool | QtCore.Qt.FramelessWindowHint | QtCore.Qt.NoDropShadowWindowHint)
        import uv_straight_tutorial_clips as clips
        self.tutorial, self.key, self.turn_on = tutorial, key, turn_on
        self.widgets = tutorial.rows[key]
        self.switch = self.widgets[0] if isinstance(self.widgets[0], preview.DisplaySwitch) else None
        self.closing = False
        self.motion = display_motion_enabled()
        self.setObjectName('shellshifterLesson')
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        russian = language.language() == 'ru'
        self.name, text = LESSONS[key][0], LESSONS[key][2 if russian else 1]
        self.setWindowTitle(self.name)
        self.setAccessibleName(self.name)
        self.setAccessibleDescription(text)
        self.button = QtWidgets.QPushButton(('Включить' if russian else 'Turn on') if turn_on else
                                            ('Понятно' if russian else 'Got it'), self)
        self.button.setObjectName('lessonAccept')
        self.button.setStyleSheet(self.BLUE)
        self.button.ensurePolished()
        self.button.setFixedSize(max(128, self.button.sizeHint().width()), 34)
        self.button.clicked.connect(lambda: self.leave(turn_on=self.turn_on))
        self.replay = QtWidgets.QPushButton('Показать ролик' if russian else 'Play the clip', self)
        self.replay.setObjectName('lessonPlay')
        self.replay.setStyleSheet(self.GRAY)
        self.replay.ensurePolished()
        self.replay.setFixedSize(self.replay.sizeHint().width(), 38)
        self.replay.clicked.connect(self.play)
        for button in (self.button, self.replay):
            button.setCursor(QtCore.Qt.PointingHandCursor)
            DisplayButtonFeedback(button)
            button.hide()
        self.title_font, text_font = QtGui.QFont(self.font()), QtGui.QFont(self.font())
        self.title_font.setPixelSize(18)
        self.title_font.setWeight(QtGui.QFont.DemiBold)
        text_font.setPixelSize(14)
        self.document = QtGui.QTextDocument(self)
        self.document.setDefaultFont(text_font)
        self.document.setDocumentMargin(0)
        self.document.setHtml('<p style="margin:0;line-height:21px;color:#c8c8c8">' + text + '</p>')
        self.line = 64 * QtGui.QFontMetrics(text_font).horizontalAdvance('0')
        self.clip = QtCore.QBuffer(self)
        self.clip.setData(base64.b64decode(clips.CLIPS[key]))
        self.clip.open(QtCore.QIODevice.ReadOnly)
        self.movie = QtGui.QMovie(self.clip, QtCore.QByteArray(b'webp'), self)
        self.movie.jumpToFrame(0)
        self.movie.frameChanged.connect(lambda number: self.update(self.media))
        row = self.lit_row(QtCore.QPoint())
        screen = QtGui.QGuiApplication.screenAt(row.center().toPoint()) or tutorial.window.screen()
        self.setGeometry(screen.availableGeometry())
        self.row = self.lit_row(self.geometry().topLeft())
        self.place()
        self.easing = QtCore.QEasingCurve(QtCore.QEasingCurve.OutQuint)
        self.animation = QtCore.QVariantAnimation(self)
        self.animation.valueChanged.connect(self.step)
        self.animation.finished.connect(self.finished)
        # dim and card are opacities; glow widens the light, shift moves the card towards the row (pixels).
        self.now = dict(dim=0., card=0., glow=9., scale=.82, shift=46.) if self.motion else dict(dim=0., card=0., glow=0., scale=1., shift=0.)
        self.opened, self.opened_at = QtCore.QElapsedTimer(), QtGui.QCursor.pos()
        self.opened.start()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self.run(dict(dim=(1., 0, 160), card=(1., 70, 120), glow=(0., 0, 560, spring), scale=(1., 70, 620, spring), shift=(0., 70, 620, spring))
                 if self.motion else dict(dim=(1., 0, 120), card=(1., 0, 120)))

    def lit_row(self, origin):
        row = QtCore.QRect()
        for widget in self.widgets:
            row |= QtCore.QRect(widget.mapToGlobal(QtCore.QPoint()), widget.size())
        return QtCore.QRectF(row.translated(-origin))

    # Layout: the lit row never moves; the card takes the side of it that leaves the largest picture.
    def place(self):
        width, height, row, gap, margin = self.width(), self.height(), self.row, 28, 12

        def fit(room, tall):
            w = min(860, int(room))
            while w >= 200:
                self.place_texts(w)
                if round(w * 9 / 16) + self.text_height <= tall:
                    return w
                # A long text takes height from the clip.
                w = min(w - 8, int((tall - self.text_height) * 16 / 9))
            return 0
        across, tall = width - 2 * margin, height - 2 * margin
        widths = {'left': fit(row.left() - gap - margin, tall), 'right': fit(width - row.right() - gap - margin, tall),
                  'below': fit(across, height - row.bottom() - gap - margin), 'above': fit(across, row.top() - gap - margin)}
        side = max(widths, key=widths.get)
        w = max(200, widths[side])
        self.place_texts(w)
        media = round(w * 9 / 16)
        h = media + self.text_height
        center, beside = row.center(), side in ('left', 'right')
        clamp = lambda value, low, high: max(low, min(value, high))
        x = row.left() - gap - w if side == 'left' else row.right() + gap if side == 'right' else center.x() - w / 2
        y = row.bottom() + gap if side == 'below' else row.top() - gap - h if side == 'above' else center.y() - h / 2
        x, y = clamp(x, margin, width - w - margin), clamp(y, margin, max(margin, height - h - margin))
        self.card = QtCore.QRect(round(x), round(y), w, h)
        self.media = QtCore.QRect(self.card.x(), self.card.y(), w, media)
        # The notch looks at the row and is the point the card grows from; 30 keeps it off the round corners.
        self.toward = QtCore.QPointF(*dict(left=(1, 0), right=(-1, 0), below=(0, -1), above=(0, 1))[side])
        if beside:
            ny = clamp(center.y(), self.card.y() + 30, self.card.y() + h - 30)
            self.notch = QtCore.QPointF(self.card.x() + (w if side == 'left' else 0), ny)
        else:
            nx = clamp(center.x(), self.card.x() + 30, self.card.x() + w - 30)
            self.notch = QtCore.QPointF(nx, self.card.y() + (0 if side == 'below' else h))
        self.notch_color = '#5d5d5d' if self.notch.y() < self.media.bottom() else '#262626'
        origin = QtCore.QPoint(self.card.x(), self.media.y() + media)
        self.button.move(origin + self.button_place)
        self.replay.move(self.media.center() - self.replay.rect().center())
        self.draw_card()
        self.draw_texts(origin)

    def place_texts(self, w):
        """Places inside the text part of a card `w` wide: beside the button, or above it in a narrow card."""
        narrow = w < 560
        side, top, bottom = (16, 12, 14) if narrow else (20, 16, 18)
        button = self.button.width()
        self.document.setTextWidth(min(w - 2 * side - (0 if narrow else button + 28), self.line))
        body = 28 + round(self.document.size().height())
        self.text_height = top + body + bottom + (46 if narrow else 0)
        self.text_place = QtCore.QPoint(side, top)
        self.button_place = QtCore.QPoint(side, top + body + 12) if narrow else QtCore.QPoint(w - side - button, (self.text_height - 34) // 2)

    def layer(self, area):
        """A transparent pixmap of `area` with a painter in the coordinates of this widget."""
        ratio = self.devicePixelRatioF()
        pixmap = QtGui.QPixmap(area.size() * ratio)
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(pixmap)
        painter.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.SmoothPixmapTransform)
        painter.translate(-area.topLeft())
        painter.setPen(QtCore.Qt.NoPen)
        return pixmap, painter

    def draw_card(self):
        """Shadow, notch, card and the current frame of the clip, ready for scaling and fading."""
        self.card_area = self.card.adjusted(-90, -70, 90, 110)
        self.card_layer, painter = self.layer(self.card_area)
        # A tiny picture stretched back is the blurred shadow.
        tiny = QtGui.QImage(self.card_area.size() / 30, QtGui.QImage.Format_ARGB32_Premultiplied)
        tiny.fill(QtCore.Qt.transparent)
        blur = QtGui.QPainter(tiny)
        blur.setRenderHint(QtGui.QPainter.Antialiasing)
        blur.scale(tiny.width() / self.card_area.width(), tiny.height() / self.card_area.height())
        blur.fillRect(QtCore.QRectF(self.card.translated(-self.card_area.topLeft() + QtCore.QPoint(0, 20))), QtGui.QColor(0, 0, 0, 153))
        blur.end()
        painter.drawImage(self.card_area, tiny)
        painter.save()
        painter.translate(self.notch)
        painter.rotate(45)
        painter.setBrush(QtGui.QColor(self.notch_color))
        painter.drawRect(-11, -11, 22, 22)
        painter.restore()
        painter.setBrush(QtGui.QColor('#262626'))
        painter.drawRoundedRect(self.card, 14, 14)
        # The shadow of the clip on the text part ends after 40 pixels.
        top = self.media.y() + self.media.height()
        shade = QtGui.QLinearGradient(0, top, 0, top + 40)
        for i, alpha in enumerate((105, 77, 48, 24, 10, 0)):
            shade.setColorAt(i / 5, QtGui.QColor(0, 0, 0, alpha))
        painter.fillRect(QtCore.QRect(self.card.x(), top, self.card.width(), 40), shade)
        self.draw_media(painter)
        painter.end()

    def draw_media(self, painter):
        """The clip fills the top of the card and shares its round corners."""
        path, box = QtGui.QPainterPath(), QtCore.QRectF(self.media)
        path.moveTo(box.bottomLeft())
        path.lineTo(box.left(), box.top() + 14)
        path.arcTo(box.left(), box.top(), 28, 28, 180, -90)
        path.arcTo(box.right() - 28, box.top(), 28, 28, 90, -90)
        path.lineTo(box.bottomRight())
        path.closeSubpath()
        frame = self.movie.currentPixmap()
        brush = QtGui.QBrush(QtGui.QColor('#5d5d5d'))
        if not frame.isNull():
            brush = QtGui.QBrush(frame)
            brush.setTransform(QtGui.QTransform().translate(box.x(), box.y()).scale(box.width() / frame.width(), box.height() / frame.height()))
        painter.fillPath(path, brush)

    def draw_texts(self, origin):
        self.text_area = QtCore.QRect(origin, QtCore.QSize(self.card.width(), self.text_height))
        self.text_layer, painter = self.layer(self.text_area)
        painter.translate(origin)
        painter.setFont(self.title_font)
        painter.setPen(QtGui.QColor('#f2f2f2'))
        painter.drawText(QtCore.QRect(self.text_place, QtCore.QSize(self.card.width(), 24)), QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, self.name)
        painter.translate(self.text_place + QtCore.QPoint(0, 28))
        self.document.drawContents(painter)
        painter.end()
        self.button_layer, painter = self.layer(self.button.rect())
        # Without the window background, which grab() would paint under the round corners.
        self.button.render(painter, QtCore.QPoint(), QtGui.QRegion(), QtWidgets.QWidget.DrawChildren)
        painter.end()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHints(QtGui.QPainter.Antialiasing | QtGui.QPainter.SmoothPixmapTransform)
        if self.media.contains(event.rect()) and self.movie.state() == QtGui.QMovie.Running:
            painter.fillRect(event.rect(), QtGui.QColor(0, 0, 0, 173))
            painter.drawPixmap(self.card_area.topLeft(), self.card_layer)
            self.draw_media(painter)
            return
        now, glow = self.now, self.now['glow']
        path = QtGui.QPainterPath()
        path.addRect(QtCore.QRectF(self.rect()))
        path.addRoundedRect(self.row.adjusted(-6 - glow, -4 - glow, 6 + glow, 4 + glow), 10 + glow, 10 + glow)
        # Windows passes clicks through fully transparent pixels, so the light keeps one level of black.
        painter.fillRect(self.rect(), QtGui.QColor(0, 0, 0, 1))
        painter.fillPath(path, QtGui.QColor(0, 0, 0, round(173 * now['dim'])))
        if now['card'] <= 0:
            return
        painter.translate(self.notch + self.toward * now['shift'])
        painter.scale(now['scale'], now['scale'])
        painter.translate(-self.notch)
        painter.setOpacity(now['card'])
        painter.drawPixmap(self.card_area.topLeft(), self.card_layer)
        if self.movie.state() == QtGui.QMovie.Running:
            self.draw_media(painter)
        painter.drawPixmap(self.text_area.topLeft(), self.text_layer)
        if self.button.isHidden():
            painter.drawPixmap(self.button.pos(), self.button_layer)

    # Motion: every change starts from the current frame, so an unfinished opening turns back without a jump.
    def run(self, tracks):
        self.tracks = {name: (self.now[name], *track, self.easing.valueForProgress)[:5] for name, track in tracks.items()}
        self.animation.stop()
        self.animation.setDuration(max(delay + length for _, _, delay, length, _ in self.tracks.values()))
        self.animation.setStartValue(0.)
        self.animation.setEndValue(float(self.animation.duration()))
        self.animation.start()

    def step(self, time):
        for name, (start, end, delay, length, easing) in self.tracks.items():
            part = easing(max(0., min(1., (time - delay) / length)))
            self.now[name] = start + (end - start) * part
        self.update()

    def finished(self):
        if self.closing:
            self.finish()
            return
        self.button.show()
        self.button.setFocus()
        if self.motion:
            self.play()
        else:
            self.replay.show()
        self.update()

    def play(self):
        self.replay.hide()
        self.movie.start()
        self.button.setFocus()

    def leave(self, turn_on=False, flip=False):
        if self.closing:
            return
        self.closing = True
        self.movie.setPaused(True)
        self.draw_card()
        self.movie.stop()
        self.button.hide()
        self.replay.hide()
        cmds.optionVar(stringValue=(SEEN, ','.join(sorted(seen() | {self.key}))))
        refresh()
        self.run(dict(card=(0., 0, 150), scale=(.9, 0, 150), shift=(18., 0, 150), dim=(0., 0, 170)) if self.motion else
                 dict(card=(0., 0, 100), dim=(0., 0, 100)))
        if self.switch is not None and (flip or turn_on and not self.switch.isChecked()):
            self.switch.click()

    def finish(self):
        self.closing = True
        self.animation.stop()
        self.movie.stop()
        self.tutorial.lesson = None
        self.close()

    # Input
    def mousePressEvent(self, event):
        point = event.pos()
        second = (self.opened.elapsed() < QtWidgets.QApplication.doubleClickInterval() and
                  (QtGui.QCursor.pos() - self.opened_at).manhattanLength() < 8)
        if event.button() != QtCore.Qt.LeftButton or self.card.contains(point) or second:
            return  # The second click of a double-click must not close the lesson.
        cap = self.tutorial.caps[self.key]
        x = self.mapToGlobal(point).x() - cap.mapToGlobal(QtCore.QPoint()).x()
        lit = self.row.adjusted(-6, -4, 6, 4).contains(QtCore.QPointF(point))
        self.leave(flip=lit and not 0 <= x < cap.width())

    def event(self, event):
        if event.type() == QtCore.QEvent.ShortcutOverride:
            event.accept()  # Maya hotkeys stay out of the lesson.
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_Escape:
            self.leave()
        elif event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            self.leave(turn_on=self.turn_on)
        event.accept()

    def closeEvent(self, event):
        self.tutorial.lesson = None
        super().closeEvent(event)
