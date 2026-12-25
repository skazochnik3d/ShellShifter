"""Qt drawing layer for a UV viewport. No scene nodes or selection changes.

The caller must supply verified UV bounds for the exact parent viewport.
The native manager supplies bounds from a registered Maya UV context.
"""
import ctypes
import math
from uv_straight_deps import np
from PySide2 import QtCore, QtGui, QtWidgets
from uv_straight_raster import RasterSignals, RasterTicket, RasterTask


def project_uv(point, bounds, width, height):
    left, right, bottom, top = bounds
    if (not all(math.isfinite(value) for value in bounds)
            or right <= left or top <= bottom):
        raise ValueError('UV viewport bounds are invalid')
    return QtCore.QPointF((point[0] - left) * width / (right - left),
                         (top - point[1]) * height / (top - bottom))


def host_windows(viewport):
    """The viewport's window and its owners. Minimizing an owner hides them all, yet Qt still calls them visible."""
    result = []
    while viewport is not None:
        result.append(viewport.window())
        viewport = result[-1].parentWidget()
    return result


class HostedOverlay(QtWidgets.QWidget):
    """Follows the state of every owner window; shown over a hidden one it would stay on the bare desktop."""
    hosts = ()

    def _watch_hosts(self, hosts):
        if list(hosts) != list(self.hosts):  # Docking moves the viewport to another window.
            for window in self.hosts:
                try:
                    window.removeEventFilter(self)
                except RuntimeError:
                    pass  # The old floating window is already gone.
            for window in hosts:
                window.installEventFilter(self)
            self.hosts = hosts

    def _host_shown(self):
        self._watch_hosts(host_windows(self.viewport))
        return self.viewport.isVisible() and not any(window.isMinimized() for window in self.hosts)

    def _owner_event(self, watched, event):
        """True for events of windows above the viewport's own one: only their state matters."""
        if watched not in self.hosts[1:]:
            return False
        if event.type() == QtCore.QEvent.WindowStateChange:
            self.sync_geometry()
        return True


class ViewportFrame:
    # Copies the picture Maya has drawn in its viewport window; QScreen.grabWindow takes twice as long.
    def __init__(self):
        self.user, self.gdi = ctypes.WinDLL('user32'), ctypes.WinDLL('gdi32')
        for function in (self.user.GetDC, self.gdi.CreateCompatibleDC, self.gdi.CreateDIBSection, self.gdi.SelectObject):
            function.restype = ctypes.c_void_p
        self.context = self.bitmap = self.image = None

    def read(self, window, width, height):
        handle = ctypes.c_void_p
        if self.image is None or (self.image.width(), self.image.height()) != (width, height):
            self.release()
            header = (ctypes.c_uint32*10)(40, width, -height & 0xffffffff, 1 | 32 << 16)  # 32-bit, top row first.
            bits = handle()
            self.context = self.gdi.CreateCompatibleDC(None)
            self.bitmap = self.gdi.CreateDIBSection(None, header, 0, ctypes.byref(bits), None, 0)
            if not self.context or not self.bitmap:
                self.release()
                raise OSError('No memory for the UV viewport picture')
            self.gdi.SelectObject(handle(self.context), handle(self.bitmap))
            self.pixels = (ctypes.c_ubyte*(width*height*4)).from_address(bits.value)
            self.image = QtGui.QImage(self.pixels, width, height, QtGui.QImage.Format_RGB32)
        source = self.user.GetDC(handle(window))
        self.gdi.BitBlt(handle(self.context), 0, 0, width, height, handle(source), 0, 0, 0x00CC0020)  # SRCCOPY
        self.user.ReleaseDC(handle(window), handle(source))
        self.gdi.GdiFlush()
        return self.image

    def release(self):
        self.image = self.pixels = None
        if self.context:
            self.gdi.DeleteDC(ctypes.c_void_p(self.context))
        if self.bitmap:
            self.gdi.DeleteObject(ctypes.c_void_p(self.bitmap))
        self.context = self.bitmap = None

    __del__ = release


class ColorOverlay(HostedOverlay):
    def __init__(self, viewport, bounds_provider):
        # A child QWidget clears QmayaGLWidget's framebuffer to black. An
        # owned translucent tool window is composited by Windows instead.
        super().__init__(viewport, QtCore.Qt.Tool | QtCore.Qt.FramelessWindowHint |
                         QtCore.Qt.WindowTransparentForInput |
                         QtCore.Qt.WindowDoesNotAcceptFocus)
        self.viewport = viewport
        self.setObjectName('uvStraightColorOverlay')
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WA_NoSystemBackground, True)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WA_QuitOnClose, False)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.bounds_provider = bounds_provider
        self.payload = []
        self.selected_points = []
        self.pins = None
        self.pin_count = 0
        self.pin_raster = None
        self.pin_exact = False
        self.tiles = []
        self.hot_tiles = frozenset()
        self.hover_tile = None
        self.carried_tiles = None
        self.distortion = []
        self.distortion_polygons = []
        self.distortion_polygon_cache = {}
        self.distortion_groups = {}
        self.group_polygons = {}
        self.group_rectangles = {}
        self.group_caches = {}
        self.raster_append_polygons = []
        self.distortion_rectangles = np.empty((0, 4))
        self.distortion_revision = 0
        self.distortion_dirty_rect = None
        self.distortion_raster = None
        self.raster_bounds = None
        self.raster_revision = -1
        self.raster_timer = QtCore.QTimer(self)
        self.raster_timer.setSingleShot(True)
        self.raster_timer.timeout.connect(self._settle_raster)
        self.projection_posted = False
        self.projection_changed = None
        self.moving = self.navigating = False
        self.frame = ViewportFrame()
        self.moving_timer = QtCore.QTimer(self)
        self.moving_timer.setSingleShot(True)
        self.moving_timer.setInterval(150)
        self.moving_timer.timeout.connect(self._camera_stopped)
        self.async_polygon_limit = 8000
        self.raster_signals = RasterSignals(self)
        self.raster_signals.finished.connect(self._raster_finished, QtCore.Qt.QueuedConnection)
        self.raster_ticket = None
        self.overview_raster = None
        self.detail_raster = None
        self.async_requested = None
        self.async_exact = False
        self.draw_count = 0
        self.error = ''
        self.closing = False
        viewport.installEventFilter(self)
        self.sync_geometry()

    def sync_geometry(self):
        if self.closing or self.viewport is None:
            return
        viewport = self.viewport
        geometry = QtCore.QRect(viewport.mapToGlobal(QtCore.QPoint(0, 0)), viewport.size())
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        visible = bool(self.payload or self.distortion or self.selected_points or self.tiles) and self._host_shown()
        if self.isVisible() != visible:
            self.setVisible(visible)

    def eventFilter(self, watched, event):
        if self.closing or self._owner_event(watched, event):
            return False
        if event.type() in (QtCore.QEvent.Close, QtCore.QEvent.Destroy):
            self.closing = True
            self.raster_timer.stop()
            self.projection_changed = None
            self._cancel_async_raster()
            self.setUpdatesEnabled(False)
            self.payload = []
            self.selected_points = []
            self.tiles = []
            self.distortion = []
            self.distortion_polygons = []
            self.distortion_polygon_cache.clear()
            self.distortion_groups.clear()
            self.group_caches.clear()
            self.group_polygons.clear()
            self.group_rectangles.clear()
            self.distortion_raster = None
            self.hide()  # The window may survive this Close; its last frame must not stay on screen.
            return False
        if event.type() in (QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonPress,
                            QtCore.QEvent.MouseButtonRelease, QtCore.QEvent.Wheel,
                            QtCore.QEvent.MouseButtonDblClick, QtCore.QEvent.Leave,
                            QtCore.QEvent.KeyRelease, QtCore.QEvent.Resize,
                            QtCore.QEvent.Show):
            input_callback = getattr(self, 'interaction_changed', None)
            if input_callback is not None and watched is self.viewport and input_callback(self, event):
                return True  # A group square is being dragged: the Maya tool must not see this event.
            if event.type() == QtCore.QEvent.MouseButtonPress:  # Maya goes on moving the camera when Alt is released first.
                self.navigating = bool(event.modifiers() & QtCore.Qt.AltModifier)
            if watched is self.viewport and self.isVisible() and (
                    event.type() == QtCore.QEvent.Wheel or
                    event.type() == QtCore.QEvent.MouseMove and event.buttons() != QtCore.Qt.NoButton and
                    self.navigating):
                if not self.moving:
                    self.moving = True
                    self.repaint()  # Covers Maya's viewport before its first moved frame appears.
                self.moving_timer.start()
            callback = getattr(self, 'view_changed', None)
            if callback is not None:
                callback()
            self.schedule_projection_sync()
        if event.type() in (QtCore.QEvent.Resize, QtCore.QEvent.Move,
                            QtCore.QEvent.Show, QtCore.QEvent.Hide,
                            QtCore.QEvent.WindowStateChange):
            self.sync_geometry()
        return False

    def _camera_stopped(self):
        self.moving = False
        self.update()

    def schedule_projection_sync(self):
        # Maya draws its frame inside the input handler and sends no Paint event. A timer would
        # starve while the mouse moves; a posted event runs as soon as that handler returns.
        if not self.closing and not self.projection_posted:
            self.projection_posted = True
            QtCore.QCoreApplication.postEvent(self, QtCore.QEvent(QtCore.QEvent.User), 1)

    def event(self, event):
        if event.type() == QtCore.QEvent.User:
            self.projection_posted = False
            self._sync_projection_after_event()
            return True
        return super().event(event)

    def _sync_projection_after_event(self):
        if not self.closing and self.projection_changed is not None:
            self.projection_changed(self)

    def set_payload(self, payload):
        changed = payload != self.payload
        self.payload = payload
        self.sync_geometry()
        if changed:
            self.pins = None
            self.update()

    def set_tiles(self, tiles):
        if tiles != self.tiles:
            self.tiles = tiles
            self.sync_geometry()
            self.update()

    def set_hot_tiles(self, ids):
        if ids != self.hot_tiles:
            self.hot_tiles = ids
            self.update()

    def set_hover_tile(self, group_id):
        if group_id != self.hover_tile:
            self.hover_tile = group_id
            self.update()

    def set_carried_tiles(self, carried):
        """None, or (group IDs, pointer offset, target offset, blocked, [(color, outline segments)]) in UV units."""
        if carried is not None or self.carried_tiles is not None:
            self.carried_tiles = carried
            self.update()

    def _tile_rects(self, cell, bounds):
        """Square and its name strip, the drag handle."""
        u, v = cell
        rect = QtCore.QRectF(project_uv((u, v+.5), bounds, self.width(), self.height()),
                             project_uv((u+.5, v), bounds, self.width(), self.height())).adjusted(2, 2, -2, -2)
        return rect, QtCore.QRectF(rect.x(), rect.y(), rect.width(), min(22., rect.height()/3))

    def tile_strip(self, point):
        bounds = self.bounds_provider()
        for tile in self.tiles:
            rect, strip = self._tile_rects(tile[1], bounds)
            if rect.width() >= 12 and strip.contains(QtCore.QPointF(point)):
                return tile[0]
        return None

    def _draw_tiles(self, painter, bounds):
        """Group squares; a carried one follows the pointer, its target quarter is dashed."""
        ids, offset, goal, blocked, outlines = self.carried_tiles or ((), None, None, False, ())
        self._draw_squares(painter, bounds, [tile for tile in self.tiles if tile[0] not in ids])
        if not ids:
            return
        moved = lambda cell, by: (cell[0]+by[0], cell[1]+by[1])
        carried = [tile for tile in self.tiles if tile[0] in ids]
        for group_id, cell, rgb, *_ in carried:
            color = QtGui.QColor('#ff6b6f') if blocked else QtGui.QColor.fromRgbF(*rgb)
            painter.setPen(QtGui.QPen(color, 2., QtCore.Qt.DashLine))
            color.setAlphaF(.2)
            painter.setBrush(color)
            painter.drawRoundedRect(self._tile_rects(moved(cell, goal), bounds)[0], 3, 3)
        self._draw_squares(painter, bounds, [(tile[0], moved(tile[1], offset), *tile[2:]) for tile in carried])
        left, right, bottom, top = bounds
        scale = np.array((self.width()/(right-left), -self.height()/(top-bottom)))
        for rgb, segments in outlines:
            painter.setPen(QtGui.QPen(QtGui.QColor.fromRgbF(*rgb), 1.5))
            points = ((segments+offset-(left, top))*scale).reshape(-1, 4)
            painter.drawLines([QtCore.QLineF(*line) for line in points.tolist()])

    def _draw_squares(self, painter, bounds, tiles):
        """Labels keep 12 px at every zoom."""
        font = QtGui.QFont('Segoe UI')
        font.setPixelSize(12)
        font.setStyleStrategy(QtGui.QFont.NoSubpixelAntialias)  # The same text over a clear and an opaque background.
        bold = QtGui.QFont(font)
        bold.setWeight(QtGui.QFont.DemiBold)
        for group_id, cell, rgb, name, density, count in tiles:
            rect, strip = self._tile_rects(cell, bounds)
            if rect.width() < 4 or not rect.intersects(QtCore.QRectF(self.rect())):
                continue
            hot = group_id in self.hot_tiles
            color = QtGui.QColor.fromRgbF(*rgb)
            painter.setPen(QtGui.QPen(color, 3. if hot else 1.5))
            color.setAlphaF(.36 if hot else .13)
            painter.setBrush(color)
            painter.drawRoundedRect(rect, 3, 3)
            color.setAlphaF(.62 if group_id == self.hover_tile else .3)
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(strip, 3, 3)
            if rect.width() < 48:
                continue
            text = rect.adjusted(7, 0, -7, -5)
            title = strip.adjusted(7, 0, -7, 0)
            wide = rect.width() > 95
            detail = density
            space = text.width()-QtGui.QFontMetricsF(font).horizontalAdvance(detail)-6
            if space < 24:  # No room for both: the name stays.
                detail, space = '', text.width()
            painter.setFont(bold)
            painter.setPen(QtGui.QColor('#f2f2f2'))
            painter.drawText(title, QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                             QtGui.QFontMetricsF(bold).elidedText(name, QtCore.Qt.ElideRight, space))
            painter.setFont(font)
            painter.setPen(QtGui.QColor('#d2d2d2'))
            painter.drawText(title, QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, detail)
            if wide:
                painter.drawText(text, QtCore.Qt.AlignLeft | QtCore.Qt.AlignBottom,
                                 '{} shell{}'.format(count, '' if count == 1 else 's'))
                if not count:
                    painter.drawText(text, QtCore.Qt.AlignCenter, 'Drop shells here')

    def _build_pins(self):
        """One (color, line width, dot size, segments, points) batch per color."""
        batches = {}
        for color, segments, points in self.payload:
            batch = batches.setdefault(tuple(color), ([], []))
            batch[0].extend(segments)
            batch[1].extend(points)
        styles = [(QtGui.QColor.fromRgbF(*color), 3., 7., *batch) for color, batch in batches.items()]
        if self.selected_points:
            styles += [(QtGui.QColor(20, 28, 20, 220), 0., 12., [], self.selected_points),
                       (QtGui.QColor(92, 255, 72), 0., 8.8, [], self.selected_points)]
        self.pins = [(color, width, dot, np.array(segments, dtype=float).reshape(-1, 4),
                      np.array(points, dtype=float).reshape(-1, 2))
                     for color, width, dot, segments, points in styles]
        self.pin_count = sum(len(batch[3])+len(batch[4]) for batch in self.pins)
        self.pin_raster = None

    def _paint_pins(self, painter, bounds, width, height, fast=False):
        left, right, bottom, top = bounds
        scale = np.array((width/(right-left), -height/(top-bottom)))
        size = np.array((width, height))

        def distinct(rows):
            # Zoomed out, most pins fall on the same quarter pixel.
            return rows[np.sort(np.unique(np.round(rows*4), axis=0, return_index=True)[1])]

        painter.setBrush(QtCore.Qt.NoBrush)
        for color, line, dot, segments, points in self.pins:
            ends = (segments.reshape(-1, 2, 2)-(left, top))*scale
            seen = ((ends.max(axis=1) >= -line) & (ends.min(axis=1) <= size+line)).all(axis=1)
            if seen.any():
                # Flat ends draw five times faster; the dots cover them.
                painter.setPen(QtGui.QPen(color, line, QtCore.Qt.SolidLine,
                                          QtCore.Qt.FlatCap if fast and len(points) else QtCore.Qt.RoundCap))
                painter.drawLines([QtCore.QLineF(*row) for row in distinct(ends[seen].reshape(-1, 4)).tolist()])
            spots = (points-(left, top))*scale
            seen = ((spots >= -dot) & (spots <= size+dot)).all(axis=1)
            if fast and seen.any():
                ratio, side = painter.device().devicePixelRatioF(), math.ceil(dot)+2
                stamp = QtGui.QPixmap(math.ceil(side*ratio), math.ceil(side*ratio))
                stamp.setDevicePixelRatio(ratio)
                stamp.fill(QtCore.Qt.transparent)
                brush = QtGui.QPainter(stamp)
                brush.setRenderHint(QtGui.QPainter.Antialiasing)
                brush.setPen(QtGui.QPen(color, dot, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                brush.drawPoint(QtCore.QPointF(side/2, side/2))
                brush.end()
                for x, y in np.unique(np.round(spots[seen]-side/2).astype(int), axis=0).tolist():
                    painter.drawPixmap(x, y, stamp)
            elif seen.any():
                painter.setPen(QtGui.QPen(color, dot, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                painter.drawPoints(QtGui.QPolygonF([QtCore.QPointF(*row) for row in distinct(spots[seen]).tolist()]))

    def _draw_pins(self, painter, bounds):
        if self.pins is None:
            self._build_pins()
        width, height = self.width(), self.height()
        if self.pin_count <= 1000:
            self._paint_pins(painter, bounds, width, height)
            return
        # Many pins take longer than a frame: move their picture with the camera, redraw it once settled.
        left, right, bottom, top = bounds
        exact, self.pin_exact = self.pin_exact, False
        if self.pin_raster is not None:
            _, view, (rl, rr, rb, rt), size = self.pin_raster
            scale = (view[1]-view[0])/(right-left)
            if (size != (width, height) or left < rl or right > rr or bottom < rb or top > rt or
                    not .77 <= scale <= 1.3 or (exact and view != bounds)):
                self.pin_raster = None
        if self.pin_raster is None:
            mx, my = round(width*.2), round(height*.2)
            du, dv = mx*(right-left)/width, my*(top-bottom)/height
            covered = left-du, right+du, bottom-dv, top+dv
            ratio = self.devicePixelRatioF()
            image = QtGui.QImage(math.ceil((width+2*mx)*ratio), math.ceil((height+2*my)*ratio),
                                 QtGui.QImage.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(ratio)
            image.fill(QtCore.Qt.transparent)
            raster = QtGui.QPainter(image)
            try:
                raster.setRenderHint(QtGui.QPainter.Antialiasing)
                self._paint_pins(raster, covered, width+2*mx, height+2*my, fast=True)
            finally:
                raster.end()
            self.pin_raster = image, bounds, covered, (width, height)
        elif self.pin_raster[1] != bounds:
            self.raster_timer.start(100)
        image, _, (rl, rr, rb, rt), _ = self.pin_raster
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
        painter.drawImage(QtCore.QRectF((rl-left)*width/(right-left), (top-rt)*height/(top-bottom),
                                        (rr-rl)*width/(right-left), (rt-rb)*height/(top-bottom)), image)

    def set_selected_points(self, points):
        changed = points != self.selected_points
        self.selected_points = list(points)
        self.sync_geometry()
        if changed:
            self.pins = None
            self.update()

    def set_distortion(self, payload, groups=None):
        grouped = {'_': payload} if groups is None else groups
        changed_groups = {name for name, data in grouped.items()
                          if name not in self.distortion_groups or
                          (data is not self.distortion_groups[name] and
                           (groups is not None or data != self.distortion_groups[name]))}
        removed_groups = self.distortion_groups.keys()-grouped.keys()
        changed = bool(changed_groups or removed_groups)
        self.distortion = payload
        if changed:
            dirty = self.distortion_dirty_rect
            old_names, new_names = sorted(self.distortion_groups), sorted(grouped)
            append = not removed_groups and not (changed_groups & self.distortion_groups.keys()) and new_names[:len(old_names)] == old_names
            if not append:
                self.raster_append_polygons = None
            for name in removed_groups:
                for item in self.group_caches.pop(name).values():
                    dirty = QtCore.QRectF(item[4]) if dirty is None else dirty.united(item[4])
                self.group_polygons.pop(name, None)
                self.group_rectangles.pop(name, None)
            for name in sorted(changed_groups):
                old_cache = self.group_caches.get(name, {})
                cache, polygons, rectangles = {}, [], []
                for color, points in grouped[name]:
                    if color[3] <= 0 or len(points) < 3:
                        continue
                    key = id(points)
                    previous = old_cache.get(key)
                    if previous is not None and previous[0] is points and previous[1] == color:
                        item = previous
                    else:
                        polygon = QtGui.QPolygonF([QtCore.QPointF(*p) for p in points])
                        rectangle = polygon.boundingRect()
                        item = (points, color, QtGui.QColor.fromRgbF(*color), polygon, rectangle,
                                (rectangle.left(), rectangle.bottom(), rectangle.right(), rectangle.top()))
                        dirty = QtCore.QRectF(rectangle) if dirty is None else dirty.united(rectangle)
                        if previous is not None:
                            dirty = dirty.united(previous[4])
                    cache[key] = item
                    polygons.append(item[2:5])
                    rectangles.append(item[5])
                for key in old_cache.keys()-cache.keys():
                    rectangle = old_cache[key][4]
                    dirty = QtCore.QRectF(rectangle) if dirty is None else dirty.united(rectangle)
                self.group_caches[name] = cache
                self.group_polygons[name] = polygons
                self.group_rectangles[name] = np.asarray(rectangles, dtype=np.float64).reshape(-1, 4)
                if append and self.raster_append_polygons is not None:
                    self.raster_append_polygons.extend(polygons)
            self.distortion_groups = dict(grouped)
            self.distortion_polygons = [item for name in new_names for item in self.group_polygons[name]]
            self.distortion_rectangles = np.concatenate([self.group_rectangles[name] for name in new_names]) if new_names else np.empty((0, 4))
            self.distortion_dirty_rect = dirty
            self.distortion_revision += 1
            self._cancel_async_raster()
        self.sync_geometry()
        if changed:
            self.update()

    def _settle_raster(self):
        if not self.closing:
            self.pin_exact = True
            if len(self.distortion_polygons) > self.async_polygon_limit:
                self.async_exact = True
            else:
                self.raster_bounds = None
            self.update()

    def _cancel_async_raster(self):
        if self.raster_ticket is not None:
            self.raster_ticket.cancelled.set()
        if self.overview_raster is not None or self.detail_raster is not None:
            self.distortion_raster = None
            self.raster_bounds = None
        self.overview_raster = None
        self.detail_raster = None
        self.async_requested = None
        self.async_exact = False

    def _raster_finished(self, ticket):
        if ticket is not self.raster_ticket:
            return
        self.raster_ticket = None
        if self.closing:
            return
        if ticket.error:
            self.error = ticket.error
        elif not ticket.cancelled.is_set() and ticket.revision == self.distortion_revision:
            data = (QtGui.QImage(ticket.image), ticket.bounds, ticket.view_bounds, ticket.size)
            if ticket.overview:
                self.overview_raster = data
            else:
                self.detail_raster = data
            self.distortion_raster = data[0]
            self.raster_bounds = data[1]
            self.raster_view_bounds = data[2]
            self.raster_view_size = data[3]
            self.raster_revision = ticket.revision
            self.distortion_dirty_rect = None
            self.raster_append_polygons = []
        self.update()

    def _draw_async_distortion(self, painter, bounds):
        width, height = self.width(), self.height()
        request = (bounds, (width, height), self.distortion_revision)
        if request != self.async_requested:
            self.async_requested = request
            self.raster_timer.start(100)
        detail = self.detail_raster
        needs_detail = detail is None
        if detail is not None:
            _, (rl,rr,rb,rt), (ol,or_,ob,ot), size = detail
            left,right,bottom,top = bounds
            scale = max((or_-ol)/(right-left), (ot-ob)/(top-bottom))
            needs_detail = (size != (width,height) or left < rl or right > rr or
                            bottom < rb or top > rt or scale > 1.3 or scale < .77 or
                            (self.async_exact and detail[2] != bounds))
        if self.raster_ticket is None and (self.overview_raster is None or needs_detail):
            ticket = RasterTicket(self.distortion_polygons, self.distortion_rectangles,
                bounds, (width,height), self.distortion_revision,
                self.overview_raster is None, self.raster_signals)
            self.raster_ticket = ticket
            self.async_exact = False
            QtCore.QThreadPool.globalInstance().start(RasterTask(ticket))
        left,right,bottom,top = bounds
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
        for data in (self.overview_raster, self.detail_raster):
            if data is None:
                continue
            image, (rl,rr,rb,rt), _, _ = data
            target = QtCore.QRectF((rl-left)*width/(right-left), (top-rt)*height/(top-bottom),
                                  (rr-rl)*width/(right-left), (rt-rb)*height/(top-bottom))
            # Replace, rather than blend twice, inside detailed image coverage.
            painter.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
            painter.drawImage(target, image)
        painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)

    def _draw_distortion(self, painter, bounds):
        if not self.distortion_polygons:
            self.distortion_raster = None
            return
        if len(self.distortion_polygons) > self.async_polygon_limit:
            self._draw_async_distortion(painter, bounds)
            return
        left, right, bottom, top = bounds
        width, height = self.width(), self.height()
        full = (self.distortion_raster is None or self.raster_bounds is None or
                getattr(self, 'raster_view_size', None) != (width, height))
        if not full:
            rl, rr, rb, rt = self.raster_bounds
            covered = left >= rl and right <= rr and bottom >= rb and top <= rt
            old_left, old_right, old_bottom, old_top = self.raster_view_bounds
            scale = max((old_right-old_left)/(right-left), (old_top-old_bottom)/(top-bottom))
            # An affine image reuse is cheap and stays in the current bounds.
            # Refresh resolution/coverage DURING a large zoom or pan rather
            # than waiting for 100 ms of silence (often only mouse-up).
            full = not covered or scale > 1.3 or scale < .77
        if (self.distortion_raster is not None and self.raster_bounds is not None and
                not full and
                self.raster_revision == self.distortion_revision and
                getattr(self, 'raster_view_bounds', None) != bounds and
                getattr(self, 'raster_view_size', None) == (width, height)):
            self.raster_timer.start(100)
        else:
            self.raster_timer.stop()
            if full:
                du, dv = (right-left)*.2, (top-bottom)*.2
                self.raster_bounds = (left-du, right+du, bottom-dv, top+dv)
                self.raster_view_bounds = bounds
                self.raster_view_size = (width, height)
                self.distortion_raster = QtGui.QImage(max(1, round(width*1.4)), max(1, round(height*1.4)),
                                                     QtGui.QImage.Format_ARGB32_Premultiplied)
                self.distortion_raster.fill(QtCore.Qt.transparent)
            if full or self.raster_revision != self.distortion_revision:
                rl, rr, rb, rt = self.raster_bounds
                sx = self.distortion_raster.width()/(rr-rl)
                sy = self.distortion_raster.height()/(rt-rb)
                visible = QtCore.QRectF(rl, rb, rr-rl, rt-rb)
                region = visible if full or self.distortion_dirty_rect is None else self.distortion_dirty_rect.adjusted(-2/sx, -2/sy, 2/sx, 2/sy).intersected(visible)
                raster = QtGui.QPainter(self.distortion_raster)
                try:
                    pixel_region = QtCore.QRectF((region.left()-rl)*sx, (rt-region.bottom())*sy,
                                                region.width()*sx, region.height()*sy).toAlignedRect()
                    region = QtCore.QRectF(rl+pixel_region.left()/sx,
                                          rt-(pixel_region.top()+pixel_region.height())/sy,
                                          pixel_region.width()/sx, pixel_region.height()/sy)
                    append = not full and self.raster_append_polygons is not None
                    if not append:
                        raster.setClipRect(pixel_region)
                        raster.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
                        raster.fillRect(pixel_region, QtCore.Qt.transparent)
                    raster.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
                    raster.setRenderHint(QtGui.QPainter.Antialiasing)
                    raster.setPen(QtCore.Qt.NoPen)
                    raster.setTransform(QtGui.QTransform(sx, 0., 0., -sy, -rl*sx, rt*sy))
                    if append:
                        polygons = self.raster_append_polygons
                    else:
                        rectangles = self.distortion_rectangles
                        visible_ids = np.flatnonzero((rectangles[:, 0] < region.right()) &
                                                     (rectangles[:, 2] > region.left()) &
                                                     (rectangles[:, 3] < region.bottom()) &
                                                     (rectangles[:, 1] > region.top()))
                        polygons = (self.distortion_polygons[index] for index in visible_ids)
                    for color, polygon, _ in polygons:
                        raster.setBrush(color)
                        raster.drawPolygon(polygon)
                finally:
                    raster.end()
                self.raster_revision = self.distortion_revision
                self.distortion_dirty_rect = None
                self.raster_append_polygons = []
        rl, rr, rb, rt = self.raster_bounds
        target = QtCore.QRectF((rl-left)*width/(right-left), (top-rt)*height/(top-bottom),
                              (rr-rl)*width/(right-left), (rt-rb)*height/(top-bottom))
        painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
        painter.drawImage(target, self.distortion_raster)

    def paintEvent(self, event):
        if self.closing or not self.isVisible():
            return
        painter = None
        try:
            # Explicitly erase the translucent backing store: old segments
            # must not survive a payload/selection change on Windows.
            painter = QtGui.QPainter(self)
            painter.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
            painter.fillRect(self.rect(), QtCore.Qt.transparent)
            painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
            if not self.payload and not self.distortion and not self.selected_points and not self.tiles:
                return
            bounds = self.bounds_provider()
            # Validate before painting, including when payload groups are empty.
            project_uv((0., 0.), bounds, self.width(), self.height())
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            painter.setClipRect(self.rect())
            if self.moving:
                # Windows never shows two windows in step, so while the camera moves
                # this one carries Maya's finished frame together with the pins.
                ratio = self.devicePixelRatioF()
                painter.drawImage(self.rect(), self.frame.read(
                    int(self.viewport.winId()), round(self.width()*ratio), round(self.height()*ratio)))
            painter.setPen(QtCore.Qt.NoPen)
            self._draw_tiles(painter, bounds)
            painter.setPen(QtCore.Qt.NoPen)
            self._draw_distortion(painter, bounds)
            self._draw_pins(painter, bounds)
            self.draw_count += 1
            self.error = ''
        except Exception as error:
            self.error = '{}: {}'.format(type(error).__name__, error)
        finally:
            if painter is not None:
                painter.end()

    def shutdown(self):
        """Stop native painting before Maya replaces a mesh or UV widget."""
        if self.closing:
            return
        self.closing = True
        self.raster_timer.stop()
        self.projection_changed = None
        self._cancel_async_raster()
        self.setUpdatesEnabled(False)
        self.payload = []
        self.selected_points = []
        self.tiles = []
        self.distortion = []
        self.distortion_polygons = []
        self.distortion_polygon_cache.clear()
        self.distortion_groups.clear()
        self.group_caches.clear()
        self.group_polygons.clear()
        self.group_rectangles.clear()
        self.distortion_raster = None
        self.view_changed = None
        viewport = self.viewport
        if viewport is not None:
            try:
                viewport.removeEventFilter(self)
            except RuntimeError:
                pass
        self._watch_hosts(())
        self.hide()
        self.close()
        self.viewport = None
        self.editor_root = None


class ViewportEdgeOverlay(HostedOverlay):
    """Transparent model-viewport layer for non-selectable validation edges."""
    def __init__(self, viewport):
        super().__init__(viewport, QtCore.Qt.Tool | QtCore.Qt.FramelessWindowHint |
                         QtCore.Qt.WindowTransparentForInput |
                         QtCore.Qt.WindowDoesNotAcceptFocus)
        self.viewport = viewport
        self.setObjectName('uvStraightViewportEdgeOverlay')
        self.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(QtCore.Qt.WA_NoSystemBackground, True)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WA_QuitOnClose, False)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.segments = []
        self.closing = False
        self.view_changed = None
        viewport.installEventFilter(self)
        self.sync_geometry()

    def sync_geometry(self):
        if self.closing or self.viewport is None:
            return
        geometry = QtCore.QRect(self.viewport.mapToGlobal(QtCore.QPoint(0, 0)),
                                self.viewport.size())
        if self.geometry() != geometry:
            self.setGeometry(geometry)
        visible = bool(self.segments) and self._host_shown()
        if self.isVisible() != visible:
            self.setVisible(visible)

    def eventFilter(self, watched, event):
        if self.closing or self._owner_event(watched, event):
            return False
        if event.type() in (QtCore.QEvent.Close, QtCore.QEvent.Destroy):
            self.closing = True
            self.segments = []
            self.hide()
            return False
        if event.type() in (QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonPress,
                            QtCore.QEvent.MouseButtonRelease, QtCore.QEvent.Wheel,
                            QtCore.QEvent.Resize, QtCore.QEvent.Show,
                            QtCore.QEvent.Move):
            if self.view_changed is not None:
                self.view_changed()
        if event.type() in (QtCore.QEvent.Resize, QtCore.QEvent.Move,
                            QtCore.QEvent.Show, QtCore.QEvent.Hide,
                            QtCore.QEvent.WindowStateChange):
            self.sync_geometry()
        return False

    def set_segments(self, segments):
        changed = list(segments) != self.segments
        self.segments = list(segments)
        self.sync_geometry()
        if changed:
            self.update()

    def paintEvent(self, event):
        if self.closing or not self.segments:
            return
        painter = QtGui.QPainter(self)
        try:
            painter.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
            painter.fillRect(self.rect(), QtCore.Qt.transparent)
            painter.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            painter.setClipRect(self.rect())
            shadow = QtGui.QPen(QtGui.QColor(35, 0, 0, 210), 5.5)
            shadow.setCapStyle(QtCore.Qt.RoundCap)
            painter.setPen(shadow)
            for first, second in self.segments:
                painter.drawLine(first, second)
            red = QtGui.QPen(QtGui.QColor(255, 35, 18), 3.2)
            red.setCapStyle(QtCore.Qt.RoundCap)
            painter.setPen(red)
            for first, second in self.segments:
                painter.drawLine(first, second)
        finally:
            painter.end()

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        self.segments = []
        self.view_changed = None
        viewport = self.viewport
        if viewport is not None:
            try:
                viewport.removeEventFilter(self)
            except RuntimeError:
                pass
        self._watch_hosts(())
        self.hide()
        self.close()
        self.viewport = None
