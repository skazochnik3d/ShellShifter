"""Compact texture cards and asynchronous image thumbnails for Materials."""
import ctypes
from contextlib import contextmanager
from html import escape
from pathlib import Path
from collections import OrderedDict
from PySide6 import QtCore,QtGui,QtWidgets
from shiboken6 import isValid
import maya.cmds as cmds
import maya.api.OpenMaya as om
from uv_straight_icons import icon
import uv_straight_material_textures as textures
import uv_straight_texture_reload as texture_reload
from uv_straight_texture_import_ui import TextureImportDialog, mime_paths
CARD_BORDER = '#414141'
BUTTON_STYLE = (
    'QPushButton { background:#3c3c3c; color:#f0f0f0; border:1px solid #494949; border-radius:7px;'
    'padding:0 7px; min-height:26px; max-height:26px; }'
    'QPushButton:hover { background:#494949; } QPushButton:checked { background:#354d70; }'
    'QPushButton:focus { border:1px solid #8098b4; }'
    'QPushButton:disabled { background:#444444; color:#979797; }')
PRIMARY_STYLE = BUTTON_STYLE + (
    'QPushButton { background:#344d6b; color:#f2f7ff; border-color:#577aa6; }'
    'QPushButton:hover { background:#405e82; }'
    'QPushButton:disabled { background:#2e2e2e; color:#969696; }')
ICON_STYLE = (
    'QToolButton { background:transparent; border:0; padding:0; }'
    'QToolButton:hover { background:#5c5c5c; border-radius:5px; }'
    'QToolButton:focus { border:1px solid #8098b4; border-radius:5px; }')
# Materials v2 (DeepSeek/design/materials-v2.html): quiet row controls, segmented filters, task bar.
MINI_STYLE = (
    'QToolButton { background:transparent; border:0; border-radius:5px; padding:0; }'
    'QToolButton:hover { background:#343434; }'
    'QToolButton:focus { border:1px solid #8098b4; }')
REMOVE_STYLE = MINI_STYLE + 'QToolButton:hover { background:#3d2b2b; }'
SEG_FRAME_STYLE = ('QFrame#materialSegment { background:#1d1d1d; border:1px solid #151515;'
                   'border-radius:7px; }')
SEG_BUTTON_STYLE = (
    'QToolButton { background:transparent; border:1px solid transparent; border-radius:5px; color:#a4a4a4;'
    'padding:0 5px; min-height:20px; max-height:20px; }'
    'QToolButton:hover { background:#2b2b2b; color:#dcdcdc; }'
    'QToolButton:checked { background:#3b526e; color:#f1f6ff; }'
    'QToolButton:focus { border-color:#8098b4; }')
FLAT_STYLE = (
    'QPushButton { background:transparent; border:0; border-radius:5px; color:#a4a4a4; padding:0 4px;'
    'min-height:22px; max-height:22px; }'
    'QPushButton:hover { background:#333333; color:#ececec; }'
    'QPushButton:focus { border:1px solid #8098b4; }'
    'QPushButton:disabled { color:#5c5c5c; }')
CHOOSE_STYLE = (
    'QPushButton#materialChooseTextures { background:#202020; border:1px dashed #696969; border-radius:12px;'
    'min-height:40px; max-height:40px; }'
    'QPushButton#materialChooseTextures:hover { background:#262626; border-color:#7d7d7d; }'
    'QPushButton#materialChooseTextures:focus { border-color:#8098b4; }'
    'QPushButton#materialChooseTextures[dragging="true"] { background:#2b3d55; border:1px solid #86b9ff; }')
CONVERT_STYLE = (
    'QPushButton { background:transparent; border:0; border-radius:6px; color:#dedede;'
    'padding:0 24px 0 6px; min-height:28px; max-height:28px; text-align:left; }'
    'QPushButton:hover { background:#333333; }'
    'QPushButton:checked { background:transparent; }'
    'QPushButton:focus { border:1px solid #8098b4; }')


class FitToolButton(QtWidgets.QToolButton):
    """Shows its full label when there is room and a short one in a narrow dock."""
    short = ''

    def __init__(self):
        super().__init__()
        # Tool buttons are fixed-width by default; this one may shrink to its short label.
        self.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Fixed)

    def set_labels(self, full, short):
        self.full, self.short = full, short
        self.setText(short)
        self.short_width = super().sizeHint().width()
        self.setText(full)
        self.full_width = super().sizeHint().width()
        self.updateGeometry()
        self.fit()

    def sizeHint(self):
        hint = super().sizeHint()
        if self.short:
            hint.setWidth(self.full_width)
        return hint

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        if self.short:
            hint.setWidth(self.short_width)
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        if self.short:
            text = self.full if self.width() >= self.full_width else self.short
            if text != self.text():
                self.setText(text)


def segment(parent_layout, labels, button_class=QtWidgets.QToolButton):
    """Dark well with exclusive pill buttons, as List/Spheres and the map filter in v2."""
    frame = QtWidgets.QFrame()
    frame.setObjectName('materialSegment')
    frame.setStyleSheet(SEG_FRAME_STYLE)
    row = QtWidgets.QHBoxLayout(frame)
    row.setContentsMargins(2, 2, 2, 2)
    row.setSpacing(2)
    group = QtWidgets.QButtonGroup(frame)
    group.setExclusive(True)
    buttons = []
    for label in labels:
        button = button_class()
        button.setText(label)
        button.setCheckable(True)
        button.setStyleSheet(SEG_BUTTON_STYLE)
        button.setCursor(QtCore.Qt.PointingHandCursor)
        group.addButton(button)
        row.addWidget(button)
        buttons.append(button)
    parent_layout.addWidget(frame)
    return frame, buttons


def plus_icon():
    pixmap = QtGui.QPixmap(24, 24)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.setPen(QtGui.QPen(QtGui.QColor('#cfcfcf'), 2.2, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
    painter.drawLine(12, 4, 12, 20)
    painter.drawLine(4, 12, 20, 12)
    painter.end()
    return QtGui.QIcon(pixmap)


def texture_dialog_directory(texture_path=''):
    scene = cmds.file(query=True, sceneName=True)
    if scene:
        scene_path = Path(scene)
        if scene_path.is_absolute():
            return str(scene_path.parent)
    if texture_path:
        return str(Path(texture_path).parent)
    if cmds.optionVar(exists='ssMaterialTextureDirectory'):
        return str(cmds.optionVar(query='ssMaterialTextureDirectory'))
    return ''


def maya_thumbnail(path):
    """Fallback for formats missing from Maya's Qt image plugins."""
    source = om.MImage()
    try:
        source.readFromFile(path, om.MImage.kByte)
        width, height = source.getSize()
        depth = source.depth()
        formats = {3: QtGui.QImage.Format_RGB888, 4: QtGui.QImage.Format_RGBA8888}
        if not width or not height or depth not in formats or not source.pixels():
            return QtGui.QImage()
        data = ctypes.string_at(source.pixels(), width * height * depth)
        image = QtGui.QImage(data, width, height, width * depth, formats[depth])
        return image.scaled(64, 64, QtCore.Qt.KeepAspectRatio,
                            QtCore.Qt.SmoothTransformation).mirrored(False, True).copy()
    except (RuntimeError, ValueError, OSError):
        return QtGui.QImage()


class ThumbnailSignals(QtCore.QObject):
    ready=QtCore.Signal(object,object,object)


class ThumbnailTask(QtCore.QRunnable):
    def __init__(self,key,revision):
        super().__init__();self.key=key;self.revision=revision;self.signals=ThumbnailSignals()
    def run(self):
        image=QtGui.QImage()
        try:
            reader=QtGui.QImageReader(self.key[0]);reader.setAutoTransform(True)
            size=reader.size()
            if size.isValid():reader.setScaledSize(size.scaled(96,96,QtCore.Qt.KeepAspectRatio))
            image=reader.read()
            if not image.isNull():image=image.scaled(64,64,QtCore.Qt.KeepAspectRatio,QtCore.Qt.SmoothTransformation)
        except Exception:image=QtGui.QImage()
        finally:
            try:self.signals.ready.emit(self.key,self.revision,image)
            except RuntimeError:pass


CONVERT_EXTENSIONS = {'.tif', '.tiff', '.tga', '.png'}


def conversion_paths(mime):
    """Dropped files and the top level of dropped folders that the converter reads."""
    found = []
    for path in map(Path, mime_paths(mime)):
        for item in (sorted(path.iterdir()) if path.is_dir() else (path,)):
            if item.is_file() and item.suffix.lower() in CONVERT_EXTENSIONS:
                found.append(str(item))
    return tuple(found)


class ConversionSignals(QtCore.QObject):
    finished = QtCore.Signal(int, object)
    progress = QtCore.Signal(int, int)


class ConversionTask(QtCore.QRunnable):
    def __init__(self, paths, directory, size, fmt, depth):
        super().__init__()
        self.paths = paths
        self.settings = directory, size, fmt, depth
        self.signals = ConversionSignals()

    def run(self):
        try:
            from uv_straight_texture_convert import convert_batch
            count, errors = convert_batch(self.paths, *self.settings, progress=self.signals.progress.emit)
        except ImportError as error:
            count, errors = 0, [str(error)]
        self.signals.finished.emit(count, errors)


class TypeNameEdit(QtWidgets.QLineEdit):
    cancelled=QtCore.Signal()
    def keyPressEvent(self,event):
        if event.key()==QtCore.Qt.Key_Escape:self.clear();self.cancelled.emit();event.accept()
        else:super().keyPressEvent(event)


class TexturesToggle(QtWidgets.QToolButton):
    def paintEvent(self, event):
        option = QtWidgets.QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = ''
        option.icon = QtGui.QIcon()
        painter = QtWidgets.QStylePainter(self)
        painter.drawComplexControl(QtWidgets.QStyle.CC_ToolButton, option)
        self.icon().paint(painter, QtCore.QRect(1, (self.height()-12)//2, 12, 12))
        title, separator, count = self.text().partition(' · ')
        painter.setPen(QtGui.QColor('#f0f0f0' if self.isEnabled() else '#979797'))
        text_rect = self.rect().adjusted(16, 0, 0, 0)
        painter.drawText(text_rect, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, title)
        if separator:
            text_rect.setLeft(text_rect.left() + painter.fontMetrics().horizontalAdvance(title) + 4)
            painter.setPen(QtGui.QColor('#bdbdbd'))
            painter.drawText(text_rect, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, '· ' + count)


class TextureCard(QtWidgets.QWidget):
    ROW_HEIGHT = 26

    def __init__(self,panel,row,first=False):
        super().__init__(panel);self.panel=panel;self.row=row;self.hovered=False;self.dragged=False
        self.first = first
        self.preview_key = None
        self.setFixedHeight(self.ROW_HEIGHT);self.setMinimumWidth(0)
        self.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
        self.setAcceptDrops(True);self.setMouseTracking(True);self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setCursor(QtCore.Qt.PointingHandCursor);self.setAccessibleName(row['label'])
        detail=row['path'] or ('Composite network: '+', '.join(row['files']) if row['connected'] else 'No texture connected')
        if row['auxiliary']:detail+='\nAuxiliary material map; does not affect shading.'
        if not row['auxiliary']:detail+='\nMaya shader input.'
        if row['key']=='base_color':detail+='\nBase Color / Albedo'
        if row['connected']:detail+='\nFile channel: '+dict(textures.CHANNELS)[row['channel']]
        self.base_tooltip=row['label']+'\n'+detail+'\nLeft-click to choose a file, or drag and drop a file.'
        self.setToolTip(self.base_tooltip)
        self.eye_button=None
        self.remove_button=None
        if row['connected']:
            self.eye_button = QtWidgets.QToolButton(self)
            self.eye_button.setObjectName('textureVisibility')
            self.eye_button.setIcon(icon('material_eye_off' if row['muted'] else 'material_eye'))
            self.eye_button.setIconSize(QtCore.QSize(13,13))
            action = 'Show ' if row['muted'] else 'Hide '
            self.eye_button.setAccessibleName(action+row['label'])
            self.eye_button.setToolTip(action+row['label']+' on the material')
            self.eye_button.setCursor(QtCore.Qt.PointingHandCursor)
            self.eye_button.setStyleSheet(MINI_STYLE)
            self.eye_button.clicked.connect(
                lambda: self.panel.mutate(lambda material: textures.set_slot_visible(material, row['key'], row['muted']))
            )
            self.remove_button=QtWidgets.QToolButton(self)
            self.remove_button.setObjectName('removeTextureSlot')
            self.remove_button.setIcon(icon('material_close'))
            self.remove_button.setIconSize(QtCore.QSize(11,11))
            self.remove_button.setAccessibleName('Remove '+row['label'])
            self.remove_button.setToolTip('Disconnect '+row['label']+' from this slot. One Undo restores the map.')
            self.remove_button.setStyleSheet(REMOVE_STYLE)
            self.remove_button.clicked.connect(lambda:self.panel.mutate(lambda material:textures.detach(material,row['key'])))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        top = (self.height()-20)//2
        if self.remove_button is not None:
            self.remove_button.setGeometry(self.width()-22,top,20,20)
        if self.eye_button is not None:
            self.eye_button.setGeometry(self.width()-44,top,20,20)

    def set_preview(self,image):
        if self.preview_key == image.cacheKey():
            return
        self.preview_key = image.cacheKey()
        if image.isNull():
            self.setToolTip(self.base_tooltip+'\nCould not read the preview. Check the file path and image format.')
            return
        buffer = QtCore.QBuffer()
        buffer.open(QtCore.QIODevice.WriteOnly)
        if image.save(buffer, 'PNG'):
            data = bytes(buffer.data().toBase64()).decode('ascii')
            description = escape(self.base_tooltip).replace('\n', '<br>')
            self.setToolTip(f'<div><img src="data:image/png;base64,{data}"><br>{description}</div>')

    def paintEvent(self,event):
        painter=QtGui.QPainter(self);painter.setRenderHint(QtGui.QPainter.Antialiasing)
        rect=QtCore.QRectF(self.rect())
        connected = self.row['connected']
        muted = self.row['muted']
        if not self.first:
            painter.fillRect(QtCore.QRectF(0, 0, rect.width(), 1), QtGui.QColor('#2f2f2f'))
        if self.hovered or self.dragged or self.row.get('previewing'):
            painter.setPen(QtGui.QPen(QtGui.QColor('#6da9fa'), 1.) if self.dragged else QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor('#2c2c2c'))
            painter.drawRoundedRect(rect.adjusted(.5, 1.5, -.5, -.5), 5, 5)
        swatch_rect = QtCore.QRectF(4, (self.height()-14)/2, 14, 14)
        if connected:
            swatch = self.row.get('color') or ('#a5a69a' if self.row['key']=='base_color' else '#8172c6')
            painter.setOpacity(.38 if muted else 1.)
            painter.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, 102), 1.))
            painter.setBrush(QtGui.QColor(swatch))
            painter.drawRoundedRect(swatch_rect, 4, 4)
            painter.setOpacity(1.)
            first_control = next(control for control in (self.eye_button, self.remove_button)
                                 if control is not None)
            right = first_control.x()-6
        else:
            painter.setPen(QtGui.QPen(QtGui.QColor('#4a4a4a'), 1.))
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawRoundedRect(swatch_rect.adjusted(.5, .5, -.5, -.5), 4, 4)
            # "+" marks an empty slot that a click or a drop fills.
            painter.setPen(QtGui.QPen(QtGui.QColor('#9a9a9a'), 1.4, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
            cx, cy = self.width()-12, self.height()/2
            painter.drawLine(QtCore.QPointF(cx-4, cy), QtCore.QPointF(cx+4, cy))
            painter.drawLine(QtCore.QPointF(cx, cy-4), QtCore.QPointF(cx, cy+4))
            right = self.width()-24
        left = 26
        font = QtGui.QFont(self.font())
        font.setBold(connected)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        label = metrics.elidedText(self.row['label'], QtCore.Qt.ElideRight, max(0, right-left))
        painter.setPen(QtGui.QColor(('#8a8a8a' if muted else '#e3e3e3') if connected else '#858585'))
        painter.drawText(QtCore.QRectF(left, 0, max(0, right-left), self.height()),
                         QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, label)
        detail = (Path(self.row['path']).name if self.row['path'] else ', '.join(self.row['files'])) if connected else 'Not connected'
        detail_left = left + metrics.horizontalAdvance(label) + 6
        if detail and right-detail_left > 12:
            painter.setFont(self.font())
            painter.setPen(QtGui.QColor('#6c6c6c' if muted or not connected else '#8f8f8f'))
            text = painter.fontMetrics().elidedText(detail, QtCore.Qt.ElideMiddle, int(right-detail_left))
            painter.drawText(QtCore.QRectF(detail_left, 0, right-detail_left, self.height()),
                             QtCore.Qt.AlignVCenter | QtCore.Qt.AlignLeft, text)
        painter.end()

    def enterEvent(self,event):self.hovered=True;self.update();super().enterEvent(event)
    def leaveEvent(self,event):self.hovered=False;self.update();super().leaveEvent(event)
    def mouseReleaseEvent(self,event):
        if event.button()==QtCore.Qt.LeftButton and self.rect().contains(event.position().toPoint()):self.panel.choose_file(self.row['key']);event.accept()
        else:super().mouseReleaseEvent(event)
    def keyPressEvent(self,event):
        if event.key() in (QtCore.Qt.Key_Return,QtCore.Qt.Key_Enter,QtCore.Qt.Key_Space):self.panel.choose_file(self.row['key']);event.accept()
        else:super().keyPressEvent(event)
    @staticmethod
    def dropped_file(mime):
        urls=mime.urls() if mime.hasUrls() else []
        if len(urls)!=1 or not urls[0].isLocalFile():return None
        path=urls[0].toLocalFile()
        return path if Path(path).suffix.lower() in textures.EXTENSIONS and Path(path).is_file() else None
    def dragEnterEvent(self,event):
        if mime_paths(event.mimeData()):self.dragged=True;self.update();event.acceptProposedAction()
        else:event.ignore()
    def dragLeaveEvent(self,event):self.dragged=False;self.update();event.accept()
    def dropEvent(self,event):
        self.dragged=False;self.update();path=self.dropped_file(event.mimeData())
        if path:self.panel.queue_attach(self.row['key'],path);event.acceptProposedAction()
        elif mime_paths(event.mimeData()):self.panel.queue_import(mime_paths(event.mimeData()));event.acceptProposedAction()
        else:event.ignore()
    def contextMenuEvent(self, event):
        event.accept()
        self.panel.open_slot_menu(event.globalPos(), self.row['key'])


class TexturePanel(QtWidgets.QFrame):
    MAX_ROWS = 7

    def __init__(self,controller,layout,tray_layout=None):
        super().__init__();self.controller=controller;self.material_uuid=None;self.cards={};self.signature=None
        if not cmds.optionVar(exists='ssMaterialTextureLayout') or cmds.optionVar(query='ssMaterialTextureLayout')!='connected':
            cmds.optionVar(stringValue=('ssMaterialTextureLayout','connected'))
            cmds.optionVar(intValue=('ssMaterialTexturesCollapsed',0))
        self.collapsed=False  # v2: the sheet always shows the maps of the selected material
        self.show_all=bool(cmds.optionVar(query='ssMaterialTextureShowAll')) if cmds.optionVar(exists='ssMaterialTextureShowAll') else False
        self.import_open=False
        self.dirty=True;self.callbacks=[];self.revision=0;self.pending={};self.cache=OrderedDict()
        self.pool=QtCore.QThreadPool(self);self.pool.setMaxThreadCount(2)
        from uv_straight_preview import DisplayButtonFeedback, PaletteDisclosure
        self.setObjectName('materialTexturePanel')
        self.setProperty('displayCard', True)
        self.setAcceptDrops(True)
        body=QtWidgets.QVBoxLayout(self);body.setContentsMargins(8,7,8,7);body.setSpacing(5)
        # Maps: the only scrolling area of the sheet.
        self.content=QtWidgets.QWidget();self.content.setObjectName('materialMaps')
        self.content.setStyleSheet('QWidget#materialMaps {background:transparent;}')
        content_body=QtWidgets.QVBoxLayout(self.content);content_body.setContentsMargins(0,0,0,0);content_body.setSpacing(0)
        self.grid=QtWidgets.QGridLayout();self.grid.setSpacing(0);content_body.addLayout(self.grid)
        content_body.addStretch(1)
        self.maps=QtWidgets.QScrollArea();self.maps.setObjectName('materialMapsScroll')
        self.maps.setWidget(self.content);self.maps.setWidgetResizable(True)
        self.maps.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.maps.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.maps.setStyleSheet(
            'QScrollArea#materialMapsScroll {background:transparent;border:0;}'
            'QScrollBar:vertical {background:transparent;width:4px;margin:0;}'
            'QScrollBar::handle:vertical {background:#3c3c3c;border-radius:2px;min-height:18px;}'
            'QScrollBar::handle:vertical:hover {background:#575757;}'
            'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {height:0;}'
            'QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {background:transparent;}')
        self.maps.viewport().setAutoFillBackground(False)
        self.maps.hide()
        body.addWidget(self.maps)
        from uv_straight_language import MessageLabel
        self.empty=MessageLabel();self.empty.setAlignment(QtCore.Qt.AlignCenter);self.empty.setWordWrap(True)
        self.empty.setStyleSheet('color:#a4a4a4;padding:8px 10px;');self.empty.hide();body.addWidget(self.empty)
        self.entry=TypeNameEdit();self.entry.setPlaceholderText('Slot name');self.entry.setMaxLength(40);self.entry.setMinimumWidth(0)
        self.entry.setAccessibleName('Texture slot name')
        self.entry.returnPressed.connect(self.add_type)
        self.entry.cancelled.connect(self.cancel_add_type)
        self.entry.hide()
        body.addWidget(self.entry)
        rule=QtWidgets.QFrame();rule.setFixedHeight(1);rule.setStyleSheet('background:#2f2f2f;border:0;')
        body.addWidget(rule)
        header=QtWidgets.QHBoxLayout();header.setContentsMargins(0,0,0,0);header.setSpacing(3)
        _, (self.connected_button, self.all_button) = segment(header, ('Connected', 'All'), FitToolButton)
        self.connected_button.setToolTip('Show maps connected to the selected material')
        self.all_button.setToolTip('Show every texture slot of the material')
        self.connected_button.clicked.connect(lambda: self.toggle_all_maps(False))
        self.all_button.clicked.connect(lambda: self.toggle_all_maps(True))
        header.addStretch(1)
        self.clear_button=QtWidgets.QPushButton('Clear')
        self.clear_button.setStyleSheet(FLAT_STYLE)
        self.clear_button.setToolTip('Disconnect all textures from the selected material. One Undo restores them.')
        self.clear_button.clicked.connect(lambda:self.mutate(textures.clear_textures))
        body.addLayout(header)
        if not cmds.about(batch=True):
            texture_reload.start().changed.connect(self.texture_files_changed)
        layout.addWidget(self)
        self.hide()

        self.import_review = None
        # Tasks: always in place under the sheet.
        actions=QtWidgets.QHBoxLayout();actions.setContentsMargins(0,0,0,0);actions.setSpacing(6)
        self.import_button = QtWidgets.QPushButton()
        self.import_button.setObjectName('materialChooseTextures')
        self.import_button.setAccessibleName('Choose textures… or drop files here')
        caption = QtWidgets.QHBoxLayout(self.import_button)
        caption.setContentsMargins(8, 0, 8, 0)
        caption.setSpacing(6)
        caption.addStretch(1)
        plus = QtWidgets.QLabel();plus.setPixmap(plus_icon().pixmap(11, 11))
        title = QtWidgets.QLabel('Choose textures…');title.setStyleSheet('color:#dedede;font-weight:600;')
        hint = QtWidgets.QLabel('or drop files here');hint.setStyleSheet('color:#8f8f8f;')
        for part in (plus, title, hint):
            part.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
            caption.addWidget(part, 0, QtCore.Qt.AlignVCenter)
        caption.addStretch(1)
        import_hint = ('Match texture files to materials by name, then review assignments and replacements.\n'
                       'Drop files here or anywhere on the Materials panel.')
        self.import_button.setToolTip(import_hint)
        self.import_button.setStyleSheet(CHOOSE_STYLE)
        self.import_button.setMinimumWidth(0)
        self.import_button.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.import_button.clicked.connect(self.choose_import)
        self.import_button.setAcceptDrops(True)
        self.import_button.installEventFilter(self)
        # The choose button is the visible drop target; it lights up during a drag.
        self.drop_zone = self.import_button
        actions.addWidget(self.import_button,1)
        layout.addLayout(actions)
        from uv_straight_language import MessageLabel
        self.status=MessageLabel();self.status.setWordWrap(True);self.status.hide()
        self.status.setStyleSheet('color:#a4a4a4;')
        self.add_texture_tools(layout, header, actions)
        layout.addWidget(self.status)
        for button in (self.import_button, self.clear_button, self.connected_button, self.all_button):
            DisplayButtonFeedback(button)
        self.update_header()

    def add_texture_tools(self, layout, header, actions):
        from uv_straight_preview import DisplayButtonFeedback, DisplayComboBox, PaletteDisclosure, palette_card
        self.tool_mode = ''
        convert_card, convert_layout = palette_card(self.controller.view, 'materialConversionCard')
        convert_layout.setContentsMargins(5, 4, 5, 4)
        self.convert_button = QtWidgets.QPushButton('Convert textures')
        self.convert_button.setIcon(icon('material_convert'))
        self.convert_button.setCheckable(True)
        self.convert_button.setIconSize(QtCore.QSize(13,13))
        self.convert_button.setStyleSheet(CONVERT_STYLE)
        chevron_row = QtWidgets.QHBoxLayout(self.convert_button)
        chevron_row.setContentsMargins(0, 0, 8, 0)
        chevron_row.addStretch(1)
        self.convert_chevron = QtWidgets.QLabel()
        self.convert_chevron.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents)
        self.convert_chevron.setPixmap(icon('material_chevron').pixmap(11, 11))
        chevron_row.addWidget(self.convert_chevron)
        self.convert_button.clicked.connect(lambda checked=False: self.toggle_tools('convert'))
        DisplayButtonFeedback(self.convert_button)
        self.convert_button.setToolTip('Choose image files, conversion settings, and an output folder.')
        # One eye for the selected material: hides every assigned map, or shows them all again.
        self.view_button = QtWidgets.QToolButton()
        self.view_button.setObjectName('textureVisibilityAll')
        self.view_button.setIcon(icon('material_eye'))
        self.view_button.setIconSize(QtCore.QSize(13,13))
        self.view_button.setFixedSize(22,22)
        self.view_button.setStyleSheet(MINI_STYLE)
        self.view_button.clicked.connect(self.toggle_all_visibility)
        DisplayButtonFeedback(self.view_button)
        header.addWidget(self.view_button)
        header.addWidget(self.clear_button)
        convert_layout.addWidget(self.convert_button)
        layout.addWidget(convert_card)
        self.conversion_widget = QtWidgets.QFrame()
        self.conversion_widget.setObjectName('textureConversionPanel')
        self.conversion_widget.setStyleSheet(
            'QFrame#textureConversionPanel {background:#2c2c2c;border:1px solid #4a4a4a;border-radius:11px;}'
            'QFrame#textureConversionPanel[dragging="true"] {background:#2b3d55;border:1px solid #86b9ff;}')
        self.conversion_widget.setAcceptDrops(True)
        self.conversion_widget.installEventFilter(self)
        self.conversion_widget.hide()
        convert_layout.addWidget(self.conversion_widget)
        self.conversion_reveal = PaletteDisclosure(self.conversion_widget, self.controller.window)
        content = QtWidgets.QVBoxLayout(self.conversion_widget)
        content.setContentsMargins(8,7,8,8)
        content.setSpacing(0)
        content.addSpacing(4)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(5)
        content.addLayout(row)
        self.convert_size = DisplayComboBox()
        self.convert_size.setToolTip('Output size on the longest side. A 2:1 map at 2K becomes 2048 × 1024.')
        for label, size in (('Source', 0), ('512', 512), ('1K', 1024), ('2K', 2048),
                            ('4K', 4096), ('8K', 8192)):
            self.convert_size.addItem(label, size)
        self.convert_size.setCurrentIndex(self.convert_size.findData(2048))
        self.convert_format = DisplayComboBox()
        self.convert_format.setToolTip('Output file format')
        for fmt in ('TGA', 'TIFF', 'PNG'):
            self.convert_format.addItem(fmt, 'tif' if fmt == 'TIFF' else fmt.lower())
        self.convert_depth = DisplayComboBox()
        self.convert_depth.setToolTip('Bits per channel. TGA supports 8 bit.')
        for depth in (8, 16):
            self.convert_depth.addItem('{} bit'.format(depth), depth)
        self.convert_format.currentIndexChanged.connect(self.update_conversion_depth)
        self.update_conversion_depth()
        for label, control, stretch in (('Size',self.convert_size,85), ('Format',self.convert_format,115),
                                        ('Depth',self.convert_depth,100)):
            column = QtWidgets.QVBoxLayout()
            column.setSpacing(3)
            caption = QtWidgets.QLabel(label)
            caption.setStyleSheet('color:#bdbdbd;')
            caption.setBuddy(control)
            control.setAccessibleName('Conversion ' + label.lower())
            column.addWidget(caption)
            control.setMinimumWidth(0)
            control.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Fixed)
            control.setFixedHeight(27)
            column.addWidget(control)
            row.addLayout(column,stretch)
        content.addSpacing(7)
        from uv_straight_language import MessageLabel
        note = MessageLabel('<b style="color:#d5d5d5">Writes new files.</b> The originals stay untouched; '
                                'you pick the destination when you save.')
        note.setWordWrap(True)
        note.setStyleSheet('color:#a4a4a4;')
        content.addWidget(note)
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(5)
        content.addSpacing(7)
        self.convert_files_button = QtWidgets.QPushButton('Input files…')
        self.convert_files_button.setAccessibleName('Choose files to convert')
        self.convert_files_button.setIcon(icon('material_folder'))
        self.convert_files_button.setIconSize(QtCore.QSize(14,14))
        self.convert_files_button.setFixedSize(98,26)
        self.convert_files_button.setStyleSheet(BUTTON_STYLE)
        self.convert_files_button.setToolTip('Choose TIFF, TGA or PNG files, or drop them on this panel.')
        self.convert_save_button = QtWidgets.QPushButton('Save…')
        self.convert_save_button.setFixedHeight(26)
        self.convert_save_button.setStyleSheet(PRIMARY_STYLE)
        self.convert_save_button.setToolTip('Choose the output folder and convert the selected files. '
                                            'Files with the same name there are replaced.')
        self.convert_save_button.setEnabled(False)
        self.convert_files_button.clicked.connect(self.choose_conversion_files)
        self.convert_save_button.clicked.connect(self.save_conversion)
        self.conversion_files = ()
        self.conversion_selection = MessageLabel('No files')
        self.conversion_selection.setStyleSheet('color:#bdbdbd;')
        self.conversion_selection.setAlignment(QtCore.Qt.AlignCenter)
        self.conversion_selection.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.conversion_selection.setMinimumWidth(36)
        actions.addWidget(self.convert_files_button)
        actions.addWidget(self.conversion_selection,1)
        actions.addWidget(self.convert_save_button)
        content.addLayout(actions)
        DisplayButtonFeedback(self.convert_files_button)
        DisplayButtonFeedback(self.convert_save_button)
        self.conversion_task = None
        self.conversion_progress_row = QtWidgets.QWidget()
        bar_layout = QtWidgets.QVBoxLayout(self.conversion_progress_row)
        bar_layout.setContentsMargins(0, 7, 0, 0)
        self.conversion_bar = QtWidgets.QProgressBar()
        self.conversion_bar.setFormat('%p%')
        self.conversion_bar.setStyleSheet(
            'QProgressBar {background:#242424;border:0;border-radius:4px;color:#eeeeee;'
            'text-align:center;min-height:16px;max-height:16px;}'
            'QProgressBar::chunk {background:#42668f;border-radius:4px;}')
        bar_layout.addWidget(self.conversion_bar)
        self.conversion_progress_row.hide()
        content.addWidget(self.conversion_progress_row)
        self.conversion_status = MessageLabel()
        self.conversion_status.setContentsMargins(0,5,0,0)
        self.conversion_status.setWordWrap(True)
        self.conversion_status.hide()
        content.addWidget(self.conversion_status)

    def toggle_tools(self, mode):
        self.tool_mode = '' if self.tool_mode == mode else mode
        self.convert_button.setChecked(self.tool_mode == 'convert')
        self.convert_chevron.setPixmap(icon('material_chevron_up' if self.tool_mode == 'convert'
                                            else 'material_chevron').pixmap(11, 11))
        self.conversion_reveal.set_open(self.tool_mode == 'convert')
        self.controller.adjust_size()

    def toggle_all_visibility(self):
        identity = self.material_uuid
        rows = [row for row in getattr(self, 'rows', ()) if row['connected']]
        if not identity or not rows:
            return
        # Hide all while any map is shown; once all are hidden, show them all.
        visible = not any(not row['muted'] for row in rows)
        slots = tuple((identity, row['key']) for row in rows)
        def apply():
            if self.controller.stopped:
                return
            try:
                if self.controller.scene_busy():
                    raise ValueError('Wait for the current operation to finish.')
                textures.set_slots_visible(slots, visible)
                self.status.hide()
            except (ValueError,RuntimeError) as error:
                self.show_error(error)
            self.refresh()
        QtCore.QTimer.singleShot(0,apply)

    def update_conversion_depth(self):
        is_tga = self.convert_format.currentData() == 'tga'
        if is_tga:
            self.convert_depth.setCurrentIndex(0)
        self.convert_depth.model().item(1).setEnabled(not is_tga)

    def choose_conversion_files(self):
        if self.conversion_task is not None:
            return
        directory = str(Path(self.conversion_files[0]).parent) if self.conversion_files else texture_dialog_directory()
        with self.dialog_guard():
            paths, _ = QtWidgets.QFileDialog.getOpenFileNames(
                self.conversion_widget, 'Convert Textures', directory, 'Textures (*.tif *.tiff *.tga *.png)')
        if paths:
            self.set_conversion_files(paths)

    def set_conversion_files(self, paths):
        if paths:
            self.conversion_files = tuple(paths)
            self.conversion_selection.setText('{} files'.format(len(paths)))
            self.conversion_selection.setToolTip('\n'.join(paths))
            self.conversion_status.hide()
            self.convert_save_button.setEnabled(True)
            self.controller.adjust_size()

    def save_conversion(self):
        if self.conversion_task is not None or not self.conversion_files:
            return
        paths = self.conversion_files
        with self.dialog_guard():
            destination = QtWidgets.QFileDialog.getExistingDirectory(
                self.conversion_widget, 'Choose Output Folder', str(Path(paths[0]).parent))
        if not destination:
            return
        self.convert_files_button.setEnabled(False)
        self.convert_save_button.setEnabled(False)
        self.conversion_status.setToolTip('')
        self.show_conversion_status('Converting {} textures…'.format(len(paths)))
        self.conversion_bar.setRange(0, len(paths))
        self.conversion_bar.setValue(0)
        self.conversion_progress_row.show()
        self.conversion_task = ConversionTask(paths, destination, self.convert_size.currentData(),
                                              self.convert_format.currentData(), self.convert_depth.currentData())
        self.conversion_task.signals.finished.connect(self.conversion_finished)
        self.conversion_task.signals.progress.connect(self.conversion_progress)
        QtCore.QThreadPool.globalInstance().start(self.conversion_task)

    @QtCore.Slot(int, int)
    def conversion_progress(self, done, total):
        if isValid(self.conversion_bar):
            self.conversion_bar.setValue(done)

    @QtCore.Slot(int, object)
    def conversion_finished(self, count, errors):
        self.conversion_task = None
        self.conversion_progress_row.hide()
        self.convert_files_button.setEnabled(True)
        self.convert_save_button.setEnabled(bool(self.conversion_files))
        message = 'Converted {} texture{}.'.format(count, '' if count == 1 else 's')
        if errors:
            message += ' {} failed. {}'.format(len(errors), errors[0])
        self.conversion_status.setToolTip('\n'.join(errors))
        self.show_conversion_status(message)

    def show_conversion_status(self, message):
        self.conversion_status.setText(message)
        self.conversion_status.show()
        self.controller.adjust_size()

    def invalidate(self,*args):self.dirty=True
    def remove_callbacks(self):
        for callback in self.callbacks:
            try:om.MMessage.removeCallback(callback)
            except RuntimeError:pass
        self.callbacks.clear()
    def attribute_changed(self,message,*args):
        if message&(om.MNodeMessage.kAttributeSet|om.MNodeMessage.kConnectionMade|om.MNodeMessage.kConnectionBroken):self.invalidate()
    def pause(self):
        if self.material_uuid:
            try:textures.end_preview(self.material_uuid)
            except (RuntimeError,ValueError):pass
        self.remove_callbacks();self.dirty=True;self.revision+=1;self.pool.clear();self.pending.clear()
    def stop(self):
        self.pause()
    def toggle_all_maps(self, enabled=None):
        self.set_show_all(not self.show_all if enabled is None else enabled)
        self.refresh();self.controller.adjust_size()

    def set_show_all(self, enabled):
        self.show_all = enabled
        cmds.optionVar(intValue=('ssMaterialTextureShowAll', int(enabled)))

    def update_header(self,rows=None):
        if rows is not None:self.rows=rows;self.connected_count=sum(bool(row['connected']) for row in rows);self.slot_count=len(rows)
        connected_count=getattr(self,'connected_count',0) if self.material_uuid else 0
        slot_count=getattr(self,'slot_count',len(textures.SLOTS))
        self.connected_button.set_labels('Connected · {}'.format(connected_count), 'Conn. · {}'.format(connected_count))
        self.all_button.set_labels('All · {}'.format(slot_count), 'All · {}'.format(slot_count))
        self.connected_button.setChecked(not self.show_all)
        self.all_button.setChecked(self.show_all)
        for button in (self.connected_button, self.all_button):
            button.setEnabled(bool(self.material_uuid))
        self.clear_button.setEnabled(bool(self.material_uuid) and bool(connected_count))
        connected=[row for row in getattr(self,'rows',()) if row['connected']] if self.material_uuid else []
        shown=any(not row['muted'] for row in connected)
        self.view_button.setEnabled(bool(connected))
        self.view_button.setIcon(icon('material_eye' if shown or not connected else 'material_eye_off'))
        action='Hide' if shown or not connected else 'Show'
        self.view_button.setToolTip(action+' all maps of the selected material. One Undo restores them.')
        self.view_button.setAccessibleName(action+' all maps')
    def set_material(self,record):
        identity=record.uuid if record else None
        if identity!=self.material_uuid:
            self.pause();self.material_uuid=identity;self.signature=None;self.connected_count=0;self.rows=[];self.entry.clear();self.entry.hide();self.status.hide()
        if not identity:
            self.clear_cards()
            self.maps.hide()
            self.empty.setText('<b style="color:#d6d6d6">No material selected</b><br>'
                               'Pick a material above to see its maps.')
            self.empty.show()
        self.setVisible(bool(self.controller.records));self.update_header()
        if identity:self.refresh()
        self.controller.adjust_size()
    def check_dirty(self):
        if self.dirty and self.material_uuid:self.refresh()
    def refresh(self):
        try:
            material = textures.resolve_material(self.material_uuid) if self.material_uuid else None
            rows = textures.read(material) if material else []
            nodes = {material} if material else set()
            self.update_header(rows)
            signature=repr((rows,self.show_all))
            if material and not self.collapsed and signature!=self.signature:
                focused = QtWidgets.QApplication.focusWidget()
                focused_key = next((key for key, card in self.cards.items() if focused is not None and
                                    (card is focused or card.isAncestorOf(focused))), None)
                self.clear_cards()
                connected_rows = sorted((row for row in rows if row['connected']),
                                        key=lambda row: row['key'] != 'base_color')
                empty_rows = [row for row in rows if not row['connected']] if self.show_all else []
                for index, row in enumerate(connected_rows + empty_rows):
                    card = TextureCard(self, row, first=not index)
                    self.cards[row['key']] = card
                    self.grid.addWidget(card, index, 0)
                if focused_key in self.cards:
                    self.cards[focused_key].setFocus()
                count = len(self.cards)
                # The sheet keeps its footer in view; past seven rows the map list scrolls.
                self.maps.setFixedHeight(min(count, self.MAX_ROWS) * TextureCard.ROW_HEIGHT)
                self.maps.setVerticalScrollBarPolicy(
                    QtCore.Qt.ScrollBarAsNeeded if count > self.MAX_ROWS else QtCore.Qt.ScrollBarAlwaysOff)
                self.maps.setVisible(bool(count))
                self.empty.setText('<b style="color:#d6d6d6">No connected maps</b><br>'
                                   'Drop textures anywhere on this panel or choose files; '
                                   'each file is matched to a material by name.' if rows else 'No texture slots')
                self.empty.setVisible(not count)
                self.signature=signature
                self.controller.adjust_size()
            if material and not self.collapsed:
                for card in self.cards.values():self.load_preview(card)
                nodes.update(cmds.listHistory(material,pruneDagObjects=True) or [])
                meta=textures.settings_node(material)
                if meta:nodes.add(meta)
            self.remove_callbacks()
            for node in nodes:
                try:
                    selection=om.MSelectionList();selection.add(node)
                    self.callbacks.append(om.MNodeMessage.addAttributeChangedCallback(selection.getDependNode(0),self.attribute_changed))
                except RuntimeError:pass
            self.dirty=False
        except (RuntimeError,ValueError) as error:self.show_error(error);self.dirty=False

    def clear_cards(self):
        self.revision+=1;self.pool.clear();self.pending.clear();self.cards.clear()
        # Hiding a focused row passes the focus to another widget, and the scroll areas jump to it.
        focused=QtWidgets.QApplication.focusWidget()
        if focused is not None and self.content.isAncestorOf(focused):focused.clearFocus()
        while self.grid.count():
            item=self.grid.takeAt(0);widget=item.widget()
            if widget is not None:widget.hide();widget.deleteLater()

    def load_preview(self,card):
        path=textures.preview_path(card.row['path'])
        if not path:return
        try:stat=Path(path).stat();key=(path,stat.st_mtime_ns,stat.st_size)
        except OSError:card.set_preview(QtGui.QImage());return
        if key in self.cache:card.set_preview(self.cache[key]);self.cache.move_to_end(key);return
        token=(key,self.revision)
        if token in self.pending:return
        task=ThumbnailTask(key,self.revision);self.pending[token]=task
        task.signals.ready.connect(self.preview_ready);self.pool.start(task)

    def texture_files_changed(self, paths):
        for key in tuple(self.cache):
            if texture_reload.path_key(key[0]) in paths:
                del self.cache[key]
        if not self.isVisible() or self.collapsed:
            return
        if any(path and texture_reload.path_key(path) in paths
               for path in (textures.preview_path(card.row['path']) for card in self.cards.values())):
            self.revision += 1
            self.pool.clear()
            self.pending.clear()
            for card in self.cards.values():
                self.load_preview(card)

    @QtCore.Slot(object,object,object)
    def preview_ready(self,key,revision,image):
        self.pending.pop((key,revision),None)
        if revision!=self.revision:return
        if image.isNull():
            image = maya_thumbnail(key[0])
        self.cache[key]=image
        while len(self.cache)>80:self.cache.popitem(last=False)
        for card in self.cards.values():
            if textures.preview_path(card.row['path'])==key[0]:
                card.set_preview(image)

    @contextmanager
    def dialog_guard(self):
        # The modeless palette remains open while a native picker owns focus.
        yield
    def choose_file(self,key):
        identity=self.material_uuid
        card=self.cards.get(key);path=card.row['path'] if card else ''
        directory=texture_dialog_directory(path)
        with self.dialog_guard():selected,_=QtWidgets.QFileDialog.getOpenFileName(self,'Texture',directory,'Images (*.png *.tif *.tiff *.tga *.jpg *.jpeg *.bmp *.exr *.hdr *.dds *.tx *.iff);;All Files (*.*)')
        if selected:
            cmds.optionVar(stringValue=('ssMaterialTextureDirectory',str(Path(selected).parent)))
            self.queue_attach(key,selected,identity)
    def queue_attach(self,key,path,identity=None):
        card = self.cards.get(key)
        channel = card.row['channel'] if card is not None and card.row['file'] else None
        self.mutate(lambda material:textures.attach(material,key,path,channel=channel),identity)
    def mutate(self,operation,identity=None):
        identity=identity or self.material_uuid
        def apply():
            if self.controller.stopped:return
            try:
                if self.controller.scene_busy():raise ValueError('Wait for the current operation to finish.')
                operation(textures.resolve_material(identity));self.status.hide();self.invalidate();self.refresh()
            except Exception as error:self.show_error(error)
        QtCore.QTimer.singleShot(0,apply)
    def choose_color(self,key,current):
        with self.dialog_guard():color=QtWidgets.QColorDialog.getColor(QtGui.QColor(current),self,'Background Color')
        if color.isValid():self.mutate(lambda material:textures.set_color(material,key,color.name()))
    def contextMenuEvent(self, event):
        event.accept()
        self.open_slot_menu(event.globalPos())

    def open_material_editor(self, identity=None):
        identity = identity or self.material_uuid
        if not identity or self.controller.stopped:
            return
        try:
            import json
            import maya.mel as mel
            material = textures.resolve_material(identity)
            with self.dialog_guard():
                if not mel.eval('exists "showEditorExact"'):
                    mel.eval('source "showEditor.mel";')
                mel.eval('showEditorExact ' + json.dumps(material, ensure_ascii=False) + ';')
            self.status.hide()
        except Exception as error:
            self.show_error(error)

    def open_slot_menu(self, position, key=None):
        identity = self.material_uuid
        if not identity:
            return
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet(
            'QMenu {background:#383838;color:#eeeeee;border:1px solid #666666;}'
            'QMenu::item {padding:5px 16px;} QMenu::item:selected {background:#486080;}'
            'QMenu::item:disabled {color:#888888;}'
        )
        editor = menu.addAction('Material Attributes')
        menu.addSeparator()
        add = menu.addAction('Add slot')
        delete = menu.addAction('Delete slot')
        delete.setEnabled(key in self.cards)
        card = self.cards.get(key)
        channels = {}
        if card is not None and card.row['file']:
            menu.addSeparator()
            submenu = menu.addMenu('Source channel')
            submenu.setToolTipsVisible(True)
            for value, label in textures.CHANNELS:
                item = submenu.addAction(label)
                item.setCheckable(True)
                item.setChecked(value == card.row['channel'])
                channels[item] = value
            if key == 'normal':
                submenu.setToolTip('RGB uses the full normal map. A single channel is interpreted as bump height.')
        with self.dialog_guard():
            action = menu.exec(position)
        if isValid(menu):
            menu.deleteLater()
        if not isValid(self) or identity != self.material_uuid:
            return
        if action is editor:
            self.open_material_editor(identity)
        elif action is add:
            self.entry.show()
            self.entry.setFocus()
            self.controller.adjust_size()
        elif action is delete:
            self.mutate(lambda material: textures.delete_slot(material, key), identity)
        elif action in channels:
            channel = channels[action]
            self.mutate(lambda material: textures.set_source_channel(material, key, channel), identity)

    def cancel_add_type(self):
        self.entry.hide()
        self.controller.adjust_size()

    def add_type(self):
        label = self.entry.text()
        def add(material):
            textures.add_slot(material, label)
            self.entry.clear()
            self.entry.hide()
            if not self.show_all:
                self.set_show_all(True)
        self.mutate(add)
    def show_error(self,error):
        if isValid(self.status):self.status.setText(str(error));self.status.show();self.controller.adjust_size()
    def eventFilter(self, watched, event):
        if watched is getattr(self, 'conversion_widget', None) and event.type() in (
                QtCore.QEvent.DragEnter, QtCore.QEvent.DragMove, QtCore.QEvent.DragLeave, QtCore.QEvent.Drop):
            kind = event.type()
            paths = () if kind == QtCore.QEvent.DragLeave or self.conversion_task is not None else conversion_paths(event.mimeData())
            self.set_conversion_highlight(bool(paths) and kind not in (QtCore.QEvent.Drop, QtCore.QEvent.DragLeave))
            if kind == QtCore.QEvent.DragLeave:
                return False
            if paths:
                if kind == QtCore.QEvent.Drop:
                    self.set_conversion_files(paths)
                event.acceptProposedAction()
            else:
                event.ignore()
            return True
        if watched is self.import_button and event.type() in (
                QtCore.QEvent.DragEnter, QtCore.QEvent.DragMove, QtCore.QEvent.Drop):
            paths = mime_paths(event.mimeData())
            if paths:
                if event.type() == QtCore.QEvent.Drop:
                    self.queue_import(paths)
                event.acceptProposedAction()
            else:
                event.ignore()
            return True
        return super().eventFilter(watched, event)

    def set_conversion_highlight(self, active):
        widget = self.conversion_widget
        if widget.property('dragging') == active:
            return
        widget.setProperty('dragging', active)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()

    def set_drop_highlight(self, active):
        if self.drop_zone.property('dragging') == active:
            return
        self.drop_zone.setProperty('dragging', active)
        self.drop_zone.style().unpolish(self.drop_zone)
        self.drop_zone.style().polish(self.drop_zone)
        self.drop_zone.update()

    def choose_import(self):
        directory=texture_dialog_directory()
        with self.dialog_guard():
            paths,_=QtWidgets.QFileDialog.getOpenFileNames(self,'Assign Textures by Name',directory,
                'Images (*.png *.tif *.tiff *.tga *.jpg *.jpeg *.bmp *.exr *.hdr *.dds *.tx *.iff);;All Files (*.*)')
        if paths:self.queue_import(paths)
    def queue_import(self,paths):
        paths=tuple(paths)
        def apply():
            if self.controller.stopped or self.import_open or not paths:
                return
            if self.controller.scene_busy():
                self.show_error('Wait for the current operation to finish.')
                return
            try:
                review = TextureImportDialog(self.controller,paths,self.window())
            except (OSError, RuntimeError, ValueError) as error:
                self.show_error(error)
                return
            self.import_review = review
            self.import_open = True
            review.finished.connect(lambda result: self.finish_import(review, result, paths))
            # Open centered over the palette, kept on its screen.
            area = self.window().screen().availableGeometry()
            spot = self.window().frameGeometry().center() - review.rect().center()
            review.move(max(area.left(), min(spot.x(), area.right() - review.width())),
                        max(area.top(), min(spot.y(), area.bottom() - review.height())))
            review.show()
        QtCore.QTimer.singleShot(0,apply)

    def finish_import(self, review, result, paths):
        self.import_open = False
        self.import_review = None
        if result == QtWidgets.QDialog.Accepted:
            cmds.optionVar(stringValue=('ssMaterialTextureDirectory',str(Path(paths[0]).parent)))
            self.status.setText('Assigned {} maps. Undo restores all assignments.'.format(review.assigned_count))
            self.status.show()
            self.invalidate()
            if self.material_uuid:
                self.refresh()
        review.deleteLater()

    def dragEnterEvent(self,event):
        if mime_paths(event.mimeData()):event.acceptProposedAction()
        else:event.ignore()
    def dragMoveEvent(self,event):self.dragEnterEvent(event)
    def dropEvent(self,event):
        paths=mime_paths(event.mimeData())
        if paths:self.queue_import(paths);event.acceptProposedAction()
        else:event.ignore()
