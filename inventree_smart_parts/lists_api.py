"""REST API for the lists in the Admin Center, only for administrators."""

from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from InvenTree.permissions import IsAdminOrAdminScope

from .api import StrictBoolean, _log
from .part_api import _read
from .services import mapping_lists


class EntryRequest(serializers.Serializer):
    list = serializers.ChoiceField(choices=mapping_lists.NAMES)
    name = serializers.CharField(max_length=500)
    value = serializers.CharField(max_length=500, default="", allow_blank=True)
    ignored = StrictBoolean(default=False)
    remove = StrictBoolean(default=False)

    def validate(self, data):
        if data["ignored"] and data["list"] != mapping_lists.PARAMETERS:
            raise ValidationError({"ignored": "Only parameters can be ignored"})
        if not (data["value"] or data["ignored"] or data["remove"]):
            raise ValidationError({"value": "Please enter a value"})
        return data


class ListRequest(serializers.Serializer):
    list = serializers.ChoiceField(choices=mapping_lists.SHOWN, required=False)


class MappingLists(APIView):
    """
    GET: the learned categories, the synonyms and the names of parameters. With
    "?list=synonyms" only one of them, and what can be chosen in it.

    POST {"list": "synonyms", "name": "MLCC", "value": "Ceramic Capacitor"}: add or
    change one entry. With "remove": true it is removed. A parameter with
    "ignored": true is never imported.
    """

    permission_classes = [IsAdminOrAdminScope]
    serializer_class = EntryRequest

    def get(self, request):
        options = _read(ListRequest, request.query_params)
        return Response(mapping_lists.overview(options.get("list")))

    def post(self, request):
        entry = _read(EntryRequest, request.data)
        list_name, name = entry["list"], entry["name"]
        try:
            if entry["remove"]:
                mapping_lists.remove_entry(list_name, name)
                result = "removed"
            else:
                mapping_lists.set_entry(
                    list_name, name, entry["value"], entry["ignored"]
                )
                result = "ignored" if entry["ignored"] else entry["value"]
        except ValueError as e:
            raise ValidationError({"detail": str(e)}) from None
        _log(request, f"Mapping list changed: {list_name}", f"{name}: {result}")
        return Response(mapping_lists.overview())
