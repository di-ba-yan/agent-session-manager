"""Application entrypoint kept intentionally small for uvicorn and local tooling."""
from .api import app

__all__ = ["app"]
