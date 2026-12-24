"""
Batch Jobs
==========
Runs a batch in InvenTree's background worker, in steps, and keeps its state in the
database. InvenTree has several server processes and restarts them from time to time,
so neither the import nor its status may depend on one of them.

A job is a DataOutput of InvenTree. Users see their own, staff sees all, and InvenTree
deletes them after a few days. Its field `errors` is the only free JSON field and
holds the state, see `start`.

If the worker is stopped during a step, InvenTree delivers the task again after some
minutes, and the job goes on with the row it was at.
"""

import logging
import time
from contextlib import nullcontext
from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..services.activity_logger import log_activity
from ..services.assembly_builder import BomItemSpec, create_assembly_with_bom
from . import importer

logger = logging.getLogger("inventree_smart_parts.batch")

OUTPUT_TYPE = "smartparts-batch"

# InvenTree stops a task after 90 seconds by default, and other tasks wait meanwhile.
# So a step searches no further row after this time.
STEP_SECONDS = 15

# A row during which the worker is stopped this often is given up.
MAX_ATTEMPTS = 2

# Without a worker for this long, the page says what it is waiting for.
WAITING_SECONDS = 15


def start(
    rows: List[Dict[str, str]],
    user,
    file_name: str = "",
    assembly: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Queue a batch and return its id.

    Args:
        rows:      Parsed rows of the file
        user:      Who started the import
        file_name: Shown in the list of imports
        assembly:  Name, description, revision and category_id of the assembly to
                   create from the parts, if one is wanted
    """
    from common.models import DataOutput

    now = timezone.now().isoformat()
    job = DataOutput.objects.create(
        user=user,
        total=len(rows),
        output_type=OUTPUT_TYPE,
        plugin="smartparts",
        errors={
            "file_name": file_name,
            "rows": rows,
            "results": [],  # one BatchRowResult for each finished row
            "assembly": assembly,
            "started_at": now,
            "updated_at": now,
            "completed_at": None,
            "attempts": 0,  # how often the current row was begun
            "busy_until": None,  # set while a task works on the job
        },
    )
    try:
        _queue(job.pk)
    except Exception:
        job.delete()
        raise
    return str(job.pk)


def find(job_id, user):
    """Return the job if it exists and the user may see it."""
    return _visible(user).filter(pk=job_id).first() if str(job_id).isdigit() else None


def recent(user, limit: int = 5) -> list:
    """Return the last jobs of the user, newest first."""
    return list(_all().filter(user=user).order_by("-pk")[:limit])


def summary(job) -> Dict[str, Any]:
    """Return the progress and the result of a job, as the batch page shows it."""
    state = job.errors
    results = state["results"]
    done = [r["action"] for r in results if r["status"] == "success"]
    failed = [r for r in results if r["status"] == "error"]
    answer = {
        "job_id": str(job.pk),
        "file_name": state["file_name"],
        "status": _status(job),
        "waiting": _is_waiting(job),
        "total_rows": job.total,
        "processed_rows": job.progress,
        "progress_percent": int(job.progress / job.total * 100) if job.total else 0,
        "created": done.count("created"),
        "updated": done.count("updated"),
        "skipped": sum(r["status"] in ("skipped", "duplicate") for r in results),
        "failed": len(failed),
        "started_at": state["started_at"],
        "completed_at": state["completed_at"],
        "errors": [
            {"row": r["row_number"], "mpn": r["mpn"], "error": r["error"]}
            for r in failed
        ],
    }
    if state["assembly"]:
        answer["assembly"] = {
            "name": state["assembly"]["name"],
            "part_id": None,
            "url": "",
            "bom_count": 0,
            "errors": [],
            **state["assembly"].get("result", {}),
        }
    return answer


def run_step(plugin, job_id: int) -> None:
    """Continue a job for a while and queue the next step. Runs in the worker."""
    job = _claim(job_id)
    if not job:
        return

    with _acting_as(job.user):
        rows_left = job.progress < job.total
        if rows_left and not _import_rows(plugin, job):
            return
        # An assembly can take long, so it gets a step of its own
        if job.progress == job.total and not (rows_left and job.errors["assembly"]):
            if not _finish(job):
                return

    if not job.complete:
        _queue(job.pk)


# ═══════════════════════════════════════════════════════════════════
#  Steps
# ═══════════════════════════════════════════════════════════════════


def _import_rows(plugin, job) -> bool:
    """Import rows until the time is up. False if the job was deleted meanwhile."""
    state = job.errors
    rows = state["rows"]
    end = time.monotonic() + STEP_SECONDS
    with importer.SearchAhead(plugin) as searches:
        while True:
            index, number = job.progress, job.progress + 1
            if time.monotonic() < end:
                searches.start(rows, index)
            if state["attempts"] > MAX_ATTEMPTS:
                error = "Stopped, because this row took too long"
                result = _failed(rows[index], number, error)
            else:
                started = searches.take(index)
                result = _import_row(plugin, rows[index], number, job.user, started)
            _log_row(result, job.user)

            state["results"].append(asdict(result))
            job.progress = number
            go_on = number < job.total and (
                # What was searched already is not thrown away
                searches.is_started(number)
                or time.monotonic() < end
            )
            state["attempts"] = 1 if go_on else 0
            if not go_on:
                state["busy_until"] = None
            if not _save(job):
                return False
            if not go_on:
                return True


def _import_row(plugin, row, number, user, started=None):
    try:
        return importer._process_single_row(row, number, plugin, user, started)
    except Exception as e:
        logger.error(f"Batch row {number} failed: {e}", exc_info=True)
        return _failed(row, number, str(e) or type(e).__name__)


def _failed(row, number, error):
    return importer.BatchRowResult(
        row_number=number, mpn=row.get("mpn", "?"), status="error", error=error
    )


def _log_row(result, user) -> None:
    if result.status == "success":
        _log("INFO", f"Part {result.action}: {result.part_name}", result.message, user)
    elif result.status == "error":
        _log("ERROR", f"Import failed for {result.mpn}", result.error, user)


def _finish(job) -> bool:
    """
    Create the assembly, if one is wanted, and complete the job.
    False if the job was deleted meanwhile.
    """
    state = job.errors
    assembly = state["assembly"]
    # Both or nothing, so that a step that was stopped can start over
    with transaction.atomic():
        if assembly:
            try:
                with transaction.atomic():
                    assembly["result"] = _create_assembly(job)
            except Exception as e:
                logger.error(f"Batch job {job.pk}: assembly failed", exc_info=True)
                assembly["result"] = {"errors": [f"Assembly creation failed: {e}"]}
        job.complete = True
        state["completed_at"] = timezone.now().isoformat()
        state["busy_until"] = None
        if not _save(job):
            transaction.set_rollback(True)
            return False

    if assembly:
        result = assembly["result"]
        created = bool(result.get("part_id"))
        _log(
            "INFO" if created else "ERROR",
            f"Assembly {'' if created else 'not '}created: {assembly['name']}",
            "; ".join(result["errors"]),
            job.user,
        )
    counts = summary(job)
    _log(
        "INFO",
        "Batch finished: {created} created, {updated} updated, "
        "{skipped} skipped, {failed} failed".format(**counts),
        "",
        job.user,
    )
    return True


def _create_assembly(job) -> Dict[str, Any]:
    state = job.errors
    assembly = state["assembly"]
    if state["attempts"] > MAX_ATTEMPTS:
        return {"errors": ["Stopped, because creating the assembly took too long"]}

    # A duplicate has the id of the existing part, which belongs into the BOM as well
    specs = [
        BomItemSpec(
            part_id=result["part_id"],
            quantity=_quantity(row),
            mpn=result["mpn"],
            reference=row.get("designator", ""),
        )
        for row, result in zip(state["rows"], state["results"])
        if result["part_id"] and result["status"] != "error"
    ]
    if not specs:
        return {
            "errors": ["No parts were successfully imported – assembly not created."]
        }

    created = create_assembly_with_bom(
        assembly_name=assembly["name"],
        bom_specs=specs,
        category_id=assembly["category_id"],
        description=assembly["description"],
        revision=assembly["revision"],
        user=job.user,
    )
    return {
        "part_id": created.assembly_part_id,
        "url": created.assembly_url,
        "bom_count": created.bom_items_created,
        "errors": created.errors,
    }


def _quantity(row) -> float:
    try:
        return float(row.get("quantity") or 1)
    except (ValueError, TypeError):
        return 1.0


# ═══════════════════════════════════════════════════════════════════
#  State
# ═══════════════════════════════════════════════════════════════════


def _all():
    from common.models import DataOutput

    return DataOutput.objects.filter(output_type=OUTPUT_TYPE)


def _visible(user):
    return _all() if user.is_staff else _all().filter(user=user)


def _queue(job_id: int) -> None:
    queue("run_batch_step", job_id)


def queue(function: str, job_id: int) -> None:
    """Let the background worker call this function of the plugin with the job."""
    from InvenTree.tasks import offload_task
    from plugin import registry

    # By name, as InvenTree's development version has the registry in another module.
    # Always in the worker: without one, the job waits instead of blocking the page.
    queued = offload_task(
        f"{type(registry).__module__}.call_plugin_function",
        "smartparts",
        function,
        job_id,
        force_async=True,
        # The step that queues the next one still counts as a duplicate of it
        check_duplicates=False,
    )
    if not queued:
        raise RuntimeError("The import could not be handed to the background worker")


def _claim(job_id: int):
    """Return the job, or None if there is nothing to do or another task is at it."""
    with transaction.atomic():
        job = _all().select_for_update().filter(pk=job_id).first()
        if not job or job.complete or _is_busy(job):
            return None
        # The worker stops this task before that, and delivers it again only later
        seconds = settings.Q_CLUSTER["timeout"] + 10
        job.errors["busy_until"] = (
            timezone.now() + timedelta(seconds=seconds)
        ).isoformat()
        job.errors["attempts"] += 1
        _save(job)
    return job


def _save(job) -> bool:
    """Save the state. False if the job was deleted, which must not bring it back."""
    job.errors["updated_at"] = timezone.now().isoformat()
    return bool(
        _all()
        .filter(pk=job.pk)
        .update(errors=job.errors, progress=job.progress, complete=job.complete)
    )


def _is_busy(job) -> bool:
    until = job.errors["busy_until"]
    return bool(until) and timezone.now() < datetime.fromisoformat(until)


def _is_waiting(job) -> bool:
    if job.complete or _is_busy(job):
        return False
    updated = datetime.fromisoformat(job.errors["updated_at"])
    return timezone.now() - updated > timedelta(seconds=WAITING_SECONDS)


def _status(job) -> str:
    if job.complete:
        return "completed"
    if job.progress == job.total:
        return "phase2" if job.errors["assembly"] else "running"
    if job.progress or _is_busy(job):
        return "running"
    return "pending"


def _acting_as(user):
    """Name the user in InvenTree's audit log, which exists since 1.7."""
    try:
        from auditlog.context import set_actor
    except ImportError:
        return nullcontext()
    return set_actor(user)


def _log(level, message, details, user) -> None:
    log_activity(level, message, details, user, "Batch")
