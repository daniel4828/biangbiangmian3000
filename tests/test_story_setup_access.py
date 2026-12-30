import pytest
from fastapi import HTTPException

import account_context
from routes.story import _check_setup_access, get_story, regenerate_story


@pytest.mark.parametrize("route", [get_story, regenerate_story])
@pytest.mark.parametrize("options", [{"mode": "qa"}, {"model": "custom"}, {"batch_size": 5}])
def test_member_cannot_override_story_settings(monkeypatch, route, options):
    monkeypatch.setenv("MULTI_USER", "1")
    with account_context.use(account_context.Account("member", "", "")):
        with pytest.raises(HTTPException) as exc:
            route(1, "unified", **options)
        assert exc.value.status_code == 403


def test_member_defaults_and_admin_controls(monkeypatch):
    monkeypatch.setenv("MULTI_USER", "1")
    with account_context.use(account_context.Account("member", "", "")):
        _check_setup_access("story", None, None)
    with account_context.use(account_context.Account("admin", "", "", is_admin=True)):
        _check_setup_access("qa", "custom", 5)
