"""Build the Vite desk so FastAPI can serve it from frontend/dist."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"


def main() -> None:
    env = os.environ.copy()
    # Never bake localhost API hosts into the published bundle.
    env.pop("VITE_API_BASE_URL", None)
    env.pop("VITE_WS_URL", None)
    subprocess.check_call(["npm", "install"], cwd=FRONTEND, env=env)
    subprocess.check_call(["npm", "run", "build"], cwd=FRONTEND, env=env)
    index = FRONTEND / "dist" / "index.html"
    if not index.exists():
        raise SystemExit("frontend build did not produce frontend/dist/index.html")
    print(f"built {index}")


if __name__ == "__main__":
    main()
