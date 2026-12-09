import os
import shutil

from PyQt6.QtCore import QThread, pyqtSignal, QSize, Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QPushButton, QFileDialog, QMessageBox, QApplication

from FF8GameData.fs import zzzarchive


class _ZzzExtractWorker(QThread):
    progress_signal = pyqtSignal(int)  # percent
    finished_signal = pyqtSignal(bool, str)

    def __init__(self, zzz_path: str, dest_path: str, parent=None):
        # parented: the button owns the thread, so dropping our reference while run() is still
        # returning never destroys a running QThread (that aborts the whole process)
        QThread.__init__(self, parent)
        self._zzz_path = zzz_path
        self._dest_path = dest_path
        self._percent = -1

    def _progress(self, written: int, total: int):
        percent = written * 100 // total if total else 100
        if percent != self._percent:
            self._percent = percent
            self.progress_signal.emit(percent)

    def run(self):
        try:
            count = zzzarchive.extract(self._zzz_path, self._dest_path, self._progress)
            self.finished_signal.emit(True, f"{count} files were extracted to:\n{self._dest_path}")
        except Exception as e:
            self.finished_signal.emit(False, str(e))


class ZzzExtractWidget(QPushButton):
    """Shared header button that extracts every file of a FF8 Remastered .zzz archive (main.zzz,
    other.zzz). The .fs archives come out of it like the 2013 version's, for Extract .fs."""
    TEXT = "Extract .zzz"

    def __init__(self, icon_path: str):
        QPushButton.__init__(self)
        self._worker = None

        self.setIcon(QIcon(os.path.join(icon_path, "extract_zzz.svg")))
        self.setIconSize(QSize(30, 30))
        self.setText(self.TEXT)
        self.setToolTip("Select a FF8 Remastered .zzz archive (main.zzz, other.zzz) and extract all its files")
        self.clicked.connect(self._on_click)

    def _on_click(self):
        zzz_path, _ = QFileDialog.getOpenFileName(
            self, "Select a .zzz archive to extract", "", "ZZZ archives (*.zzz);;All files (*)")
        if not zzz_path:
            return
        try:
            entries = zzzarchive.read_entries(zzz_path)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Extraction failed", f"Could not read the archive:\n{e}")
            return

        dest_path = QFileDialog.getExistingDirectory(
            self, "Select destination folder", os.path.dirname(zzz_path))
        if not dest_path:
            return
        needed = sum(entry.size for entry in entries)
        try:
            free = shutil.disk_usage(dest_path).free
        except OSError:
            free = needed
        if free < needed:
            QMessageBox.critical(
                self, "Not enough space",
                f"The archive holds {needed / 2**30:.1f} GB but only {free / 2**30:.1f} GB are free there.")
            return

        self.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self._worker = _ZzzExtractWorker(zzz_path, dest_path, self)
        self._worker.progress_signal.connect(lambda percent: self.setText(f"Extracting... {percent}%"))
        self._worker.finished_signal.connect(self._on_finished)
        self._worker.finished.connect(self._worker.deleteLater)
        self._worker.start()

    def _on_finished(self, success: bool, message: str):
        QApplication.restoreOverrideCursor()
        self.setText(self.TEXT)
        self.setEnabled(True)
        if success:
            QMessageBox.information(self, "Extraction complete", message)
        else:
            QMessageBox.critical(self, "Extraction failed", f"Could not extract the archive:\n{message}")
        self._worker = None
