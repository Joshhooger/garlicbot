"""GarlicTransfer iOS catalogue and persistent display overrides."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
CATALOGUE_FILE = BASE / "gt_error_codes.json"
DEFAULT_OVERRIDES = Path.home() / ".config" / "garlicbot" / "gt-error-overrides.json"
CODE_PATTERN = re.compile(r"GT-[A-Z]{2,10}-[0-9]{3}\Z", re.IGNORECASE)
TEXT_LIMITS = {"title": 100, "meaning": 500, "recovery": 700, "troubleshooting": 500}
TEXT_LIMITS["description"] = 1704
EDITABLE_FIELDS = frozenset(TEXT_LIMITS)
log = logging.getLogger(__name__)
MAX_OVERRIDE_BYTES = 32_768


class CatalogueError(ValueError):
    """Invalid catalogue or overrides. Previous valid state stays in use."""


def normalize_code(code: str) -> str:
    if not isinstance(code, str):
        raise CatalogueError("Invalid diagnostic code")
    normalized = code.strip().upper()
    if not CODE_PATTERN.fullmatch(normalized):
        raise CatalogueError("Expected a code such as GT-AUTH-001")
    return normalized


def validate_catalogue(payload: object) -> dict[str, dict[str, str]]:
    if not isinstance(payload, dict) or payload.get("schema") != 1:
        raise CatalogueError("Unsupported diagnostic catalogue schema")
    entries = payload.get("entries")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 512:
        raise CatalogueError("Invalid diagnostic entries")
    result: dict[str, dict[str, str]] = {}
    for item in entries:
        if not isinstance(item, dict):
            raise CatalogueError("Invalid diagnostic entry")
        code = normalize_code(item.get("code"))
        if code in result:
            raise CatalogueError("Duplicate diagnostic code")
        severity = item.get("severity")
        if not isinstance(severity, str) or severity not in {"INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise CatalogueError("Invalid diagnostic severity")
        clean = {"code": code, "severity": severity}
        for field in EDITABLE_FIELDS:
            if field in {"troubleshooting", "description"} and field not in item:
                continue
            value = item.get(field)
            if (not isinstance(value, str) or not value.strip()
                    or len(value) > TEXT_LIMITS[field]):
                raise CatalogueError("Invalid diagnostic " + field)
            clean[field] = value.strip()
        result[code] = clean
    return result


def validate_overrides(payload: object, catalogue: dict) -> dict:
    if not isinstance(payload, dict) or payload.get("schema") != 1:
        raise CatalogueError("Unsupported override schema")
    overrides = payload.get("overrides")
    if not isinstance(overrides, dict) or len(overrides) > 512:
        raise CatalogueError("Invalid override entries")
    result = {}
    for original_code, edits in overrides.items():
        code = normalize_code(original_code)
        if code not in catalogue or code in result:
            raise CatalogueError("Unknown or duplicate override code")
        if not isinstance(edits, dict) or not edits:
            raise CatalogueError("Invalid override data")
        validated = {}
        for field, value in edits.items():
            if field not in EDITABLE_FIELDS:
                raise CatalogueError("Only display text can be overridden")
            if (not isinstance(value, str) or not value.strip()
                    or len(value) > TEXT_LIMITS[field]):
                raise CatalogueError("Invalid override " + field)
            validated[field] = value.strip()
        result[code] = validated
    return result


class DiagnosticStore:
    def __init__(self, catalogue_path: Path = CATALOGUE_FILE,
                 overrides_path: Path | None = None):
        self.catalogue_path = Path(catalogue_path)
        self.overrides_path = Path(overrides_path or (os.environ.get(
            "GT_DIAGNOSTICS_OVERRIDES") or DEFAULT_OVERRIDES))
        self._base = self._read_base()
        self._edits = {}
        try:
            self._edits = self._read_overrides(self._base)
        except (OSError, ValueError):
            log.warning("Invalid iOS diagnostic overrides at startup; using bundled guidance")

    def _read_base(self) -> dict:
        base = validate_catalogue(json.loads(self.catalogue_path.read_text("utf-8")))
        if self.catalogue_path.resolve() == CATALOGUE_FILE.resolve():
            display_path = BASE / "gt_display_guidance.json"
            guidance = validate_overrides(json.loads(display_path.read_text("utf-8")), base)
            if set(guidance) != set(base) or any(set(fields) != {"title", "meaning", "recovery"} for fields in guidance.values()):
                raise CatalogueError("Incomplete Discord display guidance")
            base = {code: {**entry, **guidance[code]} for code, entry in base.items()}
        return base

    def _read_overrides(self, base: dict) -> dict:
        try:
            with self.overrides_path.open("rb") as source:
                content = source.read(MAX_OVERRIDE_BYTES + 1)
        except FileNotFoundError:
            return {}
        if len(content) > MAX_OVERRIDE_BYTES:
            raise CatalogueError("Overrides are too large")
        return validate_overrides(json.loads(content.decode("utf-8")), base)

    def reload(self) -> None:
        base = self._read_base()
        edits = self._read_overrides(base)
        self._base, self._edits = base, edits

    def get(self, raw_code: str) -> dict | None:
        try:
            code = normalize_code(raw_code)
        except CatalogueError:
            return None
        entry = self._base.get(code)
        return ({**entry, **self._edits.get(code, {})} if entry else None)

    def list_codes(self) -> list[str]:
        return sorted(self._base)

    def edit(self, raw_code: str, field: str, text: str) -> None:
        code = normalize_code(raw_code)
        if code not in self._base:
            raise CatalogueError("Code not defined by GarlicTransfer iOS")
        if field not in EDITABLE_FIELDS:
            raise CatalogueError("Field cannot be changed")
        if (not isinstance(text, str) or not text.strip()
                or len(text) > TEXT_LIMITS[field]):
            raise CatalogueError("Text is empty or exceeds the field limit")
        updated = {key: dict(fields) for key, fields in self._edits.items()}
        updated.setdefault(code, {})[field] = text.strip()
        self._save(updated)

    def edit_response(self, raw_code: str, title: str, description: str) -> None:
        code = normalize_code(raw_code)
        if code not in self._base:
            raise CatalogueError("Unknown code")
        updated = {key: dict(fields) for key, fields in self._edits.items()}
        updated.setdefault(code, {}).update(title=title, description=description)
        self._save(updated)

    def reset(self, raw_code: str) -> None:
        code = normalize_code(raw_code)
        if code not in self._base:
            raise CatalogueError("Unknown code")
        updated = {key: dict(fields) for key, fields in self._edits.items()}
        updated.pop(code, None)
        self._save(updated)

    def _save(self, updated: dict) -> None:
        validated = validate_overrides({"schema": 1, "overrides": updated}, self._base)
        content = json.dumps({"schema": 1, "overrides": validated},
                             ensure_ascii=False, indent=2) + "\n"
        if len(content.encode("utf-8")) > MAX_OVERRIDE_BYTES:
            raise CatalogueError("Overrides are too large")
        target = self.overrides_path
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8",
                                             dir=target.parent, prefix=".gt-diag-",
                                             delete=False) as out:
                temp = Path(out.name)
                os.chmod(temp, 0o600)
                out.write(content)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, target)
            temp = None
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        self._edits = validated
