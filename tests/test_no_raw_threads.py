"""No raw background threads in app code (#1748, T11).

Threads do not inherit ContextVars, so a plain threading.Thread(...) or
executor.submit(...) loses the current account: in multi-user mode its first
database access fails closed, and any account-scoped registry it touches
raises. All app code must use account_context.spawn(...) / account_context.submit(...).

Allow-list: only work that never touches account data (each entry has a reason).
"""
import ast
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Directories that are not app code.
#  - tests: tests start their own threads on purpose (they test the context).
#  - .claude: agent skill tooling, not part of the application.
#  - .venv/venv/node_modules/.git/__pycache__/data: third-party or non-code.
# scripts/ is NOT excluded: it holds no thread code today, and a CLI that
# starts one should use spawn() too (CLIs run single-user mode anyway, where
# spawn() works without an account).
EXCLUDED_DIRS = {"tests", ".claude", ".venv", "venv", "node_modules", ".git",
                 "__pycache__", "data", "build", "dist"}

# The module that implements spawn()/submit() necessarily uses the raw primitives.
EXCLUDED_FILES = {"account_context.py"}

# (relative path, text that must appear on the offending source line) -> reason
ALLOWED = {
    ("scripts/bench_journeys.py", "threading.Thread(target=run_thread"):
        "benchmark: each thread binds its own account with account_context.use() "
        "inside run_thread; it is the point of the concurrency measurement",
    ("ai.py", "ex.submit(get_deepseek_balance)"):
        "provider balance fetch: env key + HTTP only, no account data (result is "
        "app-wide, to be exposed through admin routes only)",
    ("ai.py", "ex.submit(_get_alibaba_balance)"):
        "provider balance fetch: env key + HTTP only, no account data",
    ("warmup.py", "threading.Thread(target=_warm_all"):
        "startup warm-up (#1771): loads jieba / lexicon files, process-wide caches, "
        "no account data",
    ("warmup.py", "threading.Thread(target=_run"):
        "startup warm-up (#1771): runs at app startup without an account; reads the "
        "database only when multi-user mode is off (single database)",
    ("codex_sub.py", "threading.Thread(target=_reader"):
        "pipe reader of a subprocess's stdout feeding a queue; touches no account data",
    ("codex_sub.py", "threading.Thread(target=_warm"):
        "pre-starts a spare codex app-server for the dictionary (#1882): owner's Codex "
        "subscription, account-agnostic; quota is checked per call in ai.py",
    ("codex_sub.py", "threading.Thread(target=_keeper"):
        "keeps/refreshes the dictionary's spare codex process (#1882); no account data",
    ("matrix_bridge.py", "threading.Thread(target=_loop"):
        "control DB only, no learning account (Matrix poll loop for quota answers)",
    ("language_errors.py", "threading.Thread(target=_loop"):
        "daily loop (#1935): sets the owner's account itself with account_context.use() "
        "in run_due(); a background loop has no caller account to inherit",
    ("main.py", "threading.Thread(target=_do_restart"):
        "process restart (os.execv) after 0.3 s; touches no account data",
}


def _app_python_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        for name in filenames:
            if name.endswith(".py") and name not in EXCLUDED_FILES:
                yield os.path.join(dirpath, name)


def _is_account_context(node: ast.expr) -> bool:
    return isinstance(node, ast.Name) and node.id == "account_context"


def _offences(path: str) -> list[tuple[int, str]]:
    with open(path, encoding="utf-8") as fh:
        source = fh.read()
    lines = source.splitlines()
    out = []
    for node in ast.walk(ast.parse(source, filename=path)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        what = None
        if isinstance(func, ast.Attribute):
            if func.attr in ("Thread", "Timer") and isinstance(func.value, ast.Name) \
                    and func.value.id == "threading":
                what = f"threading.{func.attr}("
            elif func.attr == "submit" and not _is_account_context(func.value):
                what = ".submit("
            elif func.attr == "run_in_executor":
                what = ".run_in_executor("
        elif isinstance(func, ast.Name) and func.id in ("Thread", "Timer"):
            what = f"{func.id}("
        if what:
            out.append((node.lineno, lines[node.lineno - 1].strip()))
    return out


def test_no_raw_threads_or_executor_submits_in_app_code():
    violations = []
    used_allowances = set()
    for path in _app_python_files():
        rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
        for lineno, line in _offences(path):
            for (allowed_rel, snippet), _reason in ALLOWED.items():
                if rel == allowed_rel and snippet in line:
                    used_allowances.add((allowed_rel, snippet))
                    break
            else:
                violations.append(f"{rel}:{lineno}: {line}")
    assert not violations, (
        "Raw thread / executor.submit in app code loses the account context. "
        "Use account_context.spawn(...) / account_context.submit(executor, ...):\n  "
        + "\n  ".join(violations))
    # A stale allow-list entry would hide a future raw thread on that line.
    stale = set(ALLOWED) - used_allowances
    assert not stale, f"Unused allow-list entries (remove them): {sorted(stale)}"


def test_scanner_flags_raw_threads_and_accepts_account_context(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text(
        "import threading\n"
        "threading.Thread(target=f).start()\n"
        "pool.submit(f)\n"
        "account_context.spawn(f)\n"
        "account_context.submit(pool, f)\n"
    )
    found = _offences(str(bad))
    assert sorted(lineno for lineno, _ in found) == [2, 3]
