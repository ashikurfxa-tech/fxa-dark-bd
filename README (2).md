# FXA DARK BD - cyber-themed file hosting portal

Python (Flask) + SQLite + persistent file storage (server volume **or** S3-compatible bucket).
Public library (Tools, APK, Video, Pictures, Other) + secure admin dashboard.
Social links live only in the three-dot (⋮) slide-in panel.

```
app.py            app factory, public pages, API, CLI (create-admin, backup)
admin.py          admin dashboard (login, upload, edit, replace, delete, stats, links, settings)
uploads.py        server-side validation: extension allow-list, magic-byte check, APK/image deep check, scan hook, thumbnails
storage.py        local-volume and S3 backends (files streamed through the app; no paths/bucket URLs exposed)
security.py       CSRF, rate limiting, security headers
db.py             schema + seeding (SQLite, WAL)
templates/ static/   UI (no external CDNs, strict CSP)
Dockerfile docker-compose.yml Caddyfile backup.sh .env.example
```

## 1. Run locally (2 minutes)
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # edit if you like
flask --app wsgi create-admin                          # asks for username + password (min 10 chars)
python app.py                                          # http://127.0.0.1:8000   admin: /admin
```
Optional: install `ffmpeg` for automatic video thumbnails.

## 2. GitHub
1. github.com -> **New repository** -> name `fxa-dark-bd` -> **Private** (recommended) -> Create.
2. Upload **everything in this folder** (it is already safe): `app.py admin.py config.py db.py security.py storage.py uploads.py wsgi.py templates/ static/ requirements.txt Dockerfile docker-compose.yml Caddyfile backup.sh .env.example .gitignore README.md`.
3. **Never upload**: `.env`, `data/`, `backups/`. (`.gitignore` already excludes them.)
```bash
git init && git add . && git commit -m "FXA DARK BD" && git branch -M main
git remote add origin https://github.com/<you>/fxa-dark-bd.git && git push -u origin main
```
Pushing code never touches uploaded files: they live in the `/data` volume or your bucket.

## 3. Deploy - Option A: VPS with Docker (recommended: persistent disk + HTTPS built in)
Any VPS (Hetzner, DigitalOcean, Contabo...) with Ubuntu, a domain whose A record points to the server.
```bash
curl -fsSL https://get.docker.com | sh
git clone https://github.com/<you>/fxa-dark-bd.git && cd fxa-dark-bd
cp .env.example .env && nano .env          # set HTTPS=true, ADMIN_PATH=<something-secret>, ADMIN_USERNAME, ADMIN_PASSWORD
nano Caddyfile                             # replace example.com with your domain
docker compose up -d --build               # Caddy fetches the HTTPS certificate automatically
```
After the first start **delete `ADMIN_USERNAME`/`ADMIN_PASSWORD` from `.env`** and run `docker compose up -d`.
Update later: `git pull && docker compose up -d --build` (the `fxa_data` volume is untouched).
More admins / password reset: `docker compose exec app flask --app wsgi create-admin`.

## 4. Deploy - Option B: managed platform (Railway / Render / Fly.io)
Needs a **persistent volume** - without one, uploads vanish on every deploy (Render free tier has none).
1. New service from your GitHub repo (it detects the `Dockerfile`).
2. Add a volume mounted at `/data`.
3. Set variables from `.env.example` (`DATA_DIR=/data`, `HTTPS=true`, `TRUSTED_PROXIES=1`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `ADMIN_PATH`).
4. Deploy, open `https://<your-app>/<ADMIN_PATH>`, log in, then remove `ADMIN_PASSWORD` from the variables.
Note: platforms/CDNs often cap request size (Cloudflare proxy: 100 MB on free plans). For big APKs/videos, upload via the direct origin/domain or use a VPS.

## 5. Storage
**Local volume (default):** `STORAGE_BACKEND=local`, files in `$DATA_DIR/uploads`, DB in `$DATA_DIR/fxa.db`.

**S3-compatible bucket** (AWS S3, Cloudflare R2, Backblaze B2, Wasabi, MinIO):
```
STORAGE_BACKEND=s3
S3_BUCKET=my-bucket
S3_REGION=auto                 # R2: auto | AWS: e.g. us-east-1
S3_ENDPOINT_URL=https://<account>.r2.cloudflarestorage.com   # empty for AWS
S3_ACCESS_KEY_ID=...  S3_SECRET_ACCESS_KEY=...  S3_PREFIX=fxa/
```
Keep the bucket **private**. The app streams files, so visitors never see bucket URLs.
The SQLite database must still sit on a persistent disk (`DATA_DIR`) - back it up (below).
The S3 backend was written to the same interface as the local one but **was not tested against a live bucket** - try it with a small file first.

## 6. Using the admin
`https://yoursite/<ADMIN_PATH>` -> log in.
- **+ Upload**: category, title, version, description, file, *Published* checkbox. Uploads show a progress bar. Uncheck Published to keep a draft while you scan it.
- **Files**: edit info, replace the file (old blob is deleted), publish/unpublish, delete.
- **Settings**: homepage profile image (upload/replace/reset), site text, upload limit (cannot exceed `MAX_UPLOAD_HARD_MB`).
- **Links**: add/edit/reorder the ⋮ menu links. **Dashboard**: downloads per day, top files, storage used.
Your Facebook, Telegram and bot links are pre-loaded.

## 7. Security notes
- Passwords hashed (scrypt); CSRF on every POST; HttpOnly + SameSite cookies (Secure when `HTTPS=true`); login limited to 8 attempts / 15 min; download/API rate limits.
- Uploads: extension allow-list per category, magic-byte check, APK must contain `AndroidManifest.xml`, images are verified, random stored names, size limit, only images/videos can be previewed inline (sandboxed CSP), everything else is `attachment` + `nosniff`. **Uploaded files are never executed.**
- Strict CSP (no inline scripts, no third-party hosts), clickjacking and sniffing protection, HSTS when HTTPS.
- Rate limiter is in-memory per process (Docker image runs 1 worker + threads). Behind several instances, use a shared limiter or your proxy's limits.
- **Malware scanning:** the app computes SHA-256 for every file (shown on the file page and in admin with a VirusTotal link). Recommended workflow: upload as **draft** -> scan -> publish.
  Automatic: install ClamAV and set `SCAN_COMMAND=clamscan --no-summary {path}` (Docker: `docker compose build --build-arg INSTALL_CLAMAV=1`), `SCAN_REQUIRED=true` to reject when the scanner is down. Infected uploads are rejected.
  Note: ClamAV catches known malware only. You are hosting APKs/tools others will run - only publish files you have verified yourself.
- Use a non-obvious `ADMIN_PATH`, a long unique password, and keep the server updated.

## 8. Backup / restore
```bash
./backup.sh      # Docker: consistent DB snapshot + all uploads -> ./backups/fxa-backup-<date>.tar.gz
```
Local (non-Docker): `flask --app wsgi backup`. Schedule with cron (`0 3 * * * cd /path/fxa-dark-bd && ./backup.sh`) and copy archives off the server.
**Restore:** stop the app, extract the archive into `DATA_DIR` (`fxa.db` -> `DATA_DIR/fxa.db`, `uploads/` -> `DATA_DIR/uploads/`), start the app.
For S3 storage, enable bucket versioning/replication at the provider and back up only `fxa.db`.

## 9. What still needs YOU
- A server/host with a persistent volume (or bucket) and a domain for HTTPS.
- Your admin username/password (set via env or `create-admin`) and `ADMIN_PATH`.
- Optional: S3 credentials, ClamAV, a different profile image (Admin -> Settings).
- Review of what you publish: legal responsibility for hosted files is yours.

## API
`GET /api/files?q=&category=&sort=new|old|popular|name|size&page=` and `GET /api/social-links` (JSON).
