from fastapi import FastAPI, UploadFile

app = FastAPI(title="Lizard Drop")


@app.get("/")
def status():
    return {"status": "ready"}


@app.post("/upload")
def receive_photo(file: UploadFile):
    contents = file.file.read()
    return {"filename": file.filename, "size": len(contents)}
