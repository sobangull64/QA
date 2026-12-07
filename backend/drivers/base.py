"""Abstract driver interface and standardized deterministic execution results."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from backend.models import StepSchema


class DriverError(Exception):
    """Deterministic driver-level error (initialization, crash, or session failure)."""

    def __init__(
        self,
        message: str,
        *,
        failure_category: str = "session",
        expected: Optional[str] = None,
        actual: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.failure_category = failure_category
        self.expected = expected
        self.actual = actual


@dataclass
class StepExecutionResult:
    """Result returned by a driver after executing a single test step."""

    passed: bool
    duration_ms: int
    expected: Optional[str] = None
    actual: Optional[str] = None
    error_message: Optional[str] = None
    failure_category: str = "assertion"
    screenshot_path: Optional[str] = None


class BaseDriver(ABC):
    """Abstract interface implemented by Web, Mobile (Android/iOS), and Mock drivers."""

    def __init__(self, target_config: dict, artifacts_dir: Path, headless: bool = True) -> None:
        self.target_config = target_config or {}
        self.artifacts_dir = artifacts_dir
        self.headless = headless

    @abstractmethod
    def start(self) -> None:
        """Initialize the target session (browser, Appium session, or mock state)."""

    @abstractmethod
    def execute(self, step: StepSchema) -> StepExecutionResult:
        """Execute a single deterministic step and return a StepExecutionResult."""

    @abstractmethod
    def capture_failure(self, run_id: int, test_id: str, step_index: int) -> Optional[str]:
        """Capture a PNG failure screenshot into artifacts_dir and return its file path."""

    @abstractmethod
    def close(self) -> None:
        """Tear down the target session cleanly."""
