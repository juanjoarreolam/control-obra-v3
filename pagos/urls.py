from django.urls import path

from pagos import views

app_name = "pagos"

urlpatterns = [
    path("", views.lo_por_pagar, name="lo_por_pagar"),
]
