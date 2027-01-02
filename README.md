# FF8 Ultimate Editor

**Fujin — Battle effect editor** brings MAG sections, cinematic scripts, executable camera
tracks and validated embedded assets into one workspace. See the [Fujin workflow](docs/fujin-effects.md).

A collection of tools for modding **Final Fantasy VIII** (PC/Remaster), all bundled behind one
launcher: `FF8UltimateEditor.exe` (or `python main.py`). Pick a tool from the "Hobbit tools" dropdown
at the top of the window, or launch one of the external programs from the toolbar next to it.

Working on the **Cronos** mod? Tick the **Cronos** box after the **Extract .zzz** button: every tool then shows and edits the
files as that mod reads them (its tooltip lists what changes in each). It is one box for the whole editor, and it is
remembered. It changes how the files are read, not the files.

A command-line interface (`cli.py`) is also available for scripting text import/export without
opening the GUI (see [CLI](#cli) below).

The main window starts at up to 1200×640, reduced further to fit the available desktop with room for window borders and the taskbar. It can be enlarged, maximized, and shrunk again. Oversized editors and the header scroll independently, so all controls remain reachable on a 720p screen.

Make your choice!

## Tools made by HobbitDur

These are built into the app and selected from the "Hobbit tools" dropdown.

### Ifrit — monster / battle model editor (`c0m*.dat`)
All-in-one editor for monster and summon battle files, organized as tabs sharing one file toolbar:
- **AI** — decompiles and edits monster AI scripts (conditions/commands) as readable pseudo-code.
  **Variables** gives a name to the variables of the open monster, its own and the battle ones (the code shows
  `varA_DamageType`, `BattleVar100_Mode`), and a line can have a comment: `// ...` in the code (then Compile), or the
  Comment field of a row. Both are saved in `c0mXXX.ai-notes.json` next to the `.dat`, which they never change;
  keep the two files together.
- **Seq** — edits animation sequences (the byte-code that drives monster/summon animations).
- **3D** — views the monster's 3D model and animations (mesh/wireframe, playback speed, bone list), with glTF export.
- **Texture** / **Dynamic Texture** — edits the monster's textures and palette-animation (VRAM) effects.
- **Xlsx** — exports/imports monster stats to/from an Excel spreadsheet for easy bulk editing.
- **Cronos** (the editor's one box, in the header) — shows that mod's configuration instead of the game's: its AI definitions, and the spells and items
  its `kernel.bin` renames (`FF8GameData/kernelnames.py` reads those out of a kernel.bin; unticked, every name is
  the one the game ships).
- **Extract sections… / Apply sections…** — writes every section of the open file as its own editable file
  (`ai.md`, `anim_seq.xml`, `camera.xml`, `info_stat.xlsx`, `texture_00.tim`…) in a folder named after it, and applies
  section files back onto a file — you pick the files you want (selecting all of a folder works), the other sections stay
  as they are. That is how a mod keeps its changes next to the game files and re-applies them to a fresh `.dat`.
  The stats keep their spreadsheet format: `info_stat.xlsx` is this one monster in the workbook format of the Xlsx tab
  (stats and battle texts), so a workbook covering the whole game can be applied as a section file too.

<img src="Resources/screenshots/ifrit_3d.png" width="800"><br>
<img src="Resources/screenshots/ifrit_texture.png" width="800"><br>
<img src="Resources/screenshots/ifrit_ai.png" width="800">

### ShumiTranslator — text editor (all in-game text)
Edits every text string in the game (dialogue, menus, items, names, locations…), with CSV export/import for
bulk translation work.

<img src="Resources/screenshots/shumitranslator.png" width="800">

### TonberryShop — shop editor (`shop.bin`)
Edits which items each shop sells (Balamb, Dollet, Timber, Deling City…), and the per-slot "rare"
flag. (Item prices live in `price.bin` — see the Siren tool.)

<img src="Resources/screenshots/tonberryshop.png" width="800">

### CCGroup — Triple Triad card editor
Edits Triple Triad card values (ranks/elements) and which cards NPCs play with.

<img src="Resources/screenshots/ccgroup.png" width="800">

### Cid — draw point editor

Edits every draw point in the game (field and world map), including which spell/quantity/refill
rate it gives, and its position on the world map.

Load complementary `kernel.bin` for spell names (numeric IDs otherwise), and
`wmx.obj` for terrain-triangle marker positions. World markers move only by
dragging; a sibling `wmx.obj` is picked up automatically when wmset is loaded.
The compact horizontal **Phase** group combines any story phases and **No phase** for unused records (all checked by default);
the separate **Field** checkbox hides field rows. Numbered
markers count overlapping records; without terrain their block-centre positions are approximate.
Drag any marker directly; **Ctrl+Z** undoes edits and **Ctrl+Shift+Z / Ctrl+Y** redoes them.
**Mesh** shows the terrain triangles. **Locations** adds city/landmark references from wmset's names and coordinates.
The **Landscape** readout shows terrain type, area/region, block/triangle, height and slope under the pointer.
**Textures**, on by default when both files are loaded, uses the original terrain, sea and road textures from wmset with the wmx base mesh;
the preview builds in the background and is cached, with no game-data changes.
The default background is a clean textured map render, with no baked-in markers or location labels.
Right-drag pans; wheel-click or **Reset view** resets zoom and centres the map.
**Map full screen**, over the map's background at the upper left, fills the CID tool area; click again or press Escape to restore the editor.
CID starts in the normal editor with the world map visible and no draw point selected. Map fullscreen is off by default and is not saved. Field images stay in the normal editor.
The map's right-hand guide lists the controls.
The shared **Save** button writes EXE `.hext` data and/or world positions
in `wmsetxx.obj`, according to the edited data. The **Groups and phases** tab
edits the five draw-ID ranges
(wmset) and the ordered groups searched in each world story phase (Hext).
The **Phase info** icon beside the phase checkboxes explains the story transitions with verified script references.
**World map to .glb** exports the 3D world map (`wmx.obj`), or the part around a place, with its textures, to edit it
in Blender; **World map from .glb** puts the edited file back into `wmx.obj`.
See [CID files, map positions, world phases and the 3D world map](docs/Cid.md).

<img src="Resources/screenshots/draweditor.png" width="800">

### SolomonRing — Guardian Force editor (`kernel.bin`)
Edits GF data: general stats, learnable abilities, and character/GF junction compatibility.

<img src="Resources/screenshots/solomonring.png" width="800">

### PuPuCargo — item menu editor (`mitem.bin`)
Edits how items behave in menus (what they refine into, what they do when used, their parameters).

<img src="Resources/screenshots/pupucargo.png" width="800">

### Seed — field character model viewer
Views field character models and their animations (NPCs from `chara.one` and main characters from
`main_chr.fs`).

<img src="Resources/screenshots/seed.png" width="800">

### Pandemona — refine ability editor
Edits GF refine abilities: which items/cards convert into which magic, and in what quantity.

<img src="Resources/screenshots/pandemona.png" width="800">

### Alexander — battle stage viewer
Views and edits battle stage geometry/textures (`a0stgXXX.x` files from `battle.fs`). The **Camera** tab edits the stage's camera section (the intro cameras an encounter picks with its scene.out camera bytes): keyframes, slots and the camera script, in the same editor as Fujin, with a battle preview on the stage. The Script tab shows the script as **User-friendly** rows (each command and value picked from lists, jumps kept on their command, from `camera_script.json`) or as **Code**; its info button explains what the script does. **Import read-only** opens `scene.out` (each slot shows the encounters that start with it) and the monster / party models the preview stands. A camera that grows past its room moves the geometry after it: Save then also writes `a0stgNNN.hext` next to the stage, which gives FF8_EN.exe (English Steam exe, FFNx hext) the new geometry offset.

<img src="Resources/screenshots/alexander.png" width="800">

### Julia — sound editor
Edits the battle sound archive (`audio.fmt` / `audio.dat`), the main files on both tabs. **Import** opens the pair; **Import complementary** opens the side file `battle_actor_sounds.bin`. The **Actor sound IDs** tab shows seven world sound IDs per actor through c0m199, with a panel explaining the selected slot's category, offset, hardcoded starting archive sound and final archive index. **Play slot** previews it using the loaded archive. New tables preserve original sounds and leave added monster rows empty; copy an actor's row to reuse its sounds. The shared **Save** writes `audio.fmt` / `audio.dat` on Audio archive, and writes the BIN on Actor sound IDs (asking for a destination for a new file). Save the BIN in your mod's `direct/exe/` folder.

<img src="Resources/screenshots/julia.png" width="800">

Use **Audio output** to select your speakers or headphones for either Julia tab. The system default follows changes to the default output, and the device list updates when devices are connected or disconnected. The playback status shows the selected output, loading/completion, missing devices, and playback errors. Empty archive entries cannot be played. If a sound finishes but is inaudible, select your listening device explicitly and check the system volume mixer. Multimedia warnings and errors remain visible in the Python console.

### Siren — item price editor (`price.bin`)
Edits each item's buy price and sell price multiplier (the sell price the shop pays back is
`(buy price / 10) * sell multiplier / 2`, rounded down like the game does, 1 G at least). Ported from the original Siren tool.

With the **Cronos** box ticked, prices are read as Cronos's `ShopPriceStep5.hext` has the game do: buy prices in steps
of 5 G instead of 10, sell price `(buy price / 5) * sell multiplier / 40` (each point is 0.5 % of the buy price instead
of 5 %): a vanilla `price.bin` shows half its buy prices there.

### Adding items (FFNx AddMoreItems)
FFNx's AddMoreItems lets a mod add items 199-255 and gives the player 255 inventory slots
(English 2013 executable). Item ids are positions, so items are only added and removed at the end:
- **SolomonRing**: **+ Add entry** (on *Item Names* or *Battle Items*) adds the next item to both
  tabs. Its name and description are on *Item Names*. On *Battle Items* it stays greyed (a field
  item) until **Usable in battle** is switched on (199-254); its battle data is edited there.
  Saving warns about anything FFNx would refuse.
- **Kadowaki** (`mitem.bin`) and **Siren** (`price.bin`): **+ Add item** gives the new item its
  field use and price, up to item 255.
- Open the mod's `kernel.bin` as a complementary file and the new items are named and offered
  in Kadowaki, Siren, TonberryShop (shops), Junkshop (weapon upgrades), Shiva (refines), Quezacotl
  (starting inventory) and Hyne.
- **Hyne** shows 255 slots as soon as the kernel.bin it has open adds items, as FFNx does, and writes
  the block once one of slots 199-255 holds an item.

### Adding enemy attacks (FFNx AddMoreEnemyAttack)
FFNx's AddMoreEnemyAttack lets a mod add enemy attacks past the original 384 (ids 384-32767).
- **SolomonRing**: on *Enemy Attacks*, **+ Add entry** appends the next id as a copy of the selected
  attack; rename it and edit its data there. Only added attacks can be removed (the next ones move
  down an id).
- **Ifrit**: open the mod's `kernel.bin` as a complementary file, and the new attacks are offered in
  a monster's ability lists (type *Monster attack*) and in its AI.
- A *Hit count / name flag* without bit `0x80` shows no name, and a *Camera* of `0xFF` plays no
  opening shot: an enemy attack can be fully silent, which a monster's Magic cannot.

### Adding a magazine
A magazine is an item of type *Magazine* whose two parameters are its first and last page in
`mmag.bin`; reading a page unlocks what it names (a weapon remodel, a Zell Duel move, an Angelo move).
- **SolomonRing**, **Kadowaki**, **Siren**: add the item (see above), type *Magazine*, pages first-last.
- **Zone** (`mmag.bin` + `mngrp.bin`) makes the book itself, with a live preview (its text uses
  the menu font: open `sysfnt.TEX` and `sysfnt.tdw` as complementary files, else it is drawn as boxes):
  - **+ Add page** appends a page, a copy of the selected one; a magazine's pages are consecutive.
    Up to 256 pages; only the added ones can be removed.
  - Each text overlay's line is edited in place, and **New line** adds one to the book text at the
    next id (256 per section). The Item menu always reads the book text, whatever the page's text
    file index. A line shown by several pages changes on all of them.
  - **Page picture** picks the picture behind the page, by group and number; the line under it gives
    its mngrp slot, its `.TEX` and the other pages showing it. A picture added in Shiva (below) is
    under the group *Any slot*, its number being its slot.
  - The text file, the page picture and the overlay ids are picked from lists: the pictures the
    category reaches, the sprites with their size (the size a picture has on the page: sprites are
    drawn 1:1, their rectangles are edited in Shiva, *Sprites*), the book text lines with their start.
  - Save writes `mmag.bin`, and `mngrp.bin` only when a book text line changed. Zone, Shiva and
    ShumiTranslator each edit their own copy of `mngrp.bin`: after saving it in one, Reload in the
    others before editing there, or their save overwrites it.
- **Shiva** (`mngrp.bin`), *Magazine pictures*, edits the pictures themselves (256x192):
  - **Replace from PNG...** changes an existing one. The game alone shows 30 pictures, the menu
    textures `mag00-19.TEX` and `mc00-09.TEX`, picked by the page's mngrp slot. Every page on that
    slot, the game's own included, shows the new picture.
  - **+ Add new picture** makes a new one, in the next free mngrp slot after the last one used
    (206-255). It starts grey: set its image with **Replace from PNG...**. In game it needs an FFNx
    build with [FFNx#1111](https://github.com/julianxhokaxhiu/FFNx/pull/1111) (merged on 2026-11-27).
  - Save writes the picture in `mngrp.bin` and its `.TEX` next to it (`magNNN.TEX`, NNN the slot, for
    an added one). A Junction VIII mod ships an added picture's `.TEX` in its `direct/menu/` folder.
  - Pages that crop a picture differently use new sprites (*Sprites* tab).
- **ShumiTranslator** also edits the book text (**+ Add entry** on *Book text*).

### Nida — SeeD written test editor (`mngrp.bin`)
Edits the 30 SeeD written tests (tutorial menu): the question texts, the expected answer of each
question, and the selectable choices (cursor stops) — the engine counts the stops at display time,
so a question can offer more than the standard YES/NO. Also edits the shared exam UI text. A live
in-game preview (using the real FF8 font widths from `sysfnt.tdw`) shows how each question lays out
and flags text that would overflow the vanilla window. Excel/CSV export/import for bulk editing.

### Chocoboy — world map script editor (`wmsetxx.obj`)
Edits the world map's own event bytecode, which is where every world-map side quest lives (the UFO,
the Obel Lake rock, Chocobo forests, the train stations, boarding the Ragnarok) along with the field
warps, forced battles and item rewards it triggers. Four script sections are shown side by side with
the pseudo-code the game actually walks (an IF / THEN / ELSE tree), and each instruction is edited as
an opcode and its parameters.

The hard part of these scripts is that the parameters are bare numbers, so every one the tool can
resolve is spelled out next to it: the dialog a `SHOW_TEXT_BOX` opens, the item an `ADD_ITEM` hands
out, the buttons a `CHECK_BUTTON_INPUT` mask stands for, where an `ADD_ENTITY` puts what it spawns,
and which instruction of which script a `GOTO` lands on. Selecting a line also lists everywhere else
in the file that touches the same save flag, script variable, dialog or message window — which for a
side quest spread over a dozen scripts is the only way to see the whole of it.

Each line of the script list says what its script does ("gives Three Stars", "warps to rgcock4",
"sets flag 61"), and Ctrl+F searches those, so finding the script behind a side quest takes a few
letters rather than opening all 92. Opening `wm2field.tbl` and `field/mapdata/maplist` alongside
(both read-only, both found by "Open folder") is what turns a warp's entrance number into the field
it lands on, with the spawn position and facing. Whole scripts can be added, duplicated, removed
and reordered —
which matters, because in sections 7 and 11 the first script whose conditions pass is the one that
runs, so the order of the table decides the answer.

Double-clicking a `GOTO` follows it; double-clicking a cross-reference line goes to that
instruction. "Check section" looks for what would actually break the game — a jump to nowhere, a
script not ending on `RETURN`, a branch whose conditions can pass with no actions to run — and
reports nothing on the untouched game file. Ctrl+Z / Ctrl+Shift+Z undo and redo, including a whole
text import.

A whole section can be written out as a text file, annotated and edited in any editor, and read back
in. Jump targets are written as labels there rather than byte offsets, so instructions can be
inserted, deleted, and whole scripts added or removed, and the jumps still land where they were
meant to. Editing in the table does the same fix-ups in place. The dialog texts and location names
the scripts show are on a second tab, each listed with the scripts that open it.

### JumboCactuar — encounter editor (`scene.out`)
Python port of Nihil's [Jumbo Cactuar](https://github.com/Nihil-1/JumboCactuar). Edits the 1024
encounters of `scene.out`: the battle stage (with a picture of it, by Maki), the battle flags (no
escape, surprise/back attack, timer, no EXP...), the two intro cameras and the 8 enemy slots
(monster, level, position, enabled / targetable / visible / loaded). The C / P buttons copy one part
of an encounter and paste it into another (or one enemy slot into another slot), and several slots
can be copied at once. The encounter list says each encounter's stage and enemies, and Ctrl+F finds
every encounter with a given monster. Revert an encounter, undo/redo, drop a `.out` file to open it.

The **battle preview** shows the encounter as the battle sets it up: the battle stage, the enemies
on their slots playing their idle animation, and the party's places. It follows every edit live.
Each intro camera has a ▶ Preview button that films the encounter with the camera the battle starts
with (the main or the secondary one, picked 50/50; set = the stage's camera animation set, anim =
the animation in it). The monsters, party and stages it draws are side files, opened with Import
read-only (`c0m###.dat`, characters `d?c###.dat` with their weapons `d?w###.dat`, `a0stg###.x`,
several at once) or Open folder on the `battle` folder; the party picks a character and a weapon per
place of the 3-member formation. A monster or party member not opened is a post on the ground.

### Gunblade — Squall's R1 timing editor (anim sets, `d0w*.dat`)
When R1 gives Squall a critical hit, seen and moved per hit, on vanilla data: for his Attack (his
weapon files `d0w000`-`d0w006`, sequence 13) and every Renzokuken (its battle anim set, read from the
FF8 exe or an FFNx `effect_NNN.animset`).

<img src="Resources/screenshots/gunblade.png" width="800">

**Files.** "Choose the folder of the game files" finds and opens everything the tool uses under a folder
of extracted files; the **Files** button lists the nine kinds, what each one shows, which are opened, and
opens one alone. Only the exe (or a set) or a gunblade is needed; the others add the 3D view (`d0c000.dat`),
the encounters (`scene.out`, `c0mNNN.dat`), the trigger bar's sprites (`icon.sp1` with `icon.TEX`), the
sounds (`audio.fmt` with `audio.dat`) and the Game view (the `magic` folder, `a8def.tim`).

**Moving a window.** Each R1 window lasts 27/60 s and is critical in its last 200 ms. Drag it on the
timeline, use its "Moved" box (frames from the file's place, 67 ms each) or Shift + Left / Right: only that
window moves, as far as it can go, and the reason it stops is written under the table. A dashed outline keeps
the file's place. **Align to swing** puts the critical part on the gunblade's swing (it starts a frame before
the blade stops), for one hit or all. A window that closes late takes critical time from the next hit (the
game waits for one hit at a time): what is lost is red and said. Ctrl+Z / Ctrl+Y undo and redo every change,
"Back to file" too. The damage number follows the window by default (the HP themselves always drop 2 frames
after the window closes, whatever this byte says), so it shows after the hit is applied:
a Renzokuken's `C1 nn` (a frame of the playing animation) keeps vanilla's distance to the close, down to one
frame when the animation ends (past its last frame the damage would never show, so the window goes no later
unless Follow is unticked); an Attack's `B9 nn` (a pause, so the whole action's length) changes only when the
number would otherwise show before the window closes, and goes back to the file's value with the window.

**Playing it.** Play (or Space) runs the action at full, half or quarter speed and you press R1 (the R key):
each press says what it did, read the way the game reads it - critical (1.5 times the damage), too early (the
hit is spoiled) or not counted. The 3D view follows Squall and the enemy he attacks (drag to turn, the wheel
zooms; "Follow camera" turns it off) with the R1 window drawn over it, and a Renzokuken's trigger bar as the
game draws it. Pick the encounter under the table: Squall runs as far as the game makes him (the distance less
both models' radii), the enemy plays the reaction the game asks for, the damage numbers show (a sample value,
not the formula) and the cut and hit effect are drawn at the game's times (a drawing, not the game's
particles). The sounds play at full speed, their waveforms under the timeline. Note: the game shows
"Trigger!" about 130 ms before a press can be critical.

**3D | Game** switches to the action as the game draws it: Fujin's effect recorder runs the game's own code
on the opened exe, with the shown set or weapon file (unsaved edits too) and encounter, recorded again after
each edit (about 1.5 s). The Attack, which is no effect, is recorded as its sequence alone (the recorder's
`seqonly=1`).

**What is written.** The game builds the windows from the frame counts of the animation list of the action's
AB command (one group per hit): the list is written again with ids whose frame counts give the new position,
the animations that play stay the same. When a set's animations cannot count a position, a 1-frame animation
that is never played is added to it (and taken away when the windows are back). Save writes only the
sequences: a weapon file keeps every other byte, a set is saved as an `.animset` for FFNx's `direct/exe/`
folder. The exe is never written.

## Other tools made by other modders (launched from the toolbar)

These are external, standalone programs. The launcher can check for and download updates for them
automatically (see the update button in the toolbar).

- **IfritGui** — the original Ifrit tool for editing monster stats.

  <img src="Resources/screenshots/ifritgui.png" width="800">

- **Siren** — `price.bin` editor (shop/item prices). Now also built in (see the Siren tool above);
  the standalone launcher is kept for reference.

  <img src="Resources/screenshots/siren_external.png" width="800">

- **Doomtrain** — `kernel.bin` editor (general game/battle data).

  <img src="Resources/screenshots/doomtrain_1.png" width="30%"></img> <img src="Resources/screenshots/doomtrain_2.png" width="30%"></img> <img src="Resources/screenshots/doomtrain_3.png" width="30%"></img>

- **Junkshop** — `mwepon.bin` editor (Junk Shop weapon upgrades: price and recipe). Up to 2,550 G; with the
  **Cronos** box ticked, up to 655,350 G (Cronos's `JunkShopPrice16.hext`: byte 2 of a record is the price's high byte).

  <img src="Resources/screenshots/junkshop.png"></img>

- **Quezacotl** — `init.out` editor (new-game starting data).

  <img src="Resources/screenshots/quezacotl.png" width="800">

- **Deling** — archive editor (browse/extract/repack the game's `.fs`/`.fi`/`.fl` archives).
- **Hyne** — save file editor: G-Forces, characters, config, items, Triple Triad (cards, Cronos's new ones
  with its cards.csv, rare card locations, region rules, Queen of Cards and CC Group quests), story progress, field party and
  position, battle counts, shops, draw points, world map quests, Chocobo World, load screen, names and
  the field variables the game really uses, with what each one means (the **Cronos** box adds the mod's own).
  It follows FFNx's extensions: items 199-255, abilities up to 254, added spells, and the magic and
  scan lists FFNx moves into field variables.
- **VincentTim** — command-line texture converter for FF7/FF8 `.tim`/`.tex` files (see its own
  [README](ExternalTools/VincentTim/README.md)).

## CLI

`cli.py` exposes GUI features as scriptable commands, useful for batch processing, translation
work, or CI pipelines without opening any window. Every tool runs headless (no Qt window) and
edits the same files as its GUI counterpart.

```
python cli.py <tool> <command> [options]
```

- `python cli.py --help` lists every tool.
- `python cli.py <tool> --help` lists a tool's commands and their options.

Run it from the repo root (with the project's virtualenv active). The tools that need the game's
reference data load it automatically from `FF8GameData/`.

### Conventions

- **CSV** exports use `|` as the delimiter; imports auto-detect `|`, `;` or `,`, so a file edited
  in Excel still re-imports cleanly. The `shumi-translator` and `cid` CSV formats match what the
  GUIs produce, so files are interchangeable between CLI and GUI.
- **`--output`/`-o` is optional** on most in-place editors: omit it to overwrite the input file,
  or give a path to write a copy. Import commands only touch the fields you changed, and a no-edit
  round-trip reproduces the original file byte-for-byte (except `kernel.bin`, whose text offsets
  are recomputed, and `init.out`, which is grown to its full size so every item slot is editable —
  both matching the GUI's own save behaviour).

### Available tools

| Tool | Edits | Commands |
| --- | --- | --- |
| `shumi-translator` | all in-game text (`kernel.bin`, `mngrp.bin`, `namedic.bin`, `areames.dc1` location names, `pet_exp.msg` Angelo's moves, field/world/battle, exe) | `export-csv`, `import-csv`, `export-all`, `export-all-{field,battle,kernel,namedic,areames,petexp,mngrp,exe,world}`, `compress`, `uncompress` |
| `ifrit` | monster/summon `c0m*.dat` (stats, model, animation seq) | `export-xlsx`, `import-xlsx`, `export-gltf`, `import-gltf`, `export-seq-xml`, `import-seq-xml`, `export-sections`, `apply-sections` |
| `ifrit-ai` | monster AI scripts in `c0m*.dat` | `export-md`, `compile-md` |
| `solomon-ring` | `kernel.bin` (all data sections, field-level) | `list-sections`, `list-fields`, `get`, `set`, `export-csv`, `import-csv` |
| `tonberry-shop` | shop inventories (`shop.bin`) | `export-csv`, `import-csv` |
| `siren` | item prices (`price.bin`) | `export-csv`, `import-csv`, `set-price` (`--cronos`: Cronos's price steps) |
| `junkshop` | weapon-upgrade recipes (`mwepon.bin`) | `export-csv`, `import-csv` (`--cronos`: 16-bit prices) |
| `pupu-cargo` | item menu behaviour (`mitem.bin`) | `export-csv`, `import-csv` |
| `pandemona` | GF refine formulas (`mngrp.bin`) | `export-csv`, `import-csv` |
| `nida` | SeeD written tests (`mngrp.bin`) | `show`, `export-csv`, `import-csv`, `set-answer` |
| `quezacotl` | new-game starting data (`init.out`) | `export-json`, `import-json` |
| `ccgroup` | Triple Triad NPC card players (field `.jsm`) | `list`, `export-csv`, `import-csv`, `set-param` |
| `cid` | draw points (exe `.hext` + world positions in `wmset`), 3D world map (`wmx.obj`) | `export-csv`, `import-csv`, `list-places`, `export-world-glb`, `import-world-glb` |
| `julia` | battle sounds (`audio.fmt` / `audio.dat`) | `list`, `export-wav`, `export-all`, `replace` |
| `alexander` | battle stages (`a0stgXXX.x`) | `export-glb`, `import-glb` |
| `seed` | field model containers (`chara.one`) | `list-models` |
| `jumbo-cactuar` | encounters (`scene.out`) | `list`, `show`, `export-csv`, `import-csv`, `copy` |
| `jp-font-builder` | JP font atlas for the ILP-JP mod | `build`, `decode` |

### Examples

Text (translation workflow):

```
python cli.py shumi-translator export-csv --input kernel.bin --output kernel.csv
python cli.py shumi-translator import-csv --input kernel.bin --csv kernel.csv
python cli.py shumi-translator compress   --input kernel.bin --output kernel_compressed.bin
python cli.py shumi-translator export-all  --input-dir game_lang --output-dir csv_out
```

Binary editors (CSV round-trip, `--output` optional):

```
python cli.py tonberry-shop export-csv --input shop.bin   --output shops.csv
python cli.py tonberry-shop import-csv --input shop.bin   --csv shops.csv --output shops_new.bin
python cli.py siren         set-price  --input price.bin  --item-id 24 --buy-price 3000
python cli.py junkshop      export-csv --input mwepon.bin --output weapons.csv
python cli.py pupu-cargo    export-csv --input mitem.bin  --output items.csv
python cli.py pandemona     export-csv --input mngrp.bin  --output refine.csv
python cli.py nida          show       --input mngrp.bin  --test 1
python cli.py nida          set-answer --input mngrp.bin  --test 5 --question 3 --answer 1
```

kernel.bin field editing (addressed by section → entry → field):

```
python cli.py solomon-ring list-sections
python cli.py solomon-ring list-fields --section 2
python cli.py solomon-ring get --input kernel.bin --section 2 --entry 1
python cli.py solomon-ring set --input kernel.bin --section 2 --entry 1 --field spell_power --value 99
python cli.py solomon-ring export-csv --input kernel.bin --section 2 --output magic.csv
```

New-game data as JSON:

```
python cli.py quezacotl export-json --input init.out --output init.json
python cli.py quezacotl import-json --input init.out --json init.json
```

NPC card players (a literal value, or `var:N` to read a savemap variable):

```
python cli.py ccgroup list       --folder extracted_files/field/mapdata
python cli.py ccgroup export-csv  --folder extracted_files/field/mapdata --output players.csv
python cli.py ccgroup import-csv  --folder extracted_files/field/mapdata --csv players.csv
python cli.py ccgroup set-param   --jsm bghall_1.jsm --player 0 --param rare-chance --value 99
```

Draw points (exe byte + world map position):

```
python cli.py cid export-csv --exe FF8_EN.exe --wmset wmset.obj --output draws.csv
python cli.py cid import-csv --csv draws.csv --exe FF8_EN.exe --wmset wmset.obj \
    --output-hext draw.hext --output-wmset wmset_new.obj
```

3D models and sound:

```
python cli.py ifrit     export-gltf --input c0m071.dat --output c0m071.glb
python cli.py ifrit     export-xlsx --input extracted_files/battle --output monsters.xlsx
python cli.py alexander export-glb  --input a0stg001.x --output stage.glb
python cli.py cid export-world-glb --wmx world/dat/wmx.obj --around "Deling City" --radius 6 --output deling.glb
python cli.py cid import-world-glb --wmx world/dat/wmx.obj --glb deling_edited.glb --output wmx_new.obj
python cli.py julia      export-wav  --fmt audio.fmt --index 1 --output sound.wav
python cli.py julia      replace     --fmt audio.fmt --index 1 --wav new.wav
```

# Donate
You can help me releasing those tools on my [Patreon](https://www.patreon.com/c/hobbitmods)
