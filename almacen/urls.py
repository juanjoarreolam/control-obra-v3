from django.urls import path

from almacen import (
    views,
    views_ajustes,
    views_almacenes,
    views_catalogo,
    views_salidas,
    views_traspasos,
    views_unidades,
)

app_name = "almacen"

urlpatterns = [
    path("obra/<int:obra_pk>/existencias/", views.existencias, name="existencias"),
    # El catálogo de almacenes (Administración).
    path("almacenes/", views_almacenes.catalogo, name="almacenes"),
    path("almacenes/<int:pk>/", views_almacenes.almacen, name="almacen"),
    path("almacenes/<int:pk>/conectar/", views_almacenes.conectar_obra, name="conectar_obra"),
    path(
        "almacenes/<int:pk>/separar/<int:obra_pk>/",
        views_almacenes.separar_obra,
        name="separar_obra",
    ),
    # El catálogo de unidades (General).
    path("catalogo-de-unidades/", views_catalogo.catalogo, name="catalogo"),
    path(
        "catalogo-de-unidades/<int:pk>/renombrar/",
        views_catalogo.renombrar_nombre,
        name="renombrar_nombre",
    ),
    path(
        "catalogo-de-unidades/<int:pk>/borrar/", views_catalogo.borrar_nombre, name="borrar_nombre"
    ),
    path(
        "catalogo-de-unidades/<int:pk>/revisar/",
        views_catalogo.revisar_nombre,
        name="revisar_nombre",
    ),
    # La ventana «Otra unidad…» (JSON).
    path(
        "insumos/<int:insumo_pk>/unidades/catalogo/",
        views_unidades.catalogo,
        name="catalogo_de_unidades",
    ),
    path("insumos/<int:insumo_pk>/unidades/alta/", views_unidades.alta, name="alta_de_unidad"),
    path(
        "insumos/<int:insumo_pk>/unidades/equivalencia/",
        views_unidades.equivalencia,
        name="equivalencia_de_unidad",
    ),
    path(
        "insumos/<int:insumo_pk>/unidades/convertir/",
        views_unidades.convertir,
        name="convertir_unidad",
    ),
    path(
        "insumos/<int:insumo_pk>/unidades/convertir/varias/",
        views_unidades.convertir_cantidades,
        name="convertir_cantidades",
    ),
    path("obra/<int:obra_pk>/traspasos/", views_traspasos.lista, name="traspasos"),
    path("obra/<int:obra_pk>/traspasos/enviar/", views_traspasos.enviar, name="enviar_traspaso"),
    path("traspasos/<int:pk>/", views_traspasos.traspaso, name="traspaso"),
    path("traspasos/<int:pk>/recibir/", views_traspasos.recibir, name="recibir_traspaso"),
    path("obra/<int:obra_pk>/salidas/", views_salidas.lista, name="salidas"),
    path("obra/<int:obra_pk>/salidas/nueva/", views_salidas.nueva, name="nueva_salida"),
    path("obra/<int:obra_pk>/salidas/foto/", views_salidas.subida_de_foto, name="subida_de_foto"),
    path("salidas/<int:pk>/", views_salidas.salida, name="salida"),
    path("salidas/<int:pk>/devolver/", views_salidas.devolver, name="devolver"),
    # Ajustes de inventario y conteos físicos.
    path("obra/<int:obra_pk>/ajustes/", views_ajustes.ajustes_de_la_obra, name="ajustes"),
    path("obra/<int:obra_pk>/ajustes/nuevo/", views_ajustes.nuevo_ajuste, name="nuevo_ajuste"),
    path(
        "insumos/<int:insumo_pk>/ajuste/",
        views_ajustes.solicitar_ajuste,
        name="solicitar_ajuste",
    ),
    path("ajustes/<int:pk>/autorizar/", views_ajustes.autorizar_ajuste, name="autorizar_ajuste"),
    path("ajustes/<int:pk>/rechazar/", views_ajustes.rechazar_ajuste, name="rechazar_ajuste"),
    path("obra/<int:obra_pk>/conteos/nuevo/", views_ajustes.nuevo_conteo, name="nuevo_conteo"),
    path("conteos/<int:pk>/", views_ajustes.conteo, name="conteo"),
    path("conteos/<int:pk>/agregar/", views_ajustes.agregar_al_conteo, name="agregar_al_conteo"),
    path("conteos/<int:pk>/descartar/", views_ajustes.descartar_conteo, name="descartar_conteo"),
    path("conteos/<int:pk>/autorizar/", views_ajustes.autorizar_conteo, name="autorizar_conteo"),
    path("conteos/<int:pk>/rechazar/", views_ajustes.rechazar_conteo, name="rechazar_conteo"),
    # Inventario inicial (un conteo físico que fija las existencias de la obra al autorizarse).
    path(
        "obra/<int:obra_pk>/inventario-inicial/",
        views_ajustes.inventario_inicial,
        name="inventario_inicial",
    ),
]
