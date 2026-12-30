from PyQt6.QtCore import QObject, pyqtSignal


class CronosMode(QObject):
    """The editor's one Cronos switch: whether the tools show and edit the files as the Cronos mod
    reads them. The box is in the main window's header; every tool reads `enabled` and follows
    `changed`, through the FileRegistry they share (file_registry.cronos_mode).

    Remembered in the application's settings, when there are some (none for a tool used alone).
    """

    changed = pyqtSignal(bool)

    KEY = "cronos/enabled"
    # The boxes the tools had each, before this one: ticked in any of them = on, the first time.
    OLD_KEYS = ("ifrit/cronos_checkbox", "ccgroup/cronos_options", "solomonring/cronos_checkbox",
                "kadowaki/cronos_checkbox", "siren/cronos_checkbox", "junkshop/cronos_checkbox",
                "zone/cronos_checkbox", "hyne/cronos_variables")

    def __init__(self, settings=None):
        QObject.__init__(self)
        self._settings = settings
        self._enabled = self._stored()

    def _stored(self):
        if self._settings is None:
            return False
        if self._settings.value(self.KEY, None) is not None:
            return bool(self._settings.value(self.KEY, False, type=bool))
        return any(self._settings.value(key, False, type=bool) for key in self.OLD_KEYS)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if self._settings is not None:
            self._settings.setValue(self.KEY, enabled)
        self.changed.emit(enabled)
