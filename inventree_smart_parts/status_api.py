"""REST API for what the page of SmartParts shows to everyone."""

from rest_framework.response import Response
from rest_framework.views import APIView

from InvenTree.permissions import IsAuthenticatedOrReadScope

from .part_api import _plugin
from .services import status


class Status(APIView):
    """
    GET: what works and what is missing, and for each distributor whether it is ready
    and how many requests are left.
    """

    permission_classes = [IsAuthenticatedOrReadScope]

    def get(self, request):
        plugin = _plugin()
        return Response(
            {
                "checks": status.checks(plugin),
                "distributors": status.distributors(plugin),
            }
        )
