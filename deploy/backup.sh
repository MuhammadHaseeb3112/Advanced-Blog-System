#!/usr/bin/env bash
# Daily PostgreSQL backup to S3-compatible storage (e.g. Oracle Object Storage).
#
#   bash ~/blog/deploy/backup.sh
#
# 1. pg_dump in custom format (compressed, restorable table by table).
# 2. Optional encryption with BACKUP_PASSPHRASE (AES-256, openssl).
# 3. Upload to <bucket>/<prefix>/daily/; on WEEKLY_DAY also to weekly/.
# 4. Keep the newest KEEP_DAILY (7) daily and KEEP_WEEKLY (4) weekly backups
#    off the server, and KEEP_LOCAL_DAYS (2) days on the server.
# Exits non-zero on any failure, so cron mail or the log shows it.
. "$(dirname "$0")/backup-common.sh"

mkdir -p "$LOCAL_DIR" && chmod 700 "$LOCAL_DIR"
umask 077
stamp="$(date -u +%Y%m%d-%H%M%S)"
name="blog-$stamp.dump"
file="$LOCAL_DIR/$name"

log "Dumping the database to $file"
$DB_EXEC sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --compress=9 --no-owner' > "$file"

# A dump that pg_restore cannot list is not a backup.
size=$(wc -c < "$file")
if [ "$size" -lt 1024 ] || ! $DB_EXEC pg_restore --list < "$file" > /dev/null; then
  log "ERROR: the dump is empty or unreadable ($size bytes)"; exit 1
fi

if [ -n "${BACKUP_PASSPHRASE:-}" ]; then
  openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:BACKUP_PASSPHRASE -in "$file" -out "$file.enc"
  rm -f "$file"
  name="$name.enc"; file="$file.enc"
fi

# The CLI container sees the file through /tmp.
upload="/tmp/$name"
cp "$file" "$upload"
trap 'rm -f "$upload"; rm -rf "$AWS_CONFIG_DIR"' EXIT

log "Uploading $name ($(du -h "$file" | cut -f1))"
s3 cp "$upload" "$(s3_uri "daily/$name")" --only-show-errors
if [ "$(date -u +%u)" = "$WEEKLY_DAY" ] || [ -z "$(list_backups weekly)" ]; then
  s3 cp "$upload" "$(s3_uri "weekly/$name")" --only-show-errors
  log "Also kept as this week's backup"
fi

prune() {   # prune <daily|weekly> <keep>
  local kind="$1" keep="$2" all count
  all="$(list_backups "$kind")"
  count=$(printf '%s\n' "$all" | grep -c . || true)
  if [ "$count" -gt "$keep" ]; then
    printf '%s\n' "$all" | head -n $((count - keep)) | while read -r old; do
      s3 rm "$(s3_uri "$kind/$old")" --only-show-errors
      log "Removed old $kind backup $old"
    done
  fi
}
prune daily "$KEEP_DAILY"
prune weekly "$KEEP_WEEKLY"

find "$LOCAL_DIR" -name 'blog-*.dump*' -mtime +"$KEEP_LOCAL_DAYS" -delete
log "Backup done: $name"
