from django.urls import path

from reportes import views, views_por_pagar

app_name = "reportes"

# Las vistas del reporte de costo comparten el prefijo `obra/<pk>/costo/`: la liga del grupo
# «Reportes» en la navegación las marca a todas.
urlpatterns = [
    path("obra/<int:obra_pk>/costo/", views.obra, name="obra"),
    path("obra/<int:obra_pk>/costo/excel/", views.obra_excel, name="obra_excel"),
    path("obra/<int:obra_pk>/costo/partidas/", views.partidas, name="partidas"),
    path("obra/<int:obra_pk>/costo/partidas/excel/", views.partidas_excel, name="partidas_excel"),
    path("obra/<int:obra_pk>/costo/semanas/", views.semanas_de_la_obra, name="semanas"),
    path("obra/<int:obra_pk>/costo/semanas/excel/", views.semanas_excel, name="semanas_excel"),
    path("obra/<int:obra_pk>/bolsa/", views.bolsa, name="bolsa"),
    path("obra/<int:obra_pk>/bolsa/excel/", views.bolsa_excel, name="bolsa_excel"),
    path("obra/<int:obra_pk>/bolsa-de-indirectos/", views.indirectos, name="indirectos"),
    path("obra/<int:obra_pk>/ahorro-de-compra/", views.ahorro, name="ahorro"),
    path("obra/<int:obra_pk>/ahorro-de-compra/excel/", views.ahorro_excel, name="ahorro_excel"),
    path("por-pagar-a-contratistas/", views_por_pagar.pantalla, name="por_pagar"),
    path("por-pagar-a-contratistas/pdf/", views_por_pagar.pdf, name="por_pagar_pdf"),
]
