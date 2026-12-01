from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import TripRequestSerializer
from .services.geocoding import GeocodingError
from .services.optimizer import NoFeasiblePlan
from .services.osrm import NoRouteFound, RoutingError
from .services.planner import plan_trip


def _run(data: dict):
    """Plan a trip; returns (plan, None) or (None, (http_status, message))."""
    try:
        return plan_trip(data["start"], data["finish"], data["stop_penalty"]), None
    except GeocodingError as exc:
        return None, (status.HTTP_400_BAD_REQUEST, str(exc))
    except (NoFeasiblePlan, NoRouteFound) as exc:
        return None, (status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    except RoutingError as exc:
        return None, (status.HTTP_502_BAD_GATEWAY, str(exc))


class TripPlanView(APIView):
    """
    Plan the cheapest fuel stops between two US locations.

    GET  /api/route/?start=New York, NY&finish=Los Angeles, CA
    POST /api/route/  {"start": "New York, NY", "finish": "Los Angeles, CA"}

    Locations may be "City, ST", "lat,lng" or a US address. Optional `stop_penalty` (USD per
    stop, default 5) trades a few cents of fuel for fewer stops; 0 = cheapest fuel only.
    """

    def get(self, request):
        return self._handle(request, request.query_params)

    def post(self, request):
        return self._handle(request, request.data)

    def _handle(self, request, data):
        serializer = TripRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        plan, error = _run(data)
        if error:
            return Response({"error": error[1]}, status=error[0])
        query = urlencode({"start": data["start"], "finish": data["finish"], "stop_penalty": f"{data['stop_penalty']:g}"})
        map_url = request.build_absolute_uri(f"{reverse('trip-map')}?{query}")
        return Response({"map_url": map_url, **plan})


def trip_map(request):
    """Interactive Leaflet map of the route and fuel stops (reuses the cached plan)."""
    serializer = TripRequestSerializer(data=request.GET)
    if not serializer.is_valid():
        return render(request, "routing/map.html", {"error": "Pass ?start=...&finish=..."}, status=400)
    plan, error = _run(serializer.validated_data)
    if error:
        return render(request, "routing/map.html", {"error": error[1]}, status=error[0])
    return render(request, "routing/map.html", {"plan": plan})
