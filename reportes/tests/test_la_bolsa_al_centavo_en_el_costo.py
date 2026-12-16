"""El reporte de costo suma la bolsa de la obra al centavo (spec #94): en la vista de la obra, el
renglón «Bolsa de la obra» lleva el total de su pantalla, y la vista por semana divide entre el
mismo total, sin leer lo comprometido. Quien no ve la bolsa lee las cifras de antes.

Arboleda (`test_costo`), sin nada registrado:

    explosión sin `(%)mo`        53,317.3332
    bolsa, en `(%)mo`               374.40288   su total, al centavo: 374.40
    presupuesto total            53,691.7332    la explosión entera, la del visor: 53,691.73608
    total de Opus                53,690.40      su redondeo: -1.3332

Con indirectos al 6.03 %, su bolsa es de $3,215.04: el total es 56,906.7732 con la bolsa de la
obra y 56,532.3732 sin ella. Cumbres lleva dos presupuestos sintéticos (el sintético y el de otro
archivo): su bolsa es 748.80576, que da $748.81, y su total, 2 × 53,317.3332 + 748.81 =
107,383.4764; redondear la bolsa de cada presupuesto (2 × 374.40) daría $107,383.47.
"""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import bolsa
from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from obras import indirectos
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from reportes import costo
from reportes.tests import accesos
from reportes.tests import test_costo as base
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

_hoy, g = base._hoy, base.g
HOY = base.HOY

REDONDEO_DE_OPUS = (
    "El total de Opus de los presupuestos vigentes es $53,690.40: Opus redondea cada concepto, y "
    "el reporte suma su explosión con la bolsa de la obra al centavo."
)
BASE_DEL_DE_COSTO = "El % de costo es el real entre el presupuesto total de la versión vigente"


def _pantalla(client, usuario, vista: str, obra) -> str:
    client.force_login(usuario)
    return client.get(reverse(vista, args=[obra.pk]), {"al": HOY.isoformat()}).text


def _presupuesto(renglon: str) -> str:
    return texto(elemento(renglon, "[data-etiqueta=Presupuesto]"))


def _del_total(html: str) -> str:
    return _presupuesto(elemento(html, "[data-total]"))


def _base_del_de_costo(html: str) -> str:
    """La segunda oración de la base de los porcentajes: la del % de costo."""
    base_de_los_porcentajes = texto(elemento(html, "[data-base-de-los-porcentajes]"))
    return base_de_los_porcentajes[base_de_los_porcentajes.index(BASE_DEL_DE_COSTO) :]


def _con_indirectos(g):
    indirectos.fijar(g.direccion, g.obra, "6.03")
    return g


# La vista de la obra, a quien ve la bolsa.


def test_el_renglon_de_la_bolsa_lleva_su_total_al_centavo_y_el_total_del_reporte_con_el(client, g):
    html = _pantalla(client, g.direccion, "reportes:obra", g.obra)

    renglon = elemento(html, "[data-renglon-de-la-bolsa]")
    assert "Bolsa de la obra" in renglon
    assert _presupuesto(renglon) == "$374.40"
    assert _del_total(html) == "$53,691.73"  # 53,691.7332; con la explosión entera, $53,691.74
    reporte = costo.de_la_obra(g.obra, HOY, con_bolsa=True)
    assert (reporte.bolsa.presupuesto, reporte.total.presupuesto) == (D("374.40"), D("53691.7332"))
    assert (reporte.importe_de_opus, reporte.redondeo_de_opus) == (D("53690.40"), D("-1.3332"))


def test_la_nota_del_redondeo_de_opus_dice_que_suma_la_bolsa_al_centavo(client, g):
    html = _pantalla(client, g.direccion, "reportes:obra", g.obra)

    assert texto(elemento(html, "[data-redondeo-de-opus]")) == REDONDEO_DE_OPUS


def test_con_indirectos_el_total_lleva_la_bolsa_al_centavo_y_la_nota_los_nombra(client, g):
    _con_indirectos(g)

    html = _pantalla(client, g.direccion, "reportes:obra", g.obra)

    assert _del_total(html) == "$56,906.77"  # 56,906.7732; con la explosión entera, $56,906.78
    assert _presupuesto(elemento(html, "[data-renglon-de-indirectos]")) == "$3,215.04"
    assert texto(elemento(html, "[data-redondeo-de-opus]")) == (
        f"{REDONDEO_DE_OPUS} El total del reporte lleva además los indirectos, que no son de Opus."
    )
    assert costo.de_la_obra(g.obra, HOY, con_bolsa=True).total.presupuesto == D("56906.7732")


def test_el_visor_del_presupuesto_sigue_sumando_la_explosion_entera(client, g):
    raiz = renglon_de_opus(g.presupuesto, 1)  # la raíz del sintético
    client.force_login(g.direccion)

    pantalla = client.get(reverse("presupuesto:explosion", args=[g.presupuesto.pk, raiz.pk]))

    assert muestra_monto(pantalla, D("53691.74"))
    assert not muestra_monto(pantalla, D("53691.73"))
    # Control: el reporte de la misma obra sí lleva la bolsa al centavo.
    assert _del_total(_pantalla(client, g.direccion, "reportes:obra", g.obra)) == "$53,691.73"


@pytest.fixture
def cumbres():
    """Cumbres, con el sintético y el de otro archivo: su bolsa es 748.80576, que da $748.81."""
    g = arboleda(obra="Cumbres")
    publicar_sintetico(g.obra, de_otro_archivo())
    return g


def test_con_dos_presupuestos_la_bolsa_se_redondea_una_vez_en_las_dos_vistas(client, cumbres):
    de_la_obra = _pantalla(client, cumbres.direccion, "reportes:obra", cumbres.obra)
    por_semana = _pantalla(client, cumbres.direccion, "reportes:semanas", cumbres.obra)

    assert _presupuesto(elemento(de_la_obra, "[data-renglon-de-la-bolsa]")) == "$748.81"
    # 2 × 53,317.3332 + 748.81 = 107,383.4764; con 2 × 374.40 daría $107,383.47.
    assert _del_total(de_la_obra) == "$107,383.48"
    assert _base_del_de_costo(por_semana).endswith(", $107,383.48.")
    assert costo.por_semana(cumbres.obra, HOY, con_bolsa=True).presupuesto == D("107383.4764")


# La vista por semana, a quien ve la bolsa.


def test_la_vista_por_semana_divide_entre_el_total_de_la_vista_de_la_obra(client, g):
    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert reporte.presupuesto == D("53691.7332")
    assert reporte.presupuesto == costo.de_la_obra(g.obra, HOY, con_bolsa=True).total.presupuesto
    html = _pantalla(client, g.direccion, "reportes:semanas", g.obra)
    assert _base_del_de_costo(html) == (
        f"{BASE_DEL_DE_COSTO} con la bolsa de la obra al centavo, $53,691.73."
    )


def test_con_indirectos_las_dos_vistas_dan_el_mismo_total(client, g):
    _con_indirectos(g)

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert reporte.presupuesto == D("56906.7732")
    assert reporte.presupuesto == costo.de_la_obra(g.obra, HOY, con_bolsa=True).total.presupuesto
    html = _pantalla(client, g.direccion, "reportes:semanas", g.obra)
    assert _base_del_de_costo(html) == (
        f"{BASE_DEL_DE_COSTO} con la bolsa de la obra al centavo más la bolsa de indirectos, "
        "$56,906.77."
    )


@pytest.mark.parametrize("comprometido", ["0.00", "500.00"])
def test_la_vista_por_semana_no_lee_lo_comprometido(g, monkeypatch, comprometido):
    leida = []

    def pedidos(obra):
        leida.append(obra)
        return D(comprometido)

    monkeypatch.setitem(bolsa.COMPROMETIDO, "pedidos", pedidos)

    assert costo.por_semana(g.obra, HOY, con_bolsa=True).presupuesto == D("53691.7332")
    assert leida == []
    # Control: la vista de la obra sí lee la bolsa entera, con lo comprometido.
    assert costo.de_la_obra(g.obra, HOY, con_bolsa=True).bolsa.presupuesto == D("374.40")
    assert leida == [g.obra]


# Quien no ve la bolsa: las cifras de antes.


def test_quien_no_ve_la_bolsa_lee_el_total_de_antes_en_las_dos_vistas(client, g):
    control = accesos.con_el_rol("control-de-obra", g.obra)

    de_la_obra = _pantalla(client, control, "reportes:obra", g.obra)
    por_semana = _pantalla(client, control, "reportes:semanas", g.obra)

    assert _del_total(de_la_obra) == "$53,317.33"
    assert "Materiales y equipo" in elemento(de_la_obra, "[data-por-tipo]")  # control
    assert _base_del_de_costo(por_semana) == f"{BASE_DEL_DE_COSTO}, $53,317.33."
    for html in (de_la_obra, por_semana):
        assert not elementos(html, "[data-renglon-de-la-bolsa]")
        assert not elementos(html, "[data-redondeo-de-opus]")
        assert "bolsa de la obra" not in elemento(html, "#contenido").lower()  # el menú sí la lleva
        for monto in (D("53691.73"), D("53691.74"), D("374.40"), D("53690.40")):
            assert not muestra_monto(html, monto)
    # Control: dirección, en la misma obra, sí lee la bolsa y el total con ella.
    assert _del_total(_pantalla(client, g.direccion, "reportes:obra", g.obra)) == "$53,691.73"


def test_con_indirectos_quien_no_ve_la_bolsa_lee_el_total_de_antes(client, g):
    _con_indirectos(g)
    control = accesos.con_el_rol("control-de-obra", g.obra)

    de_la_obra = _pantalla(client, control, "reportes:obra", g.obra)
    por_semana = _pantalla(client, control, "reportes:semanas", g.obra)

    assert _del_total(de_la_obra) == "$56,532.37"
    assert "Indirectos" in elemento(de_la_obra, "[data-renglon-de-indirectos]")  # control
    assert _base_del_de_costo(por_semana) == (
        f"{BASE_DEL_DE_COSTO} más la bolsa de indirectos, $56,532.37."
    )
    assert "con la bolsa de la obra al centavo" not in por_semana
    assert costo.por_semana(g.obra, HOY, con_bolsa=False).presupuesto == D("56532.3732")
