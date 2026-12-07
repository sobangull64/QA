"""Pydantic schemas and SQLAlchemy ORM models for Deterministic QA Automation."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "qa_automation.db"
DB_URL = os.environ.get("QA_DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH.as_posix()}")

IS_SQLITE = DB_URL.startswith("sqlite")
SQLITE_BUSY_TIMEOUT_S = 30

engine = create_engine(
    DB_URL,
    connect_args={"check_same_thread": False, "timeout": SQLITE_BUSY_TIMEOUT_S} if IS_SQLITE else {},
    future=True,
)

if IS_SQLITE:

    @event.listens_for(engine, "connect")
    def _configure_sqlite(dbapi_conn, _record) -> None:
        """WAL lets the API read while worker threads write runs; enforce FK rules (SET NULL / CASCADE)."""
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Base declarative class for SQLAlchemy ORM models."""


class PlatformType(str, Enum):
    WEB = "web"
    ANDROID = "android"
    IOS = "ios"
    MOCK = "mock"


class SeverityLevel(str, Enum):
    MINOR = "minor"
    MID = "mid"
    MAJOR = "major"


class ActionType(str, Enum):
    OPEN = "open"
    CLICK = "click"
    TYPE = "type"
    CLEAR = "clear"
    WAIT = "wait"
    PRESS_BACK = "press_back"
    ASSERT_TEXT_CONTAINS = "assert_text_contains"
    ASSERT_TEXT_EQUALS = "assert_text_equals"
    ASSERT_VISIBLE = "assert_visible"
    ASSERT_URL_CONTAINS = "assert_url_contains"
    ASSERT_STATUS = "assert_status"


class LocatorStrategy(str, Enum):
    CSS = "css"
    XPATH = "xpath"
    ID = "id"
    ACCESSIBILITY_ID = "accessibility_id"
    CLASS_NAME = "class_name"
    TEXT = "text"  # visible text / label / placeholder / accessibility name (plain-English steps)


LOCATOR_REQUIRED_ACTIONS = {
    ActionType.CLICK,
    ActionType.TYPE,
    ActionType.CLEAR,
    ActionType.ASSERT_TEXT_CONTAINS,
    ActionType.ASSERT_TEXT_EQUALS,
    ActionType.ASSERT_VISIBLE,
}

# Actions a platform's driver cannot execute. Keep in sync with frontend/js/core.js.
PLATFORM_UNSUPPORTED_ACTIONS: dict[PlatformType, set[ActionType]] = {
    PlatformType.ANDROID: {ActionType.ASSERT_STATUS},
    PlatformType.IOS: {ActionType.ASSERT_STATUS},
}


# ---------------------------------------------------------------------------
# SQLAlchemy ORM Models
# ---------------------------------------------------------------------------


class TestSuiteORM(Base):
    __tablename__ = "test_suites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    suite_name: Mapped[str] = mapped_column(String(255), nullable=False)
    platform: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    target_config_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    tests_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    raw_content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_format: Mapped[str] = mapped_column(String(16), nullable=False, default="yaml")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    # No delete cascade: deleting a suite keeps its run history (runs get suite_id = NULL).
    runs: Mapped[list["TestRunORM"]] = relationship(back_populates="suite")


class TestRunORM(Base):
    __tablename__ = "test_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    suite_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("test_suites.id", ondelete="SET NULL"), nullable=True
    )
    suite_name: Mapped[str] = mapped_column(String(255), nullable=False)
    platform: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    headless: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    total_tests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    passed_tests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_tests: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    major_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    minor_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    suite: Mapped[Optional["TestSuiteORM"]] = relationship(back_populates="runs")
    step_results: Mapped[list["TestStepResultORM"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="TestStepResultORM.id"
    )
    errors: Mapped[list["TestErrorORM"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="TestErrorORM.id"
    )


class TestStepResultORM(Base):
    __tablename__ = "test_step_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    test_id: Mapped[str] = mapped_column(String(64), nullable=False)
    test_name: Mapped[str] = mapped_column(String(255), nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    by: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    selector: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expected: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actual: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    screenshot_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    run: Mapped["TestRunORM"] = relationship(back_populates="step_results")


class TestErrorORM(Base):
    __tablename__ = "test_errors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("test_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    test_id: Mapped[str] = mapped_column(String(64), nullable=False)
    test_name: Mapped[str] = mapped_column(String(255), nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    failure_category: Mapped[str] = mapped_column(String(64), nullable=False, default="assertion")
    expected: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    actual: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    screenshot_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    run: Mapped["TestRunORM"] = relationship(back_populates="errors")


def init_db() -> None:
    """Create all SQLite tables if they do not yet exist."""
    Base.metadata.create_all(bind=engine)


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------


class StepSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    action: ActionType
    by: Optional[LocatorStrategy] = None
    selector: Optional[str] = None
    value: Optional[Any] = None
    expected: Optional[Any] = None
    timeout_ms: int = Field(default=5000, ge=100, le=120000)
    retries: int = Field(default=0, ge=0, le=5)
    severity: Optional[SeverityLevel] = None
    stop_on_fail: bool = False

    @field_validator("by", mode="before")
    @classmethod
    def _empty_by_to_none(cls, val: Any) -> Any:
        if val == "":
            return None
        return val

    @field_validator("severity", mode="before")
    @classmethod
    def _empty_severity_to_none(cls, val: Any) -> Any:
        if val == "":
            return None
        return val

    @model_validator(mode="after")
    def _validate_step_requirements(self) -> "StepSchema":
        if self.action in LOCATOR_REQUIRED_ACTIONS and not self.selector:
            raise ValueError(f"Action '{self.action.value}' requires a non-empty 'selector'.")
        if self.action in LOCATOR_REQUIRED_ACTIONS and self.by is None:
            self.by = LocatorStrategy.CSS
        if self.action == ActionType.TYPE and self.value is None:
            raise ValueError("Action 'type' requires 'value'.")
        if self.action in {
            ActionType.ASSERT_TEXT_CONTAINS,
            ActionType.ASSERT_TEXT_EQUALS,
            ActionType.ASSERT_URL_CONTAINS,
            ActionType.ASSERT_STATUS,
        } and self.expected is None and self.value is not None:
            self.expected = self.value
        if self.action in {
            ActionType.ASSERT_TEXT_CONTAINS,
            ActionType.ASSERT_TEXT_EQUALS,
            ActionType.ASSERT_URL_CONTAINS,
            ActionType.ASSERT_STATUS,
        } and self.expected is None:
            raise ValueError(f"Action '{self.action.value}' requires 'expected'.")
        return self


class TestCaseSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=255)
    default_severity: Optional[SeverityLevel] = None
    steps: list[StepSchema] = Field(..., min_length=1)

    @field_validator("default_severity", mode="before")
    @classmethod
    def _empty_default_severity_to_none(cls, val: Any) -> Any:
        if val == "":
            return None
        return val


class TestSuiteSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    suite_name: str = Field(..., min_length=1, max_length=255)
    platform: PlatformType
    target_config: dict[str, Any] = Field(default_factory=dict)
    tests: list[TestCaseSchema] = Field(..., min_length=1)

    @model_validator(mode="after")
    def _validate_target_config(self) -> "TestSuiteSchema":
        cfg = self.target_config or {}
        if self.platform == PlatformType.WEB:
            if not (cfg.get("url") or cfg.get("base_url")):
                # Allow steps to pass full URL in 'open' if base_url omitted,
                # but normalize key presence for consistency.
                has_open_url = any(
                    step.action == ActionType.OPEN and (step.value or step.selector)
                    for test in self.tests
                    for step in test.steps
                )
                if not has_open_url:
                    raise ValueError(
                        "Web suite requires 'target_config.url' (or 'base_url') or an 'open' step with a URL."
                    )
        elif self.platform == PlatformType.ANDROID:
            has_apk = bool(cfg.get("apk_path"))
            has_pkg = bool(cfg.get("appPackage") and cfg.get("appActivity"))
            if not (has_apk or has_pkg):
                raise ValueError(
                    "Android suite requires either 'apk_path' or both 'appPackage' and 'appActivity' in target_config."
                )
        elif self.platform == PlatformType.IOS:
            has_app = bool(cfg.get("app_path") or cfg.get("ipa_path"))
            has_bundle = bool(cfg.get("bundleId"))
            if not (has_app or has_bundle):
                raise ValueError(
                    "iOS suite requires either 'app_path'/'ipa_path' or 'bundleId' in target_config."
                )
        return self

    @model_validator(mode="after")
    def _validate_actions_supported(self) -> "TestSuiteSchema":
        unsupported = PLATFORM_UNSUPPORTED_ACTIONS.get(self.platform, set())
        for test in self.tests:
            for idx, step in enumerate(test.steps, start=1):
                if step.action in unsupported:
                    raise ValueError(
                        f"Test '{test.id}' step {idx}: action '{step.action.value}' "
                        f"is not supported on {self.platform.value}."
                    )
        return self


class SuiteResponse(BaseModel):
    id: int
    suite_name: str
    platform: PlatformType
    target_config: dict[str, Any]
    tests: list[TestCaseSchema]
    raw_content: str
    source_format: str
    created_at: datetime
    updated_at: datetime


class ImportSuiteRequest(BaseModel):
    content: str = Field(..., min_length=1)
    format: Optional[str] = None  # 'yaml' | 'json' | None (auto-detect)


class ValidateSuiteRequest(BaseModel):
    content: Optional[str] = None
    format: Optional[str] = None
    payload: Optional[dict[str, Any]] = None


class RunSuiteRequest(BaseModel):
    headless: Optional[bool] = None


class ErrorItemSchema(BaseModel):
    id: int
    test_id: str
    test_name: str
    step_index: int
    action: str
    severity: SeverityLevel
    failure_category: str
    expected: Optional[str] = None
    actual: Optional[str] = None
    error_message: str
    screenshot_url: Optional[str] = None
    created_at: datetime


class StepResultItemSchema(BaseModel):
    id: int
    test_id: str
    test_name: str
    step_index: int
    action: str
    by: Optional[str] = None
    selector: Optional[str] = None
    status: str
    severity: Optional[str] = None
    duration_ms: int
    expected: Optional[str] = None
    actual: Optional[str] = None
    error_message: Optional[str] = None
    screenshot_url: Optional[str] = None


class GroupedErrorsSchema(BaseModel):
    major: list[ErrorItemSchema] = Field(default_factory=list)
    mid: list[ErrorItemSchema] = Field(default_factory=list)
    minor: list[ErrorItemSchema] = Field(default_factory=list)


class RunDetailResponse(BaseModel):
    id: int
    suite_id: Optional[int]
    suite_name: str
    platform: str
    status: str
    headless: bool
    total_tests: int
    passed_tests: int
    failed_tests: int
    major_count: int
    mid_count: int
    minor_count: int
    duration_ms: int
    started_at: datetime
    finished_at: Optional[datetime]
    grouped_errors: GroupedErrorsSchema
    step_results: list[StepResultItemSchema]
