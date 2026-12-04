from django.urls import path

from cobro import views, views_catalogo, views_estimaciones, views_firmantes

app_name = "cobro"

urlpatterns = [
    path("obra/<int:obra_pk>/contratos/", views.contratos_de_la_obra, name="contratos"),
    path("contrato/<int:pk>/", views.contrato, name="contrato"),
    path("contrato/<int:pk>/editar/", views.editar, name="editar"),
    path("contrato/<int:pk>/lotes/", views.lotes, name="lotes"),
    path("contrato/<int:pk>/lotes/quitar/", views.quitar_lote, name="quitar_lote"),
    path("contrato/<int:pk>/anticipos/", views.anticipos, name="anticipos"),
    path("anticipo/<int:pk>/quitar/", views.quitar_anticipo, name="quitar_anticipo"),
    path("contrato/<int:pk>/convenio/", views.convenio, name="convenio"),
    path("contrato/<int:pk>/planos/", views.planos, name="planos"),
    path("contrato/<int:pk>/planos/subida/", views.subida_de_plano, name="subida_de_plano"),
    path("plano/<int:pk>/reemplazar/", views.reemplazar_plano, name="reemplazar_plano"),
    path("contrato/<int:pk>/catalogo/", views_catalogo.catalogo_del_contrato, name="catalogo"),
    path(
        "contrato/<int:pk>/catalogo/cerrar/",
        views_catalogo.cerrar_catalogo,
        name="cerrar_catalogo",
    ),
    path("contrato/<int:pk>/unidades/", views_catalogo.unidades_terminadas, name="unidades"),
    path("concepto/<int:pk>/", views_catalogo.concepto, name="concepto"),
    path("concepto/<int:pk>/posiciones/", views_catalogo.posiciones, name="posiciones"),
    path("concepto/<int:pk>/desligar/", views_catalogo.desligar, name="desligar"),
    path(
        "concepto/<int:pk>/planos/", views_catalogo.planos_del_concepto, name="planos_del_concepto"
    ),
    path("concepto/<int:pk>/quitar/", views_catalogo.quitar_concepto, name="quitar_concepto"),
    path(
        "contrato/<int:pk>/estimaciones/",
        views_estimaciones.estimaciones_del_contrato,
        name="estimaciones",
    ),
    path(
        "contrato/<int:pk>/estimaciones/borrador/",
        views_estimaciones.crear_borrador,
        name="crear_borrador",
    ),
    path("estimacion/<int:pk>/", views_estimaciones.estimacion, name="estimacion"),
    path("estimacion/<int:pk>/pdf/", views_estimaciones.descargar_pdf, name="pdf"),
    path("estimacion/<int:pk>/emitir/", views_estimaciones.emitir, name="emitir"),
    path("estimacion/<int:pk>/cancelar/", views_estimaciones.cancelar, name="cancelar"),
    path("estimacion/<int:pk>/borrador/", views_estimaciones.borrador, name="borrador"),
    path(
        "estimacion/<int:pk>/unidades/<int:concepto_pk>/",
        views_estimaciones.unidades,
        name="unidades_del_borrador",
    ),
    path("estimacion/<int:pk>/a-mano/<int:concepto_pk>/", views_estimaciones.a_mano, name="a_mano"),
    path("estimacion/<int:pk>/fotos/<int:concepto_pk>/", views_estimaciones.fotos, name="fotos"),
    path(
        "estimacion/<int:pk>/fotos/<int:concepto_pk>/subir/",
        views_estimaciones.subir_fotos,
        name="subir_fotos",
    ),
    path(
        "estimacion/<int:pk>/fotos/subida/",
        views_estimaciones.subida_de_foto,
        name="subida_de_foto",
    ),
    path("foto-de-estimacion/<int:pk>/quitar/", views_estimaciones.quitar_foto, name="quitar_foto"),
    path(
        "estimacion/<int:pk>/caratula/", views_estimaciones.caratula_del_borrador, name="caratula"
    ),
    path("estimacion/<int:pk>/amortizacion/", views_estimaciones.amortizacion, name="amortizacion"),
    path("estimacion/<int:pk>/retencion/", views_estimaciones.retencion, name="retencion"),
    path("estimacion/<int:pk>/renglones/", views_estimaciones.renglones, name="renglones"),
    path(
        "renglon-de-caratula/<int:pk>/quitar/",
        views_estimaciones.quitar_renglon,
        name="quitar_renglon",
    ),
    path("firmantes/", views_firmantes.todos_los_firmantes, name="todos_los_firmantes"),
    path("contrato/<int:pk>/firmantes/", views_firmantes.del_contrato, name="firmantes"),
    path(
        "contrato/<int:pk>/firmantes/subida/",
        views_firmantes.subida_de_firma,
        name="subida_de_firma",
    ),
]
