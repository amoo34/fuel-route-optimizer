from django.conf import settings
from rest_framework import serializers


class TripRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, help_text="'City, ST', 'lat,lng' or a US address")
    finish = serializers.CharField(max_length=200, help_text="'City, ST', 'lat,lng' or a US address")
    stop_penalty = serializers.FloatField(
        required=False,
        min_value=0,
        max_value=1000,
        default=lambda: settings.FUEL_PLANNER["STOP_PENALTY_USD"],
        help_text="Dollar cost charged per stop when choosing stops; 0 = cheapest fuel regardless of stop count.",
    )
