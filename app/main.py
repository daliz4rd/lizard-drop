from fastapi import FastAPI

app = FastAPI(title="Lizard Drop")


@app.get("/")
def status():
    return {"status": "ready"}
