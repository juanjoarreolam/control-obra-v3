"""Las cinco pantallas de cotizar caben de lado en el piso de escritorio (`DESIGN.md`, «Layout»),
en Chromium (fixture `navegador`): a 1280 × 600 ninguna tabla esconde a la derecha lo que hay que
leer o capturar. Se mide lo que se ve: los px de más de una tabla (lo que su contenido mide de
ancho menos lo que mide su caja por dentro) y si una celda o un campo caen enteros dentro de la
caja. En el celular nada de esto cambia.

Las ventanas de escritorio abren con las barras de desplazamiento a la vista, como en Windows, y
con ratón. Los datos son los de la medición del 18 nov: Arboleda con 15 renglones por cotizar,
sus tres insumos requisitados (cemento MAT-CEM «Cemento gris», arena y revolvedora) y 12
artículos de la bolsa de la obra, uno con la descripción de 108 letras; y tres proveedores con
razón social larga, que cotizan 15, 7 y 5 de ellos."""

from dataclasses import dataclass
from decimal import Decimal as D
from itertools import pairwise

import pytest
from django.urls import reverse
from playwright.sync_api import expect

from almacen import unidades
from compras import bolsa, cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras.cotizaciones import Precio
from compras.models import EstadoDePedido, Proveedor, RenglonDeCotizacion
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from obras.tests.utiles import crear_administrador
from presupuesto.models import Insumo
from tests.navegador import (
    ALTO_DEL_PISO,
    CELULAR,
    LAPTOP,
    abrir,
    ancho_de_la_pagina,
    dentro_de,
    en_un_renglon,
    se_desborda,
    se_lee_entero,
)

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

DESMOLDANTE = (
    "Desmoldante para cimbra tipo DESMOLDANTE LIQUIDO listo para usarse solventado en cubeta de "
    "19 lts marca Pasa"
)
# La descripción más larga del catálogo real de Bosques Arboleda: 257 letras.
LA_MAS_LARGA = (
    "SUMINISTRO E INSTALACION DE BAJA TENSION INTERIOR DEPARTAMENTOS LOSAS Y MUROS Y MEGA CABLE "
    "QUE INCLUYE ( ACCESORIOSY CABLEADO PARA 752 DEPARTAMENTOS , ENTUIBADO EN LOSAS Y MUROS, "
    "CABLEADO DE ALIMENTADORES, Y TODO LO NECESARIO PARA SU CORRECTO FUNCIONAMIENTO"
)
RENGLONES = 15
# Las claves más anchas del catálogo real de Arboleda (284 insumos), para los tres insumos: con
# ellas la columna de la clave mide 153 px en lugar de los 99 de su encabezado.
CLAVES_ANCHAS = {
    "MAT-CEM": "228241  PF8X11/2",
    "MAT-ARE": "AGREGADOS-006",
    "EQ-REV": "238612  MEN1214B",
}
KILOGRAMO = "1 kilogramo = 0.02 bulto"

ACEROS = "Materiales y Aceros de Durango, S.A. de C.V."
CONSTRUCTOR = "Ferretería y Tlapalería El Constructor"
CONCRETOS = "Distribuidora de Concretos y Agregados del Arboleda, S. de R.L. de C.V."
NOMBRES_CORTOS = {
    ACEROS: "Aceros DM",
    CONSTRUCTOR: "El Constructor",
    CONCRETOS: "Concretos Arboleda",
}

# Los artículos de la bolsa: descripción, unidad y cantidad.
_DE_LA_BOLSA = [
    (DESMOLDANTE, "cubeta", "6"),
    ("Guantes de carnaza", "par", "24"),
    ("Casco de seguridad blanco con suspensión de matraca", "pieza", "10"),
    ("Clavo para concreto de 2 1/2 pulgadas", "kg", "15"),
    ("Alambre recocido calibre 18", "kg", "40"),
    ("Cinta métrica de 8 m", "pieza", "4"),
    ("Disco de corte para metal de 4 1/2 pulgadas", "pieza", "30"),
    ("Lentes de seguridad transparentes antiempañantes", "pieza", "12"),
    ("Cubeta de plástico de 19 litros", "pieza", "20"),
    ("Brocha de 4 pulgadas", "pieza", "10"),
    ("Hilo de nylon para albañil", "rollo", "6"),
    ("Pala cuadrada con mango de madera", "pieza", "5"),
]

BAJA = (LAPTOP, ALTO_DEL_PISO)  # el piso: 1280 × 600
# A 800 de alto la tabla larga va en su caja, con su barra vertical: 10 px menos de ancho.
EN_SU_CAJA = (LAPTOP, 800)
LAPTOP_ANCHA = (1366, 650)
MONITOR = (1920, 950)


# ───── Los datos ─────


@dataclass
class PorCotizar:
    """Arboleda con sus 15 renglones por cotizar."""

    g: object
    cemento: object
    arena: object
    revolvedora: object
    articulos: list

    @property
    def insumos(self) -> list:
        return [self.cemento, self.arena, self.revolvedora]

    @property
    def items(self) -> list:
        return [*self.insumos, *self.articulos]

    @property
    def desmoldante(self):
        return self.articulos[0]


@pytest.fixture
def por_cotizar() -> PorCotizar:
    g = arboleda()
    cemento, arena, revolvedora = (g.insumo(clave) for clave in ("MAT-CEM", "MAT-ARE", "EQ-REV"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    # Con cifras como las de la obra real: 1,368.75 bulto, 123.4566 m3 y 52.2945 hora.
    requisiciones.agregar_varios(
        requisicion,
        [g.muros(n) for n in (1, 2, 3)],
        [
            requisiciones.PorAgregar(cemento, D("456.25"), motivo="Para los tres edificios"),
            requisiciones.PorAgregar(arena, D("41.1522"), motivo="Para los tres edificios"),
            requisiciones.PorAgregar(revolvedora, D("17.4315"), motivo="Para los tres edificios"),
        ],
    )
    requisiciones.enviar(g.residente, requisicion)
    articulos = [
        bolsa.pedir(g.residente, g.obra, descripcion, unidad, D(cantidad))
        for descripcion, unidad, cantidad in _DE_LA_BOLSA
    ]
    return PorCotizar(g, cemento, arena, revolvedora, articulos)


@dataclass
class Cotizado:
    """Lo por cotizar con las tres cotizaciones de la medición."""

    por_cotizar: PorCotizar
    la_de_aceros: object  # la cotización de los 15
    proveedores: list

    def con_nombres_cortos(self) -> None:
        for proveedor in self.proveedores:
            Proveedor.objects.filter(pk=proveedor.pk).update(
                nombre=NOMBRES_CORTOS[proveedor.nombre]
            )


@pytest.fixture
def cotizado(por_cotizar) -> Cotizado:
    """«Materiales y Aceros de Durango» cotiza los 15, el cemento a $200.00 el bulto; «El
    Constructor», 7, y «Distribuidora de Concretos», 5, los dos con el cemento: el cemento queda
    con tres ofertas y sin proveedor elegido."""
    p = por_cotizar
    g = p.g
    aceros, constructor, concretos = (
        proveedores.dar_de_alta(g.compras, nombre) for nombre in (ACEROS, CONSTRUCTOR, CONCRETOS)
    )

    def precios(items, base: str, paso: str):
        return [Precio(item, D(base) + n * D(paso)) for n, item in enumerate(items)]

    la_de_aceros = cotizaciones.capturar(
        g.compras, g.obra, aceros, precios(p.items, "200.00", "37.15")
    )
    cotizaciones.capturar(g.compras, g.obra, constructor, precios(p.items[:7], "205.50", "41.30"))
    cotizaciones.capturar(
        g.compras, g.obra, concretos, precios([*p.insumos, *p.articulos[3:5]], "198.75", "29.40")
    )
    return Cotizado(p, la_de_aceros, [aceros, constructor, concretos])


@pytest.fixture
def claves_anchas_y_kilogramo(por_cotizar) -> PorCotizar:
    """Los tres insumos con las claves más anchas del catálogo real, y el cemento con la unidad
    de compra «kilogramo», cuya opción es la más larga del selector: lo que más ensancha la tabla
    de precios."""
    for insumo in por_cotizar.insumos:
        Insumo.objects.filter(pk=insumo.pk).update(clave=CLAVES_ANCHAS[insumo.clave])
        insumo.refresh_from_db()
    # La unidad de compra va por clave: se define con la nueva.
    unidades.definir(por_cotizar.g.compras, por_cotizar.cemento, "kilogramo", D("0.02"))
    return por_cotizar


# ───── Lo que se mide ─────


def _abrir(navegador, usuario, ruta, ventana=BAJA):
    """La ventana de escritorio de `ventana` (ancho, alto), con las barras de desplazamiento a la
    vista."""
    return abrir(navegador, usuario, ruta, *ventana, barras=True)


def de_mas(tabla) -> int:
    """Los px de más de lado: lo que el contenido de la caja mide de ancho menos su caja por
    dentro. 0: cabe."""
    return tabla.evaluate("caja => caja.scrollWidth - caja.clientWidth")


def lineas(localizador) -> int:
    """En cuántas líneas va el texto del elemento (los renglones distintos de sus trozos)."""
    return localizador.evaluate(
        """e => {
          const rango = document.createRange();
          rango.selectNodeContents(e);
          return new Set([...rango.getClientRects()]
            .filter(r => r.width > 0).map(r => Math.round(r.top))).size;
        }"""
    )


def _enteros(celdas, tabla) -> int:
    """Cuántas de las celdas caen enteras, de lado, dentro de la caja de la tabla."""
    return sum(dentro_de(celda, tabla) for celda in celdas.all())


def _precio_y_unidad_se_leen(renglon, tabla, clave) -> None:
    """En el renglón, el campo del precio y el selector de unidad caen enteros dentro de la caja
    de la tabla y dejan leer lo que llevan (al precio vacío se le escribe uno de cinco cifras), y
    la clave del insumo va en una línea."""
    precio = renglon.locator("input[name^=precio]")
    if not precio.input_value():
        precio.fill("19875.50")
    for que in ("input[name^=precio]", "select"):
        campo = renglon.locator(que)
        assert dentro_de(campo, tabla), (clave, que)
        assert se_lee_entero(campo), (clave, que)
    assert lineas(renglon.locator(".precios__clave .folio")) == 1, clave


def _la_pagina_no_se_desplaza_de_lado(pagina) -> bool:
    return ancho_de_la_pagina(pagina) <= pagina.evaluate("document.documentElement.clientWidth")


# ───── Cotizaciones: la lista «Por pedir» ─────


def _lista(pagina):
    return pagina.locator("[aria-labelledby=por-pedir] .tabla")


def _renglon(tabla, texto):
    return tabla.locator("tbody tr", has_text=texto)


@pytest.fixture(params=["sin cotizaciones", "nombres cortos", "razones sociales largas"])
def estado_de_la_lista(request, por_cotizar):
    """La lista en sus tres estados de datos: quien compra y la ruta."""
    if request.param != "sin cotizaciones":
        cotizado = request.getfixturevalue("cotizado")
        if request.param == "nombres cortos":
            cotizado.con_nombres_cortos()
    g = por_cotizar.g
    return request.param, g.compras, reverse("compras:cotizaciones", args=[g.obra.pk])


@pytest.mark.parametrize("ventana", [BAJA, EN_SU_CAJA], ids=["1280x600", "1280x800"])
def test_la_lista_por_pedir_cabe_de_lado_y_deja_ver_cada_renglon_entero(
    navegador, estado_de_la_lista, ventana
):
    estado, compras, ruta = estado_de_la_lista
    pagina = _abrir(navegador, compras, ruta, ventana)
    tabla = _lista(pagina)
    cantidades = tabla.locator("td.celda--monto")
    assert cantidades.count() == RENGLONES

    assert de_mas(tabla) == 0
    assert _enteros(cantidades, tabla) == RENGLONES
    if estado != "sin cotizaciones":
        assert _enteros(tabla.locator("td.por-pedir__ofertas"), tabla) == RENGLONES
        assert _enteros(tabla.locator("td.por-pedir__proveedor"), tabla) == RENGLONES
    # La clave, el folio y la cantidad siguen en una línea.
    assert {lineas(c) for c in cantidades.all()} == {1}
    assert {lineas(c) for c in tabla.locator("td.celda--folio").all()} == {1}
    assert _la_pagina_no_se_desplaza_de_lado(pagina)


def test_con_razones_sociales_largas_el_renglon_del_cemento_dice_entero_que_falta_elegir(
    navegador, cotizado
):
    g = cotizado.por_cotizar.g
    tabla = _lista(_abrir(navegador, g.compras, reverse("compras:cotizaciones", args=[g.obra.pk])))
    del_cemento = _renglon(tabla, "MAT-CEM")
    aviso = del_cemento.locator("td.por-pedir__proveedor").get_by_text(
        "Elegir proveedor en el comparativo"
    )

    assert dentro_de(aviso, tabla)
    # Control: las tres ofertas del cemento, cada una entera.
    ofertas = del_cemento.locator(".por-pedir__oferta")
    assert ofertas.count() == 3
    assert _enteros(ofertas, tabla) == 3
    # Partidas en varias líneas, cada oferta deja aire antes de la siguiente: pegadas, el
    # proveedor de una se leía como el final de la anterior.
    cajas = [oferta.bounding_box() for oferta in ofertas.all()]
    assert all(lineas(oferta) > 1 for oferta in ofertas.all())
    for antes, despues in pairwise(cajas):
        assert despues["y"] - (antes["y"] + antes["height"]) >= 5


def test_en_la_lista_la_descripcion_larga_se_parte_y_la_corta_y_la_clave_van_en_una_linea(
    navegador, por_cotizar
):
    g = por_cotizar.g
    pagina = _abrir(navegador, g.compras, reverse("compras:cotizaciones", args=[g.obra.pk]))
    tabla = _lista(pagina)
    del_cemento = _renglon(tabla, "MAT-CEM")

    assert lineas(_renglon(tabla, DESMOLDANTE).locator("td.celda--titulo a.folio")) > 1
    assert lineas(del_cemento.locator("td.celda--titulo a.folio")) == 1
    assert del_cemento.locator("td.celda--titulo a.folio").inner_text() == "Cemento gris"
    assert lineas(del_cemento.locator("td.celda--folio")) == 1

    # El renglón entero sigue abriendo el comparativo, también con un clic sobre la cantidad
    # (lo cubre la liga del renglón).
    cantidad = del_cemento.locator("td.celda--monto").bounding_box()
    pagina.mouse.click(
        cantidad["x"] + cantidad["width"] / 2, cantidad["y"] + cantidad["height"] / 2
    )
    pagina.wait_for_url(
        f"**{reverse('compras:comparativo_de_insumo', args=[por_cotizar.cemento.pk])}"
    )


def test_la_lista_cabe_con_la_descripcion_mas_larga_del_catalogo_en_un_insumo(navegador, cotizado):
    p = cotizado.por_cotizar
    Insumo.objects.filter(pk=p.revolvedora.pk).update(descripcion=LA_MAS_LARGA)
    tabla = _lista(
        _abrir(navegador, p.g.compras, reverse("compras:cotizaciones", args=[p.g.obra.pk]))
    )
    assert _renglon(tabla, LA_MAS_LARGA).count() == 1

    assert de_mas(tabla) == 0
    assert _enteros(tabla.locator("td.celda--monto"), tabla) == RENGLONES


# ───── El detalle de una cotización ─────


def _detalle(cotizado):
    return reverse("compras:cotizacion", args=[cotizado.la_de_aceros.pk])


def _precios_del_detalle(pagina):
    return pagina.locator("[aria-labelledby=precios] .tabla")


def test_en_el_detalle_el_precio_se_ve_entero_en_cada_renglon(navegador, cotizado):
    tabla = _precios_del_detalle(
        _abrir(navegador, cotizado.por_cotizar.g.compras, _detalle(cotizado))
    )
    precios = tabla.locator("td[data-etiqueta=Precio] .cantidad")
    assert precios.count() == RENGLONES

    assert de_mas(tabla) == 0
    assert _enteros(precios, tabla) == RENGLONES
    assert _renglon(tabla, "Cemento gris").locator(".cantidad").inner_text() == "$200.00 / bulto"


def test_en_el_detalle_el_nombre_largo_se_parte_y_su_precio_va_en_una_linea(navegador, cotizado):
    tabla = _precios_del_detalle(
        _abrir(navegador, cotizado.por_cotizar.g.compras, _detalle(cotizado))
    )
    del_desmoldante = _renglon(tabla, DESMOLDANTE)

    assert lineas(del_desmoldante.locator("a.folio")) > 1
    assert lineas(del_desmoldante.locator(".cantidad")) == 1


@pytest.mark.parametrize(
    "ventana", [LAPTOP_ANCHA, EN_SU_CAJA, MONITOR], ids=["1366x650", "1280x800", "1920x950"]
)
def test_el_detalle_cabe_de_lado_en_las_demas_ventanas(navegador, cotizado, ventana):
    """A 1920 × 950 nace verde: el control de que el arreglo no descompone la ventana grande."""
    tabla = _precios_del_detalle(
        _abrir(navegador, cotizado.por_cotizar.g.compras, _detalle(cotizado), ventana)
    )

    assert de_mas(tabla) == 0
    assert _enteros(tabla.locator("td[data-etiqueta=Precio] .cantidad"), tabla) == RENGLONES


# ───── «Corregir» ─────


def _corregir(navegador, cotizado, ventana=BAJA):
    """El detalle con «Corregir» abierto: la página y la tabla de precios."""
    pagina = _abrir(navegador, cotizado.por_cotizar.g.compras, _detalle(cotizado), ventana)
    pagina.get_by_text("Corregir", exact=True).click()
    return pagina, pagina.locator("[data-correccion] [aria-labelledby=precios-por-item] .tabla")


@pytest.mark.parametrize(
    "ventana",
    [BAJA, LAPTOP_ANCHA, (1440, 800), (1536, 730), MONITOR],
    ids=["1280x600", "1366x650", "1440x800", "1536x730", "1920x950"],
)
def test_al_corregir_se_ven_enteros_lo_por_pedir_el_precio_y_su_unidad(
    navegador, cotizado, ventana
):
    """A 1366 × 650, quitar solo el tope de 32rem no basta: la tabla de precios en línea no cabe
    junto al lado de la hoja. Lo vigila que el renglón se apile donde su caja no da. Apilado, el
    campo del precio y el selector van a todo el ancho: dentro de la caja pero aplastados a unos
    px, no dejan leer el precio ni la unidad."""
    p = cotizado.por_cotizar
    pagina, tabla = _corregir(navegador, cotizado, ventana)
    assert tabla.locator("tbody tr").count() == RENGLONES

    assert de_mas(tabla) == 0
    for insumo in p.insumos:
        renglon = tabla.locator(f"[data-renglon='i{insumo.pk}']")
        assert dentro_de(renglon.locator("td[data-etiqueta='Por pedir']"), tabla), insumo.clave
        _precio_y_unidad_se_leen(renglon, tabla, insumo.clave)
        assert renglon.get_by_label("Precio sin IVA $").is_visible()
    assert _la_pagina_no_se_desplaza_de_lado(pagina)


@pytest.mark.parametrize(
    "ventana",
    [BAJA, (1440, 800), (1536, 730), MONITOR],
    ids=["1280x600", "1440x800", "1536x730", "1920x950"],
)
def test_al_corregir_caben_las_claves_mas_anchas_y_la_unidad_de_nombre_largo(
    navegador, cotizado, claves_anchas_y_kilogramo, ventana
):
    """Junto al lado de la hoja, la caja de «Corregir» mide 631 px a 1280, 781 a 1440, 877 a 1536
    y 1261 a 1920. Con las claves más anchas del catálogo real y «kilogramo», la tabla pide 836
    px con la unidad bajo el precio y 995 en línea: a 1440 no cabe como tabla y se apila; a 1536
    ya es tabla, y a 1920, en línea."""
    pagina, tabla = _corregir(navegador, cotizado, ventana)
    selector = tabla.locator(f"[data-renglon='i{claves_anchas_y_kilogramo.cemento.pk}'] select")
    assert selector.locator("option", has_text=KILOGRAMO).count() == 1

    assert de_mas(tabla) == 0
    for insumo in claves_anchas_y_kilogramo.insumos:
        renglon = tabla.locator(f"[data-renglon='i{insumo.pk}']")
        _precio_y_unidad_se_leen(renglon, tabla, insumo.clave)
    assert _la_pagina_no_se_desplaza_de_lado(pagina)


def test_con_corregir_abierto_en_el_piso_el_precio_se_corrige_y_se_guarda(navegador, cotizado):
    """Nace verde: vigila que el renglón apilado siga mandando su precio en su campo."""
    p = cotizado.por_cotizar
    pagina, tabla = _corregir(navegador, cotizado)
    precio = tabla.locator(f"[data-renglon='i{p.cemento.pk}'] input[name^=precio]")
    assert D(precio.input_value()) == D("200.00")

    precio.fill("210.50")
    pagina.get_by_role("button", name="Guardar corrección").click()

    pagina.wait_for_url(f"**{_detalle(cotizado)}")
    del_cemento = _renglon(_precios_del_detalle(pagina), "Cemento gris")
    assert del_cemento.locator(".cantidad").inner_text() == "$210.50 / bulto"


def test_con_corregir_cerrado_el_seguimiento_va_a_la_derecha_de_los_precios(navegador, cotizado):
    """Nace verde: vigila que «Corregir» tome el ancho de su columna y no el de la hoja."""
    pagina = _abrir(navegador, cotizado.por_cotizar.g.compras, _detalle(cotizado))
    precios = _precios_del_detalle(pagina).bounding_box()
    seguimiento = pagina.get_by_role("heading", name="Seguimiento").bounding_box()

    assert seguimiento["x"] >= precios["x"] + precios["width"]
    assert seguimiento["y"] < precios["y"] + precios["height"]


def test_cancelar_un_pedido_sigue_en_32rem_y_corregir_toma_el_ancho_de_la_columna(
    navegador, cotizado
):
    """«Cancelar pedido» es una acción con motivo: se queda en 32rem (512 px). El control, en la
    misma ventana: «Corregir», que lleva su tabla de precios, toma el ancho de la columna de la
    hoja (y no solo más de 512 px)."""
    g = cotizado.por_cotizar.g
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    aceros = cotizado.proveedores[0]
    pedido = pedidos.crear(
        g.compras,
        g.obra,
        aceros,
        robledo,
        pedidos.propuesta(g.obra, aceros),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )
    # Rebasa el umbral de la obra: dirección lo autoriza y queda emitido, como pide el caso.
    pedidos.autorizar(g.direccion, pedido)
    pedido.refresh_from_db()
    assert pedido.estado == EstadoDePedido.EMITIDO
    pagina = _abrir(navegador, g.compras, reverse("compras:pedido", args=[pedido.pk]), EN_SU_CAJA)
    pagina.get_by_text("Cancelar pedido", exact=True).first.click()
    cancelar = pagina.locator("[data-cancelar-pedido] details.accion[open]")

    assert cancelar.bounding_box()["width"] == pytest.approx(512, abs=0.5)

    pagina, _ = _corregir(navegador, cotizado, EN_SU_CAJA)
    corregir = pagina.locator("details.accion[open]").bounding_box()["width"]
    columna = pagina.locator(".hoja__principal").bounding_box()["width"]
    assert corregir > 512
    assert corregir == pytest.approx(columna, abs=0.5)


# ───── Capturar cotización, el comparativo y la solicitud ─────


def _capturar(navegador, por_cotizar, ventana=BAJA):
    g = por_cotizar.g
    pagina = _abrir(
        navegador, g.compras, reverse("compras:nueva_cotizacion", args=[g.obra.pk]), ventana
    )
    return pagina, pagina.locator("[aria-labelledby=precios-por-item] .tabla")


def _precio_y_unidad_enteros(tabla, por_cotizar) -> None:
    for insumo in por_cotizar.insumos:
        renglon = tabla.locator(f"[data-renglon='i{insumo.pk}']")
        for que in ("input[name^=precio]", "select"):
            assert dentro_de(renglon.locator(que), tabla), (insumo.clave, que)


def test_capturar_cotizacion_cabe_de_lado_con_sus_15_renglones(navegador, por_cotizar):
    """Nace verde: vigila que el acomodo por la caja no la descomponga."""
    pagina, tabla = _capturar(navegador, por_cotizar)
    assert tabla.locator("tbody tr").count() == RENGLONES

    assert de_mas(tabla) == 0
    _precio_y_unidad_enteros(tabla, por_cotizar)
    assert _la_pagina_no_se_desplaza_de_lado(pagina)


@pytest.mark.parametrize(
    ("ventana", "dedo"),
    [((700, 900), False), ((768, 1024), True), ((1024, 768), True)],
    ids=["700x900", "768x1024-dedo", "1024x768-dedo"],
)
def test_por_debajo_de_64rem_y_con_el_dedo_capturar_cotizacion_deja_leer_cada_precio(
    navegador, por_cotizar, ventana, dedo
):
    """Entre 40 y 64rem de ventana y en la tablet, la caja de la tabla de precios no da para la
    tabla: cada renglón se apila, como en el celular, con el campo del precio y el selector a
    todo el ancho. Con el dedo los campos conservan lo que se toca (44 px, #616)."""
    g = por_cotizar.g
    ruta = reverse("compras:nueva_cotizacion", args=[g.obra.pk])
    pagina = abrir(navegador, g.compras, ruta, *ventana, barras=not dedo, dedo=dedo)
    tabla = pagina.locator("[aria-labelledby=precios-por-item] .tabla")
    assert tabla.locator("tbody tr").count() == RENGLONES

    assert de_mas(tabla) == 0
    for insumo in por_cotizar.insumos:
        renglon = tabla.locator(f"[data-renglon='i{insumo.pk}']")
        _precio_y_unidad_se_leen(renglon, tabla, insumo.clave)
        if dedo:
            assert renglon.locator("input[name^=precio]").bounding_box()["height"] == 44
    assert _la_pagina_no_se_desplaza_de_lado(pagina)


@pytest.mark.parametrize("ventana", [BAJA, EN_SU_CAJA], ids=["1280x600", "1280x800"])
def test_capturar_cotizacion_cabe_con_una_unidad_de_compra_de_nombre_largo(
    navegador, por_cotizar, ventana
):
    """El caso del ticket, con sus claves: la opción «1 kilogramo = 0.02 bulto», la más larga del
    selector, lo ensancha. Con estas claves nace verde: la medición del 18 nov dio que en línea a
    la tabla le sobraban 10 px a 1280 (937 de 947), y con estos datos, con la unidad, en línea
    mide 942. Lo que la estira de verdad lo vigila la prueba de las claves anchas, abajo."""
    unidades.definir(por_cotizar.g.compras, por_cotizar.cemento, "kilogramo", D("0.02"))
    _, tabla = _capturar(navegador, por_cotizar, ventana)
    selector = tabla.locator(f"[data-renglon='i{por_cotizar.cemento.pk}'] select")
    assert selector.locator("option", has_text=KILOGRAMO).count() == 1

    assert de_mas(tabla) == 0
    _precio_y_unidad_enteros(tabla, por_cotizar)


@pytest.mark.parametrize(
    "ventana",
    [BAJA, EN_SU_CAJA, (1300, 600), LAPTOP_ANCHA],
    ids=["1280x600", "1280x800", "1300x600", "1366x650"],
)
def test_capturar_cotizacion_cabe_con_las_claves_mas_anchas_y_la_unidad_de_nombre_largo(
    navegador, claves_anchas_y_kilogramo, ventana
):
    """Con las claves más anchas del catálogo real y «kilogramo», la tabla mide al menos 995 px
    con los cuatro controles en línea y 836 con la unidad bajo el precio. La clave sigue en una
    línea (historia 5): partirla para que la tabla quepa no vale. Cada ventana toma el acomodo que
    le cabe: a 1280 (caja de 947 o 957 px) y a 1300 (977), la unidad bajo el precio; a 1366
    (1043), en línea."""
    p = claves_anchas_y_kilogramo
    _, tabla = _capturar(navegador, p, ventana)
    selector = tabla.locator(f"[data-renglon='i{p.cemento.pk}'] select")
    assert selector.locator("option", has_text=KILOGRAMO).count() == 1

    assert de_mas(tabla) == 0
    for insumo in p.insumos:
        renglon = tabla.locator(f"[data-renglon='i{insumo.pk}']")
        assert renglon.locator(".precios__clave").inner_text() == " ".join(insumo.clave.split())
        _precio_y_unidad_se_leen(renglon, tabla, insumo.clave)


@pytest.mark.parametrize(
    ("pantalla", "ventana", "acomodo"),
    [
        ("capturar", BAJA, "bajo el precio"),
        ("capturar", LAPTOP_ANCHA, "en línea"),
        ("corregir", BAJA, "apilada"),
        ("corregir", (1536, 730), "bajo el precio"),
        ("corregir", MONITOR, "en línea"),
    ],
    ids=[
        "capturar-1280x600",
        "capturar-1366x650",
        "corregir-1280x600",
        "corregir-1536x730",
        "corregir-1920x950",
    ],
)
def test_la_tabla_de_precios_es_tabla_donde_su_caja_da_y_se_apila_donde_no(
    navegador, cotizado, pantalla, ventana, acomodo
):
    """Nace verde: vigila los cortes por la caja de `DESIGN.md` («Tabla de captura»). Apilada,
    cada dato del renglón va debajo del anterior; como tabla, en un renglón, con la unidad bajo
    el precio o junto a él. Una tabla que se apilara siempre, o que pusiera la unidad junto al
    precio en una caja que no da, se pone roja aquí aunque siga cabiendo."""
    if pantalla == "capturar":
        _, tabla = _capturar(navegador, cotizado.por_cotizar, ventana)
    else:
        _, tabla = _corregir(navegador, cotizado, ventana)
    renglon = tabla.locator(f"[data-renglon='i{cotizado.por_cotizar.cemento.pk}']")
    precio_y_unidad = renglon.locator("input[name^=precio], select")
    assert precio_y_unidad.count() == 2

    es_tabla = en_un_renglon(renglon.locator("td"))
    assert es_tabla is (acomodo != "apilada")
    if es_tabla:
        assert en_un_renglon(precio_y_unidad) is (acomodo == "en línea")


def _comparativo(navegador, cotizado, ventana=BAJA):
    p = cotizado.por_cotizar
    pagina = _abrir(
        navegador,
        p.g.compras,
        reverse("compras:comparativo_de_insumo", args=[p.cemento.pk]),
        ventana,
    )
    return pagina.locator("[aria-labelledby=cotizaciones] .tabla")


def test_en_el_comparativo_el_boton_de_elegir_se_ve_entero(navegador, cotizado):
    tabla = _comparativo(navegador, cotizado)
    assert tabla.locator("tbody tr").count() == 3

    assert de_mas(tabla) == 0
    elegir = tabla.get_by_role("button", name=f"Elegir a {CONCRETOS}")
    assert dentro_de(elegir, tabla)
    assert _enteros(tabla.get_by_role("button"), tabla) == 3


def test_el_comparativo_cabe_con_un_precio_de_cinco_cifras(navegador, cotizado):
    """Con los datos del caso la tabla cabía con 0 px de holgura: un precio de cuatro cifras ya
    cortaba los tres botones (21 px de más) y uno de cinco, el de una tonelada de acero, 43. Lo
    por pedir del cemento a ese precio son $9,068,196.88."""
    p = cotizado.por_cotizar
    RenglonDeCotizacion.objects.filter(
        cotizacion__proveedor__nombre=CONCRETOS, insumo=p.cemento
    ).update(precio=D("19875.50"))
    tabla = _comparativo(navegador, cotizado)
    assert tabla.get_by_text("$19,875.50 / bulto").count() == 1

    assert de_mas(tabla) == 0
    assert dentro_de(tabla.get_by_role("button", name=f"Elegir a {CONCRETOS}"), tabla)
    assert _enteros(tabla.get_by_role("button"), tabla) == 3


def test_el_comparativo_cabe_a_1366_por_650(navegador, cotizado):
    """El control del comparativo, en la laptop ancha."""
    tabla = _comparativo(navegador, cotizado, LAPTOP_ANCHA)

    assert de_mas(tabla) == 0
    assert _enteros(tabla.get_by_role("button"), tabla) == 3


def test_la_solicitud_de_cotizacion_cabe_y_deja_ver_cada_cantidad_con_su_unidad(
    navegador, claves_anchas_y_kilogramo
):
    """Cada insumo lleva en la celda de la cantidad el selector de unidad y «Otra unidad…» (#663),
    con «1 kilogramo = 0.02 bulto», la opción más larga, en el del cemento; cada artículo de la
    bolsa, su unidad junto a la cantidad. Todo cae entero en la caja y se deja leer."""
    g = claves_anchas_y_kilogramo.g
    pagina = _abrir(
        navegador, g.compras, reverse("compras:solicitud_de_cotizacion", args=[g.obra.pk])
    )
    tabla = pagina.locator("[aria-labelledby=que-cotizar] .tabla")
    cantidades = tabla.locator("td.captura__cantidad .en-linea")
    assert cantidades.count() == RENGLONES
    del_cemento = tabla.locator(f"[data-renglon=i{claves_anchas_y_kilogramo.cemento.pk}]")
    del_cemento.locator("select").select_option(label=KILOGRAMO)
    # Se mide ya convertida: 456.25 bulto ÷ 0.02 = 22,812.5 kilogramo.
    expect(del_cemento.locator("input[name^=cantidad]")).to_have_value("22812.5")

    assert de_mas(tabla) == 0
    assert _enteros(cantidades, tabla) == RENGLONES
    for insumo in claves_anchas_y_kilogramo.insumos:
        renglon = tabla.locator(f"[data-renglon=i{insumo.pk}]")
        for que in ("input[name^=cantidad]", "select", "[data-otra-unidad]"):
            assert dentro_de(renglon.locator(que), tabla), (insumo.clave, que)
        for que in ("input[name^=cantidad]", "select"):
            assert se_lee_entero(renglon.locator(que)), (insumo.clave, que)
    assert _la_pagina_no_se_desplaza_de_lado(pagina)


# ───── En el celular nada cambia ─────


def _filas_del_renglon(renglon) -> int:
    """En cuántas filas caen las celdas visibles del renglón (las que empiezan a menos de 12 px
    una de otra van en la misma)."""
    altos = sorted(
        caja["y"]
        for caja in (celda.bounding_box() for celda in renglon.locator("td").all())
        if caja is not None and caja["height"] > 0
    )
    return 1 + sum(1 for antes, despues in pairwise(altos) if despues - antes >= 12)


def test_en_el_celular_la_lista_sigue_de_dos_lineas_con_la_descripcion_recortada(
    navegador, cotizado
):
    """En el celular nace verde: vigila que partir la descripción no alcance a la lista de dos
    líneas (sin el corte de 40rem). El control positivo, a 1280: ahí la misma se parte; y desde
    40rem, donde la lista ya es tabla: a 700 px también (con el corte en 48 o en 64rem, no)."""
    g = cotizado.por_cotizar.g
    ruta = reverse("compras:cotizaciones", args=[g.obra.pk])
    pagina = abrir(navegador, g.compras, ruta, CELULAR)
    del_desmoldante = _renglon(_lista(pagina), DESMOLDANTE)

    assert _filas_del_renglon(del_desmoldante) == 2
    assert lineas(del_desmoldante.locator("a.folio")) == 1
    assert se_desborda(del_desmoldante.locator("td.celda--titulo"))
    assert ancho_de_la_pagina(pagina) == CELULAR

    for ventana in (BAJA, (700, 900)):
        pagina = _abrir(navegador, g.compras, ruta, ventana)
        assert lineas(_renglon(_lista(pagina), DESMOLDANTE).locator("a.folio")) > 1, ventana


def test_en_el_celular_el_detalle_parte_el_nombre_largo(navegador, cotizado):
    """Nace verde: lo dejó #616; vigila que la regla, ahora de todo ancho, siga en el celular."""
    pagina = abrir(navegador, cotizado.por_cotizar.g.compras, _detalle(cotizado), CELULAR)

    del_desmoldante = _renglon(_precios_del_detalle(pagina), DESMOLDANTE)
    assert lineas(del_desmoldante.locator("a.folio")) > 1
    assert ancho_de_la_pagina(pagina) == CELULAR


def test_en_el_celular_capturar_cotizacion_apila_cada_renglon_con_el_precio_a_todo_el_ancho(
    navegador, por_cotizar
):
    """Vigila que el acomodo por la caja no le cambie al celular la captura apilada. La clave, que
    desde #616 iba una letra por renglón en una celda de 4 px (el 1 % de su columna), va en una
    línea, como en el escritorio."""
    g = por_cotizar.g
    pagina = abrir(
        navegador, g.compras, reverse("compras:nueva_cotizacion", args=[g.obra.pk]), CELULAR
    )
    tabla = pagina.locator("[aria-labelledby=precios-por-item] .tabla")
    assert tabla.locator("tbody tr").count() == RENGLONES

    for renglon in tabla.locator("tbody tr").all():
        que = renglon.locator("td.precios__que").bounding_box()
        campo = renglon.locator("td.precios__campo").bounding_box()
        precio = renglon.locator("input[name^=precio]").bounding_box()
        # El campo, debajo de la descripción y del mismo ancho; el precio llega a su orilla.
        assert campo["y"] >= que["y"] + que["height"]
        assert campo["width"] == pytest.approx(que["width"], abs=0.5)
        assert precio["x"] + precio["width"] == pytest.approx(campo["x"] + campo["width"], abs=0.5)
        assert lineas(renglon.locator(".precios__clave .folio")) == 1
    assert ancho_de_la_pagina(pagina) == CELULAR
