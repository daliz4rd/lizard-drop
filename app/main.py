import os
import re
import secrets
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, UploadFile

# Read settings (like the secret key) from the .env file into environment variables
load_dotenv()

app = FastAPI(title="Lizard Drop")

# Where files are saved, like AirDrop on a Mac: photos/videos to Pictures, the rest to Downloads
MEDIA_DIR = Path.home() / "Pictures" / "Phone Media"
DOCS_DIR = Path.home() / "Downloads" / "Phone Files"

# Only these file types are accepted. Anything that can run (.exe, .bat, .ps1...) stays blocked.
MEDIA_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".dng", ".tif", ".tiff",
    ".mov", ".mp4", ".m4v",
}
DOC_EXTENSIONS = {
    ".pdf", ".txt", ".md", ".rtf", ".csv", ".json",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".pages", ".numbers", ".key",
    ".m4a", ".mp3", ".wav",
    ".vcf", ".ics", ".zip",
}
ALLOWED_EXTENSIONS = MEDIA_EXTENSIONS | DOC_EXTENSIONS

# Largest accepted file: 4 GB (long 4K videos are big)
MAX_BYTES = 4 * 1024 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024  # copy 1 MB at a time, so a huge file never sits in memory


def key_is_valid(sent_key):
    """True only if a key is configured AND the sender's key matches it."""
    expected_key = os.environ.get("LIZARD_DROP_KEY")
    if not expected_key or not sent_key:
        return False
    # compare_digest takes the same time whether the first or last character is wrong,
    # so an attacker can't guess the key one character at a time by timing the replies
    return secrets.compare_digest(sent_key, expected_key)


def safe_filename(sent_name):
    """Turn a sender-chosen name into a plain name that can't leave the save folder."""
    # Keep only the last part: "..\..\Desktop\evil.jpg" becomes "evil.jpg"
    name = Path(sent_name or "").name
    stem = Path(name).stem
    extension = Path(name).suffix.lower()
    # Replace anything that isn't a letter, digit, dash or underscore
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", stem)[:100] or "file"
    return stem + extension


def folder_for(filename):
    """Photos and videos go to Pictures; everything else to Downloads."""
    if Path(filename).suffix in MEDIA_EXTENSIONS:
        return MEDIA_DIR
    return DOCS_DIR


def create_new_file(folder, filename):
    """Open a brand-new file, adding -1, -2... instead of overwriting; return (path, file)."""
    stem = Path(filename).stem
    extension = Path(filename).suffix
    number = 0
    while True:
        candidate = filename if number == 0 else f"{stem}-{number}{extension}"
        destination = folder / candidate
        try:
            # "xb" = create a new file for bytes, and fail if it already exists
            return destination, open(destination, "xb")
        except FileExistsError:
            number += 1


def copy_with_limit(source, target, limit):
    """Copy in chunks; return the total size, or None as soon as it goes over the limit."""
    total = 0
    while chunk := source.read(CHUNK_BYTES):
        total += len(chunk)
        if total > limit:
            return None
        target.write(chunk)
    return total


def notify_arrival(saved_file):
    """Pop up a Windows notification; clicking it opens the folder (never runs the file)."""
    try:
        from windows_toasts import Toast, WindowsToaster

        toast = Toast([f"Received {saved_file.name}", f"Saved in {saved_file.parent.name}"])
        toast.launch_action = saved_file.parent.as_uri()
        WindowsToaster("Lizard Drop").show_toast(toast)
    except Exception as error:
        # The file is already saved; a missing pop-up must not turn that into a failure
        print(f"Lizard Drop: saved {saved_file.name}, but the notification failed: {error!r}")


@app.get("/")
def status():
    return {"status": "ready"}


@app.post("/upload")
def receive_file(file: UploadFile, x_api_key: str | None = Header(default=None)):
    # 1. Is this really my phone?
    if not key_is_valid(x_api_key):
        raise HTTPException(status_code=401, detail="Missing or wrong key")

    # 2. Is it a file type we accept?
    filename = safe_filename(file.filename)
    if Path(filename).suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="File type not allowed")

    # 3. Save it under a new name, stopping (and cleaning up) if it's too large
    folder = folder_for(filename)
    folder.mkdir(parents=True, exist_ok=True)
    destination, new_file = create_new_file(folder, filename)
    with new_file:
        size = copy_with_limit(file.file, new_file, MAX_BYTES)
    if size is None:
        destination.unlink()
        raise HTTPException(status_code=413, detail="File too large")

    # 4. Let me know it arrived
    notify_arrival(destination)
    return {"saved_as": destination.name, "saved_in": str(folder), "size": size}
