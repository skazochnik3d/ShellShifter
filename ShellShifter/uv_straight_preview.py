"""Tool UI, color preview and optional native UV-editor annotations."""
from pathlib import Path
import sys

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
import maya.cmds as cmds
import math
from maya.app.general.mayaMixin import MayaQWidgetDockableMixin
from uv_straight_changes import ChangeTracker
from uv_straight_actions import tooltip_label
import uv_straight_language as ui_language

COLORS = {'H': '#ff963b', 'V': '#38c9ff'}
CONTROL_SPACING = 6
DOCK_CONTROL = 'uvStraightQtWindowWorkspaceControl'
UV_TOOLKIT_CONTROL = 'UVToolkitDockControl'
POPUP_OBJECT = 'uvStraightQtPopup'
_popup = globals().get('_popup')
_exit_callback = globals().get('_exit_callback')
_startup_defaults_applied = globals().get('_startup_defaults_applied', False)
SECTION_DEFINITIONS = (
    ('unwrap', 'Unwrap', True), ('packing', 'Packing', False),
    ('materials', 'Materials', False),
    ('display', 'Display', False),
    ('checks', 'UV Checks', False),
    ('overlaps', 'Move Overlaps', False),
    ('settings', 'Keymaps', False), ('updates', 'Updates', False))



DISPLAY_MENU_STYLE = """
    QMenu, QComboBox QAbstractItemView {
        background: #252525; color: #eeeeee; border: 1px solid #494949;
        border-radius: 9px; padding: 4px; outline: 0;
        selection-background-color: #354d70; selection-color: #ffffff;
    }
    QComboBox QAbstractItemView { border-radius: 0; padding: 0; }
    QMenu::item, QComboBox QAbstractItemView::item {
        padding: 5px 9px; border-radius: 5px; min-height: 18px;
    }
    QMenu::item:selected, QComboBox QAbstractItemView::item:selected {
        background: #354d70; color: #ffffff;
    }
"""

DISPLAY_STYLE = """
    QFrame#section_display, QFrame#section_unwrap, QFrame#section_packing,
    QFrame#section_checks, QFrame#section_materials, QFrame#section_overlaps,
    QFrame#section_settings { background: #2e2e2e; border: 1px solid #333333; border-radius: 12px; }
    QFrame[displayCard="true"] { background: #242424; border: 1px solid #202020; border-radius: 10px; }
    QFrame[displayCard="true"][displayOff="true"] { background: #2e2e2e; border-color: #393939; }
    QFrame#texelDensityResults { background: #292929; border: 1px solid #393939; border-radius: 7px; }
    QFrame#texelDensityResults QPushButton { background: transparent; border-color: transparent; text-align: left; }
    QFrame#texelDensityResults QPushButton:hover { background: #3a3a3a; }
    QFrame#texelDensityResults QPushButton:focus { border-color: #73a6eb; }
    QLabel[displayFieldLabel="true"] { color: #a4a4a4; }
    QLabel#unwrapCardTitle, QLabel#paletteCardTitle { color: #dedede; font-weight: 600; }
    QLineEdit { min-height: 17px; }
    QPushButton:checked { background: #354d70; border-color: #5072a1; }
    QPushButton[palettePrimary="true"]:enabled { background: #354d70; border-color: #5072a1; }
    QPushButton[palettePrimary="true"]:hover { background: #3d5980; border-color: #688cbc; }
    QPushButton[palettePrimary="true"]:pressed { background: #293e5b; }
    QPushButton[palettePrimary="true"]:focus { border-color: #96bbef; }
    QAbstractSpinBox::up-button, QAbstractSpinBox::down-button { background: #333333; }
    QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: #4b4b4b; }
    QFrame[displayDivider="true"] { background: #353535; border: 0; }
    QPushButton {
        background: qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #3e3e3e,stop:1 #373737);
        border: 1px solid #494949; border-radius: 8px; padding: 3px 5px;
    }
    QPushButton:hover { background: #494949; border-color: #595959; }
    QPushButton:pressed { background: #303030; border-color: #282828; }
    QPushButton:focus { border-color: #73a6eb; }
    QPushButton:disabled { background: #2e2e2e; border-color: #363636; color: #969696; }
    QSpinBox, QDoubleSpinBox, QComboBox, QLineEdit {
        background: #1d1d1d; border-color: #393939; border-radius: 8px;
        selection-background-color: #354d70;
    }
    QSpinBox QLineEdit, QDoubleSpinBox QLineEdit { background: transparent; border: 0; padding: 0; }
    QDoubleSpinBox#texelDensityValue { padding: 0 1px; min-width: 0; }
    QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: #73a6eb; }
    QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled { background: #242424; color: #a2a2a2; }
    QComboBox::down-arrow { image: none; }
    QToolButton#displayMapSizeMenu { border-radius: 5px; padding: 0; }
    QToolButton#displayMapSizeMenu:hover { background: #393939; }
    QToolButton#displayMapSizeMenu:focus { border: 1px solid #73a6eb; }
    QToolButton#displayMapSizeMenu::menu-indicator { image: none; width: 0; }
"""


# Unwrap only: flat controls, borderless cards, quiet card titles (approved 2026-12-09).
UNWRAP_STYLE = """
    QFrame[displayCard="true"] { border-color: transparent; }
    QLabel#unwrapCardTitle { color: #b4b4b4; font-weight: 600; font-size: 12px; }
    QPushButton { background: #3a3a3a; border: 1px solid #2c2c2c; border-top-color: #474747; }
    QPushButton:hover { background: #434343; border-color: #333333; border-top-color: #505050; }
    QPushButton:pressed { background: #303030; border-color: #282828; }
    QPushButton:focus { border-color: #73a6eb; }
    QPushButton[palettePrimary="true"]:enabled { color: #ffffff; border-color: #2c4260; border-top-color: #5a77a0; }
    QPushButton[palettePrimary="true"]:focus { border-color: #96bbef; }
"""

# Unwrap A1 (approved 2026-12-16): lighter buttons that stand off the card.
UNWRAP_A1_STYLE = UNWRAP_STYLE + """
    QPushButton {
        background: #4a4a4a; color: #f2f2f2; padding: 0 3px; min-height: 27px; max-height: 27px;
        border-color: #4a4a4a; border-top-color: #5c5c5c; border-bottom-color: #1a1a1a;
    }
    QPushButton:hover { background: #555555; border-color: #555555; border-top-color: #676767; border-bottom-color: #1a1a1a; }
    QPushButton:pressed { background: #3c3c3c; border-color: #3c3c3c; }
    QPushButton:focus { border-color: #73a6eb; }
    QPushButton[palettePrimary="true"]:enabled { background: #3f6094; border-color: #3f6094; border-top-color: #6488bd; border-bottom-color: #1a1a1a; }
    QPushButton[palettePrimary="true"]:hover { background: #4a6ea6; }
    QPushButton[palettePrimary="true"]:pressed { background: #334e79; }
    QPushButton[palettePrimary="true"]:focus { border-color: #96bbef; }
    QSpinBox, QDoubleSpinBox { color: #f2f2f2; }
"""
# Transform rows share these widths, so both rows use the same edges.
UNWRAP_LEFT_WIDTH, UNWRAP_SIDE_WIDTH = 81, 34

# Packing reuses the Unwrap language; its card titles get the same quiet style.
PACKING_STYLE = UNWRAP_STYLE + """
    QPushButton { background: #4a4a4a; border-color: #4a4a4a; border-top-color: #5c5c5c; border-bottom-color: #1a1a1a; }
    QPushButton:hover { background: #555555; border-color: #555555; border-top-color: #676767; border-bottom-color: #1a1a1a; }
    QPushButton:pressed { background: #3c3c3c; border-color: #3c3c3c; }
    QPushButton:focus { border-color: #73a6eb; }
    QPushButton:disabled { background: #2e2e2e; border-color: #363636; }
    QPushButton[palettePrimary="true"]:enabled { background: #3f6094; border-color: #3f6094; border-top-color: #6488bd; border-bottom-color: #1a1a1a; }
    QPushButton[palettePrimary="true"]:hover { background: #4a6ea6; }
    QPushButton[palettePrimary="true"]:pressed { background: #334e79; }
    QPushButton[palettePrimary="true"]:focus { border-color: #96bbef; }
    QLabel#paletteCardTitle { color: #b4b4b4; font-weight: 600; font-size: 12px; }
"""


def pin_axis_icon(axis):
    # A short segment in the pin color shows the axis direction at a glance.
    pixmap = QtGui.QPixmap(20, 20)
    pixmap.setDevicePixelRatio(2.)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QColor(COLORS[axis]))
    painter.drawRoundedRect(QtCore.QRectF(.5, 4, 9, 2) if axis == 'H' else QtCore.QRectF(4, .5, 2, 9), 1, 1)
    painter.end()
    return QtGui.QIcon(pixmap)


def display_motion_enabled():
    if sys.platform == 'win32':
        import ctypes
        enabled = ctypes.c_int()
        # SPI_GETCLIENTAREAANIMATION is the Windows Accessibility setting.
        if ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0):
            return bool(enabled.value)
    return QtWidgets.QApplication.isEffectEnabled(QtCore.Qt.UI_General)


class DisplayMenuReveal(QtCore.QObject):
    """Unroll a native menu inside its final rectangle without replacing its event loop."""
    def __init__(self, popup):
        super().__init__(popup)
        self.popup = popup
        self.origin = 0
        self.animation = QtCore.QVariantAnimation(self)
        self.animation.setDuration(265)
        self.animation.setEasingCurve(QtCore.QEasingCurve.OutQuart)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.valueChanged.connect(self.reveal)
        self.animation.finished.connect(self.reset)
        popup.installEventFilter(self)

    def play(self, trigger):
        self.reset()
        if not display_motion_enabled() or self.popup.height() < 3:
            return
        center = trigger.mapToGlobal(trigger.rect().center())
        self.origin = self.popup.mapFromGlobal(center).x()
        self.opens_up = self.popup.geometry().bottom() <= center.y()
        self.reveal(0.)
        self.animation.start()

    def reveal(self, progress):
        width, height = self.popup.width(), self.popup.height()
        spread = min(1., progress * 1.55)
        left = round(max(0, self.origin - 10) * (1. - spread))
        right = width - round(max(0, width - self.origin - 10) * (1. - spread))
        visible_height = max(2, round(height * progress))
        top = max(0, height - visible_height) if self.opens_up else 0
        self.popup.setMask(QtGui.QRegion(left, top, max(1, right - left), visible_height))

    def reset(self):
        self.animation.stop()
        self.popup.clearMask()

    def eventFilter(self, watched, event):
        if watched is self.popup and event.type() == QtCore.QEvent.Hide:
            self.reset()
        return False


class CheckerPatternComboBox(QtWidgets.QComboBox):
    """Keep the native combo box keyboard and pointer behavior."""
    def paintEvent(self, event):
        super().paintEvent(event)
        option = QtWidgets.QStyleOptionComboBox()
        self.initStyleOption(option)
        rect = self.style().subControlRect(
            QtWidgets.QStyle.CC_ComboBox, option,
            QtWidgets.QStyle.SC_ComboBoxArrow, self)
        painter = QtGui.QPainter(self)
        draw_display_chevron(painter, QtCore.QPointF(rect.center()), self.isEnabled())
        painter.end()


class DisplayComboBox(CheckerPatternComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._display_popup = None
        self._display_reveal = None
        self.display_feedback = DisplayButtonFeedback(self)

    def showPopup(self):
        super().showPopup()
        popup = self.view().window()
        if popup is self.window() or not popup.isVisible():
            return
        if self._display_popup is not popup:
            self._display_popup = popup
            palette = popup.palette()
            palette.setColor(QtGui.QPalette.Window, QtGui.QColor('#242424'))
            popup.setPalette(palette)
            popup.setAutoFillBackground(True)
            self._display_reveal = DisplayMenuReveal(popup)
        self._display_reveal.play(self)
        self.display_feedback.release()


def draw_display_chevron(painter, center, enabled=True):
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    pen = QtGui.QPen(QtGui.QColor('#cbd2da' if enabled else '#888888'), 1.4)
    pen.setCapStyle(QtCore.Qt.RoundCap)
    pen.setJoinStyle(QtCore.Qt.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline(QtGui.QPolygonF([
        center + QtCore.QPointF(-3, -1.5),
        center + QtCore.QPointF(0, 1.5),
        center + QtCore.QPointF(3, -1.5)]))


class DisplayButtonFeedback(QtWidgets.QGraphicsEffect):
    """Compress the painted control while leaving its Qt hit target in place."""
    def __init__(self, button):
        super().__init__(button)
        self.button = button
        self.scale = self.target = 1.
        self.releasing = False
        self.animation = QtCore.QVariantAnimation(self)
        self.animation.valueChanged.connect(self.set_scale)
        self.animation.finished.connect(self.finish)
        self.setEnabled(False)
        button.setGraphicsEffect(self)
        button.display_feedback = self
        if isinstance(button, QtWidgets.QAbstractButton):
            button.pressed.connect(self.press)
            button.released.connect(self.release)
        button.installEventFilter(self)

    def animate(self, target, duration, easing):
        self.animation.stop()
        self.animation.setDuration(duration)
        self.animation.setEasingCurve(easing)
        self.animation.setStartValue(self.scale)
        self.animation.setEndValue(target)
        self.animation.start()

    def set_scale(self, scale):
        self.scale = scale
        self.update()

    def press(self):
        if display_motion_enabled():
            self.releasing = False
            self.setEnabled(True)
            # Cap the shrink near 4 px so wide buttons press in instead of collapsing.
            self.target = 1. - min(.075, 4. / max(1, self.button.width()))
            self.animate(self.target, 105, QtCore.QEasingCurve.OutQuint)

    def tapping(self):
        # True until the press has travelled two thirds of the way to its target.
        return self.isEnabled() and self.scale > self.target + (1. - self.target) / 3.

    def release(self):
        if not self.isEnabled() or self.releasing:
            return
        self.releasing = True
        if self.animation.state() != QtCore.QAbstractAnimation.Running:
            self.finish()

    def finish(self):
        if self.scale == 1.:
            self.setEnabled(False)
        elif self.releasing:
            self.animate(1., 180, QtCore.QEasingCurve.OutQuint)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QtCore.QEvent.Hide or (kind == QtCore.QEvent.EnabledChange and not watched.isEnabled()):
            self.animation.stop()
            self.set_scale(1.)
            self.setEnabled(False)
        elif isinstance(watched, QtWidgets.QComboBox):
            if kind == QtCore.QEvent.MouseButtonPress and event.button() == QtCore.Qt.LeftButton:
                self.press()
            elif kind in (QtCore.QEvent.MouseButtonRelease, QtCore.QEvent.FocusOut):
                self.release()
        return False

    def draw(self, painter):
        # QWidget sources can paint straight into the backing store, bypassing
        # the painter transform used by drawSource. Scale the rendered pixels.
        pixmap = self.sourcePixmap()
        if pixmap.isNull():
            return
        bounds = self.sourceBoundingRect()
        target = QtCore.QRectF(0, 0, bounds.width() * self.scale, bounds.height() * self.scale)
        target.moveCenter(bounds.center() + QtCore.QPointF(0., 12. * (1. - self.scale)))
        painter.save()
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        painter.drawPixmap(target, pixmap, QtCore.QRectF(pixmap.rect()))
        painter.restore()


class DisplayCardBody(QtWidgets.QWidget):
    def __init__(self, card):
        super().__init__(card)
        self.card = card
        self.active_state = None
        self.opacity = QtWidgets.QGraphicsOpacityEffect(self)
        self.opacity.setEnabled(False)
        self.opacity.setOpacity(1.)
        self.setGraphicsEffect(self.opacity)
        self.animation = QtCore.QPropertyAnimation(self.opacity, b'opacity', self)
        self.animation.setDuration(235)
        self.animation.setEasingCurve(QtCore.QEasingCurve.OutCubic)
        self.animation.finished.connect(self.finish)

    def set_active(self, active):
        if self.active_state == active:
            return
        self.active_state = active
        self.setEnabled(active)
        self.card.setProperty('displayOff', not active)
        self.card.style().unpolish(self.card)
        self.card.style().polish(self.card)
        self.card.update()
        target = 1. if active else .37
        self.animation.stop()
        self.opacity.setEnabled(True)
        if self.isVisible() and display_motion_enabled():
            self.animation.setStartValue(self.opacity.opacity())
            self.animation.setEndValue(target)
            self.animation.start()
        else:
            self.opacity.setOpacity(target)
            self.finish()

    def finish(self):
        self.opacity.setEnabled(self.opacity.opacity() < 1.)


def configure_height_animation(animation, start, end, duration):
    # Changing a stopped QVariantAnimation also changes its value. Only
    # running frames should reach the layout.
    blocked = animation.blockSignals(True)
    try:
        animation.setDuration(duration)
        animation.setStartValue(start)
        animation.setEndValue(end)
    finally:
        animation.blockSignals(blocked)


class TexelResultReveal(QtWidgets.QFrame):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setObjectName('texelDensityResults')
        self.body = QtWidgets.QVBoxLayout(self)
        self.body.setContentsMargins(4, 4, 4, 4)
        self.body.setSpacing(3)
        self.animation = QtCore.QVariantAnimation(self)
        self.animation.setEasingCurve(QtCore.QEasingCurve.OutQuart)
        self.animation.valueChanged.connect(self.apply_height)
        self.animation.finished.connect(self.finish)
        self.snapshot = None
        self.hide()

    def apply_height(self, height):
        self.setFixedHeight(height)
        self.resize_popup()

    def resize_popup(self):
        if self.parentWidget() is not None and self.parentWidget().isVisible():
            self.window.reflow_palette(self)

    def finish(self):
        if self.snapshot is not None:
            self.snapshot.hide()
            self.snapshot.deleteLater()
            self.snapshot = None
        self.setVisible(self.body.count() > 0)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.resize_popup()

    def sync_rows(self):
        # Analysis refreshes the same rows during UV edits. Only animate an
        # empty-to-populated transition so the results stay stable while editing.
        for index in range(self.body.count()):
            row = self.body.itemAt(index).widget()
            for button in row.findChildren(QtWidgets.QPushButton):
                if not hasattr(button, 'display_feedback'):
                    DisplayButtonFeedback(button)
        parent = self.parentWidget()
        if self.body.count() and self.isHidden() and display_motion_enabled() and parent and parent.isVisible():
            configure_height_animation(self.animation, 0, self.sizeHint().height(), 310)
            self.setFixedHeight(0)
            self.show()
            self.resize_popup()
            self.animation.start()
        elif self.snapshot is None and self.animation.state() != QtCore.QAbstractAnimation.Running:
            self.finish()

    def clear(self, clear_results):
        if not self.isVisible() or not self.body.count() or not display_motion_enabled():
            clear_results()
            return
        self.animation.stop()
        height = self.height()
        if self.snapshot is not None:
            self.snapshot.hide()
            self.snapshot.deleteLater()
        image = self.grab()
        self.snapshot = QtWidgets.QLabel(self)
        self.snapshot.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.snapshot.setPixmap(image)
        self.snapshot.setGeometry(self.rect())
        self.snapshot.show()
        self.snapshot.raise_()
        self.setFixedHeight(height)
        clear_results()
        configure_height_animation(self.animation, height, 0, 180)
        self.animation.start()


def texel_color_icon():
    pixels = QtGui.QPixmap(30, 30)
    pixels.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixels)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    gradient = QtGui.QConicalGradient(QtCore.QPointF(15, 15), 45)
    for index, color in enumerate(('#ef6e8d', '#a87cf5', '#64a7ed', '#6bd7a3', '#efcf68', '#fa8966', '#ef6e8d')):
        gradient.setColorAt(index / 6, QtGui.QColor(color))
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(QtCore.QRectF(1, 1, 28, 28), 7, 7)
    painter.end()
    pixels.setDevicePixelRatio(2.)
    icon = QtGui.QIcon(pixels)
    gray = QtGui.QPixmap(30, 30)
    gray.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(gray)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QColor('#b0b0b0'))
    painter.drawRoundedRect(QtCore.QRectF(1, 1, 28, 28), 7, 7)
    painter.end()
    gray.setDevicePixelRatio(2.)
    icon.addPixmap(gray, QtGui.QIcon.Disabled)
    return icon


class DisplaySwitch(QtWidgets.QCheckBox):
    def __init__(self, text, *, chip=False, compact=False):
        super().__init__(text)
        self.chip = chip
        self.compact = compact
        self.position = 0.
        self.setMinimumHeight(25 if chip else 20)
        if chip:
            self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.animation = QtCore.QVariantAnimation(self)
        self.animation.setDuration(145)
        self.animation.setEasingCurve(QtCore.QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self.set_position)
        self.toggled.connect(self.move_thumb)

    def hitButton(self, point):
        return self.rect().contains(point)

    def set_position(self, value):
        self.position = value
        self.update()

    def nextCheckState(self):
        previous = self.thumb_position()
        super().nextCheckState()
        if display_motion_enabled() and self.isVisible() and previous != self.position:
            self.animation.setStartValue(previous)
            self.animation.setEndValue(float(self.isChecked()))
            self.animation.start()

    def thumb_position(self):
        if self.animation.state() == QtCore.QAbstractAnimation.Running:
            return self.position
        return float(self.isChecked())

    def move_thumb(self, checked):
        self.animation.stop()
        self.set_position(float(checked))

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        bounds = QtCore.QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        title_switch = bool(self.property('paletteTitleSwitch'))
        # Packing switches sit flat in their card; only hover shows the hit area.
        flat_chip = title_switch or bool(self.property('packingSwitch'))
        if self.chip and (self.underMouse() or not flat_chip):
            painter.setPen(QtGui.QColor('#424242' if self.underMouse() else '#242424'))
            painter.setBrush(QtGui.QColor('#333333' if self.underMouse() else '#242424'))
            painter.drawRoundedRect(bounds, 10, 10)
        width = 23 if self.chip else 25 if self.compact else 28
        track_x = self.width() - width - 4 if self.chip else 1
        track = QtCore.QRectF(track_x, (self.height() - 15) / 2, width, 15)
        position = self.thumb_position()
        off, on = QtGui.QColor('#4e4e4e'), QtGui.QColor('#4b91ed')
        track_color = QtGui.QColor.fromRgbF(
            *[a + (b - a) * position for a, b in zip(off.getRgbF()[:3], on.getRgbF()[:3])])
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(track_color if self.isEnabled() else off)
        painter.drawRoundedRect(track, 7.5, 7.5)
        thumb_radius = 5.5 if self.isDown() else 6
        thumb_x = track.left() + 7.5 + (width - 15) * position
        painter.setBrush(QtGui.QColor('#ffffff' if self.isEnabled() else '#9e9e9e'))
        painter.drawEllipse(QtCore.QPointF(thumb_x, track.center().y()), thumb_radius, thumb_radius)
        text_left = 4 if self.chip else width + (6 if self.compact else 9)
        text_right = track_x - 2 if self.chip else self.width()
        text_rect = QtCore.QRectF(text_left, 0, max(0, text_right - text_left), self.height())
        font = painter.font()
        if title_switch:
            font.setPixelSize(12)
            font.setWeight(QtGui.QFont.DemiBold)
        elif not self.chip and not self.compact:
            font.setBold(True)
        elif self.chip or self.compact:
            text_width = QtGui.QFontMetrics(font).horizontalAdvance(self.text())
            if text_width > text_rect.width():
                pixels = QtGui.QFontInfo(font).pixelSize()
                font.setPixelSize(max(9, int(pixels * text_rect.width() / text_width)))
        painter.setFont(font)
        text_color = '#b4b4b4' if title_switch else '#eeeeee'
        painter.setPen(QtGui.QColor(text_color if self.isEnabled() and (self.chip or self.isChecked()) else '#a2a2a2'))
        text = painter.fontMetrics().elidedText(self.text(), QtCore.Qt.ElideRight, int(text_rect.width()))
        painter.drawText(text_rect, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, text)
        if self.hasFocus():
            painter.setPen(QtGui.QColor('#83b5fb'))
            painter.setBrush(QtCore.Qt.NoBrush)
            focus = bounds if self.chip else track.adjusted(-1, -1, 1, 1)
            painter.drawRoundedRect(focus, 8, 8)
        painter.end()


class DistortionScale(QtWidgets.QWidget):
    """Two mirrored handles edit one intensity; closer to the edges means stronger."""
    valueChanged=QtCore.Signal(float)
    sliderReleased=QtCore.Signal()
    MINIMUM=.1;MAXIMUM=4.;DEFAULT=2.
    ACCESSIBLE_NAME='Distortion intensity'
    LABELS=('Stretch','Compress')
    GRADIENT=((0,'#dc5c56'),(.5,'#858086'),(1,'#5888ee'))
    HANDLE_COLORS=('#c06a69','#7486c4')
    def __init__(self,parent=None):
        super().__init__(parent)
        self._value=self.DEFAULT;self._drag_side=None;self._keyboard_side=-1
        self._keyboard_focus = False
        self.setFixedHeight(34);self.setMinimumWidth(120)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding,QtWidgets.QSizePolicy.Fixed)
        self.setFocusPolicy(QtCore.Qt.StrongFocus);self.setMouseTracking(True)
        self.setAccessibleName(self.ACCESSIBLE_NAME)
        self.setValue(self.DEFAULT)
    def value(self):return self._value
    def setValue(self,value):
        value=round(max(self.MINIMUM,min(self.MAXIMUM,float(value))),2)
        changed=value!=self._value;self._value=value
        self.setToolTip(self.tooltip_text(value))
        self.setAccessibleDescription('{} {:g}x; mirrored handles'.format(self.ACCESSIBLE_NAME,value))
        self.update()
        if changed:self.valueChanged.emit(value)
    def tooltip_text(self,value):
        return ('Intensity: {:g}×. Drag either marker; the other mirrors it. Toward the ends is stronger. Arrow keys fine-tune.'.format(value))
    def step_value(self,direction):return self._value+direction*.05
    def bar_rect(self):return QtCore.QRectF(1,22,max(1,self.width()-2),7)
    def handle_positions(self):
        bar=self.bar_rect()
        fraction=math.log(self._value/self.MINIMUM)/math.log(self.MAXIMUM/self.MINIMUM)
        distance=bar.width()*.48*fraction
        return (QtCore.QPointF(bar.center().x()-distance,25.),
                QtCore.QPointF(bar.center().x()+distance,25.))
    def _value_at(self,x,side):
        bar=self.bar_rect()
        fraction=max(0.,min(1.,side*(x-bar.center().x())/(bar.width()*.48)))
        return self.MINIMUM*(self.MAXIMUM/self.MINIMUM)**fraction
    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        bar = self.bar_rect()
        gradient = QtGui.QLinearGradient(bar.topLeft(), bar.topRight())
        for position, color in self.GRADIENT:
            gradient.setColorAt(position, QtGui.QColor(color if self.isEnabled() else '#858585'))
        painter.setPen(QtGui.QColor('#484848'))
        painter.setBrush(gradient)
        painter.drawRoundedRect(bar, 3.5, 3.5)
        painter.setPen(QtGui.QPen(QtGui.QColor('#ededed'), 1.3))
        painter.drawLine(bar.center() - QtCore.QPointF(0, 6), bar.center() + QtCore.QPointF(0, 6))
        painter.setPen(QtGui.QColor('#b6b6b6'))
        labels = QtCore.QRectF(0, 0, self.width(), 16)
        painter.drawText(labels, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, self.LABELS[0])
        painter.drawText(labels, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignRight, self.LABELS[1])
        for index, point in enumerate(self.handle_positions()):
            point.setY(bar.center().y())
            engaged = self._drag_side == (-1 if index == 0 else 1)
            radius = 7.5 if engaged else 6.5
            painter.setPen(QtGui.QPen(QtGui.QColor('#f4f4f4'), 1.5))
            painter.setBrush(QtGui.QColor(self.HANDLE_COLORS[index] if self.isEnabled() else '#898989'))
            painter.drawEllipse(point, radius, radius)
        if self.hasFocus() and self._keyboard_focus:
            handle = self.handle_positions()[0 if self._keyboard_side < 0 else 1]
            handle.setY(bar.center().y())
            painter.setPen(QtGui.QPen(QtGui.QColor('#b6b6b6'), 1))
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawEllipse(handle, 8.5, 8.5)
        painter.end()

    def focusInEvent(self, event):
        self._keyboard_focus = event.reason() in (
            QtCore.Qt.TabFocusReason, QtCore.Qt.BacktabFocusReason, QtCore.Qt.ShortcutFocusReason)
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.update()

    def mousePressEvent(self,event):
        if event.button()!=QtCore.Qt.LeftButton:return super().mousePressEvent(event)
        self._keyboard_focus = False
        self.setFocus(QtCore.Qt.MouseFocusReason)
        self._drag_side=-1 if event.position().x()<self.bar_rect().center().x() else 1
        self._keyboard_side=self._drag_side
        self.setValue(self._value_at(event.position().x(),self._drag_side));event.accept()
    def mouseMoveEvent(self,event):
        if self._drag_side is not None:
            self.setValue(self._value_at(event.position().x(),self._drag_side));event.accept()
        else:self.setCursor(QtCore.Qt.SizeHorCursor)
    def mouseReleaseEvent(self,event):
        if event.button()==QtCore.Qt.LeftButton and self._drag_side is not None:
            self.setValue(self._value_at(event.position().x(),self._drag_side));self._drag_side=None
            self.sliderReleased.emit();event.accept()
        else:super().mouseReleaseEvent(event)
    def keyPressEvent(self,event):
        if event.key() in (QtCore.Qt.Key_Left,QtCore.Qt.Key_Right,QtCore.Qt.Key_Up,QtCore.Qt.Key_Down):
            self._keyboard_focus = True
            step=(1 if event.key() in (QtCore.Qt.Key_Right,QtCore.Qt.Key_Up) else -1)
            if event.key() in (QtCore.Qt.Key_Left,QtCore.Qt.Key_Right):step*=self._keyboard_side
            self.setValue(self.step_value(step));event.accept()
        elif event.key() in (QtCore.Qt.Key_Home,QtCore.Qt.Key_End):
            self._keyboard_focus = True
            self.setValue(self.MINIMUM if event.key()==QtCore.Qt.Key_Home else self.MAXIMUM);event.accept()
        else:super().keyPressEvent(event)


class TexelDensityScale(DistortionScale):
    """The same mirrored control, with logarithmic density-color sensitivity."""
    MAXIMUM=100.;DEFAULT=1.
    ACCESSIBLE_NAME='Texel density contrast'
    LABELS=('Low density','High density')
    GRADIENT=((0,'#1f61ff'),(.25,'#20d9c7'),(.5,'#74dc4b'),(.75,'#f5dd40'),(1,'#ff2119'))
    HANDLE_COLORS=('#39da90','#e5dc3e')
    _reference_density=None
    def tooltip_text(self,value):
        low_high=self._reference_density
        reference=('Blue: {:.1f}, green: {:.1f}, red: {:.1f} px/unit at the start of analysis. '.format(
                       low_high[0],math.sqrt(low_high[0]*low_high[1]),low_high[1])
                   if low_high is not None else 'Blue: lowest density, green: middle, red: highest. ')
        return ('Contrast: {:g}×. Drag either marker; the other mirrors it. Farther from the center pushes densities away from green. Arrow keys fine-tune. {}Only colors change; density values and UVs are preserved.'.format(value,reference))
    def setReferenceDensity(self,value):
        self._reference_density=value;self.setToolTip(self.tooltip_text(self._value))
    def handle_positions(self):
        bar=self.bar_rect();distance=bar.width()*(.1+.12*(math.log10(self._value)+1.))
        return (QtCore.QPointF(bar.center().x()-distance,25.),QtCore.QPointF(bar.center().x()+distance,25.))
    def _value_at(self,x,side):
        bar=self.bar_rect();distance=max(.1,min(.46,side*(x-bar.center().x())/bar.width()))
        return 10.**((distance-.1)/.12-1.)
    def step_value(self,direction):return self._value*10.**(direction*.025)


class MapSizeSpinBox(QtWidgets.QSpinBox):
    """Power-of-two texture sizes, with short K labels and editable pixel values."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setRange(256,8192)
    def nearest(self,value):
        value=max(self.minimum(),min(self.maximum(),int(value)))
        lower=1 << (value.bit_length()-1)
        return lower if value-lower<lower*2-value else min(self.maximum(),lower*2)
    def setValue(self,value):super().setValue(self.nearest(value))
    def textFromValue(self,value):return str(value//1024)+'K' if value>=1024 and value%1024==0 else str(value)
    def valueFromText(self,text):
        text=text.strip().upper()
        try:return self.nearest(float(text[:-1])*1024 if text.endswith('K') else float(text))
        except ValueError:return self.value()
    def validate(self,text,position):
        import re
        valid=bool(re.fullmatch(r'\d+(?:\.\d+)?[kK]?',text.strip()))
        return (QtGui.QValidator.Acceptable if valid else QtGui.QValidator.Intermediate,text,position)
    def stepBy(self,steps):self.setValue(self.value()*2.**steps)


class MapSizeMenuButton(QtWidgets.QToolButton):
    def __init__(self, spin):
        super().__init__(spin)
        self.setObjectName('displayMapSizeMenu')
        self.setAccessibleName('Choose Map Size')
        self.setToolTip('Choose a power-of-two map size')
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setFixedWidth(18)
        self.menu_widget = QtWidgets.QMenu(self)
        self.menu_widget.setStyleSheet(DISPLAY_MENU_STYLE)
        self.menu_widget.aboutToShow.connect(self.sync)
        self.setMenu(self.menu_widget)
        self.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        for power in range(spin.minimum().bit_length() - 1, spin.maximum().bit_length()):
            value = 1 << power
            action = self.menu_widget.addAction(spin.textFromValue(value))
            action.setCheckable(True)
            action.setData(value)
        self.menu_widget.triggered.connect(lambda action: spin.setValue(action.data()))
        self.menu_widget.installEventFilter(self)
        self.reveal = DisplayMenuReveal(self.menu_widget)

    def sync(self):
        spin = self.parentWidget()
        self.menu_widget.setMinimumWidth(spin.width())
        value = spin.value()
        for action in self.menu_widget.actions():
            action.setChecked(action.data() == value)

    def eventFilter(self, watched, event):
        if watched is self.menu_widget and event.type() == QtCore.QEvent.Show:
            self.reveal.play(self)
            if hasattr(self, 'display_feedback'):
                self.display_feedback.release()
        return super().eventFilter(watched, event)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QtGui.QPainter(self)
        draw_display_chevron(painter, QtCore.QPointF(self.rect().center()), self.isEnabled())
        painter.end()



class DisplayMapSizeSpinBox(MapSizeSpinBox):
    def __init__(self):
        super().__init__()
        self.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
        self.setAccessibleName('Map Size')
        self.lineEdit().setTextMargins(0, 0, 16, 0)
        self.size_menu = MapSizeMenuButton(self)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.size_menu.setGeometry(self.width() - 20, 2, 18, self.height() - 4)


class CompactDensitySpinBox(QtWidgets.QDoubleSpinBox):
    def textFromValue(self,value):
        text=self.locale().toString(value,'f',self.decimals())
        return text.rstrip('0').rstrip(self.locale().decimalPoint()) if self.decimals() else text


class VisibleCheckBox(QtWidgets.QCheckBox):
    """Draw a clear checkbox indicator that remains legible in Maya themes."""
    def paintEvent(self, event):
        super().paintEvent(event)
        option = QtWidgets.QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(
            QtWidgets.QStyle.SE_CheckBoxIndicator, option, self)
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        checked = self.isChecked()
        enabled = self.isEnabled()
        fill = ('#4f8dce' if checked else '#202020') if enabled else '#3d3d3d'
        border = ('#e3f1ff' if checked else
                  ('#b8b8b8' if not self.underMouse() else '#eeeeee'))
        painter.setPen(QtGui.QPen(QtGui.QColor(border), 1.5))
        painter.setBrush(QtGui.QColor(fill))
        painter.drawRoundedRect(QtCore.QRectF(rect).adjusted(.75, .75, -.75, -.75), 3., 3.)
        if checked:
            pen = QtGui.QPen(QtGui.QColor('#ffffff'), 2.1)
            pen.setCapStyle(QtCore.Qt.RoundCap)
            pen.setJoinStyle(QtCore.Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(QtCore.Qt.NoBrush)
            path = QtGui.QPainterPath()
            path.moveTo(rect.left()+4., rect.center().y())
            path.lineTo(rect.left()+7.5, rect.bottom()-4.)
            path.lineTo(rect.right()-3.5, rect.top()+4.)
            painter.drawPath(path)
        painter.end()


class SectionHeader(QtWidgets.QToolButton):
    """Clickable section title that also drags pinned cards."""
    def __init__(self, section):
        super().__init__()
        self.section = section
        self.drag_start = None
        self.dragging = False

    @staticmethod
    def _global_pos(event):
        return (event.globalPosition().toPoint()
                if hasattr(event, 'globalPosition') else event.globalPos())

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and self.section.pin.isChecked():
            self.drag_start = event.pos()
            self.dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (self.drag_start is not None and
                event.buttons() & QtCore.Qt.LeftButton and
                self.section.pin.isChecked()):
            distance = (event.pos()-self.drag_start).manhattanLength()
            if self.dragging or distance >= QtWidgets.QApplication.startDragDistance():
                self.dragging = True
                self.setCursor(QtCore.Qt.ClosedHandCursor)
                owner = getattr(self.section, 'owner_window', None)
                if hasattr(owner, 'move_pinned_section'):
                    owner.move_pinned_section(self.section, self._global_pos(event))
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.dragging:
            owner = getattr(self.section, 'owner_window', None)
            if hasattr(owner, 'finish_section_drag'):
                owner.finish_section_drag()
            self.dragging = False
            self.drag_start = None
            self.setDown(False)
            self.setCursor(QtCore.Qt.OpenHandCursor)
            event.accept()
            return
        self.drag_start = None
        super().mouseReleaseEvent(event)


class Preview(QtWidgets.QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QtWidgets.QGraphicsScene(self))
        self.setMinimumHeight(200)
        self.setBackgroundBrush(QtGui.QColor('#20252b'))
        self.setRenderHint(QtGui.QPainter.Antialiasing)
        self.setDragMode(QtWidgets.QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QtWidgets.QGraphicsView.AnchorUnderMouse)
        self.setToolTip('H: orange | V: cyan | shared angle: white\nWheel: zoom. Drag: pan. Refresh: frame all.')
        self._key = None
        self._snapshot = None
        self.changes = ChangeTracker()
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(600)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        QtWidgets.QApplication.instance().aboutToQuit.connect(self.stop)

    def stop(self):
        self.timer.stop()
        self.changes.stop()
        try:
            QtWidgets.QApplication.instance().aboutToQuit.disconnect(self.stop)
        except (RuntimeError, TypeError):
            pass

    def wheelEvent(self, event):
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        scale = self.transform().m11() * factor
        if 0.01 < scale < 10000:
            self.scale(factor, factor)
        event.accept()

    def pen(self, color, width=1):
        pen = QtGui.QPen(QtGui.QColor(color))
        pen.setWidthF(width)
        pen.setCosmetic(True)
        return pen

    def refresh(self, frame=False):
        import uv_straight as uv
        if not self.isVisible() and not frame:
            return
        if not frame and not self.changes.dirty:
            return
        try:
            _, meshes = uv._selection()
            snapshots = [(m, uv._marks(m)) for m in meshes]
            self.changes.watch(meshes)
            key = tuple((m.name, m.uv_set) for m in meshes)
            fingerprint = repr([(m.name, m.points, groups) for m, groups in snapshots])
            if fingerprint == self._snapshot and not frame:
                return
            self._snapshot = fingerprint
            self.scene().clear()
            for mesh, groups in snapshots:
                path = QtGui.QPainterPath()
                edges = set().union(*mesh.edge_uvs.values()) if mesh.edge_uvs else set()
                for a, b in edges:
                    x, y = mesh.points[a]
                    path.moveTo(x * 100, -y * 100)
                    x, y = mesh.points[b]
                    path.lineTo(x * 100, -y * 100)
                self.scene().addPath(path, self.pen('#6d7885'))
                membership = {}
                for group in groups:
                    ids = group['ids']
                    color = COLORS[group['axis']]
                    group_path = QtGui.QPainterPath()
                    for a, b in uv._marked_pairs(mesh, group):
                        x, y = mesh.points[a]
                        group_path.moveTo(x * 100, -y * 100)
                        x, y = mesh.points[b]
                        group_path.lineTo(x * 100, -y * 100)
                    self.scene().addPath(group_path, self.pen(color, 3))
                    for i in ids:
                        membership.setdefault(i, set()).add(group['axis'])
                for i, axes in membership.items():
                    x, y = mesh.points[i]
                    color = '#ffffff' if len(axes) > 1 else COLORS[next(iter(axes))]
                    dot = self.scene().addEllipse(-3, -3, 6, 6, self.pen(color), QtGui.QBrush(QtGui.QColor(color)))
                    dot.setFlag(QtWidgets.QGraphicsItem.ItemIgnoresTransformations)
                    dot.setPos(x * 100, -y * 100)
            bounds = self.scene().itemsBoundingRect().adjusted(-12, -12, 12, 12)
            self.scene().setSceneRect(bounds)
            if frame or key != self._key:
                self.fitInView(bounds, QtCore.Qt.KeepAspectRatio)
            self._key = key
        except (ValueError, RuntimeError) as error:
            self.changes.watch([])
            self.scene().clear()
            item = self.scene().addText(str(error))
            item.setDefaultTextColor(QtGui.QColor('#b9c5d2'))
            item.setTextWidth(320)
            self.resetTransform()
            self.scene().setSceneRect(item.boundingRect())
            self._snapshot = None
            self._key = None


def category_icon(key):
    """Small vector-drawn icons, independent of Maya icon search paths."""
    if key in ('packing', 'updates'):
        from uv_straight_icons import icon
        return icon('pack' if key == 'packing' else 'updates')
    pixmap = QtGui.QPixmap(48, 48)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.scale(2., 2.)
    colors = dict(unwrap='#e4ad60', pins='#41c8ee', align='#91b6ef',
                  checker='#b8b8b8', materials='#8cd1c1', display='#cf91df', texel='#37d6a3',
                  checks='#efbd55', done='#65cf89', settings='#b9b9b9',
                  overlaps='#dba775')
    painter.setPen(QtGui.QPen(QtGui.QColor(colors[key]), 1.6))
    if key == 'unwrap':
        painter.drawRect(3, 4, 7, 7)
        painter.drawRect(13, 4, 7, 7)
        painter.drawRect(3, 14, 17, 6)
    elif key == 'pins':
        painter.setPen(QtGui.QPen(QtGui.QColor(COLORS['H']), 1.6))
        painter.drawLine(4, 4, 20, 4)
        painter.drawLine(4, 20, 20, 20)
        painter.setPen(QtGui.QPen(QtGui.QColor(COLORS['V']), 1.6))
        painter.drawLine(4, 4, 4, 20)
        painter.drawLine(20, 4, 20, 20)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor('#ffffff'))
        for x, y in ((4, 4), (20, 4), (4, 20), (20, 20)):
            painter.drawEllipse(QtCore.QPointF(x, y), 1.5, 1.5)
    elif key == 'align':
        polygon = QtGui.QPolygonF([
            QtCore.QPointF(4, 17), QtCore.QPointF(8, 4),
            QtCore.QPointF(21, 8), QtCore.QPointF(16, 21)])
        painter.setBrush(QtGui.QColor(145, 182, 239, 34))
        painter.drawPolygon(polygon)
        painter.drawLine(QtCore.QPointF(4, 17), QtCore.QPointF(21, 8))
        painter.setBrush(QtGui.QColor(colors[key]))
        for point in polygon:
            painter.drawEllipse(point, 1.35, 1.35)
    elif key == 'checker':
        painter.drawRect(3, 3, 18, 18)
        for x in range(3):
            for y in range(3):
                if (x+y)%2 == 0:
                    painter.fillRect(3+x*6, 3+y*6, 6, 6, QtGui.QColor(colors[key]))
    elif key == 'materials':
        center = QtCore.QPointF(12, 12)
        gradient = QtGui.QRadialGradient(center, 10, QtCore.QPointF(8, 7))
        gradient.setColorAt(0, QtGui.QColor('#e3fff4'))
        gradient.setColorAt(.45, QtGui.QColor('#8cd1c1'))
        gradient.setColorAt(1, QtGui.QColor('#366e69'))
        painter.setBrush(gradient)
        painter.drawEllipse(QtCore.QRectF(3, 3, 18, 18))
        painter.setPen(QtGui.QPen(QtGui.QColor('#daf8f0'), 1.2))
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawArc(QtCore.QRectF(5.5, 5.5, 13, 13), 75 * 16, 70 * 16)
    elif key == 'display':
        painter.setBrush(QtGui.QColor('#252a30'))
        painter.drawRoundedRect(QtCore.QRectF(3, 6, 18, 13), 2, 2)
        painter.save()
        screen = QtCore.QRectF(5, 8, 14, 9)
        painter.setClipRect(screen)
        bars = ('#f04b4b', '#f2d34f', '#54cf6a',
                '#45d4d8', '#568bea', '#c16add')
        width = screen.width()/len(bars)
        painter.setPen(QtCore.Qt.NoPen)
        for index, color in enumerate(bars):
            painter.fillRect(QtCore.QRectF(screen.left()+index*width,
                                          screen.top(), width+.2,
                                          screen.height()), QtGui.QColor(color))
        painter.restore()
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.setPen(QtGui.QPen(QtGui.QColor(colors[key]), 1.5))
        painter.drawRoundedRect(QtCore.QRectF(3, 6, 18, 13), 2, 2)
        painter.drawLine(QtCore.QPointF(9, 6), QtCore.QPointF(6, 2.5))
        painter.drawLine(QtCore.QPointF(15, 6), QtCore.QPointF(18, 2.5))
        painter.drawLine(QtCore.QPointF(7, 21), QtCore.QPointF(9, 19))
        painter.drawLine(QtCore.QPointF(17, 21), QtCore.QPointF(15, 19))
    elif key == 'texel':
        gradient = QtGui.QLinearGradient(3, 0, 21, 0)
        for position, color in ((0., '#123cff'), (.25, '#00dfff'),
                                (.5, '#35ed42'), (.75, '#ffe100'), (1., '#ff3b0a')):
            gradient.setColorAt(position, QtGui.QColor(color))
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(gradient)
        painter.drawRoundedRect(QtCore.QRectF(3, 5, 18, 14), 3, 3)
        painter.setPen(QtGui.QColor('#101010'))
        font = QtGui.QFont('Arial')
        font.setPixelSize(11)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(QtCore.QRectF(3, 5, 18, 14), QtCore.Qt.AlignCenter, 'TD')
    elif key == 'overlaps':
        painter.setPen(QtGui.QPen(QtGui.QColor('#ef6464'), 1.6))
        painter.drawRect(3, 4, 10, 10)
        painter.setPen(QtGui.QPen(QtGui.QColor('#549aee'), 1.6))
        painter.drawRect(10, 11, 10, 10)
    elif key == 'checks':
        painter.setBrush(QtGui.QColor(239, 189, 85, 35))
        warning = QtGui.QPolygonF([
            QtCore.QPointF(12, 2.5), QtCore.QPointF(22, 20.5),
            QtCore.QPointF(2, 20.5)])
        painter.drawPolygon(warning)
        painter.setBrush(QtGui.QColor(colors[key]))
        painter.setPen(QtCore.Qt.NoPen)
        painter.drawRoundedRect(QtCore.QRectF(11, 7, 2, 7), 1, 1)
        painter.drawEllipse(QtCore.QPointF(12, 17.5), 1.2, 1.2)
    elif key == 'settings':
        # Bright flames frame an ivory keycap; draw a dark K for contrast.
        flame = QtGui.QPainterPath()
        flame.moveTo(4, 20)
        flame.cubicTo(1, 16, 1.3, 9, 4.6, 3.2)
        flame.cubicTo(4.8, 6.8, 7.1, 8.1, 8.7, 5.7)
        flame.cubicTo(9.4, 3.5, 12.5, 3, 13.6, .3)
        flame.cubicTo(13.2, 4.5, 17.6, 6.5, 17.2, 9.5)
        flame.cubicTo(18.8, 9, 20.8, 8.2, 20.6, 6.3)
        flame.cubicTo(23.5, 11.3, 24, 17, 20, 21)
        flame.cubicTo(16, 24, 7, 24, 4, 20)
        flame.closeSubpath()
        gradient = QtGui.QLinearGradient(0, 1, 0, 24)
        gradient.setColorAt(0, QtGui.QColor('#fff3a6'))
        gradient.setColorAt(.45, QtGui.QColor('#ffbb38'))
        gradient.setColorAt(1, QtGui.QColor('#ff7435'))
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QBrush(gradient))
        painter.drawPath(flame)
        heat = QtGui.QPainterPath()
        heat.moveTo(6, 18)
        heat.cubicTo(5, 12, 8.2, 9, 8.6, 5.3)
        heat.cubicTo(8.9, 8, 12, 9, 14.2, 4.6)
        heat.cubicTo(13.1, 10, 18, 13, 18, 19)
        heat.closeSubpath()
        painter.setBrush(QtGui.QColor('#ffe6a1'))
        painter.drawPath(heat)
        # Angled keycap with a deep front skirt and shaded right side.
        skirt = QtGui.QPainterPath()
        skirt.moveTo(6.5, 7)
        skirt.lineTo(19, 8)
        skirt.lineTo(21, 17)
        skirt.lineTo(19.5, 21.5)
        skirt.quadTo(19.2, 23, 17.5, 22.8)
        skirt.lineTo(4.5, 21.5)
        skirt.quadTo(2.5, 21.2, 3, 19)
        skirt.lineTo(5, 9)
        skirt.quadTo(5.3, 7, 6.5, 7)
        skirt.closeSubpath()
        front = QtGui.QLinearGradient(0, 9, 0, 23)
        front.setColorAt(0, QtGui.QColor('#c6ced5'))
        front.setColorAt(1, QtGui.QColor('#8594a3'))
        painter.setPen(QtGui.QPen(QtGui.QColor('#ffe2a4'), .85))
        painter.setBrush(QtGui.QBrush(front))
        painter.drawPath(skirt)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor('#637587'))
        painter.drawPolygon(QtGui.QPolygonF([
            QtCore.QPointF(18.6, 8.5), QtCore.QPointF(21, 17),
            QtCore.QPointF(19.5, 21.5), QtCore.QPointF(18, 22.4),
            QtCore.QPointF(16.7, 14.8)]))
        # Raise the face and letter together to give the skirt more depth.
        painter.save()
        painter.translate(0, -3)
        top = QtGui.QPainterPath()
        top.moveTo(7.5, 9.5)
        top.lineTo(17.5, 10.4)
        top.quadTo(19.3, 10.6, 18.8, 12.2)
        top.lineTo(17.5, 16.3)
        top.quadTo(17.1, 18, 15.5, 17.8)
        top.lineTo(6, 16.8)
        top.quadTo(4.5, 16.6, 5, 15)
        top.lineTo(6, 11)
        top.quadTo(6.3, 9.4, 7.5, 9.5)
        top.closeSubpath()
        face = QtGui.QLinearGradient(0, 9, 0, 18)
        face.setColorAt(0, QtGui.QColor('#fff8e8'))
        face.setColorAt(1, QtGui.QColor('#dfd8c7'))
        painter.setPen(QtGui.QPen(QtGui.QColor('#fff1cd'), 1.05))
        painter.setBrush(QtGui.QBrush(face))
        painter.drawPath(top)
        pen = QtGui.QPen(QtGui.QColor('#253344'), 1.75)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        pen.setJoinStyle(QtCore.Qt.RoundJoin)
        painter.setPen(pen)
        painter.drawLine(QtCore.QPointF(9, 11.9), QtCore.QPointF(8, 15.6))
        painter.drawPolyline(QtGui.QPolygonF([
            QtCore.QPointF(14, 12.4), QtCore.QPointF(8.7, 13.9),
            QtCore.QPointF(13, 16.1)]))
        painter.restore()
    elif key == 'done':
        painter.drawRect(3, 3, 18, 18)
        painter.drawLine(6, 12, 10, 16)
        painter.drawLine(10, 16, 18, 7)
    painter.end()
    return QtGui.QIcon(pixmap)


def move_arrow_icon(direction):
    """Crisp vector arrow for the Move Overlaps direction pad."""
    pixmap = QtGui.QPixmap(48, 48)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.scale(2., 2.)
    painter.translate(12., 12.)
    angles = {'up': 0., 'right': 90., 'down': 180., 'left': 270.}
    painter.rotate(angles[direction])
    color = QtGui.QColor('#e8ba78')
    painter.setPen(QtGui.QPen(color, 1.8, QtCore.Qt.SolidLine,
                              QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
    painter.drawLine(QtCore.QPointF(0, 7), QtCore.QPointF(0, -5))
    painter.drawLine(QtCore.QPointF(0, -5), QtCore.QPointF(-4.5, -.5))
    painter.drawLine(QtCore.QPointF(0, -5), QtCore.QPointF(4.5, -.5))
    painter.end()
    return QtGui.QIcon(pixmap)


def overlap_action_icon(action):
    """Neutral eye and scan icons for the compact overlap controls."""
    pixmap = QtGui.QPixmap(48, 48)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.scale(2., 2.)
    pen = QtGui.QPen(QtGui.QColor('#dedede'), 1.7)
    pen.setCapStyle(QtCore.Qt.RoundCap)
    pen.setJoinStyle(QtCore.Qt.RoundJoin)
    painter.setPen(pen)
    if action == 'eye':
        eye = QtGui.QPainterPath(QtCore.QPointF(2., 12.))
        eye.cubicTo(7., 3., 17., 3., 22., 12.)
        eye.cubicTo(17., 21., 7., 21., 2., 12.)
        painter.drawPath(eye)
        painter.drawEllipse(QtCore.QRectF(9., 9., 6., 6.))
    elif action == 'analyse':
        for x, y, dx, dy in ((3., 3., 1., 1.), (21., 3., -1., 1.),
                              (3., 21., 1., -1.), (21., 21., -1., -1.)):
            painter.drawLine(QtCore.QPointF(x + dx*4., y), QtCore.QPointF(x, y))
            painter.drawLine(QtCore.QPointF(x, y), QtCore.QPointF(x, y + dy*4.))
        painter.drawEllipse(QtCore.QRectF(7., 7., 8., 8.))
        painter.drawLine(QtCore.QPointF(14., 14.), QtCore.QPointF(18., 18.))
    painter.end()
    return QtGui.QIcon(pixmap)


def section_pin_icon(pinned):
    pixmap = QtGui.QPixmap(40, 40)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.scale(2., 2.)
    color = QtGui.QColor('#ffffff' if pinned else '#939393')
    painter.setPen(QtGui.QPen(color, 1.2))
    path = QtGui.QPainterPath(QtCore.QPointF(11, 3))
    for x, y in ((17, 9), (14, 9), (11, 13), (7, 9), (11, 6), (11, 3)):
        path.lineTo(x, y)
    if pinned:
        # A pinned section uses a solid silhouette so its state stays obvious
        # even at Maya's small toolbar icon size.
        painter.fillPath(path, color)
    painter.drawPath(path)
    stem_pen = QtGui.QPen(color, 1.8 if pinned else 1.2)
    stem_pen.setCapStyle(QtCore.Qt.RoundCap)
    painter.setPen(stem_pen)
    painter.drawLine(8, 12, 3, 17)
    painter.end()
    return QtGui.QIcon(pixmap)


class PaletteActionPaint(QtCore.QObject):
    """Use the shared control style with the button's existing artwork."""
    def eventFilter(self, button, event):
        if event.type() != QtCore.QEvent.Paint:
            return False
        option = QtWidgets.QStyleOptionButton()
        button.initStyleOption(option)
        painter = QtWidgets.QStylePainter(button)
        if button.property('leadingPaletteIcon'):
            icon = button.icon()
            option.icon = QtGui.QIcon()
            painter.drawControl(QtWidgets.QStyle.CE_PushButton, option)
            size = button.iconSize()
            icon.paint(painter, QtCore.QRect(7, (button.height() - size.height()) // 2, size.width(), size.height()))
        else:
            painter.drawControl(QtWidgets.QStyle.CE_PushButton, option)
        painter.end()
        return True


class PaletteRows(QtWidgets.QVBoxLayout):
    def setGeometry(self, rect):
        full = QtCore.QRect(rect)
        full.setHeight(max(full.height(), self.sizeHint().height()))
        super().setGeometry(full)


def palette_card(parent, name, title=None):
    card = QtWidgets.QFrame(parent)
    card.setObjectName(name)
    card.setProperty('displayCard', True)
    layout = QtWidgets.QVBoxLayout(card)
    layout.setContentsMargins(8, 8, 8, 9)
    layout.setSpacing(CONTROL_SPACING)
    if title:
        heading = QtWidgets.QLabel(title)
        heading.setObjectName('paletteCardTitle')
        layout.addWidget(heading)
    return card, layout


def style_palette_action(button):
    if hasattr(button, 'icon_action'):
        from uv_straight_icons import icon
        button.setIcon(icon(button.icon_action))
        button.setIconSize(QtCore.QSize(16, 16))
        button.palette_paint = PaletteActionPaint(button)
        button.installEventFilter(button.palette_paint)
    if not hasattr(button, 'display_feedback'):
        DisplayButtonFeedback(button)


class BackdropPlate(QtCore.QObject):
    """Flat plate behind a group of controls, bleeding past it into the card padding."""
    def __init__(self, target, card, bleed, radius):
        super().__init__(target)
        self.target, self.bleed = target, bleed
        self.plate = QtWidgets.QFrame(card)
        self.plate.setObjectName('backdropPlate')
        self.plate.setStyleSheet('QFrame#backdropPlate {{ background: #1d1d1d; border: none; border-radius: {}px; }}'.format(radius))
        self.plate.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.plate.lower()
        # The target moves with its own parent too, which sends it no Move event.
        for widget in (target, target.parentWidget()):
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QtCore.QEvent.Move, QtCore.QEvent.Resize, QtCore.QEvent.Show):
            origin = self.target.mapTo(self.plate.parentWidget(), QtCore.QPoint(0, 0))
            b = self.bleed
            self.plate.setGeometry(QtCore.QRect(origin, self.target.size()).adjusted(-b, -b, b, b))
        return False


class PaletteDisclosure(QtCore.QObject):
    """Reveal controls in place so adjacent palette rows move with the content."""
    def __init__(self, widget, window):
        super().__init__(widget)
        self.widget = widget
        self.window = window
        self.open = not widget.isHidden()
        self.minimum_height = widget.minimumHeight()
        self.maximum_height = widget.maximumHeight()
        self.animation = QtCore.QVariantAnimation(self)
        self.animation.setEasingCurve(QtCore.QEasingCurve.OutQuart)
        self.animation.finished.connect(self.finish)
        self.animation.valueChanged.connect(self.apply_height)

    def resize_popup(self):
        parent = self.widget.parentWidget()
        if parent is not None and parent.isVisible():
            self.window.reflow_palette(self.widget)

    def apply_height(self, height):
        self.widget.setFixedHeight(height)
        self.resize_popup()

    def set_open(self, opened):
        if opened == self.open:
            return
        self.open = opened
        height = 0
        if not self.widget.isHidden():
            if self.animation.state() == QtCore.QAbstractAnimation.Running:
                height = self.widget.maximumHeight()
            else:
                height = max(self.minimum_height, min(self.widget.sizeHint().height(), self.maximum_height))
        self.animation.stop()
        parent = self.widget.parentWidget()
        if not display_motion_enabled() or parent is None or not parent.isVisible():
            self.finish()
            return
        target = max(1, self.widget.sizeHint().height()) if opened else 0
        configure_height_animation(self.animation, height, target, 280 if opened else 165)
        # Constrain before Show so Qt never lays out a full-height panel for one frame.
        self.widget.setFixedHeight(height)
        self.widget.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, not opened)
        if opened:
            self.widget.show()
        self.resize_popup()
        self.animation.start()

    def finish(self):
        self.widget.setVisible(self.open)
        self.widget.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, False)
        self.widget.setMinimumHeight(self.minimum_height)
        self.widget.setMaximumHeight(self.maximum_height)
        self.resize_popup()


class CenteredSectionHeader(SectionHeader):
    def paintEvent(self, event):
        painter = QtWidgets.QStylePainter(self)
        option = QtWidgets.QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = ''
        painter.drawComplexControl(QtWidgets.QStyle.CC_ToolButton, option)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QtGui.QColor('#eeeeee'))
        # The pin takes 24 px at the right. Center over the entire section.
        painter.drawText(self.rect().adjusted(getattr(self, 'centering_space', 24), 0, 0, 0),
                         QtCore.Qt.AlignCenter, self.text())
        painter.end()


class CollapsibleSection(QtWidgets.QFrame):
    """Compact category with persisted expansion state."""
    def __init__(self, title, key, expanded=True, parent=None):
        super().__init__(parent)
        self.setObjectName('section_' + key)
        self.setProperty('categoryCard', True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.option = 'uvStraightSection_' + key
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = CenteredSectionHeader(self)
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.header.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.header.setMinimumHeight(28)
        self.header.setObjectName('categoryHeader')
        self.body = QtWidgets.QWidget()
        self.body.setObjectName('sectionBody')
        self.content = QtWidgets.QVBoxLayout(self.body)
        self.content.setContentsMargins(6, 6, 6, 16)
        self.content.setSpacing(CONTROL_SPACING)
        header_row = QtWidgets.QHBoxLayout()
        header_row.setContentsMargins(0, 0, 6, 0)
        header_row.addWidget(self.header, 1)
        self.pin = QtWidgets.QToolButton()
        self.pin.setCheckable(True)
        self.pin.setFixedSize(24, 24)
        self.pin.setIconSize(QtCore.QSize(18, 18))
        self.pin.setToolTip('Pin this section open')
        self.pin.setAccessibleName('Pin ' + title.replace('&&', '&'))
        self.pin_option = 'uvStraightPinnedSection_' + key
        self.pin.setChecked(bool(cmds.optionVar(query=self.pin_option))
                            if cmds.optionVar(exists=self.pin_option) else False)
        self.pin.setIcon(section_pin_icon(self.pin.isChecked()))
        self.pin.toggled.connect(self.set_pinned)
        self.header.setCursor(QtCore.Qt.OpenHandCursor if self.pin.isChecked()
                              else QtCore.Qt.ArrowCursor)
        header_row.addWidget(self.pin)
        outer.addLayout(header_row)
        outer.addWidget(self.body)
        value = bool(cmds.optionVar(query=self.option)) if cmds.optionVar(exists=self.option) else expanded
        self.header.setChecked(value)
        self.set_expanded(value, save=False)
        self.header.toggled.connect(self.set_expanded)

    def set_pinned(self, pinned):
        self.pin.setIcon(section_pin_icon(pinned))
        self.pin.setToolTip('Unpin section' if pinned else 'Pin this section open')
        cmds.optionVar(intValue=(self.pin_option, int(pinned)))
        self.header.setCursor(QtCore.Qt.OpenHandCursor if pinned
                              else QtCore.Qt.ArrowCursor)

    def set_expanded(self, expanded, save=True):
        self.body.setVisible(expanded)
        self.header.setArrowType(QtCore.Qt.NoArrow)
        if save:
            cmds.optionVar(intValue=(self.option, int(expanded)))


class DisplayControls(QtCore.QObject):
    """Synchronize both palettes immediately after any menu changes display."""
    def __init__(self, window, pins, distortion, intensity, wireframe, finished, update_timer=None, distortion_body=None):
        super().__init__(window)
        import uv_straight_native as native
        self.pins, self.distortion, self.intensity = pins, distortion, intensity
        self.distortion_body = distortion_body
        self.wireframe = wireframe
        self.finished = finished
        self.update_timer=update_timer
        self.state = native._display_state
        self.state_connection = self.state.changed.connect(self.sync)
        import maya.api.OpenMaya as om
        self.callbacks = [om.MEventMessage.addEventCallback(event, self.refresh)
                          for event in ('DisplayPreferenceChanged',)]
        self.callbacks.extend(om.MEventMessage.addEventCallback(event, self.refresh_finished)
                              for event in ('Undo', 'Redo'))
        self.callbacks.extend(om.MSceneMessage.addCallback(event, self.refresh_finished)
                              for event in (om.MSceneMessage.kAfterNew, om.MSceneMessage.kAfterOpen))
        window.destroyed.connect(self.stop)
        self.sync(native.display_state())

    def refresh(self, *unused):
        import uv_straight_native as native
        self.sync(native.display_state())

    def refresh_finished(self, *unused):
        from uv_straight_colors import finished_visible, originals_visible
        with QtCore.QSignalBlocker(self.finished):
            self.finished.setChecked(finished_visible())
        self.parent().overlap_show_original_color.setChecked(originals_visible())
        from uv_straight_checker import visible
        self.parent().checker_toggle.setChecked(visible())

    @QtCore.Slot(dict)
    def sync(self, state):
        for widget, value in ((self.wireframe, state['wireframe_enabled']),
                              (self.pins, state['pins_enabled']),
                              (self.distortion, state['distortion_enabled']),
                              (self.finished, state['finished_unwrap_visible']),
                              (self.intensity, state['distortion_range'])):
            blocker = QtCore.QSignalBlocker(widget)
            if widget is self.intensity:
                widget.setValue(value)
            else:
                widget.setChecked(value)
            del blocker
        if self.distortion_body is not None:
            self.distortion_body.set_active(self.distortion.isChecked())

    def stop(self, *unused):
        import maya.api.OpenMaya as om
        if self.update_timer is not None:self.update_timer.stop()
        for callback in self.callbacks:
            om.MMessage.removeCallback(callback)
        self.callbacks = []
        if self.state_connection is not None:
            QtCore.QObject.disconnect(self.state_connection)
            self.state_connection = None


class ToolWindow(MayaQWidgetDockableMixin, QtWidgets.QDialog):
    def stop(self, *unused):
        if hasattr(self, 'tutorial'):
            self.tutorial.stop()
        if hasattr(self, 'updates'):
            self.updates.stop()
        if hasattr(self, 'texel_display'):
            self.texel_display.stop()
        if hasattr(self, 'materials'):
            self.materials.stop()
        if hasattr(self, 'uv_sets'):
            self.uv_sets.stop()
        if hasattr(self, 'section_drag'):
            self.section_drag.cancel()
        if hasattr(self, 'stack_shells'):
            self.stack_shells.stop()
        if hasattr(self,'match_uvs'):self.match_uvs.stop()
        for panel in getattr(self,'uv_group_panels',{}).values():panel.timer.stop()
        if hasattr(self, 'error_checks'):
            self.error_checks.stop()
        if hasattr(self, 'display_controls'):
            self.display_controls.stop()
        if hasattr(self, 'pin_picker'):
            self.pin_picker.stop()
        if hasattr(self, 'angle_wheel'):
            self.angle_wheel.stop()
        if hasattr(self, 'status_timer'):
            self.status_timer.stop()

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)


def header_logo(parent):
    title = QtWidgets.QLabel('ShellShifter', parent)
    title.setObjectName('shellshifterHeaderLogo')
    title.setStyleSheet('color: #aaaaaa; background: transparent;')
    title.setAccessibleName('ShellShifter')
    title.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
    logo_path = Path(__file__).with_name('assets') / 'shellshifter_logo.png'
    reader = QtGui.QImageReader(str(logo_path))
    # Frame the artwork inside the supplied 2170 × 725 logo canvas.
    reader.setClipRect(QtCore.QRect(156, 200, 1900, 286))
    logo = reader.read()
    if not logo.isNull():
        ratio = parent.devicePixelRatioF()
        matte = QtGui.QImage(logo.size(), QtGui.QImage.Format_RGB32)
        matte.fill(QtGui.QColor('#262626'))
        painter = QtGui.QPainter(matte)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode_Lighten)
        painter.drawImage(0, 0, logo)
        painter.end()
        pixmap = QtGui.QPixmap.fromImage(matte.scaledToHeight(
            round(21 * ratio), QtCore.Qt.SmoothTransformation))
        pixmap.setDevicePixelRatio(ratio)
        title.setPixmap(pixmap)
    return title


class LanguageSelector(DisplayComboBox):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('shellshifterLanguage')
        self.setFixedSize(63, 21)
        self.setToolTip('Tooltip language')
        self.setAccessibleName('Tooltip language')
        self.setStyleSheet(DISPLAY_MENU_STYLE +
                           'QComboBox#shellshifterLanguage { background:#1d1d1d; border:1px solid #333; border-radius:10px;'
                           ' padding:1px 7px; min-height:0; }'
                           'QComboBox::down-arrow { image:none; }')
        self.view().setMinimumWidth(155)
        self.addItem('Tooltips · English', 'en')
        self.addItem('Подсказки · Русский', 'ru')
        self.setCurrentIndex(self.findData(ui_language.language()))
        self.activated.connect(self.select_language)

    def initStyleOption(self, option):
        super().initStyleOption(option)
        if self.currentData() in ('en', 'ru'):
            option.currentText = 'ENG' if self.currentData() == 'en' else 'РУС'

    def paintEvent(self, event):
        # The language code alone, centered: this selector draws no drop-down chevron.
        painter = QtWidgets.QStylePainter(self)
        option = QtWidgets.QStyleOptionComboBox()
        self.initStyleOption(option)
        text, option.currentText = option.currentText, ''
        painter.drawComplexControl(QtWidgets.QStyle.CC_ComboBox, option)
        painter.drawItemText(self.rect(), QtCore.Qt.AlignCenter, self.palette(), self.isEnabled(),
                             text, QtGui.QPalette.ButtonText)

    def select_language(self, index):
        ui_language.change(self.itemData(index))

    def wheelEvent(self, event):
        event.ignore()


class PopupTitleBar(QtWidgets.QWidget):
    """Move the palette directly, without a nested native drag loop."""
    def __init__(self, window):
        super().__init__(window)
        self.owner = window
        self.origin = self.window_origin = None
        self.dragging = False
        self.setObjectName('popupTitleBar')
        self.setFixedHeight(28)
        self.setCursor(QtCore.Qt.OpenHandCursor)
        self.setToolTip('Drag to move the window')
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(8, 0, 0, 0)
        row.setSpacing(2)
        row.addWidget(header_logo(self), 1)
        from uv_straight_tutorial import LessonsButton
        selector = LanguageSelector(self)  # Stays first in the tab order, so it takes the initial focus.
        row.addWidget(LessonsButton(self))
        row.addSpacing(4)
        row.addWidget(selector)
        window.popup_close = QtWidgets.QToolButton(self)
        window.popup_close.setObjectName('popupWindowClose')
        window.popup_close.setText('×')
        window.popup_close.setFixedSize(28, 28)
        window.popup_close.setToolTip('Close window')
        window.popup_close.setAccessibleName('Close popup window')
        window.popup_close.setCursor(QtCore.Qt.PointingHandCursor)
        window.popup_close.clicked.connect(window.close)
        row.addWidget(window.popup_close)
        DisplayButtonFeedback(window.popup_close)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton:
            self.origin = SectionHeader._global_pos(event)
            self.window_origin = self.owner.pos()
            self.dragging = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.origin is not None and event.buttons() & QtCore.Qt.LeftButton:
            point = SectionHeader._global_pos(event)
            delta = point - self.origin
            if self.dragging or delta.manhattanLength() >= QtWidgets.QApplication.startDragDistance():
                self.dragging = True
                self.setCursor(QtCore.Qt.ClosedHandCursor)
                self.owner.move_popup(self.window_origin + delta, point)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == QtCore.Qt.LeftButton and self.origin is not None:
            self.origin = self.window_origin = None
            self.dragging = False
            self.setCursor(QtCore.Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)


class PaletteScrollBar(QtWidgets.QScrollBar):
    def paintEvent(self, event):
        if self.maximum() > self.minimum():
            super().paintEvent(event)


class PaletteTail(QtWidgets.QWidget):
    """Paint only the part of the outgoing palette below the incoming controls."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.snapshot = QtGui.QPixmap()
        self.opacity = 0.0
        self.hide()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setOpacity(self.opacity)
        painter.drawPixmap(0, -self.y(), self.snapshot)


class PaletteHeight(QtCore.QObject):
    """Size the scroll canvas independently of the animated viewport."""
    def __init__(self, window, scroll, viewport, contents, row, rail):
        super().__init__(window)
        self.window = window
        self.scroll = scroll
        self.viewport = viewport
        self.contents = contents
        self.row = row
        self.rail = rail
        self.anchor = self.initial_screen = None
        self.target_height = None
        self.section_to_reveal = None
        self.animating_category = False
        self.pending = QtCore.QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.timeout.connect(self.update_height)
        self.animation = QtCore.QVariantAnimation(self)
        self.animation.setEasingCurve(QtCore.QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(self.apply_height)
        self.animation.finished.connect(self.finish)
        contents.installEventFilter(self)
        viewport.installEventFilter(self)
        self.outgoing = PaletteTail(viewport)

    def capture_outgoing(self):
        if self.window.popup_mode or not self.scroll.isVisible() or not display_motion_enabled():
            return None
        return self.viewport.grab()

    def finish(self):
        self.animating_category = False
        self.clear_outgoing()
        if not self.window.popup_mode:
            self.apply_height(self.target_height)
        self.reveal_category()
        self.request()

    def reveal_category(self):
        section = self.section_to_reveal
        if section is None:
            return
        bar = self.scroll.verticalScrollBar()
        top = section.mapTo(self.contents, QtCore.QPoint()).y()
        visible_bottom = top + min(section.height(), self.viewport.height())
        if top < bar.value() or visible_bottom > bar.value() + self.viewport.height():
            bar.setValue(top)
        if self.animation.state() != QtCore.QAbstractAnimation.Running:
            self.section_to_reveal = None

    def clear_outgoing(self):
        self.outgoing.hide()
        self.outgoing.snapshot = QtGui.QPixmap()

    def eventFilter(self, watched, event):
        if event.type() == QtCore.QEvent.LayoutRequest or (
                event.type() == QtCore.QEvent.Resize and
                event.oldSize().width() != event.size().width()):
            self.request()
        return False

    def request(self):
        if not self.pending.isActive():
            self.pending.start(0)

    def follow_layout(self):
        self.pending.stop()
        self.update_height(follow_content=True)

    def fit_contents(self):
        stack = self.contents.layout()
        width = self.viewport.width()
        height = max(stack.totalSizeHint().height(), stack.totalMinimumSize().height(),
                     stack.totalHeightForWidth(width))
        if self.contents.minimumHeight() != height:
            self.contents.setMinimumHeight(height)
        stack.activate()
        return height

    def update_height(self, follow_content=False, *, category_changed=False, outgoing=None):
        window = self.window
        natural_height = self.fit_contents()
        if window.popup_mode:
            root = window.layout()
            margins = root.contentsMargins()
            screen = self.initial_screen if self.anchor is not None else window.screen()
            available = screen.availableGeometry()
            desired = (max(natural_height, self.rail.sizeHint().height()) +
                       window.popup_titlebar.minimumHeight() + root.spacing() +
                       margins.top() + margins.bottom())
            target = min(max(220, desired), max(220, available.height() - 24))
            start = window.height()
            visible_target = target
        else:
            target = max(1, natural_height)
            start = self.scroll.height()
            visible_target = min(target, self.row.geometry().height())

        running = self.animation.state() == QtCore.QAbstractAnimation.Running
        if running and self.animating_category and not category_changed:
            # Keep the tab transition uninterrupted when a disclosure is also moving.
            return
        if target == self.target_height and not (follow_content and running):
            return
        self.target_height = target
        self.animation.stop()
        self.animating_category = False
        self.clear_outgoing()
        delta = abs(visible_target - start)
        if (self.anchor is not None or not window.isVisible() or
                not display_motion_enabled() or delta <= 2 or
                (follow_content and not category_changed)):
            self.apply_height(target)
            return

        self.animating_category = category_changed
        if outgoing is not None and visible_target < start:
            # Clip the outgoing tail below the incoming controls as the viewport retracts.
            self.outgoing.snapshot = outgoing
            self.outgoing.setGeometry(0, visible_target, self.viewport.width(),
                                      start - visible_target)
            self.outgoing.opacity = 0.8
            self.outgoing.show()
            self.outgoing.raise_()
        configure_height_animation(self.animation, start, visible_target,
                                   260 if visible_target > start else 195)
        self.animation.start()

    def apply_height(self, height):
        window = self.window
        if not window.popup_mode:
            self.scroll.setMaximumHeight(height)
            if self.outgoing.isVisible():
                progress = self.animation.currentTime() / self.animation.duration()
                self.outgoing.opacity = max(0.0, 0.8 - progress * 1.3)
                self.outgoing.update()
            return
        position = self.anchor if self.anchor is not None else window.pos()
        screen = self.initial_screen if self.anchor is not None else window.screen()
        self.anchor = None
        available = screen.availableGeometry()
        width = window.width()
        x = max(available.left(), min(position.x(), available.right() - width + 1))
        y = max(available.top(), min(position.y(), available.bottom() - height + 1))
        window.setGeometry(x, y, width, height)


class PopupWindow(QtWidgets.QDialog):
    """Lightweight popup shell; it must never create a Maya workspace control."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WA_NoMouseReplay)
        self.setAutoFillBackground(False)

    def move_popup(self, position, cursor=None):
        screen = QtGui.QGuiApplication.screenAt(cursor if cursor is not None else position)
        screen = screen or self.screen() or QtGui.QGuiApplication.primaryScreen()
        available = screen.availableGeometry()
        x = max(available.left(), min(position.x(), available.right()-self.width()+1))
        y = max(available.top(), min(position.y(), available.bottom()-self.height()+1))
        self.move(x, y)

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_Escape:
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        painter=QtGui.QPainter(self)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
        painter.fillRect(self.rect(),QtCore.Qt.transparent)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtGui.QColor('#383838'))
        painter.setBrush(QtGui.QColor('#262626'))
        painter.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),14,14)
        if hasattr(self, 'popup_titlebar'):
            divider_y = self.popup_titlebar.geometry().bottom() + 3
            painter.drawLine(6, divider_y, self.width() - 7, divider_y)
        painter.end()

    def stop(self, *unused):
        if hasattr(self, 'tutorial'):
            self.tutorial.stop()
        if hasattr(self, 'updates'):
            self.updates.stop()
        if hasattr(self, 'texel_display'):
            self.texel_display.stop()
        if hasattr(self, 'materials'):
            self.materials.stop()
        if hasattr(self, 'uv_sets'):
            self.uv_sets.stop()
        if hasattr(self, 'section_drag'):
            self.section_drag.cancel()
        if hasattr(self, 'stack_shells'):
            self.stack_shells.stop()
        if hasattr(self,'match_uvs'):self.match_uvs.stop()
        for panel in getattr(self,'uv_group_panels',{}).values():panel.timer.stop()
        if hasattr(self, 'error_checks'):
            self.error_checks.stop()
        if hasattr(self, 'display_controls'):
            self.display_controls.stop()
        if hasattr(self, 'pin_picker'):
            self.pin_picker.stop()
        if hasattr(self, 'angle_wheel'):
            self.angle_wheel.stop()
        if hasattr(self, 'status_timer'):
            self.status_timer.stop()

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)


def _shutdown_shellshifter(*unused):
    import gc
    import sys
    from shiboken6 import isValid
    import uv_straight as uv
    from uv_straight_native import _no_undo, disable

    global _popup
    app = QtWidgets.QApplication.instance()
    if app is None:
        return

    # Release Python-owned Qt objects before Maya tears down PySide.
    with _no_undo():
        updates = sys.modules.get('uv_straight_updates')
        manager = getattr(updates, '_manager', None)
        if manager is not None:
            manager.stop()
            if manager.dialog is not None and isValid(manager.dialog):
                manager.dialog.reject()
            manager.deleteLater()
            updates._manager = None

        for widget in app.allWidgets():
            if isValid(widget) and QtWidgets.QWidget.objectName(widget) in ('uvStraightQtWindow', POPUP_OBJECT):
                widget.close()
                widget.deleteLater()
        _popup = uv._window = None

        for name, method in (
                ('uv_straight_texel_ui', 'stop_display'),
                ('uv_straight_groups_ui', 'stop_display'),
                ('uv_straight_group_visibility', 'stop'),
                ('uv_straight_texture_reload', 'stop')):
            module = sys.modules.get(name)
            if module is not None:
                getattr(module, method)()

        disable()
        menu = sys.modules.get('uv_straight_menu')
        manager = getattr(menu, '_manager', None)
        if manager is not None:
            menu.uninstall()
            manager.deleteLater()
        shortcuts = sys.modules.get('uv_straight_custom_keymaps')
        manager = getattr(shortcuts, '_manager', None)
        if manager is not None:
            manager.stop()
            manager.deleteLater()
            shortcuts._manager = None

    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.DeferredDelete)
    gc.collect()


def show_window(popup=False):
    from uv_straight_native import _no_undo
    global _exit_callback
    if _exit_callback is None and not cmds.about(batch=True):
        from maya.api.OpenMaya import MSceneMessage
        _exit_callback = MSceneMessage.addCallback(MSceneMessage.kMayaExiting, _shutdown_shellshifter)
    with _no_undo():
        window = _build_window(popup)
    import uv_straight_move_overlaps as overlaps
    try:
        overlaps.color_old_originals()
    except (RuntimeError, ValueError) as error:
        cmds.warning('ShellShifter: ' + str(error))
    return window


def _build_window(popup):
    global _startup_defaults_applied
    import uv_straight as uv
    from functools import partial
    object_name = POPUP_OBJECT if popup else 'uvStraightQtWindow'
    for widget in QtWidgets.QApplication.allWidgets():
        if QtWidgets.QWidget.objectName(widget) == object_name:
            if hasattr(widget, 'updates'):
                widget.updates.stop()
            if hasattr(widget, 'texel_display'):
                widget.texel_display.stop()
            if hasattr(widget, 'materials'):
                widget.materials.stop()
            if hasattr(widget, 'uv_sets'):
                widget.uv_sets.stop()
            if hasattr(widget, 'section_drag'):
                widget.section_drag.cancel()
            if hasattr(widget, 'stack_shells'):
                widget.stack_shells.stop()
            if hasattr(widget,'match_uvs'):widget.match_uvs.stop()
            if hasattr(widget, 'error_checks'):
                widget.error_checks.stop()
            if hasattr(widget, 'display_controls'):
                widget.display_controls.stop()
            if hasattr(widget, 'pin_picker'):
                widget.pin_picker.stop()
            if hasattr(widget,'angle_wheel'):
                widget.angle_wheel.stop()
            if hasattr(widget,'preview'):
                widget.preview.stop()
            if hasattr(widget,'status_timer'):
                widget.status_timer.stop()
    if not popup and cmds.workspaceControl(DOCK_CONTROL, query=True, exists=True):
        cmds.deleteUI(DOCK_CONTROL)
    for widget in QtWidgets.QApplication.topLevelWidgets():
        try:
            if QtWidgets.QWidget.objectName(widget) == object_name:
                widget.close()
                widget.deleteLater()
        except RuntimeError:
            pass
    parent = None
    if popup and not cmds.about(batch=True):
        import maya.OpenMayaUI as omui
        from shiboken6 import wrapInstance
        pointer = omui.MQtUtil.mainWindow()
        if pointer:
            parent = wrapInstance(int(pointer), QtWidgets.QWidget)
    window = (PopupWindow if popup else ToolWindow)(parent=parent)
    window.popup_mode = bool(popup)
    window.setObjectName(object_name)
    window.setWindowTitle('ShellShifter ' + uv.VERSION + ' | Maya ' + cmds.about(version=True))
    window.resize(340, 720)
    window.setMinimumWidth(300)
    from uv_straight_icons import menu_image
    spin_up_image=menu_image('spin_up');spin_down_image=menu_image('spin_down')
    window.setStyleSheet(
        'QWidget { font-size: 12px; }'  # One text size in every section (2026-12-17).
        'QDialog, QWidget#categoryContents, QWidget#uvStraightQtWindow { background: #262626; }'
        'QFrame[categoryCard="true"] { background: #383838; border: 0; border-radius: 14px; }'
        'QFrame[categoryCard="true"][dragSource="true"] { background: #414b55; border: 1px solid #a7cbed; }'
        'QWidget#sectionBody { background: transparent; }'
        'QDoubleSpinBox, QSpinBox, QComboBox, QLineEdit { background: #474747; color: #eeeeee; '
        'border: 1px solid #555555; border-radius: 7px; padding: 4px 6px; min-height: 18px; }'
        'QSpinBox, QDoubleSpinBox { padding-right: 4px; }'
        'QSpinBox::up-button, QDoubleSpinBox::up-button {'
        'subcontrol-origin:border;subcontrol-position:top right;width:16px;height:10px;'
        'margin-top:2px;margin-right:2px;background:#565656;border:0;border-radius:5px;}'
        'QSpinBox::down-button, QDoubleSpinBox::down-button {'
        'subcontrol-origin:border;subcontrol-position:bottom right;width:16px;height:10px;'
        'margin-bottom:2px;margin-right:2px;background:#565656;border:0;border-radius:5px;}'
        'QSpinBox::up-button:hover,QSpinBox::down-button:hover,'
        'QDoubleSpinBox::up-button:hover,QDoubleSpinBox::down-button:hover {background:#686868;}'
        'QSpinBox::up-button:pressed,QSpinBox::down-button:pressed,'
        'QDoubleSpinBox::up-button:pressed,QDoubleSpinBox::down-button:pressed {background:#424242;}'
        'QSpinBox::up-button:disabled,QSpinBox::down-button:disabled,'
        'QDoubleSpinBox::up-button:disabled,QDoubleSpinBox::down-button:disabled {background:#484848;}'
        'QSpinBox::up-arrow,QDoubleSpinBox::up-arrow,'
        'QSpinBox::down-arrow,QDoubleSpinBox::down-arrow {width:10px;height:8px;}'
        f'QSpinBox::up-arrow,QDoubleSpinBox::up-arrow {{image:url("{spin_up_image}");}}'
        f'QSpinBox::down-arrow,QDoubleSpinBox::down-arrow {{image:url("{spin_down_image}");}}'
        'QComboBox::drop-down { border: 0; width: 18px; }'
        'QLabel, QCheckBox { color: #dedede; background: transparent; }'
        'QCheckBox { spacing: 8px; padding: 4px 0; }'
        'QCheckBox::indicator { width: 18px; height: 18px; }'
        'QPushButton { background: #525252; color: #eeeeee; padding: 5px 8px; '
        'min-height: 16px; border: 0; border-radius: 12px; }'
        'QPushButton:hover { background: #626262; }'
        'QPushButton:pressed { background: #424242; }'
        'QPushButton:focus { border: 1px solid #8098b4; }'
        'QPushButton:disabled { background: #414141; color: #888888; }'
        'QToolButton { background: transparent; color: #eeeeee; border: 0; padding: 4px; }'
        'QToolButton#categoryHeader { text-align: left; padding-left: 12px; }'
        'QToolButton#popupWindowClose { border-radius: 14px; padding: 0; font-size: 22px; }'
        'QToolButton#popupWindowClose:hover { background: #525252; }'
        'QToolButton#categoryIcon { border-radius: 5px; }'
        'QToolButton#categoryIcon:hover { background: #454545; }'
        'QToolButton#categoryIcon:checked { background: #303030; border:1px solid #5a5a5a; }'
        'QToolButton#categoryIcon[categoryActive="true"] { background: #2d405c; border:1px solid #5576a6; }'
        'QToolButton#categoryIcon:focus { border:1px solid #96bbef; }'
        'QToolButton#categoryIcon:pressed { background:#38537a; }'
        'QScrollArea { border: 0; background: transparent; }'
        'QScrollBar:vertical { background: #262626; border: 0; width: 7px; margin: 0; }'
        'QScrollBar::handle:vertical { background: #535353; border-radius: 3px; min-height: 24px; }'
        'QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height: 0; }'
        'QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical { background: transparent; }')
    root = QtWidgets.QVBoxLayout(window)
    root.setContentsMargins(6, 6, 6, 6)
    if popup:
        root.setSpacing(6)
        window.popup_titlebar = PopupTitleBar(window)
        root.addWidget(window.popup_titlebar)
    else:
        header = QtWidgets.QHBoxLayout()
        header.setContentsMargins(8, 0, 8, 3)
        header.addWidget(header_logo(window), 1)
        from uv_straight_tutorial import LessonsButton
        selector = LanguageSelector(window)
        header.addWidget(LessonsButton(window, height=21))
        header.addWidget(selector)
        root.addLayout(header)
    scroll = QtWidgets.QScrollArea()
    # Keep a Python-owned viewport wrapper across Maya's Qt5 dock reparenting.
    viewport = QtWidgets.QWidget(scroll)
    viewport.setObjectName('qt_scrollarea_viewport')
    scroll.setViewport(viewport)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
    # Reserve the gutter even when the last row fits, so control widths never jump.
    scroll.setVerticalScrollBar(PaletteScrollBar(QtCore.Qt.Vertical, scroll))
    scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOn)
    category_row = QtWidgets.QHBoxLayout()
    category_row.setSpacing(5)
    root.addLayout(category_row, 1)
    rail = QtWidgets.QVBoxLayout()
    rail.setSpacing(3)
    category_row.addLayout(rail)
    # Maya owns the dock size. Animate its inner viewport while leaving the icon rail anchored.
    if popup:
        category_row.addWidget(scroll, 1)
    else:
        column = QtWidgets.QVBoxLayout()
        column.setSpacing(0)
        scroll.setMinimumHeight(1)
        column.addWidget(scroll, 1)
        column.addStretch()
        category_row.addLayout(column, 1)
    contents = QtWidgets.QWidget()
    contents.setObjectName('categoryContents')
    scroll.setWidget(contents)
    stack = QtWidgets.QVBoxLayout(contents)
    stack.setContentsMargins(0, 0, 0, 4)
    stack.setSpacing(4)

    def reflow_palette(widget):
        # Propagate size hints in the animation frame, before Qt can compress
        # the existing rows into the previous frame's content height.
        parent = widget.parentWidget()
        while parent is not None and parent is not contents:
            layout = parent.layout()
            if layout is not None:
                layout.invalidate()
            parent.updateGeometry()
            parent = parent.parentWidget()
        if parent is None:
            return
        stack.invalidate()
        if hasattr(window, 'palette_height'):
            window.palette_height.follow_layout()

    window.reflow_palette = reflow_palette
    window.sections = {}
    window.category_buttons = {}
    legacy_categories={'align':'unwrap','pins':'unwrap','checker':'display','texel':'display','done':'display'}
    for old,new in legacy_categories.items():
        legacy_pin='uvStraightPinnedSection_'+old
        if cmds.optionVar(exists=legacy_pin):
            if cmds.optionVar(query=legacy_pin):cmds.optionVar(intValue=('uvStraightPinnedSection_'+new,1))
            cmds.optionVar(remove=legacy_pin)
    for key, title, expanded in SECTION_DEFINITIONS:
        section = CollapsibleSection(title, key, expanded)
        # Keep a direct owner reference: after Maya docks the tool,
        # QWidget.window() points to workspaceControl instead of ToolWindow.
        section.owner_window = window
        window.sections[key] = section
        stack.addWidget(section)
        icon = QtWidgets.QToolButton()
        icon.setObjectName('categoryIcon')
        icon.setIcon(category_icon(key))
        icon.setIconSize(QtCore.QSize(22, 22))
        icon.setFixedSize(32, 32)
        icon.setCheckable(True)
        icon.setToolTip(tooltip_label(title))
        icon.setAccessibleName(title.replace('&&', '&'))
        rail.addWidget(icon)
        window.category_buttons[key] = icon
    rail.addStretch()
    stack.addStretch()
    default_order = [item[0] for item in SECTION_DEFINITIONS]
    saved_order = (str(cmds.optionVar(query='uvStraightPinnedOrder')).split(',')
                   if cmds.optionVar(exists='uvStraightPinnedOrder') else [])
    saved_order=list(dict.fromkeys(legacy_categories.get(key,key) for key in saved_order))
    window.pinned_order = ([key for key in saved_order if key in default_order] +
                           [key for key in default_order if key not in saved_order])
    window.drag_source_key = None
    window.drag_target_index = None
    def apply_section_order(preview_order=None):
        requested_order = preview_order if preview_order is not None else window.pinned_order
        pinned = [key for key in requested_order
                  if window.sections[key].pin.isChecked()]
        active = ([window.active_category]
                  if getattr(window, 'active_category', '') in window.sections and
                  not window.sections[window.active_category].pin.isChecked() else [])
        order = pinned + active + [key for key in requested_order
                                   if key not in pinned and key not in active]
        for index, key in enumerate(order):
            stack.insertWidget(index, window.sections[key])
    window.apply_section_order = apply_section_order
    def reorder_pinned(source_key, target_index):
        pinned = [key for key in window.pinned_order
                  if window.sections[key].pin.isChecked()]
        if source_key not in pinned:
            return
        pinned.remove(source_key)
        target_index = max(0, min(int(target_index), len(pinned)))
        pinned.insert(target_index, source_key)
        window.pinned_order = pinned + [key for key in window.pinned_order
                                        if key not in pinned]
        cmds.optionVar(stringValue=('uvStraightPinnedOrder',
                                    ','.join(window.pinned_order)))
        apply_section_order()
    window.reorder_pinned = reorder_pinned
    from uv_straight_section_drag import SectionDragOverlay
    window.section_drag = SectionDragOverlay(window, contents, stack)
    window.move_pinned_section = window.section_drag.move_section
    window.finish_section_drag = window.section_drag.finish
    def clear_menu_messages():
        navigator = getattr(window, 'hard_edge_navigation', None)
        if navigator is not None:
            navigator.clear()
        # Class identity can change when another palette reloads the UI modules.
        for label in window.findChildren(QtWidgets.QLabel):
            if any(base.__name__=='ResultLabel' for base in type(label).__mro__):
                label.setText('');label.hide()
        materials=getattr(window,'materials',None)
        for owner in (materials,getattr(materials,'textures',None)):
            status=getattr(owner,'status',None)
            if status is not None:status.setText('');status.hide()
        status=getattr(window,'packing_controls',{}).get('status')
        if status is not None:status.setText('');status.hide()
    window.clear_menu_messages=clear_menu_messages
    def select_category(key):
        key=legacy_categories.get(key,key)  # Existing shortcuts/preferences.
        changed = key != getattr(window, 'active_category', None)
        height = getattr(window, 'palette_height', None)
        outgoing = height.capture_outgoing() if changed and height is not None else None
        if changed:
            clear_menu_messages()
        window.section_drag.cancel()
        if key == 'packing' and hasattr(window, 'packing_refresh'):
            window.packing_refresh()
        if key == 'overlaps' and hasattr(window, 'overlap_refresh'):
            window.overlap_refresh()
        for name, section in window.sections.items():
            selected = name == key or section.pin.isChecked()
            section.setVisible(selected)
            section.header.blockSignals(True)
            section.header.setChecked(selected)
            section.header.blockSignals(False)
            section.set_expanded(selected, save=False)
            category = window.category_buttons[name]
            category.setChecked(selected)
            active = name == key
            if category.property('categoryActive') != active:
                category.setProperty('categoryActive', active)
                category.style().unpolish(category)
                category.style().polish(category)
                category.update()
        window.active_category = key
        cmds.optionVar(stringValue=('uvStraightActiveCategory', key))
        apply_section_order()
        import uv_straight_native as native
        native.ensure_viewport_colors()
        if height is not None:
            if changed:
                height.section_to_reveal = window.sections.get(key)
                if height.section_to_reveal is None:
                    scroll.verticalScrollBar().setValue(0)
            height.update_height(category_changed=changed, outgoing=outgoing)
            if changed:
                height.reveal_category()
    window.select_category = select_category
    def activate_category(key):
        select_category('' if window.active_category == key else key)

    for key, icon in window.category_buttons.items():
        window.sections[key].pin.toggled.connect(
            lambda checked=False: select_category(window.active_category))
        icon.clicked.connect(lambda checked=False, key=key: activate_category(key))
        window.sections[key].header.clicked.connect(lambda checked=False, key=key: activate_category(key))
    saved_category = cmds.optionVar(query='uvStraightActiveCategory') if cmds.optionVar(exists='uvStraightActiveCategory') else 'unwrap'
    select_category(saved_category if saved_category in window.sections or saved_category in ('',*legacy_categories) else 'unwrap')
    def unwrap_card(title, name):
        card = QtWidgets.QFrame(window)
        card.setObjectName(name)
        card.setProperty('displayCard', True)
        content = QtWidgets.QVBoxLayout(card)
        content.setContentsMargins(8, 8, 8, 9)
        content.setSpacing(CONTROL_SPACING)
        heading = QtWidgets.QLabel(title)
        heading.setObjectName('unwrapCardTitle')
        content.addWidget(heading)
        return card, content

    done_group, layout = unwrap_card("Done UVs", 'unwrapDoneGroup')
    from uv_straight_actions import register_button, remember
    window.shortcut_actions = {}
    def label(text):
        item = QtWidgets.QLabel(text)
        item.setWordWrap(True)
        layout.addWidget(item)
    def button(text, callback, target=None, color=None,compact=False):
        from uv_straight_icons import BUTTONS, ActionButton
        target = layout if target is None else target
        item = (ActionButton(text, BUTTONS[text], dark=bool(color))
                if text in BUTTONS and not compact else QtWidgets.QPushButton(text))
        action = register_button(window, text, callback)
        def perform():
            uv._run(callback)
            remember(action)
        def invoke():
            # Let Qt finish button delivery before Maya replaces UV/DG data.
            # Native Unfold may pump paint events while it is solving.
            from uv_straight_menu import after_menu_interaction
            feedback = getattr(item, 'display_feedback', None)
            # Let a quick tap paint its compression before a Maya command can
            # occupy the UI thread. Held clicks have already shown that frame.
            delay = 44 if feedback is not None and feedback.tapping() else 0
            after_menu_interaction(perform, palette=window if popup else None,
                                   delay=delay)
        item.clicked.connect(invoke)
        if color:
            item.setStyleSheet(item.styleSheet() + 'QPushButton { background: ' + color + '; color: #111820; font-weight: bold; }')
        target.addWidget(item)
        return item
    done_row = QtWidgets.QHBoxLayout()
    layout.addLayout(done_row)
    from uv_straight_icons import icon as action_icon
    mark_done = partial(uv.mark_done, True)
    mark_done_button = button("Mark Done UVs", mark_done, done_row, compact=True)
    window.shortcut_actions['done'] = mark_done
    mark_done_button.setToolTip(
        'Mark selected meshes as done. Show Done displays them in green. The mark is saved in the scene.')
    clear_done_button = button('Clear Done', partial(uv.mark_done, False), done_row, compact=True)
    clear_done_button.setToolTip(
        'Clear done marks and hide the yellow Originals highlight on selected meshes. This is saved with the scene.')
    import uv_straight_checker as checker
    checker_group=QtWidgets.QWidget(window)
    checker_group.setObjectName('displayCheckerGroup')
    layout=QtWidgets.QVBoxLayout(checker_group);layout.setContentsMargins(0,0,0,0);layout.setSpacing(CONTROL_SPACING)
    layout.setAlignment(QtCore.Qt.AlignTop)
    style_row = QtWidgets.QHBoxLayout()
    layout.addLayout(style_row)
    pattern_label = QtWidgets.QLabel('Pattern')
    pattern_label.setProperty('displayFieldLabel', True)
    style_row.addWidget(pattern_label)
    checker_style = DisplayComboBox()
    checker_style.setObjectName('checkerStyle')
    checker_style.setMinimumWidth(0)
    checker_style.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
    checker_style.setStyleSheet(DISPLAY_MENU_STYLE +
        'QComboBox#checkerStyle { padding-right: 17px; }'
        'QComboBox#checkerStyle::drop-down { width: 24px; }'
        'QComboBox#checkerStyle::down-arrow { image: none; }')
    checker_style.setIconSize(QtCore.QSize(15, 15))
    pattern_label.setBuddy(checker_style)
    style_row.addWidget(checker_style, 1)
    checker_style.setToolTip('Change the checker texture while preserving checker density.')
    def sync_checker_style(style):
        blocker = QtCore.QSignalBlocker(checker_style)
        checker_style.clear()
        for key,label in checker.styles():
            image=checker.style_texture(key)
            icon=QtGui.QIcon(str(image)) if image else category_icon('checker')
            checker_style.addItem(icon,label,key)
        checker_style.setCurrentIndex(checker_style.findData(style))
    window.checker_style_sync = sync_checker_style
    window.checker_style = checker_style
    checker.subscribe_style(sync_checker_style)
    sync_checker_style(checker.preferred_style())
    def change_checker_style(*unused):
        uv._run(lambda: checker.set_style(checker_style.currentData()))
        sync_checker_style(checker.preferred_style())
    checker_style.currentIndexChanged.connect(change_checker_style)
    checker_add=QtWidgets.QPushButton('+');checker_add.setObjectName('checkerAddTexture')
    checker_add.setFixedWidth(28);checker_add.setToolTip('Add a custom texture to the checker library')
    style_row.addWidget(checker_add)
    def add_checker_texture(path):
        style=checker.add_texture(path)
        checker.set_style(style)
        sync_checker_style(style)
        return style
    def choose_checker_texture():
        path,_=QtWidgets.QFileDialog.getOpenFileName(window,'Add Checker','',
            'Textures (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.tga *.exr *.hdr);;All files (*)')
        if path:uv._run(lambda:add_checker_texture(path))
    checker_add.clicked.connect(choose_checker_texture)
    window.add_checker_texture=add_checker_texture
    window.checker_add_button=checker_add
    checker_row = QtWidgets.QHBoxLayout()
    layout.addLayout(checker_row)
    tiling_label = QtWidgets.QLabel('Tiling')
    tiling_label.setProperty('displayFieldLabel', True)
    tiling_label.setMinimumWidth(pattern_label.sizeHint().width())
    checker_row.addWidget(tiling_label)
    tiles = QtWidgets.QDoubleSpinBox()
    tiles.setAccessibleName('Checker tiling')
    tiling_label.setBuddy(tiles)
    tiles.setRange(1.,4096.)
    tiles.setDecimals(1)
    tiles.setValue(16.)
    tiles.setFixedWidth(64)
    checker_row.addWidget(tiles)

    def set_tiles():
        uv._run(lambda: checker.resize(tiles=tiles.value()))
    tiles.editingFinished.connect(set_tiles)
    def step_tiles(factor):
        tiles.setValue(min(4096.,max(1.,tiles.value()*factor)))
        checker.resize(tiles=tiles.value())
    button('÷2', partial(step_tiles,.5), checker_row)
    button('×2', partial(step_tiles,2.), checker_row)
    checker_buttons = QtWidgets.QHBoxLayout()
    layout.addLayout(checker_buttons)
    button('Apply Checker', lambda: checker.apply(tiles.value(), checker_style.currentData()), checker_buttons,compact=True)
    button('Remove Checker', checker.remove, checker_buttons,compact=True)
    pins_group, pins_layout = unwrap_card('Manual Pins', 'unwrapPinsGroup')
    layout = pins_layout
    # The wheel handler and unwrap actions still share the saved angle value.
    # It has no visible control in the compact Pins section.
    angle = QtWidgets.QDoubleSpinBox(window)
    angle.setRange(0.0, 45.0)
    angle.setDecimals(1)
    angle.setSingleStep(5.0)
    angle.setSuffix('°')
    angle.setValue(cmds.optionVar(query='uvStraightAutoAngle') if cmds.optionVar(exists='uvStraightAutoAngle') else 15.)
    angle.valueChanged.connect(lambda value: cmds.optionVar(floatValue=('uvStraightAutoAngle', value)))
    angle.hide()
    wheel_feedback = QtWidgets.QLabel('UV Editor: Shift + wheel = Auto H/V angle ±1° on selected shells')
    wheel_feedback.setWordWrap(True)
    # Kept as a hidden message target for the wheel/keymap handlers.
    wheel_feedback.setParent(window)
    wheel_feedback.hide()
    import importlib
    import uv_straight_wheel
    importlib.reload(uv_straight_wheel)
    window.wheel_feedback = wheel_feedback
    import uv_straight_keymaps as keymaps
    importlib.reload(keymaps)
    wheel_feedback.setText('UV Editor: ' + keymaps.text('wheel') + ' = Auto H/V angle ±1°')
    window.angle_wheel = uv_straight_wheel.bind_palette(window, angle, wheel_feedback)
    layout = window.sections['unwrap'].content
    unwrap_rows = [QtWidgets.QHBoxLayout() for _ in range(4)]
    for row in unwrap_rows:layout.addLayout(row)
    quads_button = button('Straighten Quads',
                          lambda: uv.quick_straighten_quads('H', angle.value()), unwrap_rows[0])
    # Short caption fits the half-width button at the shared 11 px; shortcuts keep the full name.
    quads_button.setText('Straighten')
    quads_button.setAccessibleName('Straighten Quads')
    quads_button.setToolTip(
        'Straighten selected quad grids and suitable strips with triangles or n-gons.\nStrips preserve UV area and receive H/V guides along their long sides.\nStrips then run constrained Unfold; quad grids do not.')
    orient_button = button('Orient Shells', uv.orient_selected_shells, unwrap_rows[1])
    orient_button.setToolTip(
        'Rotate the whole shell to the nearest U or V axis, preserving shape and scale.\nTwo selected UV points define a line; larger selections use selected boundary directions.\nRotation is at most 45 degrees. A single selected UV uses the shell boundary.')
    layout = window.sections['unwrap'].content
    resolution = int(cmds.optionVar(query='uvStraightPackResolution')) if cmds.optionVar(exists='uvStraightPackResolution') else 2048
    spacing = int(cmds.optionVar(query='uvStraightPackSpacing')) if cmds.optionVar(exists='uvStraightPackSpacing') else 40
    unwrap_button = button('Unwrap Mesh',
                           lambda: uv.unwrap_from_edges(angle.value(), resolution=resolution, spacing_px=spacing), unwrap_rows[0])
    unwrap_rows[0].insertWidget(0,unwrap_button)
    unwrap_button.setProperty('palettePrimary', True)
    unwrap_button.setToolTip(
        'Preserve existing UV seams, cut selected and hard edges, Unfold without pins, then Orient Shells and pack.\nH/V pins are not assigned automatically. Existing pins are removed.')
    unfold_button = button('Unfold', uv.unfold, unwrap_rows[1])
    unfold_button.setToolTip('Unfold the selection. Right after Shift + wheel pins, Unfold affects the entire shell.')
    unwrap_rows[1].insertWidget(0,unfold_button)
    cut_button = button('Cut', uv.cut_edges, unwrap_rows[1])
    cut_button.setToolTip('Cut UVs along the selected edges. UVs stay in place, H/V pins are kept.')
    sew_button = button('Sew', uv.sew_edges, unwrap_rows[1])
    sew_button.setToolTip('Sew the selected UV seams. The smaller shell moves to the larger one, H/V pins are kept.')
    relax_group=QtWidgets.QWidget();relax_group.setObjectName('relaxAxisGroup')
    relax_row=QtWidgets.QHBoxLayout(relax_group);relax_row.setContentsMargins(0,0,0,0);relax_row.setSpacing(0)
    unwrap_rows[2].addWidget(relax_group)
    relax_button=button('Relax', uv.relax, relax_row,compact=True)
    from uv_straight_icons import icon as vector_icon
    relax_button.setIcon(vector_icon('relax'));relax_button.setIconSize(QtCore.QSize(18,18))
    relax_button.setToolTip('Reduce distortion in the selection. Right after Shift + wheel pins, Relax affects the entire shell.')
    window.relax_axis_buttons={}
    for axis in ('H','V'):
        axis_button=button('Relax '+axis,partial(uv.relax_axis,axis),relax_row,compact=True)
        axis_button.setText(axis);axis_button.setObjectName('relaxAxis'+axis);axis_button.setFixedWidth(23)
        axis_button.setToolTip('Relax selected UVs only along '+('U (horizontal)' if axis=='H' else 'V (vertical)')+
                              '. The other coordinate stays fixed. Right after Shift + wheel pins, the entire shell changes; otherwise only selected UVs do.')
        window.relax_axis_buttons[axis]=axis_button
    relax_row.setStretch(0,1)
    for index in range(relax_row.count()):
        control=relax_row.itemAt(index).widget();control.setFixedHeight(26)

        control.setStyleSheet('QPushButton { padding: 0 2px; min-height: 26px; max-height: 26px; border-radius: 8px; }')
        control.setSizePolicy(QtWidgets.QSizePolicy.MinimumExpanding if index==0 else QtWidgets.QSizePolicy.Fixed,
                              QtWidgets.QSizePolicy.Fixed)
    window.relax_group=relax_group
    import uv_straight_move_overlaps as overlaps
    # Refresh before Unwrap binds rotation helpers from an older Maya session.
    importlib.reload(overlaps)
    flip_group=QtWidgets.QWidget();flip_group.setObjectName('unwrapFlipGroup')
    flip_row=QtWidgets.QHBoxLayout(flip_group);flip_row.setContentsMargins(0,0,0,0);flip_row.setSpacing(3)
    unwrap_rows[3].addWidget(flip_group);window.unwrap_flip_buttons={}
    for axis in ('U','V'):
        control=button(axis,partial(overlaps.flip,axis),flip_row,compact=True)
        control.setIcon(vector_icon('flip_'+axis.lower()));control.setIconSize(QtCore.QSize(18,18))
        control.setToolTip('Flip each selected shell along '+axis+' around its center.')
        control.setMinimumWidth(0);control.setFixedHeight(26);control.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
        control.setStyleSheet('QPushButton { padding: 0 3px; border-radius: 8px; }')
        flip_row.setStretch(flip_row.count()-1,1);window.unwrap_flip_buttons[axis]=control
    rotation_group=QtWidgets.QWidget();rotation_group.setObjectName('unwrapRotationGroup')
    rotation_row=QtWidgets.QHBoxLayout(rotation_group);rotation_row.setContentsMargins(0,0,0,0);rotation_row.setSpacing(3)
    unwrap_rows[3].addWidget(rotation_group)
    rotation_angle=CompactDensitySpinBox();rotation_angle.setObjectName('shellRotationAngle')
    rotation_angle.setRange(0.,360.);rotation_angle.setDecimals(1);rotation_angle.setSingleStep(15.)
    rotation_angle.setSuffix('°');rotation_angle.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
    rotation_angle.setAlignment(QtCore.Qt.AlignCenter);rotation_angle.setValue(overlaps.rotation_angle())
    rotation_angle.setMinimumWidth(0);rotation_angle.setFixedHeight(26)
    rotation_angle.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
    rotation_angle.setToolTip('Shared rotation angle for selected shells about their combined UV-vertex center.')
    rotation_angle.valueChanged.connect(overlaps.set_rotation_angle);rotation_row.addWidget(rotation_angle,1)
    window.shell_rotation_angle=rotation_angle;window.shell_rotation_buttons={}
    for action,sign,title in (('rotate_ccw',1,'Rotate Counterclockwise'),('rotate_cw',-1,'Rotate Clockwise')):
        control=button(title,lambda sign=sign:overlaps.rotate_selected_shells(sign*overlaps.rotation_angle()),rotation_row,compact=True)
        control.setText('');control.setIcon(vector_icon(action));control.setIconSize(QtCore.QSize(22,22))
        control.setFixedSize(26,26);control.setStyleSheet('QPushButton { padding: 0; border-radius: 8px; }')
        control.setToolTip(('Counterclockwise' if sign>0 else 'Clockwise')+' by the specified angle around the combined UV-vertex center of the selected shells.')
        window.shell_rotation_buttons[action]=control
    rotation_row.insertWidget(0,window.shell_rotation_buttons['rotate_ccw'])
    def edit_rotation_angle():
        value,accepted=QtWidgets.QInputDialog.getDouble(window,'Rotation Angle','Angle (°)',overlaps.rotation_angle(),0.,360.,1)
        if accepted:rotation_angle.setValue(value)
    window.shortcut_actions['rotate_angle']=edit_rotation_angle
    window.shortcut_actions['rotate_shells']=window.shortcut_actions['rotate_cw']
    window.shortcut_actions['flip_shells']=partial(overlaps.flip,'U')
    from uv_straight_stack_ui import StackController
    window.stack_shells=StackController(window,layout,button_layout=unwrap_rows[2])
    window.shortcut_actions['stack_shells']=window.stack_shells.start_or_cancel
    from uv_straight_match_ui import MatchController
    window.match_uvs=MatchController(window,layout)
    window.shortcut_actions['match_uvs']=window.match_uvs.start_or_cancel
    # Group the existing controls without replacing their actions/controllers.
    layout = window.sections['unwrap'].content
    shape_group, shape_layout = unwrap_card('Shape', 'unwrapShapeGroup')
    shape_grid=QtWidgets.QGridLayout();shape_grid.setSpacing(CONTROL_SPACING)
    shape_grid.setColumnStretch(0,1);shape_grid.setColumnStretch(1,1)
    shape_layout.addLayout(shape_grid)
    for control,row,column in ((unfold_button,0,0),(relax_group,0,1),
                               (cut_button,1,0),(sew_button,1,1),
                               (quads_button,2,0),(orient_button,2,1)):
        shape_grid.addWidget(control,row,column)
    transform_group, transform_layout = unwrap_card('Transform', 'unwrapTransformGroup')
    transform_row=QtWidgets.QHBoxLayout();transform_row.setSpacing(CONTROL_SPACING)
    transform_layout.addLayout(transform_row)
    flip_group.setFixedWidth(UNWRAP_LEFT_WIDTH)
    transform_row.addWidget(flip_group);transform_row.addWidget(rotation_group,1)
    utilities=QtWidgets.QWidget(window);utilities.setObjectName('unwrapUtilitiesGroup')
    utilities_row=QtWidgets.QHBoxLayout(utilities)
    utilities_row.setContentsMargins(0,0,0,0);utilities_row.setSpacing(CONTROL_SPACING)
    utilities_row.addWidget(window.stack_shells.button,1)
    utilities_row.addWidget(window.match_uvs.button,1)
    for control in (window.stack_shells.button,window.match_uvs.button):
        control.setMinimumWidth(0)
        control.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
    # All controls have new owners before the empty old row layouts are removed.
    for row in unwrap_rows:
        layout.removeItem(row)
    layout.insertWidget(0,unwrap_button)
    layout.insertWidget(1,shape_group)
    layout.insertWidget(2,transform_group)
    shape_layout.addWidget(utilities)
    for row in unwrap_rows:row.deleteLater()
    unwrap_section = window.sections['unwrap']
    unwrap_section.setStyleSheet(DISPLAY_STYLE + DISPLAY_MENU_STYLE + UNWRAP_A1_STYLE)
    unwrap_section.content.setContentsMargins(6, 6, 6, 8)
    unwrap_section.content.setSpacing(8)

    def style_unwrap_button(control, action=None, shape=False, corners=''):
        if hasattr(control, 'icon_action') or shape:
            action = action or control.icon_action
            control.unwrap_paint = PaletteActionPaint(control)
            control.installEventFilter(control.unwrap_paint)
        if action is not None:
            control.setIcon(vector_icon(action))
            control.setIconSize(QtCore.QSize(20, 20) if shape else QtCore.QSize(16, 16))
        font = control.font()
        font.setPixelSize(12)
        control.setFont(font)
        height = 28 if action == 'mesh' else 32 if shape or corners else 29
        # Shape buttons keep icons and captions in two straight columns.
        control.setProperty('leadingPaletteIcon', shape)
        padding = 'padding: 0 3px 0 33px; text-align: left;' if shape else 'padding: 0;' if corners else 'padding: 0 3px;'
        control.setStyleSheet(f'QPushButton {{ {padding} min-height: {height - 2}px;'
                              f' max-height: {height - 2}px; {corners} }}')
        control.setFixedHeight(height)
        control.update()
    for control,action in ((unwrap_button,None),(unfold_button,'task_unfold'),
            (cut_button,'task_cut'),(sew_button,'task_sew'),
            (quads_button,'task_quad'),(orient_button,'task_orient'),
            (relax_button,'task_relax'),(window.stack_shells.button,'task_stack'),
            (window.match_uvs.button,'task_transfer')):
        style_unwrap_button(control,action,shape=control is not unwrap_button,
                            corners='border-top-right-radius: 0; border-bottom-right-radius: 0;' if control is relax_button else '')
    # One-word captions keep the columns short; the full names stay in the tooltips and shortcuts.
    orient_button.setText('Orient')
    for control,name in ((quads_button,'Straighten Quads'),(orient_button,'Orient Shells'),
                         (window.stack_shells.button,'Stack Shells'),(window.match_uvs.button,'Transfer UVs')):
        control.setAccessibleName(name)
        control.setToolTip(name+'\n'+control.toolTip())
    relax_group.setFixedHeight(32);flip_group.setFixedHeight(29);rotation_group.setFixedHeight(29)
    for axis, control in window.relax_axis_buttons.items():
        # H and V continue the Relax button: square corners and a hairline between the parts.
        style_unwrap_button(control,corners='border-left-color: #242424; border-top-left-radius: 0; border-bottom-left-radius: 0;'
                            +(' border-top-right-radius: 0; border-bottom-right-radius: 0;' if axis=='H' else ''))
        control.setFixedWidth(21)
        control.setAccessibleName('Relax along ' + axis)
    # The original rows ignore minimum sizes. The Shape grid must reserve
    # room for all three Relax controls after their final styling.
    relax_button.ensurePolished()
    # The hint counts the icon on top of its padding and would push the columns apart.
    relax_button.setMinimumWidth(38 + relax_button.fontMetrics().horizontalAdvance(relax_button.text()))
    relax_row.invalidate()
    relax_group.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
    relax_group.setMinimumWidth(relax_row.minimumSize().width())
    # The grid can allocate more room to Relax without widening the whole section.
    for control in (unfold_button, cut_button, sew_button, quads_button, orient_button):
        control.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
    for axis,control in window.unwrap_flip_buttons.items():style_unwrap_button(control,'task_flip_'+axis.lower())
    for action,control in window.shell_rotation_buttons.items():
        style_unwrap_button(control,'task_'+action);control.setFixedWidth(UNWRAP_SIDE_WIDTH)
    rotation_angle.setFixedHeight(29)
    rotation_angle.setMinimumWidth(rotation_angle.fontMetrics().horizontalAdvance('360.0°') + 10)
    rotation_angle.setStyleSheet('QDoubleSpinBox { padding: 0 2px; }')
    packing_section = window.sections['packing']
    packing_section.setStyleSheet(DISPLAY_STYLE + DISPLAY_MENU_STYLE + PACKING_STYLE)
    layout = packing_section.content
    layout.setSpacing(8)
    from uv_straight_pack_ui import PowerOfTwoSpinBox, build_packing_controls
    build_packing_controls(window, layout, button)
    display_section = window.sections['display']
    display_section.setStyleSheet(DISPLAY_STYLE + DISPLAY_MENU_STYLE)
    display_layout = display_section.content
    display_layout.setSpacing(9)
    quick_switches = QtWidgets.QHBoxLayout()
    quick_switches.setSpacing(5)
    display_layout.addLayout(quick_switches)

    def display_card(name):
        card = QtWidgets.QFrame()
        card.setObjectName(name)
        card.setProperty('displayCard', True)
        card_layout = QtWidgets.QVBoxLayout(card)
        card_layout.setContentsMargins(9, 8, 9, 10)
        card_layout.setSpacing(6)
        body = DisplayCardBody(card)
        body_layout = QtWidgets.QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(6)
        display_layout.addWidget(card)
        return card_layout, body, body_layout

    distortion_layout, distortion_body, distortion_controls = display_card('displayDistortionCard')
    texel_layout, texel_body, texel_controls = display_card('displayTexelCard')
    checker_layout, checker_body, checker_controls = display_card('displayCheckerCard')
    import uv_straight_native as native
    if not _startup_defaults_applied:
        _startup_defaults_applied = True
        if not cmds.optionVar(exists='uvStraightSmallShellPixels'):
            cmds.optionVar(floatValue=('uvStraightSmallShellPixels', 1.))
        if not cmds.optionVar(exists='uvStraightChecksResolution'):
            cmds.optionVar(intValue=('uvStraightChecksResolution', 4096))
        if not cmds.about(batch=True):
            pins_enabled = (bool(cmds.optionVar(query='uvStraightShowPins'))
                            if cmds.optionVar(exists='uvStraightShowPins') else True)
            try:
                native.enable(open_uv_editor=False, pins_enabled=pins_enabled)
            except (RuntimeError, ValueError) as error:
                cmds.warning('ShellShifter: could not start pin display: ' + str(error))
    wireframe_toggle = DisplaySwitch('Wireframe', chip=True)
    wireframe_toggle.setObjectName('wireframeToggle')
    wireframe_toggle.setToolTip('Show or hide wireframe on selected shaded meshes in 3D views.\nUVs, selection and preview colors are preserved.')
    wireframe_toggle.setChecked(native.wireframe_visible())
    quick_switches.addWidget(wireframe_toggle, 8)
    native_toggle = DisplaySwitch('Pins', chip=True)
    native_toggle.setObjectName('showPinsToggle')
    native_toggle.setToolTip('Show H/V pins in the UV Editor.')
    native_toggle.setChecked(native.status().get('pins_enabled', False))
    quick_switches.addWidget(native_toggle, 5)
    distortion_toggle = DisplaySwitch('Distortion')
    distortion_toggle.setObjectName('distortionToggle')
    distortion_toggle.setToolTip('Show distortion in real time on selected visible objects and on objects marked with Apply Distortion. The UV Editor shows selected meshes or shells.')
    distortion_toggle.setChecked(bool(cmds.optionVar(query='uvStraightDistortion'))
                                 if cmds.optionVar(exists='uvStraightDistortion') else False)
    distortion_layout.addWidget(distortion_toggle)
    finished_toggle = DisplaySwitch("Done UVs", chip=True)
    finished_toggle.setObjectName('finishedUnwrapMeshesToggle')
    finished_toggle.setToolTip('Show green completion colors on marked meshes. Turning this off keeps their marks.')
    quick_switches.addWidget(finished_toggle, 8)
    texel_toggle = DisplaySwitch('Texel density')
    texel_toggle.setObjectName('displayTexelToggle')
    texel_toggle.setToolTip('Show texel colors previously assigned using Show Color.')
    texel_layout.addWidget(texel_toggle)
    checker_toggle = DisplaySwitch('Checker')
    checker_toggle.setObjectName('displayCheckerToggle')
    window.checker_toggle = checker_toggle
    checker_toggle.setToolTip('Show checker textures. Switching on also applies the checker to the selected meshes.')
    checker_layout.addWidget(checker_toggle)


    distortion_legend = DistortionScale()
    distortion_legend.setObjectName('distortionLegend')
    distortion_layout.addWidget(distortion_body)
    distortion_controls.addWidget(distortion_legend)
    distortion_range = distortion_legend
    distortion_range.setValue(float(cmds.optionVar(query='uvStraightDistortionRange'))
                              if cmds.optionVar(exists='uvStraightDistortionRange') else 2.)
    window.distortion_scale=distortion_range
    distortion_buttons = QtWidgets.QHBoxLayout()
    distortion_controls.addLayout(distortion_buttons)
    button('Apply Distortion', native.apply_distortion, distortion_buttons, compact=True).setToolTip(
        'Keep distortion on the selected meshes after they are deselected and turn the display on.')
    button('Remove Distortion', native.remove_distortion, distortion_buttons, compact=True).setToolTip(
        'Stop keeping distortion on the selected meshes. Selected meshes still show it while selected.')
    native_status = QtWidgets.QLabel('Native annotations are off')
    native_status.setWordWrap(True)
    native_status.setParent(window)
    native_status.hide()
    def toggle_wireframe(checked):
        try:
            native.set_wireframe(checked)
        except (RuntimeError, ValueError) as error:
            blocker = QtCore.QSignalBlocker(wireframe_toggle)
            wireframe_toggle.setChecked(native.wireframe_visible())
            del blocker
            native_status.setText(str(error))
    wireframe_toggle.toggled.connect(toggle_wireframe)
    def native_state():
        state = native.status()
        if state.get('error'):
            native_status.setText('Native annotations: ' + state['error'])
        elif state.get('draw_error'):
            native_status.setText('UV drawing error: ' + state['draw_error'])
        elif state.get('enabled') and not state.get('uv_panels'):
            native_status.setText('Open Maya UV Editor to show native colors')
        elif (state.get('enabled') and not state.get('selected_mark_groups') and
              not state.get('distortion_enabled')):
            native_status.setText('Select a mesh with H/V marks')
        elif state.get('draw_calls', 0):
            native_status.setText('Colors are drawing in the native UV Editor')
        elif state.get('uv_calls', 0):
            native_status.setText('UV drawing callback reached; waiting for visible pass')
        elif state.get('can_draw_calls', 0):
            native_status.setText('UV helper detected; waiting for editor redraw')
        elif state['enabled']:
            if not state.get('uv_panels'):
                native_status.setText('Open Maya UV Editor to show native colors')
            elif not state.get('selected_mark_groups') and not state.get('distortion_enabled'):
                native_status.setText('Select a mesh with H/V marks')
            else:
                native_status.setText('Waiting for UV Editor drawing')
        else:
            native_status.setText('Native annotations are off')
    def set_pins_display(checked):
        native.set_pins(checked)
        cmds.optionVar(intValue=('uvStraightShowPins', int(checked)))

    def toggle_native(checked):
        try:
            set_pins_display(checked)
        except Exception as error:
            native_toggle.blockSignals(True)
            native_toggle.setChecked(False)
            native_toggle.blockSignals(False)
            native_status.setText(str(error))
            return
        native_state()
    native_toggle.toggled.connect(toggle_native)
    def update_distortion(*unused):
        try:
            native.set_distortion(distortion_toggle.isChecked(), distortion_range.value())
        except (RuntimeError, ValueError) as error:
            native_status.setText(str(error))
    def update_intensity(value):
        try:
            state=native.display_state()
            if abs(state['distortion_range']-value)>1e-6:
                native.set_distortion(state['distortion_enabled'], value)
        except (RuntimeError, ValueError) as error:
            native_status.setText(str(error))
    distortion_toggle.toggled.connect(update_distortion)
    intensity_timer=QtCore.QTimer(window);intensity_timer.setSingleShot(True);intensity_timer.setInterval(40)
    intensity_timer.timeout.connect(lambda:update_intensity(distortion_range.value()))
    def queue_intensity(*unused):
        if not intensity_timer.isActive():intensity_timer.start()
    def commit_intensity():
        intensity_timer.stop();update_intensity(distortion_range.value())
    distortion_range.valueChanged.connect(queue_intensity)
    distortion_range.sliderReleased.connect(commit_intensity)
    if distortion_toggle.isChecked() and not native.status().get('enabled'):
        update_distortion()
    window.display_controls = DisplayControls(window, native_toggle,
                                               distortion_toggle, distortion_range, wireframe_toggle,
                                               finished_toggle, intensity_timer, distortion_body)

    def toggle_finished(visible):
        uv._run(partial(uv.set_finished_unwrap_visible, visible))
        window.display_controls.refresh_finished()

    finished_toggle.toggled.connect(toggle_finished)
    from uv_straight_colors import finished_visible
    window.shortcut_actions['scene_colors'] = lambda: uv.set_finished_unwrap_visible(not finished_visible())
    if not popup:
        window.status_timer = QtCore.QTimer(window)
        window.status_timer.setInterval(1000)
        window.status_timer.timeout.connect(native_state)
        window.status_timer.start()
    native_state()
    layout = pins_layout
    pin_axis_row = QtWidgets.QHBoxLayout()
    pin_axis_row.setSpacing(6)
    layout.addLayout(pin_axis_row)
    unpin_button=button('Unpin',uv.unpin,pin_axis_row)
    unpin_button.setToolTip('Remove pins from the selection.')
    unpin_button.setMinimumWidth(0)
    unpin_button.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
    style_unwrap_button(unpin_button,'task_unpin')
    pin_axis_row.setStretch(0,14)
    # Manual pins act once on the selected UVs or edges.
    for axis, side in (('H', 'horizontally'), ('V', 'vertically')):
        manual_button = button(axis + ' pin', partial(uv.mark, axis), pin_axis_row, compact=True)
        manual_button.setToolTip('Pin the selected UV points or edges ' + side + '.\nTwo points per shell pin the shortest UV path between them.')
        manual_button.setIcon(pin_axis_icon(axis))
        manual_button.setIconSize(QtCore.QSize(10, 10))
        manual_button.setFixedHeight(29)
        manual_button.setMinimumWidth(0)
        manual_button.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
        pin_axis_row.addWidget(manual_button, 10)
    layout.addSpacing(4)
    auto_heading = QtWidgets.QLabel('Auto Pins')
    auto_heading.setObjectName('unwrapCardTitle')
    layout.addWidget(auto_heading)
    # Auto pins stay toggles for edge clicks; one split button H | Auto H/V | V.
    auto_pin_row = QtWidgets.QHBoxLayout()
    auto_pin_row.setSpacing(0)
    layout.addLayout(auto_pin_row)
    split_corners = {'H': 'border-top-right-radius: 0; border-bottom-right-radius: 0;',
                     'Auto': 'border-left-color: #242424; border-radius: 0;',
                     'V': 'border-left-color: #242424; border-top-left-radius: 0; border-bottom-left-radius: 0;'}
    window.pin_axis_buttons = {}
    for axis in ('H', 'V'):
        axis_button = QtWidgets.QPushButton(axis)
        axis_button.setObjectName('pinAxis' + axis)
        axis_button.setCheckable(True)
        axis_button.setToolTip(
            'Click an edge to toggle pins.\nH/V: choose axis. Both: auto. Neither: off.\nShift + wheel: pin by angle.')
        selected = ('background: #563a24; color: ' + COLORS['H'] + '; border-color: ' + COLORS['H']
                    if axis == 'H' else 'background: #3b526e; color: #eeeeee; border-color: #678ab6')
        axis_button.setStyleSheet('QPushButton { padding: 0; ' + split_corners[axis] + ' }'
                                  ' QPushButton:checked {' + selected + ';}')
        axis_button.setFixedHeight(29)
        axis_button.setFixedWidth(44)
        segment_icon = pin_axis_icon(axis)
        axis_button.setIcon(segment_icon)
        axis_button.setIconSize(QtCore.QSize(10, 10))
        # An active pin is already tinted in its color, so the segment steps aside.
        axis_button.toggled.connect(lambda checked, control=axis_button, icon=segment_icon:
                                    control.setIcon(QtGui.QIcon() if checked else icon))
        window.pin_axis_buttons[axis] = axis_button
    window.pin_auto_axes_button = QtWidgets.QPushButton('Auto H/V')
    window.pin_auto_axes_button.setObjectName('pinAxisAuto')
    window.pin_auto_axes_button.setCheckable(True)
    window.pin_auto_axes_button.setToolTip(
        'Infer the axis for edge clicks from the selected UV points.')
    window.pin_auto_axes_button.setFixedHeight(29)
    window.pin_auto_axes_button.setStyleSheet('QPushButton { ' + split_corners['Auto'] + ' }'
                                              ' QPushButton:checked { background: #354d70; border-color: #5072a1; }')
    for control in (window.pin_axis_buttons['H'], window.pin_auto_axes_button, window.pin_axis_buttons['V']):
        auto_pin_row.addWidget(control)
    auto_pin_row.setStretch(1, 1)
    pick_feedback = QtWidgets.QLabel(
        'Click an edge to add/remove it and save the start. Shift + click applies through the end.')
    pick_feedback.setWordWrap(True)
    # Retain the picker's feedback target without adding another visible row.
    pick_feedback.setParent(window)
    pick_feedback.hide()
    import uv_straight_pick
    importlib.reload(uv_straight_pick)
    window.pin_picker = uv_straight_pick.PinSegmentPicker(
        window, None, pick_feedback, window.pin_axis_buttons, window.pin_auto_axes_button)
    unwrap_section.content.addWidget(pins_group)
    texel_layout.addWidget(texel_body)
    layout = texel_controls
    import uv_straight_texel as texel
    importlib.reload(texel)
    saved_texel_resolution = (int(cmds.optionVar(query='uvStraightTexelResolution'))
                              if cmds.optionVar(exists='uvStraightTexelResolution') else 2048)

    def get_texel_density():
        density_value.setValue(texel.get_density(texel_resolution.value()))

    def set_texel_density():
        texel.set_density(density_value.value(), texel_resolution.value())
        window.texel_display.refresh()

    def build_texel_row(height=28, labels=True):
        row = QtWidgets.QGridLayout()
        row.setHorizontalSpacing(5)
        row.setVerticalSpacing(3)
        row.setColumnStretch(1, 1)
        map_label = QtWidgets.QLabel('Map size')
        map_label.setProperty('displayFieldLabel', True)
        if labels:
            row.addWidget(map_label, 0, 0)
        resolution = DisplayMapSizeSpinBox()
        map_label.setBuddy(resolution)
        resolution.setObjectName('texelMapSize')
        resolution.setFixedWidth(64)
        resolution.setValue(saved_texel_resolution)
        resolution.setFixedHeight(height)
        row.addWidget(resolution, 1, 0)

        segment = QtWidgets.QHBoxLayout()
        segment.setContentsMargins(0, 0, 0, 0)
        segment.setSpacing(3)
        row.addLayout(segment, 1, 1)
        get = button('Get', get_texel_density, segment)
        get.setToolTip('Get average texel density of selected shells, with equal weight per shell')
        value = CompactDensitySpinBox()
        value.setObjectName('texelDensityValue')
        value.setAccessibleName('Texel density value')
        value.setToolTip('Texel density in pixels per scene unit at the selected map size.')
        density_label = QtWidgets.QLabel('Texel density')
        density_label.setProperty('displayFieldLabel', True)
        density_label.setBuddy(value)
        if labels:
            row.addWidget(density_label, 0, 1)
        value.setRange(.0001, 1000000000.)
        value.setDecimals(4)
        value.setValue(500.)
        value.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
        value.setAlignment(QtCore.Qt.AlignCenter)
        value.setMinimumWidth(0)
        value.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
        value.setFixedHeight(height)
        segment.addWidget(value, 1)
        set_button = button('Set', set_texel_density, segment)
        set_button.setToolTip('Set the texel density of selected shells at the current Map Size.')
        for action in (get, set_button):
            action.setFixedSize(34, height)
        return row, resolution, value

    unwrap_row, texel_resolution, density_value = build_texel_row(29, labels=False)
    unwrap_row.setHorizontalSpacing(CONTROL_SPACING)
    texel_resolution.setFixedWidth(UNWRAP_LEFT_WIDTH)
    display_row, display_resolution, display_value = build_texel_row()
    transform_layout.addLayout(unwrap_row)
    unwrap_section.content.addWidget(done_group)
    texel_resolution.valueChanged.connect(display_resolution.setValue)
    display_resolution.valueChanged.connect(texel_resolution.setValue)
    density_value.valueChanged.connect(display_value.setValue)
    display_value.valueChanged.connect(density_value.setValue)
    saved_texel_resolution = texel_resolution.value()
    cmds.optionVar(intValue=('uvStraightTexelResolution', saved_texel_resolution))
    texel_resolution.valueChanged.connect(
        lambda value: cmds.optionVar(intValue=('uvStraightTexelResolution', value)))
    window.texel_resolution = texel_resolution
    window.texel_density_value = density_value
    texel_legend = TexelDensityScale();texel_legend.setObjectName('texelDensityContrast')
    window.texel_contrast=texel_legend
    layout.addWidget(texel_legend)
    texel_results = TexelResultReveal(window)
    from uv_straight_texel_ui import TexelDensityController
    window.texel_display = TexelDensityController(window, texel_resolution, texel_results.body, texel_legend)
    texel_results.sync_rows()
    window.texel_display.model.changed.connect(texel_results.sync_rows)
    texel_buttons = QtWidgets.QHBoxLayout()
    layout.addLayout(texel_buttons)
    analyse_button = button('Show Color', window.texel_display.analyse, texel_buttons, compact=True)
    analyse_button.setIcon(texel_color_icon())
    analyse_button.setIconSize(QtCore.QSize(13, 13))
    analyse_button.setToolTip(
        'Show texel density on selected meshes. Colors and groups update after UV edits, geometry changes and Undo/Redo until Clear Color is clicked.')
    clear_color = button('Clear Color', partial(texel_results.clear, window.texel_display.clear),
                         texel_buttons, compact=True)
    clear_color.setToolTip('Clear texel-density colors from the viewport.')
    clear_color.setIcon(action_icon('clear'))
    clear_color.setIconSize(QtCore.QSize(15, 15))
    texel_buttons.setStretch(0, 1)
    texel_buttons.setStretch(1, 1)
    layout.addWidget(texel_results)
    divider = QtWidgets.QFrame()
    divider.setFixedHeight(1)
    divider.setProperty('displayDivider', True)
    layout.addWidget(divider)
    layout.addLayout(display_row)
    import uv_straight_texel as texel_preview
    texel_toggle.setChecked(texel_preview.visible())
    checker_toggle.setChecked(checker.visible())

    def show_texel(checked):
        texel_preview.set_visible(checked)
        model = window.texel_display.model
        if checked and model.active:
            texel_preview.show(model.groups, model.contrast)

    texel_toggle.clicked[bool].connect(show_texel)
    def show_checker(checked):
        with uv._undo('ShellShifter Checker Visibility'):  # One click is one step.
            checker.set_visible(checked)
            # Switching on checkers the selected meshes right away, like Apply Checker.
            if checked and cmds.ls(selection=True, objectsOnly=True, dag=True, type='mesh', noIntermediate=True):
                checker.apply(tiles.value(), checker_style.currentData())

    checker_toggle.clicked[bool].connect(lambda checked: uv._run(partial(show_checker, checked)))
    checker_layout.addWidget(checker_body)
    checker_controls.addWidget(checker_group)
    for toggle, body in ((distortion_toggle, distortion_body), (texel_toggle, texel_body),
                         (checker_toggle, checker_body)):
        toggle.toggled.connect(body.set_active)
        body.set_active(toggle.isChecked())
    for styled_section in (display_section, unwrap_section):
        for control in styled_section.findChildren(QtWidgets.QPushButton):
            DisplayButtonFeedback(control)
    for resolution_control in (display_resolution, texel_resolution):
        DisplayButtonFeedback(resolution_control.size_menu)
    DisplayButtonFeedback(window.category_buttons['display'])
    DisplayButtonFeedback(window.category_buttons['unwrap'])
    checks_section = window.sections['checks']
    checks_section.setStyleSheet(DISPLAY_STYLE + DISPLAY_MENU_STYLE)
    checks_section.content.setContentsMargins(6, 6, 6, 8)
    checks_section.content.setSpacing(5)
    geometry_card, layout = palette_card(checks_section, 'checksGeometry')
    layout.setContentsMargins(8, 6, 8, 7)
    layout.setSpacing(5)
    checks_section.content.addWidget(geometry_card)
    import uv_straight_check_ui
    importlib.reload(uv_straight_check_ui)
    from uv_straight_check_ui import ErrorCheckController, HardEdgeNavigator, ResultLabel
    import uv_straight_checks as checks
    importlib.reload(checks)
    checks_parameters = QtWidgets.QWidget()
    checks_parameters.setObjectName('uvCheckParameters')
    parameters_grid = QtWidgets.QGridLayout(checks_parameters)
    parameters_grid.setContentsMargins(0, 0, 0, 0)
    parameters_grid.setHorizontalSpacing(8)
    parameters_grid.setVerticalSpacing(4)
    parameters_grid.setColumnStretch(0, 1)
    parameters_grid.setColumnStretch(1, 1)
    parameters_grid.addWidget(QtWidgets.QLabel('Min feature size'), 0, 0)
    parameters_grid.addWidget(QtWidgets.QLabel('Map Size'), 0, 1)
    layout.addWidget(checks_parameters)
    minimum_pixels = QtWidgets.QDoubleSpinBox()
    minimum_pixels.setObjectName('uvCheckMinimumPixels')
    minimum_pixels.setAccessibleName('Minimum feature size in pixels')
    minimum_pixels.setRange(.01, 4096.)
    minimum_pixels.setDecimals(2)
    minimum_pixels.setSingleStep(.5)
    minimum_pixels.setSuffix(' px')
    saved_minimum = (float(cmds.optionVar(query='uvStraightSmallShellPixels'))
                     if cmds.optionVar(exists='uvStraightSmallShellPixels') else 1.)
    minimum_pixels.setValue(saved_minimum)
    minimum_pixels.valueChanged.connect(
        lambda value: cmds.optionVar(floatValue=('uvStraightSmallShellPixels', value)))
    parameters_grid.addWidget(minimum_pixels, 1, 0)
    checks_resolution = PowerOfTwoSpinBox()
    checks_resolution.setObjectName('uvCheckMapSize')
    checks_resolution.setAccessibleName('UV checks map resolution')
    checks_resolution.setRange(512, 4096)
    checks_resolution.setKeyboardTracking(False)
    saved_checks_resolution = (
        int(cmds.optionVar(query='uvStraightChecksResolution'))
        if cmds.optionVar(exists='uvStraightChecksResolution') else saved_texel_resolution)
    checks_resolution.setValue(saved_checks_resolution)
    checks_resolution.valueChanged.connect(
        lambda value: cmds.optionVar(intValue=('uvStraightChecksResolution', value)))
    parameters_grid.addWidget(checks_resolution, 1, 1)
    window.checks_minimum_pixels = minimum_pixels
    window.checks_resolution = checks_resolution
    checks_status = ResultLabel()
    # Maya selection right after a find with results; the button fixes while it stays the same.
    small_fix = {'selection': None}
    def selected_items():
        return frozenset(cmds.ls(selection=True, long=True, flatten=True) or ())
    def arm_small_fix(selection=None):
        small_fix['selection'] = selection
        small_shell_button.setText('Fix Small / Thin Shells' if selection else 'Find Small / Thin Shells')
        small_shell_button.setProperty('palettePrimary', bool(selection))
        small_shell_button.style().unpolish(small_shell_button)
        small_shell_button.style().polish(small_shell_button)
        small_shell_button.setToolTip(
            'Scale each selected small/thin shell up by the smallest factor that brings it to the threshold. '
            'Pack UVs keeps that size. '
            'Changing the selection, Min feature size or Map Size returns Find.' if selection else
            'Select whole shells whose overall dimension or local polygon-strip width is below the threshold.')
        ui_language.refresh_hover(small_shell_button)
    def find_small_shells():
        if small_fix['selection'] is not None and small_fix['selection'] == selected_items():
            arm_small_fix()
            fixed, skipped = checks.fix_small_shells(minimum_pixels.value(), checks_resolution.value())
            text = ('Scaled {} shell{} up to {:.2f} px at {} px.'.format(
                        fixed, '' if fixed == 1 else 's', minimum_pixels.value(), checks_resolution.value())
                    if fixed else 'No small or thin shells below {:.2f} px at {} px.'.format(
                        minimum_pixels.value(), checks_resolution.value()))
            if skipped:
                text += ' · {} zero-area shell{} skipped.'.format(skipped, '' if skipped == 1 else 's')
            checks_status.setText(text)
            return
        arm_small_fix()
        found = checks.select_small_shells(minimum_pixels.value(),
                                           checks_resolution.value())
        if found:
            checks_status.setText(
                'Selected {} small/thin shell{} · limit {:.2f} px at {} px.'.format(
                    len(found), '' if len(found) == 1 else 's',
                    minimum_pixels.value(), checks_resolution.value()))
            arm_small_fix(selected_items())
        else:
            checks_status.setText(
                'No small or thin shells below {:.2f} px at {} px.'.format(
                    minimum_pixels.value(), checks_resolution.value()))
    small_shell_button = button('Find Small / Thin Shells', find_small_shells)
    arm_small_fix()
    def small_selection_changed(*unused):
        if small_fix['selection'] is not None and small_fix['selection'] != selected_items():
            arm_small_fix()
    import maya.api.OpenMaya as om
    small_selection_callback = om.MEventMessage.addEventCallback('SelectionChanged', small_selection_changed)
    window.destroyed.connect(lambda *unused: om.MMessage.removeCallback(small_selection_callback))
    for check_input in (minimum_pixels, checks_resolution):
        check_input.valueChanged.connect(lambda *unused: arm_small_fix())
    layout.addWidget(checks_status)
    zero_area_status = ResultLabel()
    def select_zero_area_shells():
        found = checks.select_zero_area_shells()
        if found:
            zero_area_status.setText('Selected {} zero-area shell{}.'.format(
                len(found), '' if len(found) == 1 else 's'))
        else:
            zero_area_status.setText('No zero-area shells found.')
    zero_area_button = button('Zero-Area Shells', select_zero_area_shells)
    zero_area_button.setToolTip(
        'Select whole UV shells collapsed to a line or point in the current UV set.')
    layout.addWidget(zero_area_status)
    hard_edge_status = ResultLabel()
    window.hard_edge_navigation = HardEdgeNavigator()
    def check_hard_edges():
        window.hard_edge_navigation.clear()
        hard_edge_status.setText('')
        found = checks.show_hard_edges_without_seams(select_edges=True)
        if not found:
            hard_edge_status.setText('No hard edges without UV cuts.')
        window.hard_edge_navigation.load(checks.hard_edge_loops(found))
        if hasattr(window, 'adjust_popup_size'):
            QtCore.QTimer.singleShot(0, window.adjust_popup_size)
    overlap_status = ResultLabel()
    def check_uv_overlaps():
        from uv_straight_move_overlaps import check_overlaps
        try:
            found = check_overlaps()
            overlap_status.setText('Overlapping shells selected: {}'.format(len(found)))
        except Exception as error:
            overlap_status.setText(str(error))
            raise
    hard_edge_button = button('Check Hard Edges', check_hard_edges)
    hard_edge_button.setToolTip(
        'Find and select all hard edges without UV cuts. Use the arrows to select and frame one edge loop at a time in the viewport.')
    layout.addWidget(hard_edge_status)
    layout.addWidget(window.hard_edge_navigation)
    overlap_card, layout = palette_card(checks_section, 'checksOverlaps', 'Overlaps')
    layout.itemAt(0).widget().setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
    layout.setContentsMargins(8, 6, 8, 7)
    layout.setSpacing(5)
    checks_section.content.addWidget(overlap_card)
    register_button(window,'Select Overlaps',check_uv_overlaps)
    layout.addWidget(overlap_status)
    window.error_checks = ErrorCheckController(window, layout)
    window.error_checks.button.setAccessibleName('Find Bad Overlaps')
    seam_status = ResultLabel()
    seam_status.setObjectName('butterflySeamResult')
    def fix_butterfly_overlaps():
        from uv_straight_uv_seams import fix_butterfly_overlaps as restore_seams
        try:
            result = restore_seams()
            seam_status.setText(
                ('Restored {} folded edge{} · {} border edges selected.'.format(
                    result.restored_edges, '' if result.restored_edges == 1 else 's',
                    result.selected_edges) if result.restored_edges else
                 'No sewn folds found · {} border edges selected.'.format(result.selected_edges)))
        except Exception as error:
            seam_status.setText(str(error))
            raise
        finally:
            if hasattr(window, 'adjust_popup_size'):
                QtCore.QTimer.singleShot(0, window.adjust_popup_size)
    seam_button = button('Fix Butterfly Overlaps', fix_butterfly_overlaps)
    seam_button.setText('Fix Butterfly')
    seam_button.setAccessibleName('Fix Butterfly Overlaps')
    seam_button.setObjectName('fixButterflyOverlaps')
    seam_button.setToolTip(
        'Restore sewn seams where neighboring UV faces fold onto the same side. Cut and select shell boundaries on selected meshes or fully selected shells. UVs stay in place; current UV sets are used. Supports Undo.')
    layout.addWidget(seam_status)
    sets_card, check_sets_layout = palette_card(checks_section, 'checksUVSets', 'UV Sets')
    check_sets_layout.itemAt(0).widget().setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
    check_sets_layout.setContentsMargins(8, 6, 8, 7)
    check_sets_layout.setSpacing(5)
    checks_section.content.addWidget(sets_card)
    move_section = window.sections['overlaps']
    # Move Overlaps "After" (approved 2026-12-11): Packing's flat language, cards split at 50%.
    move_section.setStyleSheet(DISPLAY_STYLE + PACKING_STYLE + """
        QToolButton#overlapMoveArrow, QToolButton#overlapShowOriginals {
            background: #4a4a4a; border: 1px solid #4a4a4a; border-top-color: #5c5c5c; border-bottom-color: #1a1a1a;
            border-radius: 8px; padding: 0;
        }
        QToolButton#overlapMoveArrow:hover, QToolButton#overlapShowOriginals:hover {
            background: #555555; border-color: #555555; border-top-color: #676767; border-bottom-color: #1a1a1a;
        }
        QToolButton#overlapMoveArrow:pressed, QToolButton#overlapShowOriginals:pressed { background: #3c3c3c; border-color: #3c3c3c; }
        QToolButton#overlapMoveArrow:focus, QToolButton#overlapShowOriginals:focus { border-color: #73a6eb; }
        QToolButton#overlapShowOriginals:checked { background: #574326; border-color: #9a7842; }
        QPushButton#overlapSelectTile:checked { background: #2c3645; color: #cfe2ff; border-color: #678ab6; }
        QLabel#overlapResult { background: #1d1d1d; border-radius: 5px; padding: 3px 5px; }
        QLabel#overlapOriginalValue {
            background: #242424; border: 1px solid #383838; border-radius: 9px; padding: 0 6px; color: #a4a4a4;
        }
        QLabel#overlapOriginalValue[hasOriginals="true"] { color: #e8ba78; border-color: #6b5433; }
    """)
    move_section.content.setContentsMargins(6, 6, 6, 9)
    move_section.content.setSpacing(6)
    selection_card, selection_layout = palette_card(move_section, 'overlapSelection', 'Selection')
    originals_card, originals_layout = palette_card(move_section, 'overlapOriginals')
    move_card, move_layout = palette_card(move_section, 'overlapTransform', 'Move & Flip')
    for card in (selection_card, originals_card, move_card):
        card.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
        move_section.content.addWidget(card)
    for card_layout in (move_layout, selection_layout):
        card_layout.itemAt(0).widget().setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
    move_pad = QtWidgets.QWidget()
    move_pad.setObjectName('overlapMovePad')
    move_row = QtWidgets.QHBoxLayout(move_pad)
    move_row.setContentsMargins(0, 0, 0, 0)
    move_row.setSpacing(CONTROL_SPACING)
    left_half = QtWidgets.QWidget()
    left_half.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
    left_controls = QtWidgets.QGridLayout(left_half)
    left_controls.setContentsMargins(0, 0, 0, 0)
    left_controls.setHorizontalSpacing(CONTROL_SPACING)
    left_controls.setVerticalSpacing(6)
    left_controls.setColumnStretch(1, 1)
    left_controls.setColumnStretch(2, 1)
    for row_index, title in enumerate(('Step', 'Flip')):
        control_label = QtWidgets.QLabel(title)
        control_label.setProperty('displayFieldLabel', True)
        left_controls.addWidget(control_label, row_index, 0)
    move_row.addWidget(left_half, 1)
    move_step = QtWidgets.QDoubleSpinBox()
    move_step.setObjectName('overlapMoveStep')
    move_step.setRange(.001, 10000.)
    move_step.setDecimals(4)
    move_step.setSingleStep(1.)
    move_step.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)
    move_step.setAlignment(QtCore.Qt.AlignCenter)
    move_step.setFixedHeight(28)
    move_step.setMinimumWidth(60)
    move_step.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
    move_step.setStyleSheet('QDoubleSpinBox#overlapMoveStep { padding: 0 5px; min-height: 0; }')
    saved_move_step = (float(cmds.optionVar(query='uvStraightOverlapMoveStep'))
                       if cmds.optionVar(exists='uvStraightOverlapMoveStep') else 1.)
    move_step.setValue(saved_move_step)
    move_step.valueChanged.connect(
        lambda value: cmds.optionVar(floatValue=('uvStraightOverlapMoveStep', value)))
    move_step.setToolTip('Distance moved per arrow click, in UV tiles.')
    move_step.setAccessibleName('UV movement step')
    left_controls.addWidget(move_step, 0, 1, 1, 2)
    window.overlap_move_step = move_step
    window.overlap_flip_buttons = {}
    def flip_selected(axis):
        count = overlaps.flip(axis)
        show_overlap_result('Flipped {:,} selected shell{} along {}.'.format(
            count, '' if count == 1 else 's', axis))

    for column, (axis, hint) in enumerate((('U', 'horizontally'), ('V', 'vertically')), 1):
        flip_button = button(axis, partial(flip_selected, axis), left_controls, compact=True)
        left_controls.removeWidget(flip_button)
        left_controls.addWidget(flip_button, 1, column)
        flip_button.setObjectName('overlapFlipButton')
        flip_button.setIcon(vector_icon('flip_'+axis.lower()))
        flip_button.setIconSize(QtCore.QSize(14, 14))
        flip_button.setFixedHeight(28)
        flip_button.setMinimumWidth(34)
        flip_button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        flip_button.setAccessibleName('Flip UV shells along ' + axis)
        flip_button.setToolTip('Flip selected UV shells {} along {}.'.format(hint, axis))
        window.overlap_flip_buttons[axis] = flip_button
    right_half = QtWidgets.QWidget()
    right_half.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
    move_grid = QtWidgets.QGridLayout(right_half)
    move_grid.setContentsMargins(0, 0, 0, 0)
    move_grid.setHorizontalSpacing(CONTROL_SPACING)
    move_grid.setVerticalSpacing(6)
    for column in range(3):
        move_grid.setColumnStretch(column, 1)
    move_row.addWidget(right_half, 1)
    right_half.backdrop = BackdropPlate(right_half, move_card, 4, 12)
    move_layout.addWidget(move_pad)
    original_header = QtWidgets.QHBoxLayout()
    original_header.setContentsMargins(0, 0, 0, 0)
    original_header.setSpacing(6)
    original_status = QtWidgets.QLabel('Originals')
    original_status.setObjectName('paletteCardTitle')
    original_header.addWidget(original_status)
    original_value = QtWidgets.QLabel(alignment=QtCore.Qt.AlignCenter)
    original_value.setObjectName('overlapOriginalValue')
    original_value.setFixedHeight(18)
    original_value.setMinimumWidth(20)
    original_value.setAccessibleName('Original shell count')
    original_header.addWidget(original_value)
    original_header.addStretch(1)
    originals_layout.addLayout(original_header)
    original_buttons = QtWidgets.QHBoxLayout()
    original_buttons.setContentsMargins(0, 0, 0, 0)
    original_buttons.setSpacing(CONTROL_SPACING)
    def update_original_status():
        count = overlaps.original_count()
        original_value.setText('{:,}'.format(count))
        original_value.setToolTip('Assigned originals: {} UV shells'.format(count))
        original_value.setProperty('hasOriginals', count > 0)
        original_value.style().unpolish(original_value)
        original_value.style().polish(original_value)
        with QtCore.QSignalBlocker(show_original_color):
            show_original_color.setChecked(overlaps.original_color_visible())
    def set_overlap_originals():
        overlaps.set_originals_from_selection()
        update_original_status()
    def clear_overlap_originals():
        overlaps.clear_originals_from_selection()
        update_original_status()
    set_original_button = button('Set Selection as Original', set_overlap_originals, original_buttons, compact=True)
    set_original_button.setText('Set')
    set_original_button.setAccessibleName('Set as Originals')
    set_original_button.setObjectName('overlapSetOriginals')
    set_original_button.setToolTip('Add selected meshes or UV shells to the originals.')
    clear_original_button = button('Clear Originals', clear_overlap_originals, original_buttons, compact=True)
    clear_original_button.setText('Clear')
    clear_original_button.setObjectName('overlapClearOriginals')
    clear_original_button.setAccessibleName('Clear selected Originals')
    clear_original_button.setToolTip('Remove only selected meshes or UV shells from the originals.')
    for control in (set_original_button, clear_original_button):
        control.setFixedHeight(28)
        control.setStyleSheet('QPushButton { padding: 0 6px; min-height: 0; }')
    show_original_color = QtWidgets.QToolButton()
    show_original_color.setObjectName('overlapShowOriginals')
    show_original_color.setCheckable(True)
    show_original_color.setIcon(overlap_action_icon('eye'))
    show_original_color.setIconSize(QtCore.QSize(18, 18))
    show_original_color.setFixedSize(28, 28)
    show_original_color.setAccessibleName('Show Originals Color')
    show_original_color.setToolTip('Show assigned originals in yellow in the model viewport.')
    original_buttons.removeWidget(clear_original_button)
    clear_half = QtWidgets.QWidget()
    clear_row = QtWidgets.QHBoxLayout(clear_half)
    clear_row.setContentsMargins(0, 0, 0, 0)
    clear_row.setSpacing(CONTROL_SPACING)
    clear_row.addWidget(clear_original_button, 1)
    clear_row.addWidget(show_original_color)
    original_buttons.addWidget(clear_half, 1)
    original_buttons.setStretchFactor(set_original_button, 1)
    for half in (set_original_button, clear_half):
        half.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
    def set_overlap_original_color(enabled):
        try:
            overlaps.set_original_color_visible(enabled)
        finally:
            update_original_status()
    show_original_color.clicked.connect(lambda checked: uv._run(lambda: set_overlap_original_color(checked)))
    window.overlap_show_original_color = show_original_color
    window.overlap_refresh = update_original_status
    update_original_status()
    output = ResultLabel()
    output.setObjectName('overlapResult')
    output.setWordWrap(True)
    output.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
    def show_overlap_result(text):
        tile_button.setChecked(False)
        output.setText(text)
    def analyse_overlaps():
        try:
            plan = overlaps.analyse()
            show_overlap_result(overlaps._summary(plan))
        except Exception as error:
            show_overlap_result(str(error))
            raise
    def move_selected(unit):
        offset = (unit[0]*move_step.value(), unit[1]*move_step.value())
        count = overlaps.move_selected_shells(offset)
        show_overlap_result('Moved {:,} selected shell{} by U\u00a0{:,.4f}, V\u00a0{:,.4f}.'.format(
            count, '' if count == 1 else 's', offset[0], offset[1]))
    arrow_specs = {
        'up': ((0., 1.), 0, 1), 'left': ((-1., 0.), 1, 0),
        'down': ((0., -1.), 1, 1), 'right': ((1., 0.), 1, 2)}
    window.overlap_move_arrows = {}
    for direction, (unit, row_index, column_index) in arrow_specs.items():
        arrow = QtWidgets.QToolButton()
        arrow.setObjectName('overlapMoveArrow')
        arrow.setIcon(move_arrow_icon(direction))
        arrow.setIconSize(QtCore.QSize(18, 18))
        arrow.setFixedHeight(28)
        arrow.setMinimumWidth(28)
        arrow.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        arrow.setAccessibleName('Move selected shells ' + direction)
        arrow.setToolTip('Move all selected UV shells {} by Step.'.format(
            {'up': 'up', 'down': 'down', 'left': 'left', 'right': 'right'}[direction]))
        arrow.setProperty('moveDirection', direction)
        def perform_move(unit=unit, direction=direction):
            uv._run(partial(move_selected, unit))
            remember('move_' + direction)
        def invoke_move(checked=False, perform_move=perform_move, arrow=arrow):
            from uv_straight_menu import after_menu_interaction
            feedback = arrow.display_feedback
            delay = 44 if feedback.tapping() else 0
            after_menu_interaction(perform_move,
                                   palette=window if popup else None, delay=delay)
        arrow.clicked.connect(invoke_move)
        window.shortcut_actions['move_' + direction] = partial(move_selected, unit)
        move_grid.addWidget(arrow, row_index, column_index)
        window.overlap_move_arrows[direction] = arrow
    selection_actions = QtWidgets.QHBoxLayout()
    selection_actions.setSpacing(CONTROL_SPACING)
    selection_layout.addLayout(selection_actions)
    analyse_button = button('Analyse Select', analyse_overlaps, selection_actions, compact=True)
    analyse_button.setText('Find Overlaps')
    analyse_button.setObjectName('overlapAnalyse')
    analyse_button.setProperty('palettePrimary', True)
    analyse_button.setIcon(overlap_action_icon('analyse'))
    analyse_button.setIconSize(QtCore.QSize(16, 16))
    analyse_button.setFixedHeight(28)
    analyse_button.setToolTip('Find overlapping copies only among selected UV shells, in any tiles.\nOne source remains in each stack; flipped copies are selected first.\nSelecting a mesh or group checks all its shells. UVs are not moved.')
    def select_overlap_tile(u, v, shapes):
        tile_button.setChecked(False)
        count = overlaps.select_tile((u, v), shapes)
        show_overlap_result('Selected {:,} shell{} in tile ({}, {}).'.format(
            count, '' if count == 1 else 's', u, v))
    def pick_selection_tile():
        import uv_straight_pack_target as target
        shapes = overlaps._uv_editor_shapes()
        tile_button.setChecked(False)
        target.choose_tile(lambda u, v: uv._run(lambda: select_overlap_tile(u, v, shapes)))
    tile_button = QtWidgets.QPushButton('Select in Tile')
    tile_button.setObjectName('overlapSelectTile')
    tile_button.setCheckable(True)
    tile_button.setToolTip('Select whole visible shells inside a UV tile on the meshes shown in the UV Editor.')
    selection_actions.addWidget(tile_button, 1)
    selection_actions.setStretch(0, 1)
    analyse_button.setStyleSheet('QPushButton { padding: 0 3px; min-height: 26px; max-height: 26px; }')
    tile_button.setStyleSheet('QPushButton { padding: 0 3px; min-height: 26px; max-height: 26px; }')
    for control in (analyse_button, tile_button):
        control.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
    register_button(window, 'Select in Tile', pick_selection_tile)

    tile_choices = QtWidgets.QWidget()
    tile_choices.setObjectName('overlapTileChoices')
    tiles_layout = QtWidgets.QVBoxLayout(tile_choices)
    tiles_layout.setContentsMargins(0, 0, 0, 0)
    tiles_layout.setSpacing(5)
    tile_label = QtWidgets.QLabel('Choose a UV tile')
    tile_label.setProperty('displayFieldLabel', True)
    tile_label.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)
    tiles_layout.addWidget(tile_label)
    presets = QtWidgets.QHBoxLayout()
    presets.setSpacing(5)
    tiles_layout.addLayout(presets)
    for number, u, v in ((1001, 0, 0), (1002, 1, 0), (1011, 0, 1)):
        def select_preset(u=u, v=v):
            select_overlap_tile(u, v, overlaps._uv_editor_shapes())
        tile_preset = button(str(number), select_preset, presets, compact=True)
        tile_preset.setObjectName('overlapTile' + str(number))
        tile_preset.setFixedHeight(23)
    pick_tile = button('Pick in UV Editor', pick_selection_tile, tiles_layout, compact=True)
    pick_tile.setObjectName('overlapPickTile')
    pick_tile.setFixedHeight(23)
    pick_tile.setToolTip('Point at any tile in the UV Editor and left-click. Esc or right-click cancels.')
    tile_choices.hide()
    selection_layout.addWidget(tile_choices)
    tile_reveal = PaletteDisclosure(tile_choices, window)
    selection_layout.addWidget(output)
    output.palette_reveal = PaletteDisclosure(output, window)

    shortcut_type = getattr(QtGui, 'QShortcut', None) or QtWidgets.QShortcut
    cancel_choices = shortcut_type(QtGui.QKeySequence(QtCore.Qt.Key_Escape), selection_card)
    cancel_choices.setContext(QtCore.Qt.WidgetWithChildrenShortcut)
    cancel_choices.setEnabled(False)

    def close_tile_choices():
        tile_button.setChecked(False)
        tile_button.setFocus(QtCore.Qt.ShortcutFocusReason)

    def show_tile_choices(opened):
        if opened:
            output.setText('')
        tile_reveal.set_open(opened)
        cancel_choices.setEnabled(opened)

    cancel_choices.activated.connect(close_tile_choices)
    tile_button.toggled.connect(show_tile_choices)
    originals_layout.addLayout(original_buttons)
    for control in (analyse_button, tile_button, set_original_button, clear_original_button):
        control.setFixedHeight(28)
    for control in move_section.findChildren(QtWidgets.QAbstractButton):
        if not hasattr(control, 'display_feedback'):
            DisplayButtonFeedback(control)
    import uv_straight_uv_merge as uv_sets
    import uv_straight_uv_merge_command as uv_merge_command
    import uv_straight_uv_set_ui as uv_set_ui
    importlib.reload(uv_sets)
    importlib.reload(uv_merge_command)
    importlib.reload(uv_set_ui)
    window.uv_sets = uv_set_ui.UVSetController(
        window, check_sets_layout, button_text='Clean Up Extra UV Sets')
    for check_action in (small_shell_button, zero_area_button, hard_edge_button,
                         window.error_checks.button, seam_button, window.uv_sets.button):
        check_action.setProperty('leadingPaletteIcon', True)
        style_palette_action(check_action)
    for result in (checks_status, zero_area_status, hard_edge_status, overlap_status, seam_status, window.uv_sets.status):
        result.palette_reveal = PaletteDisclosure(result, window)
    for check_control in (minimum_pixels, checks_resolution):
        check_control.setFixedHeight(27)
    for check_option in checks_section.findChildren(QtWidgets.QAbstractButton):
        if not hasattr(check_option, 'display_feedback'):
            DisplayButtonFeedback(check_option)
    for key in ('packing', 'materials', 'checks', 'overlaps'):
        DisplayButtonFeedback(window.category_buttons[key])
    import uv_straight_menu as plugin_menu
    window.shortcut_actions.update({
        # Keep saved command IDs callable after removing their palette buttons.
        'mark_h': partial(uv.mark,'H'), 'mark_v': partial(uv.mark,'V'),
        'auto_hv': lambda: uv.auto_mark(plugin_menu.angle(), whole_shells=True),
        'pick_toggle': plugin_menu.toggle_picker,
        'pick_auto': partial(plugin_menu.set_picker_mode, None),
        'pick_h': partial(plugin_menu.set_picker_mode, 'H'),
        'pick_v': partial(plugin_menu.set_picker_mode, 'V'),
        'pick_axes_auto': plugin_menu.toggle_picker_auto_axes,
        'checker_gray': lambda: checker.apply(tiles.value(), 'gray'),
        'checker_color': lambda: checker.apply(tiles.value(), 'color'),
        'wireframe': lambda: native.set_wireframe(not native.wireframe_visible()),
        'show_pins': lambda: set_pins_display(not native.display_state()['pins_enabled']),
        'distortion': lambda: native.set_distortion(not native.display_state()['distortion_enabled'],
                                                   native.display_state()['distortion_range']),
        'original_color': lambda: set_overlap_original_color(not overlaps.original_color_visible()),
        'bad_overlaps': window.error_checks.start_or_cancel,
        'uv_cleanup': window.uv_sets.start_or_cancel,
    })
    from uv_straight_material_ui import MaterialController
    window.materials = MaterialController(window, window.sections['materials'].content)
    from uv_straight_updates import UpdateController
    updates_section = window.sections['updates']
    updates_section.setStyleSheet(DISPLAY_STYLE + DISPLAY_MENU_STYLE)
    window.updates = UpdateController(window, updates_section.content)
    def section_action(section, callback):
        if not window.isVisible():
            if not popup and cmds.workspaceControl(DOCK_CONTROL, query=True, exists=True):
                cmds.workspaceControl(DOCK_CONTROL, edit=True, restore=True)
            else:
                QtWidgets.QWidget.setVisible(window, True)
        select_category(section)
        callback()

    def focus_display_card(toggle):
        toggle.setFocus(QtCore.Qt.ShortcutFocusReason)
        scroll.ensureWidgetVisible(toggle.parentWidget(), 0, CONTROL_SPACING)

    transfer_checkbox = window.packing_controls['transfer']
    textures = window.materials.textures
    window.shortcut_actions.update({
        'pin_axis_h': window.pin_axis_buttons['H'].click,
        'pin_axis_v': window.pin_axis_buttons['V'].click,
        'texel_groups': partial(section_action, 'packing', window.uv_group_buttons['texel'].click),
        'shell_groups': partial(section_action, 'packing', window.uv_group_buttons['pack'].click),
        'texture_transfer': partial(section_action, 'packing', transfer_checkbox.click),
        'transfer_connect': partial(section_action, 'packing', window.texture_transfer.button.click),
        'display_texel': partial(section_action, 'display', partial(focus_display_card, texel_toggle)),
        'display_checker': partial(section_action, 'display', partial(focus_display_card, checker_toggle)),
        'material_assign': partial(section_action, 'materials', textures.import_button.click),
        'material_clear': partial(section_action, 'materials', textures.clear_button.click),
        'material_convert': partial(section_action, 'materials', textures.convert_button.click),
        'material_view': partial(section_action, 'materials', textures.view_button.click),
        'material_refresh': partial(section_action, 'materials', window.materials.refresh_button.click),
        'check_updates': window.updates.button.click,
    })
    # Controls built outside button() reach Maya's Repeat Last history here.
    for action, control in {
            'stack_shells': window.stack_shells.button, 'match_uvs': window.match_uvs.button,
            'bad_overlaps': window.error_checks.button, 'uv_cleanup': window.uv_sets.button,
            'pin_axis_h': window.pin_axis_buttons['H'], 'pin_axis_v': window.pin_axis_buttons['V'],
            'pick_axes_auto': window.pin_auto_axes_button, 'show_pins': native_toggle,
            'wireframe': wireframe_toggle, 'distortion': distortion_toggle,
            'scene_colors': finished_toggle, 'original_color': show_original_color,
            'transfer_connect': window.texture_transfer.button,
            'material_assign': textures.import_button, 'material_clear': textures.clear_button,
            'material_view': textures.view_button,
            'material_refresh': window.materials.refresh_button}.items():
        control.clicked.connect(lambda checked=False, action=action: remember(action))
    keymaps_section = window.sections['settings']
    keymaps_section.setStyleSheet(DISPLAY_STYLE + DISPLAY_MENU_STYLE)
    keymaps.build_ui(keymaps_section.content, window)
    from uv_straight_tutorial import Tutorial
    packing, texel_panel = window.packing_controls, window.uv_group_panels['texel']
    window.tutorial = Tutorial(window, {
        'unwrap': [unwrap_button], 'straighten': [quads_button], 'stack': [window.stack_shells.button], 'transfer': [window.match_uvs.button],
        'manual': [pins_group.findChild(QtWidgets.QLabel, 'unwrapCardTitle'), unpin_button, manual_button],
        'pins': [auto_heading, window.pin_axis_buttons['H'], window.pin_axis_buttons['V']],
        'done': [done_group.findChild(QtWidgets.QLabel, 'unwrapCardTitle'), mark_done_button, clear_done_button],
        'tile': [packing['tile_button']], 'other': [packing['other_button']],
        'square': [packing['square_button'], packing['rectangle_button']],
        'texel': [window.uv_group_buttons['texel']], 'shell': [window.uv_group_buttons['pack']],
        'tiles': [texel_panel.group_tiles], 'keep': [texel_panel.keep_texel], 'textures': [transfer_checkbox],
        'butterfly': [seam_button], 'cleanup': [window.uv_sets.button], 'overlaps': [analyse_button],
        'originals': [original_status, set_original_button, clear_half]})
    ui_language.apply(window)
    window.palette_height = PaletteHeight(window, scroll, viewport, contents, category_row, rail)
    window.adjust_popup_size = window.palette_height.request
    if popup:
        window.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.FramelessWindowHint |
                              QtCore.Qt.NoDropShadowWindowHint)
        window.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        cursor = QtGui.QCursor.pos()
        screen = QtGui.QGuiApplication.screenAt(cursor)
        if screen is None:
            screen = QtGui.QGuiApplication.primaryScreen()
        window.palette_height.anchor = cursor + QtCore.QPoint(10, 10)
        window.palette_height.initial_screen = screen
        window.popup_height = window.palette_height
        window.palette_height.update_height()
        window.show()
        window.raise_()
        window.activateWindow()
        window.adjust_popup_size()
    elif cmds.about(batch=True):
        window.palette_height.update_height()
        # Maya standalone has no main-window pointer for the mixin to parent to.
        QtWidgets.QWidget.setVisible(window, True)
    else:
        window.palette_height.update_height()
        window.show(dockable=True, area='right', floating=False, retain=False,
                    width=340, minWidth=300, height=720, closeCallback=window.stop)
        if cmds.workspaceControl(UV_TOOLKIT_CONTROL, query=True, exists=True):
            cmds.workspaceControl(UV_TOOLKIT_CONTROL, edit=True, visible=True,
                                  collapse=False)
            cmds.workspaceControl(DOCK_CONTROL, edit=True,
                                  tabToControl=(UV_TOOLKIT_CONTROL, -1),
                                  label='ShellShifter')
        cmds.workspaceControl(DOCK_CONTROL, edit=True, restore=True)
    return window


def toggle_popup():
    """Toggle the complete tool palette next to the mouse cursor."""
    global _popup
    if _popup is not None:
        try:
            if _popup.isVisible():
                _popup.close()
                _popup = None
                return None
        except RuntimeError:
            pass
    _popup = show_window(popup=True)
    return _popup
