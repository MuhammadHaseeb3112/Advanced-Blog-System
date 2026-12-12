# Shared settings for backup.sh and restore.sh (sourced, not run).
#
# Settings come from deploy/.env.backup (never committed; copy
# deploy/env.backup.example). Off-server storage is any S3-compatible
# bucket: Oracle Object Storage, AWS S3, Cloudflare R2, Backblaze B2, MinIO.

set -euo pipefail

APP_DIR="${APP_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
BACKUP_ENV="${BACKUP_ENV:-$APP_DIR/deploy/.env.backup}"
if [ -f "$BACKUP_ENV" ]; then
  set -a; . "$BACKUP_ENV"; set +a
fi

: "${BACKUP_S3_BUCKET:?Set BACKUP_S3_BUCKET in deploy/.env.backup}"
: "${AWS_ACCESS_KEY_ID:?Set AWS_ACCESS_KEY_ID in deploy/.env.backup}"
: "${AWS_SECRET_ACCESS_KEY:?Set AWS_SECRET_ACCESS_KEY in deploy/.env.backup}"
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-east-1}"
BACKUP_S3_PREFIX="${BACKUP_S3_PREFIX:-mhblogs}"
BACKUP_S3_ENDPOINT="${BACKUP_S3_ENDPOINT:-}"
KEEP_DAILY="${KEEP_DAILY:-7}"
KEEP_WEEKLY="${KEEP_WEEKLY:-4}"
WEEKLY_DAY="${WEEKLY_DAY:-7}"            # ISO weekday of the weekly copy (7 = Sunday)
LOCAL_DIR="${LOCAL_DIR:-$HOME/backups/blog}"
KEEP_LOCAL_DAYS="${KEEP_LOCAL_DAYS:-2}"

# Runs a command inside the database container (with its POSTGRES_* env).
COMPOSE=(docker compose -p blog -f "$APP_DIR/deploy/compose.prod.yml" --env-file "$APP_DIR/deploy/.env.prod")
if [ -z "${DB_EXEC+x}" ]; then
  DB_EXEC="${COMPOSE[*]} exec -T blog-db"
fi

# The AWS CLI runs from its official image, so nothing is installed on the
# server. Oracle needs path-style URLs and no extra checksums, hence the
# config file.
AWS_CONFIG_DIR="$(mktemp -d)"
trap 'rm -rf "$AWS_CONFIG_DIR"' EXIT
cat > "$AWS_CONFIG_DIR/config" <<CONF
[default]
s3 =
    addressing_style = path
request_checksum_calculation = when_required
response_checksum_validation = when_required
CONF
if [ -z "${AWS_CLI:-}" ]; then
  AWS_CLI="docker run --rm -i -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_DEFAULT_REGION -e AWS_CONFIG_FILE=/cfg/config -v $AWS_CONFIG_DIR:/cfg:ro -v /tmp:/tmp amazon/aws-cli"
else
  export AWS_CONFIG_FILE="$AWS_CONFIG_DIR/config"
fi

s3() {
  if [ -n "$BACKUP_S3_ENDPOINT" ]; then
    $AWS_CLI --endpoint-url "$BACKUP_S3_ENDPOINT" s3 "$@"
  else
    $AWS_CLI s3 "$@"
  fi
}

s3_uri() { echo "s3://$BACKUP_S3_BUCKET/$BACKUP_S3_PREFIX/$1"; }

# Names of the backups in daily/ or weekly/, oldest first.
list_backups() {
  s3 ls "$(s3_uri "$1/")" | awk '{print $4}' | grep -E '^blog-[0-9]{8}-[0-9]{6}\.dump(\.enc)?$' | sort || true
}

log() { echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"; }
