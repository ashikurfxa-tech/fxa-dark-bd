"""Central configuration. Everything secret comes from environment variables."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # python-dotenv is optional
    pass


def _bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _exts(name, default):
    raw = os.environ.get(name, default)
    return [x.strip().lower().lstrip(".") for x in raw.split(",") if x.strip()]


CATEGORIES = [
    dict(slug="tools", name="Tools Zone", short="Tools", icon="tools", versioned=True,
         blurb="Utilities, scripts and software packages.",
         exts=_exts("TOOLS_EXTENSIONS", "zip,rar,7z,tar,gz,tgz,py,sh,txt,json,exe,msi,jar,deb")),
    dict(slug="apk", name="APK Zone", short="APK", icon="apk", versioned=True,
         blurb="Android applications, ready to install.",
         exts=_exts("APK_EXTENSIONS", "apk,xapk,apks")),
    dict(slug="video", name="Video Zone", short="Video", icon="video", versioned=False,
         blurb="Videos with in-browser preview.",
         exts=_exts("VIDEO_EXTENSIONS", "mp4,webm,mkv,mov,m4v,avi")),
    dict(slug="picture", name="Picture Zone", short="Pictures", icon="picture", versioned=False,
         blurb="Wallpapers and images gallery.",
         exts=_exts("PICTURE_EXTENSIONS", "jpg,jpeg,png,webp,gif,bmp")),
    dict(slug="other", name="Other Files", short="Other", icon="file", versioned=False,
         blurb="PDF, archives, documents and more.",
         exts=_exts("OTHER_EXTENSIONS", "pdf,zip,rar,7z,txt,csv,doc,docx,xls,xlsx,ppt,pptx,mp3,tar,gz")),
]
CATEGORY_SLUGS = [c["slug"] for c in CATEGORIES]

IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "gif", "bmp"}
VIDEO_PREVIEW_EXTS = {"mp4", "webm", "m4v", "mov"}

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data")).resolve()

SETTINGS = dict(
    DATA_DIR=DATA_DIR,
    DB_PATH=DATA_DIR / "fxa.db",
    TMP_DIR=DATA_DIR / "tmp",
    LOCAL_UPLOAD_DIR=DATA_DIR / "uploads",
    ADMIN_PATH=os.environ.get("ADMIN_PATH", "admin").strip("/ ") or "admin",
    HTTPS=_bool("HTTPS"),
    TRUSTED_PROXIES=_int("TRUSTED_PROXIES", 1),
    MAX_UPLOAD_HARD_MB=_int("MAX_UPLOAD_HARD_MB", 1024),
    SCAN_COMMAND=os.environ.get("SCAN_COMMAND", "").strip(),
    SCAN_REQUIRED=_bool("SCAN_REQUIRED"),
    STORAGE_BACKEND=os.environ.get("STORAGE_BACKEND", "local").strip().lower(),
    S3_BUCKET=os.environ.get("S3_BUCKET", ""),
    S3_REGION=os.environ.get("S3_REGION", "auto"),
    S3_ENDPOINT_URL=os.environ.get("S3_ENDPOINT_URL", "") or None,
    S3_ACCESS_KEY_ID=os.environ.get("S3_ACCESS_KEY_ID", ""),
    S3_SECRET_ACCESS_KEY=os.environ.get("S3_SECRET_ACCESS_KEY", ""),
    S3_PREFIX=os.environ.get("S3_PREFIX", "fxa/"),
    ENABLE_VIDEO_THUMBS=_bool("ENABLE_VIDEO_THUMBS", True),
)
