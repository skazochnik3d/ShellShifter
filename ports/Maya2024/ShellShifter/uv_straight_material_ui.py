"""Compact material picker, cooperative scene reads and quick UV selection."""
from collections import OrderedDict
from pathlib import Path
import re
import sys
import time
from PySide2 import QtCore, QtGui, QtWidgets
from uv_straight_qt5 import signals_blocked
import maya.api.OpenMaya as om
import maya.cmds as cmds
from uv_straight_materials import scan, select
from uv_straight_material_groups import sort_key
from uv_straight_icons import icon

_VIEW_OPTION = 'shellShifterMaterialsView'


def _material_sphere(material, texture=None):
    color = QtGui.QColor('#8b9299')
    for attribute in ('baseColor', 'color', 'outColor'):
        plug = material + '.' + attribute
        if not cmds.objExists(plug):
            continue
        try:
            channels = cmds.getAttr(plug)[0]
            color = QtGui.QColor.fromRgbF(*(max(0., min(1., value)) for value in channels[:3]))
            break
        except (RuntimeError, TypeError, ValueError, IndexError):
            continue
    if texture is not None and not texture.isNull():
        color = QtGui.QColor(255, 255, 255, 0)
    elif color.value() < 40:
        color = QtGui.QColor('#42474d')
    pixmap = QtGui.QPixmap(48, 48)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    gradient = QtGui.QRadialGradient(24, 24, 24, 16, 13)
    gradient.setColorAt(0., color.lighter(175))
    gradient.setColorAt(.55, color)
    gradient.setColorAt(.92, color.darker(240))
    gradient.setColorAt(1., QtGui.QColor('#25282a'))
    if texture is not None and not texture.isNull():
        circle = QtGui.QPainterPath()
        circle.addEllipse(2, 2, 44, 44)
        painter.setClipPath(circle)
        scaled = texture.scaled(44, 44, QtCore.Qt.KeepAspectRatioByExpanding,
                                QtCore.Qt.SmoothTransformation)
        painter.drawImage((48 - scaled.width()) // 2, (48 - scaled.height()) // 2, scaled)
        gradient.setColorAt(0., QtGui.QColor(255, 255, 255, 64))
        gradient.setColorAt(.55, QtGui.QColor(0, 0, 0, 0))
        gradient.setColorAt(.92, QtGui.QColor(0, 0, 0, 120))
        gradient.setColorAt(1., QtGui.QColor(0, 0, 0, 180))
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(2, 2, 44, 44)
    painter.end()
    return QtGui.QIcon(pixmap)


def two_lines(text, metrics, width):
    """Wrap a material name at "_" into two lines; a long tail keeps its end ("Glass_" / "…shield_tinted")."""
    if metrics.horizontalAdvance(text) <= width:
        return [text]
    first = ''
    for part in re.split('(?<=_)', text):
        if metrics.horizontalAdvance(first + part) > width:
            break
        first += part
    if not first:
        first = text
        while len(first) > 1 and metrics.horizontalAdvance(first) > width:
            first = first[:-1]
    return [first, metrics.elidedText(text[len(first):], QtCore.Qt.ElideLeft, width)]


class SphereNameDelegate(QtWidgets.QStyledItemDelegate):
    """Sphere on top, the name in up to two lines under it."""
    def sizeHint(self, option, index):
        grid = option.widget.gridSize() if option.widget is not None else QtCore.QSize(72, 72)
        return QtCore.QSize(max(1, grid.width() - 2), max(1, grid.height() - 2))

    def paint(self, painter, option, index):
        view = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(view, index)
        # Copy: PySide hands out the option's own icon, which the next line clears.
        text, sphere = view.text, QtGui.QIcon(view.icon)
        view.text, view.icon = '', QtGui.QIcon()
        widget = view.widget
        style = widget.style() if widget is not None else QtWidgets.QApplication.style()
        style.drawControl(QtWidgets.QStyle.CE_ItemViewItem, view, painter, widget)
        rect = view.rect
        size = widget.iconSize() if widget is not None else QtCore.QSize(36, 36)
        top = rect.top() + 4
        sphere.paint(painter, QtCore.QRect(rect.center().x() - size.width() // 2 + 1, top, size.width(), size.height()))
        painter.save()
        font = QtGui.QFont(view.font)
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QtGui.QColor('#eeeeee' if view.state & QtWidgets.QStyle.State_Selected else '#dedede'))
        metrics = QtGui.QFontMetrics(font)
        step = metrics.ascent() + metrics.descent()
        line = QtCore.QRect(rect.left() + 4, top + size.height() + 2, rect.width() - 8, step)
        for part in two_lines(text, metrics, line.width()):
            painter.drawText(line, QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop, part)
            line.translate(0, step)
        painter.restore()


class SphereNameLine(QtWidgets.QFrame):
    """Full name of the sphere under the pointer, or of the selected one."""
    HINT = 'Point at a sphere to see its full name'

    def __init__(self):
        super().__init__()
        self.setObjectName('materialSphereName')
        self.setFixedHeight(22)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Fixed)
        self.text, self.sphere = '', QtGui.QIcon()

    def show_item(self, item):
        self.text = item.text() if item is not None else ''
        self.sphere = item.icon() if item is not None else QtGui.QIcon()
        self.setAccessibleName(self.text or self.HINT)
        self.setToolTip(self.text)
        self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor('#1d1d1d'))
        painter.drawRoundedRect(QtCore.QRectF(self.rect()), 6, 6)
        left = 7
        if self.text:
            self.sphere.paint(painter, QtCore.QRect(left, (self.height() - 12) // 2, 12, 12))
            left += 18
        painter.setPen(QtGui.QColor('#dedede' if self.text else '#8f8f8f'))
        bounds = QtCore.QRect(left, 0, self.width() - left - 7, self.height())
        text = painter.fontMetrics().elidedText(self.text or self.HINT, QtCore.Qt.ElideMiddle, bounds.width())
        painter.drawText(bounds, QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, text)
        painter.end()


class MaterialSphereGrid(QtWidgets.QListWidget):
    CELL_HEIGHT = 74
    CELL_MIN_WIDTH = 66

    def __init__(self):
        super().__init__()
        self.setObjectName('materialSphereGrid')
        self.setAccessibleName('Material spheres')
        self.setViewMode(QtWidgets.QListView.IconMode)
        self.setMovement(QtWidgets.QListView.Static)
        self.setFlow(QtWidgets.QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QtWidgets.QListView.Adjust)
        self.setIconSize(QtCore.QSize(36, 36))
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setStyleSheet(
            'QListWidget {background:transparent;color:#eee;border:0;outline:0;}'
            'QListWidget::item {padding:3px 2px;border-radius:7px;background:#292929;}'
            'QListWidget::item:hover {background:#363636;}'
            'QListWidget::item:selected {background:#304057;color:#eeeeee;border:1px solid #4a74a8;}')
        self.setItemDelegate(SphereNameDelegate(self))
        self.name_line = SphereNameLine()
        self.setMouseTracking(True)
        self.itemEntered.connect(self.name_line.show_item)
        self.currentItemChanged.connect(lambda *unused: self.show_current())

    def show_current(self):
        if not self.viewport().underMouse():
            self.name_line.show_item(self.currentItem())

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.name_line.show_item(self.currentItem())

    def setVisible(self, visible):
        super().setVisible(visible)
        self.name_line.setVisible(visible)

    def content_width(self):
        # The viewport lags behind a scroll bar policy change, so count the bar directly.
        width = self.width() - 2 * self.frameWidth()
        if self.verticalScrollBarPolicy() == QtCore.Qt.ScrollBarAlwaysOn:
            width -= self.verticalScrollBar().sizeHint().width()
        return width

    def columns(self):
        # As many spheres per row as the panel width holds: three in the popup, more in a wide dock.
        return max(1, self.content_width() // self.CELL_MIN_WIDTH)

    def fit_grid(self):
        # Qt wraps a row that exactly fills the viewport, so leave one spare pixel.
        self.setGridSize(QtCore.QSize(max(1, (self.content_width() - 1) // self.columns()), self.CELL_HEIGHT))

    def resizeEvent(self, event):
        columns = self.columns()
        self.fit_grid()
        super().resizeEvent(event)
        if columns != getattr(self, 'fitted_columns', None):
            self.fit_rows()

    def fit_rows(self):
        # v2: two rows of spheres, the rest scrolls quietly so the sheet below stays put.
        columns = self.fitted_columns = self.columns()
        rows = (sum(not self.item(index).isHidden() for index in range(self.count())) + columns - 1) // columns
        self.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarAlwaysOn if rows > 2 else QtCore.Qt.ScrollBarAlwaysOff)
        self.setFixedHeight(max(1, min(2, rows)) * self.CELL_HEIGHT + 2)
        self.fit_grid()


class MaterialController(QtCore.QObject):
    def __init__(self, window, layout):
        super().__init__(window)
        self.window = window
        self.active = self.stopped = False
        self.dirty = True
        self.steps = None
        self.records = ()
        self.callbacks = []
        self.rename_callbacks = []
        self.selection_request = 0
        self.view = QtWidgets.QWidget()
        self.view.setObjectName('materialBrowser')
        self.view.setStyleSheet(
            'QWidget#materialBrowser { background: transparent; }'
            'QTableWidget#materialRows { border: 0; background: transparent; outline: 0; color: #dedede; }'
            'QTableWidget#materialRows::item { border: 0; padding: 0; background: transparent; }'
            'QTableWidget#materialRows::item:selected { background: transparent; }'
            'QScrollBar:vertical { background: transparent; width: 8px; margin: 0; }'
            'QScrollBar::handle:vertical { background: #666666; border-radius: 4px; min-height: 24px; }'
            'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }'
            'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }')
        from uv_straight_preview import (
            DISPLAY_STYLE, DISPLAY_MENU_STYLE, DisplayButtonFeedback, PaletteRows, palette_card,
        )
        body = PaletteRows(self.view)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(6)
        section = window.sections['materials']
        section.setStyleSheet(DISPLAY_STYLE + DISPLAY_MENU_STYLE)
        header_row = section.layout().itemAt(0).layout()
        section.header.centering_space = 48
        section.content.setSpacing(8)
        library, library_layout = palette_card(self.view, 'materialsLibrary')
        body.addWidget(library)
        toolbar = QtWidgets.QHBoxLayout()
        toolbar.setSpacing(4)
        library_layout.addLayout(toolbar)
        self.search = QtWidgets.QLineEdit()
        self.search.setObjectName('materialSearch')
        self.search.setAccessibleName('Find material')
        self.search.setPlaceholderText('Find material…')
        self.search.setMinimumWidth(0)
        self.search.setFixedHeight(25)
        self.search.setClearButtonEnabled(True)
        lens = QtGui.QPixmap(28, 28)
        lens.fill(QtCore.Qt.transparent)
        painter = QtGui.QPainter(lens)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        painter.setPen(QtGui.QPen(QtGui.QColor('#8b8b8b'), 2.4, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
        painter.drawEllipse(QtCore.QRectF(6, 6, 11, 11))
        painter.drawLine(QtCore.QPointF(16, 16), QtCore.QPointF(22, 22))
        painter.end()
        self.search.addAction(QtGui.QIcon(lens), QtWidgets.QLineEdit.LeadingPosition)
        self.search.textChanged.connect(self.filter_materials)
        self.refresh_button = QtWidgets.QToolButton()
        self.refresh_button.setObjectName('materialRefresh')
        self.refresh_button.setIcon(icon('material_refresh'))
        self.refresh_button.setIconSize(QtCore.QSize(14, 14))
        self.refresh_button.setFixedSize(24, 24)
        self.refresh_button.setToolTip('Refresh assigned materials')
        self.refresh_button.setAccessibleName('Refresh assigned materials')
        self.refresh_button.clicked.connect(self.refresh)
        header_row.insertWidget(header_row.indexOf(section.pin), self.refresh_button)
        DisplayButtonFeedback(self.refresh_button)
        self.refresh_button.setStyleSheet('QToolButton { padding: 0; border-radius: 5px; } '
                                         'QToolButton:hover { background: #525252; }')
        self.sphere_mode = (cmds.optionVar(query=_VIEW_OPTION) == 'spheres'
                            if cmds.optionVar(exists=_VIEW_OPTION) else False)
        from uv_straight_material_texture_ui import segment
        frame, controls = segment(toolbar, ('List', 'Spheres'))
        self.mode_buttons = controls[0].group()
        for control, sphere_mode in zip(controls, (False, True)):
            control.setChecked(sphere_mode == self.sphere_mode)
            control.setToolTip('Show material spheres' if sphere_mode else 'Show material names')
            control.clicked.connect(lambda checked=False, spheres=sphere_mode: self.set_material_view(spheres))
            self.mode_buttons.setId(control, int(sphere_mode))
            DisplayButtonFeedback(control)
        toolbar.addWidget(self.search, 1)
        # Keep the existing selection model for the controller and its callers.
        self.list = QtWidgets.QComboBox(self.view)
        self.list.setObjectName('materialPicker')
        self.list.setAccessibleName('Assigned materials')
        self.list.hide()
        self.list.activated.connect(self.queue_selection)
        self.names = QtWidgets.QListWidget()
        self.names.setObjectName('materialNameList')
        self.names.setAccessibleName('Assigned materials')
        self.names.setIconSize(QtCore.QSize(17, 17))
        self.names.setUniformItemSizes(True)
        self.names.setSpacing(2)
        self.names.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.names.setStyleSheet(
            'QListWidget {background:transparent;color:#eee;border:0;outline:0;}'
            'QListWidget::item {background:#292929;border:1px solid transparent;border-radius:5px;'
            'padding:2px 5px;min-height:17px;}'
            'QListWidget::item:hover {background:#333333;}'
            'QListWidget::item:selected {background:#304057;color:#edf3fb;border-color:#4a74a8;}')
        self.names.itemClicked.connect(self.select_material_item)
        self.names.itemActivated.connect(self.select_material_item)
        library_layout.addWidget(self.names)
        self.spheres = MaterialSphereGrid()
        self.spheres.itemClicked.connect(self.select_sphere)
        self.spheres.itemActivated.connect(self.select_sphere)
        self.spheres.hide()
        library_layout.addWidget(self.spheres)
        library_layout.addWidget(self.spheres.name_line)
        self.names.setVisible(not self.sphere_mode)
        import uv_straight_language as language
        self.empty = language.MessageLabel('No materials with UVs found.')
        self.empty.setWordWrap(True)
        self.empty.setAlignment(QtCore.Qt.AlignCenter)
        self.empty.setMinimumHeight(40)
        self.empty.hide()
        library_layout.addWidget(self.empty)
        self.status = language.MessageLabel('Open this section to read assigned materials.')
        self.status.setWordWrap(True)
        self.status.setStyleSheet('color: #aaaaaa;')
        body.addWidget(self.status)
        self.status.hide()
        layout.addWidget(self.view)
        self.view.installEventFilter(self)
        window.installEventFilter(self)
        window.destroyed.connect(self.stop)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.advance)
        self.poll = QtCore.QTimer(self)
        self.poll.setInterval(150)
        self.poll.timeout.connect(self.check_dirty)
        self.resize_timer=QtCore.QTimer(self)
        self.resize_timer.setSingleShot(True)
        self.resize_timer.setInterval(16)
        self.resize_timer.timeout.connect(lambda:self.window.adjust_popup_size() if hasattr(self.window,'adjust_popup_size') else None)
        from uv_straight_material_texture_ui import TexturePanel
        self.textures=TexturePanel(self,body)
        self.sphere_revision = 0
        self.sphere_jobs = {}
        self.sphere_cache = OrderedDict()
        self.sphere_pool = QtCore.QThreadPool(self)
        self.sphere_pool.setMaxThreadCount(1)
        from uv_straight_texture_reload import start
        if not cmds.about(batch=True):
            start().changed.connect(self.sphere_files_changed)
        # Accept drops both in the designated import zone and in either material view.
        self.drop_surfaces = (self.view, self.names.viewport(), self.spheres.viewport(), self.textures.drop_zone)
        for surface in self.drop_surfaces:
            surface.setAcceptDrops(True)
            surface.installEventFilter(self)

    def eventFilter(self, watched, event):
        if any(watched is surface for surface in getattr(self, 'drop_surfaces', ())):
            kind = event.type()
            if kind == QtCore.QEvent.DragLeave:
                self.textures.set_drop_highlight(False)
            elif kind in (QtCore.QEvent.DragEnter, QtCore.QEvent.DragMove, QtCore.QEvent.Drop):
                from uv_straight_texture_import_ui import mime_paths
                paths = mime_paths(event.mimeData())
                self.textures.set_drop_highlight(bool(paths) and kind != QtCore.QEvent.Drop)
                if paths:
                    if kind == QtCore.QEvent.Drop:
                        self.textures.queue_import(paths)
                    event.acceptProposedAction()
                else:
                    event.ignore()
                return True
        if watched is self.view:
            if event.type() == QtCore.QEvent.Show:
                self.activate()
            elif event.type() == QtCore.QEvent.Hide and not getattr(self.window, 'popup_flag_change', False):
                self.pause()
        if watched is self.window:
            if event.type() == QtCore.QEvent.Close:
                self.stop()
            elif event.type() == QtCore.QEvent.Hide and not getattr(self.window, 'popup_flag_change', False):
                self.pause()
        return False

    def invalidate(self, *unused):
        # DG and scene callbacks only mark stale data. All Maya reads happen
        # later on the GUI thread, outside the triggering Maya operation.
        self.dirty = True
        self.textures.invalidate()

    def activate(self):
        if self.stopped or self.active:
            return
        self.active = True
        self.callbacks = [om.MSceneMessage.addCallback(event, self.invalidate) for event in
                          (om.MSceneMessage.kAfterNew, om.MSceneMessage.kAfterOpen, om.MSceneMessage.kAfterImport)]
        self.callbacks.append(om.MDGMessage.addConnectionCallback(self.invalidate))
        for kind in ('mesh', 'shadingEngine'):
            self.callbacks.append(om.MDGMessage.addNodeAddedCallback(self.invalidate, kind))
            self.callbacks.append(om.MDGMessage.addNodeRemovedCallback(self.invalidate, kind))
        events = set(om.MEventMessage.getEventNames())
        for name in ('Undo', 'Redo', 'NameChanged', 'PolyUVSetChanged', 'PolyUVSetDeleted'):
            if name in events:
                self.callbacks.append(om.MEventMessage.addEventCallback(name, self.invalidate))
        self.poll.start()
        self.refresh()

    @staticmethod
    def remove_callbacks(callbacks):
        for callback in callbacks:
            try:
                om.MMessage.removeCallback(callback)
            except RuntimeError:
                pass
        callbacks.clear()

    def cancel_scan(self):
        self.timer.stop()
        if self.steps is not None:
            self.steps.close()
            self.steps = None

    def pause(self):
        self.active = False
        self.dirty = True
        self.poll.stop()
        self.resize_timer.stop()
        self.cancel_scan()
        self.remove_callbacks(self.callbacks)
        self.remove_callbacks(self.rename_callbacks)
        self.textures.pause()
        self.cancel_sphere_previews()

    def stop(self, *unused):
        self.stopped = True
        try:
            self.pause()
        except RuntimeError:
            self.remove_callbacks(self.callbacks)
            self.remove_callbacks(self.rename_callbacks)

    def check_dirty(self):
        if self.dirty and self.steps is None:
            self.refresh()
        elif self.active and not self.scene_busy():
            self.textures.check_dirty()

    def scene_busy(self):
        packing = sys.modules.get('uv_straight_pack_progress')
        native = sys.modules.get('uv_straight_native')
        transfer = sys.modules.get('uv_straight_transfer_ui')
        return bool((packing is not None and packing.is_running()) or
                    (transfer is not None and transfer.is_running()) or
                    (native is not None and native.uv_edit_busy()))

    def refresh(self, *unused):
        if not self.active or self.stopped:
            self.dirty = True
            return
        self.cancel_scan()
        self.remove_callbacks(self.rename_callbacks)
        self.dirty = False
        self.steps = scan()
        self.timer.start(0)

    def advance(self):
        if not self.active or self.steps is None:
            return
        if self.scene_busy():
            self.timer.start(100)
            return
        deadline = time.perf_counter() + .010
        try:
            while time.perf_counter() < deadline:
                next(self.steps)
        except StopIteration as finished:
            self.steps = None
            self.replace_records(finished.value)
            return
        except Exception as error:
            self.cancel_scan()
            self.status.setText(str(error))
            self.status.show()
            return
        self.timer.start(1)

    def replace_records(self, records):
        current = self.list.currentData()
        selected = current.uuid if current is not None else None
        records = tuple(sorted(records, key=lambda record: (sort_key(record.name), record.uuid)))
        same_items = tuple((record.uuid, record.name) for record in self.records) == tuple(
            (record.uuid, record.name) for record in records)
        self.records = records
        with signals_blocked(self.list):
            if not same_items:
                self.list.clear()
            for index, record in enumerate(records):
                if same_items:
                    self.list.setItemData(index, record)
                else:
                    self.list.addItem(record.name, record)
                self.list.setItemData(index,
                    '{}\nObjects: {} · UV sets: {}'.format(record.name, record.objects, ', '.join(record.uv_sets)),
                    QtCore.Qt.ToolTipRole)
            self.list.setCurrentIndex(next((i for i, record in enumerate(records) if record.uuid == selected), -1))
        for record in records:
            try:
                nodes = om.MSelectionList()
                nodes.add(record.name)
                self.rename_callbacks.append(om.MNodeMessage.addNameChangedCallback(nodes.getDependNode(0), self.invalidate))
            except RuntimeError:
                pass
        self.refresh_material_view()
        self.status.setText('{} material{}'.format(len(records), '' if len(records) == 1 else 's'))
        self.status.hide()
        if same_items:
            self.textures.check_dirty()
        else:
            self.adjust_size()
            self.update_textures()

    def set_material_view(self, spheres):
        if self.sphere_mode == spheres:
            return
        self.sphere_mode = spheres
        cmds.optionVar(stringValue=(_VIEW_OPTION, 'spheres' if spheres else 'list'))
        self.refresh_material_view()
        self.adjust_size()

    def sphere_files_changed(self, paths):
        from uv_straight_texture_reload import path_key
        for key in tuple(self.sphere_cache):
            if path_key(key[0]) in paths:
                del self.sphere_cache[key]
        if self.active and self.sphere_mode:
            self.invalidate()

    def cancel_sphere_previews(self):
        self.sphere_revision += 1
        self.sphere_pool.clear()
        self.sphere_jobs.clear()

    def refresh_material_view(self, *unused):
        self.cancel_sphere_previews()
        identities = tuple((record.uuid, record.name) for record in self.records)
        for widget in (self.names, self.spheres):
            items = tuple(widget.item(index).data(QtCore.Qt.UserRole) for index in range(widget.count()))
            if items != identities:
                widget.clear()
                for record in self.records:
                    item = QtWidgets.QListWidgetItem(_material_sphere(record.name), record.name)
                    item.setData(QtCore.Qt.UserRole, (record.uuid, record.name))
                    item.setToolTip(record.name)
                    widget.addItem(item)
        self.sync_sphere_selection()
        self.filter_materials()
        if not self.sphere_mode:
            return
        from uv_straight_material_texture_ui import ThumbnailTask
        from uv_straight_material_textures import input_spec, parked_input, preview_path, upstream_file

        for index, record in enumerate(self.records):
            item = self.spheres.item(index)
            item.setIcon(_material_sphere(record.name))
            try:
                plug, _, _ = input_spec(record.name, 'base_color')
                file, candidates = upstream_file(plug)
                if not candidates:
                    file, _ = upstream_file(parked_input(plug, 'base_color'))
                path = preview_path(cmds.getAttr(file + '.fileTextureName')) if file else ''
                if not path:
                    continue
                stat = Path(path).stat()
            except (RuntimeError, ValueError, OSError):
                continue
            key = (path, stat.st_mtime_ns, stat.st_size)
            if key in self.sphere_cache:
                item.setIcon(_material_sphere(record.name, self.sphere_cache[key]))
                self.sphere_cache.move_to_end(key)
                continue
            if path in self.sphere_jobs:
                self.sphere_jobs[path][1].append(index)
                continue
            task = ThumbnailTask(key, self.sphere_revision)
            self.sphere_jobs[path] = (task, [index])
            task.signals.ready.connect(self.sphere_preview_ready)
            self.sphere_pool.start(task)

    @QtCore.Slot(object, object, object)
    def sphere_preview_ready(self, key, revision, image):
        if revision != self.sphere_revision:
            return
        job = self.sphere_jobs.pop(key[0], None)
        if job is None:
            return
        if image.isNull():
            from uv_straight_material_texture_ui import maya_thumbnail
            image = maya_thumbnail(key[0])
        self.sphere_cache[key] = image
        while len(self.sphere_cache) > 80:
            self.sphere_cache.popitem(last=False)
        if image.isNull():
            return
        for index in job[1]:
            art = _material_sphere(self.records[index].name, image)
            self.spheres.item(index).setIcon(art)
            self.names.item(index).setIcon(art)

    def filter_materials(self):
        query = self.search.text().strip().casefold()
        count = 0
        for index, record in enumerate(self.records):
            visible = query in record.name.casefold()
            count += int(visible)
            for widget in (self.names, self.spheres):
                item = widget.item(index)
                if item is not None:
                    item.setHidden(not visible)
        row_height = next((self.names.sizeHintForRow(index) for index in range(self.names.count())
                           if not self.names.item(index).isHidden()), 24)
        self.names.setFixedHeight(min(5, max(1, count)) * (max(20, row_height) + 2 * self.names.spacing()) + 4)
        self.spheres.fit_rows()
        self.names.setVisible(bool(count) and not self.sphere_mode)
        self.spheres.setVisible(bool(count) and self.sphere_mode)
        self.empty.setText('No matching materials.' if query and self.records else 'No materials with UVs found.')
        self.empty.setVisible(not count)
        self.adjust_size()

    def sync_sphere_selection(self):
        self.names.setCurrentRow(self.list.currentIndex())
        self.spheres.setCurrentRow(self.list.currentIndex())

    def select_material_item(self, item):
        self.list.setCurrentIndex(self.names.row(item))
        self.queue_selection()

    def select_sphere(self, item):
        self.list.setCurrentIndex(self.spheres.row(item))
        self.queue_selection()

    def adjust_size(self):
        if hasattr(self.window, 'adjust_popup_size'):
            # Coalesce requests after Qt propagates size hints through the
            # scroll area. A zero-delay callback can still see the old height.
            self.resize_timer.start()

    def queue_selection(self, index=None, *unused):
        # Only user activation selects UVs; scans and scene refreshes never do.
        self.sync_sphere_selection()
        self.update_textures()
        self.selection_request += 1
        revision = self.selection_request
        record = self.list.currentData()
        records = (record,) if record is not None else ()
        def apply():
            if not self.stopped and revision == self.selection_request:
                if self.scene_busy():
                    QtCore.QTimer.singleShot(50, apply)
                else:
                    self.select_uvs(records)
        QtCore.QTimer.singleShot(0, apply)

    def update_textures(self, *unused):
        self.textures.set_material(self.list.currentData())

    def select_uvs(self, records):
        try:
            uvs, objects = select(records)
            self.status.setText('Selected: {} UVs · {} object{}'.format(uvs, objects, '' if objects == 1 else 's'))
            self.status.hide()
        except (RuntimeError, ValueError, TypeError) as error:
            self.status.setText(str(error))
            self.status.show()
            self.dirty = True
