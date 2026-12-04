from django.urls import path

from avance import views, views_saldo

app_name = "avance"

urlpatterns = [
    path("obra/<int:obra_pk>/", views.obra, name="obra"),
    path("obra/<int:obra_pk>/subida/", views.subida, name="subida"),
    path("presupuesto/<int:pk>/", views.presupuesto, name="presupuesto"),
    path("presupuesto/<int:pk>/lote/<int:lote_pk>/", views.lote, name="lote"),
    path("presupuesto/<int:pk>/posiciones/", views.posiciones, name="posiciones"),
    path("partida/<int:pk>/", views.partida, name="partida"),
    path("partida/<int:pk>/lotes/", views.posicion, name="posicion"),
    path("obra/<int:obra_pk>/saldo-inicial/", views_saldo.saldo, name="saldo"),
    path("obra/<int:obra_pk>/saldo-inicial/abrir/", views_saldo.abrir_saldo, name="abrir_saldo"),
    path("obra/<int:obra_pk>/saldo-inicial/cerrar/", views_saldo.cerrar_saldo, name="cerrar_saldo"),
    path(
        "saldo-inicial/presupuesto/<int:pk>/",
        views_saldo.saldo_del_presupuesto,
        name="saldo_del_presupuesto",
    ),
    path(
        "saldo-inicial/presupuesto/<int:pk>/lote/<int:lote_pk>/",
        views_saldo.saldo_del_lote,
        name="saldo_del_lote",
    ),
]
