import json
import tempfile
import unittest
from pathlib import Path

from garlicbot.gt_diagnostics import CatalogueError, DiagnosticStore, validate_catalogue

ROOT = Path(__file__).resolve().parents[1]


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "edits.json"
        self.store = DiagnosticStore(ROOT / "data" / "gt_error_codes.json", self.path)

    def test_all_14_codes_resolve(self):
        codes = self.store.list_codes()
        self.assertEqual(len(codes), 14)
        self.assertEqual(len(set(codes)), 14)
        for code in codes:
            entry = self.store.get(code.lower())
            self.assertEqual(entry["code"], code)
            self.assertIn(entry["severity"], {"WARNING", "ERROR"})
            self.assertTrue(entry["meaning"])
            self.assertTrue(entry["recovery"])

    def test_unknown_code_is_not_invented(self):
        self.assertIsNone(self.store.get("GT-JB-002"))
        self.assertIsNone(self.store.get("GT-QUEUE-999"))
        self.assertIsNone(self.store.get("random text"))

    def test_edit_persists_and_reset(self):
        original = self.store.get("GT-AUTH-001")
        self.store.edit("gt-auth-001", "recovery", "New, validated guidance")
        reloaded = DiagnosticStore(ROOT / "data" / "gt_error_codes.json", self.path)
        self.assertEqual(reloaded.get("GT-AUTH-001")["recovery"], "New, validated guidance")
        self.assertEqual(reloaded.get("GT-AUTH-001")["severity"], original["severity"])
        reloaded.reset("GT-AUTH-001")
        self.assertEqual(reloaded.get("GT-AUTH-001"), original)

    def test_reject_invalid_field_and_new_code(self):
        for field in ("code", "severity", "__class__"):
            with self.assertRaises(CatalogueError):
                self.store.edit("GT-AUTH-001", field, "CRITICAL")
        with self.assertRaises(CatalogueError):
            self.store.edit("GT-AUTH-999", "recovery", "unknown")
        with self.assertRaises(CatalogueError):
            self.store.edit("GT-AUTH-001", "title", "x" * 101)

    def test_reject_bad_overrides_without_losing_previous_state(self):
        original = self.store.get("GT-AUTH-001")
        self.path.write_text('{"schema":1,"overrides":{"GT-FAKE-001":{"recovery":"bad"}}}')
        with self.assertRaises(CatalogueError):
            self.store.reload()
        self.assertEqual(self.store.get("GT-AUTH-001"), original)

    def test_reject_duplicate_catalogue_codes(self):
        payload = json.loads((ROOT / "data" / "gt_error_codes.json").read_text())
        payload["entries"].append(dict(payload["entries"][0]))
        with self.assertRaises(CatalogueError):
            validate_catalogue(payload)

    def test_malformed_startup_overrides_fall_back_and_can_be_repaired(self):
        original = self.store.get("GT-AUTH-001")
        self.path.write_bytes(b"\xff invalid JSON")
        with self.assertLogs("garlicbot.gt_diagnostics", level="WARNING"):
            restarted = DiagnosticStore(ROOT / "data" / "gt_error_codes.json", self.path)
        self.assertEqual(restarted.get("GT-AUTH-001"), original)
        self.assertEqual(self.path.read_bytes(), b"\xff invalid JSON")
        restarted.edit("GT-AUTH-001", "title", "Repaired guidance")
        self.store.reload()
        self.assertEqual(self.store.get("GT-AUTH-001")["title"], "Repaired guidance")

    def test_custom_error_lifecycle(self):
        code = "GT-TEST-001"
        self.store.add(code.lower(), "Example", "Test guidance", "WARNING")
        self.assertTrue(self.store.is_custom(code))
        self.assertEqual(self.store.get(code)["severity"], "WARNING")
        self.store.edit_response(code, "Edited", "Edited guidance")
        restarted = DiagnosticStore(ROOT / "data" / "gt_error_codes.json", self.path)
        self.assertEqual(restarted.get(code)["description"], "Edited guidance")
        restarted.reset(code)
        self.assertEqual(restarted.get(code)["description"], "Test guidance")
        restarted.delete(code)
        self.assertIsNone(DiagnosticStore(ROOT / "data" / "gt_error_codes.json", self.path).get(code))

    def test_custom_errors_protect_bundled_and_reject_invalid(self):
        for code, severity in (("GT-AUTH-001", "ERROR"), ("bad", "ERROR"), ("GT-TEST-001", "INFO")):
            with self.assertRaises(CatalogueError):
                self.store.add(code, "Title", "Description", severity)
        with self.assertRaises(CatalogueError):
            self.store.delete("GT-AUTH-001")
        self.assertFalse(self.path.exists())

    def test_legacy_overrides_survive_custom_add(self):
        self.path.write_text(json.dumps({"schema": 1, "overrides": {
            "GT-AUTH-001": {"title": "Old edit"}}}))
        self.store.reload()
        self.store.add("GT-TEST-001", "New", "Guidance", "ERROR")
        restarted = DiagnosticStore(ROOT / "data" / "gt_error_codes.json", self.path)
        self.assertEqual(restarted.get("GT-AUTH-001")["title"], "Old edit")
        self.assertEqual(restarted.get("GT-TEST-001")["title"], "New")

    def test_avoid_unbounded_overrides(self):
        self.path.write_text('x' * 40_000)
        with self.assertRaises(CatalogueError):
            self.store.reload()


if __name__ == "__main__":
    unittest.main()
