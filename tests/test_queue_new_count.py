"""#1738: the header's "new" count comes from the live queue instead of
re-running the whole any-cat selection after every review."""
from routes.queue_manager import QueueManager

KEY = ("any_cat", 1, None)
TODAY = "2026-12-15"


def _mgr(cards):
    m = QueueManager()
    m.get_next(KEY, lambda: cards, TODAY, f"{TODAY}T10:00:00")
    return m


def test_counts_new_cards_and_drops_answered_and_buried():
    cards = [{"id": 1, "state": "review", "due": TODAY},
             {"id": 2, "state": "new", "due": TODAY},
             {"id": 3, "state": "new", "due": TODAY},
             {"id": 4, "state": "new", "due": TODAY}]
    m = _mgr(cards)
    assert m.count_new(KEY) == 3
    m.after_review(KEY, 2, {"state": "learning", "due": f"{TODAY}T10:10:00"})
    assert m.count_new(KEY) == 2          # answered new card is learning now
    m.after_review(KEY, 1, {"state": "review", "due": "2027-01-01"}, [3])
    assert m.count_new(KEY) == 1          # buried sibling no longer served
    m.soft_requeue(KEY, 4, f"{TODAY}T10:05:00")
    assert m.count_new(KEY) == 1          # requeued, still a new card


def test_no_live_queue_means_fallback():
    assert QueueManager().count_new(KEY) is None
