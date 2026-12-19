#!/usr/bin/env bash
# Umstellung von BBM auf mehrere Konten (#1748, OPERATIONS.md §3 Schritte A, C, D, E).
#
# Start (als root, nachdem der Merge auf main live ist):
#     cd /home/biang/biangbiangmian3000 && sudo bash deploy/multiuser-umstellung.sh
#
# Ablauf:
#   1. Prüfen (root, Code von main, Dienst läuft, Platz)
#   2. Eigene Sicherheitskopie von srs.db und .env nach /root/bbm-sicherung-<Zeit>/ (außerhalb von data/,
#      wird von keiner Aufräum-Regel gelöscht)
#   3. Probelauf an einer KOPIE (/home/biang/bbm-probe-<Zeit>/, danach gelöscht): echte Daten bleiben unberührt
#   4. Rückfrage „ja“, erst dann: Dienst stoppen, frisches Backup, Übernahme, MULTI_USER=1, starten
#   5. Prüfung (/api/health) und erster Sicherungssatz
# Bricht etwas ab, bevor MULTI_USER=1 gesetzt ist, läuft die App danach wie vorher (ein Konto).
# Zurück: MULTI_USER=0 in .env und Dienst neu starten (OPERATIONS.md §4, Stufe 1).
# Nach erfolgreicher Umstellung dieses Skript per PR wieder löschen (R13).
set -euo pipefail

REPO=/home/biang/biangbiangmian3000
ENVF=$REPO/.env
SERVICE=biangbiangmian3000
STAMP=$(date +%Y%m%d-%H%M%S)
SAFE=/root/bbm-sicherung-$STAMP
PROBE=/home/biang/bbm-probe-$STAMP   # biang muss hinein: der Probelauf läuft als biang
PY=$REPO/.venv/bin/python
URL=https://biangbiangmian3000.danielschreiber.eu

fail() { echo "FEHLER: $*" >&2; echo "Nichts umgestellt, sofern nicht anders gemeldet. 把以上全部输出发给 Claude。" >&2; exit 1; }
as_biang() { sudo -u biang -H "$@"; }

echo "== 步骤 1/7：检查（root、代码、服务、磁盘，几秒）=="
[ "$EUID" -eq 0 ] || fail "Bitte mit sudo starten."
cd "$REPO"
[ -f scripts/adopt_owner.py ] || fail "scripts/adopt_owner.py fehlt: ist der Merge auf main schon live? (deploy.log ansehen)"
[ -f data/srs.db ] || fail "data/srs.db fehlt."
[ -f "$ENVF" ] || fail "$ENVF fehlt."
if [ -f data/accounts.db ]; then fail "data/accounts.db gibt es schon: die Umstellung lief offenbar bereits. Bitte erst Claude fragen."; fi
git fetch -q origin main || true
[ "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)" ] || fail "Der Server ist nicht auf dem Stand von origin/main. Eine Minute warten (Deploy-Cron) und neu starten."
systemctl is-active --quiet "$SERVICE" || fail "Der Dienst läuft gerade nicht."
DATA_KB=$(du -sk data | cut -f1); FREE_KB=$(df -Pk data | awk 'NR==2{print $4}')
echo "data/: $((DATA_KB/1024)) MB, frei: $((FREE_KB/1024)) MB"
[ "$FREE_KB" -gt $((DATA_KB*2)) ] || fail "Zu wenig freier Platz (mindestens doppelt so viel wie data/ nötig)."
grep -q '^AUTH_USERNAME=' "$ENVF" || fail "AUTH_USERNAME fehlt in .env (wird für die Rückkehr zu einem Konto gebraucht)."
DEFAULT_OWNER=$(grep '^AUTH_USERNAME=' "$ENVF" | head -1 | cut -d= -f2- | tr -d '"'"'"' ')
read -r -p "Benutzername für dein Konto [$DEFAULT_OWNER]: " OWNER
OWNER=${OWNER:-$DEFAULT_OWNER}
read -r -p "Angezeigter Name [Daniel]: " DISPLAY
DISPLAY=${DISPLAY:-Daniel}

echo "== 步骤 2/7：独立安全副本到 $SAFE（sqlite 在线备份，约 1 分钟）=="
mkdir -m 700 "$SAFE"
sqlite3 data/srs.db ".backup '$SAFE/srs.db'"
cp -p "$ENVF" "$SAFE/env"
[ "$(sqlite3 "$SAFE/srs.db" 'PRAGMA integrity_check;')" = "ok" ] || fail "Die Sicherheitskopie ist beschädigt."
echo "Karten in der Kopie: $(sqlite3 "$SAFE/srs.db" 'SELECT COUNT(*) FROM cards;'), Wiederholungen: $(sqlite3 "$SAFE/srs.db" 'SELECT COUNT(*) FROM review_log;')"
sha256sum "$SAFE/srs.db" > "$SAFE/srs.db.sha256"
echo "Sicherheitskopie OK: $SAFE (bleibt liegen, bis du sie löschst)"

echo "== 步骤 3/7：在副本上演练迁移（真实数据不动，约 1–2 分钟）=="
# Als biang (wie später echt), damit im Repo keine Dateien von root entstehen.
mkdir -m 700 "$PROBE"
cp "$SAFE/srs.db" "$PROBE/srs.db"
chown -R biang: "$PROBE"
PROBE_PW=$(head -c 18 /dev/urandom | base64)   # Wegwerf-Passwort nur für die Kopie
if ! as_biang env BBM_OWNER_PASSWORD="$PROBE_PW" "$PY" scripts/adopt_owner.py --db "$PROBE/srs.db" \
        --accounts-db "$PROBE/accounts.db" --backup-dir "$PROBE/backups" \
        --username "$OWNER" --display-name "$DISPLAY" --apply; then
    fail "Der Probelauf an der Kopie ist fehlgeschlagen. Die echten Daten sind unverändert, der Dienst läuft weiter."
fi
unset PROBE_PW
rm -rf "$PROBE"
echo "Probelauf an der Kopie: alle Prüfungen bestanden."

echo
read -r -p "Jetzt echt umstellen? Der Dienst ist dafür ein paar Minuten aus. Tippe ja: " OK
[ "$OK" = "ja" ] || { echo "Abgebrochen. Nichts geändert. Sicherheitskopie: $SAFE"; exit 0; }

echo "== 步骤 4/7：停止服务并做一次新的单用户备份（约 1 分钟）=="
systemctl stop "$SERVICE"
restart_single() { echo "Starte den Dienst wieder wie vorher (ein Konto)…"; systemctl start "$SERVICE"; }
as_biang bash scripts/backup_db.sh || { restart_single; fail "Backup fehlgeschlagen."; }

echo "== 步骤 5/7：正式迁移（会两次询问你的新密码，不显示；约 1–2 分钟）=="
echo "Das ist ab jetzt dein Passwort für die App (mindestens so lang wie verlangt)."
if ! as_biang "$PY" scripts/adopt_owner.py --username "$OWNER" --display-name "$DISPLAY" --apply; then
    restart_single
    fail "Die Übernahme hat nicht alle Prüfungen bestanden. MULTI_USER wurde NICHT gesetzt; die App läuft wie vorher."
fi

echo "== 步骤 6/7：.env 打开多用户（先备份 .env），启动服务（约 20 秒）=="
cp -p "$ENVF" "$SAFE/env-vor-multiuser"
set_env() {  # Schlüssel setzen oder anhängen; Besitzer und Rechte der Datei bleiben
    if grep -q "^$1=" "$ENVF"; then sed -i "s|^$1=.*|$1=$2|" "$ENVF"; else printf '%s=%s\n' "$1" "$2" >> "$ENVF"; fi
}
set_env MULTI_USER 1
grep -q '^PUBLIC_BASE_URL=' "$ENVF" || set_env PUBLIC_BASE_URL "$URL"
grep -q '^TRUST_PROXY=' "$ENVF" || set_env TRUST_PROXY 1
chown --reference="$SAFE/env" "$ENVF"; chmod --reference="$SAFE/env" "$ENVF"
systemctl start "$SERVICE"
for i in $(seq 1 20); do systemctl is-active --quiet "$SERVICE" && break; sleep 1; done
systemctl is-active --quiet "$SERVICE" || echo "WARNUNG: Dienst nicht aktiv. journalctl -u $SERVICE -n 50 ansehen." >&2
PORT=$(grep '^PORT=' "$ENVF" | cut -d= -f2 || true); PORT=${PORT:-8000}
sleep 3
echo "Health: $(curl -s --max-time 10 "http://127.0.0.1:$PORT/api/health" | head -c 300 || echo 'keine Antwort')"

echo "== 步骤 7/7：第一份多用户备份集并校验（约 1–2 分钟）=="
as_biang bash scripts/backup_db.sh || echo "WARNUNG: Backup-Satz fehlgeschlagen (die Umstellung selbst ist fertig)." >&2
SET=$(ls -1d data/backups/set_* 2>/dev/null | tail -1 || true)
if [ -n "$SET" ]; then as_biang "$PY" scripts/backup_all.py --verify "$SET" || echo "WARNUNG: Prüfung des Satzes $SET fehlgeschlagen." >&2; fi

echo
echo "Fertig. Jetzt im Browser: $URL → mit Benutzername \"$OWNER\" und dem neuen Passwort anmelden,"
echo "Decks, fällige Karten und Statistik mit gestern vergleichen, eine Karte wiederholen."
echo "Sicherheitskopie (vor allem): $SAFE"
echo "Zurück zu einem Konto: in $ENVF MULTI_USER=0 setzen, dann: systemctl restart $SERVICE"
echo "把以上全部输出发给 Claude。"
