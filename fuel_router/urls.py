from django.urls import path
from fuel_router.views import RouteView, MapView

urlpatterns = [
    path("api/route/", RouteView.as_view(), name="route"),
    path("map/", MapView.as_view(), name="map"),
]
