"""
REST API of SmartParts, built with the views and permissions of InvenTree's own API.

This makes API tokens, OAuth2 scopes and roles work as in the rest of InvenTree,
and lets MCP tools call these views through inventree-mcp.
"""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from company.models import Company
from InvenTree.permissions import IsAuthenticatedOrReadScope, RolePermission
from users.permissions import check_user_role

from .services import direct_suppliers

PURCHASING = "purchase_order"


class DirectSupplierSwitch(serializers.Serializer):
    enabled = serializers.BooleanField()

    def to_internal_value(self, data):
        # BooleanField also accepts words such as "off"
        if isinstance(data, dict) and not isinstance(data.get("enabled"), bool):
            raise serializers.ValidationError({"enabled": "Must be true or false"})
        return super().to_internal_value(data)


class DirectSupplierList(APIView):
    """GET: manufacturers, and which of them are direct suppliers."""

    role_required = PURCHASING
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]

    def get(self, request):
        return Response({"companies": direct_suppliers.list_companies()})


class DirectSupplierDetail(APIView):
    """
    GET: the state of one manufacturer and which supplier parts are missing.

    POST {"enabled": true}: turn it on and create missing supplier parts. Send it
    again while "missing" is not 0.
    POST {"enabled": false}: turn it off and deactivate the parts created this way.
    """

    role_required = PURCHASING
    permission_classes = [IsAuthenticatedOrReadScope, RolePermission]
    serializer_class = DirectSupplierSwitch

    def get(self, request, pk):
        return Response(direct_suppliers.describe(self._company(pk)))

    def post(self, request, pk):
        # RolePermission has checked "add"
        if not check_user_role(request.user, PURCHASING, "change"):
            raise PermissionDenied()

        switch = DirectSupplierSwitch(data=request.data)
        switch.is_valid(raise_exception=True)
        company = self._company(pk)
        if switch.validated_data["enabled"]:
            return Response(direct_suppliers.turn_on(company.pk, request.user))
        return Response(direct_suppliers.turn_off(company.pk))

    @staticmethod
    def _company(pk):
        return get_object_or_404(Company, pk=pk, is_manufacturer=True)
