"""Renders the report data into one HTML file.

Script and style are inlined and pinned with sha256 hashes in a Content-Security-Policy that
forbids every other resource, so the report cannot load or send anything over the network.
The data is embedded as an inert JSON block; the UI only ever writes text via textContent.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from importlib.resources import files
from typing import Any

_PLACEHOLDER = re.compile(r"\{\{([A-Z]+)\}\}")


def asset(name: str) -> str:
    return files("review_map.report").joinpath("assets", name).read_text(encoding="utf-8")


def embed_json(data: Any) -> str:
    """JSON that is safe inside <script type="application/json"> (cannot close the element)."""
    text = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def csp_hash(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def render_html(data: dict[str, Any]) -> str:
    script, style = asset("app.js"), asset("app.css")
    for name, text, closing in (("app.js", script, "</script"), ("app.css", style, "</style")):
        if closing in text.lower():
            raise ValueError(f"{name} must not contain {closing}")
    csp = (f"default-src 'none'; script-src '{csp_hash(script)}'; style-src '{csp_hash(style)}'; "
           "img-src data:; base-uri 'none'; form-action 'none'")
    meta = data["meta"]
    values = {
        "CSP": html.escape(csp, quote=False).replace('"', "&quot;"),
        "TITLE": html.escape(f"Review map: {meta['head']['ref']} vs {meta['base']['ref']} ({meta['repository']})"),
        "STYLE": style,
        "SCRIPT": script,
        "DATA": embed_json(data),
    }
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], asset("template.html"))
