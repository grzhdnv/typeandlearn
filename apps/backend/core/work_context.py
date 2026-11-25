"""Transaction-scoped fencing for learning-data writes, separate from usage accounting."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from sqlalchemy import event, text
from sqlmodel import Session, col, select

from models.jobs import BackgroundJobRecord, utc_now


class LeaseLostError(RuntimeError):
    """A stale worker cannot publish learning data."""


@dataclass(frozen=True)
class WorkLease:
    job_id: int
    worker_id: str
    owner_id: str
    text_id: int
    identity: str | None = None


work_lease: ContextVar[WorkLease | None] = ContextVar("work_lease", default=None)
defer_capacity: ContextVar[bool] = ContextVar("defer_capacity", default=False)


@contextmanager
def write_session(engine, text_id: int | None = None):
    """Lock and check the lease in the SAME transaction as each data mutation.

    Accounting/cache transport receipts deliberately do not use this guard: they must
    retain provider usage even when the originating worker has lost its lease.
    """
    lease = work_lease.get()
    with Session(engine) as session:
        if engine.dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        lock_text = lease.text_id if lease else text_id
        if lock_text is not None and engine.dialect.name == "postgresql":
            session.execute(text("SELECT pg_advisory_xact_lock(:text_id)"), {"text_id": lock_text})

        def validate(_session):
            if lease is None:
                return
            row = _session.exec(select(BackgroundJobRecord.id).where(
                BackgroundJobRecord.id == lease.job_id,
                *((BackgroundJobRecord.work_identity == lease.identity,) if lease.identity else ()),
                BackgroundJobRecord.worker_id == lease.worker_id,
                BackgroundJobRecord.owner_id == lease.owner_id,
                BackgroundJobRecord.text_id == lease.text_id,
                BackgroundJobRecord.status == "leased",
                col(BackgroundJobRecord.leased_until) > utc_now(),
            ).with_for_update()).first()
            if row is None:
                raise LeaseLostError("Worker lease expired or was replaced")
        validate(session)
        session.info["lease_validator"] = validate
        event.listen(session, "before_commit", validate)
        yield session
