import hashlib
import math
import os
import secrets
import tarfile
import sqlite3
import time
from datetime import datetime
from pathlib import Path

import click
from flask import (Flask, abort, g, jsonify, redirect, render_template, request, send_from_directory,
                   session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash

import config as cfg
import db
import security
import uploads
from storage import make_storage


def human_size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{int(n)} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(cfg.SETTINGS)
    if overrides:
        app.config.update(overrides)
    data_dir = Path(app.config["DATA_DIR"])
    data_dir.mkdir(parents=True, exist_ok=True)
    Path(app.config["TMP_DIR"]).mkdir(parents=True, exist_ok=True)

    # --- secret key: env var, else generated once and kept on the persistent volume (never in Git)
    key = os.environ.get("SECRET_KEY", "").strip()
    if not key:
        kf = data_dir / "secret_key"
        if not kf.exists():
            kf.write_text(secrets.token_hex(32))
            try:
                kf.chmod(0o600)
            except OSError:
                pass
        key = kf.read_text().strip()
    app.config.update(
        SECRET_KEY=key,
        MAX_CONTENT_LENGTH=(app.config["MAX_UPLOAD_HARD_MB"] + 5) * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=app.config["HTTPS"], PERMANENT_SESSION_LIFETIME=8 * 3600,
        JSON_SORT_KEYS=False,
    )
    if app.config["TRUSTED_PROXIES"]:
        n = app.config["TRUSTED_PROXIES"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n)

    db.init_db(app.config["DB_PATH"])
    app.extensions["storage"] = make_storage(app.config)
    app.teardown_appcontext(db.close_db)
    app.jinja_env.filters["filesize"] = human_size
    app.jinja_env.filters["dt"] = lambda s: datetime.strptime(s, "%Y-%m-%d %H:%M:%S").strftime("%d %b %Y") if s else ""
    app.jinja_env.filters["dtl"] = lambda s: (s or "")[:16] + " UTC" if s else ""

    bootstrap_admin(app)

    # ------------------------------------------------------------ hooks
    @app.before_request
    def _csrf():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            security.check_csrf()

    @app.after_request
    def _headers(resp):
        return security.apply_headers(resp, app.config["HTTPS"])

    @app.context_processor
    def _ctx():
        return dict(site=db.get_settings(), social_links=db.get_social_links(),
                    CATEGORIES=cfg.CATEGORIES, cat_by_slug={c["slug"]: c for c in cfg.CATEGORIES},
                    csrf_token=security.csrf_token, year=datetime.utcnow().year,
                    page_url=_page_url, admin_prefix="/" + app.config["ADMIN_PATH"])

    def _page_url(n):
        args = request.args.to_dict()
        args["page"] = n
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    # ------------------------------------------------------------ queries
    def query_files(q="", category="", sort="new", page=1, per_page=12, published_only=True, status=""):
        where, args = [], []
        if published_only:
            where.append("published=1")
        elif status in ("published", "draft"):
            where.append("published=?")
            args.append(1 if status == "published" else 0)
        if category in cfg.CATEGORY_SLUGS:
            where.append("category=?")
            args.append(category)
        q = (q or "").strip()[:100]
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(title LIKE ? ESCAPE '\\' OR original_name LIKE ? ESCAPE '\\' "
                         "OR description LIKE ? ESCAPE '\\')")
            args += [like] * 3
        w = (" WHERE " + " AND ".join(where)) if where else ""
        order = {"new": "created_at DESC, id DESC", "old": "created_at ASC, id ASC",
                 "popular": "downloads DESC, id DESC", "name": "title COLLATE NOCASE ASC",
                 "size": "size DESC"}.get(sort, "created_at DESC, id DESC")
        con = db.get_db()
        total = con.execute(f"SELECT COUNT(*) FROM files{w}", args).fetchone()[0]
        rows = con.execute(f"SELECT * FROM files{w} ORDER BY {order} LIMIT ? OFFSET ?",
                           args + [per_page, (page - 1) * per_page]).fetchall()
        return rows, total

    app.query_files = query_files

    def per_page():
        try:
            return max(4, min(60, int(db.get_settings()["per_page"])))
        except ValueError:
            return 12

    def get_published(file_id):
        row = db.get_db().execute("SELECT * FROM files WHERE id=? AND published=1", (file_id,)).fetchone()
        if not row:
            abort(404)
        return row

    # ------------------------------------------------------------ public pages
    @app.route("/")
    def index():
        latest, _ = query_files(per_page=8)
        counts = {r["category"]: r["n"] for r in db.get_db().execute(
            "SELECT category, COUNT(*) n FROM files WHERE published=1 GROUP BY category")}
        return render_template("index.html", latest=latest, counts=counts)

    def render_list(category):
        try:
            page = max(1, int(request.args.get("page", 1)))
        except ValueError:
            page = 1
        q = request.args.get("q", "")
        sort = request.args.get("sort", "new")
        cat = category or request.args.get("category", "")
        rows, total = query_files(q, cat, sort, page, per_page())
        pages = max(1, math.ceil(total / per_page()))
        if page > pages:
            page = pages
        return render_template("list.html", files=rows, total=total, page=page, pages=pages, q=q,
                               sort=sort, cat=cat if cat in cfg.CATEGORY_SLUGS else "",
                               fixed=bool(category))

    @app.route("/browse")
    def browse():
        return render_list(None)

    @app.route("/c/<slug>")
    def category_page(slug):
        if slug not in cfg.CATEGORY_SLUGS:
            abort(404)
        return render_list(slug)

    @app.route("/file/<int:file_id>")
    def file_page(file_id):
        f = get_published(file_id)
        previewable = f["ext"] in cfg.IMAGE_EXTS or f["ext"] in cfg.VIDEO_PREVIEW_EXTS
        return render_template("file.html", f=f, previewable=previewable,
                               is_image=f["ext"] in cfg.IMAGE_EXTS)

    # ------------------------------------------------------------ file delivery
    @app.route("/download/<int:file_id>")
    @security.rate_limit("download", 60, 60)
    def download(file_id):
        f = get_published(file_id)
        rng = request.headers.get("Range", "")
        if not rng or rng.startswith("bytes=0-"):  # count once per download, not per resumed chunk
            ip = hashlib.sha256((app.config["SECRET_KEY"] + (request.remote_addr or "")).encode()).hexdigest()[:16]
            con = db.get_db()
            con.execute("UPDATE files SET downloads=downloads+1 WHERE id=?", (file_id,))
            con.execute("INSERT INTO download_log(file_id,ts,ip_hash) VALUES(?,?,?)", (file_id, db.now(), ip))
            con.commit()
        return app.extensions["storage"].serve(f["stored_name"], f["original_name"], f["mime"], True)

    @app.route("/media/<int:file_id>")
    @security.rate_limit("media", 300, 60)
    def media(file_id):
        """Inline preview, only for verified images and videos."""
        f = get_published(file_id)
        if f["ext"] not in cfg.IMAGE_EXTS and f["ext"] not in cfg.VIDEO_PREVIEW_EXTS:
            abort(404)
        resp = app.extensions["storage"].serve(f["stored_name"], f["original_name"], f["mime"], False)
        resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
        return resp

    @app.route("/thumb/<int:file_id>")
    def thumb(file_id):
        f = get_published(file_id)
        if not f["thumb_name"]:
            abort(404)
        return app.extensions["storage"].serve(f["thumb_name"], "thumb.webp", "image/webp", False)

    @app.route("/site/profile")
    def profile_image():
        key = db.get_settings()["profile_image"]
        if not key:
            return send_from_directory(app.static_folder, "img/profile.webp", max_age=3600)
        return app.extensions["storage"].serve(key, "profile.webp", "image/webp", False)

    # ------------------------------------------------------------ JSON API
    def file_json(f):
        return dict(id=f["id"], title=f["title"], category=f["category"], description=f["description"],
                    version=f["version"], size=f["size"], size_human=human_size(f["size"]),
                    uploaded=f["created_at"], downloads=f["downloads"],
                    url=url_for("file_page", file_id=f["id"]), download_url=url_for("download", file_id=f["id"]),
                    thumb_url=url_for("thumb", file_id=f["id"]) if f["thumb_name"] else None)

    @app.route("/api/files")
    @security.rate_limit("api", 120, 60)
    def api_files():
        try:
            page = max(1, int(request.args.get("page", 1)))
        except ValueError:
            page = 1
        pp = per_page()
        rows, total = query_files(request.args.get("q", ""), request.args.get("category", ""),
                                  request.args.get("sort", "new"), page, pp)
        return jsonify(total=total, page=page, per_page=pp, files=[file_json(r) for r in rows])

    @app.route("/api/social-links")
    def api_links():
        return jsonify([dict(label=l["label"], url=l["url"], icon=l["icon"]) for l in db.get_social_links()])

    @app.route("/healthz")
    def healthz():
        db.get_db().execute("SELECT 1")
        return "ok"

    @app.route("/robots.txt")
    def robots():
        return app.response_class(f"User-agent: *\nDisallow: /{app.config['ADMIN_PATH']}/\n", mimetype="text/plain")

    # ------------------------------------------------------------ errors
    @app.errorhandler(404)
    def _404(_e):
        return render_template("error.html", code=404, msg="Signal lost. That page does not exist."), 404

    @app.errorhandler(400)
    def _400(e):
        return render_template("error.html", code=400, msg=getattr(e, "description", "Bad request")), 400

    @app.errorhandler(413)
    def _413(_e):
        msg = f"Upload too large (server hard limit {app.config['MAX_UPLOAD_HARD_MB']} MB)."
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify(error=msg), 413
        return render_template("error.html", code=413, msg=msg), 413

    @app.errorhandler(429)
    def _429(_e):
        return render_template("error.html", code=429, msg="Too many requests. Slow down."), 429

    @app.errorhandler(500)
    def _500(_e):
        return render_template("error.html", code=500, msg="Something broke on our side."), 500

    from admin import bp as admin_bp
    app.register_blueprint(admin_bp, url_prefix="/" + app.config["ADMIN_PATH"])
    register_cli(app)
    return app


def bootstrap_admin(app):
    """Create the first admin from ADMIN_USERNAME / ADMIN_PASSWORD env vars if no admin exists."""
    user, pw = os.environ.get("ADMIN_USERNAME", "").strip(), os.environ.get("ADMIN_PASSWORD", "")
    if not user or not pw:
        return
    con = db.connect(app.config["DB_PATH"])
    if con.execute("SELECT COUNT(*) FROM admins").fetchone()[0] == 0:
        if len(pw) < 10:
            app.logger.error("ADMIN_PASSWORD must be at least 10 characters; admin NOT created.")
        else:
            con.execute("INSERT INTO admins(username,password_hash,created_at) VALUES(?,?,?)",
                        (user, generate_password_hash(pw), db.now()))
            con.commit()
            app.logger.warning("First admin '%s' created. Remove ADMIN_PASSWORD from the environment now.", user)
    con.close()


def register_cli(app):
    @app.cli.command("create-admin")
    @click.option("--username", prompt=True)
    @click.password_option()
    def create_admin(username, password):
        """Create (or reset the password of) an admin account."""
        if len(password) < 10:
            raise click.ClickException("Password must be at least 10 characters.")
        con = db.connect(app.config["DB_PATH"])
        con.execute("INSERT INTO admins(username,password_hash,created_at) VALUES(?,?,?) "
                    "ON CONFLICT(username) DO UPDATE SET password_hash=excluded.password_hash",
                    (username.strip(), generate_password_hash(password), db.now()))
        con.commit()
        con.close()
        click.echo("Admin saved.")

    @app.cli.command("backup")
    @click.option("--out", default="backups", help="Directory for the archive")
    def backup(out):
        """Consistent backup: SQLite snapshot + uploads (local storage) in one .tar.gz."""
        Path(out).mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        snap = Path(app.config["DATA_DIR"]) / f"snapshot-{stamp}.db"
        src, dst = sqlite3.connect(app.config["DB_PATH"]), sqlite3.connect(snap)
        src.backup(dst)
        dst.close()
        src.close()
        archive = Path(out) / f"fxa-backup-{stamp}.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(snap, arcname="fxa.db")
            if app.config["STORAGE_BACKEND"] == "local":
                tar.add(app.config["LOCAL_UPLOAD_DIR"], arcname="uploads")
        snap.unlink()
        click.echo(f"Backup written: {archive}")
        if app.config["STORAGE_BACKEND"] != "local":
            click.echo("NOTE: files live in object storage - enable bucket versioning/replication there.")


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=int(os.environ.get("PORT", 8000)), debug=False)
