"""Deterministic YAML, JSON, and form payload parser & schema validator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import yaml
from pydantic import ValidationError

from backend.models import SuiteResponse, TestSuiteORM, TestSuiteSchema


class SuiteValidationException(Exception):
    """Raised when a suite payload fails YAML/JSON parsing or Pydantic schema validation."""

    def __init__(self, message: str, errors: Optional[list[dict[str, Any]]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.errors = errors or []


def format_pydantic_errors(exc: ValidationError) -> list[dict[str, Any]]:
    """Convert Pydantic ValidationError into clean deterministic field error dicts."""
    formatted: list[dict[str, Any]] = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", [])) or "root"
        formatted.append(
            {
                "field": loc,
                "message": err.get("msg", "Invalid value"),
                "type": err.get("type", "value_error"),
            }
        )
    return formatted


def detect_format(raw_text: str, explicit_format: Optional[str] = None) -> str:
    """Detect whether raw suite text is JSON or YAML."""
    if explicit_format:
        fmt = explicit_format.strip().lower()
        if fmt in {"yaml", "yml"}:
            return "yaml"
        if fmt == "json":
            return "json"
        raise SuiteValidationException(f"Unsupported format '{explicit_format}'. Use 'yaml' or 'json'.")

    stripped = raw_text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        return "json"
    return "yaml"


def parse_raw_to_dict(raw_text: str, fmt: Optional[str] = None) -> tuple[dict[str, Any], str]:
    """Parse raw YAML or JSON text into a Python dictionary."""
    if not raw_text or not raw_text.strip():
        raise SuiteValidationException("Suite content is empty.", [{"field": "content", "message": "Empty content"}])

    detected = detect_format(raw_text, fmt)
    try:
        if detected == "json":
            data = json.loads(raw_text)
        else:
            data = yaml.safe_load(raw_text)
    except json.JSONDecodeError as exc:
        raise SuiteValidationException(
            f"Invalid JSON syntax at line {exc.lineno}, column {exc.colno}: {exc.msg}",
            [{"field": f"line:{exc.lineno}", "message": exc.msg}],
        ) from exc
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        loc = f"line:{mark.line + 1}" if mark else "yaml"
        raise SuiteValidationException(
            f"Invalid YAML syntax: {exc}",
            [{"field": loc, "message": str(exc)}],
        ) from exc

    if not isinstance(data, dict):
        raise SuiteValidationException(
            "Suite root must be a YAML/JSON object containing suite_name, platform, and tests.",
            [{"field": "root", "message": "Expected a mapping/object at root."}],
        )
    return data, detected


def validate_suite_dict(payload: dict[str, Any]) -> TestSuiteSchema:
    """Validate a Python dict against TestSuiteSchema."""
    try:
        return TestSuiteSchema.model_validate(payload)
    except ValidationError as exc:
        errors = format_pydantic_errors(exc)
        summary = "; ".join(f"{e['field']}: {e['message']}" for e in errors[:5])
        raise SuiteValidationException(f"Schema validation failed: {summary}", errors) from exc


def parse_and_validate_suite(
    raw_text: str, fmt: Optional[str] = None
) -> tuple[TestSuiteSchema, str]:
    """Parse raw YAML/JSON text and validate against TestSuiteSchema."""
    data, detected = parse_raw_to_dict(raw_text, fmt)
    schema = validate_suite_dict(data)
    return schema, detected


def dump_suite_yaml(suite: TestSuiteSchema) -> str:
    """Serialize a validated TestSuiteSchema cleanly to YAML."""
    data = suite.model_dump(mode="json", exclude_none=True)
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def orm_to_suite_response(orm_obj: TestSuiteORM) -> SuiteResponse:
    """Convert a TestSuiteORM row into a SuiteResponse DTO."""
    target_config = json.loads(orm_obj.target_config_json or "{}")
    tests = json.loads(orm_obj.tests_json or "[]")
    return SuiteResponse(
        id=orm_obj.id,
        suite_name=orm_obj.suite_name,
        platform=orm_obj.platform,
        target_config=target_config,
        tests=tests,
        raw_content=orm_obj.raw_content,
        source_format=orm_obj.source_format,
        created_at=orm_obj.created_at,
        updated_at=orm_obj.updated_at,
    )


def load_suite_file(path: Path) -> tuple[TestSuiteSchema, str, str]:
    """Read and validate a YAML/JSON suite file from disk."""
    raw = path.read_text(encoding="utf-8")
    ext = path.suffix.lower().lstrip(".")
    fmt = "json" if ext == "json" else "yaml"
    schema, detected = parse_and_validate_suite(raw, fmt=fmt)
    return schema, raw, detected
