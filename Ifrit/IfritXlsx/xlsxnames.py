"""Refresh the spells, items and enemy attacks a monster xlsx offers, in place.

The workbook writes every one of them as "<id>:<name>" (43:Death, 144:Arctic Wind...) and reads
back only the id, so a name is what a modder sees, never what a value means. When a mod renames
things in its kernel.bin, the workbook it edits keeps showing the old names until they are
refreshed here.

The file is patched rather than re-written: a monster workbook holds a stat chart per monster and
a drop-down per name column, and a spreadsheet library that reads and saves it loses them. An xlsx
is a zip of xml files, and those texts all live in one of them (xl/sharedStrings.xml), so that
single entry is rewritten and every other one is copied across untouched.

A text is only renamed when "<id>:<name>" says one thing: the same id exists in each list, so
"43:Death" is a spell only because no item and no enemy attack with id 43 is called Death either.
The rest is reported, never guessed.

A mod can also ADD spells to its kernel.bin, and then the workbook offers fewer than there are:
grow_list_in_workbook writes the missing ones where they are picked from and stretches the
drop-downs to reach them.
"""
import pathlib
import re
import shutil
import zipfile
from xml.sax.saxutils import escape, unescape

from FF8GameData.monsterdata import AIData
from Ifrit.IfritXlsx.xlsxmanager import (COL_MISC, REF_DATA_SHEET_TITLE, REF_DATA_COL_ABILITIES,
                                         REF_DATA_COL_ABILITIES_TYPE, REF_DATA_COL_ITEM, REF_DATA_COL_MAGIC,
                                         ROW_BYTE_FLAG)

TEXT_PATTERN = re.compile(r"(<t[^>]*>)([^<]*)(</t>)")
SHARED_STRINGS = "xl/sharedStrings.xml"

# Where a list of names is offered in the ref_data sheet, which is what every drop-down points at.
REF_DATA_COLUMN = {
    "magic": REF_DATA_COL_MAGIC,
    "item": REF_DATA_COL_ITEM,
    "enemy_ability": REF_DATA_COL_ABILITIES,
    "ability_type": REF_DATA_COL_ABILITIES_TYPE,
}


def _replace_workbook(xlsx_file, entries, files):
    """Write the patched workbook over the old one, through a file next to it: a failure half way
    then leaves the original where it was. A workbook open in Excel cannot be replaced, and saying
    so is more use than the error Windows gives."""
    temporary_file = str(xlsx_file) + ".patching"
    with zipfile.ZipFile(temporary_file, "w", zipfile.ZIP_DEFLATED) as new_workbook:
        for info, _ in entries:
            new_workbook.writestr(info, files[info.filename], compress_type=info.compress_type)
    try:
        shutil.move(temporary_file, xlsx_file)
    except PermissionError as error:
        pathlib.Path(temporary_file).unlink(missing_ok=True)
        raise PermissionError(f"{xlsx_file} cannot be written to - it is open in Excel or "
                              f"LibreOffice. Close it and run this again.") from error


def name_renames(old_names: dict, new_names: dict) -> dict:
    """The {shown text: new shown text} the workbook needs, from two {list: {id: name}} maps.

    A text several lists could have written is left out: it is returned on its own by
    ambiguous_renames() so the caller can say what it skipped."""
    renames = {}
    for text, targets in _by_text(old_names, new_names).items():
        if len(set(targets.values())) == 1:
            renames[text] = next(iter(targets.values()))
    return renames


def ambiguous_renames(old_names: dict, new_names: dict) -> dict:
    """The texts two lists write the same way and rename differently, as {text: {list: new text}}."""
    return {text: targets for text, targets in _by_text(old_names, new_names).items()
            if len(set(targets.values())) > 1}


def _by_text(old_names: dict, new_names: dict) -> dict:
    """{shown text: {list name: new shown text}} for every id whose name changed."""
    by_text = {}
    for list_name, names in new_names.items():
        for id_, new_name in names.items():
            old_name = old_names.get(list_name, {}).get(id_)
            if old_name is None or old_name == new_name:
                continue
            by_text.setdefault(f"{id_}:{old_name}", {})[list_name] = f"{id_}:{new_name}"
    return by_text


def offered_by_several_lists(xlsx_file, texts) -> dict:
    """Which of `texts` more than one ref_data column offers, as {text: [column titles]}.

    A text is stored once in the workbook and every cell showing it points at that one copy, so it
    cannot be renamed for one list and kept for another: "255:Immune" is both the card a monster
    never gives and, in the vanilla names, item 255. A mod naming item 255 must not relabel the
    cards."""
    with zipfile.ZipFile(xlsx_file) as workbook:
        sheet_path = _ref_data_path(workbook)
        if sheet_path is None or SHARED_STRINGS not in workbook.namelist():
            return {}
        sheet = workbook.read(sheet_path).decode("utf8")
        shared = workbook.read(SHARED_STRINGS).decode("utf8")
    table = [unescape(match.group(2)) for match in TEXT_PATTERN.finditer(shared)]
    titles = {}
    columns = {}
    for letter in COLUMN_LETTERS:
        column_texts = _column_texts(sheet, shared, letter)
        if not column_texts:
            continue
        title = re.search(rf"<c r=\"{letter}1\"[^>]*t=\"s\"[^>]*><v>(\d+)</v>", sheet)
        titles[letter] = table[int(title.group(1))] if title else letter
        for text in set(column_texts):
            columns.setdefault(text, []).append(letter)
    return {text: [titles[letter] for letter in columns[text]]
            for text in texts if len(columns.get(text, ())) > 1}


def rename_in_workbook(xlsx_file, renames: dict) -> dict:
    """Apply {shown text: new shown text} to a workbook, in place. Returns what it replaced, as
    {shown text: how many times}. The file is left untouched when nothing matches.

    A text two ref_data lists offer is left alone (see offered_by_several_lists): renaming it would
    rename it in both."""
    shared_texts = offered_by_several_lists(xlsx_file, renames) if renames else {}
    renames = {text: new for text, new in renames.items() if text not in shared_texts}
    if not renames:
        return {}
    with zipfile.ZipFile(xlsx_file) as workbook:
        if SHARED_STRINGS not in workbook.namelist():
            return {}
        entries = [(info, workbook.read(info.filename)) for info in workbook.infolist()]

    replaced = {}

    def rename(match):
        text = unescape(match.group(2))
        if text not in renames:
            return match.group(0)
        replaced[text] = replaced.get(text, 0) + 1
        return match.group(1) + escape(renames[text]) + match.group(3)

    patched = []
    for info, content in entries:
        if info.filename == SHARED_STRINGS:
            content = TEXT_PATTERN.sub(rename, content.decode("utf8")).encode("utf8")
        patched.append((info, content))
    if not replaced:
        return {}

    _replace_workbook(xlsx_file, patched, {info.filename: content for info, content in patched})
    return replaced


# ---------------------------------------------------------------------------------------------
# Offering MORE names than the workbook was written with
# ---------------------------------------------------------------------------------------------
#
# A mod can add spells to its kernel.bin, and a workbook written before that offers the list as it
# was. The names are chosen from a column of the ref_data sheet, so making more of them available
# is: write the missing ones in that column, and stretch the drop-down of every monster sheet to
# the rows they landed on.

COLUMN_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
CELL_PATTERN = re.compile(r"<c r=\"([A-Z]+)(\d+)\"(?:\s[^>]*)?(?:/>|>.*?</c>)", re.S)
ROW_PATTERN = re.compile(r"<row r=\"(\d+)\"[^>]*(?:/>|>.*?</row>)", re.S)


def column_letter(column_index: int) -> str:
    return COLUMN_LETTERS[column_index]   # The ref_data sheet is seven columns wide


def list_length_in_workbook(xlsx_file, list_name: str) -> int:
    """How many names that list offers in this workbook today."""
    with zipfile.ZipFile(xlsx_file) as workbook:
        sheet_path = _ref_data_path(workbook)
        if sheet_path is None:
            return 0
        sheet = workbook.read(sheet_path).decode("utf8")
    letter = column_letter(REF_DATA_COLUMN[list_name])
    rows = {int(row) for column, row in
            ((match.group(1), match.group(2)) for match in CELL_PATTERN.finditer(sheet)) if column == letter}
    length = 0
    while length + 2 in rows:   # Row 1 is the title, the names run from row 2 without a gap
        length += 1
    return length


def grow_list_in_workbook(xlsx_file, list_name: str, texts: list) -> int:
    """Offer `texts` (the whole list, as "<id>:<name>") where the workbook offers fewer of them.

    Returns how many were added. The ones already there are left alone - they are renamed by
    rename_in_workbook, which is a different question from how long the list is.

    What is missing is found by id, not by how long the list is: a list is not always 0, 1, 2...
    without a gap. The items stop at 198 and then name 255 ("Immune"), so a mod adding items
    199-255 (FFNx's AddMoreItems) lands in the middle of it. The column is written again in id
    order, the new names where their id puts them. That changes nothing a monster sheet holds: its
    cells hold the text "<id>:<name>" itself, never which row of ref_data it came from.

    A workbook grown by position before this (199 left out, 255 offered twice) is put right the
    same way: the id that was missing is added, and the one offered twice is kept once."""
    letter = column_letter(REF_DATA_COLUMN[list_name])
    with zipfile.ZipFile(xlsx_file) as workbook:
        sheet_path = _ref_data_path(workbook)
        if sheet_path is None:
            return 0
        entries = [(info, workbook.read(info.filename)) for info in workbook.infolist()]
    files = {info.filename: content for info, content in entries}
    sheet = files[sheet_path].decode("utf8")
    shared = files[SHARED_STRINGS].decode("utf8")

    current = _column_texts(sheet, shared, letter)
    offered = {}
    for text in current:
        id_ = _text_id(text)
        if id_ is not None:
            offered.setdefault(id_, text)   # One shown twice is kept once, as it is shown first
    added = 0
    for text in texts:
        id_ = _text_id(text)
        if id_ is not None and id_ not in offered:
            offered[id_] = text
            added += 1
    column = [offered[id_] for id_ in sorted(offered)]
    if column == current:
        return 0

    shared, indexes = _shared_strings(shared, column)
    files[SHARED_STRINGS] = shared.encode("utf8")
    files[sheet_path] = _write_column(sheet, letter, 2, indexes).encode("utf8")

    # The drop-downs name the rows they read: every one of them now reaches the last of them.
    # Their first row is $2 in a workbook written today, a relative 2 in an older one.
    last_row = 1 + len(column)
    range_pattern = re.compile(rf"({re.escape(REF_DATA_SHEET_TITLE)}!\${letter}\$?\d*:\${letter}\$)(\d+)")
    for name in list(files):
        if name.startswith("xl/worksheets/sheet") and name != sheet_path:
            text = files[name].decode("utf8")
            grown = range_pattern.sub(lambda match: match.group(1) + str(last_row), text)
            if grown != text:
                files[name] = grown.encode("utf8")

    _replace_workbook(xlsx_file, entries, files)
    return added


def _text_id(text: str):
    """The id in front of "<id>:<name>", or None for a text that has none."""
    head = text.split(":", 1)[0]
    return int(head) if ":" in text and head.isdigit() else None


def _column_texts(sheet: str, shared: str, letter: str) -> list:
    """The texts a ref_data column offers, row by row from row 2 (row 1 is its title)."""
    table = [unescape(match.group(2)) for match in TEXT_PATTERN.finditer(shared)]
    by_row = {}
    for match in CELL_PATTERN.finditer(sheet):
        if match.group(1) != letter or int(match.group(2)) < 2 or 't="s"' not in match.group(0):
            continue
        index = re.search(r"<v>(\d+)</v>", match.group(0))
        if index:
            by_row[int(match.group(2))] = table[int(index.group(1))]
    return [by_row[row] for row in sorted(by_row)]


def _ref_data_path(workbook) -> str:
    """The zip entry holding the ref_data sheet: the workbook names its sheets and points at them
    through its relationships, and neither order matches the file names."""
    book = workbook.read("xl/workbook.xml").decode("utf8")
    match = re.search(rf"<sheet name=\"{REF_DATA_SHEET_TITLE}\"[^>]*r:id=\"(rId\d+)\"", book)
    if not match:
        return None
    relationships = workbook.read("xl/_rels/workbook.xml.rels").decode("utf8")
    target = re.search(rf"Id=\"{match.group(1)}\"[^>]*Target=\"([^\"]+)\"", relationships)
    return "xl/" + target.group(1) if target else None


def _shared_strings(shared: str, texts: list) -> tuple:
    """Add `texts` to the workbook's table of texts (the ones already in it are reused), and give
    back their places in it - a cell holds the place, not the text."""
    places = {unescape(match.group(2)): index
              for index, match in enumerate(TEXT_PATTERN.finditer(shared))}
    added = [text for text in texts if text not in places]
    count = len(places)
    new_entries = ""
    for text in added:
        places[text] = count
        new_entries += f"<si><t>{escape(text)}</t></si>"
        count += 1
    if added:
        shared = shared.replace("</sst>", new_entries + "</sst>")
        shared = re.sub(r"count=\"\d+\" uniqueCount=\"\d+\"",
                        lambda match: f"count=\"{count}\" uniqueCount=\"{count}\"", shared, count=1)
    return shared, [places[text] for text in texts]


def _write_column(sheet: str, letter: str, first_row: int, indexes: list) -> str:
    """Make `letter` hold one text per row from `first_row` down, and nothing below them: a cell
    already there is replaced, one past the last text is removed. The cells of a row stay in
    column order (a spreadsheet reads them as they come).

    A list longer than any column of the sheet (the enemy attacks, once a mod adds some past the
    last row ref_data was written with) needs rows the sheet does not have: they are added, in
    row order, and the sheet's dimension grown to take them in."""
    style = _column_style(sheet, letter)
    column = COLUMN_LETTERS.index(letter)
    sheet = _add_rows(sheet, range(first_row, first_row + len(indexes)))

    def write_row(match):
        row_xml = match.group(0)
        row_number = int(match.group(1))
        place = row_number - first_row
        if place < 0:
            return row_xml
        row_xml = re.sub(rf"<c r=\"{letter}{row_number}\"(?:\s[^>]*)?(?:/>|>.*?</c>)", "", row_xml,
                         count=1, flags=re.S)
        if place >= len(indexes):
            return row_xml
        cell = f"<c r=\"{letter}{row_number}\"{style} t=\"s\"><v>{indexes[place]}</v></c>"
        following = [name for name, _ in CELL_PATTERN.findall(row_xml) if COLUMN_LETTERS.index(name) > column]
        if following:
            return row_xml.replace(f"<c r=\"{following[0]}{row_number}\"", cell + f"<c r=\"{following[0]}{row_number}\"", 1)
        return row_xml.replace("</row>", cell + "</row>")

    return ROW_PATTERN.sub(write_row, sheet)


def _add_rows(sheet: str, wanted_rows) -> str:
    """Give the sheet an empty <row> for each of `wanted_rows` it lacks, each before the first row
    numbered past it (a spreadsheet reads the rows in order), and stretch its <dimension>."""
    existing = {int(row) for row in ROW_PATTERN.findall(sheet)}
    missing = sorted(set(wanted_rows) - existing)
    if not missing:
        return sheet
    if "<sheetData/>" in sheet:
        sheet = sheet.replace("<sheetData/>", "<sheetData></sheetData>", 1)
    rows = [(int(match.group(1)), match.start()) for match in ROW_PATTERN.finditer(sheet)]
    end = sheet.index("</sheetData>")
    inserts = {}
    for row in missing:
        position = next((start for number, start in rows if number > row), end)
        inserts.setdefault(position, []).append(f"<row r=\"{row}\"></row>")
    for position in sorted(inserts, reverse=True):
        sheet = sheet[:position] + "".join(inserts[position]) + sheet[position:]

    last_row = max(missing[-1], max(existing, default=0))
    return re.sub(r"(<dimension ref=\"[A-Z]+\d+:[A-Z]+)(\d+)(\")",
                  lambda match: match.group(1) + str(max(int(match.group(2)), last_row)) + match.group(3),
                  sheet, count=1)


def _column_style(sheet: str, letter: str) -> str:
    """The style the column's names already use, so a new one looks like the others - row 1 is the
    column's title and wears a different one."""
    for row, style in re.findall(rf"<c r=\"{letter}(\d+)\"(\s+s=\"\d+\")", sheet):
        if int(row) > 1:
            return style
    return ""


# ---------------------------------------------------------------------------------------------
# Relabelling the bit flags
# ---------------------------------------------------------------------------------------------

def refresh_byte_flag_labels(xlsx_file) -> dict:
    """Label the bit flags of every monster sheet with what the tools call them today.

    A bit IS its position in the byte; its name is only what the tools call it, and those are
    still being found - byte 2's first five were "byte2_zz1", "byte2_unused_3"... until someone
    worked out what they do. A workbook keeps whatever it was written with, so the labels are
    rewritten in place, by position, leaving the values beside them exactly where they are.

    Returns {old label: new label} for the ones that changed."""
    labels = [label for flag in AIData.BYTE_FLAG_LIST for label in AIData.BYTE_FLAG_VALUES[flag]]
    letter = column_letter(COL_MISC)
    first_row = ROW_BYTE_FLAG + 1     # The writer counts its rows from 0, a sheet from 1

    with zipfile.ZipFile(xlsx_file) as workbook:
        entries = [(info, workbook.read(info.filename)) for info in workbook.infolist()]
        reference = _ref_data_path(workbook)
    files = {info.filename: content for info, content in entries}

    shared, indexes = _shared_strings(files[SHARED_STRINGS].decode("utf8"), labels)
    texts = re.findall(r"<t[^>]*>([^<]*)</t>", shared)
    changed = {}
    for name in files:
        if not name.startswith("xl/worksheets/sheet") or name == reference:
            continue
        sheet = files[name].decode("utf8")
        for place, (label, index) in enumerate(zip(labels, indexes)):
            pattern = re.compile(rf"(<c r=\"{letter}{first_row + place}\"[^>]*t=\"s\"[^>]*><v>)(\d+)(</v>)")
            match = pattern.search(sheet)
            if not match or int(match.group(2)) == index:
                continue
            was = unescape(texts[int(match.group(2))])
            if was != label:
                changed[was] = label
            sheet = pattern.sub(match.group(1) + str(index) + match.group(3), sheet, count=1)
        files[name] = sheet.encode("utf8")
    if not changed:
        return {}
    files[SHARED_STRINGS] = shared.encode("utf8")

    _replace_workbook(xlsx_file, entries, files)
    return changed


def list_in_workbook(xlsx_file, list_name: str) -> dict:
    """What that list offers in this workbook today, as {id: shown text}, read from the ref_data
    column the drop-downs point at."""
    letter = column_letter(REF_DATA_COLUMN[list_name])
    with zipfile.ZipFile(xlsx_file) as workbook:
        sheet_path = _ref_data_path(workbook)
        if sheet_path is None:
            return {}
        sheet = workbook.read(sheet_path).decode("utf8")
        texts = re.findall(r"<t[^>]*>([^<]*)</t>", workbook.read(SHARED_STRINGS).decode("utf8"))
    shown = {}
    for match in CELL_PATTERN.finditer(sheet):
        if match.group(1) != letter or match.group(2) == "1":   # row 1 is the column's title
            continue
        index = re.search(r"<v>(\d+)</v>", match.group(0))
        if not index or 't="s"' not in match.group(0):
            continue
        text = unescape(texts[int(index.group(1))])
        if ":" in text and text.split(":")[0].isdigit():
            shown[int(text.split(":")[0])] = text
    return shown


def refresh_list_in_workbook(xlsx_file, list_name: str, entries: list) -> dict:
    """Make a workbook show `entries` ({'id', 'name'} as the json holds them) for a list it already
    offers. For lists the tool itself names - the ability types, say - rather than the ones a
    kernel.bin owns: what the workbook shows is compared with what the tool says today, by id."""
    renames = {}
    current = list_in_workbook(xlsx_file, list_name)
    for entry in entries:
        shown = current.get(entry["id"])
        wanted = f"{entry['id']}:{entry['name']}"
        if shown is not None and shown != wanted:
            renames[shown] = wanted
    return rename_in_workbook(xlsx_file, renames)
