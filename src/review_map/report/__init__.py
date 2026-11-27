"""HTML report: a single self-contained file with inline assets and no network access at runtime."""

from __future__ import annotations

from review_map.report.data import build_report
from review_map.report.render import render_html

__all__ = ["build_report", "render_html"]
