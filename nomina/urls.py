from django.urls import path

from nomina import views

app_name = "nomina"

urlpatterns = [
    path("maistros/", views.maistros, name="maistros"),
    path("maistros/nuevo/", views.maistro_nuevo, name="maistro_nuevo"),
    path("maistros/<int:pk>/", views.maistro, name="maistro"),
    path("obra/<int:obra_pk>/semanal/", views.semanal, name="semanal"),
    path("obra/<int:obra_pk>/previa/", views.previa, name="previa"),
    path("obra/<int:obra_pk>/cuotas/", views.cuotas, name="cuotas"),
    path("obra/<int:obra_pk>/comparacion/", views.comparacion, name="comparacion"),
]
