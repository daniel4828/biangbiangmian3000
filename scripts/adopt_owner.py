#!/usr/bin/env python3
"""Adopt the existing single-user database as the owner's account (#1748, T50).

Dry run (default, changes nothing):
    python3 scripts/adopt_owner.py --username NAME

Apply (stop the app first; run from the repository root):
    python3 scripts/adopt_owner.py --username NAME --apply

The password is read with getpass, or from the environment variable
BBM_OWNER_PASSWORD. It is never accepted as an argument.
Exit code 0 only if every check passed.
"""
import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import owner_adoption  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="data/srs.db", help="existing learning database")
    ap.add_argument("--accounts-db", default="data/accounts.db", help="control database")
    ap.add_argument("--backup-dir", default="data/backups")
    ap.add_argument("--username", required=True)
    ap.add_argument("--display-name", default="")
    ap.add_argument("--apply", action="store_true",
                    help="really adopt (without it: dry run, nothing is changed)")
    args = ap.parse_args(argv)

    password = os.environ.get("BBM_OWNER_PASSWORD", "")
    if args.apply and not password:
        password = getpass.getpass("Owner password (not shown): ")
        again = getpass.getpass("Repeat password: ")
        if password != again:
            print("Passwords differ. Nothing was changed.")
            return 2

    def progress(i, n, title):
        print(f"\n== 步骤 {i}/{n}：{title} ==", flush=True)

    print("== 开始：" + ("正式迁移" if args.apply else "演练（不改任何东西）") + " ==")
    report = owner_adoption.adopt(
        args.db, args.accounts_db, args.username, password, args.backup_dir,
        display_name=args.display_name, apply=args.apply, progress=progress)
    print()
    print(report.render())
    print()
    print("结果：" + ("全部检查通过" if report.ok else "有检查失败，见上面的 [FAIL]")
          + (f"（{len(report.warnings)} 条警告）" if report.warnings else ""))
    print("把以上全部输出发给 Claude。")
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
