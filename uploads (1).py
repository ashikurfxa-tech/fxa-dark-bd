"""Server-side validation of untrusted uploads. Files are only ever stored and streamed back - never executed."""
import hashlib
import mimetypes
import shlex
import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path
from flask import current_app
from werkzeug.utils import secure_filename
from PIL import Image, ImageOps

import config as cfg

Image.MAX_IMAGE_PIXELS = 80_000_000
CHUNK = 1024 * 1024

MIME_OVERRIDES = {
    "apk": "application/vnd.android.package-archive", "xapk": "application/octet-stream",
    "apks": "application/octet-stream", "mkv": "video/x-matroska", "mov": "video/quicktime",
    "m4v": "video/mp4", "webp": "image/webp", "7z": "application/x-7z-compressed",
    "rar": "application/vnd.rar", "sh": "application/octet-stream", "py": "application/octet-stream",
    "exe": "application/octet-stream", "msi": "application/octet-stream", "jar": "application/java-archive",
}
TEXT_EXTS = {"txt", "json", "py", "sh", "csv"}
ZIP_EXTS = {"zip", "apk", "xapk", "apks", "jar", "docx", "xlsx", "pptx"}
OLE_EXTS = {"doc", "xls", "ppt", "msi"}


class UploadError(Exception):
    pass


def mime_for(ext):
    return MIME_OVERRIDES.get(ext) or mimetypes.guess_type("x." + ext)[0] or "application/octet-stream"


def category(slug):
    return next((c for c in cfg.CATEGORIES if c["slug"] == slug), None)


def _sniff(path, ext):
    with open(path, "rb") as f:
        h = f.read(4096)
    if not h:
        return False
    if ext in ("jpg", "jpeg"):
        return h.startswith(b"\xff\xd8\xff")
    if ext == "png":
        return h.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "gif":
        return h[:6] in (b"GIF87a", b"GIF89a")
    if ext == "webp":
        return h[:4] == b"RIFF" and h[8:12] == b"WEBP"
    if ext == "bmp":
        return h[:2] == b"BM"
    if ext == "pdf":
        return b"%PDF-" in h[:1024]
    if ext in ZIP_EXTS:
        return h[:4] in (b"PK\x03\x04", b"PK\x05\x06") and zipfile.is_zipfile(path)
    if ext == "rar":
        return h[:6] == b"Rar!\x1a\x07"
    if ext == "7z":
        return h[:6] == b"7z\xbc\xaf\x27\x1c"
    if ext in ("gz", "tgz"):
        return h[:2] == b"\x1f\x8b"
    if ext == "tar":
        return h[257:262] == b"ustar"
    if ext in ("mp4", "m4v", "mov"):
        return h[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip")
    if ext in ("webm", "mkv"):
        return h[:4] == b"\x1a\x45\xdf\xa3"
    if ext == "avi":
        return h[:4] == b"RIFF" and h[8:12] == b"AVI "
    if ext == "mp3":
        return h[:3] == b"ID3" or h[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
    if ext == "exe":
        return h[:2] == b"MZ"
    if ext in OLE_EXTS:
        return h[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    if ext == "deb":
        return h[:8] == b"!<arch>\n"
    if ext in TEXT_EXTS:
        return b"\x00" not in h
    return False  # unknown extension: reject


def _deep_check(path, ext):
    if ext == "apk":
        with zipfile.ZipFile(path) as z:
            if "AndroidManifest.xml" not in z.namelist():
                raise UploadError("This .apk is not a valid Android package (AndroidManifest.xml missing).")
    if ext in cfg.IMAGE_EXTS:
        try:
            with Image.open(path) as im:
                im.verify()
        except Exception:
            raise UploadError("The image is corrupted or not a real image.")


def scan(path):
    """Run the configured scanner. Returns 'clean' | 'skipped'; raises UploadError if infected/required-but-failed."""
    command = current_app.config["SCAN_COMMAND"]
    if not command:
        if current_app.config["SCAN_REQUIRED"]:
            raise UploadError("Malware scanning is required but SCAN_COMMAND is not configured.")
        return "skipped"
    args = [a.replace("{path}", str(path)) for a in shlex.split(command)]
    try:
        r = subprocess.run(args, capture_output=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        if current_app.config["SCAN_REQUIRED"]:
            raise UploadError("Malware scanner unavailable - upload rejected.")
        return "skipped"
    if r.returncode == 0:
        return "clean"
    if r.returncode == 1:
        raise UploadError("Malware detected - upload rejected.")
    if current_app.config["SCAN_REQUIRED"]:
        raise UploadError("Malware scanner error - upload rejected.")
    return "skipped"


def make_thumb(path, ext, tmp_dir):
    """Returns path to a 480px webp thumbnail or None."""
    out = Path(tmp_dir) / f"{uuid.uuid4().hex}.webp"
    try:
        if ext in cfg.IMAGE_EXTS:
            src = path
        elif ext in ("mp4", "webm", "mkv", "mov", "m4v", "avi") and \
                current_app.config["ENABLE_VIDEO_THUMBS"] and shutil.which("ffmpeg"):
            frame = Path(tmp_dir) / f"{uuid.uuid4().hex}.jpg"
            for ss in ("1", "0"):
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", ss, "-i", str(path),
                                "-frames:v", "1", "-vf", "scale=480:-2", str(frame)],
                               capture_output=True, timeout=90)
                if frame.exists() and frame.stat().st_size:
                    break
            if not frame.exists():
                return None
            src = frame
        else:
            return None
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGB")
            im.thumbnail((480, 480))
            im.save(out, "WEBP", quality=80)
        if src != path:
            Path(src).unlink(missing_ok=True)
        return out
    except Exception:
        return None


def process_upload(fs, category_slug, max_bytes):
    """Validate + store an uploaded FileStorage. Returns metadata dict. Raises UploadError."""
    cat = category(category_slug)
    if not cat:
        raise UploadError("Invalid category.")
    if not fs or not fs.filename:
        raise UploadError("No file selected.")
    original = secure_filename(fs.filename) or "file"
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if ext not in cat["exts"]:
        raise UploadError(f"'.{ext or '?'}' files are not allowed in {cat['name']}. Allowed: "
                          + ", ".join("." + e for e in cat["exts"]))
    app = current_app
    tmp_dir = Path(app.config["TMP_DIR"])
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"{uuid.uuid4().hex}.part"
    sha, size = hashlib.sha256(), 0
    try:
        with open(tmp, "wb") as out:
            while True:
                chunk = fs.stream.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise UploadError(f"File is larger than the {max_bytes // (1024 * 1024)} MB limit.")
                sha.update(chunk)
                out.write(chunk)
        if size == 0:
            raise UploadError("The file is empty.")
        if not _sniff(tmp, ext):
            raise UploadError(f"The file content does not match a valid .{ext} file.")
        _deep_check(tmp, ext)
        scan_status = scan(tmp)
        thumb_tmp = make_thumb(tmp, ext, tmp_dir)
    except UploadError:
        tmp.unlink(missing_ok=True)
        raise
    except Exception:
        tmp.unlink(missing_ok=True)
        app.logger.exception("upload processing failed")
        raise UploadError("The file could not be processed.")

    storage = app.extensions["storage"]
    uid = uuid.uuid4().hex
    stored, thumb_key = f"files/{uid}.{ext}", ""
    try:
        storage.put(tmp, stored)
        if thumb_tmp:
            thumb_key = f"thumbs/{uid}.webp"
            storage.put(thumb_tmp, thumb_key)
    except Exception:
        tmp.unlink(missing_ok=True)
        storage.delete(stored)
        app.logger.exception("storage put failed")
        raise UploadError("Storage error - the file was not saved.")
    return dict(stored_name=stored, thumb_name=thumb_key, original_name=original, ext=ext,
                mime=mime_for(ext), size=size, sha256=sha.hexdigest(), scan_status=scan_status)


def process_profile_image(fs):
    """Re-encode the uploaded profile image as a clean 900px WEBP (strips metadata/payloads)."""
    if not fs or not fs.filename:
        raise UploadError("No image selected.")
    tmp_dir = Path(current_app.config["TMP_DIR"])
    tmp_dir.mkdir(parents=True, exist_ok=True)
    out = tmp_dir / f"{uuid.uuid4().hex}.webp"
    try:
        with Image.open(fs.stream) as im:
            im = ImageOps.exif_transpose(im)
            im = im.convert("RGB")
            im.thumbnail((900, 900))
            im.save(out, "WEBP", quality=88)
    except Exception:
        out.unlink(missing_ok=True)
        raise UploadError("That is not a valid image (use JPG, PNG or WEBP).")
    key = f"site/profile-{uuid.uuid4().hex}.webp"
    current_app.extensions["storage"].put(out, key)
    return key
