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
                "Save Appearance Settings",
            ],
        )
        self.assertTrue(page.elements[0].header)
        self.assertTrue(page.elements[4].header)
        self.assertTrue(page.elements[10].header)
        self.assertTrue(page.elements[13].header)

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
                "cli": {"api_port": 1, "theme": "paper"},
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


if __name__ == "__main__":
    unittest.main()
