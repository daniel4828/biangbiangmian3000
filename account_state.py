"""Account-scoped in-memory registries (#1748, T40).

Process memory must never be shared between accounts: job ids, progress,
logs, cancel flags and dedup sets of one account must be invisible to every
other account. ScopedDict / ScopedSet look like a plain dict / set to the
callers (so existing code keeps working unchanged) but every operation goes to
the container of the *current* account (account_context.scope_key()).

- Single-user mode without an account: one container under the key "" (the
  behaviour is identical to the former module-level dict/set).
- Multi-user mode without an account: scope_key() raises NoAccountError
  (fail closed), nothing is read or written.
- clear() only empties the CURRENT account's container; clear_all() (tests,
  shutdown) empties every account's container.
"""

from collections.abc import MutableMapping, MutableSet

import account_context


class ScopedDict(MutableMapping):
    def __init__(self):
        self._scoped = account_context.AccountScoped(dict)

    def _d(self) -> dict:
        return self._scoped.get()

    def __getitem__(self, key):
        return self._d()[key]

    def __setitem__(self, key, value):
        self._d()[key] = value

    def __delitem__(self, key):
        del self._d()[key]

    def __iter__(self):
        return iter(list(self._d()))

    def __len__(self):
        return len(self._d())

    def __contains__(self, key):
        return key in self._d()

    def __repr__(self):
        return f"ScopedDict({self._d()!r})"

    def clear_all(self) -> None:
        self._scoped.clear_all()


class ScopedSet(MutableSet):
    def __init__(self):
        self._scoped = account_context.AccountScoped(set)

    def _s(self) -> set:
        return self._scoped.get()

    def __contains__(self, item):
        return item in self._s()

    def __iter__(self):
        return iter(list(self._s()))

    def __len__(self):
        return len(self._s())

    def add(self, item):
        self._s().add(item)

    def discard(self, item):
        self._s().discard(item)

    def update(self, items) -> None:
        self._s().update(items)

    def __repr__(self):
        return f"ScopedSet({self._s()!r})"

    def clear_all(self) -> None:
        self._scoped.clear_all()
