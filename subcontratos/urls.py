from django.urls import path

from subcontratos import views, views_estimaciones, views_pagos

app_name = "subcontratos"

urlpatterns = [
    path("obra/<int:obra_pk>/", views.contratos_de_la_obra, name="contratos"),
    path("obra/<int:obra_pk>/retenido/", views.lo_retenido, name="retenido"),
    path("<int:pk>/", views.contrato, name="contrato"),
    path("<int:pk>/datos/", views.datos, name="datos"),
    path("<int:pk>/empresa/", views.empresa, name="empresa"),
    path("<int:pk>/alcance/", views.alcance, name="alcance"),
    path("<int:pk>/alcance/<int:posicion>/", views.renglon, name="renglon"),
    path("<int:pk>/anticipos/", views.anticipos, name="anticipos"),
    path(
        "<int:pk>/anticipos/<int:anticipo>/quitar/",
        views.quitar_anticipo,
        name="quitar_anticipo",
    ),
    path("<int:pk>/enviar/", views.enviar, name="enviar"),
    path("<int:pk>/autorizar/", views.autorizar, name="autorizar"),
    path("<int:pk>/rechazar/", views.rechazar, name="rechazar"),
    path("cambio/<int:pk>/autorizar/", views.autorizar_cambio, name="autorizar_cambio"),
    path("cambio/<int:pk>/rechazar/", views.rechazar_cambio, name="rechazar_cambio"),
    # Estimaciones de subcontrato (#227).
    path("<int:pk>/estimaciones/", views_estimaciones.lista, name="estimaciones"),
    path("<int:pk>/estimaciones/borrador/", views_estimaciones.borrador, name="borrador"),
    path(
        "<int:pk>/estimaciones/borrador/periodo/",
        views_estimaciones.periodo,
        name="periodo_del_borrador",
    ),
    path(
        "<int:pk>/estimaciones/borrador/amortizacion/",
        views_estimaciones.amortizacion,
        name="amortizacion_del_borrador",
    ),
    path(
        "<int:pk>/estimaciones/borrador/retencion/",
        views_estimaciones.retencion,
        name="retencion_del_borrador",
    ),
    path(
        "<int:pk>/estimaciones/borrador/deducciones/",
        views_estimaciones.deducciones,
        name="deducciones_del_borrador",
    ),
    path(
        "<int:pk>/estimaciones/borrador/devoluciones/",
        views_estimaciones.devoluciones,
        name="devoluciones_del_borrador",
    ),
    path(
        "<int:pk>/estimaciones/borrador/enviar/",
        views_estimaciones.enviar,
        name="enviar_estimacion",
    ),
    path(
        "deduccion/<int:pk>/quitar/", views_estimaciones.quitar_deduccion, name="quitar_deduccion"
    ),
    path(
        "devolucion/<int:pk>/quitar/",
        views_estimaciones.quitar_devolucion,
        name="quitar_devolucion",
    ),
    path("estimacion/<int:pk>/", views_estimaciones.estimacion, name="estimacion"),
    path(
        "estimacion/<int:pk>/autorizar/",
        views_estimaciones.autorizar,
        name="autorizar_estimacion",
    ),
    path("estimacion/<int:pk>/rechazar/", views_estimaciones.rechazar, name="rechazar_estimacion"),
    # Pagos (#228).
    path("<int:pk>/pagos/", views_pagos.pagos_del_contrato, name="pagos"),
]
