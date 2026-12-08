"""Pluggable file storage. Files never live in the Git repo and are never served from a static path.

local -> a directory on a persistent volume (DATA_DIR/uploads)
s3    -> any S3-compatible object storage (AWS S3, Cloudflare R2, Backblaze B2, MinIO, Wasabi...)
Both stream files through the app so internal paths/bucket URLs are never exposed.
"""
import mimetypes
import shutil
from pathlib import Path
from flask import Response, request, send_file, abort


class LocalStorage:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _p(self, key):
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents:
            raise ValueError("bad key")
        return p

    def put(self, local_path, key):
        dst = self._p(key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(local_path), str(dst))  # works across filesystems

    def delete(self, key):
        if not key:
            return
        try:
            self._p(key).unlink()
        except (FileNotFoundError, ValueError):
            pass

    def exists(self, key):
        try:
            return self._p(key).is_file()
        except ValueError:
            return False

    def serve(self, key, name, mime, attachment):
        try:
            p = self._p(key)
        except ValueError:
            abort(404)
        if not p.is_file():
            abort(404)
        return send_file(p, mimetype=mime, as_attachment=attachment, download_name=name,
                         conditional=True, max_age=0 if attachment else 3600)


class S3Storage:
    def __init__(self, cfg):
        import boto3  # lazy: only needed for this backend
        from botocore.config import Config
        self.bucket = cfg["S3_BUCKET"]
        self.prefix = cfg["S3_PREFIX"]
        self.client = boto3.client(
            "s3", region_name=cfg["S3_REGION"], endpoint_url=cfg["S3_ENDPOINT_URL"],
            aws_access_key_id=cfg["S3_ACCESS_KEY_ID"], aws_secret_access_key=cfg["S3_SECRET_ACCESS_KEY"],
            config=Config(signature_version="s3v4", retries={"max_attempts": 4}))

    def _k(self, key):
        return f"{self.prefix}{key}"

    def put(self, local_path, key):
        self.client.upload_file(str(local_path), self.bucket, self._k(key))
        Path(local_path).unlink(missing_ok=True)

    def delete(self, key):
        if key:
            self.client.delete_object(Bucket=self.bucket, Key=self._k(key))

    def exists(self, key):
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._k(key))
            return True
        except Exception:
            return False

    def serve(self, key, name, mime, attachment):
        kw = dict(Bucket=self.bucket, Key=self._k(key))
        rng = request.headers.get("Range")
        if rng:
            kw["Range"] = rng
        try:
            obj = self.client.get_object(**kw)
        except Exception:
            abort(404)
        body = obj["Body"]

        def gen():
            try:
                for chunk in body.iter_chunks(1024 * 1024):
                    yield chunk
            finally:
                body.close()

        partial = bool(rng and obj.get("ContentRange"))
        resp = Response(gen(), status=206 if partial else 200, mimetype=mime)
        resp.headers["Content-Length"] = str(obj["ContentLength"])
        resp.headers["Accept-Ranges"] = "bytes"
        if partial:
            resp.headers["Content-Range"] = obj["ContentRange"]
        from werkzeug.http import dump_options_header
        disp = dump_options_header("attachment" if attachment else "inline", {"filename": name})
        resp.headers["Content-Disposition"] = disp
        resp.headers["Cache-Control"] = "no-store" if attachment else "public, max-age=3600"
        return resp


def make_storage(cfg):
    if cfg["STORAGE_BACKEND"] == "s3":
        missing = [k for k in ("S3_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY") if not cfg[k]]
        if missing:
            raise RuntimeError("STORAGE_BACKEND=s3 but missing: " + ", ".join(missing))
        return S3Storage(cfg)
    return LocalStorage(cfg["LOCAL_UPLOAD_DIR"])
