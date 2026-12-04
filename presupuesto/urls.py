from django.urls import path

from presupuesto import views, views_lotes

app_name = "presupuesto"

urlpatterns = [
    path("obra/<int:obra_pk>/publicar/", views.subir, name="subir"),
    path("publicar/<int:pk>/", views.revisar, name="revisar"),
    path("obra/<int:obra_pk>/lotes/", views_lotes.lotes, name="lotes"),
    path("obra/<int:obra_pk>/explosion/", views.explosion_de_la_obra, name="explosion_de_la_obra"),
    path(
        "obra/<int:obra_pk>/explosion/excel/",
        views.explosion_de_la_obra_excel,
        name="explosion_de_la_obra_excel",
    ),
    path(
        "obra/<int:obra_pk>/explosion/imprimir/",
        views.explosion_de_la_obra_impresa,
        name="explosion_de_la_obra_impresa",
    ),
    path("lote/<int:pk>/", views_lotes.lote, name="lote"),
    path("<int:pk>/", views.presupuesto, name="presupuesto"),
    path("<int:pk>/lotificacion/", views.nivel_de_lotificacion, name="lotificacion"),
    path("<int:pk>/partidas/", views.partidas_de_control, name="partidas"),
    path("<int:pk>/viviendas/", views_lotes.viviendas_del_prototipo, name="viviendas"),
    path("<int:pk>/renglon/<int:renglon_pk>/", views.renglon, name="renglon"),
    path("<int:pk>/renglon/<int:renglon_pk>/explosion/", views.explosion, name="explosion"),
    path(
        "<int:pk>/renglon/<int:renglon_pk>/explosion/excel/",
        views.explosion_excel,
        name="explosion_excel",
    ),
    path(
        "<int:pk>/renglon/<int:renglon_pk>/explosion/imprimir/",
        views.explosion_impresa,
        name="explosion_impresa",
    ),
]
