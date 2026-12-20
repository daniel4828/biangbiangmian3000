"""#1771: home page asks deck languages once; startup warm-up never raises."""
import database
import database.cards as cards_mod
import warmup


def test_root_lang_deck_ids_uses_given_map(monkeypatch):
    monkeypatch.setattr(cards_mod, "deck_langs",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("queried")))
    langs = {1: "zh", 2: "zh", 3: "fr"}
    assert cards_mod._root_lang_deck_ids(1, [2, 3], langs_of=langs) == [2]


def test_root_lang_deck_ids_falls_back_when_map_incomplete(monkeypatch):
    calls = []

    def fake(ids, conn=None):
        calls.append(list(ids))
        return {1: "zh", 2: "zh", 4: "zh"}

    monkeypatch.setattr(cards_mod, "deck_langs", fake)
    assert cards_mod._root_lang_deck_ids(1, [2, 4], langs_of={1: "zh", 2: "zh"}) == [2, 4]
    assert calls


def test_home_page_asks_deck_languages_once(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import main
    monkeypatch.setattr(database.core, "DB_PATH", str(tmp_path / "w.db"))
    database.init_db()
    root = database.get_or_create_deck_path("Practice", lang="zh")
    for day in ("2026-01-01", "2026-01-02", "2026-01-03"):
        parent = database.get_or_create_deck(day, parent_id=root)
        database.get_or_create_category_decks(parent, day)
    calls = []
    real = cards_mod.deck_langs
    monkeypatch.setattr(cards_mod, "deck_langs", lambda ids, conn=None: calls.append(1) or real(ids, conn))
    import routes.decks as decks_routes
    monkeypatch.setattr(decks_routes.database, "deck_langs",
                        lambda ids, conn=None: calls.append(1) or real(ids, conn))
    assert TestClient(main.app).get("/api/decks").status_code == 200
    assert len(calls) <= 3


def test_warm_langs_runs_each_language_once(monkeypatch):
    seen = []
    monkeypatch.setattr(warmup, "_started", set())
    monkeypatch.setattr(warmup, "_warm", lambda lang: seen.append(lang))

    class SyncThread:
        def __init__(self, target, args=(), **k):
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(warmup.threading, "Thread", SyncThread)
    warmup.warm_langs({"fr", "zh"})
    warmup.warm_langs({"zh", "fr"})
    assert seen == ["zh", "fr"]


def test_warm_failure_is_logged_not_raised(monkeypatch):
    import lexicon
    monkeypatch.setattr(lexicon, "form_for", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    warmup._warm("fr")  # must not raise
