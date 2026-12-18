import os
import re
import secrets
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, UploadFile

# Read settings (like the secret key) from the .env file into environment variables
load_dotenv()

app = FastAPI(title="Lizard Drop")

# Where photos are saved: C:\Users\<name>\Pictures\FromPhone
SAVE_DIR = Path.home() / "Pictures" / "FromPhone"

# Only these file types are accepted (photo formats an iPhone can send)
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".gif", ".webp", ".dng"}

# Largest accepted file: 100 MB (a 48 MP ProRAW photo can be around 75 MB)
MAX_BYTES = 100 * 1024 * 1024


def key_is_valid(sent_key):
    """True only if a key is configured AND the sender's key matches it."""
    expected_key = os.environ.get("LIZARD_DROP_KEY")
    if not expected_key or not sent_key:
        return False
    # compare_digest takes the same time whether the first or last character is wrong,
    # so an attacker can't guess the key one character at a time by timing the replies
    return secrets.compare_digest(sent_key, expected_key)


def safe_filename(sent_name):
    """Turn a sender-chosen name into a plain name that can't leave SAVE_DIR."""
    # Keep only the last part: "..\..\Desktop\evil.jpg" becomes "evil.jpg"
    name = Path(sent_name or "").name
    stem = Path(name).stem
    extension = Path(name).suffix.lower()
    # Replace anything that isn't a letter, digit, dash or underscore
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", stem)[:100] or "photo"
    return stem + extension


def save_without_overwriting(folder, filename, contents):
    """Save the bytes under a name that isn't taken yet; return the path used."""
    stem = Path(filename).stem
    extension = Path(filename).suffix
    number = 0
    while True:
        candidate = filename if number == 0 else f"{stem}-{number}{extension}"
        destination = folder / candidate
        try:
            # "xb" = create a new file for bytes, and fail if it already exists
            with open(destination, "xb") as new_file:
                new_file.write(contents)
            return destination
        except FileExistsError:
            number += 1


@app.get("/")
def status():
    return {"status": "ready"}


@app.post("/upload")
def receive_photo(file: UploadFile, x_api_key: str | None = Header(default=None)):
    # 1. Is this really my phone?
    if not key_is_valid(x_api_key):
        raise HTTPException(status_code=401, detail="Missing or wrong key")

    # 2. Is it a photo type we accept?
    filename = safe_filename(file.filename)
    if Path(filename).suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="File type not allowed")

    # 3. Is it small enough? Read at most one byte over the limit, never the whole thing
    contents = file.file.read(MAX_BYTES + 1)
    if len(contents) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="File too large")

    # 4. Save it without replacing an existing photo
    SAVE_DIR.mkdir(parents=True, exist_ok=True)
    destination = save_without_overwriting(SAVE_DIR, filename, contents)
    return {"saved_as": destination.name, "size": len(contents)}
