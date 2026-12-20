#!/usr/bin/env bash
# Alte Daten der entfernten Funktionen endgültig löschen (#1752).
#
# Was gelöscht wird:
#   - Tabellen von Podcasts, Wissensbasis, Postfach, E-Book-Leser und Hörbüchern/Mitlese-Audio
#     (in data/srs.db und in jeder data/users/<id>/srs.db), danach VACUUM
#   - die Ordner data/audio, data/books, data/kahneman_chapters, data/knowledge,
#     data/podcast, data/podcasts, data/signal
#   - Sprachausgabe (data/tts), die seit 7 Tagen nicht mehr benutzt wurde
# Was bleibt: Wörter, Karten, Wiederholungen, Geschichten, Einstellungen, Konten.
#
# Start (als root, NACHDEM der PR zu #1752 auf main live ist):
#     cd /home/biang/biangbiangmian3000 && sudo bash deploy/alte-daten-loeschen.sh
#
# Vor dem Löschen: eigene Sicherheitskopie jeder Datenbank nach /root/bbm-vor-loeschen-<Zeit>/
# (die Ordner mit Audio/Büchern werden NICHT kopiert: das ist genau das, was weg soll).
# Danach dieses Skript per PR wieder löschen (R13).
set -euo pipefail

REPO=/home/biang/biangbiangmian3000
SERVICE=biangbiangmian3000
STAMP=$(date +%Y%m%d-%H%M%S)
SAFE=/root/bbm-vor-loeschen-$STAMP
PY=/usr/bin/python3

TABLES="knowledge_chat_messages knowledge_chats knowledge_list_items knowledge_lists
knowledge_item_tags knowledge_tags knowledge_fulltexts knowledge_renditions knowledge_fts
book_chapter_renditions book_chapters book_progress book_renditions book_pages books
audio_bookmarks audio_progress audio_jobs audio_tracks
mail_senders podcast_feeds podcast_config podcast_episodes"
DIRS="audio books kahneman_chapters knowledge podcast podcasts signal"

fail() { echo "FEHLER: $*" >&2; echo "把以上全部输出发给 Claude。" >&2; exit 1; }

echo "== 步骤 1/6：检查（root、代码版本、服务，几秒）=="
[ "$EUID" -eq 0 ] || fail "Bitte mit sudo starten."
cd "$REPO"
command -v sqlite3 >/dev/null || fail "sqlite3 fehlt (apt install sqlite3)."
[ -f scripts/prune_tts_cache.py ] || fail "scripts/prune_tts_cache.py fehlt: ist der PR zu #1752 schon live? (deploy.log ansehen)"
if grep -q "podcast_episodes" schema.sql; then fail "schema.sql legt die alten Tabellen noch an: der neue Code ist nicht live. Eine Minute warten und neu starten."; fi
systemctl is-active --quiet "$SERVICE" || fail "Der Dienst läuft gerade nicht."
DBS=$(ls data/srs.db data/users/*/srs.db 2>/dev/null || true)
[ -n "$DBS" ] || fail "Keine Datenbank gefunden."

echo "== 步骤 2/6：要删除的内容（只读，几秒）=="
for db in $DBS; do
    echo "-- $db ($(du -h "$db" | cut -f1))"
    for t in $TABLES; do
        if [ -n "$(sqlite3 "$db" "SELECT name FROM sqlite_master WHERE type='table' AND name='$t';")" ]; then
            echo "   Tabelle $t: $(sqlite3 "$db" "SELECT COUNT(*) FROM \"$t\";") Zeilen"
        fi
    done
done
for d in $DIRS; do
    [ -e "data/$d" ] && echo "Ordner data/$d: $(du -sh "data/$d" | cut -f1)"
done
OLD_TTS=$(find data/tts -name '*.mp3' -mtime +7 2>/dev/null | wc -l)
echo "Sprachausgabe älter als 7 Tage: $OLD_TTS Dateien (von $(find data/tts -name '*.mp3' 2>/dev/null | wc -l))"
echo "Freier Platz jetzt: $(df -h data | awk 'NR==2{print $4}')"

echo
read -r -p "Alles oben Genannte endgültig löschen? Tippe 'ja': " OK
[ "$OK" = "ja" ] || fail "Abgebrochen, nichts gelöscht."

echo "== 步骤 3/6：数据库安全副本到 $SAFE（sqlite 在线备份，约 1 分钟）=="
mkdir -m 700 "$SAFE"
for db in $DBS; do
    dest="$SAFE/$(echo "$db" | tr '/' '_')"
    sqlite3 "$db" ".backup '$dest'"
    [ "$(sqlite3 "$dest" 'PRAGMA integrity_check;')" = "ok" ] || fail "Sicherheitskopie von $db ist beschädigt."
done
echo "Sicherheitskopie OK: $SAFE (bleibt liegen, bis du sie löschst)"

echo "== 步骤 4/6：停服务、删表、VACUUM（每个库约 10–60 秒）=="
# Die Benachrichtigungs-Adresse lag in podcast_config; sie zieht nach app_settings um.
if [ -n "$(sqlite3 data/srs.db "SELECT name FROM sqlite_master WHERE type='table' AND name='podcast_config';")" ]; then
    sqlite3 data/srs.db "INSERT OR IGNORE INTO app_settings (key, value)
        SELECT 'notify_email_to', value FROM podcast_config WHERE key='email_to' AND TRIM(COALESCE(value,''))<>'';"
fi
systemctl stop "$SERVICE"
trap 'systemctl start "$SERVICE" || true' EXIT
for db in $DBS; do
    before=$(du -h "$db" | cut -f1)
    for t in $TABLES; do sqlite3 "$db" "DROP TABLE IF EXISTS \"$t\";"; done
    sqlite3 "$db" "VACUUM;"
    [ "$(sqlite3 "$db" 'PRAGMA integrity_check;')" = "ok" ] || fail "$db nach dem Löschen beschädigt: Sicherheitskopie in $SAFE."
    chown biang:biang "$db"
    echo "$db: $before -> $(du -h "$db" | cut -f1), Karten: $(sqlite3 "$db" 'SELECT COUNT(*) FROM cards;')"
done
systemctl start "$SERVICE"
trap - EXIT

echo "== 步骤 5/6：删除旧文件夹和 7 天没用过的语音（几秒）=="
for d in $DIRS; do
    if [ -e "data/$d" ]; then rm -rf "data/$d"; echo "gelöscht: data/$d"; fi
done
sudo -u biang -H bash -c "cd '$REPO' && $PY scripts/prune_tts_cache.py"

echo "== 步骤 6/6：检查服务（约 10 秒）=="
for i in $(seq 1 20); do systemctl is-active --quiet "$SERVICE" && break; sleep 1; done
systemctl is-active --quiet "$SERVICE" && echo "Dienst läuft." || echo "WARNUNG: Dienst nicht aktiv. journalctl -u $SERVICE -n 50 ansehen." >&2
echo "Freier Platz jetzt: $(df -h data | awk 'NR==2{print $4}')"
echo "Fertig. Die Sicherheitskopie $SAFE kannst du nach ein paar Tagen löschen: sudo rm -rf $SAFE"
echo "把以上全部输出发给 Claude。"
