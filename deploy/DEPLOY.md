# Deploying Advanced Blog System (public demo)

For a Linux server with Docker that already runs a Caddy reverse proxy on
ports 80/443 and a shared Docker network called `edge`. The stack publishes no
ports of its own; Caddy reaches it as `blog-web:8000` (HTTP and WebSockets).

Five containers: `blog-web` (Gunicorn + Uvicorn workers), `blog-celery` (worker), `blog-beat`
(scheduler), `blog-db` (PostgreSQL 16) and `blog-redis`. About 0.6 GB RAM and
2 GB disk in total. Works on x86-64 and ARM64.

## 1. Domain

Point a (sub)domain at the server, e.g. `mh-blog.duckdns.org`.

## 2. Get the code and configure

```bash
git clone https://github.com/MuhammadHaseeb3112/Advanced-Blog-System.git blog
cd blog
cp deploy/env.prod.example deploy/.env.prod
nano deploy/.env.prod        # SECRET_KEY, POSTGRES_PASSWORD, your domain
```

## 3. Start

```bash
docker network create edge 2>/dev/null || true
docker compose -p blog -f deploy/compose.prod.yml --env-file deploy/.env.prod up -d --build
docker compose -p blog -f deploy/compose.prod.yml --env-file deploy/.env.prod ps
```

On first start `blog-web` runs migrations, collects static files, sets the
site domain and, with `DEMO_MODE=True`, loads the demo data (`seed_demo`).

## 4. Add the site to Caddy

Mount the blog's static and media volumes into the Caddy container (in the
compose file of the stack that owns Caddy):

```yaml
services:
  caddy:
    volumes:
      - blog_static_files:/srv/blog/static:ro
      - blog_media_data:/srv/blog/media:ro
volumes:
  blog_static_files: { external: true }
  blog_media_data: { external: true }
```

Caddyfile:

```
mh-blog.duckdns.org {
	encode zstd gzip
	request_header X-Request-ID {http.request.uuid}
	header -Server
	# HSTS (with includeSubDomains) comes from Django: do not set it here too.

	handle_path /static/* {
		root * /srv/blog/static
		@hashed path_regexp \.[0-9a-f]{12}\.[a-z0-9]+$
		header @hashed Cache-Control "public, max-age=31536000, immutable"
		header Cache-Control "public, max-age=3600"
		file_server { precompressed br gzip }
	}
	handle_path /media/* {
		root * /srv/blog/media
		@webp path /blog_images/webp/*
		header @webp Cache-Control "public, max-age=31536000, immutable"
		header Cache-Control "public, max-age=604800"
		header X-Content-Type-Options nosniff
		file_server
	}
	handle {
		reverse_proxy blog-web:8000
	}
}
```

Reload Caddy. Until the volumes are mounted, Django still serves static
(WhiteNoise, hashed files cached for a year) and media itself.

## 5. Backups (off the server), nightly reset, uptime

```bash
cp deploy/env.backup.example deploy/.env.backup && chmod 600 deploy/.env.backup
nano deploy/.env.backup          # bucket, endpoint, keys (Oracle: Customer secret keys)
bash deploy/backup.sh            # first backup
bash deploy/restore.sh verify    # restores it into a scratch DB and compares row counts

crontab -e
# 22:10 UTC daily backup (keeps 7 daily + 4 weekly), Monday 23:00 restore test,
# 22:30 demo reset
10 22 * * * bash ~/blog/deploy/backup.sh >> ~/blog-backup.log 2>&1
0 23 * * 1 bash ~/blog/deploy/restore.sh verify >> ~/blog-backup.log 2>&1
30 22 * * * cd ~/blog && docker compose -p blog -f deploy/compose.prod.yml --env-file deploy/.env.prod exec -T blog-web python manage.py seed_demo --reset >> ~/blog-reset.log 2>&1
```

Restore the live database: `bash deploy/restore.sh restore latest --yes`
(stops web/celery/beat, restores, starts them). `bash deploy/restore.sh list`
shows the backups.

Monitoring: set `SENTRY_DSN` (backend) and `SENTRY_LOADER_URL` (browser) in
`deploy/.env.prod`; logs are JSON lines with a `request_id`
(`docker compose ... logs blog-web`). The GitHub workflow `uptime.yml` checks
`/health/` every 10 minutes once the repository variable `DEPLOY_URL` is set;
for faster alerts add the same URL to UptimeRobot or Better Stack.

## Updating

```bash
cd ~/blog && bash deploy/deploy.sh
```

It pulls the new code, rebuilds, waits for the health check and for the site
through Caddy, and rolls back to the previous version if either fails.

## Automatic deploys (GitHub Actions)

After CI passes on `main`, `.github/workflows/deploy.yml` connects over SSH
and runs `deploy/deploy.sh`. Turn it on in **Settings → Secrets and
variables → Actions**:

| Kind | Name | Value |
|---|---|---|
| Secret | `DEPLOY_HOST` | the server's public IP |
| Secret | `DEPLOY_USER` | `ubuntu` |
| Secret | `DEPLOY_SSH_KEY` | a private key whose public key is in the server's `~/.ssh/authorized_keys` |
| Variable | `DEPLOY_ENABLED` | `true` |
| Variable | `DEPLOY_URL` | `https://mh-blog.duckdns.org` |

## What demo mode does

- The login page offers one-click Author and Reader logins.
- Sign-up, password reset, profile and password changes and Django's
  `/admin/` are off, so the shared demo accounts keep working.
- No email is sent (the console backend is used).
- Writing, editing, deleting, likes, comments and live notifications all work;
  the data resets every night.
