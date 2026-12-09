import html
import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

HELP_PICTURE = "deling_cli_help.png"
MAX_PICTURE_WIDTH = 900


class DelingCliMissingDialog(QDialog):
    """Says how to get deling-cli when it is missing: tick the checkbox above Deling's button, then
    click Tool update, with a picture of the header marking both."""

    def __init__(self, parent, cli_path: str, resource_path: str = "Resources"):
        QDialog.__init__(self, parent)
        self.setWindowTitle("deling-cli missing")

        self.text_label = QLabel(
            "Extracting a .fs archive needs deling-cli, which is not installed yet:<br>"
            f"<code>{html.escape(cli_path)}</code><br><br>"
            "To get it, at the top of the window:<ol>"
            "<li>Tick the checkbox above <b>Deling</b>'s button (marked 1 below).</li>"
            "<li>Click <b>Tool update</b> (marked 2).</li></ol>"
            "When the update is over, click Extract .fs again.")
        self.text_label.setTextFormat(Qt.TextFormat.RichText)
        self.text_label.setWordWrap(True)

        self.picture_label = QLabel()
        picture = QPixmap(os.path.join(resource_path, HELP_PICTURE))
        if not picture.isNull():
            # Shown at most MAX_PICTURE_WIDTH wide; a bigger picture stays sharp on scaled screens
            picture.setDevicePixelRatio(max(1.0, picture.width() / MAX_PICTURE_WIDTH))
            self.picture_label.setPixmap(picture)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.addWidget(self.text_label)
        layout.addWidget(self.picture_label, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(buttons)
