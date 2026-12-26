from __future__ import annotations

import json
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from utils.config import (
    load_validator_private_key,
    resolve_tui_fps,
    resolve_tui_view,
    update_cli_settings,
    update_node_settings,
)

from ..base import BasePage
from ..element import PageElement
from ..styles import DEFAULT_THEME, STYLES, THEMES


class SettingsPage(BasePage):
    ACCOUNT_INPUT_INDEX = 1
    STORAGE_OPTION_INDEX = 5
    STORAGE_TARGET_INDEX = 6
    STORAGE_POLL_INDEX = 7
    STORAGE_AUTOPAY_INDEX = 8
    STORAGE_SAVE_INDEX = 9
    MACHINE_OPTION_INDEX = 11
    MACHINE_SAVE_INDEX = 12
    THEME_OPTION_INDEX = 14
    TUI_FPS_INDEX = 15
    SHOW_EDITOR_INDEX = 16
    SHOW_TERMINAL_INDEX = 17
    SHOW_CONSOLE_INDEX = 18
    LAYOUT_INDEX = 19
    APPEARANCE_SAVE_INDEX = 20

    LAYOUT_LABELS = {
        "rows": "Rows",
        "cols": "Cols",
        "main_left": "Main left",
    }
    LAYOUT_VALUES = {label: value for value, label in LAYOUT_LABELS.items()}

    def __init__(self) -> None:
        super().__init__(title="Settings")

    def on_enter(self, app=None) -> None:
        self.elements = []
        self.index = 0
        if app is not None:
            self.load_elements(app=app)

    def _element(self, label: str) -> PageElement:
        for element in self.elements:
            if element.label == label:
                return element
        raise KeyError(label)

    def load_elements(self, app: "App", *args, **kwargs):
        if self.elements == []:
            default_account = self._default_account_from_config(app)
            self.elements = [
                PageElement(label="VALIDATION", header=True),
                PageElement(label="Account Name", input=[default_account]),
                PageElement(label="Save Validation Key", action=self._handle_validator_save),
                PageElement(label="Delete Validation Key", action=self._handle_delete),
                PageElement(label="STORAGE", header=True),
                PageElement(
                    label="Long Term Provider",
                    options=["Off", "On"],
                    selected=1 if self._saved_storage_provider(app) else 0,
                ),
                PageElement(
                    label="Target Return (%/day)",
                    input=[self._saved_text(app, "storage_target_return")],
                ),
                PageElement(
                    label="Claim Poll (s)",
                    input=[self._saved_text(app, "storage_claim_poll_seconds")],
                ),
                PageElement(
                    label="Autopay",
                    options=["Off", "On"],
                    selected=1 if self._saved_autopay(app) else 0,
                ),
                PageElement(
                    label="Save Storage Settings",
                    action=self._handle_storage_save,
                    enabled=lambda: self._storage_dirty(app),
                ),
                PageElement(label="MACHINE", header=True),
                PageElement(
                    label="Auto Compilation",
                    options=["Off", "On"],
                    selected=1 if self._saved_auto_compilation(app) else 0,
                ),
                PageElement(
                    label="Save Machine Settings",
                    action=self._handle_machine_save,
                    enabled=lambda: self._machine_dirty(app),
                ),
                PageElement(label="APPEARANCE", header=True),
                PageElement(
                    label="Theme",
                    options=[theme.title() for theme in THEMES],
                    selected=self._saved_theme_index(app),
                ),
                PageElement(
                    label="TUI Frame Rate (fps)",
                    input=[str(resolve_tui_fps(app.configs))],
                ),
                PageElement(
                    label="Show Editor",
                    options=["Off", "On"],
                    selected=self._show_index(app, "editor"),
                ),
                PageElement(
                    label="Show Terminal",
                    options=["Off", "On"],
                    selected=self._show_index(app, "terminal"),
                ),
                PageElement(
                    label="Show Console",
                    options=["Off", "On"],
                    selected=self._show_index(app, "console"),
                ),
                PageElement(
                    label="Layout",
                    options=["Rows", "Cols", "Main left"],
                    selected=self._layout_index(app),
                ),
                PageElement(
                    label="Save Appearance Settings",
                    action=self._handle_appearance_save,
                    enabled=lambda: self._appearance_dirty(app),
                ),
            ]

    def _saved_storage_provider(self, app: "App") -> bool:
        return app.configs["node"].get("is_storage_provider") is True

    def _saved_autopay(self, app: "App") -> bool:
        return app.configs["node"].get("storage_bond_autopay") is True

    def _saved_text(self, app: "App", key: str) -> str:
        value = app.configs["node"].get(key)
        return "" if value is None else str(value)

    def _storage_dirty(self, app: "App") -> bool:
        node = app.configs["node"]
        selected = self._element("Long Term Provider").selected_option == "On"
        if selected != self._saved_storage_provider(app):
            return True
        autopay = self._element("Autopay").selected_option == "On"
        if autopay != self._saved_autopay(app):
            return True
        for label, key in (
            ("Target Return (%/day)", "storage_target_return"),
            ("Claim Poll (s)", "storage_claim_poll_seconds"),
        ):
            element = self._element(label)
            raw = element.input[0].strip() if element.input else ""
            if raw and raw != self._saved_text(app, key):
                return True
        return False

    def _saved_auto_compilation(self, app: "App") -> bool:
        return app.configs["node"].get("machine_auto_compilation") is True

    def _machine_dirty(self, app: "App") -> bool:
        selected = self._element("Auto Compilation").selected_option == "On"
        return selected != self._saved_auto_compilation(app)

    def _saved_theme(self, app: "App") -> str:
        theme = app.configs.get("cli", {}).get("theme", DEFAULT_THEME)
        return theme if theme in THEMES else DEFAULT_THEME

    def _saved_theme_index(self, app: "App") -> int:
        return THEMES.index(self._saved_theme(app))

    def _saved_view(self, app: "App"):
        return resolve_tui_view(app.configs)

    def _show_index(self, app: "App", pane: str) -> int:
        visible, _ = self._saved_view(app)
        return 1 if pane in visible else 0

    def _layout_index(self, app: "App") -> int:
        _, layout = self._saved_view(app)
        labels = ["Rows", "Cols", "Main left"]
        return labels.index(self.LAYOUT_LABELS[layout])

    def _appearance_dirty(self, app: "App") -> bool:
        theme = self._element("Theme").selected_option
        if theme is None or theme.lower() != self._saved_theme(app):
            return True
        fps_element = self._element("TUI Frame Rate (fps)")
        raw_fps = fps_element.input[0].strip() if fps_element.input else ""
        if raw_fps and raw_fps != str(resolve_tui_fps(app.configs)):
            return True
        visible, layout = self._saved_view(app)
        for label, pane in (
            ("Show Editor", "editor"),
            ("Show Terminal", "terminal"),
            ("Show Console", "console"),
        ):
            selected = self._element(label).selected_option == "On"
            if selected != (pane in visible):
                return True
        layout_selected = self._element("Layout").selected_option
        if layout_selected != self.LAYOUT_LABELS[layout]:
            return True
        return False

    def _handle_appearance_save(self, app: "App") -> None:
        selected = self._element("Theme").selected_option
        theme = (selected or DEFAULT_THEME).lower()
        if theme not in THEMES:
            theme = DEFAULT_THEME
        fps_element = self._element("TUI Frame Rate (fps)")
        raw_fps = fps_element.input[0].strip() if fps_element.input else ""
        if raw_fps == "":
            fps = resolve_tui_fps(app.configs)
        else:
            try:
                fps = int(raw_fps)
            except (TypeError, ValueError):
                app.flash("tui frame rate must be a number", "error")
                return
            if fps < 5:
                app.flash("tui frame rate must be at least 5", "error")
                return
            if fps > 60:
                app.flash("tui frame rate must be at most 60", "error")
                return
        editor = self._element("Show Editor").selected_option == "On"
        terminal = self._element("Show Terminal").selected_option == "On"
        console = self._element("Show Console").selected_option == "On"
        if not (editor or terminal or console):
            app.flash("At least one pane must stay visible.", "error")
            return
        layout_label = self._element("Layout").selected_option
        layout = self.LAYOUT_VALUES.get(layout_label, "rows")
        values = {
            "theme": theme,
            "tui_fps": fps,
            "tui_show_editor": editor,
            "tui_show_terminal": terminal,
            "tui_show_console": console,
            "tui_layout": layout,
        }
        try:
            update_cli_settings(app.data_dir, values)
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            app.flash(f"Failed to update settings: {exc}", "error")
            return

        app.configs.setdefault("cli", {}).update(values)
        STYLES.apply_theme(theme)
        app.flash("Appearance settings saved.", "success")
        self.elements = []
        self.index = self.THEME_OPTION_INDEX

    @staticmethod
    def _input_number(element: PageElement, name: str, cast, minimum: float):
        raw = element.input[0].strip() if element.input else ""
        if raw == "":
            return None
        try:
            value = cast(raw)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a number") from exc
        if value < minimum:
            raise ValueError(f"{name} must be at least {minimum}")
        return value

    def _handle_storage_save(self, app: "App") -> None:
        provider = self._element("Long Term Provider").selected_option == "On"
        try:
            values = {"is_storage_provider": provider}
            target = self._input_number(
                self._element("Target Return (%/day)"),
                "Target Return",
                float,
                0,
            )
            if target is not None:
                if target <= 0:
                    raise ValueError("Target Return must be greater than zero")
                values["storage_target_return"] = target
            poll = self._input_number(
                self._element("Claim Poll (s)"),
                "Claim Poll",
                int,
                1,
            )
            if poll is not None:
                values["storage_claim_poll_seconds"] = poll
            values["storage_bond_autopay"] = (
                self._element("Autopay").selected_option == "On"
            )
            update_node_settings(app.data_dir, values)
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            app.flash(f"Failed to update settings: {exc}", "error")
            return

        app.configs["node"].update(values)
        app.flash("Storage settings saved. Restart the CLI to apply.", "success")
        self.elements = []
        self.index = self.STORAGE_OPTION_INDEX

    def _handle_machine_save(self, app: "App") -> None:
        values = {
            "machine_auto_compilation": (
                self._element("Auto Compilation").selected_option == "On"
            )
        }
        try:
            update_node_settings(app.data_dir, values)
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            app.flash(f"Failed to update settings: {exc}", "error")
            return

        app.configs["node"].update(values)
        app.flash("Machine settings saved. Restart the CLI to apply.", "success")
        self.elements = []
        self.index = self.MACHINE_OPTION_INDEX

    def _default_account_from_config(self, app: "App") -> str:
        private_key, _ = load_validator_private_key(app.configs)
        if private_key is None:
            return ""

        public_key_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return f"0x{public_key_bytes.hex()}"

    def _handle_validator_save(self, app: "App") -> None:
        account_element = self._element("Account Name")
        account_name = account_element.input[0] if account_element.input else ""
        account_name = account_name.strip()
        if not account_name:
            app.flash("Enter the name of an account stored under accounts/.", "error")
            return

        accounts_dir = app.data_dir / "accounts"
        account_path = accounts_dir / f"{account_name}.txt"
        if not account_path.exists():
            app.flash(f"Account '{account_name}' not found.", "error")
            return

        try:
            private_hex = account_path.read_text().strip()
            private_bytes = bytes.fromhex(private_hex.removeprefix("0x"))
        except (OSError, ValueError) as exc:
            app.flash(f"Failed to read account '{account_name}': {exc}", "error")
            return

        try:
            private_key = ed25519.Ed25519PrivateKey.from_private_bytes(private_bytes)
        except ValueError:
            app.flash("Account file does not contain a valid Ed25519 key.", "error")
            return

        storage_name = account_path.stem
        configs = app.configs
        configs["node"]["validation_secret_key"] = private_bytes.hex()

        settings_path = app.data_dir / "settings.json"
        try:
            settings_path.write_text(
                json.dumps(configs, indent=2, sort_keys=True),
                encoding="utf-8",
            )
        except OSError as exc:
            app.flash(f"Failed to update settings: {exc}", "error")
            return

        input_element = self._element("Account Name")
        input_element.input = [storage_name]
        input_element.input_index = (0, len(storage_name))

        app.flash(f"Validator key saved from account '{storage_name}'. Restart the CLI to apply.", "success")

        self.elements = []

    def _handle_delete(self, app: "App") -> None:
        node_config = app.configs["node"]
        if "validation_secret_key" not in node_config:
            app.flash("No validator key is configured.", "info")
            return

        node_config.pop("validation_secret_key", None)
        node_config.pop("validation_account", None)

        settings_path = app.data_dir / "settings.json"
        try:
            settings_path.write_text(
                json.dumps(app.configs, indent=2, sort_keys=True),
                encoding="utf-8",
            )
        except OSError as exc:
            app.flash(f"Failed to update settings: {exc}", "error")
            return

        input_element = self._element("Account Name")
        input_element.input = [""]
        input_element.input_index = (0, 0)

        app.flash("Validator key removed. Restart the CLI to apply.", "success")

        self.elements = []
