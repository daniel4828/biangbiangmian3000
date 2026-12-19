#!/usr/bin/env python3
"""Account administration from the shell (#1748, T31). Run from the repository root:

    python -m scripts.accounts create-owner --username NAME [--apply]   (see adopt_owner)
    python -m scripts.accounts invite [--note TEXT]
    python -m scripts.accounts recovery USERNAME
    python -m scripts.accounts list
    python -m scripts.accounts disable USERNAME
    python -m scripts.accounts enable USERNAME

Links are built from the environment variable PUBLIC_BASE_URL (also read from
.env). Tokens are printed once and are not stored anywhere in plain text.
The control database is ACCOUNTS_DB (default data/accounts.db).
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _load_env(path: str = ".env") -> None:
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("export "):
                    line = line[7:]
                key, _, val = line.partition("=")
                os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
    except FileNotFoundError:
        pass


def _link(path: str, token: str) -> str:
    base = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    if not base:
        print("Warning: PUBLIC_BASE_URL is not set; printing the path only.", file=sys.stderr)
    return f"{base}{path}/{token}"


def _owner_id(accounts_db) -> str:
    for a in accounts_db.list_accounts():
        if a["is_owner"]:
            return a["id"]
    raise SystemExit("There is no owner account yet. Run create-owner first.")


def _find(accounts_db, auth, username: str) -> dict:
    found = accounts_db.get_account_by_key(auth.username_key(username))
    if found is None:
        raise SystemExit(f"No account named {username!r}.")
    return found


def _fmt_time(ts) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "-"


def main(argv=None) -> int:
    _load_env()
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--accounts-db", help="control database (default: ACCOUNTS_DB or data/accounts.db)")
    sub = ap.add_subparsers(dest="command", required=True)
    co = sub.add_parser("create-owner", help="adopt the existing database as the owner "
                        "(arguments are passed to scripts/adopt_owner.py)", add_help=False)
    co.add_argument("rest", nargs=argparse.REMAINDER)
    inv = sub.add_parser("invite", help="create an invitation link")
    inv.add_argument("--note", default="")
    rec = sub.add_parser("recovery", help="create a password recovery link")
    rec.add_argument("username")
    sub.add_parser("list", help="list accounts")
    dis = sub.add_parser("disable", help="disable an account and end its sessions")
    dis.add_argument("username")
    ena = sub.add_parser("enable", help="enable an account")
    ena.add_argument("username")
    args = ap.parse_args(argv)

    if args.command == "create-owner":
        from scripts import adopt_owner
        rest = list(args.rest)
        if args.accounts_db:
            rest += ["--accounts-db", args.accounts_db]
        return adopt_owner.main(rest)

    import auth
    from database import accounts as accounts_db
    if args.accounts_db:
        accounts_db.ACCOUNTS_DB_PATH = args.accounts_db

    if args.command == "list":
        rows = accounts_db.list_accounts()
        print(f"{'username':<20} {'role':<8} {'status':<9} {'last login':<17} display name")
        for a in rows:
            role = "owner" if a["is_owner"] else ("admin" if a["is_admin"] else "user")
            status = "disabled" if a["disabled_at"] else "active"
            print(f"{a['username']:<20} {role:<8} {status:<9} "
                  f"{_fmt_time(a['last_login_at']):<17} {a['display_name']}")
        return 0

    actor = _owner_id(accounts_db)
    if args.command == "invite":
        invitation, token = auth.create_invitation(created_by=actor, note=args.note)
        print("Invitation link (shown once, valid 7 days):")
        print(_link("/invite", token))
        return 0
    account = _find(accounts_db, auth, args.username)
    if args.command == "recovery":
        token = auth.create_recovery(account_id=account["id"], created_by=actor)
        print("Recovery link (shown once, valid 24 hours):")
        print(_link("/recover", token))
        return 0
    auth.set_disabled(account_id=account["id"], disabled=args.command == "disable",
                      actor_id=actor)
    print(f"{account['username']}: {'disabled' if args.command == 'disable' else 'enabled'}")
    return 0


if __name__ == "__main__":
    from database.accounts import AuthError
    try:
        sys.exit(main())
    except AuthError as e:
        sys.exit(f"Error ({e.code}): {e.message}")
