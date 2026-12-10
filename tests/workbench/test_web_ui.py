"""Pilot plan C11 static checks, applied to the Workbench's browser client:
served at `/ui` with a strict CSP, no inline script or style, nothing loaded
from another origin, no token persisted anywhere, no markup built from
strings, and no authorization logic in the page."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

from server.gateway.web_ui import SECURITY_HEADERS, WEB_ROOT

FILES = sorted(p for p in WEB_ROOT.rglob("*") if p.is_file())
JS = [p for p in FILES if p.suffix == ".js"]


def test_the_client_exists_and_is_plain_files():
    assert (WEB_ROOT / "index.html").is_file()
    assert JS, "no modules"
    assert not (WEB_ROOT / "package.json").exists() and not (WEB_ROOT / "node_modules").exists()


class _InlineContent(HTMLParser):
    """Finds inline script, style and event handlers the way a browser
    tokenizes them: tag and attribute names are case-insensitive, and an end
    tag may carry whitespace or junk (`</SCRIPT >`, `</script foo>`)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_script = False
        self.script_text: list[str] = []
        self.style_tags = 0
        self.style_attrs: list[str] = []
        self.handlers: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        # HTMLParser lower-cases tag and attribute names.
        if tag == "script":
            self.in_script = True
        if tag == "style":
            self.style_tags += 1
        for name, _ in attrs:
            if name == "style":
                self.style_attrs.append(tag)
            if name.startswith("on"):
                self.handlers.append(f"{tag}[{name}]")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self.in_script = False

    def handle_data(self, data: str) -> None:
        if self.in_script:
            self.script_text.append(data)


def test_no_inline_script_or_style_and_no_other_origin():
    html = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
    found = _InlineContent()
    found.feed(html)
    found.close()
    assert "".join(found.script_text).strip() == "", "inline script"
    assert found.style_tags == 0 and not found.style_attrs, f"inline style: {found.style_attrs}"
    assert not found.handlers, f"inline event handler: {found.handlers}"
    for path in FILES:
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"https?://", text), f"{path.name} references another origin"


def test_no_token_persistence_no_string_markup_no_eval():
    for path in JS:
        text = path.read_text(encoding="utf-8")
        for forbidden in ("localStorage", "sessionStorage", "document.cookie", "indexedDB", "innerHTML",
                          "outerHTML", "insertAdjacentHTML", "eval(", "new Function", "setAttribute(\"style\""):
            assert forbidden not in text, f"{path.name} uses {forbidden}"


def test_no_authorization_logic_in_the_client():
    # The page renders what the server says; it never decides a tier, a
    # capability or whether something is allowed.
    for path in JS:
        text = path.read_text(encoding="utf-8")
        for forbidden in ("risk_tier", "low_read", "consequential", "grant", "capabilit" + "y_id"):
            assert forbidden not in text, f"{path.name} mentions {forbidden}"


async def test_ui_is_served_with_the_security_headers(make_harness):
    h = await make_harness()
    for path in ("/ui/", "/ui/js/app.js", "/ui/styles.css"):
        resp = await h.client.get(path)
        assert resp.status_code == 200, path
        for name, value in SECURITY_HEADERS.items():
            assert resp.headers[name] == value
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "unsafe" not in csp
    assert (await h.client.get("/ui/../pyproject.toml")).status_code == 404
