"""Persistent mouse bindings shared by UI and event handlers."""
from uv_straight_language import apply as localize
import maya.cmds as cmds
import weakref
from PySide2 import QtCore, QtGui, QtWidgets
from uv_straight_qt5 import signals_blocked
from shiboken2 import isValid
DEFAULTS = {'menu': ('Alt+Shift', 'RMB'), 'wheel': ('Shift', 'Wheel'),
            'popup': ('Shift', 'Space'), 'pick': ('None', 'LMB')}
MODIFIERS = ['None', 'Shift', 'Ctrl', 'Alt', 'Ctrl+Shift', 'Alt+Shift', 'Ctrl+Alt', 'Ctrl+Alt+Shift']
_listeners = globals().get('_listeners',weakref.WeakSet())


def enabled(action):
    name = 'uvStraightKeymap_' + action + 'Enabled'
    return bool(cmds.optionVar(query=name)) if cmds.optionVar(exists=name) else True


def register(listener):
    _listeners.add(listener)


def unregister(listener):
    _listeners.discard(listener)


def set_enabled(action,value):
    previous = enabled(action)
    value = bool(value)
    cmds.optionVar(intValue=('uvStraightKeymap_' + action + 'Enabled',int(value)))
    if previous != value:
        for listener in list(_listeners):
            if isValid(listener):
                listener.keymap_state_changed(action,value)
            else:
                _listeners.discard(listener)

def binding(action):
    default = DEFAULTS[action]
    result = []
    for suffix, fallback in zip(('Mods', 'Input'), default):
        name = 'uvStraightKeymap_' + action + suffix
        result.append(cmds.optionVar(query=name) if cmds.optionVar(exists=name) else fallback)
    return tuple(result)

def modifiers(action):
    value = QtCore.Qt.NoModifier
    for name in binding(action)[0].split('+'):
        value |= {'Ctrl': QtCore.Qt.ControlModifier, 'Alt': QtCore.Qt.AltModifier,
                  'Shift': QtCore.Qt.ShiftModifier}.get(name, QtCore.Qt.NoModifier)
    return value

def mouse_button(action):
    return {'LMB': QtCore.Qt.LeftButton, 'MMB': QtCore.Qt.MiddleButton,
            'RMB': QtCore.Qt.RightButton}[binding(action)[1]]

def keyboard_key(action):
    sequence = QtGui.QKeySequence.fromString(
        binding(action)[1], QtGui.QKeySequence.PortableText)
    if sequence.isEmpty():
        return QtCore.Qt.Key_unknown
    return sequence[0] & ~int(QtCore.Qt.KeyboardModifierMask)

def text(action):
    mods, key = binding(action)
    return (mods + ' + ' if mods != 'None' else '') + key

def menu_flags():
    mods, key = binding('menu')
    return dict(button={'LMB': 1, 'MMB': 2, 'RMB': 3}[key],
                altModifier='Alt' in mods, shiftModifier='Shift' in mods,
                ctrlModifier='Ctrl' in mods)

class BindingCapture(QtWidgets.QDialog):
    """Modal recorder: consume the full mouse click before closing."""
    def __init__(self, action, parent=None):
        super().__init__(parent)
        self.action = action
        self.value = None
        self.pending = None
        self.setWindowTitle('Assign shortcut')
        self.setMinimumWidth(300)
        self.setContextMenuPolicy(QtCore.Qt.NoContextMenu)
        layout = QtWidgets.QVBoxLayout(self)
        self.prompt = QtWidgets.QLabel(
            'Hold Ctrl / Alt / Shift, then ' +
            ('press a key, click a mouse button or scroll the wheel.' if action == 'custom' else
             'press a keyboard key.' if action == 'popup' else
             'scroll the wheel.' if action == 'wheel' else 'press a mouse button.') +
            '\nEsc — cancel')
        self.prompt.setWordWrap(True)
        self.prompt.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        layout.addWidget(self.prompt)

    @staticmethod
    def modifier_text(mods):
        return '+'.join(name for name, flag in (
            ('Ctrl', QtCore.Qt.ControlModifier), ('Alt', QtCore.Qt.AltModifier),
            ('Shift', QtCore.Qt.ShiftModifier)) if mods & flag) or 'None'

    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_Escape:
            self.reject()
        elif (self.action in ('popup', 'custom') and event.key() not in
              (QtCore.Qt.Key_Control, QtCore.Qt.Key_Alt, QtCore.Qt.Key_Shift,
               QtCore.Qt.Key_Meta)):
            key = QtGui.QKeySequence(event.key()).toString(
                QtGui.QKeySequence.PortableText)
            if key:
                self.value = (self.modifier_text(event.modifiers()), key)
                self.accept()
        elif event.key() not in (QtCore.Qt.Key_Control, QtCore.Qt.Key_Alt, QtCore.Qt.Key_Shift):
            self.prompt.setText('This action uses ' +
                                ('a keyboard key' if self.action == 'popup' else
                                 'the wheel' if self.action == 'wheel' else 'a mouse button') +
                                ' with optional Ctrl / Alt / Shift.\nEsc — cancel')
        event.accept()

    def keyReleaseEvent(self, event):
        event.accept()

    def mousePressEvent(self, event):
        buttons = {QtCore.Qt.LeftButton: 'LMB', QtCore.Qt.MiddleButton: 'MMB', QtCore.Qt.RightButton: 'RMB'}
        if self.action == 'custom' and self.modifier_text(event.modifiers()) == 'None':
            self.prompt.setText('Mouse shortcuts require Ctrl, Alt or Shift.\nEsc — cancel')
        elif self.action != 'wheel' and event.button() in buttons:
            self.pending = (self.modifier_text(event.modifiers()), buttons[event.button()])
        event.accept()

    def mouseReleaseEvent(self, event):
        buttons = {QtCore.Qt.LeftButton: 'LMB', QtCore.Qt.MiddleButton: 'MMB', QtCore.Qt.RightButton: 'RMB'}
        if self.pending and self.pending[1] == buttons.get(event.button()):
            self.value = self.pending
            self.accept()
        event.accept()

    def wheelEvent(self, event):
        if self.action == 'custom' and self.modifier_text(event.modifiers()) == 'None':
            self.prompt.setText('Wheel shortcuts require Ctrl, Alt or Shift.\nEsc — cancel')
        elif self.action in ('wheel', 'custom') and (event.angleDelta().y() or event.pixelDelta().y()):
            self.value = (self.modifier_text(event.modifiers()), 'Wheel')
            self.accept()
        event.accept()


class BindingField(QtWidgets.QPushButton):
    recorded = QtCore.Signal(object)
    def __init__(self, action, parent=None):
        super().__init__(parent)
        self.action = action
        self.setFixedHeight(26)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
        self.setStyleSheet("""
            QPushButton { background: #1d1d1d; border: 1px solid #3c3c3c; padding: 0 3px; }
            QPushButton:hover { background: #303030; border-color: #555; }
            QPushButton:pressed { background: #292929; }
            QPushButton:focus { border-color: #83b5fb; }
            QPushButton:disabled { background: #252525; color: #929292; }
        """)
        from uv_straight_preview import DisplayButtonFeedback
        DisplayButtonFeedback(self)
        self.setToolTip('Click to record a new mouse shortcut. Esc cancels.')
        self.set_value(binding(action) if action in DEFAULTS else ('None', ''))
        self.clicked.connect(self.record)

    def set_value(self, value):
        self.value = tuple(value)
        mods, key = self.value
        self.binding_text = ((mods.replace('+', ' + ') + ' + ' if mods != 'None' else '') + key
                             if key else 'Assign shortcut')
        self.setAccessibleDescription(self.binding_text)
        self.fit_text()

    def fit_text(self):
        width = max(1, self.contentsRect().width() - 8)
        self.setText(self.fontMetrics().elidedText(self.binding_text, QtCore.Qt.ElideRight, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_text()

    def record(self):
        owner = self.window()
        popup = owner.windowType() == QtCore.Qt.Popup
        flags, position = owner.windowFlags(), owner.pos()
        if popup:
            # Qt 6.8 dismisses a native popup when its modal child opens,
            # deleting both the field and recorder. Keep ownership stable
            # while capturing, then restore ordinary popup dismissal.
            owner.setWindowFlags((flags & ~QtCore.Qt.WindowType_Mask) | QtCore.Qt.Tool)
            owner.move(position)
            owner.show()
        dialog = BindingCapture(self.action, self)
        try:
            localize(dialog)
            if dialog.exec_() == QtWidgets.QDialog.Accepted and isValid(self):
                self.set_value(dialog.value)
                self.recorded.emit(dialog.value)
        finally:
            if isValid(dialog):
                dialog.deleteLater()
            if popup and isValid(owner):
                owner.setWindowFlags(flags)
                owner.move(position)
                owner.show()


SHORTCUT_FIELD_WIDTH = 100


class EnabledKeymapRow(QtWidgets.QWidget):
    def __init__(self,action,title,parent):
        super().__init__(parent)
        from uv_straight_preview import DisplaySwitch
        self.action = action
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.checkbox = DisplaySwitch(title, compact=True)
        self.checkbox.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
        self.checkbox.setFixedHeight(26)
        self.checkbox.setObjectName('keymapEnabled_'+action)
        self.checkbox.setAccessibleName('Enable '+title+' shortcut')
        self.checkbox.setToolTip('Enable or disable this shortcut immediately.')
        self.field = BindingField(action)
        self.field.setAccessibleName(title + ' shortcut')
        self.field.setFixedWidth(SHORTCUT_FIELD_WIDTH)
        self.field.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
        row.addWidget(self.checkbox, 1)
        row.addWidget(self.field)
        self.keymap_state_changed(action,enabled(action))
        self.checkbox.toggled.connect(lambda value:set_enabled(action,value))
        register(self)

    def keymap_state_changed(self,action,value):
        if action != self.action:
            return
        with signals_blocked(self.checkbox):
            self.checkbox.setChecked(value)
        self.field.setEnabled(value)


def build_ui(layout, window):
    from uv_straight_preview import PaletteDisclosure, palette_card, style_palette_action
    action_card, action_layout = palette_card(window, 'shortcutSettings')
    layout.addWidget(action_card)
    pie_card, pie_layout = palette_card(window, 'pieSettings')
    layout.addWidget(pie_card)
    import uv_straight_custom_keymaps as custom
    window.custom_keymaps = custom.CustomBindingsUI(window)
    shortcut_header = QtWidgets.QHBoxLayout()
    heading = QtWidgets.QLabel('Shortcuts')
    heading.setObjectName('paletteCardTitle')
    shortcut_header.addWidget(heading, 1)
    shortcut_header.addWidget(window.custom_keymaps.plus)
    action_layout.addLayout(shortcut_header)
    action_layout.addWidget(window.custom_keymaps.picker_host)
    rows = {}
    toggles = {}
    enabled_rows = {}
    for action, title in [('menu', 'Marking menu'), ('wheel', 'Auto H/V angle'),
                          ('popup', 'Popup window')]:
        row = EnabledKeymapRow(action,title,window)
        action_layout.addWidget(row)
        rows[action] = row.field
        toggles[action] = row.checkbox
        enabled_rows[action] = row
    window.keymap_fields = rows
    window.keymap_toggles = toggles
    window.keymap_rows = enabled_rows
    action_layout.addWidget(window.custom_keymaps)
    def status_line(target):
        label = QtWidgets.QLabel()
        label.setProperty('displayFieldLabel', True)
        label.setWordWrap(True)
        label.hide()
        target.addWidget(label)
        timeout = QtCore.QTimer(label)
        timeout.setSingleShot(True)
        timeout.timeout.connect(label.hide)

        def notify(message, temporary=False):
            timeout.stop()
            label.setText(message)
            label.show()
            if temporary:
                timeout.start(4800)

        return notify

    shortcut_actions = QtWidgets.QHBoxLayout()
    shortcut_actions.setSpacing(5)
    action_layout.addLayout(shortcut_actions)
    shortcut_status = status_line(action_layout)
    def fill(values):
        for action, field in rows.items():
            field.set_value(values[action])
    fill({action: binding(action) for action in rows})
    def apply():
        values = {action: field.value for action, field in rows.items()}
        if values['menu'] == binding('pick'):
            shortcut_status('Menu and segment picking cannot use the same binding.')
            return
        try:
            custom.apply(values)
        except ValueError as error:
            shortcut_status(str(error))
            return
        for action, value in values.items():
            for suffix, part in zip(('Mods', 'Input'), value):
                cmds.optionVar(stringValue=('uvStraightKeymap_' + action + suffix, part))
        for listener in list(_listeners):
            if isValid(listener) and hasattr(listener, 'field') and listener.action in values:
                listener.field.set_value(values[listener.action])
        import uv_straight_menu as menu
        menu.uninstall(); menu.install()
        window.wheel_feedback.setText('UV Editor: ' + text('wheel') + ' = Auto H/V angle ±1°')
        shortcut_status('Keymaps applied.', temporary=True)
    apply_button = QtWidgets.QPushButton('Apply Keymaps')
    apply_button.setProperty('palettePrimary', True)
    apply_button.clicked.connect(apply)
    shortcut_actions.addWidget(apply_button, 1)
    reset = QtWidgets.QPushButton('Reset Keymaps')
    reset.setToolTip('Enable built-in actions and load their default keys. Apply Keymaps saves the keys.')
    def restore_keymaps():
        fill(DEFAULTS)
        for action in rows:
            set_enabled(action, True)
        shortcut_status('Default keys loaded. Click Apply Keymaps to save.')
    reset.clicked.connect(restore_keymaps)
    shortcut_actions.addWidget(reset, 1)

    pie_reset = QtWidgets.QPushButton('Reset Pie Layout')
    pie_reset.setToolTip('Replace the marking menu with the default layout immediately.')
    def restore_pie():
        from uv_straight_pie import default_layout, publish
        publish(default_layout())
        pie_status('Layout reset. Use Undo Edit to revert.', temporary=True)
    pie_reset.clicked.connect(restore_pie)
    from uv_straight_pie_preview import InlinePieEditor
    edit_menu = QtWidgets.QPushButton('Edit Pie Menu')
    edit_menu.setObjectName('editPieMenu')
    edit_menu.setCheckable(True)
    pie_actions = QtWidgets.QHBoxLayout()
    pie_actions.setSpacing(5)
    pie_layout.addLayout(pie_actions)
    pie_actions.addWidget(edit_menu, 1)
    pie_actions.addWidget(pie_reset, 1)
    pie_status = status_line(pie_layout)

    editor_host = QtWidgets.QWidget()
    editor_layout = QtWidgets.QVBoxLayout(editor_host)
    editor_layout.setContentsMargins(0, 1, 0, 0)
    editor_layout.setSpacing(0)
    window.pie_preview = InlinePieEditor(window)
    editor_layout.addWidget(window.pie_preview)
    pie_layout.addWidget(editor_host)
    editor_host.hide()
    reveal = PaletteDisclosure(editor_host, window)

    def finish_editing():
        if not reveal.open:
            window.pie_preview.set_editing(False)

    def toggle_editor(opened):
        if opened:
            window.pie_preview.set_editing(True)
        else:
            window.pie_preview.close_functions()
            window.pie_preview.canvas.drag.cancel()
        reveal.set_open(opened)
        if editor_host.isHidden():
            finish_editing()

    reveal.animation.finished.connect(finish_editing)
    edit_menu.toggled.connect(toggle_editor)
    for control in (apply_button, reset, edit_menu, pie_reset, window.custom_keymaps.plus):
        control.setFixedHeight(26)
        style_palette_action(control)
