#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

check_migration() (
    directory="$(mktemp -d "${TMPDIR:-/tmp}/typeandlearn-migration.XXXXXX")"
    trap 'rm -rf "$directory"' EXIT
    export DATABASE_URL="sqlite:///$directory/migration.sqlite"
    uv run --locked alembic upgrade head
    uv run --locked alembic downgrade -1
    uv run --locked alembic upgrade head
)

check_postgresql() (
    : "${TYPEANDLEARN_TEST_POSTGRES_URL:?Set TYPEANDLEARN_TEST_POSTGRES_URL to a disposable database named typeandlearn_acceptance}"
    export DATABASE_URL=sqlite://
    export GROQ_API_KEY="" OPENROUTER_API_KEY="" DEEPSEEK_API_KEY=""
    export TYPESAFE_API_KEY="" JEV_HINT_REVIEW_ENABLED=false
    export TRANSLATION_PROVIDER=llm AZURE_TRANSLATOR_KEY="" AZURE_TRANSLATOR_REGION=""
    export EMBEDDED_WORKER_ENABLED=false AUTH_MODE=local
    uv run --locked python -m unittest discover -s tests/postgresql -v
)

case "${1:-quick}" in
    quick)
        bash scripts/check.sh lint
        bash scripts/check.sh backend
        bash scripts/check.sh frontend
        ;;
    full)
        : "${TYPEANDLEARN_TEST_POSTGRES_URL:?Set TYPEANDLEARN_TEST_POSTGRES_URL to a disposable database named typeandlearn_acceptance}"
        bash scripts/check.sh quick
        bash scripts/check.sh migration
        bash scripts/check.sh postgresql
        CI=1 bash scripts/check.sh e2e
        bash scripts/check.sh docker
        ;;
    lint)
        uv run --locked ruff check apps/backend tests
        ;;
    backend)
        uv run --locked pyright --pythonpath .venv/bin/python
        uv run --locked python scripts/test_backend.py
        uv run --locked python -m compileall apps/backend
        ;;
    frontend)
        npm run check:frontend
        npm run test:frontend
        ;;
    migration)
        check_migration
        ;;
    postgresql)
        check_postgresql
        ;;
    e2e)
        npm run test:e2e
        ;;
    docker)
        docker buildx build --output=type=cacheonly --file apps/backend/Dockerfile .
        docker buildx build --output=type=cacheonly --file apps/frontend/Dockerfile .
        ;;
    *)
        printf 'Usage: %s [quick|full|lint|backend|frontend|migration|postgresql|e2e|docker]\n' "$0" >&2
        exit 2
        ;;
esac
