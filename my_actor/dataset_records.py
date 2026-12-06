"""One safe boundary between opportunity records and Apify dataset storage.

The crawler deliberately represents unknown dates and verification timestamps
as ``None``.  Apify dataset schemas, however, require a concrete value to
match a declared field type.  This module removes *optional* null fields (so
unknown remains unknown), makes supported Python values JSON-safe, and checks
declared field types before a record is sent to the platform.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
import json
from math import isfinite
from pathlib import Path
from typing import Any


class DatasetRecordError(ValueError):
    """A record cannot be represented safely by the Actor dataset schema."""


@dataclass(frozen=True)
class DatasetPushReport:
    attempted: int = 0
    saved: int = 0
    rejected: int = 0
    failures: tuple[str, ...] = ()

    @property
    def all_failed(self) -> bool:
        return self.attempted > 0 and self.saved == 0

    def as_dict(self) -> dict[str, object]:
        return {
            "attempted": self.attempted,
            "saved": self.saved,
            "rejected": self.rejected,
            "all_failed": self.all_failed,
            "failures": list(self.failures),
        }


def _record_type(record: Mapping[str, Any]) -> str:
    value = record.get("record_type")
    return value if isinstance(value, str) and value else "unknown"


def _normalise(value: Any, path: str, record_type: str) -> Any:
    if value is None:
        return None
    if isinstance(value, Enum):
        return _normalise(value.value, path, record_type)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bool) or isinstance(value, (str, int)):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise DatasetRecordError(
                f"record_type={record_type!r} field={path!r}: non-finite float is not JSON-safe"
            )
        return value
    if isinstance(value, Mapping):
        normalised: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            item_path = f"{path}.{key_text}" if path else key_text
            # Omission is the schema-compatible representation of an unknown
            # optional value.  It never changes an eligibility decision.
            if item is not None:
                normalised[key_text] = _normalise(item, item_path, record_type)
        return normalised
    if isinstance(value, (list, tuple, set, frozenset)):
        return [
            _normalise(item, f"{path}[{index}]", record_type)
            for index, item in enumerate(value)
            if item is not None
        ]
    raise DatasetRecordError(
        f"record_type={record_type!r} field={path!r}: unsupported value type {type(value).__name__}"
    )


def _schema() -> dict[str, Any]:
    path = Path(__file__).resolve().parent.parent / ".actor" / "dataset_schema.json"
    return json.loads(path.read_text(encoding="utf-8"))["fields"]


def _validate(value: Any, schema: Mapping[str, Any], path: str, record_type: str) -> None:
    expected = schema.get("type")
    type_matches = {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
        "null": value is None,
    }
    if isinstance(expected, str) and expected in type_matches and not type_matches[expected]:
        raise DatasetRecordError(
            f"record_type={record_type!r} field={path!r}: expected {expected}, got {type(value).__name__}"
        )
    if expected == "object" and isinstance(value, dict):
        for key, nested in schema.get("properties", {}).items():
            if key in value and isinstance(nested, Mapping):
                _validate(value[key], nested, f"{path}.{key}", record_type)
    if expected == "array" and isinstance(value, list) and isinstance(schema.get("items"), Mapping):
        for index, item in enumerate(value):
            _validate(item, schema["items"], f"{path}[{index}]", record_type)


def normalize_dataset_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Return a JSON-safe, schema-compatible copy of one dataset record."""
    if not isinstance(record, Mapping):
        raise DatasetRecordError(f"dataset record must be an object, got {type(record).__name__}")
    record_type = _record_type(record)
    normalised = _normalise(record, "", record_type)
    if not isinstance(normalised, dict):  # Defensive: mappings always become dicts.
        raise DatasetRecordError(f"record_type={record_type!r}: record normalised to a non-object")
    _validate(normalised, _schema(), "record", record_type)
    try:
        json.dumps(normalised, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise DatasetRecordError(f"record_type={record_type!r}: not JSON-serializable: {error}") from error
    return normalised


async def push_dataset_records(
    records: Iterable[Mapping[str, Any]],
    push: Callable[[dict[str, Any]], Awaitable[None]],
    *,
    log_error: Callable[[str], None],
) -> tuple[list[dict[str, Any]], DatasetPushReport]:
    """Normalise then persist records, accounting for every failed attempt."""
    saved_records: list[dict[str, Any]] = []
    failures: list[str] = []
    attempted = saved = rejected = 0
    for index, record in enumerate(records):
        attempted += 1
        record_type = _record_type(record)
        try:
            normalised = normalize_dataset_record(record)
            await push(normalised)
        except Exception as error:
            rejected += 1
            detail = f"Dataset record {index} ({record_type}) rejected: {error}"
            failures.append(detail)
            log_error(detail)
            continue
        saved += 1
        saved_records.append(normalised)
    return saved_records, DatasetPushReport(
        attempted=attempted, saved=saved, rejected=rejected, failures=tuple(failures)
    )


def raise_if_all_dataset_pushes_failed(report: DatasetPushReport, *, context: str) -> None:
    """Prevent a crawl with candidates but no persisted output from succeeding."""
    if report.all_failed:
        first = report.failures[0] if report.failures else "no detail available"
        raise RuntimeError(
            f"Dataset persistence failed for {context}: attempted={report.attempted}, "
            f"saved=0, rejected={report.rejected}. First error: {first}"
        )
