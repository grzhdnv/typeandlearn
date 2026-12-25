"""Offline API + worker memory benchmark. Run from the repo root on macOS/Linux."""

import argparse
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/backend"))

SAMPLES = {
    "German": "Eine düst’re Wolke zieht vorbei;der Hund läuft. Er steht früh auf.",
    "English": "The cats don't sleep;they chase the birds. It's sunny.",
    "French": "L’amour et l’amitié sont précieux. Le chat dort dans le jardin.",
    "Italian": "L’amore è nell’aria. Il gatto dorme in giardino.",
    "Spanish": "El pequeño gato duerme en el jardín. ¿Dónde está el perro?",
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def evidence_for(language):
    from services.grammar_evidence import grammar_evidence

    evidence = grammar_evidence(SAMPLES[language], language)
    if language == "German" and evidence["status"] != "predicted":
        raise RuntimeError(evidence)
    return evidence


def run_worker(pipe):
    from worker import Worker
    from app_state import job_repository, text_service
    from core.database import init_db

    init_db()
    worker = Worker(job_repository, text_service)
    pipe.send("ready")
    while language := pipe.recv():
        if not worker.process_one_job():
            raise RuntimeError("No queued import")
        for _ in range(200):
            if not worker.process_one_job():
                break
        else:
            raise RuntimeError("Queue did not drain")
        pipe.send(evidence_for(language))


def wait_for_import(text_id):
    from app_state import job_repository

    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        jobs = job_repository.load_jobs_by_text(text_id, "owner_local_default")
        if any(
            job.task_type in ("process_text", "prepare_text")
            and job.status == "completed"
            for job in jobs
        ):
            if not any(job.status in ("pending", "leased", "running") for job in jobs):
                return
        time.sleep(0.05)
    raise TimeoutError("Embedded worker did not complete the import")


def receive(pipe):
    if not pipe.poll(90):
        raise TimeoutError("Worker did not respond")
    return pipe.recv()


class MemorySampler:
    """Sample combined resident memory during imports, including transient loads."""

    def __init__(self, worker_pid):
        self.pids = [os.getpid()] + ([worker_pid] if worker_pid else [])
        self.peak = 0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def read(self):
        rows = subprocess.check_output(
            ["ps", "-o", "pid=,rss=", "-p", ",".join(map(str, self.pids))], text=True
        )
        samples = {}
        for row in rows.splitlines():
            pid, rss = map(int, row.split())
            samples[pid] = rss
        return [samples[pid] for pid in self.pids]

    def run(self):
        while not self.stop.wait(0.1):
            self.peak = max(self.peak, sum(self.read()))


def report(stage, sampler, elapsed=0.0, result=None):
    rss = sampler.read()
    print(
        json.dumps(
            dict(
                stage=stage,
                api_mib=round(rss[0] / 1024, 1),
                worker_mib=round(sum(rss[1:]) / 1024, 1),
                peak_mib=round(max(sampler.peak, sum(rss)) / 1024, 1),
                total_mib=round(sum(rss) / 1024, 1),
                seconds=round(elapsed, 3),
                output=digest(result),
            )
        ),
        flush=True,
    )


def benchmark(embedded):
    from fastapi.testclient import TestClient
    from app import app

    with TestClient(app) as client:
        client.get("/readyz").raise_for_status()
        parent = None
        worker = None
        if not embedded:
            ctx = multiprocessing.get_context("spawn")
            parent, child = ctx.Pipe()
            worker = ctx.Process(target=run_worker, args=(child,))
            worker.start()
            child.close()
        sampler = MemorySampler(worker.pid if worker else None)
        try:
            if parent and receive(parent) != "ready":
                raise RuntimeError("Worker startup failed")
            report("idle", sampler)
            sampler.thread.start()
            for i, lang in enumerate([*SAMPLES, "German", "German"]):
                start = time.monotonic()
                source = "\n\n".join(f"{SAMPLES[lang]} {i}-{j}." for j in range(12))
                response = client.post(
                    "/texts",
                    json={"text": source, "language": lang, "title": f"Sample {i}"},
                )
                response.raise_for_status()
                if parent is not None:
                    parent.send(lang)
                    evidence = receive(parent)
                else:
                    wait_for_import(response.json()["id"])
                    evidence = evidence_for(lang)
                data = (
                    client.get(f"/texts/{response.json()['id']}")
                    .raise_for_status()
                    .json()["data"]
                )
                if not data["original_paragraphs"] or not data["top_words"]:
                    raise RuntimeError((lang, data["status"], data["error_message"]))
                report(
                    f"{i + 1}-{lang}",
                    sampler,
                    time.monotonic() - start,
                    [data["original_paragraphs"], data["top_words"], evidence],
                )
            sampler.stop.set()
            sampler.thread.join()
            if not worker or parent is None:
                return
            parent.send(None)
            worker.join(10)
            if worker.exitcode != 0:
                raise RuntimeError("Worker did not exit cleanly")
        finally:
            sampler.stop.set()
            if worker and worker.is_alive():
                worker.terminate()
                worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--embedded", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        os.environ.update(
            DATABASE_URL=f"sqlite:///{temp}/test.sqlite",
            AUTH_MODE="local",
            ENVIRONMENT="development",
            EMBEDDED_WORKER_ENABLED=str(args.embedded),
            PYTHON_DOTENV_DISABLED="1",
            TRANSLATION_PROVIDER="llm",
            JEV_HINT_REVIEW_ENABLED="false",
            AZURE_TRANSLATOR_KEY="",
            OPENROUTER_API_KEY="",
            DEEPSEEK_API_KEY="",
            GROQ_API_KEY="",
            TYPESAFE_API_KEY="",
        )
        benchmark(args.embedded)
