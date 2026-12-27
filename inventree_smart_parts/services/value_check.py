"""
Finds parameters that were saved without their unit.

SmartParts 1.2.0 and older saved only the number: 100 nF became "100", which InvenTree
reads in the unit of the template, for example as 100 µF. A bare number can also be
right, so each one is compared with the distributors. Nothing is changed.

A check runs in the background worker in steps. Its state is a DataOutput, like that of
a batch in batch/jobs.py, and InvenTree deletes it after a few days.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor

from .activity_logger import log_activity
from .order_check import same_manufacturer
from .parameter_normalizer import (
    is_number,
    load_learned_parameters,
    normalize_parameter,
    normalize_parameter_name,
    same_quantity,
)

OUTPUT_TYPE = "smartparts-value-check"

# InvenTree stops a task after 90 seconds by default, see batch/jobs.py
STEP_SECONDS = 15

# Parts that are searched at the same time
PARALLEL = 5

# After so many parts in a row without an answer, for example because the daily limit
# of a distributor is reached, the check ends and can go on later
MAX_FAILURES = 10

# A check without progress for so long has failed, and does not block a new one
STUCK_SECONDS = 3600


class AlreadyRunning(Exception):
    """Another user has started a check that is not finished."""


def start(user, after: int = 0):
    """
    Queue a check of all parts with an ID above `after`, and return the job and True.

    Two at a time would only use up the daily limit of the distributors, so this
    returns the running one and False, or raises AlreadyRunning if the user may not see it.
    """
    from django.db import transaction
    from plugin.models import PluginConfig

    with transaction.atomic():
        # Two requests at the same time would both find no running check
        PluginConfig.objects.select_for_update().filter(key="smartparts").first()
        if job := _running():
            if find(job.pk, user):
                return job, False
            raise AlreadyRunning()
        job = _create(user, after)

    # After the transaction, so that the worker finds the job
    if not job.complete:
        try:
            _queue(job.pk)
        except Exception:
            job.delete()
            raise
    return job, True


def _running():
    for job in _all().filter(complete=False).order_by("-pk"):
        if time.time() - job.errors["active"] < STUCK_SECONDS:
            return job
    return None


def _create(user, after: int):
    from common.models import DataOutput

    parts = sorted(pk for pk in _bare_numbers() if pk > after)
    return DataOutput.objects.create(
        user=user,
        total=len(parts),
        output_type=OUTPUT_TYPE,
        plugin="smartparts",
        complete=not parts,
        errors={
            "parts": parts,
            "wrong": [],
            "unchecked": [],
            "failures": 0,  # parts in a row without an answer
            "active": time.time(),  # when the last step was done
            "stopped_after": None,  # ID of the last part that was checked
        },
    )


def find(job_id: int, user):
    """Return the job if it exists and the user may see it."""
    jobs = _all() if user.is_staff else _all().filter(user=user)
    return jobs.filter(pk=job_id).first()


def run_step(plugin, job_id: int) -> None:
    """Check some more parts and queue the next step. Runs in the worker."""
    job = _all().filter(pk=job_id, complete=False).first()
    if not job:
        return
    state, begin = job.errors, job.progress
    end = time.monotonic() + STEP_SECONDS
    with ThreadPoolExecutor(PARALLEL * 5) as pool:
        while not job.complete:
            chunk = state["parts"][job.progress : job.progress + PARALLEL]
            _check_parts(plugin, chunk, state, pool)
            job.progress += len(chunk)
            if state["failures"] >= MAX_FAILURES:
                # Those without an answer come first when the check goes on
                done = job.progress - state["failures"]
                state["stopped_after"] = state["parts"][done - 1] if done else 0
                state["unchecked"] = [
                    row
                    for row in state["unchecked"]
                    if row["part"] <= state["stopped_after"]
                ]
                job.progress = done
                job.complete = True
            elif job.progress >= job.total:
                job.complete = True
            if time.monotonic() > end:
                break

    state["active"] = time.time()
    # Only if no other task did the same step, and the job was not deleted
    saved = (
        _all()
        .filter(pk=job.pk, progress=begin, complete=False)
        .update(errors=state, progress=job.progress, complete=job.complete)
    )
    if not saved:
        return
    if not job.complete:
        _queue(job.pk)
        return
    log_activity(
        "INFO",
        "Value check stopped" if state["stopped_after"] is not None else "Value check",
        f"{job.progress} of {job.total} parts, {len(state['wrong'])} wrong values",
        job.user,
        "Batch",
    )


def _all():
    from common.models import DataOutput

    return DataOutput.objects.filter(output_type=OUTPUT_TYPE)


def _queue(job_id: int) -> None:
    from ..batch.jobs import queue

    queue("run_value_check_step", job_id)


def _bare_numbers(part_ids=None) -> dict:
    """Return {part ID: [parameters with a number, but without the unit]}."""
    from common.models import Parameter
    from django.contrib.contenttypes.models import ContentType
    from part.models import Part

    parameters = Parameter.objects.filter(
        model_type=ContentType.objects.get_for_model(Part)
    ).exclude(template__units="")
    if part_ids is not None:
        parameters = parameters.filter(model_id__in=part_ids)
    found = {}
    for item in parameters.select_related("template").order_by("template__name"):
        if is_number(item.data.strip()):
            found.setdefault(item.model_id, []).append(item)
    return found


def _check_parts(plugin, part_ids: list, state: dict, pool) -> None:
    from part.models import Part

    from .part_search import find_part, is_ready, start_search

    numbers = _bare_numbers(part_ids)
    parts = Part.objects.in_bulk(part_ids)
    searches = {}
    for pk in part_ids:
        item = _manufacturer_part(parts[pk]) if pk in parts and pk in numbers else None
        if item:
            name = item.manufacturer.name
            searches[pk] = item, start_search(plugin, item.MPN, pool, name)

    for pk in part_ids:
        if pk not in parts or pk not in numbers:
            continue  # deleted or corrected since the start
        part = parts[pk]
        if pk not in searches:
            _add_unchecked(state, part, "It has no manufacturer with an MPN")
            continue

        item, started = searches[pk]
        data, sources, _ = find_part(
            plugin, item.MPN, item.manufacturer.name, started=started
        )
        answers = {s: a for s, a in sources.items() if is_ready(plugin, s)}
        failed = [
            f"{source}: {answer}"
            for source, answer in answers.items()
            if isinstance(answer, str)
        ]
        if data and not same_manufacturer(data.manufacturer, item.manufacturer.name):
            data = None
        if not data:
            # One distributor that always fails must not stop the others
            no_answer = bool(failed) and len(failed) == len(answers)
            state["failures"] = state["failures"] + 1 if no_answer else 0
            reason = "; ".join(failed) or f"No distributor has exactly {item.MPN}"
            _add_unchecked(state, part, reason)
            continue
        state["failures"] = 0
        _compare(part, numbers[pk], data.parameters, state)


def for_spreadsheet(value):
    """Mark a text that Excel would run as a formula."""
    is_formula = re.match(r"[=@]|[+-](?![\d.,])", str(value))
    return f"'{value}" if is_formula else value


def _manufacturer_part(part):
    items = part.manufacturer_parts.exclude(MPN=None).exclude(MPN="")
    items = items.exclude(manufacturer=None)
    return items.select_related("manufacturer").order_by("pk").first()


def _compare(part, numbers: list, offered: list, state: dict) -> None:
    from ..core import get_resolved_category_templates
    from .category_parameters import _fitting

    values = {p.name.lower(): p for p in offered}
    # The category can have other names for them
    templates = get_resolved_category_templates(part.category)
    values.update({p.name.lower(): p for p in _fitting(offered, templates)})

    for item in numbers:
        name, units = item.template.name, item.template.units
        value = values.get(name.lower()) or values.get(_usual_name(name))
        if not value:
            _add_unchecked(state, part, f"No distributor has a value for {name}")
            continue
        right = right_value(item.data, units, name, value.value, value.unit)
        if right:
            state["wrong"].append(
                {
                    "part": part.pk,
                    "name": part.name,
                    "parameter": name,
                    "saved": f"{item.data.strip()} {units}",
                    "distributor": right,
                }
            )


def _usual_name(name: str) -> str:
    """The merged data of the distributors has "Voltage Rating" for "Voltage"."""
    return (normalize_parameter_name(name, load_learned_parameters()) or name).lower()


def right_value(saved: str, template_unit: str, name: str, value: str, unit) -> str:
    """
    Return the value of the distributor if the saved number has lost its unit.

    That is if both have the same number, but not the same quantity. Any other
    difference was made by someone, or the distributor has changed its data.
    """
    saved = str(saved).strip()
    offered = normalize_parameter(name, value, unit or "")
    same_number = any(
        is_number(number) and float(number) == float(saved)
        for number in (offered.value, str(value).strip())
    )
    if (
        not offered.unit
        or not same_number
        or same_quantity(saved, template_unit, offered.value, offered.unit)
    ):
        return ""
    text = f"{offered.value} {offered.unit}"
    return "" if _is_same_in_inventree(saved, template_unit, text) else text


def _is_same_in_inventree(saved: str, template_unit: str, text: str) -> bool:
    """InvenTree knows other spellings of units, such as degC."""
    from django.core.exceptions import ValidationError
    from InvenTree.conversion import convert_physical_value

    try:
        converted = float(convert_physical_value(text, template_unit))
    except (ValidationError, ValueError, TypeError):
        return False
    return abs(converted - float(saved)) <= 1e-6 * abs(converted)


def _add_unchecked(state: dict, part, reason: str) -> None:
    state["unchecked"].append({"part": part.pk, "name": part.name, "reason": reason})
