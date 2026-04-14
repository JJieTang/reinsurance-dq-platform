from fastapi import FastAPI

app = FastAPI(title="Reinsurance DQ Platform", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    """Return a minimal health signal for Day 0 smoke testing."""
    return {"status": "ok"}

