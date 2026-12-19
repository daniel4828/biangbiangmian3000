"""Tests for the control database (database/accounts.py) and auth.py rules."""
import os
import sqlite3
import stat
import threading

import pytest
from argon2 import PasswordHasher

import auth
from auth import AuthError
from database import accounts

T0 = 1_700_000_000
DAY = 86400
PW = "correct horse battery"
PW2 = "another long passphrase"


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, "ACCOUNTS_DB_PATH", str(tmp_path / "data" / "accounts.db"))
    monkeypatch.setattr(auth, "USERS_ROOT", "data/users")
    monkeypatch.setattr(auth, "_hasher", PasswordHasher(time_cost=1, memory_cost=8, parallelism=1))
    monkeypatch.setattr(auth, "_dummy_cache", None)
    return tmp_path


def make_owner():
    return auth.create_owner(username="Owner", password=PW, db_path="data/srs.db",
                             files_root="data", now=T0)


def invite(admin, now=T0, **kw):
    return auth.create_invitation(created_by=admin["id"], now=now, **kw)


def make_user(admin, name="alice", pw=PW2, now=T0):
    _, tok = invite(admin, now=now)
    return auth.accept_invitation(token=tok, username=name, password=pw,
                                  display_name=name.title(), now=now)


def code_of(fn, *a, **kw):
    with pytest.raises(AuthError) as ei:
        fn(*a, **kw)
    return ei.value.code


def session_row(token):
    h = auth._hash_token(token)
    conn = accounts.connect()
    try:
        return dict(conn.execute("SELECT * FROM sessions WHERE token_hash=?", (h,)).fetchone())
    finally:
        conn.close()


# --- database file -----------------------------------------------------

def test_init_idempotent_mode_and_version():
    accounts.init_accounts_db()
    accounts.init_accounts_db()
    path = accounts.ACCOUNTS_DB_PATH
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    conn = accounts.connect()
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == accounts.SCHEMA_VERSION
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


# --- owner ---------------------------------------------------------------

def test_single_owner_only():
    owner = make_owner()
    assert owner["is_owner"] and owner["is_admin"]
    assert owner["db_path"] == "data/srs.db"
    with pytest.raises(RuntimeError):
        auth.create_owner(username="second", password=PW, db_path="data/x.db", files_root="x")
    assert len(accounts.list_accounts()) == 1


def test_partial_unique_index_enforces_one_owner():
    make_owner()
    conn = accounts.connect()
    try:
        # Every column is unique/valid except is_owner, so only the index can fail.
        with pytest.raises(sqlite3.IntegrityError) as ei:
            conn.execute(
                "INSERT INTO accounts (id, username, username_key, password_hash, is_owner, "
                "db_path, files_root, created_at, password_changed_at) "
                "VALUES ('x','x','x','h',1,'p','f',1,1)")
        assert "is_owner" in str(ei.value)
    finally:
        conn.close()


# --- invitations -----------------------------------------------------------

def test_invitation_lifecycle_and_paths():
    owner = make_owner()
    inv, tok = invite(owner)
    assert "token_hash" not in inv and tok not in str(inv)
    assert inv["expires_at"] == T0 + 7 * DAY
    assert auth.inspect_invitation(token=tok, now=T0)["id"] == inv["id"]
    acc = auth.accept_invitation(token=tok, username="Alice", password=PW2,
                                 display_name="", now=T0 + 5)
    assert acc["username"] == "Alice" and acc["display_name"] == "Alice"
    assert acc["db_path"] == f"data/users/{acc['id']}/srs.db"
    assert acc["files_root"] == f"data/users/{acc['id']}/files"
    assert not acc["is_admin"] and not acc["is_owner"]
    assert "password_hash" not in acc
    assert code_of(auth.accept_invitation, token=tok, username="bob", password=PW2,
                   now=T0 + 6) == "invitation_used"
    assert code_of(auth.inspect_invitation, token=tok, now=T0 + 6) == "invitation_used"


def test_invitation_invalid_expired_revoked():
    owner = make_owner()
    assert code_of(auth.inspect_invitation, token="nope", now=T0) == "invitation_invalid"
    assert code_of(auth.inspect_invitation, token="", now=T0) == "invitation_invalid"
    inv, tok = invite(owner, ttl_seconds=100)
    auth.inspect_invitation(token=tok, now=T0 + 99)
    assert code_of(auth.inspect_invitation, token=tok, now=T0 + 100) == "invitation_expired"
    assert code_of(auth.accept_invitation, token=tok, username="bob", password=PW2,
                   now=T0 + 101) == "invitation_expired"
    inv2, tok2 = invite(owner)
    assert auth.revoke_invitation(invitation_id=inv2["id"], actor_id=owner["id"], now=T0)
    assert code_of(auth.inspect_invitation, token=tok2, now=T0) == "invitation_invalid"
    assert not auth.revoke_invitation(invitation_id=inv2["id"], actor_id=owner["id"], now=T0)


def test_failed_acceptance_leaves_invitation_usable():
    owner = make_owner()
    _, tok = invite(owner)
    assert code_of(auth.accept_invitation, token=tok, username="owner", password=PW2,
                   now=T0) == "username_taken"   # casefold collision with "Owner"
    assert code_of(auth.accept_invitation, token=tok, username="a", password=PW2,
                   now=T0) == "invalid_username"
    assert code_of(auth.accept_invitation, token=tok, username="alice", password="short",
                   now=T0) == "weak_password"
    acc = auth.accept_invitation(token=tok, username="alice", password=PW2, now=T0)
    assert acc["username"] == "alice"
    assert len(accounts.list_accounts()) == 2


def test_concurrent_acceptance_creates_one_account():
    owner = make_owner()
    _, tok = invite(owner)
    barrier = threading.Barrier(2)
    results = []

    def worker(name):
        barrier.wait()
        try:
            results.append(("ok", auth.accept_invitation(
                token=tok, username=name, password=PW2, now=T0)))
        except AuthError as e:
            results.append(("err", e.code))

    threads = [threading.Thread(target=worker, args=(n,)) for n in ("alice", "bella")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r[0] for r in results) == ["err", "ok"]
    assert [r[1] for r in results if r[0] == "err"] == ["invitation_used"]
    assert len(accounts.list_accounts()) == 2  # owner + one


def test_invitation_list_has_no_token_hash():
    owner = make_owner()
    invite(owner)
    for inv in accounts.list_invitations():
        assert "token_hash" not in inv


# --- validation ------------------------------------------------------------

def test_username_validation():
    for bad in ["a", "x" * 33, "bad name", "semi;colon", "", "a/b"]:
        assert code_of(auth.validate_username, bad) == "invalid_username"
    assert auth.validate_username("Zoë.müller-1_x") == "Zoë.müller-1_x"
    assert auth.validate_username("ａｌｉｃｅ") == "alice"  # NFKC


def test_fullwidth_username_collides_with_ascii():
    owner = make_owner()
    make_user(owner, "alice")
    _, tok = invite(owner)
    assert code_of(auth.accept_invitation, token=tok, username="ＡＬＩＣＥ",
                   password=PW2, now=T0) == "username_taken"


def test_password_policy():
    assert code_of(auth.validate_password, "x" * 9) == "weak_password"
    assert code_of(auth.validate_password, "x" * 257) == "weak_password"
    assert code_of(auth.validate_password, "password123") == "weak_password"
    assert code_of(auth.validate_password, "Password1234") == "weak_password"
    assert code_of(auth.validate_password, "alicealice", "AliceAlice") == "weak_password"
    auth.validate_password("x" * 10)
    auth.validate_password("x" * 256)
    auth.validate_password("all lowercase is fine")


# --- login / throttling ----------------------------------------------------

def test_login_success_and_errors():
    owner = make_owner()
    acc, tok = auth.login(username="owner", password=PW, client_key="1.2.3.4",
                          user_agent="U" * 500, now=T0)
    assert acc["id"] == owner["id"] and acc["last_login_at"] == T0
    assert "password_hash" not in acc
    assert len(session_row(tok)["user_agent"]) == 200
    assert code_of(auth.login, username="owner", password="wrong", now=T0) == "invalid_credentials"
    assert code_of(auth.login, username="ghost", password=PW, now=T0) == "invalid_credentials"
    assert auth.login(username="OWNER", password=PW, now=T0)[0]["id"] == owner["id"]


def test_rehash_on_login(monkeypatch):
    owner = make_owner()
    old = accounts.get_password_hash(owner["id"])
    monkeypatch.setattr(auth, "_hasher", PasswordHasher(time_cost=2, memory_cost=8, parallelism=1))
    auth.login(username="owner", password=PW, now=T0)
    new = accounts.get_password_hash(owner["id"])
    assert new != old and "t=2" in new
    auth.login(username="owner", password=PW, now=T0)


def test_throttle_per_username_and_window():
    make_owner()
    for i in range(10):
        assert code_of(auth.login, username="owner", password="bad", now=T0 + i) == "invalid_credentials"
    assert code_of(auth.login, username="owner", password=PW, now=T0 + 20) == "too_many_attempts"
    auth.login(username="owner", password=PW, now=T0 + 9 + 901)


def test_success_clears_username_counter():
    make_owner()
    for _ in range(9):
        assert code_of(auth.login, username="owner", password="bad", now=T0) == "invalid_credentials"
    auth.login(username="owner", password=PW, now=T0)
    for _ in range(9):
        assert code_of(auth.login, username="owner", password="bad", now=T0) == "invalid_credentials"


def test_throttle_per_client():
    make_owner()
    for i in range(30):
        assert code_of(auth.login, username=f"ghost{i}", password="bad",
                       client_key="9.9.9.9", now=T0) == "invalid_credentials"
    assert code_of(auth.login, username="owner", password=PW,
                   client_key="9.9.9.9", now=T0) == "too_many_attempts"
    auth.login(username="owner", password=PW, client_key="8.8.8.8", now=T0)
    auth.login(username="owner", password=PW, client_key="9.9.9.9", now=T0 + 901)


def test_login_attempts_do_not_store_client_ip():
    make_owner()
    code_of(auth.login, username="owner", password="bad", client_key="203.0.113.7", now=T0)
    with open(accounts.ACCOUNTS_DB_PATH, "rb") as f:
        assert b"203.0.113.7" not in f.read()


# --- sessions ----------------------------------------------------------------

def test_resolve_logout_and_junk():
    make_owner()
    _, tok = auth.login(username="owner", password=PW, now=T0)
    assert auth.resolve_session(token=tok, now=T0 + 1)["username"] == "Owner"
    assert auth.resolve_session(token=None, now=T0) is None
    assert auth.resolve_session(token="junk", now=T0) is None
    assert auth.logout(token=tok, now=T0 + 2)
    assert auth.resolve_session(token=tok, now=T0 + 3) is None
    assert not auth.logout(token=tok, now=T0 + 4)


def test_sliding_expiry():
    make_owner()
    _, tok = auth.login(username="owner", password=PW, now=T0)
    assert session_row(tok)["expires_at"] == T0 + 90 * DAY
    assert auth.resolve_session(token=tok, now=T0 + 80 * DAY)
    assert session_row(tok)["expires_at"] == T0 + 170 * DAY
    assert auth.resolve_session(token=tok, now=T0 + 160 * DAY)


def test_expiry_without_use():
    make_owner()
    _, tok = auth.login(username="owner", password=PW, now=T0)
    assert auth.resolve_session(token=tok, now=T0 + 90 * DAY - 1)
    _, tok2 = auth.login(username="owner", password=PW, now=T0)
    assert auth.resolve_session(token=tok2, now=T0 + 90 * DAY) is None


def test_absolute_expiry():
    make_owner()
    _, tok = auth.login(username="owner", password=PW, now=T0)
    for d in (80, 160, 240, 320):
        assert auth.resolve_session(token=tok, now=T0 + d * DAY)
    assert session_row(tok)["expires_at"] == T0 + 365 * DAY
    assert auth.resolve_session(token=tok, now=T0 + 364 * DAY)
    assert auth.resolve_session(token=tok, now=T0 + 365 * DAY) is None


def test_last_seen_written_at_most_hourly():
    make_owner()
    _, tok = auth.login(username="owner", password=PW, now=T0)
    auth.resolve_session(token=tok, now=T0 + 100)
    assert session_row(tok)["last_seen_at"] == T0
    auth.resolve_session(token=tok, now=T0 + 3600)
    assert session_row(tok)["last_seen_at"] == T0 + 3600


def test_list_and_revoke_sessions_checks_ownership():
    owner = make_owner()
    alice = make_user(owner)
    _, t1 = auth.login(username="owner", password=PW, user_agent="A", now=T0)
    _, t2 = auth.login(username="owner", password=PW, user_agent="B", now=T0 + 1)
    _, ta = auth.login(username="alice", password=PW2, now=T0)
    lst = auth.list_sessions(account_id=owner["id"], current_token=t2, now=T0 + 2)
    assert len(lst) == 2
    assert [s["current"] for s in lst].count(True) == 1
    assert all("token_hash" not in s and "token" not in s for s in lst)
    sid_other = auth.list_sessions(account_id=alice["id"], now=T0 + 2)[0]["id"]
    assert not auth.revoke_session(account_id=owner["id"], session_id=sid_other, now=T0 + 2)
    assert auth.resolve_session(token=ta, now=T0 + 2)
    mine = [s for s in lst if not s["current"]][0]["id"]
    assert auth.revoke_session(account_id=owner["id"], session_id=mine, now=T0 + 3)
    assert auth.resolve_session(token=t1, now=T0 + 4) is None
    assert auth.resolve_session(token=t2, now=T0 + 4)


def test_revoke_all_except_current():
    owner = make_owner()
    _, t1 = auth.login(username="owner", password=PW, now=T0)
    _, t2 = auth.login(username="owner", password=PW, now=T0)
    _, t3 = auth.login(username="owner", password=PW, now=T0)
    assert auth.revoke_all_sessions(account_id=owner["id"], except_token=t2, now=T0 + 1) == 2
    assert auth.resolve_session(token=t1, now=T0 + 2) is None
    assert auth.resolve_session(token=t2, now=T0 + 2)
    assert auth.resolve_session(token=t3, now=T0 + 2) is None
    assert auth.revoke_all_sessions(account_id=owner["id"], now=T0 + 3) == 1


# --- disabled / last admin -----------------------------------------------------

def test_disabled_account():
    owner = make_owner()
    alice = make_user(owner)
    _, tok = auth.login(username="alice", password=PW2, now=T0)
    auth.set_disabled(account_id=alice["id"], disabled=True, actor_id=owner["id"], now=T0 + 1)
    assert auth.resolve_session(token=tok, now=T0 + 2) is None
    assert code_of(auth.login, username="alice", password="wrong", now=T0 + 2) == "invalid_credentials"
    assert code_of(auth.login, username="alice", password=PW2, now=T0 + 2) == "account_disabled"
    auth.set_disabled(account_id=alice["id"], disabled=False, actor_id=owner["id"], now=T0 + 3)
    auth.login(username="alice", password=PW2, now=T0 + 4)


def _accept(name, creator="system"):
    # Accounts without an owner in the database, to exercise the last-admin rule.
    _, tok = auth.create_invitation(created_by=creator, now=T0)
    return auth.accept_invitation(token=tok, username=name, password=PW2, now=T0)


def test_last_admin_protected():
    alice = _accept("alice")
    bob = _accept("bobby")
    auth.set_admin(account_id=alice["id"], is_admin=True, actor_id="system")
    assert code_of(auth.set_disabled, account_id=alice["id"], disabled=True,
                   actor_id="system") == "last_admin"
    assert code_of(auth.set_admin, account_id=alice["id"], is_admin=False,
                   actor_id="system") == "last_admin"
    auth.set_admin(account_id=bob["id"], is_admin=True, actor_id=alice["id"])
    auth.set_disabled(account_id=bob["id"], disabled=True, actor_id=alice["id"])
    # a disabled admin does not count, so alice is the last one again
    assert code_of(auth.set_disabled, account_id=alice["id"], disabled=True,
                   actor_id=alice["id"]) == "last_admin"
    assert accounts.count_active_admins() == 1


def test_owner_protected():
    owner = make_owner()
    alice = make_user(owner)
    auth.set_admin(account_id=alice["id"], is_admin=True, actor_id=owner["id"])
    for actor in (alice["id"], owner["id"]):  # not even the owner itself
        assert code_of(auth.set_disabled, account_id=owner["id"], disabled=True,
                       actor_id=actor) == "owner_protected"
        assert code_of(auth.set_admin, account_id=owner["id"], is_admin=False,
                       actor_id=actor) == "owner_protected"
    assert code_of(auth.create_recovery, account_id=owner["id"],
                   created_by=alice["id"]) == "owner_protected"
    assert code_of(auth.create_recovery, account_id=owner["id"],
                   created_by="stranger") == "owner_protected"
    tok = auth.create_recovery(account_id=owner["id"], created_by=owner["id"], now=T0)
    assert auth.inspect_recovery(token=tok, now=T0)["id"] == owner["id"]
    acc = accounts.get_account(owner["id"])
    assert acc["is_admin"] and acc["disabled_at"] is None


# --- password change / recovery -------------------------------------------------

def test_change_password_revokes_other_sessions():
    owner = make_owner()
    _, t1 = auth.login(username="owner", password=PW, now=T0)
    _, t2 = auth.login(username="owner", password=PW, now=T0)
    assert code_of(auth.change_password, account_id=owner["id"], current="bad",
                   new=PW2, keep_token=t1, now=T0 + 1) == "invalid_credentials"
    assert code_of(auth.change_password, account_id=owner["id"], current=PW,
                   new="short", keep_token=t1, now=T0 + 1) == "weak_password"
    auth.change_password(account_id=owner["id"], current=PW, new=PW2, keep_token=t1, now=T0 + 2)
    assert auth.resolve_session(token=t1, now=T0 + 3)
    assert auth.resolve_session(token=t2, now=T0 + 3) is None
    assert code_of(auth.login, username="owner", password=PW, now=T0 + 3) == "invalid_credentials"
    auth.login(username="owner", password=PW2, now=T0 + 3)
    assert accounts.get_account(owner["id"])["password_changed_at"] == T0 + 2


def test_recovery_single_use_and_revokes_sessions():
    owner = make_owner()
    alice = make_user(owner)
    _, tok = auth.login(username="alice", password=PW2, now=T0)
    rec = auth.create_recovery(account_id=alice["id"], created_by=owner["id"], now=T0 + 1)
    assert auth.inspect_recovery(token=rec, now=T0 + 2)["id"] == alice["id"]
    assert code_of(auth.reset_password, token=rec, new_password="short", now=T0 + 2) == "weak_password"
    acc = auth.reset_password(token=rec, new_password="brand new secret", now=T0 + 3)
    assert acc["id"] == alice["id"] and "password_hash" not in acc
    assert auth.resolve_session(token=tok, now=T0 + 4) is None
    assert code_of(auth.login, username="alice", password=PW2, now=T0 + 4) == "invalid_credentials"
    auth.login(username="alice", password="brand new secret", now=T0 + 4)
    assert code_of(auth.reset_password, token=rec, new_password="yet another one",
                   now=T0 + 5) == "recovery_invalid"


def test_recovery_expired_and_unknown():
    owner = make_owner()
    rec = auth.create_recovery(account_id=owner["id"], created_by=owner["id"], now=T0)
    assert code_of(auth.reset_password, token=rec, new_password=PW2,
                   now=T0 + 24 * 3600) == "recovery_invalid"
    assert code_of(auth.reset_password, token="nope", new_password=PW2, now=T0) == "recovery_invalid"
    assert code_of(auth.inspect_recovery, token="", now=T0) == "recovery_invalid"


# --- audit and secrecy ------------------------------------------------------------

def test_audit_records_admin_actions_without_secrets():
    owner = make_owner()
    inv, tok = invite(owner)
    alice = auth.accept_invitation(token=tok, username="alice", password=PW2, now=T0)
    rec = auth.create_recovery(account_id=alice["id"], created_by=owner["id"], now=T0)
    auth.set_disabled(account_id=alice["id"], disabled=True, actor_id=owner["id"], now=T0)
    auth.set_admin(account_id=alice["id"], is_admin=True, actor_id=owner["id"], now=T0)
    log = accounts.list_audit()
    actions = {e["action"] for e in log}
    assert {"owner_created", "invitation_created", "invitation_accepted", "recovery_created",
            "account_disabled", "admin_granted"} <= actions
    text = repr(log)
    for secret in (tok, rec, PW, PW2):
        assert secret not in text


def test_no_plaintext_secrets_in_database_file():
    owner = make_owner()
    inv, tok = invite(owner)
    alice = auth.accept_invitation(token=tok, username="alice", password=PW2, now=T0)
    _, session = auth.login(username="alice", password=PW2, now=T0)
    rec = auth.create_recovery(account_id=alice["id"], created_by=owner["id"], now=T0)
    code_of(auth.login, username="alice", password="a wrong password", now=T0)
    with open(accounts.ACCOUNTS_DB_PATH, "rb") as f:
        data = f.read()
    for secret in (tok, session, rec, PW, PW2, "a wrong password"):
        assert secret.encode() not in data
    assert auth._hash_token(tok).encode() in data  # the hash is what is stored


def test_public_views_never_expose_hashes():
    owner = make_owner()
    alice = make_user(owner)
    _, tok = auth.login(username="alice", password=PW2, now=T0)
    views = [owner, alice, accounts.get_account(alice["id"]),
             accounts.get_account_by_key("alice"), auth.resolve_session(token=tok, now=T0),
             *accounts.list_accounts()]
    for v in views:
        assert "password_hash" not in v
        assert "token_hash" not in v


# --- review fixes ------------------------------------------------------------

def _raw_recovery(account_id, token, expires=T0 + DAY):
    conn = accounts.connect()
    try:
        conn.execute(
            "INSERT INTO recovery_tokens (id, token_hash, account_id, created_by, "
            "created_at, expires_at) VALUES (?,?,?,?,?,?)",
            (token, auth._hash_token(token), account_id, "x", T0, expires))
    finally:
        conn.close()


def _count(table):
    conn = accounts.connect()
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


def test_new_recovery_invalidates_older_ones():
    owner = make_owner()
    alice = make_user(owner)
    r1 = auth.create_recovery(account_id=alice["id"], created_by=owner["id"], now=T0)
    r2 = auth.create_recovery(account_id=alice["id"], created_by=owner["id"], now=T0 + 1)
    assert code_of(auth.reset_password, token=r1, new_password="brand new secret",
                   now=T0 + 2) == "recovery_invalid"
    auth.reset_password(token=r2, new_password="brand new secret", now=T0 + 2)


def test_reset_invalidates_other_outstanding_links():
    owner = make_owner()
    alice = make_user(owner)
    r1 = auth.create_recovery(account_id=alice["id"], created_by=owner["id"], now=T0)
    _raw_recovery(alice["id"], "raw-other-link")
    auth.reset_password(token=r1, new_password="brand new secret", now=T0 + 1)
    assert code_of(auth.reset_password, token="raw-other-link",
                   new_password="yet another one", now=T0 + 2) == "recovery_invalid"


def test_change_password_invalidates_outstanding_links():
    owner = make_owner()
    alice = make_user(owner)
    rec = auth.create_recovery(account_id=alice["id"], created_by=owner["id"], now=T0)
    _raw_recovery(alice["id"], "raw-other-link")
    auth.change_password(account_id=alice["id"], current=PW2, new="a fresh passphrase", now=T0 + 1)
    for t in (rec, "raw-other-link"):
        assert code_of(auth.reset_password, token=t, new_password="yet another one",
                       now=T0 + 2) == "recovery_invalid"


def test_login_race_password_changed_after_verify(monkeypatch):
    owner = make_owner()
    real = auth._verify

    def wrapped(stored, pw):
        ok = real(stored, pw)
        if ok:
            accounts.change_password(account_id=owner["id"],
                                     new_hash=auth._hasher.hash(PW2), now=T0 + 1)
        return ok

    monkeypatch.setattr(auth, "_verify", wrapped)
    assert code_of(auth.login, username="owner", password=PW, now=T0 + 2) == "invalid_credentials"
    assert _count("sessions") == 0


def test_login_race_disabled_after_verify(monkeypatch):
    owner = make_owner()
    alice = make_user(owner)
    real = auth._verify

    def wrapped(stored, pw):
        ok = real(stored, pw)
        if ok:
            accounts.set_disabled(account_id=alice["id"], disabled=True,
                                  actor_id=owner["id"], now=T0 + 1)
        return ok

    monkeypatch.setattr(auth, "_verify", wrapped)
    assert code_of(auth.login, username="alice", password=PW2, now=T0 + 2) == "account_disabled"
    assert _count("sessions") == 0
    assert accounts.get_account(alice["id"])["last_login_at"] is None


def test_username_with_trailing_newline_rejected():
    for bad in ("alice\n", "ali\nce", "alice\r\n"):
        assert code_of(auth.validate_username, bad) == "invalid_username"


def test_lone_surrogates_do_not_crash():
    owner = make_owner()
    alice = make_user(owner)
    bad = "\ud800"
    assert code_of(auth.validate_password, "x" * 10 + bad) == "weak_password"
    assert code_of(auth.validate_username, "ab" + bad) == "invalid_username"
    assert code_of(auth.login, username="owner", password=PW + bad, now=T0) == "invalid_credentials"
    assert code_of(auth.login, username="own" + bad, password=PW, now=T0) == "invalid_credentials"
    _, tok = auth.login(username="owner", password=PW, client_key=bad,
                        user_agent="ua" + bad, now=T0)
    assert auth.resolve_session(token=tok + bad, now=T0) is None
    assert auth.logout(token=bad, now=T0) is False
    assert code_of(auth.inspect_invitation, token=bad, now=T0) == "invitation_invalid"
    assert code_of(auth.inspect_recovery, token=bad, now=T0) == "recovery_invalid"
    assert code_of(auth.reset_password, token=bad, new_password=PW2, now=T0) == "recovery_invalid"
    assert code_of(auth.change_password, account_id=alice["id"], current=PW2 + bad,
                   new="a fresh passphrase", now=T0) == "invalid_credentials"
    assert code_of(auth.change_password, account_id=alice["id"], current=PW2,
                   new="x" * 10 + bad, now=T0) == "weak_password"
    inv, itok = auth.create_invitation(created_by=owner["id"], note="n" + bad + "ote", now=T0)
    assert "\ud800" not in inv["note"]
    acc = auth.accept_invitation(token=itok, username="carol", password=PW2,
                                 display_name="Car" + bad + "ol", now=T0)
    assert "\ud800" not in acc["display_name"]
    _, itok2 = invite(owner)
    assert code_of(auth.accept_invitation, token=itok2, username="x" + bad + "y",
                   password=PW2, now=T0) == "invalid_username"


def test_purge_old_sessions_and_recovery_tokens():
    owner = make_owner()
    _, revoked = auth.login(username="owner", password=PW, now=T0)
    auth.logout(token=revoked, now=T0 + 1)
    _, unused = auth.login(username="owner", password=PW, now=T0)  # expires T0+90d
    auth.create_recovery(account_id=owner["id"], created_by=owner["id"], ttl_seconds=100, now=T0)
    assert _count("sessions") == 2 and _count("recovery_tokens") == 1
    auth.login(username="owner", password=PW, now=T0 + 40 * DAY)
    assert session_row(unused)  # not expired yet
    assert _count("sessions") == 2  # revoked one purged, new one added
    assert _count("recovery_tokens") == 0
    auth.login(username="owner", password=PW, now=T0 + 121 * DAY)
    assert _count("sessions") == 2  # both older ones purged except the 40d one (expires 130d)
    assert accounts.get_session_with_account(auth._hash_token(unused)) is None


def test_unknown_account_admin_actions():
    make_owner()
    with pytest.raises(LookupError):
        auth.set_disabled(account_id="missing", disabled=True, actor_id="x")
    with pytest.raises(LookupError):
        auth.create_recovery(account_id="missing", created_by="x")


@pytest.mark.parametrize("username", ["\ud800bad", "x" * 5000])
def test_malformed_usernames_are_throttled(username):
    for _ in range(auth.MAX_FAILURES_PER_USERNAME):
        with pytest.raises(auth.AuthError) as e:
            auth.login(username=username, password="whatever-123", client_key="c", now=1000)
        assert e.value.code == "invalid_credentials"
    with pytest.raises(auth.AuthError) as e:
        auth.login(username=username, password="whatever-123", client_key="c", now=1000)
    assert e.value.code == "too_many_attempts"
