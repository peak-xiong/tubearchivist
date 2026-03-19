"""start backend python application, read env var"""

from os import environ
from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = (SCRIPT_DIR.parent / "backend").resolve()

for candidate in (Path.cwd(), BACKEND_DIR):
    candidate_str = str(candidate)
    if candidate.exists() and candidate_str not in sys.path:
        sys.path.insert(0, candidate_str)

LOG_LEVEL = "info" if environ.get("DJANGO_DEBUG") else "error"
PORT = int(environ.get("TA_BACKEND_PORT", 8080))

if __name__ == "__main__":
    try:
        import uvicorn
    except ModuleNotFoundError as err:
        raise SystemExit(
            "uvicorn is required to start the backend. "
            f"Current interpreter: {sys.executable}"
        ) from err

    uvicorn.run(
        "config.asgi:application",
        host="0.0.0.0",
        port=PORT,
        workers=4,
        log_level=LOG_LEVEL,
        reload=False,
    )
