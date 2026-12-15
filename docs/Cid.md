# CID draw points: files, positions and story phases

CID currently targets **the original English PC / Steam 2013 EXE**. Its offsets
and world-phase lookup are for that build.

Use **wmsetus.obj** for English, or the matching language-suffixed wmset file.
The file literally named `wmset.obj` is documented as an apparently unused
leftover with a different layout; it is not interchangeable with `wmsetus.obj`.
`wmx.obj` is the terrain mesh; the active wmset bundle holds the world-map
scripts, names, encounters and draw-point positions. See the
[wmset format reference](https://hobbitdur.github.io/FF8ModdingWiki/technical-reference/worldmap/worldmap-wmsetxx-file-format/).

## Which file should I save?

| Edit | Input | Output |
| --- | --- | --- |
| Magic ID, refill, high yield, for both field and world points | FF8 EXE | `.hext` patch; the EXE is not overwritten |
| Ordered draw-group searches for each world phase | FF8 EXE | Same `.hext` patch |
| World block X/Y and terrain triangle index | `wmsetus.obj` (or the matching language's `wmsetxx.obj`) | Updated `.obj` |
| Draw-ID ranges defining group contents | `wmsetxx.obj` | Same updated `.obj` |
| Spell names displayed by CID | Optional complementary `kernel.bin` | None; read-only |
| Triangle positions displayed by CID | Optional complementary `wmx.obj` | None; read-only |
| 3D world map | `wmx.obj`, with `wmsetxx.obj` and `texl.obj` for the textures | `.glb`, then a new `wmx.obj` ([below](#the-3d-world-map-in-blender)) |
| Landscape details and original texture preview | `wmx.obj` plus the already loaded `wmsetxx.obj` | None; view only |

**Import complementary** offers a menu with **kernel.bin** and **wmx.obj**, just
like the main Import menu offers the EXE and wmset. Choose the file type first,
then its file picker opens in that file's remembered folder.

The shared header **Save** button writes whichever backing data has edits:
magic and phase searches to Hext, positions and group ranges to wmset. There are
no separate CID save/export buttons for these outputs. With no edits it offers to save
the loaded outputs again. Cancelling a save keeps that output marked modified.
Changing both kinds of data requires **both** outputs in the game: apply the Hext
through the mod's patch loader, and replace/repack the matching world archive's
`wmsetxx.obj`. Saving positions alone does not change the spell or refill flags.
`kernel.bin` is the name reference; rename spells with a kernel editor, then reload
the complementary file in CID. With no kernel loaded CID displays numeric magic
IDs, with no built-in spell-name fallback. The six-bit EXE field allows IDs 0-63.

## Why does a point look misplaced or missing?

A world trigger is `(block ID, triangle index)`, not an arbitrary X/Y coordinate.
The two block bytes decode as `column = x & 127`, `row = 2*y + (x >> 7)` on a
128 x 96 grid. The third byte is the terrain polygon index; it is not a magic ID.

With only wmset loaded, the marker is at the **approximate block centre**, and
the selected block is outlined. Points sharing a block overlap; the number beside
the marker counts the records there, even when their triangle indices differ.
For example, **5 means five records**, not Draw ID 5. Click to select/cycle overlapping records,
or select one in the table. Use the mouse wheel to zoom in or out.
The bundled `Resources/worldmap.png` is a clean textured render of the original
base-world terrain, without draw markers, location labels or UI. It replaces the
old `map2.png` illustration and is displayed even with no game files loaded.
A block centre can still lie away from the trigger's actual triangle, including
in water near the coast. These approximate positions do not change the saved bytes.
Load the matching wmx for triangle positions and to reflect any modded geometry;
the bundled reference image itself always depicts the original base world.

Load complementary `wmx.obj` to position markers at their terrain-triangle
centroids and outline the selected triangle. The trigger covers the triangle,
not just its centroid. CID also builds a flat terrain overview from this file,
so the background and markers use the same projection. This is the **base
world**: story replacement segments may differ.
When loading wmset, CID automatically opens a sibling `wmx.obj` as a read-only
complementary file if no terrain is already loaded or selected. A manually loaded
terrain file is preserved. Otherwise use the read-only import to choose it.

Enable **Mesh** in the dark guide area to the right of the map to see the actual
terrain-triangle edges. Zoom in to inspect a destination triangle before dropping
a draw point. Mesh is available when wmx is loaded; toggling it is a view change.

The **Landscape** readout in the right-hand guide follows the pointer and shows
the ground type (with its original numeric ID), world block and triangle,
interpolated height above sea level in **game units**, and slope in degrees.
With wmset loaded it also shows the encounter region and the area name associated
with that world-map cell (for example Yaulny Canyon). These area names use CID's
reference name list; unknown ground/region IDs stay explicitly unknown with their
numeric value. Hovering over a draw marker inspects that record's own triangle;
leaving the map shows the selected draw's terrain details. An empty selection
stays empty while inspecting the landscape. Height and slope describe the mesh,
not a guarantee that the party or a particular vehicle can reach it.

**Textures**, beside Locations, is enabled by default once both wmset and wmx
are loaded. It uses the original terrain, coast, sea and road textures stored in
wmset; uncheck it to use the coloured overview. The static
4096 x 3072 preview is built in a background worker; the coloured overview remains
visible while it builds and the editor stays usable. Subsequent toggles use the
cached image. Changing display modes preserves zoom, pan, selection and positions.
Reloading either source invalidates its texture cache; an old background result
cannot overwrite the new source. Closing wmset removes its region/texture data;
closing wmx restores the approximate map and disables the terrain inspection and
texture option. Missing or malformed optional textures leave the coloured view
and draw-point editing available. The guide scrolls on smaller map panels.

This preview uses the base-world mesh and the low-resolution textures embedded
in wmset; it does not require `texl.obj`. Story replacement segments, moving
objects, palette/sea animations and vehicle collision rules are not simulated.
Texture mode does not follow the combined phase checkboxes. These are display
features: they never change the EXE, wmset or wmx and create no undo steps.

The compact **Phase** group beside Game version aligns the checkboxes in one row
for **phases 0-4**, plus No phase. All are checked by default. Select any combination.
For example, check phases 1 and 2 to show their combined records; a record in both
phases is drawn once. Hover over a checkbox for its record count. **No phase**
also includes records searched by none of the phases, including the original
unused ID 256. Check only No phase to inspect those records, or combine it with
normal phases. Clearing every checkbox hides all markers. The view uses the
stored position even when an unused slot contains zero coordinates. Changing
these checkboxes does not edit the file or create an undo step.
The separate **Field** checkbox shows or hides the first 128 field-draw rows.
With wmset loaded, phase checkboxes filter world rows in the table as well as map
markers. Turning Field off and checking only No phase isolates the unused world
records. With every filter cleared, the table and map have no visible records.
Without wmset, world-row membership is unknown, so the EXE's world slots remain
available while a phase filter is enabled.

The original Hell-island record **ID 215** refers to block `(9, 49)`, triangle
32, whose ground type in the base wmx is **34 (sea)**. This is already in the
source files; CID preserves it rather than moving it to a nearby land triangle.
Being included in a phase's search range does not prove physical accessibility.

Click and drag any marker to move it in one gesture; it need not be selected
first. A click without a drag selects it; later clicks cycle overlapping records.
Dragging empty map never moves a point. A drag requires the normal system drag threshold. With
wmx loaded the drop chooses the triangle under the pointer and updates all three
position bytes. Without wmx, dragging changes only the block bytes and preserves
the triangle index; that index must exist in the destination block to work in-game.
The table still allows direct byte edits. Nothing moves until wmset is loaded.

**Right-drag** pans the map. The **mouse wheel** zooms around the pointer;
**middle-click** (pressing the wheel) resets zoom and recentres the map. The
**Reset view** button provides the same action without a working middle button.
**Map full screen** sits over the map's background at the upper left and fills
the CID tool area with the world map, hiding the filters, status text, tabs and
table. The button stays on the map; clicking it again or pressing Escape restores
the normal layout and previous table/map split. Pan and zoom are retained.
CID starts in the normal editor with the world map visible and no draw point
selected. Map fullscreen is off by default and is not saved. Loading files
or changing filters preserves an empty selection. With nothing selected, the
preview stays on the world map. Selecting a field point shows its field images
in the normal editor; the map fullscreen control belongs only to the world map.

**Locations** overlays named city/landmark references from the loaded wmset:
Section 30 supplies world coordinates and Section 31 supplies FF8-encoded names.
Labels use the same world projection as the terrain and follow pan/zoom. Duplicate
story records are merged; crowded labels appear as more room becomes available
when zooming. Hover over a location square to read its name. These are fixed
references, including the original Garden sites; they do not simulate moving
Gardens or phase-dependent accessibility. Unnamed locations are omitted. Closing
wmset removes the labels; missing or malformed optional location data does not
prevent draw-point editing. Locations, Reset view and fullscreen do not modify
files or add undo steps.

The control guide remains fixed on the unused background to the right, with Mesh
and the navigation/undo shortcuts. Panning, zooming, resetting, and filtering
never move a draw point or add an undo step. Drop targets are restricted to the
map area, so dragging over the guide cannot change a position.

**Ctrl+Z** undoes the last CID edit; **Ctrl+Shift+Z** or **Ctrl+Y** redoes it.
Each completed drag is one undo step, restoring its block and triangle together.
History also includes table edits, magic/refill/high-yield settings, group ranges,
phase search rules, and each CSV import as one step. Undo selects the affected
draw or tab and refreshes the map and editor values. Save indicators track the
last successful save independently for Hext and wmset; cancelling one output
keeps it unsaved. Saving preserves history; opening/reloading/closing a primary
EXE or wmset starts a new history to avoid restoring another file's data.
Read-only kernel/terrain loads and phase-view changes preserve history.

## Editing groups and phase availability

The **Groups and phases** tab edits two parts of the draw-point rules:

- **Group contents**: set the first and last Draw ID included in each group, or
  clear **Has members** to empty that group. Select a group to inspect its member
  IDs, spell names (when kernel.bin is loaded), default locations and phase list.
- **Phase searches**: choose up to four group searches per world phase, in order.
  Choose **None** to remove a search; later groups shift left. An empty row makes
  that phase scan no draw groups.

The original format has **five groups (0-4)**. A group is one contiguous range,
and ranges may overlap. There is no independent membership bit per draw point.
Changing a range preserves draw IDs, magic bytes and saved draw-status IDs.
Adding a sixth group would require changing the executable's format handling:
it reads the records-base pointer at header offset 40, directly after five ranges.
CID therefore exposes the five existing groups rather than inserting another
range into the records-base pointer.

The game searches groups in the specified order, and records in ascending ID
order within each group. The first record matching the player's block and
triangle wins. The tab reports distinct draw IDs sharing a trigger in the same
phase, identifying the ID that matches first. Reordering searches can change
which spell is obtained at that trigger.

Group-range edits mark **wmset** modified. Phase-search edits mark **Hext**
modified. Both immediately refresh the draw table's phase column, map filter
membership and the member preview. Opening files in either order works: the
phase searches come from the **loaded EXE**, including its existing custom rules.
Until an EXE is loaded, phase editing is disabled and the preview identifies its
use of the original OG rules. The Hext output includes all 20 loaded phase-table
bytes, preserving negative terminators and ignored trailing bytes in unchanged
rows; surrounding EXE data is not exported by this table. CSV continues to carry
only individual draw data and positions, not group ranges or phase rules.

## Story dependence is real; disc labels are only a guide

The **Phase info** icon in the top row, after the phase checkboxes, explains the story
transitions and lists the exact original JSM assignment sites. It is available
without loading game files. These explanations describe the original English
scripts; a mod that changes field scripts can change the transitions.

| Phase | When the original scripts assign it | Disc context |
| --- | --- | --- |
| 0 | Initial variant; no normal field script in the audit explicitly assigns 0 | Disc 1 and early Disc 2 |
| 1 | Missile Base finale, during Selphie's team's escape; both ending branches assign 1 | Disc 2 |
| 2 | After Balamb Garden's emergency steering movie, avoiding Balamb town; story progress is set to 570 | Disc 2, continuing into early Disc 3 |
| 3 | After the Esthar city-reveal sequence on the approach bridge beyond the Great Salt Lake; story progress is set to 1750 | Disc 3 |
| 4 | During the successful rescue of Rinoa in space, after the Lunar Cry; reasserted in the later Esthar air-station scene at story progress 3150 | Late Disc 3 and Disc 4 |

The six normal field-script writes to variable 266 were checked directly:

| Phase | Original field script | Absolute JSM byte offset of `POPM_B 266` |
| --- | --- | --- |
| 1 | `gmpark2`: `lastevent2_1::touchOn` | `0x1CD4` |
| 1 | `gmpark2`: `lastevent2_2::touchOn` | `0x2410` |
| 2 | `bgsido_8`: `dic::defalut` (original spelling) | `0x2284` |
| 3 | `ewbrdg1`: `Director::default` | `0x1AD0` |
| 4 | `ssspace2`: `director0::default` | `0xDBC` |
| 4 | `eaplane1`: `Director::default` | `0x648` |

Each assignment is immediately preceded by `PSHN_L <phase>`. These are offsets
inside the original English JSM files, not Hext addresses. The original `.sym`
files supply the entity/method names. The audit excludes `test*` fields and the
unused `bgmast_6` debug menu. The real-file regression test verifies every listed
assignment, its symbol, and that the list covers all non-debug writers to the
phase byte across the extracted field scripts. Reading scripts for this audit
does not modify them.

`WorldMap_DrawPointsParsing_wmset35` at VA `0x54F920` selects up to four ranges
from the wmset header using `WM_WorldPhase & 31`. This is a **story phase**, not
a world region or a direct disc-number check. The original English EXE's lookup
at VA `0xC76770` is:

| World phase | Range groups scanned |
| --- | --- |
| 0 | 0, 1 |
| 1 | 0, 2 |
| 2 | 0, 2, 3 |
| 3 | 0, 2, 3, 4 |
| 4 | 0, 2, 3, 4 |

CID reads each range's offsets from the loaded wmset and reads the phase table
from EXE file offset `0x876770` (20 bytes for five rows). The editor changes these
rules, without modifying the scripts that advance the saved phase. The saved
selector is field-script variable **266**, `WorldmapVariantIndex`, copied into
the runtime phase during world-map initialization. Phase numbers are **not disc
numbers**; there are five supported phases and four discs. Physical accessibility
(vehicles, barriers and terrain) is separate from being scanned by this lookup.

In the original `wmsetus.obj`, Draw ID 246 is scanned only in phase 0; ID 247
is scanned in phases 1-4. They have the same block and triangle, but their EXE
bytes give Blizzard and Cure respectively. IDs 248-249 begin in phase 2;
250-255 begin in phase 3. This resolves the guide discrepancy: Alcauld Plains
stays Blizzard into early Disc 2 and changes to Cure at the phase-1 assignment
in the Missile Base finale, rather than switching merely because Disc 2 starts.

## Inventory audit against the original game files

The EXE has 256 draw-data bytes (128 field slots and 128 world slots). The
original wmset has 128 world records: **127 are scanned** by the phase ranges;
the final slot, Draw ID 256, is outside every range. The two Alcauld variants
mean there are **126 distinct world triggers**, not 127 separate locations.

The islands contain **28 Heaven records (185-212)** and **33 Hell records
(213-245)**. Their shared blocks caused many markers to be drawn on top of each
other. Papastew's world table lists 28 Heaven and 32 Hell entries; its extra
field-map table also must not be counted as additional world positions. The game
has four Hell Flare records (215, 229, 236, 243), while that guide lists three.
CID already included the slots; the audit fixes their labels and makes overlaps
visible instead of inventing new records.

Corrected location references include:

- 129: Gaulg Mountains; 130: Raha Cape.
- **136: Yaulny Canyon, Fire at the railway bridge**, previously labelled unused.
- 166: Monterosa Plateau, Double, previously labelled unused.
- 213-214: Hell, previously labelled Heaven.
- 246: Alcauld Plains, previously labelled Hell.
- 248-250 and 254-256: shifted location labels corrected, including unused 256.

Changing a location label does not change game data. Every original world record's
triangle index resolves in the base `wmx.obj`. No-edit wmset saves are byte-exact;
position edits preserve the phase header, padding and every other section. Group
edits change only the selected range's eight header bytes.

References: [Papastew draw-point guide](https://www.papastew.co.uk/ff8draw),
[world-map wmset format](https://hobbitdur.github.io/FF8ModdingWiki/technical-reference/worldmap/worldmap-wmsetxx-file-format/),
[wmx terrain format](https://hobbitdur.github.io/FF8ModdingWiki/technical-reference/worldmap/worldmap-wmx-file-format/).
The runtime conclusions above were checked against the local English 2013
executable in IDA, rather than inferred from the guide image.

## The 3D world map in Blender

**World map to .glb** and **World map from .glb** (enabled once wmx.obj is loaded) export the terrain with its
textures and put an edited version back. The command line does the same with `cid export-world-glb` and
`cid import-world-glb`. `wmsetxx.obj` and `texl.obj` are taken next to `wmx.obj`.

**Export**: the whole map (about 60 MB), the segments around a place, or a list of segments. A segment is a square of
4 x 4 blocks and is always exported whole, as one object (`wmx_segment_264 Deling City`). The story states replace
segments of the base map by those the game shows while, for example, Balamb Garden still stands.

In Blender:

- Import with **Merge Vertices** ticked; without it every face is loose and moving a vertex tears the ground.
- 1 unit is 1 block (2048 units of the game), Z is up, and block x, y is the square X x to x+1, Y -y to -(y+1). Block
  edges are therefore at whole numbers. Do not move the objects.
- Keep the second UV map (`UVMap.001`): it holds the number of each polygon, which is how it gets back its place, its
  ground type and its flags. Nothing has to be ticked in the glTF export dialog.
- Delete the objects you do not change, they keep their original bytes. A face missing from an object that is there is
  a deleted face.
- To move a vertex on the edge of two segments, edit both objects at the same time (select both, then Tab).

**What each face becomes**

- An untouched block is not rewritten, so importing an unedited export gives back the same file.
- An edited face keeps its index, ground type and flags. Cut, copied and extruded faces inherit those of the face they
  come from. A face made from scratch takes those of the closest polygon, one with the same texture first.
- Texture: the material. `wmx_p13_02` is page 13, palette 2 of texl.obj, `wmx_sea_01` and `wmx_road_12` are the sea and
  road textures of wmset. Faces must use one of these names; you can create a missing one.
- Ground type and flags: add words to the name of a copy of the material. `wmx_p13_02 ground28` sets the ground type
  (the numbers the Landscape readout shows), `wmx_p13_02 flags80B1` the last two bytes of the polygon, in hexadecimal.
  The second one says who can go there: 80 on foot and by chocobo, 40 cars, 20 Balamb Garden, 10 the large ships.
- New faces take the index of deleted ones, then go at the end of their block. Draw points refer to a triangle by its
  index: when an edit changes the index of a triangle, the import says which draw points to correct.
- A moved or new vertex gets a normal (its light) computed from the faces around it.
- Some walls are two polygons on the same three corners, one per side, and Blender keeps only one of them when it merges
  the vertices. The import puts the other one back and moves it along; deleting the one you see deletes both.

**Refused, with the block and the place, and nothing is written**: more than 255 polygons, vertices or normals in a
block, more than 0x9000 bytes in a segment, a face that sticks out of its block (the game looks for the ground only in
the block under the player, so cut it along the edge), UVs outside the texture, an unknown material, a block without
any face.

**Warnings**: edge vertices moved in one block and not in the next one (a crack), a segment whose story version was not
changed, faces that look down, and blocks over 90 vertices, which the game draws with its routine for distant blocks.
