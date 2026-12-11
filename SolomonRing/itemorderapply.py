"""SolomonRing's "Apply item order": the item moves made on kernel.bin, made again on mitem.bin and
price.bin.

Moving an item up or down on SolomonRing's item tabs swaps two item ids in kernel.bin (name,
description, battle data). mitem.bin (field use, Kadowaki) and price.bin (price, Siren) are one
row per item id with no names, so they cannot see what moved: SolomonRing keeps the moves made
since the kernel.bin was loaded (FF8GameData.itemids.ItemOrder) and this writes them into those
files, on demand - never automatically. The files are checked first and written only when every
chosen one can take the moves, so a moved id missing from one of them changes none of them (a
second Apply would otherwise move the rows of the files already done twice).
"""
import os

from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QCheckBox, QDialogButtonBox, QFileDialog,
                             QMessageBox)

from FF8GameData import itemids

ITEM_ROW_FILES = (("mitem.bin", "field use, Kadowaki"), ("price.bin", "price, Siren"))
ROW_SIZE = 4


def describe_order(order: itemids.ItemOrder, item_name, limit=12) -> str:
    """One line per id that changes: "205 <- 207 (Name)" = id 205 now holds what was item 207."""
    lines = [f"{item_id} ← {order.source(item_id)} ({item_name(item_id)})" for item_id in order.moved_ids()]
    if len(lines) > limit:
        lines = lines[:limit] + [f"... and {len(lines) - limit} more"]
    return "\n".join(lines)


class ApplyItemOrderDialog(QDialog):
    """Which of mitem.bin / price.bin to reorder: the one opened in the app, or one picked."""

    def __init__(self, order, registry, item_name, parent=None):
        QDialog.__init__(self, parent)
        self.setWindowTitle("Apply item order")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Items moved on kernel.bin since it was loaded (new id ← old id, its new name):\n"
            + describe_order(order, item_name)))
        layout.addWidget(QLabel(
            "Move the same rows in these files now (they are written straight away, kernel.bin is\n"
            "saved as usual). A file opened in Kadowaki or Siren is reloaded from disk afterwards:\n"
            "save its edits there first."))
        self.checks = {}
        for file_name, what in ITEM_ROW_FILES:
            path = registry.get_path(file_name)
            check = QCheckBox(f"{file_name} ({what}): " + (path if path else "not opened, you pick it"))
            check.setChecked(True)
            self.checks[file_name] = check
            layout.addWidget(check)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen_files(self):
        return [file_name for file_name, check in self.checks.items() if check.isChecked()]


def apply_item_order(parent, order: itemids.ItemOrder, registry, item_name) -> bool:
    """Ask, then reorder the chosen files. Returns True when they were written (the moves are then
    done everywhere asked, and the caller forgets them)."""
    dialog = ApplyItemOrderDialog(order, registry, item_name, parent)
    if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.chosen_files():
        return False
    paths = {}
    for file_name in dialog.chosen_files():
        path = registry.get_path(file_name)
        if not path:
            path = QFileDialog.getOpenFileName(parent, f"Open {file_name}", registry.last_folder(file_name),
                                               file_name)[0]
            if not path:
                return False
        paths[file_name] = path
    reordered, problems = {}, []
    for file_name, path in paths.items():
        try:
            with open(path, "rb") as in_file:
                reordered[file_name] = order.apply_to_rows(in_file.read(), ROW_SIZE)
        except (OSError, ValueError) as error:
            problems.append(f"{file_name}: {error}")
    if problems:
        QMessageBox.warning(parent, "Apply item order",
                            "Nothing was written:\n" + "\n".join(problems)
                            + "\n\nAdd the missing rows (Kadowaki / Siren \"+ Add item\") and apply again.")
        return False
    for file_name, path in paths.items():
        with open(path, "wb") as out_file:
            out_file.write(reordered[file_name])
        opened = registry.get_path(file_name)
        if opened and os.path.normcase(os.path.abspath(opened)) == os.path.normcase(os.path.abspath(path)):
            registry.reload_file(file_name)   # Kadowaki / Siren show the new order
    QMessageBox.information(parent, "Apply item order",
                            "Item order applied to:\n" + "\n".join(paths.values()))
    return True
