"""Background jobs: their status and result, which the browser polls (FR-6, NFR-3, §11)."""

from typing import Annotated

from celery.result import AsyncResult
from fastapi import APIRouter, Depends, Path

from app.schemas import Job
from app.security import current_user
from app.worker import celery_app

router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(current_user)])


@router.get("/{job_id}")
def get_job(job_id: Annotated[str, Path(max_length=64)]) -> Job:
    """PENDING until a worker takes the job, RETRY between attempts, then SUCCESS with its result or FAILURE."""
    job = AsyncResult(job_id, app=celery_app)
    if job.successful():
        return Job(job_id=job_id, status=job.status, result=job.result)
    if job.failed():  # the details stay in the worker's log and the dead-letter list, not in the response
        return Job(job_id=job_id, status=job.status, error="The job failed after 3 retries; an admin can see why.")
    return Job(job_id=job_id, status=job.status)
