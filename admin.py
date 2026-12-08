import re
from functools import wraps
from urllib.parse import urlparse

from flask import (Blueprint, current_app, flash, g, jsonify, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import config as cfg
import db
import security
import uploads

bp = Blueprint("admin", __name__)
DUMMY_HASH = generate_password_hash("not-a-real-password")
ICONS = ["telegram", "bot", "facebook", "youtube", "whatsapp", "github", "web", "link"]


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        aid = session.get("admin_id")
        if not aid:
            return redirect(url_for("admin.login"))
        row = db.get_db().execute("SELECT id, username FROM admins WHERE id=?", (aid,)).fetchone()
        if not row:
            session.clear()
            return redirect(url_for("admin.login"))
        g.admin = row
        return fn(*a, **kw)
    return wrapper


def is_ajax():
    return request.headers.get("X-Requested-With") == "fetch"


def done(url):
    return jsonify(redirect=url) if is_ajax() else redirect(url)


def fail(msg, render):
    if is_ajax():
        return jsonify(error=msg), 400
    flash(msg, "error")
    return render()


def max_bytes():
    try:
        mb = int(db.get_settings()["max_upload_mb"])
    except ValueError:
        mb = 512
    return max(1, min(mb, current_app.config["MAX_UPLOAD_HARD_MB"])) * 1024 * 1024


# ------------------------------------------------------------ auth
@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ip = request.remote_addr
        username = request.form.get("username", "").strip()[:80]
        if not (security.allow(("login-ip", ip), 8, 900) and security.allow(("login-user", username.lower()), 8, 900)):
            return render_template("admin/login.html"), 429
        row = db.get_db().execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
        ok = check_password_hash(row["password_hash"] if row else DUMMY_HASH, request.form.get("password", ""))
        if row and ok:
            session.clear()
            session.permanent = True
            session["admin_id"] = row["id"]
            return redirect(url_for("admin.dashboard"))
        flash("Invalid username or password.", "error")
    return render_template("admin/login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("index"))


# ------------------------------------------------------------ dashboard
@bp.route("/")
@login_required
def dashboard():
    con = db.get_db()
    stats = con.execute("SELECT COUNT(*) total, COALESCE(SUM(published),0) pub, COALESCE(SUM(downloads),0) dl, "
                        "COALESCE(SUM(size),0) bytes FROM files").fetchone()
    per_cat = con.execute("SELECT category, COUNT(*) n, COALESCE(SUM(downloads),0) dl FROM files GROUP BY category").fetchall()
    top = con.execute("SELECT id,title,category,downloads FROM files ORDER BY downloads DESC, id DESC LIMIT 8").fetchall()
    recent = con.execute("SELECT * FROM files ORDER BY id DESC LIMIT 5").fetchall()
    days = con.execute(
        "WITH RECURSIVE d(day) AS (SELECT date('now','-13 day') UNION ALL SELECT date(day,'+1 day') FROM d WHERE day < date('now')) "
        "SELECT day, (SELECT COUNT(*) FROM download_log WHERE substr(ts,1,10)=day) n FROM d").fetchall()
    peak = max([d["n"] for d in days] + [1])
    bars = [dict(day=d["day"][5:], n=d["n"], h=round(100 * d["n"] / peak)) for d in days]
    last7 = sum(d["n"] for d in days[-7:])
    return render_template("admin/dashboard.html", stats=stats, per_cat=per_cat, top=top, recent=recent,
                           bars=bars, last7=last7, hard_mb=current_app.config["MAX_UPLOAD_HARD_MB"],
                           scan_on=bool(current_app.config["SCAN_COMMAND"]),
                           backend=current_app.config["STORAGE_BACKEND"])


# ------------------------------------------------------------ files
@bp.route("/files")
@login_required
def files():
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    rows, total = current_app.query_files(request.args.get("q", ""), request.args.get("category", ""),
                                          request.args.get("sort", "new"), page, 25, published_only=False,
                                          status=request.args.get("status", ""))
    pages = max(1, -(-total // 25))
    return render_template("admin/files.html", files=rows, total=total, page=page, pages=pages,
                           q=request.args.get("q", ""), cat=request.args.get("category", ""),
                           status=request.args.get("status", ""), sort=request.args.get("sort", "new"))


def read_form():
    f = request.form
    data = dict(title=f.get("title", "").strip(), category=f.get("category", ""),
                description=f.get("description", "").strip(), version=f.get("version", "").strip(),
                published=1 if f.get("published") else 0)
    err = None
    if not (1 <= len(data["title"]) <= 120):
        err = "Title is required (max 120 characters)."
    elif data["category"] not in cfg.CATEGORY_SLUGS:
        err = "Choose a category."
    elif len(data["version"]) > 40:
        err = "Version is too long."
    elif len(data["description"]) > 5000:
        err = "Description is too long (max 5000 characters)."
    return data, err


@bp.route("/files/new", methods=["GET", "POST"])
@login_required
def file_new():
    render = lambda: render_template("admin/file_form.html", f=request.form, editing=False,
                                     max_mb=max_bytes() // 1048576)
    if request.method == "GET":
        return render_template("admin/file_form.html", editing=False, max_mb=max_bytes() // 1048576,
                               f={"published": "1", "category": request.args.get("category", "")})
    data, err = read_form()
    if err:
        return fail(err, render)
    try:
        meta = uploads.process_upload(request.files.get("file"), data["category"], max_bytes())
    except uploads.UploadError as e:
        return fail(str(e), render)
    ts = db.now()
    con = db.get_db()
    try:
        cur = con.execute(
            "INSERT INTO files(title,category,description,version,original_name,stored_name,thumb_name,mime,ext,size,sha256,"
            "scan_status,published,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (data["title"], data["category"], data["description"], data["version"], meta["original_name"],
             meta["stored_name"], meta["thumb_name"], meta["mime"], meta["ext"], meta["size"], meta["sha256"],
             meta["scan_status"], data["published"], ts, ts))
        con.commit()
    except Exception:
        st = current_app.extensions["storage"]
        st.delete(meta["stored_name"]); st.delete(meta["thumb_name"])
        raise
    flash("Uploaded." + (" It is live on the site." if data["published"] else " Saved as draft (unpublished)."), "ok")
    return done(url_for("admin.files"))


@bp.route("/files/<int:fid>/edit", methods=["GET", "POST"])
@login_required
def file_edit(fid):
    con = db.get_db()
    row = con.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
    if not row:
        return redirect(url_for("admin.files"))
    render = lambda: render_template("admin/file_form.html", f={**dict(row), **request.form.to_dict()},
                                     editing=True, row=row, max_mb=max_bytes() // 1048576)
    if request.method == "GET":
        return render_template("admin/file_form.html", f=row, editing=True, row=row, max_mb=max_bytes() // 1048576)
    data, err = read_form()
    if err:
        return fail(err, render)
    st = current_app.extensions["storage"]
    new_file = request.files.get("file")
    meta = None
    if new_file and new_file.filename:
        try:
            meta = uploads.process_upload(new_file, data["category"], max_bytes())
        except uploads.UploadError as e:
            return fail(str(e), render)
    elif row["ext"] not in uploads.category(data["category"])["exts"]:
        return fail("The current file type is not allowed in that category - upload a replacement file too.", render)
    try:
        if meta:
            con.execute(
                "UPDATE files SET title=?,category=?,description=?,version=?,original_name=?,stored_name=?,thumb_name=?,"
                "mime=?,ext=?,size=?,sha256=?,scan_status=?,published=?,updated_at=? WHERE id=?",
                (data["title"], data["category"], data["description"], data["version"], meta["original_name"],
                 meta["stored_name"], meta["thumb_name"], meta["mime"], meta["ext"], meta["size"], meta["sha256"],
                 meta["scan_status"], data["published"], db.now(), fid))
        else:
            con.execute("UPDATE files SET title=?,category=?,description=?,version=?,published=?,updated_at=? WHERE id=?",
                        (data["title"], data["category"], data["description"], data["version"], data["published"],
                         db.now(), fid))
        con.commit()
    except Exception:
        if meta:
            st.delete(meta["stored_name"]); st.delete(meta["thumb_name"])
        raise
    if meta:  # old blobs are removed only after the DB points at the new ones
        st.delete(row["stored_name"]); st.delete(row["thumb_name"])
    flash("Changes saved." + (" File replaced." if meta else ""), "ok")
    return done(url_for("admin.files"))


@bp.route("/files/<int:fid>/delete", methods=["POST"])
@login_required
def file_delete(fid):
    con = db.get_db()
    row = con.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
    if row:
        con.execute("DELETE FROM files WHERE id=?", (fid,))
        con.commit()
        st = current_app.extensions["storage"]
        st.delete(row["stored_name"]); st.delete(row["thumb_name"])
        flash(f"Deleted '{row['title']}'.", "ok")
    return redirect(request.referrer and urlparse(request.referrer).path or url_for("admin.files"))


@bp.route("/files/<int:fid>/toggle", methods=["POST"])
@login_required
def file_toggle(fid):
    con = db.get_db()
    con.execute("UPDATE files SET published = 1 - published, updated_at=? WHERE id=?", (db.now(), fid))
    con.commit()
    return redirect(url_for("admin.files"))


# ------------------------------------------------------------ settings & profile image
@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        act = request.form.get("action")
        if act == "profile_image":
            try:
                key = uploads.process_profile_image(request.files.get("image"))
            except uploads.UploadError as e:
                flash(str(e), "error")
                return redirect(url_for("admin.settings"))
            old = db.get_settings()["profile_image"]
            db.set_setting("profile_image", key)
            db.set_setting("profile_version", str(int(db.get_settings()["profile_version"]) + 1))
            db.get_db().commit()
            if old:
                current_app.extensions["storage"].delete(old)
            flash("Profile image updated.", "ok")
        elif act == "reset_image":
            old = db.get_settings()["profile_image"]
            db.set_setting("profile_image", "")
            db.set_setting("profile_version", str(int(db.get_settings()["profile_version"]) + 1))
            db.get_db().commit()
            if old:
                current_app.extensions["storage"].delete(old)
            flash("Profile image reset to the bundled default.", "ok")
        else:
            f = request.form
            try:
                mb = int(f.get("max_upload_mb", "512"))
                pp = int(f.get("per_page", "12"))
            except ValueError:
                flash("Numbers only for limits.", "error")
                return redirect(url_for("admin.settings"))
            hard = current_app.config["MAX_UPLOAD_HARD_MB"]
            if not (1 <= mb <= hard):
                flash(f"Max upload must be between 1 and {hard} MB (server hard limit).", "error")
                return redirect(url_for("admin.settings"))
            for k, n in (("site_name", 60), ("tagline", 80), ("welcome_title", 80), ("welcome_text", 400), ("footer_text", 120)):
                db.set_setting(k, f.get(k, "").strip()[:n])
            db.set_setting("max_upload_mb", mb)
            db.set_setting("per_page", max(4, min(60, pp)))
            db.get_db().commit()
            flash("Settings saved.", "ok")
        return redirect(url_for("admin.settings"))
    return render_template("admin/settings.html", hard_mb=current_app.config["MAX_UPLOAD_HARD_MB"])


# ------------------------------------------------------------ social links
def clean_url(u):
    u = (u or "").strip()
    p = urlparse(u)
    return u if p.scheme in ("http", "https") and p.netloc and len(u) <= 500 else None


@bp.route("/links", methods=["GET", "POST"])
@login_required
def links():
    if request.method == "POST":
        f = request.form
        label, url = f.get("label", "").strip()[:60], clean_url(f.get("url"))
        icon = f.get("icon") if f.get("icon") in ICONS else "link"
        if not label or not url:
            flash("Label and a valid http(s) URL are required.", "error")
            return redirect(url_for("admin.links"))
        try:
            order = int(f.get("sort_order", 0))
        except ValueError:
            order = 0
        con = db.get_db()
        lid = f.get("id")
        if lid and lid.isdigit():
            con.execute("UPDATE social_links SET label=?,url=?,icon=?,sort_order=?,active=? WHERE id=?",
                        (label, url, icon, order, 1 if f.get("active") else 0, int(lid)))
        else:
            con.execute("INSERT INTO social_links(label,url,icon,sort_order,active) VALUES(?,?,?,?,1)",
                        (label, url, icon, order))
        con.commit()
        flash("Link saved.", "ok")
        return redirect(url_for("admin.links"))
    return render_template("admin/links.html", all_links=db.get_social_links(active_only=False), icons=ICONS)


@bp.route("/links/<int:lid>/delete", methods=["POST"])
@login_required
def link_delete(lid):
    db.get_db().execute("DELETE FROM social_links WHERE id=?", (lid,))
    db.get_db().commit()
    flash("Link removed.", "ok")
    return redirect(url_for("admin.links"))


# ------------------------------------------------------------ account
@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        row = db.get_db().execute("SELECT * FROM admins WHERE id=?", (g.admin["id"],)).fetchone()
        cur, new, new2 = (request.form.get(k, "") for k in ("current", "new", "new2"))
        if not check_password_hash(row["password_hash"], cur):
            flash("Current password is wrong.", "error")
        elif len(new) < 10:
            flash("New password must be at least 10 characters.", "error")
        elif new != new2:
            flash("New passwords do not match.", "error")
        else:
            db.get_db().execute("UPDATE admins SET password_hash=? WHERE id=?", (generate_password_hash(new), row["id"]))
            db.get_db().commit()
            flash("Password changed.", "ok")
        return redirect(url_for("admin.account"))
    return render_template("admin/account.html")
