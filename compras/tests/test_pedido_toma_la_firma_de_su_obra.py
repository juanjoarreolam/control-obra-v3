"""El pedido toma al emitirse la firma de autorización de su obra (spec #28, ticket #29): la
imagen, el cargo y el nombre que su obra tiene en ese momento, sea cual sea la empresa a cuyo
nombre se emite, y los conserva. Se emite al crearlo bajo el umbral o al autorizarlo dirección.

Dos obras y dos empresas cruzadas: Bosques Arboleda emite con Robledo (CA) y con CIMA (CI);
Cumbres, con Robledo. La firma de Arboleda es la de Daniel Reyes Luna, «Gerente de obra»; la de
Cumbres, «Superintendente», sin nombre. Umbral de 500 en las dos: 2 bultos a 195 son 452.40 con
IVA; 3, 678.60."""

from decimal import Decimal as D

import pytest

from compras import empresas, firmas_de_autorizacion, pedidos
from compras.tests.logos_y_firmas import con_firma, firma_de, firma_del
from compras.tests.utiles import arboleda, bajo_el_umbral, pedido_de_cemento
from obras.tests.utiles import crear_administrador
from tests.imagenes import png

pytestmark = pytest.mark.django_db

GERENTE = "Gerente de obra"
DANIEL = "Daniel Reyes Luna"


def _para_varios_bajo_el_umbral(g) -> None:
    """Los pedidos bajo el umbral a Cemex en la misma obra se miden juntos contra el umbral
    (ADR 0036): tres suman 1,357.20, y con 1,500 todos se emiten al crearse."""
    g.obra.umbral_de_autorizacion = D("1500")
    g.obra.save()


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def g():
    g = arboleda()
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    return g


@pytest.fixture
def cumbres():
    """Cumbres, con sus propios usuarios."""
    cumbres = arboleda(obra="Cumbres", sufijo="-cumbres")
    cumbres.obra.umbral_de_autorizacion = D("500")
    cumbres.obra.save()
    return cumbres


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(
        admin, "Constructora Robledo SA de CV", clave="CA", rfc="CAA010101AB1"
    )


@pytest.fixture
def cima(admin):
    return empresas.dar_de_alta(admin, "Constructora CIMA SA de CV", clave="CI", rfc="CIM020202CD2")


@pytest.fixture
def de_arboleda(admin, g, archivos_en_memoria):
    """La firma de Arboleda: (imagen, «Gerente de obra», «Daniel Reyes Luna»)."""
    return con_firma(
        archivos_en_memoria, admin, g.obra, png(1040, 360), cargo=GERENTE, nombre=DANIEL
    )


@pytest.fixture
def de_cumbres(admin, cumbres, archivos_en_memoria):
    """La firma de Cumbres: (imagen, «Superintendente», "")."""
    return con_firma(
        archivos_en_memoria, admin, cumbres.obra, png(600, 300), cargo="Superintendente"
    )


def test_cada_pedido_toma_la_firma_de_su_obra_sea_cual_sea_su_empresa(
    g, cumbres, robledo, cima, de_arboleda, de_cumbres
):
    _para_varios_bajo_el_umbral(g)
    arboleda_con_robledo = bajo_el_umbral(g, robledo)
    cumbres_con_robledo = bajo_el_umbral(cumbres, robledo)
    arboleda_con_cima = bajo_el_umbral(g, cima)

    assert arboleda_con_robledo.folio == "CA-1"
    assert firma_del(arboleda_con_robledo) == de_arboleda
    assert de_arboleda[1:] == (GERENTE, DANIEL)
    assert cumbres_con_robledo.folio == "CA-2"
    assert firma_del(cumbres_con_robledo) == de_cumbres
    assert de_cumbres[1:] == ("Superintendente", "")
    assert de_cumbres[0] != de_arboleda[0]
    assert arboleda_con_cima.folio == "CI-1"
    assert firma_del(arboleda_con_cima) == de_arboleda


def test_el_que_autoriza_direccion_toma_la_firma_que_su_obra_tiene_al_autorizarlo(
    g, admin, robledo, de_arboleda
):
    pedido = pedido_de_cemento(g, robledo, "3")  # 678.60: por autorizar
    assert pedido.folio == "Sin folio"
    assert firma_del(pedido) == ("", "", "")

    firmas_de_autorizacion.guardar(admin, g.obra, cargo="Director de obra", nombre=DANIEL)
    pedidos.autorizar(g.direccion, pedido)

    assert pedido.folio == "CA-1"
    assert firma_del(pedido) == (de_arboleda[0], "Director de obra", DANIEL)


def test_una_obra_sin_firma_emite_sin_ella(cumbres, robledo, g, de_arboleda):
    pedido = bajo_el_umbral(cumbres, robledo)

    assert pedido.folio == "CA-1"
    assert firma_del(pedido) == ("", "", "")
    # Control: Arboleda, con firma, sí la pone en el suyo, con la misma empresa.
    assert firma_del(bajo_el_umbral(g, robledo)) == de_arboleda


def test_el_pedido_emitido_conserva_su_firma_aunque_la_obra_la_cambie_o_la_quite(
    g, admin, robledo, de_arboleda, archivos_en_memoria
):
    _para_varios_bajo_el_umbral(g)
    ca_1 = bajo_el_umbral(g, robledo)

    otra = con_firma(
        archivos_en_memoria, admin, g.obra, png(700, 200), cargo="Director de obra", nombre=DANIEL
    )

    assert otra[0] != de_arboleda[0]
    assert firma_del(ca_1) == de_arboleda
    # Control: el que se emite después lleva la nueva.
    assert firma_del(bajo_el_umbral(g, robledo)) == otra

    firmas_de_autorizacion.quitar(admin, g.obra)

    assert firma_de(g.obra) == ("", "", "")
    assert firma_del(ca_1) == de_arboleda
    # Control: un pedido nuevo de Arboleda sale sin firma.
    assert firma_del(bajo_el_umbral(g, robledo)) == ("", "", "")
