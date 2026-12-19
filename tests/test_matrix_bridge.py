"""Matrix bridge (T66): parsing, polling, texts, transaction ids. No network."""
import os
import re
import urllib.parse

import pytest

import matrix_bridge as mb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DANIEL = "@daniel:danielschreiber.eu"


def req(i, username, display, event_id=None, **kw):
    r = {"id": i, "account_id": f"a{i}", "username": username, "display_name": display, "day": "2026-12-19",
         "status": "pending", "share_at_request": 10.44, "grant_pct": None, "matrix_event_id": event_id,
         "created_at": "x"}
    r.update(kw)
    return r


class Fake:
    """Fake Matrix server + control settings + pending list."""

    def __init__(self, monkeypatch):
        self.sent = []          # (txn_id, body)
        self.events = []        # newest first, like dir=b
        self.marker = None
        self.pending = []
        self.decisions = []
        monkeypatch.setenv("BBM_MATRIX_TOKEN", "t")
        monkeypatch.setenv("BBM_MATRIX_ROOM", "!r:x")
        monkeypatch.delenv("BBM_MATRIX_DANIEL", raising=False)
        monkeypatch.setattr(mb, "_matrix", self.matrix)
        monkeypatch.setattr(mb, "_get_marker", lambda: self.marker)
        monkeypatch.setattr(mb, "_set_marker", self._set_marker)
        monkeypatch.setattr(mb, "_pending_requests", lambda: list(self.pending))

    def _set_marker(self, ts):
        self.marker = ts

    def matrix(self, method, path, body=None):
        if method == "GET":
            assert "/messages?dir=b&limit=50" in path
            return {"chunk": list(self.events)}
        txn = urllib.parse.unquote(path.rsplit("/", 1)[1])
        self.sent.append((txn, body["body"]))
        return {"event_id": f"$sent-{txn}"}

    def msg(self, ts, body, sender=DANIEL, reply_to=None, event_id=None):
        content = {"msgtype": "m.text", "body": body}
        if reply_to:
            content["m.relates_to"] = {"m.in_reply_to": {"event_id": reply_to}}
        self.events.insert(0, {"type": "m.room.message", "sender": sender, "origin_server_ts": ts,
                               "event_id": event_id or f"$e{ts}", "content": content})

    def decide(self, rid, status):
        self.decisions.append((rid, status))


@pytest.fixture
def fake(monkeypatch):
    return Fake(monkeypatch)


# ---------------------------------------------------------------- parsing

@pytest.mark.parametrize("text,verdict,name", [
    ("ok", "approved", ""), ("OK", "approved", ""), ("Okay", "approved", ""), ("ja", "approved", ""),
    ("Yes!", "approved", ""), ("👍", "approved", ""), ("👍🏽", "approved", ""),
    ("nein", "denied", ""), ("No", "denied", ""), ("nö", "denied", ""), ("👎", "denied", ""),
    ("ok anna", "approved", "anna"), ("OK Anna Maria", "approved", "anna maria"),
    ("nein @bob", "denied", "bob"), ("ja, anna", "approved", "anna"),
])
def test_parse_table(text, verdict, name):
    assert mb.parse_message({"body": text}) == (verdict, name, None)


@pytest.mark.parametrize("text", ["", "   ", "vielleicht", "okidoki", "danke ok", "hallo"])
def test_parse_non_decisions(text):
    assert mb.parse_message({"body": text}) is None
    assert mb.parse_message({}) is None


def test_parse_reply_relation_and_quote_stripping():
    content = {"body": "> <@bbm:x> 🔑 Anna möchte mehr KI\n> nein, nicht dieser\n\nok",
               "m.relates_to": {"m.in_reply_to": {"event_id": "$orig"}}}
    assert mb.parse_message(content) == ("approved", "", "$orig")


def test_parse_only_quoted_is_not_a_decision():
    assert mb.parse_message({"body": "> ok\n> ja"}) is None


# ---------------------------------------------------------------- resolving

def test_resolve_one_many_none():
    a, b = req("1", "anna", "Anna"), req("2", "bob", "Bobby")
    assert mb.resolve_request([a], "", None) == ("ok", a)
    assert mb.resolve_request([a, b], "", None) == ("ambiguous", None)
    assert mb.resolve_request([], "", None) == ("none", None)


def test_resolve_by_username_and_display_name():
    a, b = req("1", "anna", "Anna Maria"), req("2", "bob", "Bobby")
    assert mb.resolve_request([a, b], "bob", None) == ("ok", b)
    assert mb.resolve_request([a, b], "anna maria", None) == ("ok", a)
    assert mb.resolve_request([a, b], "bobby", None) == ("ok", b)
    assert mb.resolve_request([a, b], "carl", None) == ("ambiguous", None)


def test_resolve_reply_wins_over_name():
    a, b = req("1", "anna", "Anna", "$ea"), req("2", "bob", "Bob", "$eb")
    assert mb.resolve_request([a, b], "anna", "$eb") == ("ok", b)


# ---------------------------------------------------------------- texts / txn ids

def test_request_text_exact():
    text = mb.request_text(req("1", "anna", "Anna", share_at_request=10.4), {"display_name": "Anna", "username": "anna"})
    assert text == ("🔑 Anna möchte mehr KI für heute (verbraucht: 10,4 % des 5-h-Fensters, erlaubt 10 %). "
                    "Antworte mit „ok“ (+10 %) oder „nein“.")


def test_confirmation_and_clarification_texts():
    assert mb.confirmation_text("Anna", "approved", 10) == "✅ Anna: +10 % für heute."
    assert mb.confirmation_text("Anna", "denied", 10) == "❌ Anna: abgelehnt."
    assert mb.clarification_text(["Anna", "Bob"]) == "Mehrere Anfragen offen: Anna, Bob. Antworte mit „ok <name>“."


def test_txn_ids():
    assert mb.quota_txn("7") == "bbm-quota-7"
    assert mb.decision_txn("7", "approved") == "bbm-decision-7-approved"
    assert mb.ask_txn("$ev") == "bbm-ask-$ev"


def test_send_quota_request_uses_txn_and_returns_event_id(fake):
    r = req("7", "anna", "Anna")
    ev = mb.send_quota_request(r, {"display_name": "Anna", "username": "anna"})
    assert ev == "$sent-bbm-quota-7"
    assert fake.sent[0][0] == "bbm-quota-7"
    assert "Anna" in fake.sent[0][1]


def test_send_quota_request_swallows_errors(fake, monkeypatch):
    def boom(*a, **k):
        raise mb.MatrixError("down")
    monkeypatch.setattr(mb, "_matrix", boom)
    assert mb.send_quota_request(req("7", "a", "A"), {"display_name": "A"}) is None


def test_not_configured_is_noop(monkeypatch):
    monkeypatch.delenv("BBM_MATRIX_TOKEN", raising=False)
    monkeypatch.delenv("BBM_MATRIX_ROOM", raising=False)
    calls = []
    monkeypatch.setattr(mb, "_matrix", lambda *a, **k: calls.append(a))
    assert mb.configured() is False
    assert mb.send_quota_request(req("1", "a", "A"), {"display_name": "A"}) is None
    assert mb.poll_once(lambda *a: None) == 0
    assert mb.start_loop() is False
    assert calls == []


# ---------------------------------------------------------------- polling

def test_first_run_sets_marker_and_handles_nothing(fake):
    fake.pending = [req("1", "anna", "Anna")]
    fake.msg(1000, "ok")
    fake.msg(2000, "ok")
    assert mb.poll_once(fake.decide) == 0
    assert fake.marker == 2000
    assert fake.decisions == [] and fake.sent == []


def test_first_run_empty_room_sets_marker(fake):
    assert mb.poll_once(fake.decide) == 0
    assert fake.marker is not None


def test_new_message_decides_and_confirms_once(fake):
    fake.marker = 1000
    fake.pending = [req("1", "anna", "Anna")]
    fake.msg(1000, "ok")      # old, not newer than marker
    fake.msg(2000, "ok")
    assert mb.poll_once(fake.decide) == 1
    assert fake.decisions == [("1", "approved")]
    assert fake.sent == [("bbm-decision-1-approved", "✅ Anna: +10 % für heute.")]
    assert fake.marker == 2000
    # second poll: nothing new
    assert mb.poll_once(fake.decide) == 0
    assert len(fake.decisions) == 1 and len(fake.sent) == 1


def test_deny(fake):
    fake.marker = 1
    fake.pending = [req("1", "anna", "Anna")]
    fake.msg(5, "nein")
    assert mb.poll_once(fake.decide) == 1
    assert fake.decisions == [("1", "denied")]
    assert fake.sent == [("bbm-decision-1-denied", "❌ Anna: abgelehnt.")]


def test_other_senders_ignored_but_marker_advances(fake):
    fake.marker = 1
    fake.pending = [req("1", "anna", "Anna")]
    fake.msg(5, "ok", sender="@mallory:evil")
    assert mb.poll_once(fake.decide) == 0
    assert fake.decisions == [] and fake.marker == 5


def test_many_pending_asks_once_and_name_resolves(fake):
    fake.marker = 1
    fake.pending = [req("1", "anna", "Anna"), req("2", "bob", "Bob")]
    fake.msg(5, "ok", event_id="$amb")
    assert mb.poll_once(fake.decide) == 0
    assert fake.sent == [("bbm-ask-$amb", "Mehrere Anfragen offen: Anna, Bob. Antworte mit „ok <name>“.")]
    fake.msg(6, "ok bob")
    assert mb.poll_once(fake.decide) == 1
    assert fake.decisions == [("2", "approved")]


def test_reply_to_request_message(fake):
    fake.marker = 1
    fake.pending = [req("1", "anna", "Anna", "$ea"), req("2", "bob", "Bob", "$eb")]
    fake.msg(5, "> <@bbm:x> 🔑 ...\n\nnein", reply_to="$eb")
    assert mb.poll_once(fake.decide) == 1
    assert fake.decisions == [("2", "denied")]


def test_resolve_reply_to_unknown_event_never_falls_back():
    a, b = req("1", "anna", "Anna", "$ea"), req("2", "bob", "Bob", "$eb")
    assert mb.resolve_request([a], "", "$old") == ("none", None)       # single pending, but not this one
    assert mb.resolve_request([a, b], "anna", "$old") == ("none", None)  # name does not rescue it
    assert mb.resolve_request([a], "", None) == ("ok", a)              # non-replies keep the old rules


def test_reply_to_a_decided_request_decides_nobody(fake):
    fake.marker = 1
    fake.pending = [req("2", "bob", "Bob", "$eb")]
    fake.msg(5, "> <@bbm:x> 🔑 Anna ...\n\nok", reply_to="$ea", event_id="$r1")
    assert mb.poll_once(fake.decide) == 0
    assert fake.decisions == []
    assert fake.sent == [("bbm-ask-$r1", "Diese Anfrage ist nicht mehr offen.")]


def test_request_text_uses_the_real_allowed_percent_after_a_grant():
    text = mb.request_text(req("1", "anna", "Anna", share_at_request=19.2, allowed_pct=20.0),
                           {"display_name": "Anna", "username": "anna"})
    assert "erlaubt 20 %" in text and "erlaubt 10 %" not in text


def test_plain_ok_without_pending_is_silent(fake):
    fake.marker = 1
    fake.msg(5, "ok")
    assert mb.poll_once(fake.decide) == 0
    assert fake.decisions == [] and fake.sent == []
    assert fake.marker == 5


def test_decide_exception_does_not_block_later_messages(fake):
    fake.marker = 1
    fake.pending = [req("1", "anna", "Anna"), req("2", "bob", "Bob")]
    fake.msg(5, "ok anna")
    fake.msg(6, "ok bob")

    def decide(rid, status):
        if rid == "1":
            raise RuntimeError("db locked")
        fake.decisions.append((rid, status))

    assert mb.poll_once(decide) == 1
    assert fake.decisions == [("2", "approved")]
    assert fake.marker == 6
    # the failed one produced no confirmation
    assert [t for t, _ in fake.sent] == ["bbm-decision-2-approved"]


def test_default_decide_calls_codex_quota(fake, monkeypatch):
    import sys
    import types
    calls = []
    stub = types.ModuleType("codex_quota")
    stub.decide_request = lambda rid, status, by: calls.append((rid, status, by)) or {"grant_pct": 10}
    monkeypatch.setitem(sys.modules, "codex_quota", stub)
    fake.marker = 1
    fake.pending = [req("1", "anna", "Anna")]
    fake.msg(5, "ja")
    assert mb.poll_once() == 1
    assert calls == [("1", "approved", "matrix")]


def test_grant_from_decide_result_in_confirmation(fake):
    fake.marker = 1
    fake.pending = [req("1", "anna", "Anna")]
    fake.msg(5, "ok")
    mb.poll_once(lambda rid, st: {"grant_pct": 15})
    assert fake.sent[0][1] == "✅ Anna: +15 % für heute."


# ---------------------------------------------------------------- deploy script

def test_setup_script_safe():
    path = os.path.join(ROOT, "deploy", "bbm-chat-einrichten.sh")
    assert os.path.isfile(path)
    text = open(path, encoding="utf-8").read()
    assert "set -euo pipefail" in text
    assert "BBM_MATRIX_TOKEN" in text and "BBM_MATRIX_ROOM" in text
    assert "把以上全部输出发给 Claude。" in text.strip().splitlines()[-1]
    leaking = [ln for ln in text.splitlines()
               if re.match(r"\s*(echo|printf)\b", ln) and re.search(r"\$\{?\w*(TOKEN|PASSWORD)", ln, re.I)]
    assert not leaking, leaking
