from django.urls import path

from . import views

urlpatterns = [
    path("route/", views.TripPlanView.as_view(), name="trip-plan"),
    path("route/map/", views.trip_map, name="trip-map"),
    # Same endpoints without the trailing slash: Django cannot redirect a POST to add it.
    path("route", views.TripPlanView.as_view()),
    path("route/map", views.trip_map),
]
