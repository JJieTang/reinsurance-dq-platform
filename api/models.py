from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Simple health payload used by smoke tests and deployment checks."""

    status: str

