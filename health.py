"""GET /api/health (#1748, T71): fast readiness check without personal data.

No AI/network calls and no queries on learning data. The answer carries only
"ok"/"fail"/"n/a" per check and the free disk space.
"""

import logging
import os
import shutil

import account_context
from database import accounts as accounts_db
from database import core as db_core

logger = logging.getLogger("health")

MIN_FREE_MB = 500


def _free_mb(path: str) -> int:
    probe = os.path.dirname(os.path.abspath(path)) or "."
    while not os.path.isdir(probe) and probe != os.path.dirname(probe):
        probe = os.path.dirname(probe)
    return int(shutil.disk_usage(probe).free // (1024 * 1024))


def _accounts_db_ok() -> bool:
    try:
        accounts_db.count_active_admins()
        return True
    except Exception:  # noqa: BLE001 - reported as "fail", logged for the operator
        logger.exception("health: accounts database not readable")
        return False


def _owner_db_path() -> str | None:
    try:
        for acct in accounts_db.list_accounts():
            if acct.get("is_owner"):
                return acct.get("db_path")
    except Exception:  # noqa: BLE001
        logger.exception("health: could not look up the owner account")
    return None


def run_checks(version: str = "unknown") -> dict:
    checks: dict[str, object] = {}
    if account_context.multi_user_enabled():
        checks["accounts_db"] = "ok" if _accounts_db_ok() else "fail"
        owner_path = _owner_db_path()
        checks["owner_db"] = ("ok" if owner_path and db_core.check_readable(owner_path)
                              else "fail")
        disk_path = accounts_db.ACCOUNTS_DB_PATH
    else:
        checks["accounts_db"] = "n/a"
        checks["owner_db"] = "ok" if db_core.check_readable(db_core.DB_PATH) else "fail"
        disk_path = db_core.DB_PATH
    try:
        free = _free_mb(disk_path)
    except OSError:
        logger.exception("health: could not read the free disk space")
        free = -1
    checks["disk_free_mb"] = free
    degraded = (checks["accounts_db"] == "fail" or checks["owner_db"] == "fail"
                or free < MIN_FREE_MB)
    if degraded:
        logger.warning("health: degraded (accounts_db=%s owner_db=%s disk_free_mb=%s)",
                       checks["accounts_db"], checks["owner_db"], free)
    return {"status": "degraded" if degraded else "ok",
            "version": version, "checks": checks}
