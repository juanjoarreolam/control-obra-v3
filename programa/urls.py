from django.urls import path

from programa import (
    views,
    views_cumplimiento,
    views_entregas,
    views_propuestas,
    views_suministros,
)

app_name = "programa"

urlpatterns = [
    path("obra/<int:obra_pk>/", views.obra, name="obra"),
    path("presupuesto/<int:pk>/", views.presupuesto, name="presupuesto"),
    path("presupuesto/<int:pk>/lote/<int:lote_pk>/", views.lote, name="lote"),
    path("presupuesto/<int:pk>/en-masa/", views.en_masa, name="en_masa"),
    path(
        "obra/<int:obra_pk>/suministros/",
        views_suministros.suministros_de_la_obra,
        name="suministros",
    ),
    path("obra/<int:obra_pk>/cumplimiento/", views_cumplimiento.cumplimiento, name="cumplimiento"),
    path(
        "presupuesto/<int:pk>/cumplimiento/",
        views_cumplimiento.cumplimiento_del_presupuesto,
        name="cumplimiento_del_presupuesto",
    ),
    path(
        "presupuesto/<int:pk>/lote/<int:lote_pk>/cumplimiento/",
        views_cumplimiento.cumplimiento_del_lote,
        name="cumplimiento_del_lote",
    ),
    path(
        "presupuesto/<int:pk>/sugerencia/",
        views_cumplimiento.sugerencia_del_presupuesto,
        name="sugerencia",
    ),
    path(
        "presupuesto/<int:pk>/lote/<int:lote_pk>/sugerencia/",
        views_cumplimiento.sugerencia_del_lote,
        name="sugerencia_del_lote",
    ),
    # Programa de entregas (#218).
    path("obra/<int:obra_pk>/entregas/", views_entregas.de_la_obra, name="entregas_de_la_obra"),
    path("contrato/<int:pk>/entregas/", views_entregas.contrato, name="entregas"),
    path(
        "contrato/<int:pk>/entregas/lote/<int:lote_pk>/",
        views_entregas.lote,
        name="entrega_del_lote",
    ),
    path("contrato/<int:pk>/entregas/leyenda/", views_entregas.leyenda, name="leyenda"),
    path(
        "obra/<int:obra_pk>/propuesta/",
        views_propuestas.generar,
        name="generar_propuesta",
    ),
]
