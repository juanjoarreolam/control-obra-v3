from django.urls import path

from pagos import views

app_name = "pagos"

urlpatterns = [
    path("", views.lo_por_pagar, name="lo_por_pagar"),
    path("retenido/", views.lo_retenido, name="lo_retenido"),
    path("reporte/", views.reporte, name="reporte"),
    path("reporte/excel/", views.reporte_excel, name="reporte_excel"),
    path("fechas/<str:tipo>/<int:pk>/", views.fechas, name="fechas"),
]
