"""Bolsa de la obra: su total, lo comprometido y lo que el residente pide contra ella.

Herramienta menor del sintético (`(%)mo`, cuentas de `presupuesto/tests/opus_sintetico.py`):
el muro lleva 2.40 por m2 y el firme 0.24 (0.1 m2 de muro por m2), así que cada edificio
aporta 40 × 2.40 + 120.004 × 0.24 = 124.80096 y el presupuesto 374.40288. El total de la bolsa
es esa suma redondeada al centavo una sola vez, con la mitad hacia arriba: $374.40.
"""

from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.urls import reverse

from compras import bolsa, empresas, proveedores
from compras.models import EstadoDeRenglon
from compras.pedidos import PedidoRechazado, Renglon
from compras.pedidos import crear as crear_pedido
from compras.tests.utiles import arboleda, con_dos_presupuestos
from cuentas.acciones import Accion
from cuentas.tests.montos import MENOS, muestra_monto
from obras import avisos
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_obra,
    crear_usuario,
    enlaces_de_la_bandeja,
    le_cambian_el_rol,
)
from presupuesto.tests.utiles import de_otro_archivo, modificado_en_opus, publicar_sintetico
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


def test_el_total_es_el_importe_en_porcentaje_explotado_de_los_presupuestos_vigentes():
    obra = crear_obra("Cumbres")
    publicar_sintetico(obra)
    publicar_sintetico(obra, de_otro_archivo())

    # 2 × 374.40288 = 748.80576 se redondea una sola vez, hacia arriba; redondear cada
    # presupuesto daría 748.80.
    assert bolsa.de(obra).total == D("748.81")


def test_el_total_cambia_al_publicar_una_version():
    obra = crear_obra()
    publicar_sintetico(obra)

    publicar_sintetico(obra, modificado_en_opus())

    # Edificio 3 pierde 40 m2 de muro (-96) y Edificio 1 gana 10 m2 (+24).
    assert bolsa.de(obra).total == D("302.40")  # de 302.40288


def test_una_obra_sin_presupuestos_tiene_la_bolsa_en_cero():
    assert bolsa.de(crear_obra()).total == D(0)


@pytest.mark.parametrize(
    ("importes", "total"),
    [
        # Medio centavo justo: sube. Con la mitad al par, o hacia abajo, daría 0.12.
        (("0.125",), "0.13"),
        (("374.405",), "374.41"),
        # El medio centavo sale de la suma: redondeando cada insumo daría 0.06 + 0.06.
        (("0.062", "0.063"), "0.13"),
        (("0.124",), "0.12"),  # control: menos de medio centavo no sube
    ],
)
def test_el_medio_centavo_del_total_sube(importes, total):
    en_porcentaje = SimpleNamespace(es_porcentaje=True)
    explotados = [SimpleNamespace(insumo=en_porcentaje, importe=D(i)) for i in importes]
    herramientas = [bolsa.Herramienta(None, e.insumo, e.importe) for e in explotados]

    assert bolsa.total_de(explotados) == D(total)
    assert bolsa.Bolsa(None, herramientas).total == D(total)


# Los importes del desglose, cada uno al centavo como se pinta, contra el total, al centavo una
# sola vez (#168). Se juzga por importe, no por presupuesto: los presupuestos son claves, basta
# con que se distingan.
@pytest.mark.parametrize(
    ("importes", "con_nota"),
    [
        # 374.40 + 374.40 = 748.80 contra 748.81 (de 748.80576).
        ((("Arboleda", "374.40288"), ("Urbanización", "374.40288")), True),
        # El dato del ticket: dos de 374.405. La mitad sube, así que cada importe es 374.41 (no
        # 374.40) y suman 748.82, un centavo de más que el total, que es 748.81 justo.
        ((("Arboleda", "374.405"), ("Urbanización", "374.405")), True),
        # Control: 100.00 + 200.00 contra 300.00.
        ((("Arboleda", "100.00"), ("Urbanización", "200.00")), False),
        # Control: con un solo importe, es el total.
        ((("Arboleda", "374.40288"),), False),
        # Un presupuesto con dos insumos: 624.00 + 249.60 = 873.60 contra 873.61, aunque su
        # subtotal sea el total.
        ((("Urbanización", "624.0048"), ("Urbanización", "249.60192")), True),
        # Se juzga por importe, no por presupuesto: 624.00 + 249.60 + 374.40 = 1,248.00 no cuadra
        # con 1,248.01, aunque 873.61 + 374.40 sí.
        (
            (
                ("Urbanización", "624.0048"),
                ("Urbanización", "249.60192"),
                ("Arboleda", "374.40288"),
            ),
            True,
        ),
        # Al revés: 0.01 + 0.01 + 0.00 = 0.02 cuadra con el total (de 0.016), aunque por
        # presupuesto (0.01 + 0.00) no.
        (
            (
                ("Arboleda", "0.006"),
                ("Arboleda", "0.006"),
                ("Urbanización", "0.004"),
            ),
            False,
        ),
    ],
)
def test_la_nota_del_redondeo_sale_si_los_importes_no_suman_el_total(importes, con_nota):
    en_porcentaje = SimpleNamespace(es_porcentaje=True)
    herramientas = [bolsa.Herramienta(p, en_porcentaje, D(i)) for p, i in importes]

    assert bolsa.Bolsa(None, herramientas).redondeo == (bolsa.REDONDEO if con_nota else None)


@pytest.fixture
def g():
    return arboleda()


def test_el_residente_pide_articulos_en_texto_libre_con_unidad_y_cantidad(g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco blanco", "pieza", D("3"), nota="Para Edif. 2")

    assert (guantes.folio, guantes.descripcion, guantes.unidad, guantes.cantidad) == (
        "B-1",
        "Guantes de carnaza",
        "par",
        D("12"),
    )
    assert (casco.folio, casco.nota, casco.pedido_por) == ("B-2", "Para Edif. 2", g.residente)
    assert guantes.estado == casco.estado == EstadoDeRenglon.POR_PEDIR
    assert list(bolsa.por_pedir(g.obra)) == [guantes, casco]


@pytest.mark.parametrize(
    ("descripcion", "unidad", "cantidad"),
    [("", "par", D("1")), ("Guantes", "", D("1")), ("Guantes", "par", D("0"))],
)
def test_un_articulo_necesita_descripcion_unidad_y_cantidad(g, descripcion, unidad, cantidad):
    with pytest.raises(bolsa.BolsaRechazada):
        bolsa.pedir(g.residente, g.obra, descripcion, unidad, cantidad)


def test_compras_ve_total_comprometido_y_disponible(g, pedidos):
    pedidos[g.obra.pk] = D("100.40288")

    actual = bolsa.de(g.obra)

    # 374.40 - 100.40288 = 273.99712, al centavo.
    assert (actual.total, actual.comprometido, actual.disponible) == (
        D("374.40"),
        D("100.40288"),
        D("274.00"),
    )
    assert actual.comprometido_por_fuente == {"pedidos": D("100.40288")}
    assert not actual.rebasada


def test_sin_pedidos_nada_esta_comprometido(g):
    assert bolsa.de(g.obra).comprometido == D(0)


def _textos(usuario):
    return [r.aviso.texto for r in avisos.bandeja(usuario)]


def test_rebasar_la_bolsa_avisa_a_compras_y_direccion_sin_montos(g, pedidos):
    otro_de_compras = crear_usuario("compras2")
    asignar(otro_de_compras, "compras", g.obra)
    pedidos[g.obra.pk] = D("500")

    assert bolsa.avisar_si_rebasa(g.compras, g.obra, por="el pedido P-7")

    assert bolsa.de(g.obra).rebasada
    [texto] = _textos(g.direccion)
    assert "P-7" in texto
    assert "bolsa de la obra" in texto
    # Ni lo comprometido, ni el exceso (ni el disponible negativo), ni el total de la bolsa.
    for monto in (D("500.00"), D("125.60"), D("374.40")):
        assert not muestra_monto(texto, monto)
    assert _textos(otro_de_compras) == [texto]
    assert _textos(g.compras) == []  # lo hizo compras: no se avisa a sí mismo
    assert _textos(g.residente) == []
    # Los roles de serie abren la bolsa: les llega con su liga.
    for usuario in (g.direccion, otro_de_compras):
        assert enlaces_de_la_bandeja(usuario) == [reverse("compras:bolsa", args=[g.obra.pk])]


def test_la_bolsa_rebasada_liga_a_la_bolsa_solo_a_quien_la_abre(client, g, pedidos):
    admin = crear_administrador("admin-de-roles")
    sin_bolsa = con_rol(admin, crear_usuario("autoriza"), g.obra, "pedidos.autorizar")
    con_bolsa = con_rol(
        admin, crear_usuario("autoriza-y-ve"), g.obra, "pedidos.autorizar", "bolsa.ver"
    )
    # La abre por ver las requisiciones de la obra, no por ver la bolsa.
    por_requisiciones = con_rol(
        admin,
        crear_usuario("autoriza-y-requisiciones"),
        g.obra,
        "pedidos.autorizar",
        "requisiciones.ver",
    )
    pedidos[g.obra.pk] = D("500")

    assert bolsa.avisar_si_rebasa(g.compras, g.obra, por="el pedido P-7")

    texto = "La bolsa de la obra quedó rebasada con el pedido P-7."
    assert _textos(sin_bolsa) == [texto]
    assert enlaces_de_la_bandeja(sin_bolsa) == [""]
    liga = reverse("compras:bolsa", args=[g.obra.pk])
    assert enlaces_de_la_bandeja(con_bolsa) == [liga]
    assert enlaces_de_la_bandeja(por_requisiciones) == [liga]
    assert _textos(g.compras) == []
    for abre in (con_bolsa, por_requisiciones):
        client.force_login(abre)
        assert client.get(liga).status_code == 200
    client.force_login(sin_bolsa)
    assert client.get(liga).status_code == 403


@pytest.mark.parametrize("comprometido", ["374.40288", "374.403"])
def test_sin_rebasarla_no_avisa(g, pedidos, comprometido):
    # 374.403 queda menos de medio centavo bajo el total al centavo ($374.40): no la rebasa.
    pedidos[g.obra.pk] = D(comprometido)

    assert not bolsa.avisar_si_rebasa(g.compras, g.obra, por="el pedido P-7")
    assert str(bolsa.de(g.obra).disponible) == "0.00"  # al centavo y sin «-0.00»

    assert _textos(g.direccion) == []


def _cemex_y_robledo(g):
    """El proveedor y la empresa de los pedidos de estas pruebas."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo", clave="CA", rfc="CAA010101AB1"
    )
    return cemex, robledo


def _pedir_a_la_bolsa(g, precio: str):
    """Compras pide al proveedor 1 pieza de un artículo de la bolsa de la obra a `precio`."""
    llaves = bolsa.pedir(g.residente, g.obra, "Juego de llaves", "pieza", D("1"))
    cemex, robledo = _cemex_y_robledo(g)
    return crear_pedido(g.compras, g.obra, cemex, robledo, [Renglon(llaves, D("1"), D(precio))])


def _lo_que_lee(client, quien, g) -> tuple[str, str, list[str]]:
    """Lo que `quien` lee en la pantalla de la bolsa: el disponible de arriba, el de al lado del
    total y las etiquetas «Rebasada»."""
    client.force_login(quien)
    html = client.get(reverse("compras:bolsa", args=[g.obra.pk])).text
    assert "$-" not in html
    return (
        texto(elemento(html, "[data-disponible]")),
        texto(elemento(html, "[data-disponible-al-lado]")),
        [texto(e) for e in elementos(html, "[data-rebasada]")],
    )


def test_un_pedido_por_todo_el_total_al_centavo_no_rebasa_la_bolsa(client, g):
    # Este caso no distingue el redondeo: con el total sin redondear le quedarían 0.00288, que
    # también se leen «$0.00». Es el control de los de Cumbres, que sí lo distinguen.
    _pedir_a_la_bolsa(g, "374.40")  # el total de Arboleda, al centavo (de 374.40288)

    for quien in (g.compras, g.direccion):
        assert _lo_que_lee(client, quien, g) == ("Disponible $0.00", "$0.00", [])
    assert _textos(g.direccion) == []


@pytest.fixture
def cumbres():
    """Cumbres, con dos presupuestos sintéticos (`utiles.con_dos_presupuestos`): su bolsa es
    748.80576, que da $748.81. Otro de compras también recibe el aviso de rebase."""
    g = con_dos_presupuestos()
    otro_de_compras = crear_usuario("compras2")
    asignar(otro_de_compras, "compras", g.obra)
    return g, otro_de_compras


def test_un_pedido_por_el_total_que_redondea_hacia_arriba_no_rebasa_ni_avisa(client, cumbres):
    g, otro_de_compras = cumbres
    assert bolsa.de(g.obra).total == D("748.81")

    _pedir_a_la_bolsa(g, "748.81")  # sin redondear, el disponible sería -0.00424

    assert _lo_que_lee(client, g.compras, g) == ("Disponible $0.00", "$0.00", [])
    assert _textos(g.direccion) == []
    assert _textos(otro_de_compras) == []


def test_un_pedido_un_centavo_sobre_el_total_la_rebasa_y_avisa_sin_montos(client, cumbres):
    g, otro_de_compras = cumbres

    pedido = _pedir_a_la_bolsa(g, "748.82")

    assert _lo_que_lee(client, g.compras, g) == (
        f"Disponible {MENOS}$0.01",
        f"{MENOS}$0.01 (rebasada)",
        ["Rebasada"],
    )
    [texto_del_aviso] = _textos(g.direccion)
    assert texto_del_aviso == f"La bolsa de la obra quedó rebasada con el {pedido}."
    assert _textos(otro_de_compras) == [texto_del_aviso]
    assert _textos(g.compras) == []  # lo emitió compras: no se avisa a sí mismo
    for monto in (D("748.82"), D("0.01"), D("748.81")):
        assert not muestra_monto(texto_del_aviso, monto)


def test_quien_pidio_cancela_con_motivo_mientras_no_este_pedido(g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))

    with pytest.raises(bolsa.BolsaRechazada):
        bolsa.cancelar(g.residente, guantes, "  ")
    with pytest.raises(bolsa.BolsaRechazada):
        bolsa.cancelar(g.compras, guantes, "No es suyo")
    bolsa.cancelar(g.residente, guantes, "Ya llegaron del otro frente")

    guantes.refresh_from_db()
    assert (guantes.estado, guantes.motivo, guantes.resuelto_por) == (
        EstadoDeRenglon.CANCELADO,
        "Ya llegaron del otro frente",
        g.residente,
    )
    assert list(bolsa.por_pedir(g.obra)) == []


def test_compras_rechaza_con_motivo_y_quien_pidio_recibe_aviso(g):
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))

    bolsa.rechazar(g.compras, casco, "Hay cascos en el almacén")

    casco.refresh_from_db()
    assert casco.estado == EstadoDeRenglon.RECHAZADO
    [texto] = _textos(g.residente)
    assert "B-1" in texto and "Casco" in texto and "Hay cascos en el almacén" in texto


def test_al_pedirlo_al_proveedor_queda_pedido_y_ya_no_se_cancela(g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))
    casco = bolsa.pedir(g.residente, g.obra, "Casco", "pieza", D("3"))
    cemex, robledo = _cemex_y_robledo(g)

    def pedir_los_guantes():
        crear_pedido(g.compras, g.obra, cemex, robledo, [Renglon(guantes, D("12"), D("30"))])

    pedir_los_guantes()

    assert list(bolsa.por_pedir(g.obra)) == [casco]
    with pytest.raises(bolsa.BolsaRechazada, match="ya está pedido"):
        bolsa.cancelar(g.residente, guantes, "Ya no")
    with pytest.raises(PedidoRechazado, match="no está por pedir"):
        pedir_los_guantes()


def test_pedido_en_parte_ya_no_se_cancela_ni_se_rechaza(g):
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("12"))
    cemex, robledo = _cemex_y_robledo(g)
    crear_pedido(g.compras, g.obra, cemex, robledo, [Renglon(guantes, D("6"), D("30"))])

    with pytest.raises(bolsa.BolsaRechazada, match="pedido en parte"):
        bolsa.cancelar(g.residente, guantes, "Ya no")
    with pytest.raises(bolsa.BolsaRechazada, match="pedido en parte"):
        bolsa.rechazar(g.compras, guantes, "Hay guantes en el almacén")

    guantes.refresh_from_db()
    assert (guantes.estado, guantes.cantidad_pedida) == (EstadoDeRenglon.POR_PEDIR, D("6"))


# El aviso al residente de que compras rechazó su artículo (#822): la liga a la bolsa, solo a quien
# la abre. El residente pide B-1, 12 par de guantes de carnaza; residente-2, B-2, 4 par de botas.


@pytest.mark.parametrize(
    "le_dejan, con_liga", [(Accion.VER_PAGOS, False), (Accion.VER_BOLSA, True)]
)
def test_el_articulo_rechazado_liga_a_la_bolsa_solo_a_quien_la_abre(client, g, le_dejan, con_liga):
    residente_2 = crear_usuario("residente-2")
    asignar(residente_2, "residente", g.obra)
    b_1 = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    b_2 = bolsa.pedir(residente_2, g.obra, "Botas", "par", D("4"))
    le_cambian_el_rol(crear_administrador(), g.residente, g.obra, "residente", le_dejan)

    for articulo in (b_1, b_2):
        bolsa.rechazar(g.compras, articulo, "Ya hay en el almacén")

    liga = reverse("compras:bolsa", args=[g.obra.pk])
    assert _textos(g.residente) == [
        "Compras rechazó B-1 Guantes de carnaza de la bolsa de la obra: Ya hay en el almacén"
    ]
    assert enlaces_de_la_bandeja(g.residente) == [liga if con_liga else ""]
    client.force_login(g.residente)
    assert client.get(liga).status_code == (200 if con_liga else 403)
    # Control: residente-2 sigue con su rol y recibe el de B-2 con la liga, que abre.
    assert _textos(residente_2) == [
        "Compras rechazó B-2 Botas de la bolsa de la obra: Ya hay en el almacén"
    ]
    assert enlaces_de_la_bandeja(residente_2) == [liga]
    client.force_login(residente_2)
    assert client.get(liga).status_code == 200
