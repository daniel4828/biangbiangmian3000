"""Per-request account context for multi-user mode (#1748, T10).

This module imports nothing from the app, so any module may import it.

The current account lives in a ContextVar. database.core.get_db() resolves the
database file from it and FAILS CLOSED: with MULTI_USER on, a database access
without an account raises NoAccountError and never falls back to the owner's
database. With MULTI_USER off (tests, development, CLI) nothing changes.

Threads do not inherit ContextVars. Use spawn() / submit() instead of a plain
threading.Thread / executor.submit() whenever the work needs the account.
"""

import contextvars
import os
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Generic, Optional, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Account:
    id: str
    db_path: str
    files_root: str
    is_admin: bool = False
    is_owner: bool = False


class NoAccountError(RuntimeError):
    """Raised in multi-user mode when something needs an account but none is set."""


def multi_user_enabled() -> bool:
    """True when the MULTI_USER env var is 1/true/yes. Read at call time."""
    return os.environ.get("MULTI_USER", "").strip().lower() in ("1", "true", "yes")


_current: contextvars.ContextVar[Optional[Account]] = contextvars.ContextVar(
    "account_context_current", default=None
)


def current() -> Optional[Account]:
    return _current.get()


def require() -> Account:
    account = _current.get()
    if account is None:
        raise NoAccountError(
            "No account is set for this operation (multi-user mode fails closed)"
        )
    return account


@contextmanager
def use(account: Optional[Account]):
    """Set the current account for the block; use(None) explicitly clears it.
    Nesting-safe: the previous value is restored even after an exception."""
    token = _current.set(account)
    try:
        yield account
    finally:
        _current.reset(token)


def scope_key() -> str:
    """Key for per-account caches: the account id; "" for single-user mode
    without an account; NoAccountError in multi-user mode without an account."""
    account = _current.get()
    if account is not None:
        return account.id
    if multi_user_enabled():
        raise NoAccountError(
            "No account is set for this operation (multi-user mode fails closed)"
        )
    return ""


class AccountScoped(Generic[T]):
    """One lazily created instance of T per account scope."""

    def __init__(self, factory: Callable[[], T]):
        self._factory = factory
        self._items: dict[str, T] = {}
        self._lock = threading.Lock()

    def get(self) -> T:
        key = scope_key()
        with self._lock:
            if key not in self._items:
                self._items[key] = self._factory()
            return self._items[key]

    def peek(self, account_id: str) -> Optional[T]:
        with self._lock:
            return self._items.get(account_id)

    def drop(self, account_id: str) -> None:
        with self._lock:
            self._items.pop(account_id, None)

    def clear_all(self) -> None:
        with self._lock:
            self._items.clear()


def spawn(target, *, args=(), kwargs=None, daemon=True, name=None) -> threading.Thread:
    """Start a thread that runs inside a copy of the caller's context, so the
    current account travels along. In multi-user mode a missing account raises
    here, in the calling thread."""
    if multi_user_enabled():
        require()
    ctx = contextvars.copy_context()
    thread = threading.Thread(
        target=ctx.run,
        args=(target, *args),
        kwargs=dict(kwargs or {}),
        daemon=daemon,
        name=name,
    )
    thread.start()
    return thread


def submit(executor, fn, *args, **kwargs):
    """executor.submit() that carries the current account into the worker.
    A fresh context copy per call: one Context cannot be entered twice at once."""
    if multi_user_enabled():
        require()
    ctx = contextvars.copy_context()
    return executor.submit(ctx.run, fn, *args, **kwargs)


def files_dir(*parts: str) -> str:
    """Path below the current account's files_root ("data" in single-user mode
    without an account). Rejects absolute parts and anything escaping the root
    (real paths are compared, so symlinks cannot be used to escape). Does not
    create directories."""
    account = _current.get()
    if account is not None:
        root = account.files_root
    elif multi_user_enabled():
        raise NoAccountError(
            "No account is set for this operation (multi-user mode fails closed)"
        )
    else:
        root = "data"
    for part in parts:
        if os.path.isabs(part):
            raise ValueError(f"Absolute path part not allowed: {part!r}")
    path = os.path.join(root, *parts)
    real_root = os.path.realpath(root)
    real_path = os.path.realpath(path)
    if os.path.commonpath([real_root, real_path]) != real_root:
        raise ValueError(f"Path escapes the account files root: {parts!r}")
    return path
