import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.pages.settings import SettingsPage

SAVED_MESSAGE = "Storage settings saved. Restart the CLI to apply."
MACHINE_SAVED_MESSAGE = "Machine settings saved. Restart the CLI to apply."
OPTION = SettingsPage.STORAGE_OPTION_INDEX
TARGET = SettingsPage.STORAGE_TARGET_INDEX
POLL = SettingsPage.STORAGE_POLL_INDEX
AUTOPAY = SettingsPage.STORAGE_AUTOPAY_INDEX
SAVE = SettingsPage.STORAGE_SAVE_INDEX
MACHINE_OPTION = SettingsPage.MACHINE_OPTION_INDEX
MACHINE_SAVE = SettingsPage.MACHINE_SAVE_INDEX
THEME_OPTION = SettingsPage.THEME_OPTION_INDEX
TUI_FPS = SettingsPage.TUI_FPS_INDEX
SHOW_EDITOR = SettingsPage.SHOW_EDITOR_INDEX
SHOW_TERMINAL = SettingsPage.SHOW_TERMINAL_INDEX
SHOW_CONSOLE = SettingsPage.SHOW_CONSOLE_INDEX
LAYOUT = SettingsPage.LAYOUT_INDEX
APPEARANCE_SAVE = SettingsPage.APPEARANCE_SAVE_INDEX


class FakeApp:
    def __init__(self, data_dir, configs):
        self.data_dir = data_dir
        self.configs = configs
        self.flash_message = None
        self.flash_level = "info"

    def flash(self, text, level="info"):
        self.flash_message = text
        self.flash_level = level


class SettingsStorageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.settings_path = self.data_dir / "settings.json"

    def make(self, node_config=None):
        app = FakeApp(self.data_dir, {"cli": {}, "node": dict(node_config or {})})
        page = SettingsPage()
        page.load_elements(app=app)
        return app, page

    def test_save_flashes_success(self):
        app, page = self.make()
        page.elements[OPTION].cycle_option()
        page._handle_storage_save(app)
        self.assertEqual(app.flash_level, "success")

    def test_save_failure_flashes_error(self):
        self.settings_path.write_text("{not json", encoding="utf-8")
        app, page = self.make()
        page.elements[OPTION].cycle_option()
        page._handle_storage_save(app)
        self.assertEqual(app.flash_level, "error")

    def test_layout(self):
        _, page = self.make()
        self.assertEqual(
            [e.label for e in page.elements],
            [
                "VALIDATION",
                "Account Name",
                "Save Validation Key",
                "Delete Validation Key",
                "STORAGE",
                "Long Term Provider",
                "Target Return (%/day)",
                "Claim Poll (s)",
                "Autopay",
                "Save Storage Settings",
                "MACHINE",
                "Auto Compilation",
                "Save Machine Settings",
                "APPEARANCE",
                "Theme",
                "TUI Frame Rate (fps)",
                "Show Editor",
                "Show Terminal",
                "Show Console",
                "Layout",
                "Save Appearance Settings",
            ],
        )
        self.assertTrue(page.elements[0].header)
        self.assertTrue(page.elements[4].header)
        self.assertTrue(page.elements[10].header)
        self.assertTrue(page.elements[13].header)
        self.assertEqual(THEME_OPTION, 14)
        self.assertEqual(TUI_FPS, 15)
        self.assertEqual(SHOW_EDITOR, 16)
        self.assertEqual(SHOW_TERMINAL, 17)
        self.assertEqual(SHOW_CONSOLE, 18)
        self.assertEqual(LAYOUT, 19)
        self.assertEqual(APPEARANCE_SAVE, 20)

    def test_option_starts_from_config(self):
        _, page = self.make({"is_storage_provider": True})
        self.assertEqual(page.elements[OPTION].selected_option, "On")
        _, page = self.make()
        self.assertEqual(page.elements[OPTION].selected_option, "Off")

    def test_save_button_disabled_until_changed(self):
        _, page = self.make()
        self.assertFalse(page.elements[SAVE].selectable)
        page.index = OPTION
        page.navigate(forward=True)
        self.assertEqual(page.index, TARGET)
        page.elements[OPTION].cycle_option()
        self.assertTrue(page.elements[SAVE].selectable)
        page.index = OPTION
        page.navigate(forward=True)
        self.assertEqual(page.index, TARGET)

    def test_editing_a_number_enables_save(self):
        _, page = self.make({"storage_claim_poll_seconds": 2})
        page.elements[POLL].input[0] = "5"
        self.assertTrue(page.elements[SAVE].selectable)

    def test_toggle_back_disables_save(self):
        _, page = self.make()
        page.elements[OPTION].cycle_option()
        page.elements[OPTION].cycle_option()
        self.assertFalse(page.elements[SAVE].selectable)

    def test_save_writes_the_provider_and_autopay(self):
        self.settings_path.write_text(
            json.dumps({"cli": {"api_port": 1}, "node": {"x": 2}}), encoding="utf-8"
        )
        app, page = self.make()
        page.elements[OPTION].cycle_option()
        page._handle_storage_save(app)
        self.assertEqual(
            json.loads(self.settings_path.read_text(encoding="utf-8")),
            {
                "cli": {"api_port": 1},
                "node": {
                    "x": 2,
                    "is_storage_provider": True,
                    "storage_bond_autopay": False,
                },
            },
        )
        self.assertIs(app.configs["node"]["is_storage_provider"], True)
        self.assertEqual(app.flash_message, SAVED_MESSAGE)

    def test_save_creates_missing_file(self):
        app, page = self.make()
        page.elements[OPTION].cycle_option()
        page._handle_storage_save(app)
        self.assertEqual(
            json.loads(self.settings_path.read_text(encoding="utf-8")),
            {
                "node": {
                    "is_storage_provider": True,
                    "storage_bond_autopay": False,
                }
            },
        )

    def test_save_with_invalid_json_flashes_and_keeps_file(self):
        self.settings_path.write_text("{not json", encoding="utf-8")
        app, page = self.make()
        page.elements[OPTION].cycle_option()
        page._handle_storage_save(app)
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), "{not json")
        self.assertIsNotNone(app.flash_message)
        self.assertNotEqual(app.flash_message, SAVED_MESSAGE)
        self.assertNotIn("is_storage_provider", app.configs["node"])

    def test_focus_lands_on_option_after_save(self):
        app, page = self.make()
        page.elements[OPTION].cycle_option()
        page.index = SAVE
        page._handle_storage_save(app)
        page.load_elements(app=app)
        page.ensure_focus()
        self.assertEqual(page.index, OPTION)
        self.assertEqual(page.elements[OPTION].selected_option, "On")

    def test_prefill_reflects_saved_settings(self):
        _, page = self.make(
            {
                "storage_target_return": 0.05,
                "storage_claim_poll_seconds": 3,
                "storage_bond_autopay": True,
            }
        )
        self.assertEqual(page.elements[TARGET].input, ["0.05"])
        self.assertEqual(page.elements[POLL].input, ["3"])
        self.assertEqual(page.elements[AUTOPAY].selected_option, "On")

    def test_save_writes_all_keys(self):
        app, page = self.make()
        page.elements[TARGET].input[0] = "0.07"
        page.elements[POLL].input[0] = "4"
        page.elements[AUTOPAY].cycle_option()
        page._handle_storage_save(app)
        node = json.loads(self.settings_path.read_text(encoding="utf-8"))["node"]
        self.assertEqual(node["storage_target_return"], 0.07)
        self.assertEqual(node["storage_claim_poll_seconds"], 4)
        self.assertIs(node["storage_bond_autopay"], True)
        self.assertEqual(app.flash_message, SAVED_MESSAGE)

    def test_empty_inputs_keep_the_saved_value(self):
        self.settings_path.write_text(
            json.dumps({"node": {"storage_claim_poll_seconds": 3}}),
            encoding="utf-8",
        )
        app, page = self.make({"storage_claim_poll_seconds": 3})
        page.elements[POLL].input[0] = ""
        page.elements[TARGET].input[0] = "0.03"
        page._handle_storage_save(app)
        node = json.loads(self.settings_path.read_text(encoding="utf-8"))["node"]
        self.assertEqual(node["storage_claim_poll_seconds"], 3)
        self.assertEqual(node["storage_target_return"], 0.03)

    def test_invalid_input_flashes_and_writes_nothing(self):
        self.settings_path.write_text(
            json.dumps({"node": {"x": 1}}), encoding="utf-8"
        )
        app, page = self.make()
        page.elements[TARGET].input[0] = "abc"
        page._handle_storage_save(app)
        self.assertEqual(app.flash_level, "error")
        self.assertEqual(
            json.loads(self.settings_path.read_text(encoding="utf-8")),
            {"node": {"x": 1}},
        )

    def test_out_of_range_input_writes_nothing(self):
        app, page = self.make()
        page.elements[POLL].input[0] = "0"
        page._handle_storage_save(app)
        self.assertEqual(app.flash_level, "error")
        self.assertFalse(self.settings_path.exists())


class SettingsMachineTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.settings_path = self.data_dir / "settings.json"

    def make(self, node_config=None):
        app = FakeApp(self.data_dir, {"cli": {}, "node": dict(node_config or {})})
        page = SettingsPage()
        page.load_elements(app=app)
        return app, page

    def test_option_starts_from_config(self):
        _, page = self.make({"machine_auto_compilation": True})
        self.assertEqual(page.elements[MACHINE_OPTION].selected_option, "On")
        _, page = self.make()
        self.assertEqual(page.elements[MACHINE_OPTION].selected_option, "Off")

    def test_save_button_disabled_until_changed(self):
        _, page = self.make()
        self.assertFalse(page.elements[MACHINE_SAVE].selectable)
        page.elements[MACHINE_OPTION].cycle_option()
        self.assertTrue(page.elements[MACHINE_SAVE].selectable)
        page.elements[MACHINE_OPTION].cycle_option()
        self.assertFalse(page.elements[MACHINE_SAVE].selectable)

    def test_save_writes_the_key_and_keeps_other_settings(self):
        self.settings_path.write_text(
            json.dumps({"cli": {"api_port": 1}, "node": {"x": 2}}), encoding="utf-8"
        )
        app, page = self.make()
        page.elements[MACHINE_OPTION].cycle_option()
        page._handle_machine_save(app)
        self.assertEqual(
            json.loads(self.settings_path.read_text(encoding="utf-8")),
            {"cli": {"api_port": 1}, "node": {"x": 2, "machine_auto_compilation": True}},
        )
        self.assertIs(app.configs["node"]["machine_auto_compilation"], True)
        self.assertEqual(app.flash_message, MACHINE_SAVED_MESSAGE)
        self.assertEqual(app.flash_level, "success")

    def test_save_failure_flashes_error_and_keeps_config(self):
        self.settings_path.write_text("{not json", encoding="utf-8")
        app, page = self.make()
        page.elements[MACHINE_OPTION].cycle_option()
        page._handle_machine_save(app)
        self.assertEqual(app.flash_level, "error")
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), "{not json")
        self.assertNotIn("machine_auto_compilation", app.configs["node"])

    def test_focus_lands_on_option_after_save(self):
        app, page = self.make()
        page.elements[MACHINE_OPTION].cycle_option()
        page.index = MACHINE_SAVE
        page._handle_machine_save(app)
        page.load_elements(app=app)
        page.ensure_focus()
        self.assertEqual(page.index, MACHINE_OPTION)
        self.assertEqual(page.elements[MACHINE_OPTION].selected_option, "On")


class SettingsAppearanceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.settings_path = self.data_dir / "settings.json"
        from modes.tui.styles import STYLES
        self.addCleanup(STYLES.apply_theme, "mono")

    def make(self, cli_config=None):
        app = FakeApp(
            self.data_dir,
            {"cli": dict(cli_config or {}), "node": {}},
        )
        page = SettingsPage()
        page.load_elements(app=app)
        return app, page

    def test_theme_starts_from_config(self):
        _, page = self.make({"theme": "paper"})
        self.assertEqual(page.elements[THEME_OPTION].selected_option, "Paper")
        _, page = self.make()
        self.assertEqual(page.elements[THEME_OPTION].selected_option, "Mono")

    def test_save_button_disabled_until_changed(self):
        _, page = self.make()
        self.assertFalse(page.elements[APPEARANCE_SAVE].selectable)
        page.elements[THEME_OPTION].cycle_option()
        self.assertTrue(page.elements[APPEARANCE_SAVE].selectable)
        page.elements[THEME_OPTION].cycle_option()
        self.assertFalse(page.elements[APPEARANCE_SAVE].selectable)

    def test_save_writes_cli_theme_and_applies_it(self):
        from modes.tui.styles import STYLES

        self.settings_path.write_text(
            json.dumps({"cli": {"api_port": 1}, "node": {"x": 2}}),
            encoding="utf-8",
        )
        app, page = self.make()
        page.elements[THEME_OPTION].cycle_option()
        page._handle_appearance_save(app)
        self.assertEqual(
            json.loads(self.settings_path.read_text(encoding="utf-8")),
            {
                "cli": {
                    "api_port": 1,
                    "theme": "paper",
                    "tui_fps": 30,
                    "tui_show_editor": True,
                    "tui_show_terminal": False,
                    "tui_show_console": False,
                    "tui_layout": "rows",
                },
                "node": {"x": 2},
            },
        )
        self.assertEqual(app.configs["cli"]["theme"], "paper")
        self.assertEqual(STYLES.theme, "paper")
        self.assertEqual(app.flash_level, "success")
        self.assertEqual(app.flash_message, "Appearance settings saved.")

    def test_save_failure_flashes_error_and_keeps_config(self):
        self.settings_path.write_text("{not json", encoding="utf-8")
        app, page = self.make()
        page.elements[THEME_OPTION].cycle_option()
        page._handle_appearance_save(app)
        self.assertEqual(app.flash_level, "error")
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), "{not json")
        self.assertNotIn("theme", app.configs["cli"])

    def test_focus_lands_on_theme_after_save(self):
        app, page = self.make()
        page.elements[THEME_OPTION].cycle_option()
        page.index = APPEARANCE_SAVE
        page._handle_appearance_save(app)
        page.load_elements(app=app)
        page.ensure_focus()
        self.assertEqual(page.index, THEME_OPTION)
        self.assertEqual(page.elements[THEME_OPTION].selected_option, "Paper")

    def test_appearance_layout_indices_and_labels(self):
        _, page = self.make()
        labels = [e.label for e in page.elements[13:]]
        self.assertEqual(
            labels,
            [
                "APPEARANCE",
                "Theme",
                "TUI Frame Rate (fps)",
                "Show Editor",
                "Show Terminal",
                "Show Console",
                "Layout",
                "Save Appearance Settings",
            ],
        )
        self.assertEqual(page.elements[SHOW_EDITOR].options, ["Off", "On"])
        self.assertEqual(
            page.elements[LAYOUT].options, ["Rows", "Cols", "Main left"]
        )

    def test_prefill_defaults_and_normalization(self):
        _, page = self.make()
        self.assertEqual(page.elements[SHOW_EDITOR].selected_option, "On")
        self.assertEqual(page.elements[SHOW_TERMINAL].selected_option, "Off")
        self.assertEqual(page.elements[SHOW_CONSOLE].selected_option, "Off")
        self.assertEqual(page.elements[LAYOUT].selected_option, "Rows")
        self.assertEqual(page.elements[TUI_FPS].input, ["30"])

        _, normalized = self.make(
            {
                "tui_show_editor": False,
                "tui_show_terminal": False,
                "tui_show_console": False,
                "tui_layout": "bogus",
                "tui_fps": 2,
            }
        )
        self.assertEqual(normalized.elements[SHOW_EDITOR].selected_option, "On")
        self.assertEqual(normalized.elements[SHOW_TERMINAL].selected_option, "Off")
        self.assertEqual(normalized.elements[SHOW_CONSOLE].selected_option, "Off")
        self.assertEqual(normalized.elements[LAYOUT].selected_option, "Rows")
        self.assertEqual(normalized.elements[TUI_FPS].input, ["5"])

        _, saved = self.make(
            {
                "tui_show_editor": False,
                "tui_show_terminal": True,
                "tui_show_console": True,
                "tui_layout": "main_left",
                "tui_fps": 45,
            }
        )
        self.assertEqual(saved.elements[SHOW_EDITOR].selected_option, "Off")
        self.assertEqual(saved.elements[SHOW_TERMINAL].selected_option, "On")
        self.assertEqual(saved.elements[SHOW_CONSOLE].selected_option, "On")
        self.assertEqual(saved.elements[LAYOUT].selected_option, "Main left")
        self.assertEqual(saved.elements[TUI_FPS].input, ["45"])

    def test_save_writes_all_keys_and_applies_theme(self):
        from modes.tui.styles import STYLES

        app, page = self.make()
        page.elements[TUI_FPS].input[0] = "45"
        page.elements[SHOW_TERMINAL].cycle_option()
        page.elements[SHOW_CONSOLE].cycle_option()
        page.elements[LAYOUT].selected = 2
        page._handle_appearance_save(app)
        data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(
            data["cli"],
            {
                "theme": "mono",
                "tui_fps": 45,
                "tui_show_editor": True,
                "tui_show_terminal": True,
                "tui_show_console": True,
                "tui_layout": "main_left",
            },
        )
        self.assertEqual(app.configs["cli"]["tui_fps"], 45)
        self.assertIs(app.configs["cli"]["tui_show_terminal"], True)
        self.assertEqual(STYLES.theme, "mono")
        self.assertEqual(app.flash_message, "Appearance settings saved.")
        self.assertEqual(app.flash_level, "success")

    def test_dirty_each_control_and_clean_toggle(self):
        app, page = self.make()
        self.assertFalse(page._appearance_dirty(app))
        page.elements[TUI_FPS].input[0] = "40"
        self.assertTrue(page._appearance_dirty(app))
        page.elements[TUI_FPS].input[0] = "30"
        self.assertFalse(page._appearance_dirty(app))
        page.elements[TUI_FPS].input[0] = ""
        self.assertFalse(page._appearance_dirty(app))
        for index in (SHOW_EDITOR, SHOW_TERMINAL, SHOW_CONSOLE):
            page.elements[index].cycle_option()
            self.assertTrue(page._appearance_dirty(app), index)
            page.elements[index].cycle_option()
            self.assertFalse(page._appearance_dirty(app), index)
        page.elements[LAYOUT].cycle_option()
        self.assertTrue(page._appearance_dirty(app))
        page.elements[LAYOUT].cycle_option()
        page.elements[LAYOUT].cycle_option()
        self.assertFalse(page._appearance_dirty(app))

    def test_all_off_validation_flashes_and_writes_nothing(self):
        self.settings_path.write_text(
            json.dumps({"cli": {"api_port": 1}}), encoding="utf-8"
        )
        app, page = self.make()
        page.elements[SHOW_EDITOR].cycle_option()
        page._handle_appearance_save(app)
        self.assertEqual(
            app.flash_message, "At least one pane must stay visible."
        )
        self.assertEqual(app.flash_level, "error")
        self.assertEqual(
            json.loads(self.settings_path.read_text(encoding="utf-8")),
            {"cli": {"api_port": 1}},
        )
        self.assertNotIn("tui_show_editor", app.configs["cli"])

    def test_fps_validation_exact_messages_and_empty_keeps_saved(self):
        app, page = self.make({"tui_fps": 25})
        for value, message in (
            ("abc", "tui frame rate must be a number"),
            ("4", "tui frame rate must be at least 5"),
            ("61", "tui frame rate must be at most 60"),
        ):
            self.settings_path.write_text(
                json.dumps({"cli": {"api_port": 1}}), encoding="utf-8"
            )
            page.elements[TUI_FPS].input[0] = value
            page._handle_appearance_save(app)
            self.assertEqual(app.flash_message, message)
            self.assertEqual(app.flash_level, "error")
            self.assertEqual(
                json.loads(self.settings_path.read_text(encoding="utf-8")),
                {"cli": {"api_port": 1}},
            )
        page.elements[TUI_FPS].input[0] = ""
        page._handle_appearance_save(app)
        data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertEqual(data["cli"]["tui_fps"], 25)

    def test_save_failure_flashes_and_keeps_config(self):
        self.settings_path.write_text("{not json", encoding="utf-8")
        app, page = self.make()
        page.elements[TUI_FPS].input[0] = "40"
        page._handle_appearance_save(app)
        self.assertEqual(app.flash_level, "error")
        self.assertTrue(
            app.flash_message.startswith("Failed to update settings: ")
        )
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), "{not json")
        self.assertNotIn("tui_fps", app.configs["cli"])

    def test_on_enter_reloads_after_live_toggle(self):
        app, page = self.make()
        app.configs["cli"].update(
            {
                "tui_show_editor": True,
                "tui_show_terminal": True,
                "tui_show_console": False,
                "tui_layout": "cols",
                "tui_fps": 50,
            }
        )
        page.on_enter(app)
        self.assertEqual(page.elements[SHOW_TERMINAL].selected_option, "On")
        self.assertEqual(page.elements[SHOW_CONSOLE].selected_option, "Off")
        self.assertEqual(page.elements[LAYOUT].selected_option, "Cols")
        self.assertEqual(page.elements[TUI_FPS].input, ["50"])


if __name__ == "__main__":
    unittest.main()
