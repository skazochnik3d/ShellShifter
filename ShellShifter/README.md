# ShellShifter

UV tools for **Autodesk Maya 2025–2027 on Windows**.

Unwrap and Unfold with H/V guides, GPU packing, texel density, distortion
display, UV checks, material-based UV selection, stacking and a custom pie menu.

## Install

1. Extract the ZIP to a temporary folder.
2. Drag **install_shellshifter.py** into Maya’s 3D viewport.
3. After installation, click the Shelf logo. The extracted folder and ZIP can be removed.

Maya's bundled Python, Qt and NumPy are sufficient. GPU packing needs an
OpenCL 1.2 driver with FP64 support; Unwrap uses Maya's Unfold3D.

[Русская инструкция](INSTALL_RU.txt) · [English instructions](INSTALL_EN.txt)

## Updates

Open **Updates** using the green circular-arrow icon. **Check for Updates** checks GitHub
releases for your Maya version, including beta releases. ShellShifter also
checks in the background on opening and every four hours while Maya runs.
A new version opens a notification with **Download & Install** and **Later**.

Installation verifies archive and file checksums, backs up the previous files
and restores them if a replacement fails. Finish active UV operations before
installing. After installation, save your scene and **restart Maya**. The
updater keeps scene data, settings, hotkeys and Shelf paths. Connection failures
appear in the Check for Updates tooltip without opening automatic error dialogs.

## Tools

- **Unwrap:** Unwrap Mesh, Unfold, Relax, Straighten Quads and Orient Shells
  share one section with two columns. H/V Pins is below these actions in the
  same section, including Mark H/V, Unpin, Edit Pins and Auto H/V.
  **Relax / H / V** form one compact group. H relaxes U while fixing V; V
  relaxes V while fixing U. Only selected UVs move, with native pins and selected
  stacks retained. Directional solves use the constrained CPU path.
  The next row duplicates **Flip U/V** from Move Overlaps and adds an angle
  field (90° by default) with counterclockwise / clockwise rotation buttons.
  All touched whole shells rotate together about the shared centroid of their
  UV vertices, including selections spanning multiple meshes or UV tiles.
  Instances count once; the relative layout of the shells is preserved.
  The angle is saved; pins retain their weights and H/V guide axes follow the
  rotation. Each operation supports Undo/Redo.
  **Stack Shells** sits beside Relax and stacks selected matching shells using
  the least distorted copy as the template. Matching progress appears below.
  Matching copies may have different internal triangulation or quad/triangle
  splits. A geometric fallback verifies the complete vertex correspondence and
  chart boundary, including mirrored, rotated and uniformly scaled copies.
  Unwrap Mesh preserves existing UV seams,
  adds selected/hard-edge cuts, unfolds, orients and packs silently.
  Unfold/Relax vectorize metric iterations, index each shell's topology once
  per mesh and write UV arrays in undoable batches. H/V guides, native pin
  weights, non-selected shells, other UV sets and mesh history are retained.
  Partial component selections move only their selected UVs; unselected points
  in the same shell are exact temporary anchors on CPU, GPU and native refinement.
  The selected part is unfolded at the texel density of the untouched part.
  Right after **Shift + wheel**, while the selection is unchanged, Unfold/Relax
  (also Relax H/V) solve the whole shell, even when only one UV is selected.
  Any other selection limits the solve to the selected UVs.
  Geometry vertices at UV seams affect their corresponding UV copies. Selecting
  a complete shell or object keeps the full-shell solve. Temporary anchors do
  not change saved pin weights or guide metadata. For partial selections,
  H/V guides are clipped to selected segments for this operation only.
  Coincident selected shell copies, including mirrored copies with reversed
  winding, different UV numbering or different internal diagonals, automatically
  share one solve. Matching checks every UV and surface coverage, allowing a
  small numerical tolerance, and the 3D shape at any uniform scale: different
  shapes laid over each other in UV are solved separately. Copies
  receive the same displacements, retaining tiny initial offsets. Unselected
  copies are untouched; fixed UVs from every participating copy constrain the
  shared solve. Incompatible guide/pin constraints or ambiguous correspondence
  keep independent solves. See `unwrap_solver_results/stacks/REPORT_RU.md`
  and `triangulation_stack_results/REPORT_RU.md`.
  Converged iterations stop early; small islands reuse a dense linear system
  with a residual-checked CG fallback. Geometry metrics are cached for the
  current operation only. Unfold skips its native Relax bridge only for clean,
  near-isometric disks with a simple boundary; difficult shapes retain it.
  Free quad solves also backtrack if either diagonal would become inverted.
  Batches of at least 8 eligible islands / 256 UVs use an automatic OpenCL
  FP64 solver: islands run in parallel with resident iterations and independent
  convergence. This includes islands from separate meshes. The GPU path handles
  islands with 3–256 UVs and native pins; larger islands and H/V guides retain
  the CPU solver. Missing OpenCL/FP64 or invalid device output falls back to CPU.
  Unfold can replace its native bridge with two resident GPU refinement sweeps
  only after a stricter isometry/topology check; otherwise the original first
  pass is retained. Remaining native islands run on bounded disposable copies
  (384 UV target, keeping whole islands); original topology/pins/transforms
  are preserved and results are committed once per mesh. Unfold reuses its
  topology snapshot between phases, reading fresh evaluated UV coordinates.
  See `unwrap_solver_results/gpu/REPORT_RU.md` for measurements and limits.
  Real-car Unfold profiling and exact-result checks are in
  `unwrap_solver_results/unfold_real/REPORT_RU.md`.
- **Texel Groups / Shell Groups:** the two buttons below **To Square / To Rectangle**
  conversions reveal scene-owned group editors; opening one closes the other.
  Select shells and use **New** or **Add**; **Remove**, **Delete** and **Select Group**
  are below the list. New names are automatic (**G01**, **G02** for Shell Groups;
  **T01**, **T02** for Texel Groups). Right-click a row and choose **Rename**.
  The row contains an eye at the left, and its color and Texel value or **A / R** buttons
  at the right. The eye hides that group's UV shells without hiding the 3D
  model; this visibility is independent of **Show Colors**. Hidden group faces
  are excluded from packing. Native shader/isolate filters are composed and
  restored; temporary filter sets are removed before saving. Adding a shell transfers it from its previous
  group of that type. Membership is independent for each UV set and group type;
  renaming a mesh and saving/reopening the scene retain it. Polygon topology
  changes require reassigning groups; UV cuts retain polygon-based membership.
  **Texel** accepts a desired density in px/unit in both Packing **Density**
  modes. With Density on, ungrouped shells use the Display density as their
  target. With Density off, group targets use the Packing Map Size and
  ungrouped shells start at their current sizes. The layout receives a common
  final scale to fit the area. Hover the input to read the current density at
  the Packing Map Size, including its range when group members differ.
  Legacy multipliers migrate using a 500 px/unit base.
  Shell Groups replace Cohesion percentages with two exclusive orange buttons.
  **A (Absolute)** packs the selected visible members as one compound shell:
  their relative positions, rotations and scales remain fixed, including during
  Fill Gaps and proximity passes. Only a common translation, quarter turn and
  density scale are allowed. Explicit texel targets within a fixed assembly or
  preserved overlap must agree with its existing density ratios; incompatible
  targets are rejected before UV edits. **R (Relative)** uses an 85% proximity
  preference: group-aware search ordering, tie-breaking at equal packing scale
  and a bounded contour-checked translation/exchange pass. It retains scale,
  quarter turns, Gap, Margin, stacks and static obstacles. Neither mode pulls
  unselected/hidden members into the packing scope. Legacy percentages become R.
  **Show Colors** switches between texel-group and pack-group coloring in the
  UV Editor and model viewports; original mesh colors/materials are retained.
  Collapsing the active Groups panel switches off its colors. Color refresh
  tracks scene changes and reuses cached UV polygons during navigation; idle
  checks do not reread mesh topology or UV arrays. UV-only edits retain the
  existing 3D color override. Group metadata and idle visibility filters are cached.
- **Transfer UVs:** select the reference mesh first, then one or more target meshes,
  and press the button. The reference's UV coordinates and seams are copied
  directly to each compatible target's current UV set. Destination UV placement
  and old seams are replaced, including on targets without assigned UVs. The
  reference, geometry, materials and other UV sets remain unchanged. Compatible
  mirrored / reindexed meshes and different internal triangulation are supported.
  Incompatible targets are skipped with a short viewport notification; compatible
  targets still receive UVs. No hierarchy picker or confirmation list is required.
  Matching can be cancelled by pressing again; successful transfers share one
  Undo/Redo, retain construction history and can be assigned in the pie editor.
- **Pins:** H/V guides, segment editing, constrained Unfold and Relax.
  **Auto H/V** beside the independent H/V filters infers enabled axes from
  the UV shell boundary at selected UV points. Mixed directions enable both;
  corners and interior-only selections fall back to both. It starts off and
  remembers its setting. Changing H/V manually turns Auto off. Disabled axes
  are excluded from segment picking and Shift paths; guides keep their axes.
  The same automatic filter applies to **Shift + wheel** and **Mark Auto H/V**:
  a horizontal boundary point marks H contours only, a vertical point V only,
  and mixed directions allow both. The current UV direction is read on each
  operation, including immediately after a selection or UV edit.
  Mark H/V and Edit Pins reveal the guides when pin display was off.
  **Mark Auto H/V** is the separate action that assigns guides to shell borders.
  Toggle actions in the pie show a green background and a check when active.
  Component selection retains guide topology and updates highlight points only.
  Pin drawing/picking and H/V toolbar actions share bounded topology snapshots,
  validated against current UV assignments/mesh identity before editing.
  Vectorized UV/pixel hit testing preserves overlap rejection and Shift paths;
  guide-only previews skip face triangulation. Pin metadata changes reuse
  distortion geometry. See `pins_latency_results/REPORT_RU.md` for timings.
- **Straighten Quads:** quad grids and suitable ribbons with triangles/n-gons;
  ribbons receive guided Unfold, while quad grids retain their direct result.
- **Packing:** GPU packing, packing around existing shells, lower half of a
  UV tile and conversions between the lower half and the full square.
  A single **Pack UVs** button reserves visible unselected shells on the selected
  meshes; unrelated meshes and UVs hidden by material/group filters are excluded.
  **Tile 1001** beside it chooses
  a whole target tile: hover in the UV Editor, click the tile; Esc/right click
  cancels. Selection is preserved. **UV Area** applies within that target tile.
  **Size** defaults to 4096 and steps through powers of two from 2 to 8192;
  **Gap / Margin** are pixels. **Time / Iters** limit search independently;
  zero (∞) is unlimited, and the first reached limit keeps the best full layout.
  An iteration is a completed search batch, including all its GPU candidates.
  Shape Proxies is no longer exposed in the Packing UI.
  **Density** enables texel-density normalization and scaling to fit the area.
  When disabled, each shell retains its original UV scale and texel density:
  only translations and allowed quarter turns are searched. A complete fit ends
  search immediately. If no full fit is found at that scale, UVs remain unchanged;
  shells are never silently shrunk or enlarged.
  With **Rotation**, horizontal placement is preferred at equal fits;
  vertical quarter turns remain available when they improve packing density.
  **UV Stacks** preserves all existing positive-area overlaps, including partial
  overlaps, nested shells and transitive overlap chains, across different shapes
  and triangulations. Each connected group shares one translation, quarter turn
  and density scale, retaining all relative offsets. Selecting part of a group
  includes its overlapping visible members on the selected meshes. Mere border
  contact, intersecting bounding boxes and shells inside empty holes do not group.
  Whole UV stacks rotate together. Large selections use bounded startup
  scale exploration even with long search limits or Unlimited; stage changes
  finish the current probe, while the overall time limit and Stop remain active.
  **Fill Gaps** is an optional final step after packing. It allocates
  small compact groups to individual free pockets in proportion to usable area,
  then extracts suitable thin strips and small sparse bends to fill remaining
  voids. Candidate placement uses the occupied contour of irregular shapes;
  per-pocket gaps adapt to the available space. Large shells, scale and rotations
  stay fixed. With **UV Stacks** enabled, stacked shells share one translation
  and retain their relative positions. The configured minimum spacing is preserved.
  It changes local distribution without increasing total occupied UV
  area and adds up to 10 seconds. Stop search first, then stop distribution separately.
  **Подготовить перенос текстур** (off by default) reveals material-based texture
  transfer below Packing. Enable it before packing: the original UV and tangent
  frames are stored in the scene, including other meshes using the same material.
  The embedded snapshot is the transfer source; the extra UV set is an editable
  scene copy. Editing, reindexing or deleting that copy does not replace the
  original snapshot with the packed UV or block transfer from an existing source.
  The checkbox sits above the packing buttons between thin separators.
  The packing report is displayed below the transfer controls. Material rows
  use colored indicators: yellow means UV unchanged, red indicates an error,
  green enables transfer (the default for ready materials), and gray excludes
  a ready material with the status **Перенос отменён**. Click a ready row or
  press Space to toggle it; automatic refresh preserves the choice. Details
  are available in row tooltips. Scene/UV, texture and connection changes
  refresh the list automatically; no manual refresh or bulk-selection row is shown.
  Output width/height use the same power-of-two steps as Size, with optional linking.
  Choose materials, output size and destination folder,
  then click **Перенести и подключить текстуры**. Color/mask channels are resampled;
  tangent normal maps are converted between the original and new UV frames.
  Transfer and padding run on **OpenCL GPU** by default. Geometry is shared
  across the material's maps; all 16 samples of 4× quality run inside the kernel.
  If the GPU driver or GPU memory is unavailable, the CPU reference is used;
  the report records the reason. Progress and completion show the actual device.
  Each report also records image-read, raster and PNG-write timings.
  UV stacks use deterministic overlap checks. Conflicting normal/color pixels
  no longer discard their map or prevent other shells/UDIMs from transferring.
  Every unambiguous surface is transferred; overlapping subpixels keep the first
  triangle's value, without blending incompatible normals or colors. A warning
  reports the conflict count and location per UDIM, and the completed map connects
  normally. Unsupported maps and image IO failures still skip that File map with
  a warning; other maps and materials continue. A failed UDIM tile skips the complete map
  and removes its incomplete output set. Original images are retained.
  Assigned materials are listed even before packing, with a readiness column.
  Select a row to see why transfer is unavailable, including missing source UVs
  or unsupported texture formats. Refresh rereads these checks from the scene.
  Materials without a saved source use the **UV не изменена** status. Source
  validation compares authored shader settings and connections; Maya's shading
  sample outputs and preview cache do not invalidate an existing source.
  Sources saved by earlier builds remain usable without repacking.
  Original files are kept and shared texture networks are isolated. Each material
  reconnects in its own Undo action: a failed material rolls back independently,
  keeping successful materials connected. A warning dialog and JSON report list
  skipped maps and their reasons. Partial materials retain pending source data;
  retrying at unchanged UVs only transfers unfinished maps. Repacking after a
  partial transfer preserves each map's correct source UVs and tangent frames.
  Repacking reuses the saved source until transfer succeeds;
  the following pack starts a new source from the transferred maps and current UV.
  Input: 8/16-bit integer PNG/TIFF, 8-bit TGA/JPEG; TIFF extra/alpha channels
  are rejected. Output: PNG with source precision preserved per texture. Padding
  follows **Shell Spacing**, rounded up to whole pixels; supersampling is always 4×.
  PNG files are written directly into the selected folder with unique names,
  alongside a report for each run. **Открыть папку результата** opens that folder.
  Transfer errors and partial-result warnings remain visible until acknowledged. Packing saves the source;
  the separate transfer button generates and reconnects the textures. Mixed UDIM
  sets use the highest source tile depth for all output tiles of that texture.
  File textures must use the working UV set and a standard identity place2dTexture.
  Animated/procedural 2D textures, object-space normals and HDR/float maps are
  rejected. OpenGL/DirectX and RGB/RG normal options are under advanced settings;
  changing output conventions also writes a compatible copy for Maya's material.
  The numerical transfer modules are adapted from the local Normal_Map_UV_Transfer
  script. No separate installation of that script is required.
- **Materials:** compact, two-column selection of UVs by material; the selected
  material is green. Its texture cards appear below, with asynchronous previews.
  Clicking the active material again hides its texture cards; another click
  shows them. Collapsing also ends temporary texture inspection. Ctrl/Shift
  keep their material-selection behavior.
  Click a card to choose an image or drop one local file onto it. The standard
  cards are Normal, Base Color (Albedo), AO, ID Map, Roughness, Glossiness,
  Metallic, Specular, Emissive and Opacity. **+** accepts a custom type inline;
  Enter adds it, Escape cancels. Right-click a connected card to change its
  background color, reset that color or disconnect the map.
  Texture cards align with the material grid. Cyan borders mark maps with a
  supported shader input; yellow borders mark auxiliary transfer-only maps.
  **Показать в Base Color** temporarily displays a map's RGB through an unlit
  inspection surface, retaining the real shader graph and original face groups.
  **Завершить просмотр** restores the material. Switching materials, closing the
  panel, replacing a map, packing or preparing transfer also ends inspection.
  Base Color's **Восстановить вид** returns to the original material, including
  lighting and normal maps. Choosing the inspected map again also restores it.
  Supported shader sockets are connected directly; Normal uses a tangent-space
  bump node, Glossiness is inverted into Roughness, and legacy Transparency
  receives inverted Opacity. On Lambert, Blinn, Phong, Phong E and Anisotropic,
  AO uses the Diffuse input (Raw red channel), with a cyan card border.
  Maps without a suitable shader socket, including AO on Standard Surface,
  ID Map and custom types, are stored on hidden auxiliary material inputs.
  They remain available to texture transfer without changing rendered shading.
  Replacing a map creates a separate file node so shared maps on other materials
  remain unchanged. Real numbered multi-file UDIM sets are detected on import.
  New maps receive an explicit uvChooser bound to each assigned mesh's current
  UV set, including auxiliary maps that Maya omits from its uvLink report.
  UI colors and custom labels are saved separately in the scene and do not
  invalidate the texture-transfer source. Shader edits support Undo/Redo.
- **Display:** Wireframe / Show Pins share two columns, with Distortion below.
  Two mirrored handles on the distortion scale edit one intensity value:
  move outward for stronger colors, toward Neutral for weaker colors.
  The tooltip shows the current value; arrow keys allow fine adjustment.
  **Texel Density (px/unit)** and
  **Checker** are in this same panel. Density controls use one row:
  **Map Size / Get / value / Set**, with power-of-two sizes shown as 1K, 2K, 4K
  up to 32K. **Show Color / Clear Color** control the live density display.
  Two mirrored handles below the density gradient adjust color contrast from
  0.1× to 100×: move either handle away from the center to push densities
  away from green. The lowest density at the start of analysis is always blue,
  the highest red and their geometric middle green, on a logarithmic scale;
  contrast never moves these ends. Measured density values and UVs
  stay fixed. Group swatches use the same contrast as the shell colors. The
  preference persists and synchronizes between the main window and popup;
  dragging recolors cached measurements without reanalyzing mesh topology.
  Right-click a density range to expand up to four finer subranges; right-click
  it again (or a child row) to collapse. Left-click selects that range's whole
  shells. Drilldown uses cached measurements and retains the current contrast.
  Checker patterns include Gray Squares, Color Labels and **Direction** (arrows).
  Use **+** beside Pattern to import an image into the persistent user library;
  imports are copied to the Maya user-prefs `ShellShifter/checkers` folder.
  Built-in patterns retain square density when switched; custom patterns use
  image repeats for Tiling. Material assignments and UV-set links are restored
  when removing a checker. Switching patterns and tiling support Undo/Redo.
- **UV Checks:** small shells, hard edges, **Bad Overlaps** (folds and 95% overlap
  agreement), butterfly seam repair and UV-set cleanup. Select a result row to
  frame a folded shell, a folded stack, or a conflicting pair. The arrows move
  between pairs within the selected overlap group.
  UV framing centers the chosen shell with padding and limits close-ups to a
  minimum view span of 5% of the full current UV set's largest linear extent.
  Editing UVs preserves the result queue. On departure, the active shell is
  rechecked in the background against the original scan scope. Fixed shells
  are removed individually; other results and the next navigation target remain.
  UV seam edits rebuild shell groups without resetting results. Switching UV
  sets or changing polygon topology requires returning to the checked context
  or running a new scan.
- **Move Overlaps:** move/flip and preferred originals. **Analyse Select** finds
  overlapping copies only among shells touched by the current selection,
  in any UV tile, including negative coordinates and shells crossing tile edges.
  Selecting a mesh/group includes all its shells. Each automatic overlap stack
  retains one original, preferring an unflipped shell; even an entirely flipped
  stack keeps one. Explicitly marked Originals remain protected. Analysis selects copies
  without moving UVs; repeated analysis uses the current selection. UV operations
  support Undo. Geometry-based **Stack Shells** is in Unwrap.
  **Select in Tile** reuses the packing tile picker: hover a UV tile and click
  to select its contained whole shells on the meshes shown in the UV Editor.
  Hidden objects, hidden group shells and active material / UV Editor face
  filters are respected. Shells crossing tile edges are excluded; Esc / right-click
  cancels the picker.
  Movement arrows translate touched whole shells in one array transaction,
  preserving pin weights, guide metadata and selection. UV connectivity is
  cached with complete assignment validation; coordinates are always fresh.
  History-backed translations use one compact native transform per mesh.
  See `move_shells_results/REPORT_RU.md` for profiling and cold/warm timings.
- **UVSpeed:** the ShellShifter menu of the UV Editor turns on faster selection,
  moving and navigation for heavy scenes. Off by default.
- **Stack by points:** nearly similar shells are joined at the same UV points
  selected on each of them.
- **Lessons:** the graduation caps open short clips about the functions.
- **Keymaps:** custom shortcuts and editable pie menu.
  The default pie places Unwrap at the top, Edit Pins at the bottom, and
  Unfold/Relax, Stack/Orient, Flip/Mark H, Rotate/Mark V and Unpin/Auto H/V
  around the sides. Below are Checker pairs, ×2/Mark Done, ÷2/Clear Done and
  Distortion. Restore Defaults uses this preset; saved custom layouts remain
  available. The middle side rows align into two columns with a clear center.
  Each side of the pie has three independent vertical positions
  (W/W2/W3, E/E2/E3), for 12 positions around the ring.
  Every empty position appears as a clickable/drop **+** target while editing,
  including vacant primary directions; existing layouts
  retain their actions. Add or drag functions into the positions as usual.
  Relax includes inline H/V buttons and occupies one position; dragging, moving
  and deleting acts on the whole group. In Maya's native menu fallback these
  three actions appear in one Relax submenu.
  **Flip** and **Rotate** are also single entries in the pie function picker.
  Flip contains U/V; Rotate contains the current angle and both directions.
  Click the angle and type directly in the pie. Enter saves it; Escape cancels
  the edit. Clicking a rotation arrow also saves the typed angle. Releasing
  the menu trigger while entering a value keeps the input open.
  Each block occupies one saved/dragged position;
  the native menu fallback exposes its controls in one submenu. Existing
  layouts and individual Flip shortcut bindings are retained.

Default gestures: **Shift + Space** opens the popup; **Alt + Shift + right click**
opens the pie menu; **Shift + wheel** adjusts the H/V angle with a fading display.


