"""Run backend tests with a disposable default database and no provider access."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="typeandlearn-backend-") as directory:
        environment = {
            **os.environ,
            "DATABASE_URL": f"sqlite:///{Path(directory) / 'tests.sqlite'}",
            "DEEPSEEK_API_KEY": "", "TYPESAFE_API_KEY": "", "JEV_HINT_REVIEW_ENABLED": "false", "GROQ_API_KEY": "", "OPENROUTER_API_KEY": "",
            "EMBEDDED_WORKER_ENABLED": "false", "AUTH_MODE": "local",
            "TRANSLATION_PROVIDER": "llm", "AZURE_TRANSLATOR_KEY": "", "AZURE_TRANSLATOR_REGION": "",
        }
        return subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests/backend", "-p", "test_*.py", *sys.argv[1:]],
            cwd=root, env=environment, check=False,
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
