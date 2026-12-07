"""Structured JSON and standalone downloadable HTML report generator."""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from backend.models import (
    ErrorItemSchema,
    GroupedErrorsSchema,
    RunDetailResponse,
    SeverityLevel,
    StepResultItemSchema,
    TestRunORM,
)


def _artifact_url(rel_path: Optional[str]) -> Optional[str]:
    if not rel_path:
        return None
    normalized = rel_path.replace("\\", "/").lstrip("/")
    return f"/artifacts/{normalized}"


def build_run_detail(db: Session, run_id: int) -> Optional[RunDetailResponse]:
    """Load run details from SQLite with errors deterministically grouped into major, mid, minor."""
    run = db.get(TestRunORM, run_id)
    if run is None:
        return None

    major_list: list[ErrorItemSchema] = []
    mid_list: list[ErrorItemSchema] = []
    minor_list: list[ErrorItemSchema] = []

    for err in run.errors:
        item = ErrorItemSchema(
            id=err.id,
            test_id=err.test_id,
            test_name=err.test_name,
            step_index=err.step_index,
            action=err.action,
            severity=SeverityLevel(err.severity),
            failure_category=err.failure_category,
            expected=err.expected,
            actual=err.actual,
            error_message=err.error_message,
            screenshot_url=_artifact_url(err.screenshot_path),
            created_at=err.created_at,
        )
        if item.severity == SeverityLevel.MAJOR:
            major_list.append(item)
        elif item.severity == SeverityLevel.MID:
            mid_list.append(item)
        else:
            minor_list.append(item)

    steps = [
        StepResultItemSchema(
            id=s.id,
            test_id=s.test_id,
            test_name=s.test_name,
            step_index=s.step_index,
            action=s.action,
            by=s.by,
            selector=s.selector,
            status=s.status,
            severity=s.severity,
            duration_ms=s.duration_ms,
            expected=s.expected,
            actual=s.actual,
            error_message=s.error_message,
            screenshot_url=_artifact_url(s.screenshot_path),
        )
        for s in run.step_results
    ]

    return RunDetailResponse(
        id=run.id,
        suite_id=run.suite_id,
        suite_name=run.suite_name,
        platform=run.platform,
        status=run.status,
        headless=run.headless,
        total_tests=run.total_tests,
        passed_tests=run.passed_tests,
        failed_tests=run.failed_tests,
        major_count=len(major_list),
        mid_count=len(mid_list),
        minor_count=len(minor_list),
        duration_ms=run.duration_ms,
        started_at=run.started_at,
        finished_at=run.finished_at,
        grouped_errors=GroupedErrorsSchema(major=major_list, mid=mid_list, minor=minor_list),
        step_results=steps,
    )


def export_run_json(db: Session, run_id: int) -> Optional[dict]:
    """Return structured JSON-serializable report dict for a run."""
    detail = build_run_detail(db, run_id)
    if detail is None:
        return None
    return detail.model_dump(mode="json")


def _embed_screenshot_data_uri(artifacts_dir: Path, screenshot_url: Optional[str]) -> Optional[str]:
    if not screenshot_url:
        return None
    rel = screenshot_url.removeprefix("/artifacts/").lstrip("/")
    img_path = artifacts_dir / rel
    if not img_path.exists():
        return None
    encoded = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _render_error_section(
    title: str,
    badge_color: str,
    border_color: str,
    errors: list[ErrorItemSchema],
    artifacts_dir: Path,
) -> str:
    if not errors:
        return f"""
        <section class="section" style="border-color:{border_color};">
          <div class="section-header">
            <span class="badge" style="background:{badge_color};">{html.escape(title)}</span>
            <span class="count">0 errors</span>
          </div>
          <p class="empty">No {html.escape(title.lower())} recorded.</p>
        </section>
        """

    rows = []
    for err in errors:
        data_uri = _embed_screenshot_data_uri(artifacts_dir, err.screenshot_url)
        img_html = (
            f'<a href="{data_uri}" target="_blank"><img src="{data_uri}" alt="Failure screenshot" class="thumb"/></a>'
            if data_uri
            else '<span class="muted">No screenshot</span>'
        )
        rows.append(
            f"""
            <tr>
              <td class="mono">{html.escape(err.test_id)}</td>
              <td>{html.escape(err.test_name)}</td>
              <td class="mono">#{err.step_index}</td>
              <td class="mono">{html.escape(err.action)}</td>
              <td>
                <div><strong>Expected:</strong> {html.escape(err.expected or '-')}</div>
                <div><strong>Actual:</strong> {html.escape(err.actual or '-')}</div>
                <div class="err-msg">{html.escape(err.error_message)}</div>
              </td>
              <td>{img_html}</td>
            </tr>
            """
        )

    return f"""
    <section class="section" style="border-color:{border_color};">
      <div class="section-header">
        <span class="badge" style="background:{badge_color};">{html.escape(title)}</span>
        <span class="count">{len(errors)} error(s)</span>
      </div>
      <table>
        <thead>
          <tr>
            <th>Test ID</th>
            <th>Test Name</th>
            <th>Step</th>
            <th>Action</th>
            <th>Expected vs. Actual / Error</th>
            <th>Screenshot</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows)}
        </tbody>
      </table>
    </section>
    """


def export_run_html(db: Session, run_id: int, artifacts_dir: Path) -> Optional[str]:
    """Generate a self-contained downloadable HTML report with embedded failure screenshots."""
    detail = build_run_detail(db, run_id)
    if detail is None:
        return None

    major_html = _render_error_section(
        "MAJOR ERRORS", "#dc2626", "#7f1d1d", detail.grouped_errors.major, artifacts_dir
    )
    mid_html = _render_error_section(
        "MID ERRORS", "#d97706", "#78350f", detail.grouped_errors.mid, artifacts_dir
    )
    minor_html = _render_error_section(
        "MINOR ERRORS", "#2563eb", "#1e3a8a", detail.grouped_errors.minor, artifacts_dir
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>QA Report — {html.escape(detail.suite_name)} (Run #{detail.id})</title>
  <style>
    body {{ font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background:#09090b; color:#e4e4e7; margin:0; padding:32px; }}
    .container {{ max-width: 1200px; margin: 0 auto; }}
    h1 {{ font-size: 24px; margin: 0 0 6px; color: #fafafa; }}
    .meta {{ color: #a1a1aa; font-size: 13px; margin-bottom: 24px; }}
    .kpis {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 28px; }}
    .kpi {{ background: #18181b; border: 1px solid #27272a; border-radius: 10px; padding: 16px; }}
    .kpi .label {{ font-size: 12px; color: #a1a1aa; text-transform: uppercase; letter-spacing: .05em; }}
    .kpi .val {{ font-size: 28px; font-weight: 700; margin-top: 6px; }}
    .section {{ background: #111114; border: 1px solid #27272a; border-left-width: 4px; border-radius: 10px; padding: 18px; margin-bottom: 20px; }}
    .section-header {{ display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }}
    .badge {{ color: #fff; font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 999px; letter-spacing: .06em; }}
    .count {{ color: #a1a1aa; font-size: 13px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th, td {{ text-align: left; padding: 10px 12px; border-top: 1px solid #27272a; vertical-align: top; }}
    th {{ color: #a1a1aa; font-size: 11px; text-transform: uppercase; letter-spacing: .05em; border-top: none; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
    .err-msg {{ color: #fca5a5; margin-top: 6px; }}
    .thumb {{ width: 140px; height: auto; border-radius: 6px; border: 1px solid #3f3f46; }}
    .empty, .muted {{ color: #71717a; font-size: 13px; margin: 4px 0 0; }}
  </style>
</head>
<body>
  <div class="container">
    <h1>{html.escape(detail.suite_name)} — Execution Report</h1>
    <div class="meta">
      Run #{detail.id} &bull; Platform: <strong>{html.escape(detail.platform.upper())}</strong> &bull;
      Status: <strong>{html.escape(detail.status.upper())}</strong> &bull;
      Duration: {detail.duration_ms} ms
    </div>
    <div class="kpis">
      <div class="kpi"><div class="label">Total Tests</div><div class="val">{detail.total_tests}</div></div>
      <div class="kpi"><div class="label">Passed</div><div class="val" style="color:#34d399;">{detail.passed_tests}</div></div>
      <div class="kpi"><div class="label">Major Errors</div><div class="val" style="color:#f87171;">{detail.major_count}</div></div>
      <div class="kpi"><div class="label">Mid Errors</div><div class="val" style="color:#fbbf24;">{detail.mid_count}</div></div>
      <div class="kpi"><div class="label">Minor Errors</div><div class="val" style="color:#60a5fa;">{detail.minor_count}</div></div>
    </div>
    {major_html}
    {mid_html}
    {minor_html}
  </div>
</body>
</html>
"""
