"""Persistent user shortcuts, synchronized editors and one scoped event filter."""
import json
import time
import weakref
import maya.cmds as cmds
from PySide2 import QtCore, QtGui, QtWidgets
from uv_straight_qt5 import signals_blocked
from shiboken2 import isValid, wrapInstance
from uv_straight_actions import ASSIGNABLE_CATALOG, BY_ID, tooltip_label

OPTION = 'shellShifterCustomKeymaps'
_clients = globals().get('_clients', weakref.WeakSet())
if globals().get('_manager') is not None:
    _manager.stop()
_manager = None


def normalize(value):
    if not value or not value[1]:
        return None
    mods, key = value
    names = set(mods.split('+')) - {'None'}
    if names - {'Ctrl', 'Alt', 'Shift'}:
        raise ValueError('Use Ctrl, Alt or Shift for shortcut modifiers.')
    mods = '+'.join(name for name in ('Ctrl', 'Alt', 'Shift') if name in names) or 'None'
    if key not in ('LMB', 'MMB', 'RMB', 'Wheel'):
        sequence = QtGui.QKeySequence.fromString(key, QtGui.QKeySequence.PortableText)
        if (sequence.isEmpty() or sequence.count() != 1 or
                sequence[0] & ~int(QtCore.Qt.KeyboardModifierMask) == QtCore.Qt.Key_unknown):
            raise ValueError('Record a single key, mouse button or wheel shortcut.')
        key = sequence.toString(QtGui.QKeySequence.PortableText)
    return mods, key


def load_records():
    result = []
    try:
        raw = json.loads(cmds.optionVar(query=OPTION)) if cmds.optionVar(exists=OPTION) else []
        seen = set()
        for record in raw:
            action = record['action']
            if action not in BY_ID or action in seen:
                continue
            seen.add(action)
            value = normalize(record.get('binding'))
            result.append(dict(action=action, binding=value, enabled=bool(record.get('enabled', True))))
    except (ValueError, TypeError, KeyError, IndexError):
        pass
    return result


_records = load_records()
_draft = {record['action']: record['binding'] for record in _records}


def records():
    return [dict(record) for record in _records]


def notify():
    for client in tuple(_clients):
        if isValid(client):
            client.refresh()
        else:
            _clients.discard(client)


def save():
    cmds.optionVar(stringValue=(OPTION, json.dumps(_records)))
    notify()


def add(action):
    if action not in BY_ID:
        raise ValueError('Choose an available ShellShifter function.')
    if any(record['action'] == action for record in _records):
        return
    _records.append(dict(action=action, binding=None, enabled=True))
    _draft[action] = None
    save()


def remove(action):
    _records[:] = [record for record in _records if record['action'] != action]
    _draft.pop(action, None)
    save()


def set_enabled(action, value):
    for record in _records:
        if record['action'] == action:
            record['enabled'] = bool(value)
    save()


def set_draft(action, value):
    _draft[action] = normalize(value)
    notify()


def apply(primary):
    """Validate all bindings before writing anything; leave drafts on failure."""
    import uv_straight_keymaps as main
    taken = {normalize(value): name for name, value in dict(primary, pick=main.binding('pick')).items()}
    for record in _records:
        action = record['action']
        value = _draft.get(action)
        if value is None:
            continue
        if value[1] in ('LMB', 'MMB', 'RMB', 'Wheel') and value[0] == 'None':
            raise ValueError('Custom mouse and wheel shortcuts require Ctrl, Alt or Shift.')
        if value in taken:
            other = BY_ID[taken[value]][1] if taken[value] in BY_ID else {
                'menu': 'Marking menu', 'wheel': 'Auto H/V angle', 'popup': 'Popup window',
                'pick': 'Segment picking'}[taken[value]]
            raise ValueError('{} conflicts with {}. Record a different shortcut.'.format(BY_ID[action][1], other))
        taken[value] = action
    for record in _records:
        record['binding'] = _draft.get(record['action'])
    save()


class CustomBindingsUI(QtWidgets.QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.rows = {}
        self.function_picker = None
        from uv_straight_keymaps import SHORTCUT_FIELD_WIDTH
        from uv_straight_preview import PaletteDisclosure
        self.window.installEventFilter(self)
        window.sections['settings'].installEventFilter(self)
        self.picker_host = QtWidgets.QWidget(window)
        self.picker_layout = QtWidgets.QVBoxLayout(self.picker_host)
        self.picker_layout.setContentsMargins(0, 0, 0, 0)
        self.picker_host.hide()
        self.picker_reveal = PaletteDisclosure(self.picker_host, window)
        self.layout = QtWidgets.QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(6)
        self.plus = QtWidgets.QPushButton('+ Add Hotkey', window)
        self.plus.setFixedWidth(SHORTCUT_FIELD_WIDTH)
        self.plus.setCheckable(True)
        self.plus.setAccessibleName('Add Hotkey')
        self.plus.setObjectName('addFunctionShortcut')
        self.plus.setToolTip('Add a shortcut for a ShellShifter action')
        self.plus.toggled.connect(self.toggle_functions)
        _clients.add(self)
        self.refresh()
        ensure_manager()

    def refresh(self):
        from uv_straight_preview import DisplaySwitch
        from uv_straight_keymaps import BindingField, SHORTCUT_FIELD_WIDTH
        wanted = [record['action'] for record in _records]
        for action in list(self.rows):
            if action not in wanted:
                widget = self.rows.pop(action)
                self.layout.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
        for index, record in enumerate(_records):
            action = record['action']
            if action not in self.rows:
                widget = QtWidgets.QWidget(self)
                row = QtWidgets.QHBoxLayout(widget)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(6)
                title = BY_ID[action][1]
                widget.checkbox = DisplaySwitch(title, compact=True)
                widget.checkbox.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
                widget.checkbox.setFixedHeight(26)
                widget.checkbox.setAccessibleName('Enable ' + title + ' shortcut')
                widget.checkbox.setToolTip(tooltip_label(BY_ID[action][0])+' · '+tooltip_label(BY_ID[action][1]))
                widget.checkbox.toggled.connect(lambda value, action=action: set_enabled(action, value))
                widget.field = BindingField('custom')
                widget.field.setFixedWidth(SHORTCUT_FIELD_WIDTH)
                widget.field.setSizePolicy(QtWidgets.QSizePolicy.Fixed, QtWidgets.QSizePolicy.Fixed)
                widget.field.setAccessibleName(title + ' shortcut')
                # Capture edits into a shared draft. Apply Keymaps activates them.
                widget.field.recorded.connect(lambda value, action=action: set_draft(action, value))
                widget.field.setToolTip('Click to record a shortcut, then click Apply Keymaps. Custom mouse-button or wheel shortcuts require Ctrl, Alt or Shift.')
                delete = QtWidgets.QToolButton()
                delete.setText('×')
                delete.setObjectName('removeFunctionShortcut_'+action)
                delete.setFixedSize(24, 24)
                delete.setStyleSheet('QToolButton { color: #bcbcbc; font-size: 16px; } QToolButton:hover { color: #ff8e83; }')
                delete.setToolTip("Remove the shortcut for action '"+tooltip_label(BY_ID[action][1])+'»')
                delete.clicked.connect(lambda checked=False, action=action: remove(action))
                row.addWidget(widget.checkbox, 1)
                row.addWidget(delete)
                row.addWidget(widget.field)
                self.rows[action] = widget
                self.layout.insertWidget(index, widget)
            widget = self.rows[action]
            with signals_blocked(widget.checkbox):
                widget.checkbox.setChecked(record['enabled'])
            widget.field.setEnabled(record['enabled'])
            widget.field.set_value(_draft.get(action) or ('None', ''))
        self.setVisible(bool(self.rows))
        self.updateGeometry()
        if hasattr(self.window, 'adjust_popup_size'):
            self.window.adjust_popup_size()

    def toggle_functions(self, opened):
        if opened:
            self.choose_function()
        else:
            self.close_functions()

    def choose_function(self):
        from uv_straight_pie_catalog import FunctionPicker
        editor = self.window.pie_preview
        editor.close_functions()
        picker = self.function_picker
        if picker is None:
            picker = FunctionPicker(editor, self.add_function, draggable=False, title='Shortcut Functions',
                                    catalog=ASSIGNABLE_CATALOG, parent=self.picker_host, embedded=True)
            picker.dismissed.connect(self.close_functions)
            self.picker_layout.addWidget(picker)
            picker.show()
            self.function_picker = picker
        added = {record['action'] for record in _records}
        for button in picker.buttons:
            button.setEnabled(button.action not in added)
        picker.search.clear()
        picker.filter_functions('')
        with signals_blocked(self.plus):
            self.plus.setChecked(True)
        self.picker_reveal.set_open(True)
        picker.search.setFocus(QtCore.Qt.ShortcutFocusReason)
        return picker

    def add_function(self, action):
        add(action)
        self.rows[action].field.setFocus(QtCore.Qt.ShortcutFocusReason)

    def close_functions(self):
        picker = self.function_picker
        focus = QtWidgets.QApplication.focusWidget()
        if picker is not None and focus is not None and picker.isAncestorOf(focus) and self.plus.isVisible():
            self.plus.setFocus(QtCore.Qt.ShortcutFocusReason)
        with signals_blocked(self.plus):
            self.plus.setChecked(False)
        self.picker_reveal.set_open(False)

    def eventFilter(self, watched, event):
        if event.type() in (QtCore.QEvent.Hide, QtCore.QEvent.HideToParent, QtCore.QEvent.Close):
            self.close_functions()
        return super().eventFilter(watched, event)


class CustomShortcutManager(QtCore.QObject):
    def __init__(self):
        super().__init__(QtWidgets.QApplication.instance())
        self.stopped = False
        self.mouse_pending = {}
        self.last_wheel = 0.
        self.generation = 0
        self.app = QtWidgets.QApplication.instance()
        self.app.installEventFilter(self)
        self.app.aboutToQuit.connect(self.stop)

    def context_allowed(self, watched):
        popup = self.app.activePopupWidget()
        if self.app.activeModalWidget() or (popup and not hasattr(popup, 'shortcut_actions')):
            return False
        current = watched if isinstance(watched, QtWidgets.QWidget) else self.app.focusWidget()
        widget = current
        while widget:
            if isinstance(widget, (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit,
                                   QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)):
                return False
            if hasattr(widget, 'shortcut_actions'):
                return True
            widget = widget.parentWidget()
        if current is None:
            return False
        import maya.OpenMayaUI as omui
        from uv_straight_native import _find_editors
        controls = [cmds.modelPanel(panel, query=True, control=True)
                    for panel in cmds.getPanel(type='modelPanel') or []]
        controls += [cmds.textureWindow(editor, query=True, control=True) for editor in _find_editors()]
        for control in controls:
            pointer = omui.MQtUtil.findControl(control) if control else None
            if pointer:
                root = wrapInstance(int(pointer), QtWidgets.QWidget)
                if current == root or root.isAncestorOf(current):
                    return True
        return False

    def queue(self, record):
        action, binding, generation = record['action'], record['binding'], self.generation
        def execute_if_current():
            if self.stopped or generation != self.generation:
                return
            if any(entry['action'] == action and entry['enabled'] and entry['binding'] == binding for entry in _records):
                from uv_straight_actions import execute
                execute(action)
        QtCore.QTimer.singleShot(0, execute_if_current)

    def eventFilter(self, watched, event):
        kind = event.type()
        if self.stopped or kind not in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress,
                                      QtCore.QEvent.KeyRelease, QtCore.QEvent.MouseButtonPress,
                                      QtCore.QEvent.MouseButtonRelease, QtCore.QEvent.Wheel):
            return False
        if not _records and not self.mouse_pending:
            return False
        if kind == QtCore.QEvent.MouseButtonRelease and event.button() in self.mouse_pending:
            record = self.mouse_pending.pop(event.button())
            self.queue(record)
            event.accept()
            return True
        from uv_straight_keymaps import BindingCapture
        mods = BindingCapture.modifier_text(event.modifiers())
        if kind in (QtCore.QEvent.KeyPress, QtCore.QEvent.KeyRelease, QtCore.QEvent.ShortcutOverride):
            key = QtGui.QKeySequence(event.key()).toString(QtGui.QKeySequence.PortableText)
        elif kind in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonRelease):
            key = {QtCore.Qt.LeftButton: 'LMB', QtCore.Qt.MiddleButton: 'MMB', QtCore.Qt.RightButton: 'RMB'}.get(event.button())
        else:
            if not (event.angleDelta().x() or event.angleDelta().y() or event.pixelDelta().y()):
                return False
            key = 'Wheel'
        record = next((entry for entry in _records if entry['enabled'] and entry['binding'] == (mods, key)), None)
        if record is None:
            return False
        try:
            if not self.context_allowed(watched):
                return False
        except RuntimeError:
            return False  # The editor may have been closed during input delivery.
        event.accept()
        if kind == QtCore.QEvent.KeyPress and not event.isAutoRepeat():
            self.queue(record)
        elif kind == QtCore.QEvent.MouseButtonPress:
            self.mouse_pending[event.button()] = dict(record)
        elif kind == QtCore.QEvent.Wheel:
            now = time.perf_counter()
            if now - self.last_wheel >= .1:
                self.last_wheel = now
                self.queue(record)
        return True

    def stop(self):
        self.stopped = True
        self.generation += 1
        self.mouse_pending.clear()
        self.app.removeEventFilter(self)
        try:
            self.app.aboutToQuit.disconnect(self.stop)
        except (RuntimeError, TypeError):
            pass


def ensure_manager():
    global _manager
    if QtWidgets.QApplication.instance() is None:
        return None
    if _manager is None or _manager.stopped:
        _manager = CustomShortcutManager()
    return _manager
