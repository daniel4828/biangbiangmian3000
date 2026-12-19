#!/usr/bin/env python3
"""Repeatable performance baseline for the main user journeys (T70, step 1).

Run from the repo root:

    .venv/bin/python scripts/bench_journeys.py --sizes small,large --repeat 20 --out bench.json

What it does
- Builds throwaway databases in a tempfile.mkdtemp() directory (never data/).
  small = tests/legacy_fixtures.build_legacy_db as is (~270 cards);
  large = the same, scaled to ~20,000 cards / ~200,000 review_log rows.
- Every size runs in its OWN subprocess, so "cold" really is the first call after
  the app was started (fresh interpreter, fresh queue/caches).
- Journeys (see worker_size): startup, decks, review start, rating, next card,
  search, browse-words, browse of the biggest deck, stats, story fetch.
- For each request: time, response size and number of SQL statements (counted
  with sqlite3 set_trace_callback on every connection the app opens).
- --concurrency N: N threads, each with its OWN small database bound through
  account_context (multi-user style), each doing ratings + next-card loops.
- Prints a table, writes the same data as JSON to --out, exits 0 (non-zero only
  if the script itself cannot run).

No network: DISABLE_AI=1, TTS is never called.
Note on SQL counts: the trace callback also sees BEGIN/COMMIT and statements of
the transaction proxy, so counts are "statements the engine executed", not
"statements the code wrote".
"""
import argparse
import contextlib
import json
import math
import os
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REQUEST_TIMEOUT_S = 120          # one request must not hang the benchmark
TARGET_CARDS = 20_000
TARGET_REVIEWS = 200_000
CATEGORIES = ("listening", "reading", "creating")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _percentile(values, p):
    v = sorted(values)
    if not v:
        return None
    idx = min(len(v) - 1, max(0, math.ceil(p / 100 * len(v)) - 1))
    return v[idx]


def _median(values):
    return statistics.median(values) if values else None


@contextlib.contextmanager
def _deadline(seconds):
    """Raise TimeoutError if the block runs longer (main thread, Linux/macOS)."""
    if not hasattr(signal, "SIGALRM") or threading.current_thread() is not threading.main_thread():
        yield
        return

    def _handler(signum, frame):
        raise TimeoutError(f"request exceeded {seconds}s")

    old = signal.signal(signal.SIGALRM, _handler)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


class _SqlCounter:
    """Callable for Connection.set_trace_callback; counts executed statements."""

    def __init__(self):
        self.n = 0
        self._lock = threading.Lock()

    def __call__(self, _statement):
        with self._lock:
            self.n += 1

    def reset(self):
        with self._lock:
            self.n = 0


def _prepare_env(db_path):
    """Environment the app must see BEFORE database/main are imported."""
    for var in ("MULTI_USER", "AUTH_USERNAME", "AUTH_PASSWORD"):
        os.environ.pop(var, None)
    os.environ["DB_PATH"] = db_path
    os.environ["DISABLE_AI"] = "1"
    for sub in (ROOT, os.path.join(ROOT, "tests")):
        if sub not in sys.path:
            sys.path.insert(0, sub)
    os.chdir(ROOT)      # main.py mounts "static" relative to the cwd


# ---------------------------------------------------------------------------
# Data: scaled database
# ---------------------------------------------------------------------------

def build_scaled_db(path, factor, log_mult=1):
    """Multiply entries/cards/review_log of an existing legacy DB `factor` times.

    The original rows stay (copy 0); copies 1..factor-1 get a new entry
    (word_zh gets a '#k' suffix because of UNIQUE(word_zh, lang)), its cards
    (UNIQUE(word_id, category) is kept) and the review_log rows of each card
    (repeated `log_mult` times). Everything happens in one transaction.

    Raw SQL is used here on purpose: this only seeds a THROWAWAY database in a
    temp directory, the app code itself still goes through database/.
    """
    import account_context
    from database import core

    old_path = core.DB_PATH
    core.DB_PATH = path
    try:
        with account_context.use(None):
            conn = core.get_db()
            try:
                def cols(table):
                    return [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")
                            if r["name"] != "id"]

                ecols, ccols, lcols = cols("entries"), cols("cards"), cols("review_log")
                entries = conn.execute("SELECT * FROM entries ORDER BY id").fetchall()
                cards_by_word = {}
                for c in conn.execute("SELECT * FROM cards ORDER BY id"):
                    cards_by_word.setdefault(c["word_id"], []).append(c)
                logs_by_card = {}
                for lg in conn.execute("SELECT * FROM review_log ORDER BY id"):
                    logs_by_card.setdefault(lg["card_id"], []).append(lg)

                e_ins = (f"INSERT INTO entries ({', '.join(ecols)}) "
                         f"VALUES ({', '.join('?' * len(ecols))})")
                c_ins = (f"INSERT INTO cards ({', '.join(ccols)}) "
                         f"VALUES ({', '.join('?' * len(ccols))})")
                l_ins = (f"INSERT INTO review_log ({', '.join(lcols)}) "
                         f"VALUES ({', '.join('?' * len(lcols))})")
                i_word = ecols.index("word_zh")
                i_wid = ccols.index("word_id")
                i_card = lcols.index("card_id")

                for k in range(1, factor):
                    for e in entries:
                        vals = [e[c] for c in ecols]
                        vals[i_word] = f"{e['word_zh']}#{k}"
                        new_word = conn.execute(e_ins, vals).lastrowid
                        for c in cards_by_word.get(e["id"], []):
                            cv = [c[col] for col in ccols]
                            cv[i_wid] = new_word
                            new_card = conn.execute(c_ins, cv).lastrowid
                            rows = []
                            for lg in logs_by_card.get(c["id"], []):
                                lv = [lg[col] for col in lcols]
                                lv[i_card] = new_card
                                rows.append(lv)
                            if rows:
                                conn.executemany(l_ins, rows * log_mult)
                conn.commit()
            finally:
                conn.close()
    finally:
        core.DB_PATH = old_path


def _count_rows(core):
    conn = core.get_db()
    try:
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("entries", "cards", "review_log")}
    finally:
        conn.close()


def _pick_targets(core, database):
    """Choose the deck/category the journeys use. Read-only; raw SQL is fine here
    (bench setup on a throwaway DB). Returns dict with:
      review_deck/review_cat/lang : parent deck + category with the most due cards
      story_deck                  : the leaf deck of that pair
      big_deck                    : parent deck with the most cards (browse)"""
    today = database.anki_today().isoformat()
    conn = core.get_db()
    try:
        row = conn.execute(
            "SELECT c.deck_id AS leaf, c.category AS cat, COALESCE(d.parent_id, c.deck_id) AS parent, "
            "COUNT(*) AS n FROM cards c JOIN decks d ON d.id = c.deck_id "
            "WHERE c.state IN ('review', 'learning', 'relearn') AND substr(c.due, 1, 10) <= ? "
            "GROUP BY c.deck_id, c.category ORDER BY n DESC LIMIT 1", (today,)).fetchone()
        if row is None:
            raise RuntimeError("no due cards in the benchmark database")
        big = conn.execute(
            "SELECT COALESCE(d.parent_id, c.deck_id) AS parent, COUNT(*) AS n "
            "FROM cards c JOIN decks d ON d.id = c.deck_id "
            "GROUP BY COALESCE(d.parent_id, c.deck_id) ORDER BY n DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    return {
        "review_deck": row["parent"], "review_cat": row["cat"], "due_cards": row["n"],
        "lang": database.get_deck_lang(row["parent"]),
        "story_deck": row["leaf"], "big_deck": big["parent"], "big_deck_cards": big["n"],
    }


# ---------------------------------------------------------------------------
# Worker: one size
# ---------------------------------------------------------------------------

def _summarise(journey, size, samples, note=None, error=None):
    """samples: list of dicts {ms, bytes, sql, status}; first one is the cold call."""
    row = {"journey": journey, "size": size, "cold_ms": None, "warm_median_ms": None,
           "p95_ms": None, "bytes": None, "sql": None, "status": None,
           "n_warm": 0, "note": note, "error": error}
    if samples:
        warm = samples[1:] or samples
        row.update(
            cold_ms=round(samples[0]["ms"], 2),
            warm_median_ms=round(_median([s["ms"] for s in warm]), 2),
            p95_ms=round(_percentile([s["ms"] for s in warm], 95), 2),
            bytes=int(_median([s["bytes"] for s in warm])),
            sql=int(_median([s["sql"] for s in warm])),
            status=samples[-1]["status"], n_warm=len(samples) - 1)
    return row


def worker_size(args):
    size, workdir, result_path = args.size, args.workdir, args.result
    db_path = os.path.join(workdir, f"{size}", "srs.db")
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    _prepare_env(db_path)

    # ---- 1. data -------------------------------------------------------
    import account_context
    import legacy_fixtures
    from database import core
    import database

    t0 = time.perf_counter()
    facts = legacy_fixtures.build_legacy_db(db_path)
    if size == "large":
        factor = max(1, round(TARGET_CARDS / facts["cards"]))
        log_mult = max(1, round(TARGET_REVIEWS / max(1, facts["reviews"] * factor)))
        print(f"[{size}] scaling x{factor} (review_log x{log_mult}) ...", file=sys.stderr, flush=True)
        build_scaled_db(db_path, factor, log_mult)
    print(f"[{size}] database built in {time.perf_counter() - t0:.1f}s", file=sys.stderr, flush=True)
    core.DB_PATH = db_path
    with account_context.use(None):
        counts = _count_rows(core)
        targets = _pick_targets(core, database)
    print(f"[{size}] rows {counts}, targets {targets}", file=sys.stderr, flush=True)

    # ---- 2. startup (fresh interpreter, see worker_probe) --------------------
    rows = []
    probe = subprocess.run(
        [sys.executable, os.path.abspath(__file__), "--worker", "probe", "--db", db_path],
        cwd=ROOT, capture_output=True, text=True, timeout=600)
    if probe.returncode != 0:
        raise RuntimeError(f"startup probe failed:\n{probe.stderr[-2000:]}")
    p = json.loads(probe.stdout.strip().splitlines()[-1])
    for name, ms in (("startup_import_main", p["import_main_ms"]),
                     ("init_db_existing_first", p["init_db_first_ms"]),
                     ("init_db_existing_second", p["init_db_second_ms"])):
        rows.append({"journey": name, "size": size, "cold_ms": round(ms, 2), "warm_median_ms": None,
                     "p95_ms": None, "bytes": None, "sql": None, "status": None,
                     "n_warm": 0, "note": "fresh process", "error": None})

    # ---- 3. app in this process ---------------------------------------------
    import main
    if main.app is None:
        raise RuntimeError("main.app is None (FastAPI not installed?)")
    from fastapi.testclient import TestClient
    os.chdir(workdir)       # stray relative writes (e.g. init_db's "data") stay in the temp dir

    counter = _SqlCounter()
    orig_open = core._open_connection

    def traced_open(path):
        conn = orig_open(path)
        conn.set_trace_callback(counter)
        return conn

    # get_db() AND transaction() both call _open_connection through core's module
    # globals, so patching it there reaches every connection (even in modules that
    # did `from .core import get_db`).
    core._open_connection = traced_open

    client = TestClient(main.app, raise_server_exceptions=False)
    repeat = args.repeat

    def call(method, url, params=None):
        counter.reset()
        t = time.perf_counter()
        with _deadline(REQUEST_TIMEOUT_S):
            r = client.request(method, url, params=params)
        ms = (time.perf_counter() - t) * 1000
        sql = counter.n
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {url} {params or ''} -> HTTP {r.status_code}: {r.text[:200]}")
        try:
            body = r.json()
        except ValueError:
            body = None
        return {"ms": ms, "bytes": len(r.content), "sql": sql, "status": r.status_code, "json": body}

    def run(journey, fn, note=None):
        """fn(i) -> sample; i = 0 is the cold call. Errors are recorded, not fatal."""
        samples = []
        try:
            for i in range(repeat + 1):
                samples.append(fn(i))
            rows.append(_summarise(journey, size, samples, note))
        except Exception as exc:        # recorded in the result, never swallowed silently
            msg = f"{type(exc).__name__}: {exc}"
            print(f"[{size}] {journey} FAILED: {msg}", file=sys.stderr, flush=True)
            rows.append(_summarise(journey, size, samples, note, error=msg))
        return samples

    deck, cat, lang = targets["review_deck"], targets["review_cat"], targets["lang"]
    today_url = f"/api/today/{deck}/{cat}"
    today_params = {"lang": lang}

    # 2. decks
    run("decks", lambda i: call("GET", "/api/decks"))

    # 3. start review (cold = very first queue build)
    first = run("review_start", lambda i: call("GET", today_url, today_params),
                note=f"deck={deck} cat={cat} due={targets['due_cards']}")

    # 4 + 5. rating and next card: each repeat rates the card that was served last
    card = (first[-1]["json"] or {}).get("card") if first else None
    rate_samples, next_samples, loop_err = [], [], None
    try:
        for i in range(repeat + 1):
            if not card:
                loop_err = f"queue exhausted after {i} ratings"
                break
            cid = card.get("id", card.get("card_id"))
            if cid is None:
                raise RuntimeError(f"served card has no id, keys: {sorted(card)[:12]}")
            rate_samples.append(call("POST", "/api/review", {
                "card_id": cid, "rating": 3, "op_id": uuid.uuid4().hex,
                "client_session": "bench", "lang": lang}))
            nxt = call("GET", today_url, today_params)
            next_samples.append(nxt)
            card = (nxt["json"] or {}).get("card")
    except Exception as exc:
        loop_err = f"{type(exc).__name__}: {exc}"
        print(f"[{size}] rating loop FAILED: {loop_err}", file=sys.stderr, flush=True)
    rows.append(_summarise("review_rating", size, rate_samples, "POST /api/review rating=3", loop_err))
    rows.append(_summarise("review_next_card", size, next_samples, "GET today right after rating", loop_err))

    # 6. search + browse-words
    run("search_words", lambda i: call("GET", "/api/search-words", {"q": "字词"}), note="q=字词")
    run("browse_words", lambda i: call("GET", "/api/browse-words"))

    # 7. browse the biggest deck
    run("browse_big_deck", lambda i: call("GET", "/api/browse", {"deck_id": targets["big_deck"]}),
        note=f"deck={targets['big_deck']} cards={targets['big_deck_cards']}")

    # 8. statistics
    run("stats", lambda i: call("GET", "/api/stats"))

    # 9. story fetch, AI is disabled: must answer from the cache or with null
    run("story_fetch", lambda i: call(
        "GET", f"/api/story/{targets['story_deck']}/{cat}", {"lang": lang}),
        note="DISABLE_AI=1, expected null or cached story")

    with open(result_path, "w", encoding="utf-8") as f:
        json.dump({"size": size, "counts": counts, "targets": targets, "rows": rows}, f)


def worker_probe(args):
    """Fresh interpreter: time `import main` and init_db() on an existing DB."""
    _prepare_env(args.db)
    t = time.perf_counter()
    import main  # noqa: F401  (builds the app at import time)
    import_ms = (time.perf_counter() - t) * 1000
    import database
    os.chdir(os.path.dirname(args.db))      # init_db() makes a relative "data" dir
    t = time.perf_counter()
    database.init_db()
    first = (time.perf_counter() - t) * 1000
    t = time.perf_counter()
    database.init_db()
    second = (time.perf_counter() - t) * 1000
    print(json.dumps({"import_main_ms": import_ms, "init_db_first_ms": first,
                      "init_db_second_ms": second}))


# ---------------------------------------------------------------------------
# Worker: concurrency
# ---------------------------------------------------------------------------

def worker_concurrency(args):
    n_threads, workdir, result_path = args.concurrency, args.workdir, args.result
    base = os.path.join(workdir, "conc-base", "srs.db")
    os.makedirs(os.path.dirname(base), exist_ok=True)
    _prepare_env(base)

    import account_context
    import legacy_fixtures
    from account_context import Account
    from database import core
    import database
    import routes.review as review     # imported while MULTI_USER is still off

    legacy_fixtures.build_legacy_db(base)      # checkpointed, safe to copy as one file
    accounts = []
    for n in range(n_threads):
        d = os.path.join(workdir, f"acct{n}")
        os.makedirs(os.path.join(d, "files"), exist_ok=True)
        shutil.copyfile(base, os.path.join(d, "learning.db"))
        accounts.append(Account(id=f"bench{n}", db_path=os.path.join(d, "learning.db"),
                                files_root=os.path.join(d, "files")))
    os.chdir(workdir)
    os.environ["MULTI_USER"] = "1"      # same as tests/test_account_memory_isolation: per-account queues

    loops = 20
    results = [None] * n_threads
    barrier = threading.Barrier(n_threads + 1)

    def run_thread(idx, acct):
        res = {"account": acct.id, "rating_ms": [], "next_ms": [], "locked": 0, "errors": []}
        results[idx] = res
        try:
            with account_context.use(acct):
                t = _pick_targets(core, database)
                deck, cat, lang = t["review_deck"], t["review_cat"], t["lang"]
                barrier.wait(timeout=120)
                for _ in range(loops):
                    t0 = time.perf_counter()
                    card = review.get_today(deck, cat, lang)["card"]
                    res["next_ms"].append((time.perf_counter() - t0) * 1000)
                    if not card:
                        res["errors"].append("queue exhausted")
                        break
                    t0 = time.perf_counter()
                    review.submit_review(card_id=card["id"], rating=3, op_id=uuid.uuid4().hex,
                                         client_session=acct.id, lang=lang)
                    res["rating_ms"].append((time.perf_counter() - t0) * 1000)
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}"
            if "locked" in msg.lower():
                res["locked"] += 1
            res["errors"].append(msg)
            try:
                barrier.abort()
            except Exception:
                pass

    threads = [threading.Thread(target=run_thread, args=(i, a), name=a.id) for i, a in enumerate(accounts)]
    for th in threads:
        th.start()
    barrier.wait(timeout=120)
    wall0 = time.perf_counter()
    for th in threads:
        th.join()
    wall = time.perf_counter() - wall0

    out = {"threads": n_threads, "loops": loops, "wall_s": round(wall, 3), "per_thread": [], "locked_errors": 0}
    for res in results:
        out["locked_errors"] += res["locked"]
        out["per_thread"].append({
            "account": res["account"],
            "rating_median_ms": round(_median(res["rating_ms"]) or 0, 2),
            "rating_p95_ms": round(_percentile(res["rating_ms"], 95) or 0, 2),
            "next_median_ms": round(_median(res["next_ms"]) or 0, 2),
            "next_p95_ms": round(_percentile(res["next_ms"], 95) or 0, 2),
            "ratings_done": len(res["rating_ms"]), "errors": res["errors"]})
    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(out, f)


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

def _run_worker(kind, workdir, extra):
    result = os.path.join(workdir, f"result-{kind}-{extra.get('size', '')}.json")
    cmd = [sys.executable, os.path.abspath(__file__), "--worker", kind,
           "--workdir", workdir, "--result", result,
           "--repeat", str(extra["repeat"]), "--concurrency", str(extra["concurrency"])]
    if "size" in extra:
        cmd += ["--size", extra["size"]]
    proc = subprocess.run(cmd, cwd=ROOT, timeout=3 * 3600)
    if proc.returncode != 0:
        raise SystemExit(f"worker {kind} {extra.get('size', '')} failed (exit {proc.returncode}), see output above")
    with open(result, encoding="utf-8") as f:
        return json.load(f)


def _print_table(rows):
    head = ("journey", "size", "cold ms", "warm med", "p95 ms", "bytes", "SQL", "note")
    table = [head]
    for r in rows:
        def f(v):
            return "-" if v is None else (f"{v:.1f}" if isinstance(v, float) else str(v))
        note = r.get("error") and f"ERROR: {r['error']}" or (r.get("note") or "")
        table.append((r["journey"], r["size"], f(r["cold_ms"]), f(r["warm_median_ms"]),
                      f(r["p95_ms"]), f(r["bytes"]), f(r["sql"]), note[:70]))
    widths = [max(len(str(row[i])) for row in table) for i in range(len(head) - 1)]
    for row in table:
        print("  ".join(str(row[i]).ljust(widths[i]) for i in range(len(head) - 1)) + "  " + row[-1])


def main_cli():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sizes", default="small,large")
    ap.add_argument("--repeat", type=int, default=20)
    ap.add_argument("--concurrency", type=int, default=3, help="threads with their own DB (0 = skip)")
    ap.add_argument("--out", default="bench.json")
    # internal
    ap.add_argument("--worker", choices=("size", "probe", "concurrency"))
    ap.add_argument("--size")
    ap.add_argument("--workdir")
    ap.add_argument("--result")
    ap.add_argument("--db")
    args = ap.parse_args()

    if args.worker == "size":
        return worker_size(args)
    if args.worker == "probe":
        return worker_probe(args)
    if args.worker == "concurrency":
        return worker_concurrency(args)

    sizes = [s.strip() for s in args.sizes.split(",") if s.strip()]
    for s in sizes:
        if s not in ("small", "large"):
            raise SystemExit(f"unknown size {s!r} (use small,large)")

    workdir = tempfile.mkdtemp(prefix="bench-journeys-")
    print(f"working directory (deleted at the end): {workdir}", file=sys.stderr)
    try:
        extra = {"repeat": args.repeat, "concurrency": args.concurrency}
        all_rows, meta = [], {}
        for size in sizes:
            print(f"== size {size} ==", file=sys.stderr, flush=True)
            res = _run_worker("size", workdir, {**extra, "size": size})
            all_rows += res["rows"]
            meta[size] = {"counts": res["counts"], "targets": res["targets"]}

        # N+1 suspects: SQL count grows by more than 3x from small to large.
        suspects = []
        by = {(r["journey"], r["size"]): r for r in all_rows}
        if "small" in sizes and "large" in sizes:
            for (journey, size), r in by.items():
                if size != "small":
                    continue
                big = by.get((journey, "large"))
                if big and r["sql"] and big["sql"] and big["sql"] > 3 * r["sql"]:
                    suspects.append({"journey": journey, "sql_small": r["sql"], "sql_large": big["sql"],
                                     "factor": round(big["sql"] / r["sql"], 1)})

        concurrency = None
        if args.concurrency > 0:
            print(f"== concurrency x{args.concurrency} ==", file=sys.stderr, flush=True)
            concurrency = _run_worker("concurrency", workdir, extra)

        print()
        _print_table(all_rows)
        print()
        if suspects:
            print("N+1 suspects (SQL count > 3x small -> large):")
            for s in suspects:
                print(f"  {s['journey']}: {s['sql_small']} -> {s['sql_large']} (x{s['factor']})")
        else:
            print("N+1 suspects: none" if len(sizes) == 2 else "N+1 check needs both sizes")
        if concurrency:
            print(f"\nconcurrency: {concurrency['threads']} threads x {concurrency['loops']} loops, "
                  f"wall {concurrency['wall_s']}s, 'database is locked' errors: {concurrency['locked_errors']}")
            for t in concurrency["per_thread"]:
                print(f"  {t['account']}: rating med {t['rating_median_ms']} / p95 {t['rating_p95_ms']} ms, "
                      f"next med {t['next_median_ms']} / p95 {t['next_p95_ms']} ms, "
                      f"ratings {t['ratings_done']}, errors {t['errors'] or '-'}")

        out = {"repeat": args.repeat, "sizes": sizes, "python": sys.version.split()[0],
               "meta": meta, "rows": all_rows, "n_plus_one_suspects": suspects,
               "concurrency": concurrency}
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2, ensure_ascii=False)
        print(f"\nwritten: {args.out}")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main_cli() or 0)
