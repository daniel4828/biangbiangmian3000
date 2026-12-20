"""Static checks for the admin People settings page (#1748, T64)."""
import re
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
SETTINGS = (STATIC / "js" / "settings.js").read_text(encoding="utf-8")


def test_people_page_is_gated_on_is_admin():
    m = re.search(r"if \(([^)]*)\) pages\.people = ", SETTINGS)
    assert m, "pages.people must be added conditionally"
    assert "is_admin" in m.group(1)


def test_settings_references_every_admin_endpoint():
    for needle in ("/api/admin/accounts", "/api/admin/invitations",
                   "/disable", "/enable", "/recovery"):
        assert needle in SETTINGS, needle


def test_settings_script_tag_is_present():
    # Cache busting is done by the server now (content hash, #1764).
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert re.search(r"/static/js/settings\.js", html)


def test_mobile_css_has_people_block():
    css = (STATIC / "mobile.css").read_text(encoding="utf-8")
    assert "T64 admin people page" in css
