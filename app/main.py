import logging
import os
import re
import secrets
import unicodedata
from collections import defaultdict
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock, Timer
from typing import BinaryIO

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

# Read settings (like the secret key) from the .env file into environment variables
load_dotenv()

log = logging.getLogger("lizard_drop")
LOG_FILE = Path(__file__).resolve().parent.parent / "lizard-drop.log"


@asynccontextmanager
async def lifespan(app: FastAPI):
    """When the server starts: log to the window AND to a file, so there's a record afterwards."""
    log.setLevel(logging.INFO)
    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    for handler in (logging.StreamHandler(), file_handler):
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
    yield


# docs_url/redoc_url/openapi_url=None: no public page describing the API to the whole Wi-Fi
app = FastAPI(
    title="Lizard Drop", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)

# Where files are saved, like AirDrop on a Mac: photos/videos to Pictures, the rest to Downloads
MEDIA_DIR = Path.home() / "Pictures" / "Phone Media"
DOCS_DIR = Path.home() / "Downloads" / "Phone Files"

# Only these file types are accepted. Anything that can run (.exe, .bat, .ps1...) stays blocked.
MEDIA_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".dng", ".tif", ".tiff",
    ".mov", ".mp4", ".m4v",
}  # fmt: skip
DOC_EXTENSIONS = {
    ".pdf", ".txt", ".md", ".rtf", ".csv", ".json",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".pages", ".numbers", ".key",
    ".m4a", ".mp3", ".wav",
    ".vcf", ".ics", ".zip",
}  # fmt: skip
ALLOWED_EXTENSIONS = MEDIA_EXTENSIONS | DOC_EXTENSIONS

# Largest accepted file: 4 GB (long 4K videos are big)
MAX_BYTES = 4 * 1024 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024  # copy 1 MB at a time, so a huge file never sits in memory
# The upload is wrapped in a form, which adds a little around the file itself
FORM_OVERHEAD_BYTES = 1024 * 1024


def key_is_valid(sent_key: str | None) -> bool:
    """True only if a key is configured AND the sender's key matches it."""
    expected_key = os.environ.get("LIZARD_DROP_KEY")
    if not expected_key or not sent_key:
        return False
    # compare_digest takes the same time whether the first or last character is wrong,
    # so an attacker can't guess the key one character at a time by timing the replies.
    # Compare bytes: with text, compare_digest crashes on letters like "é".
    return secrets.compare_digest(sent_key.encode("utf-8"), expected_key.encode("utf-8"))


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@app.middleware("http")
async def check_key_first(request: Request, call_next):
    """The bouncer at the door: runs BEFORE FastAPI reads the upload, so a stranger
    can't make the PC store anything. Only the status page is open without the key."""
    if request.method == "GET" and request.url.path == "/":
        return await call_next(request)

    if not key_is_valid(request.headers.get("x-api-key")):
        log.warning(
            "Refused %s %s from %s: missing or wrong key",
            request.method,
            request.url.path,
            client_ip(request),
        )
        return JSONResponse({"detail": "Missing or wrong key"}, status_code=401)

    # If the phone says up front that the upload is too big, refuse before receiving it
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BYTES + FORM_OVERHEAD_BYTES:
        log.warning("Refused %s bytes from %s: too large", declared, client_ip(request))
        return JSONResponse({"detail": "File too large"}, status_code=413)

    return await call_next(request)


def safe_filename(sent_name: str | None) -> str:
    """Turn a sender-chosen name into a plain name that can't leave the save folder.
    Safe on its own: the stem keeps letters (any language), digits, - and _;
    the extension must be a plain one like ".jpg", or it's dropped."""
    # Keep only the last part: "..\..\Desktop\evil.jpg" becomes "evil.jpg"
    name = Path(sent_name or "").name
    # iPhones can send "é" as "e" + a separate accent mark; NFC joins them into one letter
    name = unicodedata.normalize("NFC", name)
    stem = Path(name).stem
    extension = Path(name).suffix.lower()
    # \w = a letter or digit in any language, or _. Everything else (spaces, dots, slashes,
    # colons, emoji, invisible direction-flipping characters) becomes _
    stem = re.sub(r"[^\w-]", "_", stem)[:100] or "file"
    if not re.fullmatch(r"\.[a-z0-9]{1,10}", extension):
        extension = ""
    return stem + extension


def folder_for(filename: str) -> Path:
    """Photos and videos go to Pictures; everything else to Downloads."""
    if Path(filename).suffix.lower() in MEDIA_EXTENSIONS:
        return MEDIA_DIR
    return DOCS_DIR


def create_new_file(folder: Path, filename: str) -> tuple[Path, BinaryIO]:
    """Open a brand-new file, adding -1, -2... instead of overwriting; return (path, file)."""
    stem = Path(filename).stem
    extension = Path(filename).suffix
    number = 0
    while True:
        candidate = filename if number == 0 else f"{stem}-{number}{extension}"
        destination = folder / candidate
        try:
            # "xb" = create a new file for bytes, and fail if it already exists
            # (no "with" here: the caller closes it after copying into it)
            return destination, open(destination, "xb")
        except FileExistsError:
            number += 1


def copy_with_limit(source: BinaryIO, target: BinaryIO, limit: int) -> int | None:
    """Copy in chunks; return the total size, or None as soon as it goes over the limit."""
    total = 0
    while chunk := source.read(CHUNK_BYTES):
        total += len(chunk)
        if total > limit:
            return None
        target.write(chunk)
    return total


def mark_as_downloaded(saved_file: Path) -> None:
    """Tag the file the way browsers tag downloads ("Mark of the Web"), so Office opens it
    in Protected View and Windows warns before running anything unpacked from it."""
    if os.name != "nt":
        return  # the tag is a Windows (NTFS) feature
    try:
        # ":Zone.Identifier" is a hidden second part of the file (an alternate data stream);
        # ZoneId=3 means "came from the Internet"
        with open(f"{saved_file}:Zone.Identifier", "w", encoding="ascii") as tag:
            tag.write("[ZoneTransfer]\nZoneId=3\n")
    except OSError as error:
        # e.g. a USB drive without NTFS: keep the file, but say loudly that it's untagged
        log.warning("Saved %s but could not tag it as downloaded: %r", saved_file.name, error)


# Files that have arrived since the last pop-up: one list per folder
waiting: defaultdict[Path, list[Path]] = defaultdict(list)


def add_to_batch(saved_file: Path) -> None:
    """Remember this file until its folder's pop-up is shown."""
    folder = saved_file.parent
    waiting[folder].append(saved_file)


# Show the pop-up once this many seconds pass with no new file
BATCH_SECONDS = 5
# The countdown that's ticking for each folder
timers: dict[Path, Timer] = {}


def restart_countdown(folder: Path) -> None:
    """Start this folder's countdown from the top, replacing one that's already ticking."""
    if folder in timers:
        timers[folder].cancel()
    timers[folder] = Timer(BATCH_SECONDS, show_batch, args=[folder])
    timers[folder].start()


# Uploads and countdowns run at the same time; only whoever holds the lock may touch the lists
batch_lock = Lock()


def announce_later(saved_file: Path) -> None:
    """Add the file to its folder's batch; the pop-up shows once no more files are arriving."""
    with batch_lock:
        add_to_batch(saved_file)
        restart_countdown(saved_file.parent)


def show_batch(folder: Path) -> None:
    """The countdown ran out: empty the folder's list and show one pop-up for all of it."""
    with batch_lock:
        if folder not in waiting:
            return  # a countdown that rang just too late to cancel already showed these
        files = waiting.pop(folder)
    notify_arrival(files)


def notify_arrival(files: list[Path]) -> None:
    """Pop up a Windows notification; clicking it opens the folder (never runs the file)."""
    try:
        from windows_toasts import Toast, WindowsToaster

        folder = files[0].parent
        what = files[0].name if len(files) == 1 else f"{len(files)} files"
        toast = Toast([f"Received {what}", f"Saved in {folder.name}"])
        toast.launch_action = folder.as_uri()
        WindowsToaster("Lizard Drop").show_toast(toast)
    except Exception as error:
        # The files are already saved; a missing pop-up must not turn that into a failure
        log.warning("Saved %s file(s), but the notification failed: %r", len(files), error)


@app.get("/")
def status():
    return {"status": "ready"}


@app.post("/upload", status_code=201)
def receive_file(request: Request, file: UploadFile):
    # 1. The key was already checked by check_key_first, before the upload was read

    # 2. Is it a file type we accept?
    filename = safe_filename(file.filename)
    if Path(filename).suffix not in ALLOWED_EXTENSIONS:
        log.warning("Refused %r from %s: type not allowed", file.filename, client_ip(request))
        raise HTTPException(status_code=415, detail="File type not allowed")

    # 3. Save it under a new name. If ANYTHING goes wrong (too large, disk full, crash),
    #    delete the half-written file instead of leaving it behind.
    folder = folder_for(filename)
    folder.mkdir(parents=True, exist_ok=True)
    destination, new_file = create_new_file(folder, filename)
    try:
        with new_file:
            size = copy_with_limit(file.file, new_file, MAX_BYTES)
        if size is None:
            log.warning("Refused %s from %s: too large", filename, client_ip(request))
            raise HTTPException(status_code=413, detail="File too large")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise

    # 4. Documents can carry macros: tag them so Windows treats them as downloads.
    #    (Photos and videos stay untagged, so they open and preview without warnings.)
    if folder == DOCS_DIR:
        mark_as_downloaded(destination)

    # 5. Record it, and let me know it arrived
    log.info("Saved %s (%s bytes) from %s", destination, size, client_ip(request))
    announce_later(destination)
    return {"saved_as": destination.name, "size": size}
