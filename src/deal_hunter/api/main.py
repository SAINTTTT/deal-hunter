from fastapi import FastAPI

app = FastAPI(title="Deal Hunter", version="0.1.0")


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness only. It does not touch the database or any provider on purpose."""
    return {"status": "ok"}
