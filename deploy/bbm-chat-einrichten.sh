#!/usr/bin/env bash
# Richtet den Postbote-Chat "🀄 BBM" für die Kontingent-Anfragen ein (matrix_bridge.py, T66):
#   - Matrix-Benutzer @bbm:danielschreiber.eu auf dem Synapse-Server von Postbote
#   - privater Raum "🀄 BBM", der @daniel einlädt
#   - BBM_MATRIX_TOKEN / BBM_MATRIX_ROOM in /home/biang/biangbiangmian3000/.env, danach Neustart des Dienstes
#
# Start (als root):  sudo bash deploy/bbm-chat-einrichten.sh
#
# Mehrfach ausführbar: ist schon ein funktionierender Token samt Raum eingetragen, wird nichts doppelt angelegt.
# Es wird nie ein Geheimnis ausgegeben: das Passwort von @bbm wird erzeugt, einmal zum Anmelden benutzt und
# vergessen; nur der Zugangs-Token landet in der .env (Besitzer und Rechte bleiben wie vorher).
# Rückgängig: Backup zurückkopieren (Pfad steht am Ende) und den Dienst neu starten.
set -euo pipefail

ENVF=/home/biang/biangbiangmian3000/.env
SECRETS=/var/lib/postbote/synapse/secrets.yaml
SYNAPSE=http://127.0.0.1:8008
SERVER=danielschreiber.eu
DANIEL=@daniel:$SERVER
SERVICE=biangbiangmian3000
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP=/root/backup-bbm-env-$STAMP

echo "== 步骤 1/6：检查环境（root、.env、Synapse，几秒）=="
if [ "$EUID" -ne 0 ]; then echo "Bitte mit sudo starten." >&2; exit 1; fi
for f in "$ENVF" "$SECRETS"; do [ -f "$f" ] || { echo "$f fehlt." >&2; exit 1; }; done
curl -fsS "$SYNAPSE/health" >/dev/null || { echo "Synapse antwortet nicht auf $SYNAPSE." >&2; exit 1; }

echo "== 步骤 2/6：备份 .env（瞬间）=="
mkdir -p "$BACKUP"
# cp -p behält Rechte, Besitzer und Zeitstempel (die Datei enthält Geheimnisse)
cp -p "$ENVF" "$BACKUP/env"

echo "== 步骤 3/6：创建用户、登录、创建房间（Python，约 5 秒；密码不会出现在 ps 或终端里）=="
OUT=$(ENVF="$ENVF" SECRETS="$SECRETS" SYNAPSE="$SYNAPSE" SERVER="$SERVER" DANIEL="$DANIEL" python3 - <<'PY'
import hashlib, hmac, json, os, re, secrets, sys, urllib.error, urllib.parse, urllib.request

env_path, synapse, server, daniel = os.environ["ENVF"], os.environ["SYNAPSE"], os.environ["SERVER"], os.environ["DANIEL"]
me = f"@bbm:{server}"
ROOM_NAME = "🀄 BBM"

def call(method, path, body=None, token=None):
    req = urllib.request.Request(synapse + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Matrix {method} {path.split('?')[0]}: HTTP {e.code} {e.read()[:200]!r}")

def env_value(key):
    for line in open(env_path, encoding="utf-8"):
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    return ""

def log(msg):  # Fortschritt nach stderr (im Terminal, nicht in $OUT); nie Geheimnisse
    print("    " + msg, file=sys.stderr, flush=True)

# Schon eingerichtet? Dann Token und Raum weiterverwenden, falls sie noch funktionieren.
token, room = env_value("BBM_MATRIX_TOKEN"), env_value("BBM_MATRIX_ROOM")
def still_valid(token, room):
    try:
        if call("GET", "/_matrix/client/v3/account/whoami", token=token).get("user_id") != me:
            return False
        return room in call("GET", "/_matrix/client/v3/joined_rooms", token=token).get("joined_rooms", [])
    except SystemExit:
        return False

if token and room and still_valid(token, room):
    print(json.dumps({"token": token, "room": room, "neu": False}))
    sys.exit(0)

# Benutzer über das Registrierungs-Geheimnis von Synapse anlegen (Admin-API: Nonce + HMAC-SHA1)
secret = re.search(r'registration_shared_secret:\s*"?([^"\n]+)"?', open(os.environ["SECRETS"], encoding="utf-8").read()).group(1)

def register(user, password, admin):
    nonce = call("GET", "/_synapse/admin/v1/register")["nonce"]
    flag = b"admin" if admin else b"notadmin"
    mac = hmac.new(secret.encode(), b"\x00".join([nonce.encode(), user.encode(), password.encode(), flag]), hashlib.sha1).hexdigest()
    call("POST", "/_synapse/admin/v1/register", {"nonce": nonce, "username": user, "password": password,
                                                  "displayname": "BBM" if user == "bbm" else "Einrichtung",
                                                  "admin": admin, "mac": mac})

def login(user, password, device):
    return call("POST", "/_matrix/client/v3/login", {"type": "m.login.password", "identifier": {"type": "m.id.user", "user": user},
                                                     "password": password, "device_id": device,
                                                     "initial_device_display_name": "BBM (Server)"})["access_token"]

password = secrets.token_urlsafe(32)
try:
    register("bbm", password, False)
    log("@bbm angelegt")
except SystemExit as e:
    if "M_USER_IN_USE" not in str(e):
        raise
    # Gibt es schon (früherer Lauf brach ab): Passwort über einen kurzlebigen Hilfs-Admin neu setzen
    log("@bbm gibt es schon → Passwort neu setzen über einen kurzlebigen Hilfs-Admin")
    helper, helper_pw = "einrichtung-" + secrets.token_hex(4), secrets.token_urlsafe(32)
    register(helper, helper_pw, True)
    admin_token = login(helper, helper_pw, "EINRICHTUNG")
    try:
        call("POST", f"/_synapse/admin/v1/reset_password/{urllib.parse.quote(me, safe='')}",
             {"new_password": password, "logout_devices": True}, token=admin_token)
        log("Passwort von @bbm neu gesetzt")
    finally:
        # Hilfs-Admin sofort deaktivieren (Matrix-Konten lassen sich nur deaktivieren)
        try:
            call("POST", f"/_synapse/admin/v1/deactivate/@{helper}:{server}", {"erase": True}, token=admin_token)
        except SystemExit:
            call("POST", "/_matrix/client/v3/account/deactivate",
                 {"erase": True, "auth": {"type": "m.login.password", "password": helper_pw,
                                          "identifier": {"type": "m.id.user", "user": helper}}}, token=admin_token)
        log(f"Hilfs-Admin @{helper} deaktiviert")

# Einmal anmelden → Zugangs-Token (das Passwort wird nirgends gespeichert)
token = login("bbm", password, "BBM")
del password
log("als @bbm angemeldet")
call("PUT", f"/_matrix/client/v3/profile/{urllib.parse.quote(me, safe='')}/displayname", {"displayname": "BBM"}, token=token)

# Vorhandenen Raum wiederverwenden, sonst neu anlegen; Postbote tritt der Einladung automatisch bei
room = None
for r in call("GET", "/_matrix/client/v3/joined_rooms", token=token).get("joined_rooms", []):
    try:
        name = call("GET", f"/_matrix/client/v3/rooms/{urllib.parse.quote(r, safe='')}/state/m.room.name", token=token).get("name")
    except SystemExit:
        name = None
    if name == ROOM_NAME:
        room = r
        log(f"vorhandenen Raum wiederverwendet: {r}")
        break
if not room:
    room = call("POST", "/_matrix/client/v3/createRoom", {"name": ROOM_NAME, "topic": "Anfragen nach mehr KI-Kontingent",
                                                           "preset": "trusted_private_chat", "is_direct": True, "invite": [daniel]},
                token=token)["room_id"]
    log(f"Raum angelegt: {room}")
# Daniel sicherheitshalber (erneut) einladen; ist er schon drin, meldet Synapse einen Fehler, den wir ignorieren
try:
    call("POST", f"/_matrix/client/v3/rooms/{urllib.parse.quote(room, safe='')}/invite", {"user_id": daniel}, token=token)
except SystemExit:
    pass
call("PUT", f"/_matrix/client/v3/rooms/{urllib.parse.quote(room, safe='')}/send/m.room.message/willkommen-{secrets.token_hex(4)}",
     {"msgtype": "m.text", "body": "👋 Hier melden sich Mitglieder, die mehr KI für heute möchten. "
                                   "Antworte mit „ok“ oder „nein“ (bei mehreren: „ok <name>“) oder antworte direkt auf die Anfrage."},
     token=token)
log("Begrüßung gesendet")
print(json.dumps({"token": token, "room": room, "neu": True}))
PY
)

echo "== 步骤 4/6：写入 BBM_MATRIX_TOKEN 和 BBM_MATRIX_ROOM（替换旧行，其余不动）=="
# Temporäre Kopie im selben Ordner (gleiches Dateisystem: mv ist atomar, nichts liegt in /tmp);
# bei einem Fehler wird sie beim Beenden gelöscht (nach dem mv gibt es sie nicht mehr).
TMP=$(mktemp "$ENVF.XXXXXX")
trap 'rm -f "$TMP"' EXIT
grep -v -E '^(BBM_MATRIX_TOKEN|BBM_MATRIX_ROOM)=' "$ENVF" > "$TMP" || true
# letzte Zeile ohne Zeilenumbruch? dann einen ergänzen, damit die neuen Zeilen nicht anhängen
if [ -s "$TMP" ] && [ -n "$(tail -c1 "$TMP")" ]; then echo >> "$TMP"; fi
# Python liest das JSON von stdin; der Token geht direkt in die Datei, nie ins Terminal
printf '%s' "$OUT" | python3 -c 'import json,sys; d=json.load(sys.stdin); print("BBM_MATRIX_TOKEN=" + d["token"]); print("BBM_MATRIX_ROOM=" + d["room"])' >> "$TMP"
ROOM=$(printf '%s' "$OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin)["room"])')
NEU=$(printf '%s' "$OUT" | python3 -c 'import json,sys; print(json.load(sys.stdin)["neu"])')
unset OUT
# gleicher Besitzer und gleiche Rechte wie die Originaldatei
chown --reference="$ENVF" "$TMP"
chmod --reference="$ENVF" "$TMP"
mv "$TMP" "$ENVF"

echo "== 步骤 5/6：重启服务，让它读取新值（最多等 20 秒）=="
systemctl restart "$SERVICE"
ACTIVE=no
for _ in $(seq 1 20); do
  if systemctl is-active --quiet "$SERVICE"; then ACTIVE=yes; break; fi
  sleep 1
done
if [ "$ACTIVE" = "yes" ]; then
  echo "Dienst $SERVICE läuft."
else
  echo "ACHTUNG: Dienst $SERVICE ist nach 20 Sekunden nicht aktiv. Prüfen: systemctl status $SERVICE" >&2
fi

echo "== 步骤 6/6：结果 =="
if [ "$NEU" = "True" ]; then echo "Neuer Chat „🀄 BBM“ angelegt: $ROOM"; else echo "War schon eingerichtet: $ROOM"; fi
echo "In Postbote sollte der Chat in etwa einer Minute erscheinen."
echo "Backup: $BACKUP/env"
echo "Rückgängig: cp -p $BACKUP/env $ENVF && systemctl restart $SERVICE"
echo "把以上全部输出发给 Claude。"
