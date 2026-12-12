#!/usr/bin/env bash
# Restore a PostgreSQL backup made by backup.sh.
#
#   bash deploy/restore.sh list                    # backups in the bucket
#   bash deploy/restore.sh verify [NAME|latest]    # restore into a scratch DB,
#                                                  # compare row counts, drop it
#   bash deploy/restore.sh restore NAME|latest --yes
#                                                  # replace the live database
#
# NAME is a file name from `list` (daily or weekly), e.g.
# blog-20261213-221000.dump. `verify` never touches the live database; run
# it after setting up backups and then weekly (see deploy/DEPLOY.md).
. "$(dirname "$0")/backup-common.sh"

cmd="${1:-}"; target="${2:-latest}"; confirm="${3:-}"
SCRATCH_DB="${SCRATCH_DB:-blog_restore_check}"

find_backup() {   # prints "daily/NAME" or "weekly/NAME"
  local want="$1" kind name
  if [ "$want" = "latest" ]; then
    { list_backups daily | sed 's|^|daily/|'; list_backups weekly | sed 's|^|weekly/|'; } \
      | awk -F/ '{print $2" "$0}' | sort | tail -n1 | cut -d' ' -f2
    return
  fi
  for kind in daily weekly; do
    if list_backups "$kind" | grep -qx "$want"; then echo "$kind/$want"; return; fi
  done
}

download() {   # download <daily|weekly/NAME> -> prints local path of a plain dump
  local key="$1" name local_file
  name="$(basename "$key")"
  local_file="/tmp/restore-$name"
  s3 cp "$(s3_uri "$key")" "$local_file" --only-show-errors
  if [[ "$name" == *.enc ]]; then
    : "${BACKUP_PASSPHRASE:?This backup is encrypted: set BACKUP_PASSPHRASE}"
    openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_PASSPHRASE -in "$local_file" -out "${local_file%.enc}"
    rm -f "$local_file"; local_file="${local_file%.enc}"
  fi
  $DB_EXEC pg_restore --list < "$local_file" > /dev/null
  echo "$local_file"
}

psql_in() {   # psql_in <database> <sql>
  $DB_EXEC sh -c "psql -U \"\$POSTGRES_USER\" -d '$1' -v ON_ERROR_STOP=1 -At -c \"$2\""
}

row_counts() {   # row_counts <database>
  psql_in "$1" "SELECT 'users', count(*) FROM accounts_customuser UNION ALL SELECT 'posts', count(*) FROM blog_blogpost UNION ALL SELECT 'comments', count(*) FROM blog_comment UNION ALL SELECT 'categories', count(*) FROM blog_category UNION ALL SELECT 'tags', count(*) FROM blog_tag ORDER BY 1"
}

case "$cmd" in
  list)
    echo "Daily:";  list_backups daily  | sed 's/^/  /'
    echo "Weekly:"; list_backups weekly | sed 's/^/  /'
    ;;

  verify)
    key="$(find_backup "$target")"; [ -n "$key" ] || { log "No backup '$target' found"; exit 1; }
    log "Verifying $key in scratch database $SCRATCH_DB"
    file="$(download "$key")"
    trap 'rm -f "$file"; rm -rf "$AWS_CONFIG_DIR"; psql_in postgres "DROP DATABASE IF EXISTS $SCRATCH_DB" >/dev/null 2>&1 || true' EXIT
    psql_in postgres "DROP DATABASE IF EXISTS $SCRATCH_DB" > /dev/null
    psql_in postgres "CREATE DATABASE $SCRATCH_DB" > /dev/null
    $DB_EXEC sh -c "pg_restore -U \"\$POSTGRES_USER\" -d $SCRATCH_DB --no-owner --exit-on-error" < "$file"
    log "Restored. Rows in the backup vs. the live database:"
    live_db="$($DB_EXEC sh -c 'echo "$POSTGRES_DB"')"
    paste <(row_counts "$SCRATCH_DB") <(row_counts "$live_db") | awk -F'[|\t]' '{printf "  %-11s backup %7s   live %7s\n", $1, $2, $4}'
    posts="$(psql_in "$SCRATCH_DB" "SELECT count(*) FROM blog_blogpost")"
    migrations="$(psql_in "$SCRATCH_DB" "SELECT count(*) FROM django_migrations")"
    if [ "$migrations" -lt 1 ]; then log "ERROR: restored database has no migrations table rows"; exit 1; fi
    log "OK: $key restores cleanly ($posts posts, $migrations migrations)."
    ;;

  restore)
    key="$(find_backup "$target")"; [ -n "$key" ] || { log "No backup '$target' found"; exit 1; }
    if [ "$confirm" != "--yes" ]; then
      echo "This REPLACES the live database with $key."
      echo "Run again with --yes to continue:  bash deploy/restore.sh restore $target --yes"
      exit 2
    fi
    file="$(download "$key")"
    trap 'rm -f "$file"; rm -rf "$AWS_CONFIG_DIR"' EXIT
    if [ -z "${SKIP_APP_STOP:-}" ]; then
      log "Stopping the app containers"
      "${COMPOSE[@]}" stop blog-web blog-celery blog-beat
    fi
    log "Restoring $key into the live database"
    $DB_EXEC sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --exit-on-error --single-transaction' < "$file"
    if [ -z "${SKIP_APP_STOP:-}" ]; then
      log "Starting the app containers"
      "${COMPOSE[@]}" start blog-web blog-celery blog-beat
    fi
    log "Restore done. Rows now:"; row_counts "$($DB_EXEC sh -c 'echo "$POSTGRES_DB"')" | sed 's/|/: /; s/^/  /'
    ;;

  *)
    sed -n '2,13p' "$0"; exit 2
    ;;
esac
