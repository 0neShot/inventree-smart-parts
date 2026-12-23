"""
Views behind the MCP tools for a BOM. In the browser, BomImport in api.py does this.

There InvenTree's importer shows the lines before they are written. Here a BOM must be
read first, which returns its number, and only lines without any doubt are written.
"""

import json

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from InvenTree.permissions import IsAuthenticatedOrReadScope, RolePermission

from .api import BomImport, BomImportRequest, _log, _visible_part
from .batch import jobs
from .services import bom_import

# A BOM that was read is a DataOutput like a job, so InvenTree deletes it after days
OUTPUT_TYPE = "smartparts-bom"


class BomRead(APIView):
    """
    GET "text" or the number of a "bom", with "columns" and "edits" as in BomImport.

    It has no URL, because the text of a BOM is too long for one. It is a GET, so that
    inventree-mcp allows it in read-only mode.
    """

    role_required = "bom"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]

    def get(self, request, pk):
        assembly = _visible_part(request, pk, assembly=True)
        params = request.query_params
        text = params.get("text")
        if params.get("bom"):
            text = _saved(request.user, params["bom"], assembly.pk).errors["text"]
        options = BomImportRequest(
            data={
                "text": text,
                "columns": json.loads(params.get("columns", "{}")),
                "edits": json.loads(params.get("edits", "{}")),
            }
        )
        options.is_valid(raise_exception=True)
        saved = {
            key: options.validated_data[key] for key in ("text", "columns", "edits")
        }
        bom, matches = _read(assembly, saved)
        number = _all().create(
            user=request.user,
            output_type=OUTPUT_TYPE,
            plugin="smartparts",
            complete=True,
            errors={"assembly": assembly.pk, **saved},
        )
        answer = BomImport.describe(assembly, bom, matches)
        for row, item in zip(answer["rows"], matches):
            row["clear"] = bom_import.is_clear(item)
        return Response({"bom_id": number.pk, **answer})


class BomWriteRequest(serializers.Serializer):
    action = serializers.ChoiceField(["create", "add", "update"])


class BomWrite(APIView):
    """
    POST for a BOM that this user has read.

    "action": "create" lets a batch create the missing parts, "add" adds the new lines
    and "update" changes the lines that are different.
    """

    role_required = "bom"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = BomWriteRequest

    def post(self, request, pk):
        options = BomWriteRequest(data=request.data)
        options.is_valid(raise_exception=True)
        action = options.validated_data["action"]
        saved = _saved(request.user, pk).errors
        assembly = _visible_part(request, saved["assembly"], assembly=True)
        _, matches = _read(assembly, saved)
        clear = [item for item in matches if bom_import.is_clear(item)]

        if action == "create":
            job = BomImport.create_parts(request, clear, f"BOM of {assembly.name}")
            _log(request, f"Creating missing parts started: {assembly.name}", "")
            return Response({"job": job})

        update = action == "update"
        ready = [item for item in clear if item.part]
        try:
            written = bom_import.write(assembly, ready, request.user, update)
        except ValueError as e:
            raise ValidationError({"detail": str(e)}) from None
        # InvenTree has no history of what its importer writes, so name the parts
        wanted = bom_import.CHANGED if update else bom_import.NEW
        _log(
            request,
            f"BOM lines {'updated' if update else 'added'}: {assembly.name}",
            ", ".join(item.part.name for item in ready if item.in_bom == wanted),
        )
        return Response({"written": written, "left": self._left(assembly, saved)})

    @staticmethod
    def _left(assembly, saved) -> list:
        """Return the lines that the BOM still does not have like this."""
        _, matches = _read(assembly, saved)
        return [
            BomImport._row(item) for item in matches if item.in_bom != bom_import.SAME
        ]


class ImportJob(APIView):
    """GET: the progress and the result of a batch."""

    role_required = "part"
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]

    def get(self, request, pk):
        job = jobs.find(pk, request.user)
        if not job:
            raise NotFound()
        return Response(jobs.summary(job))


def _read(assembly, saved: dict):
    return BomImport.read(
        assembly, "bom.csv", saved["text"].encode(), saved["columns"], saved["edits"]
    )


def _all():
    from common.models import DataOutput

    return DataOutput.objects.filter(output_type=OUTPUT_TYPE)


def _saved(user, number, assembly_id=None):
    """Return a BOM that was read before, only for the user who did it."""
    saved = get_object_or_404(_all(), pk=number, user=user)
    if assembly_id not in (None, saved.errors["assembly"]):
        raise ValidationError({"detail": "The BOM was read for another assembly"})
    return saved
