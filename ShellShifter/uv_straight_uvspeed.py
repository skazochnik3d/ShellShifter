"""UVSpeed inside ShellShifter: its switch and lesson in the ShellShifter menu of the UV Editor.

UVSpeed stays a plug-in of its own. It can also be installed separately, then that copy is used and no second one is loaded.
"""
import tempfile
from functools import partial
from pathlib import Path
import maya.cmds as cmds
try:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance

OPTION = 'shellShifterUVSpeed'
BUNDLED = 'uv_straight_uvspeed_plugin'
SEPARATE = 'UVSpeed'
MENU = 'ShellShifterMenu'
LESSON = ('UVSpeed',
          'Speeds up selecting, moving and navigation on heavy scenes. First without UVSpeed, then the same moves with it: 1,046 meshes.',
          'Ускоряет выделение, перенос и навигацию на тяжёлых сценах. Сначала без UVSpeed, потом те же движения с ним: 1 046 мешей.')


def supported():
    return cmds.about(apiVersion=True) >= 20250000


def loaded():
    return [name for name in (SEPARATE, BUNDLED) if cmds.pluginInfo(name, query=True, loaded=True)]


def set_enabled(value):
    if value and not loaded():
        from uv_straight_plugin_loader import load_plugin
        cmds.optionVar(intValue=('viewWGPUDrag', 1))  # Its own menu, where this was switched, is hidden now.
        load_plugin(BUNDLED)
    elif not value:
        for name in loaded():
            if name == SEPARATE:
                cmds.pluginInfo(name, edit=True, autoload=False)
            cmds.unloadPlugin(name)
    cmds.optionVar(intValue=(OPTION, int(value)))


def switch(value, *unused):
    """After the menu has closed: UVSpeed changes menus of the UV Editor."""
    from uv_straight_menu import after_menu_interaction

    def change():
        try:
            set_enabled(value)
        except RuntimeError as error:
            cmds.warning('ShellShifter: ' + str(error))
    after_menu_interaction(change)


def start():
    if supported() and cmds.optionVar(exists=OPTION) and cmds.optionVar(query=OPTION):
        switch(True)


def remove():
    """For the uninstaller."""
    if BUNDLED in loaded():
        cmds.unloadPlugin(BUNDLED)
    cmds.optionVar(remove=OPTION)


def cap_icon():
    """The graduation cap as a file, the only kind of icon a Maya menu takes."""
    from uv_straight_tutorial import cap_path
    path = Path(tempfile.gettempdir()) / 'shellshifter_lesson.png'
    if not path.is_file():
        image = QtGui.QImage(20, 20, QtGui.QImage.Format_ARGB32)
        image.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(image)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.translate(1, 1)
        painter.setPen(QtGui.QPen(QtGui.QColor('#d0d0d0'), 1.5, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
        painter.drawPath(cap_path())
        painter.end()
        image.save(str(path))
    return str(path)


def populate(menu, *unused):
    from uv_straight_menu import execute
    cmds.menu(menu, edit=True, deleteAllItems=True)
    cmds.menuItem(parent=menu, label='Open ShellShifter', command=partial(execute, 'window'))
    cmds.menuItem(parent=menu, divider=True)
    if supported():
        cmds.menuItem(parent=menu, label='UVSpeed', checkBox=bool(loaded()), command=switch,
                      annotation='Faster selection, moving and navigation in the UV Editor.')
        cmds.menuItem(parent=menu, optionBox=True, optionBoxIcon=cap_icon(), command=partial(open_lesson, menu),
                      annotation='Lesson: UVSpeed')
    else:
        cmds.menuItem(parent=menu, label='UVSpeed (Maya 2025 or newer)', enable=False)


def editors():
    """(menu parent, panel) of every UV Editor window. The Tools menu exists again in the pop-up menus of the view."""
    from uv_straight_menu import tools_menus
    for path in tools_menus():
        parent, name = path.rsplit('|', 1)
        if not parent.endswith('popupMenus'):
            yield parent, name[:-len('ToolsMenu')]


def menu_bar(parent, panel):
    import maya.OpenMayaUI as omui
    pointer = omui.MQtUtil.findControl(parent + '|' + panel)
    return wrapInstance(int(pointer), QtWidgets.QMenuBar) if pointer else None


def show_own_menu(bar, visible):
    """UVSpeed adds a menu of its own; the ShellShifter menu replaces it."""
    for action in bar.actions() if bar else ():
        if action.text() == 'UVSpeed' and action.isVisible() != visible:
            action.setVisible(visible)


def attach_menus():
    for parent, panel in editors():
        if not cmds.menu(parent + '|' + panel + MENU, exists=True):
            menu = cmds.menu(panel + MENU, parent=parent, label='ShellShifter')
            cmds.menu(menu, edit=True, postMenuCommand=partial(populate, menu))
        show_own_menu(menu_bar(parent, panel), False)
    if len(loaded()) > 1:  # The separate copy was loaded by hand over the bundled one.
        cmds.unloadPlugin(BUNDLED)


def detach_menus():
    for parent, panel in editors():
        if cmds.menu(parent + '|' + panel + MENU, exists=True):
            cmds.deleteUI(parent + '|' + panel + MENU)
        show_own_menu(menu_bar(parent, panel), True)


class MenuTitle:
    """Stands for the row that a lesson lights and for its switch: the title of the menu."""
    def __init__(self, bar, action):
        self.bar, self.box = bar, bar.actionGeometry(action)

    def mapToGlobal(self, point):
        return self.bar.mapToGlobal(self.box.topLeft() + point)

    def size(self):
        return self.box.size()

    def width(self):
        return self.box.width()

    def isChecked(self):
        return bool(loaded())

    def click(self):
        switch(not self.isChecked())


class MenuLessons:
    """What a Lesson needs from the palette, for a lesson opened from a menu."""
    lesson = None

    def __init__(self, bar, action):
        title = MenuTitle(bar, action)
        self.window, self.rows, self.caps = bar.window(), {'uvspeed': [title]}, {'uvspeed': title}

    def refresh(self):
        """Called when a lesson has been seen: this menu has no marks for it."""

    def open(self):
        import uv_straight_tutorial as tutorial
        import uv_straight_tutorial_clips as clips
        import uv_straight_uvspeed_clip as own
        tutorial.LESSONS['uvspeed'], clips.CLIPS['uvspeed'] = LESSON, own.CLIP
        off = not loaded()
        self.lesson = tutorial.Lesson(self, 'uvspeed', off)
        self.lesson.movie.setSpeed(103)  # Qt waits for the next 15.6 ms tick of Windows: a little early here is on time there, and this clip has a clock in it.
        if off:
            self.lesson.switch = self.rows['uvspeed'][0]


def open_lesson(menu, *unused):
    from uv_straight_menu import after_menu_interaction

    def show():
        for parent, panel in editors():
            bar = menu_bar(parent, panel)
            if menu.endswith(panel + MENU) and bar and bar.isVisible():
                for action in bar.actions():
                    if action.text() == 'ShellShifter':
                        MenuLessons(bar, action).open()
                        return
    after_menu_interaction(show)
