import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from functools import wraps
from flask import request, session, abort, jsonify, make_response


# ---------- CSRF ----------
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf():
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
    good = session.get("_csrf", "")
    if not good or not hmac.compare_digest(sent, good):
        abort(400, "Invalid or missing CSRF token. Reload the page and try again.")


# ---------- Rate limiting (in-memory, per worker process) ----------
_hits = defaultdict(deque)
_lock = threading.Lock()


def allow(key, limit, window):
    now = time.monotonic()
    with _lock:
        dq = _hits[key]
        while dq and dq[0] <= now - window:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now)
        if len(_hits) > 50000:  # crude memory guard
            for k in [k for k, v in _hits.items() if not v][:10000]:
                _hits.pop(k, None)
        return True


def rate_limit(bucket, limit, window):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not allow((bucket, request.remote_addr), limit, window):
                resp = make_response("Too many requests. Please wait a moment and try again.", 429)
                resp.headers["Retry-After"] = str(window)
                return resp
            return fn(*a, **kw)
        return wrapper
    return deco


def apply_headers(resp, https):
    h = resp.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    h.setdefault("Content-Security-Policy",
                 "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
                 "media-src 'self' blob:; font-src 'self'; connect-src 'self'; object-src 'none'; "
                 "base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
    if https:
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return resp
