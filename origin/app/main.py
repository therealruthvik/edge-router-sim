from fastapi import FastAPI

app = FastAPI(title="edge-router-sim origin")


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/")
def root():
    return {"service": "origin", "status": "placeholder"}
