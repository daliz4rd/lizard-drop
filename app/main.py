from pathlib import Path

from fastapi import FastAPI, UploadFile

app = FastAPI(title="Lizard Drop")
# Save directory path from home
SAVE_DIR = Path.home() / "Pictures" / "FromPhone"


@app.get("/")
def status():
    return {"status": "ready"}


@app.post("/upload")
def receive_photo(file: UploadFile):
    contents = file.file.read()
    # make the folder. if any folders are missing above it, make those too. if it's already there keep going quietly
    SAVE_DIR.mkdir(parents=True, exist_ok=True)
    # address for the photo (folder + file's name)
    destination = SAVE_DIR / file.filename
    # write photo's info into a file at the address
    destination.write_bytes(contents)
    return {"filename": file.filename, "size": len(contents)}
