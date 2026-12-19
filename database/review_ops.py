"""Review operations (#1748, T21/T22): the table behind retry protection and the
persistent Undo, plus the card helpers the review path needs for them.

Everything here runs on the current account's learning database (get_db()), so
the rows are scoped to the account without an account column. The functions
are plain data in / data out; the review endpoint decides what to store.
"""
import hashlib
import json

from .core import get_db

# Operations kept per database. Older ones are purged on insert: Undo is meant
# for the last few ratings, not for a history.
MAX_REVIEW_OPERATIONS = 200

# Card columns a review (rating, leech suspension, "note for next time") can
# change. Undo writes exactly these back and nothing else, so unrelated edits
# made meanwhile (deck move, ...) survive.
REVIEW_CARD_COLUMNS = (
    "state", "due", "step_index", "interval", "ease", "repetitions", "lapses",
    "probation", "stability", "difficulty", "last_review",
    "learning_again_count", "is_leech", "leeched_at", "pre_suspend_state",
    "next_note",
)


def card_version(card: dict) -> str:
    """Short fingerprint of the scheduling state a client saw. A review sent
    with a different version was made on a card that changed since (another
    tab, another device)."""
    parts = [card.get(k) for k in
             ("state", "due", "step_index", "repetitions", "lapses", "last_review")]
    raw = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def get_card_row(card_id: int) -> dict | None:
    """The raw cards row (no joins): what Undo needs to put back."""
    conn = get_db()
    row = conn.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def restore_card_fields(card_id: int, row: dict) -> None:
    """Write the review-changed columns of a get_card_row() snapshot back."""
    cols = [c for c in REVIEW_CARD_COLUMNS if c in row]
    if not cols:
        raise ValueError("snapshot has no restorable card columns")
    conn = get_db()
    cur = conn.execute(
        f"UPDATE cards SET {', '.join(c + '=?' for c in cols)} WHERE id = ?",
        (*[row[c] for c in cols], card_id),
    )
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed != 1:
        raise ValueError(f"card {card_id} not found, cannot restore it")


def restore_sibling_schedule(card_id: int, *, due_before, due_after,
                             buried_before, buried_after) -> None:
    """Undo what a review did to one sibling: put `due` / `buried_until` back to
    the pre-review value, but only the fields that still hold the value the
    review wrote (a field changed since by something else is left alone)."""
    conn = get_db()
    conn.execute(
        """UPDATE cards
              SET due = CASE WHEN due IS ? THEN ? ELSE due END,
                  buried_until = CASE WHEN buried_until IS ? THEN ? ELSE buried_until END
            WHERE id = ?""",
        (due_after, due_before, buried_after, buried_before, card_id),
    )
    conn.commit()
    conn.close()


def get_newest_review_log_id(card_id: int) -> int | None:
    conn = get_db()
    row = conn.execute(
        "SELECT MAX(id) AS m FROM review_log WHERE card_id = ?", (card_id,)
    ).fetchone()
    conn.close()
    return row["m"]


# ---------------------------------------------------------------------------
# review_operations
# ---------------------------------------------------------------------------

def get_review_operation(op_id: str) -> dict | None:
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM review_operations WHERE op_id = ?", (op_id,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def insert_review_operation(op_id: str, card_id: int, log_id: int | None,
                            client_session: str | None,
                            response: dict, undo: dict) -> None:
    """Store one finished review and purge the oldest operations beyond
    MAX_REVIEW_OPERATIONS. Raises sqlite3.IntegrityError for a known op_id."""
    conn = get_db()
    conn.execute(
        """INSERT INTO review_operations
               (op_id, card_id, log_id, client_session, response_json, undo_json)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (op_id, card_id, log_id, client_session,
         json.dumps(response, ensure_ascii=False), json.dumps(undo, ensure_ascii=False)),
    )
    conn.execute(
        """DELETE FROM review_operations
            WHERE rowid NOT IN (SELECT rowid FROM review_operations
                                 ORDER BY rowid DESC LIMIT ?)""",
        (MAX_REVIEW_OPERATIONS,),
    )
    conn.commit()
    conn.close()


def get_latest_undoable_operation(client_session: str | None = None) -> dict | None:
    """Newest operation not yet undone: of one browser session, or (no session
    given) of the whole account."""
    conn = get_db()
    if client_session:
        row = conn.execute(
            """SELECT * FROM review_operations
                WHERE undone_at IS NULL AND client_session = ?
                ORDER BY rowid DESC LIMIT 1""", (client_session,)
        ).fetchone()
    else:
        row = conn.execute(
            """SELECT * FROM review_operations
                WHERE undone_at IS NULL ORDER BY rowid DESC LIMIT 1"""
        ).fetchone()
    conn.close()
    return dict(row) if row else None


def count_undoable_operations(client_session: str | None = None) -> int:
    conn = get_db()
    if client_session:
        row = conn.execute(
            """SELECT COUNT(*) AS n FROM review_operations
                WHERE undone_at IS NULL AND client_session = ?""", (client_session,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM review_operations WHERE undone_at IS NULL"
        ).fetchone()
    conn.close()
    return row["n"]


def mark_review_operation_undone(op_id: str, outcome: str = "undone") -> None:
    """Close an operation. outcome: 'undone' (reverted), 'skipped' (card changed
    since, nothing reverted) or 'card_deleted'."""
    if outcome not in ("undone", "skipped", "card_deleted"):
        raise ValueError(f"unknown undo outcome {outcome!r}")
    conn = get_db()
    cur = conn.execute(
        "UPDATE review_operations SET undone_at = datetime('now'), undo_outcome = ? "
        "WHERE op_id = ? AND undone_at IS NULL", (outcome, op_id)
    )
    conn.commit()
    changed = cur.rowcount
    conn.close()
    if changed != 1:
        raise ValueError(f"review operation {op_id!r} is already undone or missing")
