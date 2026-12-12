from django.urls import path

from fuel.views import DemoView, FuelPlanView, HealthView, RootView

app_name = "fuel"

urlpatterns = [
    path("", RootView.as_view(), name="root"),
    path("demo/", DemoView.as_view(), name="demo"),
    path("health/", HealthView.as_view(), name="health"),
    path("api/v1/fuel-plan/", FuelPlanView.as_view(), name="fuel-plan"),
]
