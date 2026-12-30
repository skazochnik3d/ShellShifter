"""Tooltip language for the English ShellShifter interface."""
from html import escape, unescape
import re

import maya.cmds as cmds
from PySide6 import QtCore, QtGui, QtWidgets


OPTION = 'shellShifterLanguage'
TOOLTIP_TEXT_WIDTH = 310
_locale = None

TOOLTIPS = {
    'Pins': 'Показать пины',
    'Show Done': 'Показать готовые меши',
    'Texel': 'Тексель',
    'Pack to Other': 'Паковать к остальным',
    'Pack selected shells around visible shells already in the target tile.': 'Пакует выбранные шеллы вокруг видимых шеллов в целевом тайле.',
    'Texel Groups': 'Группы текселя',
    'Group Tiles': 'Квадраты групп',
    'Show a colored square for every Texel Group in the neighboring UV tiles, up to four per tile. Drop shells with the pointer over a square to add them to the group; the shells in the square are packed tightly and scaled together to fill it, UV Stacks kept as in Packing. Drag a square by its name to another tile; hold Shift to move all squares. Double-click the name to select the group\'s shells.': 'Показывает в соседних UV-тайлах цветной квадрат каждой тексель-группы, до четырёх в тайле. Отпусти шеллы, когда курсор над квадратом, чтобы добавить их в группу: шеллы в квадрате плотно упаковываются и вместе масштабируются под его размер, стеки UV сохраняются, как в Packing. Квадрат можно перенести в другой тайл за имя, с Shift переносятся все квадраты. Двойной клик по имени выделяет шеллы группы.',
    'Keep Texel Groups': 'Сохранять тексель групп',
    'Pack at the exact Texel Group densities. Shells in a UV stack or fixed Shell Group share one scale, so the density applies to them as a whole. If the shells do not fit, all shells are reduced evenly, as little as possible. If they fit, the search continues for a more compact layout until the time or iteration limit or Stop.': 'Пакует с заданным текселем групп. Шеллы UV-стека или закреплённой Shell Group масштабируются вместе, поэтому тексель задаётся для них в целом. Если шеллы не помещаются, все шеллы равномерно уменьшаются, насколько это необходимо. Если помещаются, поиск более компактной раскладки идёт до лимита времени, итераций или остановки.',
    'Shell Groups': 'Группы шеллов',
    'Texture Transfer': 'Настройки переноса текстур',
    'Transfer & Connect Textures': 'Перенести и подключить текстуры',
    'Select in Tile': 'Выделить шеллы в тайле',
    'Assign…': 'Назначить текстуры…',
    'Clear Material Textures': 'Отсоединить все карты материала',
    'Convert': 'Конвертировать текстуры',
    'View': 'Показать типы карт',
    'Refresh Assigned Materials': 'Обновить список материалов',
    'Toggle H Pin Axis': 'Переключить горизонтальные пины',
    'Toggle V Pin Axis': 'Переключить вертикальные пины',
    'Restore the default keymaps and pie menu layout. Use Apply Keymaps to save shortcut changes.': 'Вернуть стандартные хоткеи и раскладку пай-меню. Нажми Apply Keymaps, чтобы сохранить изменения хоткеев.',
    'Show or hide the overlap results. The report and selection are kept.': 'Показать или свернуть результаты проверки наложений. Отчёт и выделение сохраняются.',
    'Unwrap': 'Развёртка',
    'Unwrap Mesh': 'Развернуть меш',
    'Unfold': 'Развернуть',
    'Relax': 'Релакс',
    'Cut': 'Разрезать',
    'Sew': 'Сшить',
    'Flip': 'Отразить',
    'Rotate': 'Повернуть',
    'Packing': 'Упаковка',
    'Pack UVs': 'Упаковать UV',
    'Choose UV Tile': 'Выбрать тайл',
    'To Square': 'В квадрат',
    'To Rectangle': 'В прямоугольник',
    'H / V Pins': 'Пины H / V',
    'Manual Pins': 'Ручные пины',
    'Auto Pins': 'Автопины',
    'H pin': 'H пин',
    'V pin': 'V пин',
    'Pin the selected UV points or edges horizontally.': 'Закрепить выбранные UV-точки или рёбра по горизонтали.',
    'Pin the selected UV points or edges vertically.': 'Закрепить выбранные UV-точки или рёбра по вертикали.',
    'Two points per shell pin the shortest UV path between them.': 'Две точки на шелле закрепляют кратчайший UV-путь между ними.',
    'Unpin': 'Снять',
    'Edit Pins': 'Редактировать пины',
    'Straighten Quads': 'Квады',
    'Orient Shells': 'Ориентация',
    'Checker': 'Чекер',
    'Apply Checker': 'Нанести чекер',
    'Gray Squares': 'Серые квадраты',
    'Color Labels': 'Цветные метки',
    'Remove Checker': 'Убрать чекер',
    'Checker Tiling': 'Повторы чекера',
    'Display': 'Отображение',
    'Wireframe': 'Каркас',
    'Show Pins': 'Показать пины',
    'Show Color': 'Показать цвет',
    'Clear Color': 'Убрать цвет',
    'Get': 'Взять',
    'Set': 'Зад.',
    'Clear': 'Сброс',
    'Materials': 'Материалы',
    'UV Checks': 'Проверка UV',
    'Find Small / Thin Shells': 'Найти мелкие и тонкие шеллы',
    'Check Hard Edges': 'Проверить жёсткие рёбра',
    'Select Overlaps': 'Выделить наложения',
    'Fix Butterfly Overlaps': 'Разрезать бабочки',
    'Fix Butterfly': 'Разрезать бабочки',
    'Bad Overlaps': 'Плохие наложения',
    'Cleanup': 'Очистить UV-наборы',
    'Finished Unwrap Meshes': 'Меши с готовой развёрткой',
    'Mark Done': 'Готово',
    'Clear Done': 'Снять отметку',
    'Move Overlaps': 'Сдвиг наложений',
    'Set Selection as Original': 'Назначить оригиналы',
    'Set Selected': 'Назначить',
    'Clear Originals': 'Сбросить оригиналы',
    'Analyse': 'Анализ',
    'Stack Shells': 'Совместить',
    'Analyse Select': 'Анализ и выбор',
    'Updates': 'Обновления',
    'Check for Updates': 'Проверить обновления',
    'Open ShellShifter': 'Открыть ShellShifter',
    'Keymaps': 'Горячие клавиши',
    'H: orange | V: cyan | shared angle: white\nWheel: zoom. Drag: pan. Refresh: frame all.': 'H: оранжевый | V: голубой | общий угол: белый\nКолесо — масштаб. Перетаскивание — панорама. Refresh — показать всё.',
    'Pin this section open': 'Закрепить раздел открытым.',
    'Drag to move the window': 'Перетащи, чтобы переместить окно.',
    'Pin the window to keep it open while working in Maya': 'Закрепить окно, чтобы оно оставалось открытым при работе в Maya.',
    'Close window': 'Закрыть окно.',
    'Mark selected meshes as done. Show Done displays them in green. The mark is saved in the scene.': 'Пометить выбранные меши как готовые. Show Done показывает их зелёным. Отметка сохраняется в сцене.',
    'Clear done marks and hide the yellow Originals highlight on selected meshes. This is saved with the scene.': 'Снять отметку готовности и скрыть жёлтую подсветку оригиналов на выбранных мешах. Изменения сохраняются в сцене.',
    'Show green completion colors on marked meshes. Turning this off keeps their marks.': 'Показать зелёную подсветку готовых мешей. При выключении отметки сохраняются.',
    'Change the checker texture while preserving checker density.': 'Сменить текстуру чекера с сохранением его плотности.',
    'Add a custom texture to the checker library': 'Добавить свою текстуру в библиотеку чекеров.',
    'Straighten selected quad grids and suitable strips with triangles or n-gons.\nStrips preserve UV area and receive H/V guides along their long sides.\nStrips then run constrained Unfold; quad grids do not.': 'Выпрямить выбранные сетки из квадов и подходящие полосы с треугольниками или n-гонами.\nУ полос сохраняется площадь UV, а вдоль длинных сторон добавляются H/V-направляющие. После этого Unfold запускается для полос с направляющими.',
    'Rotate the whole shell to the nearest U or V axis, preserving shape and scale.\nTwo selected UV points define a line; larger selections use selected boundary directions.\nRotation is at most 45 degrees. A single selected UV uses the shell boundary.': 'Повернуть весь шелл к ближайшей оси U или V с сохранением формы и масштаба.\nДве выбранные UV-точки задают линию. При большем выделении учитываются направления границ.\nПоворот ограничен 45°. При одной выбранной точке используется граница шелла.',
    'Preserve existing UV seams, cut selected and hard edges, Unfold without pins, then Orient Shells and pack.\nH/V pins are not assigned automatically. Existing pins are removed.': 'Сохранить существующие UV-швы, разрезать по выбранным и жёстким рёбрам, выполнить Unfold без пинов, затем ориентировать и упаковать шеллы.\nСуществующие пины удаляются.',
    'Cut UVs along the selected edges. UVs stay in place, H/V pins are kept.': 'Разрезать UV по выбранным рёбрам. UV остаются на месте, H/V-пины сохраняются.',
    'Sew the selected UV seams. The smaller shell moves to the larger one, H/V pins are kept.': 'Сшить UV по выбранным швам. Меньший шелл придвигается к большему, H/V-пины сохраняются.',
    'Unfold the selection. Right after Shift + wheel pins, Unfold affects the entire shell.': 'Развернуть выделенные UV. Сразу после пинов Shift + колесо разворачивается весь шелл.',
    'Reduce distortion in the selection. Right after Shift + wheel pins, Relax affects the entire shell.': 'Уменьшить искажения выделенных UV. Сразу после пинов Shift + колесо обрабатывается весь шелл.',
    'Shared rotation angle for selected shells about their combined UV-vertex center.': 'Общий угол поворота выбранных шеллов вокруг центра всех их UV-вершин.',
    'Show or hide wireframe on selected shaded meshes in 3D views.\nUVs, selection and preview colors are preserved.': 'Показать или скрыть каркас выбранных мешей в 3D-видах.\nUV, выделение и цвета предпросмотра сохраняются.',
    'Show H/V pins in the UV Editor.': 'Показать пины H/V в UV Editor.',
    'Show distortion on selected visible objects in real time. The UV Editor shows selected meshes or shells. Deselect to clear the display.': 'Показывать искажения на выделенных видимых объектах в реальном времени. UV Editor отображает выбранные меши или шеллы. Сними выделение, чтобы убрать подсветку.',
    'Click an edge to toggle pins.\nH/V: choose axis. Both: auto. Neither: off.\nShift + wheel: pin by angle.': 'Клик по ребру включает или снимает пины.\nH/V: выбор оси. Обе: авто. Ни одной: выкл.\nShift + колесо: пины по углу.',
    'Get average texel density of selected shells, with equal weight per shell': 'Получить средний тексель выбранных шеллов. Каждый шелл имеет одинаковый вес.',
    'Show texel density on selected meshes. Colors and groups update after UV edits, geometry changes and Undo/Redo until Clear Color is clicked.': 'Показать тексель на выбранных мешах. Цвета и группы обновляются после изменения UV, геометрии и Undo/Redo до нажатия Clear Color.',
    'Show checker textures. Switching on also applies the checker to the selected meshes.': 'Показать чекер. При включении чекер сразу назначается на выделенные меши.',
    'Choose a power-of-two map size': 'Выбрать размер карты (степень двойки)',
    'Texel density in pixels per scene unit at the selected map size.': 'Тексель в пикселях на единицу сцены при выбранном размере карты.',
    'Infer the axis for edge clicks from the selected UV points.': 'Определять ось для кликов по рёбрам по выделенным UV-точкам.',
    'Materials are ready after their source UVs have been saved by packing.': 'Материалы готовы, когда исходные UV сохранены упаковкой.',
    'Show material names': 'Показать названия материалов',
    'Show material spheres': 'Показать сферы материалов',
    'Show maps connected to the selected material': 'Показать карты, подключённые к выбранному материалу',
    'Show every texture slot of the material': 'Показать все текстурные слоты материала',
    'Hide all maps of the selected material. One Undo restores them.': 'Скрыть все карты выбранного материала. Одно Undo возвращает их.',
    'Show all maps of the selected material. One Undo restores them.': 'Показать все карты выбранного материала. Одно Undo возвращает их.',
    'Match texture files to materials by name, then review assignments and replacements.': 'Сопоставить файлы текстур с материалами по имени, затем проверить назначения и замены.',
    'Drop files here or anywhere on the Materials panel.': 'Перетащи файлы сюда или в любое место панели Materials.',
    'Keep distortion on the selected meshes after they are deselected and turn the display on.': 'Сохранять искажения на выделенных мешах после снятия выделения и включить отображение.',
    'Stop keeping distortion on the selected meshes. Selected meshes still show it while selected.': 'Перестать сохранять искажения на выделенных мешах. Пока меши выделены, искажения на них видны.',
    'Show distortion in real time on selected visible objects and on objects marked with Apply Distortion. The UV Editor shows selected meshes or shells.': 'Показывать искажения в реальном времени на выделенных видимых объектах и на объектах, отмеченных через Apply Distortion. UV Editor показывает выделенные меши или шеллы.',
    'Show texel colors previously assigned using Show Color.': 'Показать цвета текселя, назначенные через Show Color.',
    'Select whole visible shells inside a UV tile on the meshes shown in the UV Editor.': 'Выделить целиком видимые шеллы внутри UV-тайла на мешах, показанных в UV Editor.',
    'Point at any tile in the UV Editor and left-click. Esc or right-click cancels.': 'Наведи на любой тайл в UV Editor и нажми ЛКМ. Esc или ПКМ — отмена.',
    'Enable built-in actions and load their default keys. Apply Keymaps saves the keys.': 'Включить встроенные действия и загрузить их клавиши по умолчанию. Apply Keymaps сохраняет клавиши.',
    'Replace the marking menu with the default layout immediately.': 'Сразу заменить marking menu раскладкой по умолчанию.',
    'Empty position': 'Пустая позиция',
    'Automatic check at startup and every 4 hours.': 'Автоматическая проверка при запуске и каждые 4 часа.',
    'Update installed. Restart Maya to finish.': 'Обновление установлено. Перезапусти Maya, чтобы завершить.',
    'Checking for updates…': 'Проверка обновлений…',
    'Downloading and verifying…': 'Загрузка и проверка…',
    'Download complete. Finish the current UV operation, then click Install.': 'Загрузка завершена. Заверши текущую UV-операцию и нажми Install.',
    'Update installed. Reopening ShellShifter…': 'Обновление установлено. ShellShifter открывается заново…',
    'Updates support Maya 2025, 2026 and 2027.': 'Обновления поддерживают Maya 2025, 2026 и 2027.',
    'No zero-area shells found.': 'Шеллы с нулевой площадью не найдены.',
    'No hard edges without UV cuts.': 'Жёстких рёбер без UV-швов нет.',
    'No sewn folds found': 'Сшитых складок не найдено',
    'Scene changed. Run the check again.': 'Сцена изменилась. Запусти проверку снова.',
    'Preparing check…': 'Подготовка проверки…',
    'Checking overlaps…': 'Проверка наложений…',
    'Rechecking edited UVs…': 'Повторная проверка изменённых UV…',
    'Check stopped. Previous results kept.': 'Проверка остановлена. Прежние результаты сохранены.',
    'Check stopped when the window closed.': 'Проверка остановлена: окно закрыто.',
    'Stacking stopped. UVs were not changed.': 'Стакинг остановлен. UV не изменены.',
    'Stacking stopped when the window closed.': 'Стакинг остановлен: окно закрыто.',
    'No matching shells found in the selection.': 'В выделении нет совпадающих шеллов.',
    'Selected points do not match. Select the same points on each shell, two or more.': 'Выделенные точки не совпадают. Выдели на каждом шелле одни и те же точки, не меньше двух.',
    'Scene changed. Run UV Set Cleanup on selected meshes or groups.': 'Сцена изменилась. Запусти UV Set Cleanup на выделенных мешах или группах.',
    'Checking UV sets...': 'Проверка UV-наборов...',
    'Add a UV set to keep. The first tag is the cleanup destination.': 'Добавь UV-набор для сохранения. Первый тег — целевой набор очистки.',
    'UV Set Cleanup stopped. No UV sets were changed.': 'UV Set Cleanup остановлен. UV-наборы не изменены.',
    'No extra UV sets found on the selected meshes.': 'На выделенных мешах нет лишних UV-наборов.',
    'No UV shell overlaps reached 50% coverage.': 'Ни одно наложение UV-шеллов не достигло 50% покрытия.',
    'Select whole shells whose overall dimension or local polygon-strip width is below the threshold.': 'Выделить целиком шеллы, у которых общий размер или ширина отдельной полосы полигонов ниже порога.',
    'Scale each selected small/thin shell up by the smallest factor that brings it to the threshold. Pack UVs keeps that size. Changing the selection, Min feature size or Map Size returns Find.': 'Увеличить каждый выделенный мелкий или тонкий шелл на минимальный масштаб, при котором он доходит до порога. Pack UVs сохраняет этот размер. После смены выделения, Min feature size или Map Size кнопка снова ищет.',
    'Select whole UV shells collapsed to a line or point in the current UV set.': 'Выделить шеллы, схлопнутые в линию или точку в текущем наборе UV.',
    'Find and select all hard edges without UV cuts. Use the arrows to select and frame one edge loop at a time in the viewport.': 'Найти и выделить все жёсткие рёбра без UV-швов. Стрелки выделяют и приближают каждый луп рёбер по очереди в 3D-вьюпорте.',
    'Focus the previous hard edge loop without UV cuts.': 'Приблизить предыдущий луп жёстких рёбер без UV-швов.',
    'Focus the next hard edge loop without UV cuts.': 'Приблизить следующий луп жёстких рёбер без UV-швов.',
    'Restore sewn seams where neighboring UV faces fold onto the same side. Cut and select shell boundaries on selected meshes or fully selected shells. UVs stay in place; current UV sets are used. Supports Undo.': 'Восстановить швы там, где соседние UV-полигоны сложились на одну сторону. Разрезать и выделить границы на выбранных мешах или полностью выделенных шеллах. Положение UV сохраняется. Используются текущие наборы UV. Поддерживается Undo.',
    'Distance moved per arrow click, in UV tiles.': 'Расстояние, на которое стрелка сдвигает шеллы за одно нажатие, в UV-тайлах.',
    'Add selected meshes or UV shells to the originals.': 'Добавить выбранные меши или UV-шеллы в список оригиналов.',
    'Remove only selected meshes or UV shells from the originals.': 'Убрать из списка оригиналов выбранные меши или UV-шеллы.',
    'Show assigned originals in yellow in the model viewport.': 'Подсветить назначенные оригиналы жёлтым в окне 3D-вида.',
    'Find overlapping copies only among selected UV shells, in any tiles.\nOne source remains in each stack; flipped copies are selected first.\nSelecting a mesh or group checks all its shells. UVs are not moved.': 'Найти наложенные копии среди выделенных шеллов в любых тайлах.\nВ каждом стаке остаётся один оригинал, зеркальные копии выделяются первыми.\nПри выборе меша или группы проверяются все их шеллы. Положение UV сохраняется.',
    'Select whole visible shells inside a tile on selected meshes or in a group.\nPoint at a tile in the UV Editor and left-click. Esc or right-click cancels.\nShells crossing tile boundaries are not selected.': 'Выделить целые видимые шеллы внутри тайла на выбранных мешах или в группе.\nНаведи курсор на тайл и нажми ЛКМ. Esc или ПКМ отменяет выбор.\nШеллы, пересекающие границу тайла, пропускаются.',
    'Square texture size: 2, 4, 8, …, 4096, 8192. Arrows double or halve the size.': 'Размер квадратной текстуры: 2, 4, 8, …, 4096, 8192. Стрелки удваивают или уменьшают размер вдвое.',
    'Square: U 0–1, V 0–1. Half (lower half): U 0–1, V 0–0.5.\nShell proportions are preserved.\nThe area is relative to the selected tile. Gap and Margin are calculated in pixels using Size.': 'Square: U 0–1, V 0–1. Half: U 0–1, V 0–0,5.\nПропорции шеллов сохраняются.\nОбласть отсчитывается от выбранного тайла. Gap и Margin рассчитываются в пикселях по значению Size.',
    'Unlimited searches until Stop and Keep Best is clicked. Set a time in seconds to limit the search. The best complete layout is always retained.': 'Искать раскладку до нажатия Stop and Keep Best. Можно задать лимит в секундах. Лучшая полная раскладка сохраняется.',
    'Completed iteration limit; 0 is unlimited. One batch of GPU candidates counts as one iteration. The first time or iteration limit reached stops the search and retains the best complete layout.': 'Лимит завершённых итераций. 0 означает поиск без лимита. Один пакет вариантов на GPU считается одной итерацией. Поиск остановится по первому достигнутому лимиту времени или итераций.',
    'Rebuild textures for a new UV layout.\n'
    'Same Mesh: enable before Pack UVs to save the original UVs.\n'
    'Duplicate Mesh: pick Source with old UVs and textures, then Target with new UVs. No packing needed.\n'
    'Choose a resolution and output folder, then click Transfer & Connect Textures.': (
        'Пересчитать текстуры под новую развёртку.\n'
        'Same Mesh — включи перед Pack UVs, чтобы сохранить исходные UV того же меша.\n'
        'Duplicate Mesh — укажи в Source меш со старыми UV и текстурами, а в Target — меш с новыми UV. Паковка не нужна.\n'
        'Выбери разрешение и папку сохранения. Нажми Transfer & Connect Textures, чтобы подключить новые карты.'),
    'Same Mesh saves the original UVs when you pack. Duplicate Mesh uses the Source and Target you pick.': 'Same Mesh сохраняет старые UV при паковке. В Duplicate Mesh выбери Source со старыми UV и Target с новыми.',
    'Rebuild textures from saved UVs and connect them to the same mesh.': 'Пересчитать текстуры по сохранённым UV и подключить их к тому же мешу.',
    'Transfer textures from the selected Source UVs to Target UVs. No packing is required. Source and unrelated objects keep their materials.': 'Пересчитать карты с UV меша Source на UV меша Target. Паковка не нужна. Новые карты подключаются только к Target.',
    'Pack selected whole shells into the target tile, respecting visible fixed shells on selected meshes and UV Area. Unselected shells stay fixed. Selecting an object includes all its visible shells.\nRunning again with the same shells and settings continues from the best result. UV, geometry, visibility or material changes reset preparation.': 'Упаковать целые выделенные шеллы в целевой тайл с учётом неподвижных видимых шеллов и UV Area. При выборе объекта учитываются все его видимые шеллы.\nПовторный запуск с теми же шеллами и настройками продолжает поиск от лучшего результата. Изменения UV, геометрии, видимости или материалов запускают подготовку заново.',
    'Choose the packing target: point at a whole tile in the UV Editor and left-click. Esc or right-click cancels. Shell selection is preserved.': 'Выбрать тайл для паковки. Наведи курсор на тайл в UV Editor и нажми ЛКМ. Esc или ПКМ отменяет выбор. Выделение шеллов сохраняется.',
    'Stretch selected shells from the lower half to the full square: V ×2 about V=0; U is unchanged. Selecting any part includes the whole shell. One Undo restores the layout.': 'Растянуть шеллы из нижней половины тайла на весь квадрат. V удваивается относительно V=0, U сохраняется. Частичное выделение включает весь шелл. Поддерживается Undo.',
    'Compress selected shells into the lower half: V ×0.5 about V=0; U is unchanged. Selecting any part includes the whole shell. One Undo restores the layout.': 'Сжать шеллы в нижнюю половину тайла. V уменьшается вдвое относительно V=0, U сохраняется. Частичное выделение включает весь шелл. Поддерживается Undo.',
    'A preliminary estimate is shown during the search. The final result uses the UV union area: overlapping regions count once. Padding is included in free space.': 'Во время поиска показана оценка. В итоговом расчёте пересечения считаются один раз, а отступы входят в свободное место.',
    'GPU: completed search cycles; one GPU batch counts once. CPU: completed independent trials. The two counters are shown separately.': 'GPU считает завершённые циклы поиска по одному на пакет вариантов. CPU считает независимые попытки. Счётчики показаны отдельно.',
    'Total complete layouts from GPU and CPU. Improvements count changes to their shared best result, including accepted CPU improvements once.': 'Число полных раскладок с GPU и CPU. Каждое улучшение общего лучшего результата учитывается один раз.',
    'Stop searching and apply the best complete layout. If Fill Gaps is enabled, a final pass redistributes small shells; that pass can be stopped separately.': 'Остановить поиск и применить лучшую полную раскладку. Если включён Fill Gaps, заключительное перераспределение мелких шеллов можно остановить отдельно.',
    'Stop redistribution and apply the complete layout with the moves already made.': 'Остановить перераспределение и применить раскладку с уже выполненными перемещениями.',
    'Free area estimated from the UV union. Overlapping regions count once; padding is included in free space.': 'Свободное место оценено по объединению UV-областей. Пересечения учитываются один раз, отступы входят в свободное место.',
    'Preliminary estimate by UV groups. Fixed overlaps count once; overlaps within moving groups may affect the result.': 'Предварительная оценка по UV-группам. Фиксированные наложения считаются один раз. Наложения в подвижных группах могут влиять на оценку.',
    "Show or hide this group's shells only in the UV Editor. The 3D model remains visible.": 'Показать или скрыть шеллы группы в UV Editor. Модель остаётся видимой в 3D.',
    'Change the group color.': 'Изменить цвет группы.',
    'Drag to change the height of the list.': 'Потяни, чтобы изменить высоту списка.',
    'Add the selected shells to this group.': 'Добавить выделенные шеллы в эту группу.',
    'Add the selected shells to this group and give them its texel density at the Packing Map Size.': 'Добавить выделенные шеллы в эту группу и назначить им её тексель при Map Size из Packing.',
    'Target density in px/unit for both Density modes. Packing fits the layout with a shared scale. Hover to see current density.': 'Целевой тексель в пикселях на единицу при любом положении Density. Раскладка масштабируется целиком. Наведи курсор, чтобы узнать текущий тексель.',
    'Toggle shell colors by group. This is independent of shell visibility (the eye in each row).': 'Показать цвета групп. Видимость шеллов регулируется значком глаза в каждой строке.',
    'New group from the selected shells. With nothing selected, creates an empty group.': 'Создать группу из выделенных шеллов. Если ничего не выделено, создаётся пустая группа.',
    'Double-click: select the shells. Right-click: group actions.': 'Двойной клик выделяет шеллы группы, ПКМ открывает действия с группой.',
    'Click a result to select and frame its UV shells.\nCtrl / Shift selects multiple groups.': 'Нажми на результат, чтобы выделить и показать его шеллы.\nCtrl или Shift позволяет выделить несколько групп.',
    'Select the source mesh first, then the target meshes, and click Transfer UVs.\nUV coordinates and seams from the first mesh are copied to the current UV sets of the others.\nIncompatible meshes are skipped with a notification.\nThe source stays unchanged. All changes are one Undo. Click again to cancel the search.': 'Выбери меш-источник, затем целевые меши и нажми Transfer UVs.\nКоординаты и швы UV копируются в текущие UV-наборы целей. Несовместимые меши пропускаются с уведомлением.\nИсточник сохраняется. Перенос отменяется одним Undo. Повторный клик останавливает поиск.',
    'Stack selected shells with matching topology and similar geometry.\nThe least distorted shell is the reference for the UV alignment.\nShells that differ slightly: select the same UV points on each, and Stack joins them at these points.\nOnly current UV sets change. Click again to stop the search.': 'Совместить выделенные шеллы с одинаковой топологией и похожей геометрией.\nЗа образец берётся шелл с наименьшими искажениями.\nЕсли шеллы немного отличаются, выдели на каждом одни и те же точки UV: Stack соединит их по этим точкам.\nОперация применяется к текущим наборам UV. Повторный клик останавливает поиск.',
    'Refresh assigned materials': 'Обновить список назначенных материалов.',
    'Choose a material to select its UVs and view its textures.': 'Выбери материал, чтобы выделить его UV и увидеть его текстуры.',
    'Assign multiple textures by set name and map type. Drop files or a folder onto Assign or Materials. Only files directly inside a folder are read.': 'Назначить сразу несколько текстур по имени сета и типу карты. Перетащи файлы или папку на Assign или Materials. Из папки читаются файлы верхнего уровня.',
    'Disconnect all textures from the selected material. One Undo restores them.': 'Отсоединить все текстуры выбранного материала. Одно Undo восстанавливает подключения.',
    'Choose image files, conversion settings, and an output folder.': 'Выбрать файлы, настройки конвертации и папку для результата.',
    'Show or hide each map type across all texture sets.': 'Показать или скрыть каждый тип карт во всех текстурных сетах.',
    'Output size on the longest side. A 2:1 map at 2K becomes 2048 × 1024.': 'Размер по длинной стороне. Карта 2:1 при выборе 2K получится размером 2048 × 1024.',
    'Output file format': 'Формат выходного файла.',
    'Bits per channel. TGA supports 8 bit.': 'Битность канала. TGA поддерживает 8 бит.',
    'Choose the output folder and convert the selected files.': 'Выбрать папку и конвертировать выбранные файлы.',
    'Close': 'Закрыть.',
    'AO is added to Opacity only when every UDIM tile has an actual alpha channel.': 'Карта AO подключается к Opacity, если у каждого тайла UDIM есть альфа-канал.',
    'Choose RGB, an individual color channel, or the image alpha channel.': 'Выбрать RGB, отдельный цветовой канал или альфа-канал.',
    'Materials and maps are read from Source. Transfer connects new material copies only to Target.': 'Материалы и карты читаются из Source. Копии материалов подключаются к Target.',
    'Yellow: UVs unchanged; red: error; green: transfer enabled. Click a ready material to disable or re-enable its transfer. Gray: transfer cancelled or completed.': 'Жёлтый — UV без изменений. Красный — ошибка. Зелёный — перенос включён. Нажми на готовый материал, чтобы включить или исключить его. Серый — перенос отменён или завершён.',
    'Output texture width in pixels. Arrows double or halve it.': 'Ширина выходной текстуры в пикселях. Стрелки удваивают или уменьшают значение вдвое.',
    'Output texture height in pixels. Arrows double or halve it.': 'Высота выходной текстуры в пикселях. Стрелки удваивают или уменьшают значение вдвое.',
    'Link output texture width and height.': 'Связать ширину и высоту выходной текстуры.',
    'Configure green-channel direction and storage format for input and output normal maps.': 'Настроить направление зелёного канала и формат хранения исходных и выходных карт нормалей.',
    'Normal-map green-channel direction: +Y (OpenGL) or −Y (DirectX).': 'Направление зелёного канала карты нормалей: +Y (OpenGL) или −Y (DirectX).',
    'Auto estimates Y from the texture; when unsure, it uses the direction in brackets. Choose an explicit direction for known bakes.': 'Auto определяет Y по самой текстуре, а при сомнении берёт направление в скобках. Если формат запекания известен, выбери его явно.',
    'Output file format. PSD is saved flattened, without layers.': 'Формат выходного файла. PSD сохраняется одним сведённым изображением, без слоёв.',
    'Normal-map format: three RGB channels or two RG channels with blue reconstruction.': 'Формат карты нормалей: RGB или два канала RG с восстановлением синего.',
    "Changing a material's normal-map format creates a compatible copy.": 'При смене формата нормалей создаётся совместимая копия материала.',
    'Output folder for transferred textures.': 'Папка для перенесённых текстур.',
    'Choose an output folder for textures.': 'Выбрать папку для сохранения текстур.',
    'Open the selected folder. Output textures are saved directly into it with unique names.': 'Открыть выбранную папку. Текстуры сохраняются в ней с уникальными именами.',
    'Transfer runs on the GPU. If OpenCL is unavailable, CPU is used and the report explains why. Bit depth is preserved per source map; mixed UDIMs use the highest depth. Padding rounds up to whole pixels. Input: 8/16-bit PNG/TIFF/PSD (merged), TGA and JPEG. TIFF without alpha or float channels.': 'Перенос выполняется на GPU. Если OpenCL недоступен, используется CPU с указанием причины в отчёте. Битность берётся из исходной карты, для смешанных UDIM — максимальная. Отступ округляется вверх до целого пикселя. Входные форматы: PNG/TIFF/PSD 8 или 16 бит (у PSD — сведённое изображение), TGA и JPEG. Для TIFF поддерживаются каналы без альфы и без плавающей точки.',
    'Transfer available maps of enabled materials from source UVs to repacked UVs and connect the new files. Individual map errors produce warnings; other maps are saved. Yellow Ready with Warnings indicates partial availability. Gray materials are excluded. Other materials are preserved.': 'Перенести доступные карты включённых материалов на новые UV и подключить файлы. Ошибки отдельных карт попадают в предупреждения, остальные карты сохраняются. Жёлтая строка означает частичную доступность. Серые материалы пропускаются.',
    'Add a shortcut for a ShellShifter action': 'Добавить сочетание для команды ShellShifter.',
    'Click to record a shortcut, then click Apply Keymaps. Custom mouse-button or wheel shortcuts require Ctrl, Alt or Shift.': 'Запиши сочетание и нажми Apply Keymaps. Для кнопок мыши или колеса нужен Ctrl, Alt или Shift.',
    'Already added to Keymaps': 'Команда уже добавлена в Keymaps.',
    'Click to record a new mouse shortcut. Esc cancels.': 'Записать новое сочетание с кнопкой мыши. Esc отменяет запись.',
    'Enable or disable this shortcut immediately.': 'Включить или отключить сочетание сразу.',
    'Add a UV set to preserve': 'Добавить набор UV, который нужно сохранить.',
    'The first tag is the target UV set for cleanup. Additional tags protect existing UV sets without changing their UVs. Shells with up to 5% distortion are preferred. The others come from the set with the best layout.': 'Первый тег задаёт целевой UV-набор. Остальные теги защищают соответствующие наборы и их UV. Сначала берутся шеллы с искажением до 5%, остальные — из набора с лучшей развёрткой.',
    'Check selected meshes or groups, merge suitable shells into the UV set from the first Keep sets tag, and delete unprotected UV sets. The entire operation supports Undo.': 'Проверить выбранные меши или группы, объединить подходящие шеллы в первый защищённый UV-набор и удалить остальные незащищённые наборы. Поддерживается Undo.',
    'Tooltip language': 'Язык подсказок',
    'Unpin section': 'Открепить раздел.',
    'Unpin the window to close it when clicking outside': 'Открепить окно. Оно будет закрываться при клике снаружи.',
    'On: normalize ungrouped shells to the base density. Off: retain their original relative sizes. Texel Group targets apply in both modes. The packer scales the complete layout together to fit.': 'Включено: шеллы вне групп приводятся к базовому текселю. Выключено: их относительные размеры сохраняются. Цели Texel Groups действуют в обоих режимах. Для вписывания вся раскладка масштабируется целиком.',
    'Allow 90-degree rotations for tighter packing. Packing favors horizontal elongated shells when Rotation is enabled. UV Stacks rotate as units. Shell shapes and mirrored orientation are preserved.': 'Разрешить повороты на 90° для плотной упаковки. Вытянутые шеллы по возможности размещаются горизонтально. Стаки поворачиваются целиком. Форма и зеркальность сохраняются.',
    'Keep UV overlaps as stacks when at least 80% of the larger shell is covered; shells that only touch or slightly overlap pack separately. Stacked shells move, rotate and scale as a group. Partial group selection includes overlapping visible shells on selected meshes. Spacing is measured between groups. Density normalization uses one shared factor.': 'Сохранять наложения UV стеками, если перекрыто не меньше 80% большего шелла; слегка заходящие друг на друга шеллы пакуются отдельно. Шеллы стека перемещаются, поворачиваются и масштабируются вместе. Частичное выделение включает видимые наложенные шеллы выбранных мешей. Зазоры считаются между группами, а масштаб текселя общий для группы.',
    'Run up to 4 CPU searches alongside the GPU.\nRequires Time ≥ 5 s and unlimited Iters.': 'До 4 поисков на CPU параллельно с GPU.\nTime ≥ 5 с, Iters без лимита.',
    'After packing, fill free pockets: redistribute compact small shells, then fit narrow strips and small L-shaped shells into remaining gaps. Placement uses actual outlines and preserves minimum Gap/Margin. Large shells, scale and rotations remain unchanged. With UV Stacks, stacks move as units. This pass takes up to 10 seconds and changes distribution, not total occupied area.': 'После упаковки перераспределить мелкие компактные шеллы и заполнить оставшиеся зазоры полосами и небольшими Г-образными шеллами. Используются реальные контуры и минимальные Gap/Margin. Положение крупных шеллов, масштаб и повороты сохраняются. Стаки перемещаются целиком. Проход занимает до 10 секунд, общая занятая площадь сохраняется.',
    "Absolute: pack the group's selected visible shells as one unit. Relative positions, rotations and scale remain fixed. The entire group may scale and rotate together.": 'Absolute: упаковать выбранные видимые шеллы группы одним блоком. Взаимное положение, повороты и масштаб сохраняются. Блок может поворачиваться и масштабироваться целиком.',
    'Relative: keep shells close together, similar to Cohesion 85%. Shells may move and rotate independently for tighter packing.': 'Relative: по возможности держать шеллы рядом, примерно как при Cohesion 85%. Для плотной упаковки шеллы могут перемещаться и поворачиваться отдельно.',
    'Expand texel density groups.': 'Раскрыть группы текселя.',
    'Expand packing groups.': 'Раскрыть группы упаковки.',
    'Current density is unavailable in the active UV set.': 'Текущий тексель недоступен в активном наборе UV.',
    'Group targets apply with Density on or off. Packing adjusts the overall scale to the available space.': 'Цели групп учитываются в обоих режимах Density. Паковка подгоняет общий масштаб под доступное место.',
    'Previous conflicting pair in this group.': 'Предыдущая конфликтующая пара в группе.',
    'Next conflicting pair in this group.': 'Следующая конфликтующая пара в группе.',
    'Drag to swap positions. Drop an action or menu item here.': 'Перетащи, чтобы поменять позиции. Сюда можно перетащить команду или пункт меню.',
    'Drag into the marking menu. Click to add.': 'Перетащи в круговое меню или нажми, чтобы добавить.',
    'Click to add a shortcut.': 'Нажми, чтобы добавить сочетание.',
    'Drop here to remove the action': 'Перетащи сюда, чтобы удалить команду',
    'Add an action to the marking menu': 'Добавить команду в круговое меню',
    'Drag to move. Drop onto the trash to remove.': 'Перетащи, чтобы переместить. Для удаления перетащи в корзину.',
    'RGB uses the full normal map. A single channel is interpreted as bump height.': 'RGB использует всю карту нормалей. Один канал интерпретируется как высота рельефа.',
    'Choose the source channel of this file.': 'Выбрать исходный канал этого файла.',
    'Expand or collapse maps for the selected material. The state is remembered.': 'Раскрыть или свернуть карты выбранного материала. Состояние сохраняется.',
    'Select a material to show its maps.': 'Выбери материал, чтобы увидеть его карты.',
    'Return to connected maps': 'Показать подключённые карты',
    'Show all texture slots': 'Показать все слоты текстур',
    'No texture connected': 'Текстура не подключена',
    'Maya shader input.': 'Вход шейдера Maya.',
    'Auxiliary material map; does not affect shading.': 'Вспомогательная карта материала. На шейдинг она не влияет.',
    'Left-click to choose a file, or drag and drop a file.': 'Выбери файл по ЛКМ или перетащи его сюда.',
    'Could not read the preview. Check the file path and image format.': 'Не удалось прочитать превью. Проверь путь и формат файла.',
    'Left-click to select UV shells in this density range.': 'Нажми ЛКМ, чтобы выделить шеллы в этом диапазоне текселя.',
    'Right-click: show or hide up to four subranges.': 'ПКМ: показать или скрыть поддиапазоны (до четырёх).',
    'Show or hide up to four subranges.': 'Показать или скрыть поддиапазоны (до четырёх).',
    'All shells in this range have the same density.': 'У всех шеллов в этом диапазоне одинаковый тексель.',
    'Source UV set': 'Исходный набор UV',
    'Target UV set': 'Целевой набор UV',
    'Use the selected mesh or group as Source': 'Использовать выбранный меш или группу как источник',
    'Use the selected mesh or group as Target': 'Использовать выбранный меш или группу как цель',
    'Choose set': 'Выбрать сет',
    'Choose map type': 'Выбрать тип карты',
    'Duplicate: keep one': 'Дубликат. Оставь одну карту.',
    'Assign': 'Назначить',
    'Replace': 'Заменить',
    'Skip': 'Пропустить',
    'Set the texel density of selected shells at the current Map Size.': 'Установить тексель выбранных шеллов для текущего Map Size.',
    'Clear texel-density colors from the viewport.': 'Убрать подсветку текселя в окне просмотра.',
    'Remove pins from the selection.': 'Убрать пины с выбранных элементов.',
}

_PATTERNS = tuple((re.compile(source), target) for source, target in (
    (r'Lesson: (.+)', r'Урок: \1'),
    (r'Find folds within shells and overlapping shells with less than (\d+%) agreement of their combined UV area\.\nMatching stacks and touching borders are ignored\. Click again to stop\.',
     r'Найти складки внутри шеллов и наложения с совпадением площади менее \1.\nСовпадающие стаки и соприкасающиеся границы пропускаются. Нажми ещё раз, чтобы остановить проверку.'),
    (r'Relax selected UVs only along ([UV]) \((?:horizontal|vertical)\)\. The other coordinate stays fixed\. Right after Shift \+ wheel pins, the entire shell changes; otherwise only selected UVs do\.',
     r'Уменьшить искажения вдоль оси \1. Другая координата сохраняется. Сразу после пинов Shift + колесо обрабатывается весь шелл. В остальных случаях меняются выбранные UV.'),
    (r'Flip each selected shell along ([UV]) around its center\.', r'Отразить каждый выбранный шелл по оси \1 относительно его центра.'),
    (r'Flip selected UV shells (?:horizontally|vertically) along ([UV])\.', r'Отразить выбранные UV-шеллы по оси \1.'),
    (r'Assigned originals: (\d+) UV shells', r'Назначено оригиналов (UV-шеллов): \1'),
    (r'Target: (.+) px/unit\. Map Size: (\d+)\.', r'Цель: \1 пикс./ед. Размер карты: \2.'),
    (r'Current density: (.+) px/unit \(range (.+)\); (\d+) shells\.', r'Текущий тексель: \1 пикс./ед. (диапазон \2). Шеллов: \3.'),
    (r'Current density: (.+) px/unit; (\d+) shells\.', r'Текущий тексель: \1 пикс./ед. Шеллов: \2.'),
    (r'Intensity: (.+)×\. Drag either marker; the other mirrors it\. Toward the ends is stronger\. Arrow keys fine-tune\.', r'Интенсивность: \1×. Маркеры движутся зеркально. Ближе к краям цвет сильнее. Стрелки позволяют точно настроить значение.'),
    (r'Contrast: (.+)×\. Drag either marker; the other mirrors it\. Farther from the center pushes densities away from green\. Arrow keys fine-tune\. Blue: (.+), green: (.+), red: (.+) px/unit at the start of analysis\. Only colors change; density values and UVs are preserved\.', r'Контраст: \1×. Маркеры движутся зеркально. Чем дальше от центра, тем сильнее значения уходят от зелёного. Синий: \2, зелёный: \3, красный: \4 пикс./ед. в начале анализа. Тексель и UV сохраняются.'),
    (r'Contrast: (.+)×\. Drag either marker; the other mirrors it\. Farther from the center pushes densities away from green\. Arrow keys fine-tune\. Blue: lowest density, green: middle, red: highest\. Only colors change; density values and UVs are preserved\.', r'Контраст: \1×. Маркеры движутся зеркально. Чем дальше от центра, тем сильнее значения уходят от зелёного. Синий — минимум, зелёный — середина, красный — максимум. Тексель и UV сохраняются.'),
    (r'(\d+) of (\d+) assigned maps visible', r'Видимые карты: \1 из \2'),
    (r'File channel: (.+)', r'Канал файла: \1'),
    (r'Composite network: (.+)', r'Составная сеть: \1'),
    (r'Disconnect (.+) from this slot\. One Undo restores the map\.', r'Отсоединить \1 от этого слота. Одно Undo восстанавливает карту.'),
    (r'Show (.+) on the material', r'Показать \1 на материале'),
    (r'Hide (.+) on the material', r'Скрыть \1 на материале'),
    (r'Show (.+) in all texture sets', r'Показать \1 во всех текстурных сетах'),
    (r'Hide (.+) in all texture sets', r'Скрыть \1 во всех текстурных сетах'),
    (r'Remove (.+) from the preserved UV sets', r'Убрать \1 из сохраняемых UV-наборов'),
    (r'Target UV set for cleanup\. (.+)', r'Целевой UV-набор для очистки. \1'),
    (r'Protected UV set\. Its UVs stay unchanged\. (.+)', r'Защищённый UV-набор. Его UV сохраняются. \1'),
    (r"Remove the shortcut for action '(.+)»", r'Удалить сочетание клавиш для действия «\1»'),
    (r'Version (.+) is available\.', r'Доступна версия \1.'),
    (r'You have the latest version: (.+)', r'Установлена последняя версия: \1'),
    (r'Selected (\d+) small/thin shells?', r'Выделено мелких/тонких шеллов: \1'),
    (r'limit (.+) px at (\d+) px\.', 'порог \\1\u00a0px при \\2\u00a0px.'),
    (r'No small or thin shells below (.+) px at (\d+) px\.', 'Нет мелких или тонких шеллов меньше \\1\u00a0px при \\2\u00a0px.'),
    (r'Scaled (\d+) shells? up to (.+) px at (\d+) px\.', 'Увеличено шеллов: \\1, до \\2\u00a0px при \\3\u00a0px.'),
    (r'(\d+) zero-area shells? skipped\.', r'Пропущено шеллов с нулевой площадью: \1.'),
    (r'Selected (\d+) zero-area shells?\.', r'Выделено шеллов с нулевой площадью: \1.'),
    (r'Overlapping shells selected: (\d+)', r'Выделено наложенных шеллов: \1'),
    (r'Restored (\d+) folded edges?', r'Восстановлено сложенных рёбер: \1'),
    (r'(\d+) border edges selected\.', r'Выделено граничных рёбер: \1.'),
    (r'Reading triangles: (\d+) / (\d+)', r'Чтение треугольников: \1 / \2'),
    (r'Preparing shells: (\d+) / (\d+)', r'Подготовка шеллов: \1 / \2'),
    (r'Checking folded shells: (\d+) / (\d+)', r'Проверка сложенных шеллов: \1 / \2'),
    (r'Checking overlap quality: (\d+) / (\d+)', r'Проверка качества наложений: \1 / \2'),
    (r'Selecting results: (\d+) / (\d+)', r'Выделение результатов: \1 / \2'),
    (r'Checked: (\d+)', r'Проверено: \1'),
    (r'Folds: (\d+)', r'Складки: \1'),
    (r'Conflicting pairs: (\d+)', r'Конфликтные пары: \1'),
    (r'Skipped: (\d+)', r'Пропущено: \1'),
    (r'All loops: (\d+)', r'Все лупы: \1'),
    (r'Loop (\d+) / (\d+)', r'Луп \1 / \2'),
    (r'Pair (\d+) / (\d+)', r'Пара \1 / \2'),
    (r'Matching (\d+) selected shells…', r'Сопоставление выделенных шеллов: \1…'),
    (r'Matching shells: (\d+) / (\d+)', r'Сопоставление шеллов: \1 / \2'),
    (r'Matched (\d+) shells? in (\d+) groups?\.', r'Сопоставлено шеллов: \1, групп: \2.'),
    (r'Matched (\d+) shells? in (\d+) groups?\. Unmatched: (\d+)\.', r'Сопоставлено шеллов: \1, групп: \2. Без пары: \3.'),
    (r'Stacked (\d+) shells? in (\d+) groups?\.', r'Собрано в стаки шеллов: \1, групп: \2.'),
    (r'Stacked (\d+) shells? in (\d+) groups?\. Unmatched: (\d+)\.', r'Собрано в стаки шеллов: \1, групп: \2. Без пары: \3.'),
    (r'Stacked by points: (\d+)\.', r'Собрано по точкам: \1.'),
    (r'Stacked by points: (\d+)\. Unmatched: (\d+)\.', r'Собрано по точкам: \1. Без пары: \2.'),
    (r'Stacked (\d+) shells? in (\d+) groups?\. Stacked by points: (\d+)\.', r'Собрано в стаки шеллов: \1, групп: \2. Собрано по точкам: \3.'),
    (r'Stacked (\d+) shells? in (\d+) groups?\. Stacked by points: (\d+)\. Unmatched: (\d+)\.', r'Собрано в стаки шеллов: \1, групп: \2. Собрано по точкам: \3. Без пары: \4.'),
    (r'Checking UV sets: (\d+) / (\d+)', r'Проверка UV-наборов: \1 / \2'),
    (r'Checked (\d+) meshes\. No eligible UV sets to clean\.', r'Проверено мешей: \1. Подходящих для очистки UV-наборов нет.'),
    (r'Checked (\d+) meshes\. Cleaning (\d+) meshes\.\.\.', r'Проверено мешей: \1. Очистка мешей: \2...'),
    (r'Cleaned (\d+) meshes', r'Очищено мешей: \1'),
    (r'Created (.+): (\d+)', r'Создано в \1: \2'),
    (r'Merged shells: (\d+)', r'Объединено шеллов: \1'),
    (r'Removed sets: (\d+)\. Undo is available\.', r'Удалено наборов: \1. Доступен Undo.'),
    (r'Removed sets: (\d+)\. Undo is available\. Unmapped faces: (\d+)\.', r'Удалено наборов: \1. Доступен Undo. Полигонов без UV: \2.'),
    (r'Meshes analysed: ([\d,]+)', r'Проанализировано мешей: \1'),
    (r'UV shells analysed: ([\d,]+)', r'Проанализировано UV-шеллов: \1'),
    (r'Overlap stacks: ([\d,]+)', r'Стаков наложений: \1'),
    (r'Original shells kept: ([\d,]+) \(blue: ([\d,]+)\)', r'Оставлено оригиналов: \1 (синих: \2)'),
    (r'Shells to move: ([\d,]+)', r'Шеллов к перемещению: \1'),
    (r'User originals kept: ([\d,]+)', r'Оставлено оригиналов пользователя: \1'),
    (r'Automatic originals: ([\d,]+)', r'Автоматических оригиналов: \1'),
    (r'Ignored outside source tile: ([\d,]+)', r'Пропущено вне исходного тайла: \1'),
    (r'Stacks left unchanged \(not present on anchor\): ([\d,]+)', r'Стаков без изменений (нет на якоре): \1'),
    (r'Flipped ([\d,]+) selected shells? along ([UV])\.', r'Отражено выделенных шеллов: \1, по оси \2.'),
    (r'Moved ([\d,]+) selected shells? by (U\xa0.+, V\xa0.+)\.', r'Перемещено выделенных шеллов: \1, на \2.'),
    (r'Selected ([\d,]+) shells? in tile \((.+), (.+)\)\.', r'Выделено шеллов в тайле (\2, \3): \1.'),
))

for direction, translation in (('up', 'вверх'), ('down', 'вниз'), ('left', 'влево'), ('right', 'вправо')):
    TOOLTIPS[f'Move all selected UV shells {direction} by Step.'] = f'Сдвинуть выбранные UV-шеллы {translation} на значение Step.'
for direction, translation in (('Counterclockwise', 'против часовой стрелки'), ('Clockwise', 'по часовой стрелке')):
    TOOLTIPS[f'{direction} by the specified angle around the combined UV-vertex center of the selected shells.'] = (
        f'Повернуть {translation} на заданный угол вокруг центра всех UV-вершин выбранных шеллов.')

# Two-line texts whose first line is a sentence, not a tool name kept in English.
for _first, _second in (
        ('Left-click to select UV shells in this density range.', 'Right-click: show or hide up to four subranges.'),
        ('Left-click to select UV shells in this density range.', 'All shells in this range have the same density.'),
        ('Empty position', 'Drag to move. Drop onto the trash to remove.'),
        ('Match texture files to materials by name, then review assignments and replacements.',
         'Drop files here or anywhere on the Materials panel.')):
    TOOLTIPS[_first + '\n' + _second] = TOOLTIPS[_first] + '\n' + TOOLTIPS[_second]


# Status and error messages. {} marks a value; values with spaces (nested messages) are translated too.
_MESSAGES = {
    'Tutorials: lesson icons next to functions': 'Обучение: иконки уроков у функций',
    # Packing card and the packing progress window
    'Stopped before a complete layout. UVs unchanged.': 'Остановлено до полной раскладки. UV не изменены.',
    'Packed {n} shells in {n} s': 'Упаковано шеллов: {} за {} с',
    'Kept best for {n} shells in {n} s': 'Сохранена лучшая раскладка, шеллов: {} за {} с',
    'free ≈ {n}%': 'свободно ≈ {}%',
    '{n} iterations': 'итераций: {}',
    '{n} attempts': 'попыток: {}',
    '{n} layouts': 'раскладок: {}',
    '{n} improvements': 'улучшений: {}',
    '{n} stacks kept': 'сохранено стаков: {}',
    '{n} Shell Groups fixed': 'закреплено Shell Groups: {}',
    '{n} small groups redistributed': 'перераспределено малых групп: {}',
    '{n} shells moved closer to their groups': 'придвинуто шеллов к своим группам: {}',
    'grid {n}': 'сетка {}',
    'Texel Groups did not fit. All shells reduced evenly to {n}%.': 'Группы не поместились. Все шеллы равномерно уменьшены до {}%.',
    'Texel Groups kept': 'Тексель групп сохранён',
    'layout bounds {n}%': 'габарит раскладки {}%',
    'Texel Groups, set → packed:': 'Тексель групп, задан → получен:',
    '{}: {n} → {n} px/unit': '{}: {} → {} пикс./ед.',
    'Packed without their groups because the mesh was edited: {}. Add these shells to the groups again.':
        'Упакованы без групп, потому что меш изменился: {}. Добавь эти шеллы в группы заново.',
    'Resumed': 'продолжено',
    'Preparing…': 'Подготовка…',
    'Reading UV shells…': 'Чтение UV-шеллов…',
    'Reading UV shells...': 'Чтение UV-шеллов…',
    'Reading selected UVs...': 'Чтение выделенных UV…',
    'Measuring UV shells...': 'Измерение UV-шеллов…',
    'Reading shell visibility...': 'Чтение видимости шеллов…',
    'Reading material assignments...': 'Чтение назначений материалов…',
    'Reading shell outlines...': 'Чтение контуров шеллов…',
    'Saving UV state...': 'Сохранение состояния UV…',
    'Preparing packing groups...': 'Подготовка групп упаковки…',
    'Reading UV stacks...': 'Чтение UV-стаков…',
    'Partitioning UV stack checks...': 'Разбиение проверок UV-стаков…',
    'Checking UV stacks...': 'Проверка UV-стаков…',
    'Preparing to apply layout…': 'Подготовка к применению раскладки…',
    'Refreshing Texture Transfer…': 'Обновление Texture Transfer…',
    'Saving texture-transfer source...': 'Сохранение источника для переноса текстур…',
    'Finalizing packed UVs…': 'Завершение упаковки UV…',
    'Applying best layout...': 'Применение лучшей раскладки…',
    'Distributing small shells…': 'Распределение мелких шеллов…',
    'Finishing distribution…': 'Завершение распределения…',
    'Stopping search…': 'Остановка поиска…',
    'Free space: —': 'Свободно: —',
    'Free space: ≈ {n}%': 'Свободно: ≈ {}%',
    'Free space: calculating…': 'Свободно: вычисляется…',
    'Iterations': 'Итерации',
    'Iterations: {n}': 'Итерации: {}',
    'Layouts: {n}': 'Раскладки: {}',
    'Improvements: {n}': 'Улучшения: {}',
    'Texel: {n}%': 'Тексель: {}%',
    'Layout bounds: {n}%': 'Габарит: {}%',
    'With Keep Texel Groups, Texel is the reached share of the set density. When it is reached, the search continues for a more compact layout: Layout bounds is its share of the UV area.':
        'С Keep Texel Groups «Тексель» — достигнутая доля заданного текселя. Когда он достигнут, поиск продолжается, чтобы сделать раскладку компактнее: «Габарит» — её доля в UV-области.',
    'Elapsed: {n} s': 'Прошло: {} с',
    'No complete layout yet. Stopping now leaves UVs unchanged.':
        'Полной раскладки пока нет. Если остановить сейчас, UV не изменятся.',
    'Source meshes {n} / {n}': 'Исходные меши: {} / {}',
    'Applying {n} / {n} shells': 'Применено шеллов: {} / {}',

    # Materials
    'Open this section to read assigned materials.': 'Открой раздел, чтобы прочитать назначенные материалы.',
    'No materials with UVs found.': 'Материалы с UV не найдены.',
    'No matching materials.': 'Подходящих материалов нет.',
    '{n} material': 'Материалов: {}',
    '{n} materials': 'Материалов: {}',
    'Selected: {n} UVs': 'Выделено UV: {}',
    '{n} object': 'объектов: {}',
    '{n} objects': 'объектов: {}',
    '<b style="color:#d6d6d6">No material selected</b>': '<b style="color:#d6d6d6">Материал не выбран</b>',
    'Pick a material above to see its maps.': 'Выбери материал выше, чтобы увидеть его карты.',
    '<b style="color:#d6d6d6">No connected maps</b>': '<b style="color:#d6d6d6">Нет подключённых карт</b>',
    'Drop textures anywhere on this panel or choose files; each file is matched to a material by name.':
        'Перетащи текстуры на эту панель или выбери файлы: каждый файл сопоставляется с материалом по имени.',
    'No texture slots': 'Нет слотов текстур',
    '<b style="color:#d5d5d5">Writes new files.</b> The originals stay untouched; you pick the destination when you save.':
        '<b style="color:#d5d5d5">Создаёт новые файлы.</b> Оригиналы не меняются; папку выбираешь при сохранении.',
    'No files': 'Нет файлов',
    '{n} files': 'Файлов: {}',
    'Converting {n} textures…': 'Конвертация текстур: {}…',
    'Converted {n} texture.': 'Сконвертировано текстур: {}.',
    'Converted {n} textures.': 'Сконвертировано текстур: {}.',
    'Converted {n} texture. {n} failed. {}': 'Сконвертировано текстур: {}. С ошибкой: {}. {}',
    'Converted {n} textures. {n} failed. {}': 'Сконвертировано текстур: {}. С ошибкой: {}. {}',
    'Choose TIFF, TGA or PNG files, or drop them on this panel.': 'Выбери файлы TIFF, TGA или PNG или перетащи их на эту панель.',
    'Choose the output folder and convert the selected files. Files with the same name there are replaced.':
        'Выбрать папку и конвертировать выбранные файлы. Файлы с теми же именами в ней будут заменены.',
    'The output would replace its source file. Choose another folder.': 'Результат заменил бы исходный файл. Выбери другую папку.',
    '{} already belongs to another texture. Convert this file to another folder.':
        'Имя {} уже занято другой текстурой. Конвертируй этот файл в другую папку.',
    'Assigned {n} maps. Undo restores all assignments.': 'Назначено карт: {}. Undo вернёт все назначения.',
    '{n} map to review': 'Карт на проверку: {}',
    '{n} maps to review': 'Карт на проверку: {}',

    # Groups
    'No groups yet': 'Групп пока нет',
    'empty': 'пусто',

    'Current density is unavailable: {}': 'Текущий тексель недоступен: {}',
    'Update unavailable: {}': 'Обновление недоступно: {}',
    'Installation error: {}': 'Ошибка установки: {}',
    'Update installed. Restart Maya to finish: {}': 'Обновление установлено. Перезапусти Maya, чтобы завершить: {}',

    # Overlap results
    'Folded shell': 'Шелл со складкой',
    'Overlap with a folded shell': 'Наложение на шелл со складкой',
    'Stack mismatch': 'Несовпадение стака',
    '{n}% match': 'совпадение {}%',
    '<{n}% match': 'совпадение <{}%',
    'Folded stack': 'Стак со складками',
    '{n} shells': 'шеллов: {}',
    'Overlap group': 'Группа наложений',
    '{n} pairs': 'пар: {}',
    'Selected {n} findings.': 'Выделено находок: {}.',

    # Texture Transfer
    'PNG/PSD: source bit depth': 'PNG/PSD: битность источника',
    'Gap padding': 'паддинг в зазорах',
    '4× sampling.': 'сэмплинг 4×.',
    'Pack UVs in this mode to save the original UVs, then transfer textures.':
        'Упакуй UV в этом режиме, чтобы сохранить исходные UV, затем перенеси текстуры.',
    'Changing the normal map format creates a compatible material copy.':
        'При смене формата карты нормалей создаётся совместимая копия материала.',
    'Pick Source with the original textures, then Target with the new UVs.':
        'Выбери Source с исходными текстурами, затем Target с новыми UV.',
    'Matching geometry and face order required. Packing is not needed.':
        'Нужны совпадающие геометрия и порядок граней. Упаковка не требуется.',
    'Preparing materials…': 'Подготовка материалов…',
    'Connecting new textures…': 'Подключение новых текстур…',
    'Completed with warnings. Materials connected: {n}.': 'Завершено с предупреждениями. Подключено материалов: {}.',
    'Successful textures have been kept.': 'Успешно перенесённые текстуры сохранены.',
    'Transfer failed.': 'Перенос не удался.',
    'Cancelling transfer…': 'Отмена переноса…',
    'Elapsed {n} s': 'Прошло: {} с',
    'Transfer complete: {n} materials, {n} texture files.': 'Перенос завершён. Материалов: {}, файлов текстур: {}.',
    'Transfer completed with warnings: {n} materials, {n} texture files.':
        'Перенос завершён с предупреждениями. Материалов: {}, файлов текстур: {}.',
    'Transferred {n} materials to Target.': 'Перенесено материалов в Target: {}.',
    'Transferred {n} materials to Target. Check warnings.': 'Перенесено материалов в Target: {}. Проверь предупреждения.',
    'Ready': 'Готово',
    'UV Unchanged': 'UV не изменены',
    'Incomplete Source': 'Неполный источник',
    'Transferred': 'Перенесено',
    'Ready with Warnings': 'Готово с предупреждениями',
    'No File Textures': 'Нет текстур File',
    'Material Changed': 'Материал изменён',
    'Material Error': 'Ошибка материала',
    'Transfer Disabled': 'Перенос отключён',
    'Click to cancel transfer.': 'Нажми, чтобы отменить перенос.',
    'Transfer cancelled. Click to enable.': 'Перенос отменён. Нажми, чтобы включить.',
    '{n} source maps. Click to enable or exclude.': 'Исходных карт: {}. Нажми, чтобы включить или исключить.',
    'Finding selected material assignments…': 'Поиск назначений выбранных материалов…',
    'Reading saved and current UVs: {}': 'Чтение сохранённых и текущих UV: {}',
    'Checking selected materials…': 'Проверка выбранных материалов…',
    'Reading source materials...': 'Чтение исходных материалов…',
    'Checking source material: {}': 'Проверка исходного материала: {}',
    'Reading Source and Target UVs...': 'Чтение UV Source и Target…',
    'Starting GPU texture transfer…': 'Запуск переноса текстур на GPU…',
    'GPU unavailable; transferring on CPU: {}': 'GPU недоступен; перенос на CPU: {}',
    'Reading {}': 'Чтение {}',
    'Writing PNG: {}': 'Запись PNG: {}',
    'Writing PSD: {}': 'Запись PSD: {}',
    'Input normals: {}': 'Входные нормали: {}',
    '+Y (fallback)': '+Y (не определено, запасной)',
    '−Y (fallback)': '−Y (не определено, запасной)',
    'PSD transfer requires the Composite layer set: {}': 'Для переноса PSD выбери в узле набор слоёв Composite: {}',
    'Maya 2026 reads 16-bit PSD files incorrectly. Choose PNG output for this map: {}': 'Maya 2026 неверно читает 16-битные PSD. Выбери для этой карты PNG: {}',
    'Missing PSD composite. Save with Maximize Compatibility enabled.': 'В PSD нет сведённого изображения. Сохрани файл с включённым Maximize Compatibility.',
    'Expected an 8/16-bit RGB or grayscale PSD with a merged image': 'Нужен PSD 8 или 16 бит, RGB или Grayscale, со сведённым изображением',
    'Map skipped: {}': 'Карта пропущена: {}',
    'GPU: padding {n}/{n}': 'GPU: паддинг {}/{}',

    # Texture import review
    'AO routing:': 'Подключение AO:',
    '— choose set —': '— выбери сет —',
    'Choose a set': 'Выбери сет',
    'Ambiguous name': 'Неоднозначное имя',
    'Choose a map type': 'Выбери тип карты',
    'Duplicate: keep one': 'Дубликат: оставь один',
    'Duplicate': 'Дубликат',
    'Replace': 'Заменить',
    'Assign': 'Назначить',
    'Skip': 'Пропустить',

    # Errors: core tools
    'Enable Undo in Maya preferences before using ShellShifter.': 'Включи Undo в настройках Maya, чтобы работать с ShellShifter.',
    'Select UVs, polygon edges, faces or a mesh.': 'Выдели UV, рёбра, грани или меш.',
    'The selection has no UVs in the current UV set.': 'В выделении нет UV в текущем UV-наборе.',
    "Axis must be 'H' or 'V'.": 'Ось должна быть H или V.',
    'Auto H/V needs non-branching UV contours.': 'Для Auto H/V нужны UV-контуры без ветвлений.',
    'No UV contour edges found for Auto H/V.': 'Не найдены рёбра UV-контура для Auto H/V.',
    'Auto H/V angle must be between 0 and 45 degrees.': 'Угол Auto H/V должен быть от 0 до 45 градусов.',
    'Mark H/V requires only polygon edges or UVs.': 'Для Mark H/V выдели только рёбра или только UV.',
    'Use either edge selection or UV selection, not both.': 'Выдели либо рёбра, либо UV, но не то и другое.',
    'Straighten Shell requires a rectangular quad grid (no triangles or n-gons).':
        'Для Straighten Shell нужна прямоугольная сетка из квадов (без треугольников и n-гонов).',
    'Non-manifold UV grid.': 'UV-сетка не является многообразием (non-manifold).',
    'Shell is not a single, non-overlapping quad grid.': 'Шелл не является единой сеткой квадов без наложений.',
    'Shell has holes or missing grid cells. A complete rectangle is required.':
        'В шелле есть дыры или пропущенные ячейки. Нужен цельный прямоугольник.',
    'No selected quad grid or suitable UV ribbon found.': 'Не найдено выделенной сетки квадов или подходящей UV-ленты.',
    'Select a polygon mesh or its edges.': 'Выдели полигональный меш или его рёбра.',
    'Texture resolution must be an integer between 256 and 8192.': 'Разрешение текстуры должно быть целым числом от 256 до 8192.',
    'Shell spacing must be between 0 and one quarter of the texture size.':
        'Отступ между шеллами должен быть от 0 до четверти размера текстуры.',
    'Select polygon edges to cut.': 'Выдели рёбра для разреза.',
    'Select polygon edges to sew.': 'Выдели рёбра для сшивания.',
    'Nothing to sew: the selected edges have no UV seam.': 'Нечего сшивать: на выделенных рёбрах нет UV-шва.',
    'Nothing to cut: the selected edges are already UV seams or mesh borders.':
        'Нечего резать: выделенные рёбра уже являются UV-швами или границами меша.',
    'The clicked UV segment is no longer available.': 'UV-сегмент, по которому был клик, больше недоступен.',
    'Relax axis must be H or V.': 'Ось Relax должна быть H или V.',
    'Select meshes or their components to mark as finished.': 'Выдели меши или их компоненты, чтобы отметить их готовыми.',
    'Stop the packing search before reloading ShellShifter.': 'Останови поиск упаковки перед перезагрузкой ShellShifter.',
    'Stop texture transfer before reloading ShellShifter.': 'Останови перенос текстур перед перезагрузкой ShellShifter.',
    'Degenerate UV edge. Repair the UV topology first.': 'Вырожденное UV-ребро. Сначала исправь UV-топологию.',
    'Select open, non-branching edge chains. Closed loops cannot form a line.':
        'Выдели открытые цепочки рёбер без ветвлений. Замкнутая петля не выпрямляется в линию.',
    'Constraints would collapse a chain. Change its direction or remove conflicting marks.':
        'Ограничения схлопнут цепочку. Измени её направление или убери конфликтующие метки.',
    'A native pin conflicts with an H/V guide. Remove that native pin.':
        'Пин Maya конфликтует с направляющей H/V. Убери этот пин.',
    'Disconnected UV grid.': 'UV-сетка разорвана.',
    'Non-manifold edges must be repaired before automatic unwrap.':
        'Перед автоматической развёрткой исправь non-manifold рёбра.',
    'Non-manifold vertices must be repaired before automatic unwrap.':
        'Перед автоматической развёрткой исправь non-manifold вершины.',
    'Closed mesh has no hard-edge seams. Select edges to cut.': 'У замкнутого меша нет швов по жёстким рёбрам. Выдели рёбра для разреза.',
    'Choose H or V when adding several UV segments.': 'Выбери H или V, когда добавляешь несколько UV-сегментов.',
    'Choose H and/or V.': 'Выбери H и/или V.',
    'Marked UV chain has zero length.': 'Отмеченная UV-цепочка имеет нулевую длину.',
    'Shell has poles or a closed cycle. Cut it into a rectangular quad strip first.':
        'В шелле есть полюса или замкнутый цикл. Сначала разрежь его в прямоугольную полосу квадов.',
    'Shell contains a zero-width UV row.': 'В шелле есть ряд UV нулевой ширины.',
    'Unpin the whole shell before Straighten Shell; it changes all UV coordinates.':
        'Сними пины со всего шелла перед Straighten Shell: он меняет все UV-координаты.',
    'The selected shells contain invalid UV coordinates.': 'В выделенных шеллах есть недопустимые UV-координаты.',
    'Select at least two UVs per shell.': 'Выдели хотя бы две UV в каждом шелле.',
    'Camera projection did not create UVs on {}.': 'Проекция с камеры не создала UV на {}.',
    'The ShellShifter display settings name is already in use.': 'Имя настроек отображения ShellShifter уже занято.',
    'This ShellShifter function is no longer available.': 'Эта функция ShellShifter больше недоступна.',

    # Errors: UV Checks
    'UV set changed. Run the check again.': 'UV-набор изменился. Запусти проверку заново.',
    'Mesh no longer exists. Run the check again.': 'Меш больше не существует. Запусти проверку заново.',
    'Topology changed. Run the check again.': 'Топология изменилась. Запусти проверку заново.',
    'Shell has no UVs. Run the check again.': 'У шелла нет UV. Запусти проверку заново.',
    'Shell contains invalid UV coordinates.': 'В шелле есть недопустимые UV-координаты.',
    'UV set changed. Results kept; return to the checked UV set.':
        'UV-набор изменился. Результаты сохранены; вернись к проверенному UV-набору.',
    'Recheck incomplete. Previous results kept.': 'Повторная проверка не завершена. Прежние результаты сохранены.',
    'Minimum shell size must be greater than zero pixels.': 'Минимальный размер шелла должен быть больше нуля пикселей.',
    'Texture size must be greater than zero.': 'Размер текстуры должен быть больше нуля.',
    'Select polygon meshes or a group.': 'Выдели полигональные меши или группу.',
    'Result meshes were deleted. Run the check again.': 'Меши из результатов удалены. Запусти проверку заново.',

    # Errors: Checker
    'Checker preview is disconnected on {}. Remove Checker and apply it again.':
        'Превью чекера отключено на {}. Убери чекер и назначь его снова.',
    'Checker texture is missing: {}': 'Нет текстуры чекера: {}',
    'Unknown checker style: {}': 'Неизвестный стиль чекера: {}',
    'Select polygon meshes or their components.': 'Выдели полигональные меши или их компоненты.',
    'Checker needs UVs: {}': 'Чекеру нужны UV: {}',
    'Checker needs a material on every face: {}': 'Чекеру нужен материал на каждой грани: {}',
    'Checker tiles must be between 1 and 4096.': 'Число плиток чекера должно быть от 1 до 4096.',
    'No ShellShifter checker found on selected meshes. The visible checker may belong to another material or the UV Editor preview.':
        'На выделенных мешах нет чекера ShellShifter. Видимый чекер может принадлежать другому материалу или превью UV Editor.',
    'Empty checker texture.': 'Пустая текстура чекера.',
    'Cannot import checker texture: {}': 'Не удалось импортировать текстуру чекера: {}',
    'Checker: instanced meshes are not supported. Make the mesh unique first.':
        'Чекер: инстансы мешей не поддерживаются. Сначала сделай меш уникальным.',
    'Original material group was deleted: {}': 'Исходная группа материала удалена: {}',
    'Original material group was deleted for {}': 'Исходная группа материала удалена для {}',

    # Errors: shortcuts and pie menus
    'Use Ctrl, Alt or Shift for shortcut modifiers.': 'Модификаторами сочетаний могут быть Ctrl, Alt или Shift.',
    'Choose an available ShellShifter function.': 'Выбери доступную функцию ShellShifter.',
    'Record a single key, mouse button or wheel shortcut.': 'Запиши одну клавишу, кнопку мыши или колесо.',
    'Custom mouse and wheel shortcuts require Ctrl, Alt or Shift.': 'Сочетаниям с мышью и колесом нужен Ctrl, Alt или Shift.',
    '{} conflicts with {}. Record a different shortcut.': '{} конфликтует с {}. Запиши другое сочетание.',
    'Unsupported pie-menu layout.': 'Неподдерживаемая раскладка пай-меню.',
    'Choose two entries in the same list.': 'Выбери два пункта в одном списке.',
    'Drag a function beside another function in the list.': 'Перетащи функцию рядом с другой функцией в списке.',
    'This menu entry is no longer available.': 'Этот пункт меню больше недоступен.',
    'Separators belong in lists, not radial slots.': 'Разделители ставятся в списки, а не в радиальные слоты.',
    'Move nested entries to an empty slot first.': 'Сначала перенеси вложенные пункты в пустой слот.',
    'The pie is full. Drag an entry out of the pie first.': 'Пай-меню заполнено. Сначала вытащи из него пункт.',
    'Select a submenu to add its contents.': 'Выбери подменю, чтобы добавить его содержимое.',
    'A submenu cannot contain itself.': 'Подменю не может содержать само себя.',
    'Invalid pie-menu entry.': 'Недопустимый пункт пай-меню.',
    'Too many pie-menu entries.': 'Слишком много пунктов пай-меню.',
    'Invalid pie-menu entry type.': 'Недопустимый тип пункта пай-меню.',
    'Choose an available function.': 'Выбери доступную функцию.',
    'Picker axis must be H, V or automatic.': 'Ось выбора должна быть H, V или автоматической.',

    # Errors: groups
    'This place is already taken.': 'Это место уже занято.',
    'Select an existing UV group.': 'Выбери существующую UV-группу.',
    'This group comes from a referenced scene. Change it there, or add its shells to a group of this scene.':
        'Эта группа из сцены, подключённой через reference. Измени её там или добавь её шеллы в группу этой сцены.',
    'From a referenced scene: read-only here. Double-click: select the shells.':
        'Из сцены, подключённой через reference: здесь только для чтения. Двойной клик: выделить шеллы.',
    'Select UV shells to add to the group.': 'Выдели UV-шеллы, чтобы добавить их в группу.',
    'Unknown UV group type.': 'Неизвестный тип UV-группы.',
    'Enter a group name.': 'Введи имя группы.',
    'Texel density must be from 0.0001 to 1000000000 px/unit.': 'Тексель должен быть от 0.0001 до 1000000000 пикс./ед.',
    'Unknown Shell Group mode.': 'Неизвестный режим Shell Group.',
    'Unknown group setting.': 'Неизвестная настройка группы.',
    'Texel multiplier must be from 0.01 to 100.': 'Множитель текселя должен быть от 0.01 до 100.',
    'Group strength must be from 0 to 100%.': 'Сила группы должна быть от 0 до 100%.',
    'Invalid group color.': 'Недопустимый цвет группы.',
    'No group shells in the current UV sets. Check topology and UV set.':
        'В текущих UV-наборах нет шеллов группы. Проверь топологию и UV-набор.',
    'No measurable group shells in the current UV sets.': 'В текущих UV-наборах нет измеримых шеллов группы.',
    'Unsupported UV group format: {}': 'Неподдерживаемый формат UV-групп: {}',
    'Cannot read saved UV groups: {}': 'Не удалось прочитать сохранённые UV-группы: {}',
    'A UV shell crosses group boundaries. Reassign the complete shell: {}':
        'UV-шелл пересекает границы групп. Назначь шелл целиком: {}',
    'Select a group in the list.': 'Выбери группу в списке.',

    # Errors: Transfer UVs (match) and Stack
    'Select the reference mesh first, then one or more target meshes.': 'Выдели сначала эталонный меш, затем один или несколько целевых.',
    'Select at least one target mesh with its own UV arrays.': 'Выдели хотя бы один целевой меш с собственными UV.',
    'The mesh surfaces do not match.': 'Поверхности мешей не совпадают.',
    'A mesh no longer exists.': 'Меш больше не существует.',
    'Geometry or UVs changed during matching. Try again.': 'Геометрия или UV изменились во время сопоставления. Попробуй снова.',
    'Selection changed during matching. Select the reference first and try again.':
        'Выделение изменилось во время сопоставления. Выдели сначала эталон и попробуй снова.',
    'The mesh surfaces or UV seams do not match.': 'Поверхности мешей или UV-швы не совпадают.',
    'Select a mesh, not an Outliner group.': 'Выдели меш, а не группу Outliner.',
    'The target mesh is locked.': 'Целевой меш заблокирован.',
    'Destination polygons cross reference UV seams.': 'Полигоны цели пересекают UV-швы эталона.',
    'UV correspondence is ambiguous.': 'Соответствие UV неоднозначно.',
    'The mesh geometry does not match the reference.': 'Геометрия меша не совпадает с эталоном.',
    'The reference mesh must have UVs on every face.': 'У эталонного меша должны быть UV на каждой грани.',
    'Reference: {}': 'Эталон: {}',
    'Choose an Outliner hierarchy for Transfer UVs.': 'Выбери иерархию Outliner для Transfer UVs.',
    'The search hierarchy no longer exists.': 'Иерархия поиска больше не существует.',
    'Selected source shells are outside the search group.': 'Выделенные исходные шеллы находятся вне группы поиска.',
    'Select source shells only, or choose Best in Group.': 'Выдели только исходные шеллы или выбери Best in Group.',
    'Matching did not finish.': 'Сопоставление не завершилось.',
    'Select at least two UV shells with matching surface topology.': 'Выдели хотя бы два UV-шелла с одинаковой топологией поверхности.',
    'Match UVs requires noncollapsed source and target UVs.': 'Для Match UVs исходные и целевые UV не должны быть схлопнуты.',
    'Select at least one source UV shell.': 'Выдели хотя бы один исходный UV-шелл.',
    'The selection changed during stacking. Select the shells and try again.':
        'Выделение изменилось во время стакинга. Выдели шеллы и попробуй снова.',
    'A selected mesh no longer exists.': 'Выделенный меш больше не существует.',
    'Geometry or UVs changed during stacking. Run stacking again.': 'Геометрия или UV изменились во время стакинга. Запусти стакинг заново.',
    'Stacking did not finish.': 'Стакинг не завершился.',

    # Errors: Materials and textures
    'Wait for the current operation to finish.': 'Дождись завершения текущей операции.',
    'Choose RGB, R, G, B or Alpha.': 'Выбери RGB, R, G, B или Alpha.',
    'The material no longer exists.': 'Материал больше не существует.',
    'Material input is locked: {}': 'Вход материала заблокирован: {}',
    'Enter a texture type name: 1 to 40 characters.': 'Введи имя типа текстуры: от 1 до 40 символов.',
    'This texture type already exists.': 'Такой тип текстуры уже есть.',
    'The texture slot no longer exists.': 'Слот текстуры больше не существует.',
    'The texture type no longer exists.': 'Тип текстуры больше не существует.',
    'Invalid background color.': 'Недопустимый цвет фона.',
    'Texture file not found: {}': 'Файл текстуры не найден: {}',
    'Choose an image file.': 'Выбери файл изображения.',
    'Connect a single File texture first.': 'Сначала подключи одну текстуру File.',
    'Preview requires one connected File texture.': 'Для превью нужна одна подключённая текстура File.',
    'Connect a texture to this slot first.': 'Сначала подключи текстуру к этому слоту.',
    'This material input already has a connection.': 'Этот вход материала уже подключён.',
    'Multiple maps target the same input: {}': 'Несколько карт идут в один вход: {}',
    'Input is already connected: {}. Enable texture replacement.': 'Вход уже подключён: {}. Включи замену текстур.',
    'Connections changed after validation. Reopen the import: {}': 'Подключения изменились после проверки. Открой импорт заново: {}',
    'The original material could not be found to end the preview.': 'Не найден исходный материал, чтобы завершить превью.',
    'The material is not assigned to any objects.': 'Материал не назначен ни одному объекту.',
    'No matching UVs remain. Refresh the material list.': 'Подходящих UV не осталось. Обнови список материалов.',
    'No assigned materials with UVs were found. Refresh Materials.': 'Назначенные материалы с UV не найдены. Обнови Materials.',
    'No supported images found. Folders are read without subfolders.':
        'Поддерживаемые изображения не найдены. Папки читаются без подпапок.',
    'File or folder not found: {}': 'Файл или папка не найдены: {}',
    'An import supports up to {n} files.': 'За один импорт можно добавить файлов не больше: {}.',
    'Incomplete TGA pixels.': 'Неполные пиксели TGA.',
    'Could not decode texture.': 'Не удалось декодировать текстуру.',
    'The image decoder returned 8-bit pixels for a 16-bit file.': 'Декодер вернул 8-битные пиксели для 16-битного файла.',
    'Choose TIFF, TGA or PNG files.': 'Выбери файлы TIFF, TGA или PNG.',
    'TGA supports 8 bits per channel. Use TIFF or PNG for 16-bit output.':
        'TGA поддерживает 8 бит на канал. Для 16 бит используй TIFF или PNG.',
    'Output already exists: {}': 'Файл уже существует: {}',
    'The output resolution is out of range.': 'Выходное разрешение вне допустимого диапазона.',
    'Incomplete TGA header.': 'Неполный заголовок TGA.',
    'Invalid TGA dimensions.': 'Недопустимые размеры TGA.',
    'The image decoder could not read the TGA alpha channel.': 'Декодер не смог прочитать альфа-канал TGA.',
    'Could not write {} output.': 'Не удалось записать файл {}.',

    # Errors: Move Overlaps and texel density
    'Select one or more polygon meshes.': 'Выдели один или несколько полигональных мешей.',
    'Select one or more polygon meshes or UV shells.': 'Выдели один или несколько полигональных мешей или UV-шеллов.',
    'The selection has no measurable UV shells.': 'В выделении нет измеримых UV-шеллов.',
    'Select UV shells or UV components first.': 'Сначала выдели UV-шеллы или UV-компоненты.',
    "Flip axis must be 'U' or 'V'.": 'Ось отражения должна быть U или V.',
    'Select one or more UV shells to flip.': 'Выдели UV-шеллы для отражения.',
    'Rotation angle must be between 0 and 360 degrees.': 'Угол поворота должен быть от 0 до 360 градусов.',
    'Rotation angle must be finite.': 'Угол поворота должен быть конечным числом.',
    'Select one or more UV shells to rotate.': 'Выдели UV-шеллы для поворота.',
    'Move offset must contain finite U and V values.': 'Сдвиг должен содержать конечные значения U и V.',
    'Select one or more UV shells to move.': 'Выдели UV-шеллы для сдвига.',
    'Rotation exceeds the UV coordinate range.': 'Поворот выходит за пределы диапазона UV-координат.',
    'Move offset must contain U and V values.': 'Сдвиг должен содержать значения U и V.',
    'Move offset exceeds the UV coordinate range.': 'Сдвиг выходит за пределы диапазона UV-координат.',
    'Selected meshes have no measurable UV shells.': 'У выделенных мешей нет измеримых UV-шеллов.',
    'The meshes from the texel-density analysis no longer exist.': 'Меши из анализа текселя больше не существуют.',
    'Select one or more measurable UV shells.': 'Выдели один или несколько измеримых UV-шеллов.',
    'Texel density must be greater than zero.': 'Тексель должен быть больше нуля.',
    'Select one or more UV shells.': 'Выдели один или несколько UV-шеллов.',

    # Errors: native UV Editor drawing and picking
    'Native UV annotations require the Maya GUI.': 'Цветам в UV Editor нужен интерфейс Maya.',
    'Enable native colors and select a marked mesh first.': 'Сначала включи цвета и выдели меш с метками.',
    'Disable the old UV annotation helper before upgrading.': 'Перед обновлением отключи старый помощник UV-разметки.',
    'Ambiguous corner/overlap: click the middle of the segment or select one mesh.':
        'Неоднозначный угол или наложение: кликни по середине сегмента или выдели один меш.',
    'The saved start or end edge is no longer available.': 'Сохранённое начальное или конечное ребро больше недоступно.',
    'No continuous UV path connects these edges on the same shell.': 'Эти рёбра не соединены непрерывным UV-путём в одном шелле.',
    'The saved path is outside the enabled H/V axes.': 'Сохранённый путь вне включённых осей H/V.',
    'Choose Automatic, H or V for segment picking.': 'Выбери Automatic, H или V для выбора сегментов.',
    'No selected UVs': 'Нет выделенных UV',
    'Shift range needs two edges on the same mesh and UV set.': 'Для диапазона с Shift нужны два ребра на одном меше и UV-наборе.',
    'UV Editor is updating after Undo/Redo. Try the click again.': 'UV Editor обновляется после Undo/Redo. Кликни ещё раз.',
    'UV Editor projection is not ready.': 'Проекция UV Editor ещё не готова.',
    'UV tile selection is already active.': 'Выбор UV-тайла уже активен.',
    'Open the UV Editor to select a tile.': 'Открой UV Editor, чтобы выбрать тайл.',
    'The UV Editor is not ready. Try selecting the tile again.': 'UV Editor ещё не готов. Попробуй выбрать тайл снова.',
    'Could not find the UV Editor coordinate view.': 'Не найдена область координат UV Editor.',

    # Errors: packing
    'Invalid shell bounds or packing spacing.': 'Недопустимые границы шеллов или отступ упаковки.',
    'Cannot fit shells with the requested pixel spacing. Reduce spacing or increase texture size.':
        'Шеллы не помещаются с заданным отступом в пикселях. Уменьши отступ или увеличь размер текстуры.',
    'Base texel density must be positive.': 'Базовый тексель должен быть положительным.',
    'Use a finite UV target origin.': 'Начало целевой UV-области должно быть конечным.',
    'Iteration limit must be a non-negative integer.': 'Лимит итераций должен быть неотрицательным целым числом.',
    'Use a texture size from 2 to 8192 and smaller non-negative spacing and margin.':
        'Размер текстуры должен быть от 2 до 8192, а отступы и поля — неотрицательными и меньше него.',
    'Unknown packing method.': 'Неизвестный метод упаковки.',
    'GPU packing requires the contour method.': 'Упаковке на GPU нужен контурный метод.',
    'Use a non-negative search time (0 is unlimited) and a supported contour precision.':
        'Время поиска должно быть неотрицательным (0 — без ограничения), а точность контуров — поддерживаемой.',
    'Unlimited search requires contour packing.': 'Поиску без ограничения нужна контурная упаковка.',
    'Select only one instance of each mesh; instances share the same UV coordinates.':
        'Выдели только один инстанс каждого меша: у инстансов общие UV-координаты.',
    'Select visible UV shells with a valid polygon surface.': 'Выдели видимые UV-шеллы с корректной полигональной поверхностью.',
    'Tail size must be between 0 and 32.': 'Размер хвоста должен быть от 0 до 32.',
    'No complete layout found. Increase search time or iteration limit, or reduce spacing.':
        'Полная раскладка не найдена. Увеличь время поиска или лимит итераций либо уменьши отступ.',
    'Packing requires UVs on every polygon: {}': 'Для упаковки нужны UV на каждом полигоне: {}',
    'UV group settings changed during packing. Run packing again.': 'Настройки UV-групп изменились во время упаковки. Запусти упаковку заново.',
    'UV Editor visibility changed during packing. Run packing again.': 'Видимость в UV Editor изменилась во время упаковки. Запусти упаковку заново.',
    'Fixed shell visibility changed during packing. Run packing again.':
        'Видимость закреплённых шеллов изменилась во время упаковки. Запусти упаковку заново.',
    'The mesh or UVs changed during packing. Run packing again.': 'Меш или UV изменились во время упаковки. Запусти упаковку заново.',
    'Cannot pack a collapsed or zero-area shell on {}': 'Нельзя упаковать схлопнутый шелл или шелл с нулевой площадью на {}',
    'Unselected shells have invalid UV coordinates.': 'У невыделенных шеллов недопустимые UV-координаты.',
    'Unselected shells have invalid UV coordinates: {}': 'У невыделенных шеллов недопустимые UV-координаты: {}',
    'A selected UV shell crosses hidden faces. Show the whole shell before packing.':
        'Выделенный UV-шелл заходит на скрытые грани. Покажи весь шелл перед упаковкой.',
    'A selected UV shell spans materials. Separate its UVs at the material boundary or select all its materials.':
        'Выделенный UV-шелл охватывает несколько материалов. Раздели его UV по границе материала или выдели все его материалы.',
    'Sequence steps must be 1, 2, 4 or 8.': 'Шаг последовательности должен быть 1, 2, 4 или 8.',
    'Interval order must be 0 or 1.': 'Порядок интервала должен быть 0 или 1.',
    'Mesh visibility changed during packing. Run packing again.': 'Видимость мешей изменилась во время упаковки. Запусти упаковку заново.',
    'Material assignments changed during packing. Run packing again.': 'Назначения материалов изменились во время упаковки. Запусти упаковку заново.',
    'The resumed contour layout could not be certified. UVs were not changed; run Pack again.':
        'Продолженную контурную раскладку не удалось подтвердить. UV не изменены; запусти Pack снова.',
    'Use two UV area dimensions greater than zero and at most one.': 'Оба размера UV-области должны быть больше нуля и не больше единицы.',
    'A packed mesh no longer exists.': 'Упакованный меш больше не существует.',
    'Unlock {} before stacking.': 'Разблокируй {} перед стакингом.',
    'Invalid UV area coordinates.': 'Недопустимые координаты UV-области.',
    'The packing library is damaged.': 'Библиотека упаковки повреждена.',
    'Invalid UV overlap coordinates.': 'Недопустимые координаты UV-наложений.',
    'A fixed Shell Group or UV stack has incompatible Texel Group targets. Match its relative densities first, or use R and separate the overlaps.':
        'В закреплённой Shell Group или UV-стаке несовместимые цели Texel Groups. Сначала выровняй их относительный тексель или используй R и разведи наложения.',
    'A packing search is already running.': 'Поиск упаковки уже идёт.',
    'Interactive packing requires a Maya UI session.': 'Интерактивной упаковке нужен интерфейс Maya.',
    'Packing order must contain every group exactly once.': 'Порядок упаковки должен содержать каждую группу ровно один раз.',

    # Errors: Texture Transfer
    'All selected Target UV triangles have zero area for {}. Repair the Target UVs first.':
        'У всех выбранных UV-треугольников Target нулевая площадь для {}. Сначала исправь UV Target.',
    'All selected Target UV triangles have zero area. Repair the Target UVs first. {}':
        'У всех выбранных UV-треугольников Target нулевая площадь. Сначала исправь UV Target. {}',
    'Resolution must be between 1 and 8192.': 'Разрешение должно быть от 1 до 8192.',
    'Supersampling: 1×, 2× or 4×.': 'Суперсэмплинг: 1×, 2× или 4×.',
    'Output depth must be automatic, 8 or 16 bits.': 'Глубина вывода: авто, 8 или 16 бит.',
    'Output depth must be 8 or 16 bits.': 'Глубина вывода должна быть 8 или 16 бит.',
    'Padding must be between 0 and 4096 px.': 'Паддинг должен быть от 0 до 4096 пикс.',
    'Padding must be between 0 and 4096 pixels.': 'Паддинг должен быть от 0 до 4096 пикселей.',
    'Unknown normal coordinate system.': 'Неизвестная система координат нормалей.',
    'Choose an output folder.': 'Выбери папку для вывода.',
    'Select materials to transfer.': 'Выбери материалы для переноса.',
    'The codec returned 8-bit data for a 16-bit texture: {}': 'Кодек вернул 8-битные данные для 16-битной текстуры: {}',
    'Material assignment changed: {}': 'Назначение материала изменилось: {}',
    'Material assignments changed: {}': 'Назначения материалов изменились: {}',
    'Geometry, normals or triangulation changed after the source was saved: {}':
        'Геометрия, нормали или триангуляция изменились после сохранения источника: {}',
    'Mesh or UVs changed during transfer. New files were not connected: {}':
        'Меш или UV изменились во время переноса. Новые файлы не подключены: {}',
    'Material network changed: {}. {}': 'Сеть материала изменилась: {}. {}',
    'Could not read the 16-bit texture without precision loss: {}': 'Не удалось прочитать 16-битную текстуру без потери точности: {}',
    'Use PNG for 16-bit output.': 'Для 16-битного вывода используй PNG.',
    'Could not write texture: {}': 'Не удалось записать текстуру: {}',
    'Saved material source not found. Pack in Same Mesh mode first.': 'Сохранённый источник материала не найден. Сначала упакуй в режиме Same Mesh.',
    'The saved material source changed.': 'Сохранённый источник материала изменился.',
    'Select one mesh or group, then click Pick.': 'Выдели один меш или группу и нажми Pick.',
    'All meshes in this selection must share a UV-set name.': 'У всех мешей в выделении должно быть одинаковое имя UV-набора.',
    'The selected source or target no longer exists or is instanced. Pick it again.':
        'Выбранный источник или цель больше не существует или стал инстансом. Выбери его снова.',
    'Select a polygon mesh or a group containing polygon meshes.': 'Выдели полигональный меш или группу с полигональными мешами.',
    'Select only one instance of each mesh.': 'Выдели только один инстанс каждого меша.',
    'Source and Target must contain the same number of meshes.': 'В Source и Target должно быть одинаковое число мешей.',
    'Unsupported sampling or bit depth.': 'Неподдерживаемый сэмплинг или битность.',
    'No source materials with File textures are enabled.': 'Не включено ни одного исходного материала с текстурами File.',
    'Mesh matching is ambiguous. Keep matching child names in Source and Target groups, or transfer meshes separately.':
        'Сопоставление мешей неоднозначно. Сохрани одинаковые имена дочерних объектов в группах Source и Target или переноси меши по отдельности.',
    'Choose different Source and Target UV sets, or different meshes.': 'Выбери разные UV-наборы Source и Target или разные меши.',
    'The source material is no longer ready. Pick the endpoints again.': 'Исходный материал больше не готов. Выбери Source и Target заново.',
    'Source or Target changed during transfer. New textures were not connected.':
        'Source или Target изменились во время переноса. Новые текстуры не подключены.',
    'Material assignments changed during transfer: {}': 'Назначения материалов изменились во время переноса: {}',
    'The source material changed during transfer: {}': 'Исходный материал изменился во время переноса: {}',
    'UV set not found: {} / {}': 'UV-набор не найден: {} / {}',
    'Source and Target geometry, face order, normals or triangulation do not match: {}':
        'Геометрия, порядок граней, нормали или триангуляция Source и Target не совпадают: {}',
    'An output texture is missing.': 'Нет одной из выходных текстур.',
    'Pick Source and Target first.': 'Сначала выбери Source и Target.',
    'Only regular textures or UDIMs are supported: {}': 'Поддерживаются только обычные текстуры и UDIM: {}',
    'Nonstandard UV connection on {} before packing; first convert its placement to place2dTexture.':
        'Нестандартное UV-подключение на {} до упаковки; сначала переведи его размещение на place2dTexture.',
    'Image sequences are not supported yet: {}': 'Последовательности изображений пока не поддерживаются: {}',
    'One File node is used for both normals and color/masks: {}': 'Один узел File используется и для нормалей, и для цвета/масок: {}',
    'The material has no connected File textures: {}': 'У материала нет подключённых текстур File: {}',
    'Animated or procedural UV parameter: {}': 'Анимированный или процедурный UV-параметр: {}',
    'Transfer requires standard UV placement without repeats or offsets: {}':
        'Для переноса нужно стандартное UV-размещение без повторов и смещений: {}',
    'Material network is too large: {}': 'Сеть материала слишком большая: {}',
    'Source texture {} uses a different UV set on {}. Connect it to {}.':
        'Исходная текстура {} использует другой UV-набор на {}. Подключи её к {}.',
    'Source texture not found: {}': 'Исходная текстура не найдена: {}',
    'The source image changed after packing: {}': 'Исходное изображение изменилось после упаковки: {}',
    'Object-space normal maps are not supported yet: {}': 'Карты нормалей в пространстве объекта пока не поддерживаются: {}',
    'Supported formats: 8/16-bit PNG/TIFF/PSD, TGA and JPEG: {}': 'Поддерживаемые форматы: 8/16-битные PNG/TIFF/PSD, TGA и JPEG: {}',
    'Invalid PNG: {}': 'Повреждённый PNG: {}',
    'Only 8/16-bit PNG is supported: {}': 'Поддерживается только 8/16-битный PNG: {}',
    'Invalid TIFF: {}': 'Повреждённый TIFF: {}',
    'Only standard 8/16-bit TIFF is supported: {}': 'Поддерживается только стандартный 8/16-битный TIFF: {}',
    'Invalid TIFF directory: {}': 'Повреждённый каталог TIFF: {}',
    'Float/signed TIFF is not supported yet; use 8/16-bit integer channels: {}':
        'TIFF с плавающей точкой или знаковыми каналами пока не поддерживается; используй целые 8/16-битные каналы: {}',
    'Only TIFF with 8/16-bit integer channels is supported: {}': 'Поддерживается только TIFF с целыми 8/16-битными каналами: {}',
    'Incomplete TIFF directory: {}': 'Неполный каталог TIFF: {}',
    'TIFF has extra channels: save as 8/16-bit PNG to preserve RGB and alpha: {}':
        'В TIFF есть лишние каналы: сохрани как 8/16-битный PNG, чтобы сохранить RGB и альфу: {}',
    'Unknown TIFF bit depth: {}': 'Неизвестная битность TIFF: {}',
    'Incomplete TIFF data: {}': 'Неполные данные TIFF: {}',
    'Unknown saved source version: {}': 'Неизвестная версия сохранённого источника: {}',
    'The source belongs to a different mesh: {}': 'Источник принадлежит другому мешу: {}',
    'The source UV set was deleted: {} / {}': 'Исходный UV-набор удалён: {} / {}',
    'The selected material has faces without UVs: {}': 'У выбранного материала есть грани без UV: {}',
    'The material has no triangles to transfer: {}': 'У материала нет треугольников для переноса: {}',
    'Source and Target triangulation do not match: {}': 'Триангуляция Source и Target не совпадает: {}',
    'Source UVs are not finite: {}': 'UV источника содержат бесконечные значения: {}',
    'Target UVs are not finite: {}': 'UV цели содержат бесконечные значения: {}',
    'Incomplete UVs on face {}: {}': 'Неполные UV на грани {}: {}',
    'Duplicate vertex on face {}: {}': 'Повторяющаяся вершина на грани {}: {}',
    'The saved source exceeds the allowed size.': 'Сохранённый источник превышает допустимый размер.',
    'Geometry changed after saving the source: {}': 'Геометрия изменилась после сохранения источника: {}',
    'Transfer cancelled.': 'Перенос отменён.',
    'Transfer cancelled. Materials were not changed.': 'Перенос отменён. Материалы не изменены.',

    # Errors: UV sets, seams and ribbons
    'Provide UV set names as separate tags.': 'Укажи имена UV-наборов отдельными тегами.',
    'Add at least one UV set to keep. The first name is the cleanup destination.':
        'Добавь хотя бы один сохраняемый UV-набор. Первое имя — набор, куда идёт очистка.',
    'UV set names must start with a letter or underscore and contain only letters, numbers or underscores.':
        'Имя UV-набора должно начинаться с буквы или подчёркивания и содержать только буквы, цифры и подчёркивания.',
    'The distortion limit must be a finite, non-negative percentage.': 'Предел искажения должен быть конечным неотрицательным процентом.',
    'Merged UV verification failed for {}': 'Проверка объединённых UV не прошла для {}',
    'Check at least one cleanup result first.': 'Сначала отметь хотя бы один результат очистки.',
    'The checked mesh or settings changed. Analyse again.': 'Проверенный меш или настройки изменились. Запусти анализ заново.',
    'UVs, geometry, or sets changed. Analyse again.': 'UV, геометрия или наборы изменились. Запусти анализ заново.',
    'Cannot read UV sets on {} during Apply validation: {}': 'Не удалось прочитать UV-наборы на {} при проверке Apply: {}',
    'Extra UV sets remain on {}': 'На {} остались лишние UV-наборы',
    'Cannot save original UVs on {} before Apply: {}': 'Не удалось сохранить исходные UV на {} перед Apply: {}',
    'Protected UV set changed: {}': 'Защищённый UV-набор изменился: {}',
    'Select a row with a UV set cleanup recommendation first.': 'Сначала выбери строку с рекомендацией по очистке UV-наборов.',
    'A checked mesh was removed or replaced. Analyse UV sets again.': 'Проверенный меш удалён или заменён. Запусти анализ UV-наборов заново.',
    'UVs, geometry, or UV sets changed. Analyse UV sets again.': 'UV, геометрия или UV-наборы изменились. Запусти анализ UV-наборов заново.',
    'UV copy verification failed for {}': 'Проверка копии UV не прошла для {}',
    'UV set deletion failed for {}': 'Не удалось удалить UV-набор для {}',
    'map1 changed unexpectedly during cleanup for {}': 'map1 неожиданно изменился во время очистки для {}',
    'Select meshes, groups or UV shells to restore their seams.': 'Выдели меши, группы или UV-шеллы, чтобы восстановить их швы.',
    'The selection has no polygon UVs in the current UV set.': 'В выделении нет полигональных UV в текущем UV-наборе.',
    'The selected meshes have no UVs in their current UV sets.': 'У выделенных мешей нет UV в их текущих UV-наборах.',
    'Disconnected ribbon interior.': 'Внутренняя часть ленты разорвана.',
    'No reliable longitudinal sides found for this UV shell.': 'У этого UV-шелла не найдены надёжные продольные стороны.',
    'Invalid ribbon faces.': 'Недопустимые грани ленты.',
    'Ribbon must be a manifold disk without holes.': 'Лента должна быть многообразным диском без дыр.',
    'Ribbon needs one unbranched closed border.': 'У ленты должна быть одна замкнутая граница без ветвлений.',
    'Ribbon has folded or degenerate UV triangles.': 'В ленте есть вывернутые или вырожденные UV-треугольники.',
    'Ribbon interior did not converge.': 'Внутренняя часть ленты не сошлась.',
    'Ribbon has collapsed edges.': 'В ленте есть схлопнутые рёбра.',
    'Unfold bridge requires complete UV islands.': 'Для Unfold нужны целые UV-острова.',

    # Errors: plug-in loading, updates and uninstall
    'Maya requires a temporary folder with an ASCII path for Python plug-ins.':
        'Для Python-плагинов Maya нужна временная папка с путём из латинских символов.',
    'Maya did not load the plug-in.': 'Maya не загрузила плагин.',
    'Maya already loaded {}. Restart Maya and use the current Shelf button.':
        'Maya уже загрузила {}. Перезапусти Maya и используй текущую кнопку на полке.',
    'ShellShifter could not load {} from {}: {}': 'ShellShifter не смог загрузить {} из {}: {}',
    'Maya did not register the plug-in.': 'Maya не зарегистрировала плагин.',
    'Updates support Maya 2025, 2026 and 2027.': 'Обновления поддерживают Maya 2025, 2026 и 2027.',
    'Invalid ShellShifter version.': 'Недопустимая версия ShellShifter.',
    'Unexpected GitHub response.': 'Неожиданный ответ GitHub.',
    'Release SHA-256 does not match.': 'SHA-256 релиза не совпадает.',
    'Incomplete ShellShifter package.': 'Неполный пакет ShellShifter.',
    'Package file checksum does not match: {}': 'Контрольная сумма файла пакета не совпадает: {}',
    'Download exceeds the size or time limit.': 'Загрузка превышает лимит размера или времени.',
    'Update failed; restore files from {}: {}': 'Обновление не удалось; восстанови файлы из {}: {}',
    'Missing runtime dependency: {}': 'Не хватает зависимости: {}',
    'Install ShellShifter with the current drag-and-drop installer first.':
        'Сначала установи ShellShifter текущим установщиком перетаскиванием.',
    'Unknown ShellShifter tooltip language.': 'Неизвестный язык подсказок ShellShifter.',
}

_VALUES = {'{}': '((?:(?! · )[^\n])+)', '{n}': r'(\d[\d.,]*)'}


def _message_pattern(source, target):
    """{n} is a number; a {} value stays within one ' · ' segment and line, and with spaces it is a nested message."""
    pattern = re.compile(''.join(_VALUES.get(part) or re.escape(part) for part in re.split(r'(\{n?\})', source)))
    pieces = target.split('{}')

    def expand(match):
        values = [_translate(value) if ' ' in value else value for value in match.groups()]
        return ''.join(piece + (values[index] if index < len(values) else '') for index, piece in enumerate(pieces))
    return pattern, expand


_PATTERNS = _PATTERNS + tuple(_message_pattern(source, target) for source, target in _MESSAGES.items() if '{' in source)
for _source, _target in _MESSAGES.items():
    if '{' not in _source:
        TOOLTIPS.setdefault(_source, _target)


def language():
    global _locale
    if _locale is None:
        _locale = 'ru' if cmds.optionVar(exists=OPTION) and cmds.optionVar(query=OPTION) == 'ru' else 'en'
    return _locale


def _translate(source):
    if source in TOOLTIPS:
        return TOOLTIPS[source]
    # A full tool name above the description stays in English, like the button captions.
    name, _, description = source.partition('\n')
    if description in TOOLTIPS:
        # A sentence above it is a message line, not a tool name.
        return (_translate(name) if name.endswith(('.', '…', ':')) else name) + '\n' + TOOLTIPS[description]
    for pattern, target in _PATTERNS:
        match = pattern.fullmatch(source)
        if match is not None:
            return target(match) if callable(target) else match.expand(target)
    for separator in ('<br>', '\n', ' · '):
        if separator in source:
            return separator.join(_translate(part) for part in source.split(separator))
    return source


def message(source):
    """A status message in the chosen language. Sources stay English."""
    return _translate(source) if source and language() == 'ru' else source


def show_message(label, source):
    """Show a status message; the English source is kept so a language change can redo it."""
    label._ssMessage = source
    render = getattr(label, 'render_message', None)
    if render is not None:
        render(message(source))
    else:
        QtWidgets.QLabel.setText(label, message(source))


class MessageLabel(QtWidgets.QLabel):
    """A status label: English text in, the chosen language on screen."""
    def __init__(self, text='', parent=None):
        super().__init__(parent)
        if text:
            self.setText(text)

    def setText(self, text):
        show_message(self, text)

    # Palette cards measure height-for-width at the preferred width, not the real one;
    # a wrapped label reports its real wrapped height through sizeHint instead, as ResultLabel does.
    # Dialogs that lay out height-for-width themselves turn this off.
    palette_height = True

    def hasHeightForWidth(self):
        return False if self.wordWrap() and self.palette_height else super().hasHeightForWidth()

    def sizeHint(self):
        hint = super().sizeHint()
        if self.wordWrap() and self.palette_height and self.isVisible() and self.width() > 0:
            hint.setHeight(self.heightForWidth(self.width()))
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.wordWrap() and self.palette_height and event.oldSize().width() != event.size().width():
            self.updateGeometry()


def _wrap_line(text, font):
    if QtGui.QFontMetricsF(font).horizontalAdvance(text) <= TOOLTIP_TEXT_WIDTH:
        return [text]
    layout = QtGui.QTextLayout(text, font)
    option = QtGui.QTextOption()
    option.setWrapMode(QtGui.QTextOption.WrapAtWordBoundaryOrAnywhere)
    layout.setTextOption(option)
    # QTextLine offsets count UTF-16 code units, including in user file names.
    encoded = text.encode('utf-16-le')
    lines = []
    layout.beginLayout()
    while (line := layout.createLine()).isValid():
        line.setLineWidth(TOOLTIP_TEXT_WIDTH)
        start = line.textStart()
        end = start + line.textLength()
        lines.append(encoded[start * 2:end * 2].decode('utf-16-le').rstrip())
    layout.endLayout()
    return lines


def _render_tooltip(source, locale):
    image = ''
    if source.startswith('<div><img src="data:image/') and source.endswith('</div>'):
        # Leave the embedded thumbnail intact. Wrap only its description.
        image, _, description = source[:-6].partition('<br>')
        source = unescape(description.replace('<br>', '\n'))
    text = _translate(source) if locale == 'ru' else source
    paragraphs = text.split('\n')
    font = QtWidgets.QToolTip.font()
    lines = [line for paragraph in paragraphs for line in _wrap_line(paragraph, font)]
    if not image and lines == paragraphs:
        return text
    body = '<br>'.join(escape(line, quote=False) for line in lines)
    return image + '<br>' + body + '</div>' if image else '<qt>' + body + '</qt>'


def _refresh(control, locale):
    value = control.toolTip()
    if not value:
        return
    previous = getattr(control, '_ssTooltip', None)
    if previous is not None and value == previous[1]:
        source = previous[0]
        if previous[2] == locale:
            return
    else:
        source = value
    translated = _render_tooltip(source, locale)
    # Qt emits ToolTipChange synchronously when setting this property.
    control._ssTooltip = (source, translated, locale)
    if translated != value:
        control.setToolTip(translated)


def apply(root, locale=None):
    """Mark a ShellShifter window and refresh its existing hover text."""
    root.setProperty('ssTooltipScope', True)
    locale = language() if locale is None else locale
    for widget in (root, *root.findChildren(QtWidgets.QWidget)):
        _refresh(widget, locale)
        if hasattr(widget, '_ssMessage'):
            show_message(widget, widget._ssMessage)
            reveal = getattr(widget, 'palette_reveal', None)
            if reveal is not None:
                reveal.resize_popup()
    # Text of another length wraps to another height.
    adjust = getattr(root, 'adjust_popup_size', None)
    if adjust is not None:
        adjust()


def refresh_hover(widget):
    """Catch controls and tooltip text that are created after the window."""
    if not isinstance(widget, QtWidgets.QWidget) or not widget.toolTip():
        return
    parent = widget
    while parent is not None:
        if parent.property('ssTooltipScope'):
            _refresh(widget, language())
            return
        parent = parent.parentWidget()


def change(locale):
    global _locale
    if locale not in ('en', 'ru'):
        raise ValueError('Unknown ShellShifter tooltip language.')
    cmds.optionVar(stringValue=(OPTION, locale))
    _locale = locale
    for window in QtWidgets.QApplication.allWidgets():
        if not window.property('ssTooltipScope'):
            continue
        selector = window.findChild(QtWidgets.QComboBox, 'shellshifterLanguage')
        if selector is not None:
            with QtCore.QSignalBlocker(selector):
                selector.setCurrentIndex(selector.findData(locale))
        apply(window, locale)
