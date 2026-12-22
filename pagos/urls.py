from django.urls import path

from pagos import views

app_name = "pagos"

urlpatterns = [
    path("", views.lo_por_pagar, name="lo_por_pagar"),
    path("retenido/", views.lo_retenido, name="lo_retenido"),
    path("reporte/", views.reporte, name="reporte"),
    path("reporte/excel/", views.reporte_excel, name="reporte_excel"),
    path("fechas/<str:tipo>/<int:pk>/", views.fechas, name="fechas"),
    path(
        "registrar/<int:empresa_pk>/<int:proveedor_pk>/",
        views.registrar_pago,
        name="registrar_pago",
    ),
    path("gastos-indirectos/", views.gastos_indirectos, name="gastos_indirectos"),
    path("gastos-indirectos/<int:pk>/", views.gasto_indirecto, name="gasto_indirecto"),
    path(
        "gastos-indirectos/<int:pk>/quitar/",
        views.quitar_gasto_indirecto,
        name="quitar_gasto_indirecto",
    ),
]
