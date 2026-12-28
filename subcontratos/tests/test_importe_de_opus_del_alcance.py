"""El importe de Opus del alcance (spec #824, ticket #826): en un subcontrato, el importe completo
de sus partidas × lote (con la bolsa de la obra solo para quien la ve); en un destajo, solo su mano
de obra a salario base, como la lee el valor ganado de mano de obra, o a salario real, con aviso,
si a algún presupuesto vigente de la obra le falta el salario base. El detalle del contrato lo suma
por renglón y la pantalla del renglón lo dice por lote junto al precio.

Los datos son el caso base de la spec (`subcontratos.tests.utiles.muro_n1_y_escaleras`, con sus
cifras de Opus por lote, y los fixtures `muro_n1`, `d1` y `s1`).
"""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras.tests.utiles import arboleda
from cuentas.pesos import pesos
from cuentas.tests.montos import muestra_monto
from presupuesto import partidas, vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    mano_de_obra_sin_el_peon,
    publicar_sintetico,
    renglon_de_opus,
    unica_cimentacion_fuera_de_los_lotes,
)
from subcontratos.tests.utiles import (
    FIERRO,
    MOLDE,
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    detalle,
    muro_n1_y_escaleras,
    publicar_muro_n1,
)
from tests.elementos import columnas, elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def con_bolsa(obra, direccion):
    """Quien ve costos y la bolsa de la obra, y edita los contratos."""
    return con_rol(
        obra,
        direccion,
        "Bolsa",
        "subcontratos.ver",
        "subcontratos.editar",
        "costos.ver",
        "bolsa.ver",
    )


def _renglon_del_detalle(alcance: str, nombre: str) -> str:
    (renglon,) = [r for r in elementos(alcance, "[data-renglon]") if nombre in r]
    return renglon


def _opus_del_renglon(client, quien, elegido, nombre=FIERRO) -> str:
    """Lo que dice la columna de Opus del renglón `nombre` en el detalle, como se lee."""
    alcance = elemento(detalle(client, quien, elegido), "[data-alcance]")
    return texto(elemento(_renglon_del_detalle(alcance, nombre), "[data-opus-del-renglon]"))


def _subtotales_de_opus(client, quien, elegido) -> list[str]:
    """El subtotal de Opus de cada grupo del detalle que lo lleva, como se lee."""
    alcance = elemento(detalle(client, quien, elegido), "[data-alcance]")
    return [texto(s) for s in elementos(alcance, "[data-segundo-subtotal]")]


def _rotulos(html: str) -> list[str]:
    """Los rótulos (`data-etiqueta`) de las celdas de `html`, en su orden: lo que el celular
    pinta antes de cada cifra, donde no hay encabezado de columna."""
    return [unescape(r) for r in re.findall(r'data-etiqueta="([^"]*)"', html)]


def _pantalla_del_renglon(client, quien, elegido, posicion) -> str:
    client.force_login(quien)
    url = reverse("subcontratos:renglon", args=[elegido.pk, posicion.clave])
    respuesta = client.get(url)
    assert respuesta.status_code == 200
    return respuesta.text


def _opus_por_lote(html: str) -> str:
    return texto(elemento(html, "[data-opus-por-lote]"))


def _casillas(html: str) -> dict[str, str]:
    """{lote: la cifra de Opus de su casilla, vacía si no lleva}."""
    casillas = {}
    for opcion in elementos(html, "[data-opcion]"):
        lote = texto(elemento(opcion, "[data-lote-de-la-opcion]"))
        cifras = elementos(opcion, "[data-opus-del-lote]")
        casillas[lote] = texto(cifras[0]) if cifras else ""
    return casillas


def _opciones(html: str) -> list[str]:
    """Cada casilla de la pantalla del renglón, como se lee: su lote, su cifra de Opus si la
    lleva y, si no entra, por qué. Para cuando dos casillas son del mismo lote."""
    return [texto(o) for o in elementos(html, "[data-opcion]")]


# Las urbanizaciones de la obra, sin lotes (`de_otro_archivo`, el sintético como otro archivo).


def _urbanizacion_sin_salario_base(obra):
    """Una urbanización publicada sin ningún salario: al albañil y al peón les falta."""
    return publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[])).presupuesto


def _urbanizacion_sin_mano_de_obra(obra):
    """La misma, con el albañil y el peón como materiales (otras claves): no le falta nada."""
    recursos = [
        {**r, "Clave": f"MAT-{r['RecursoId']}", "TipoRecurso": 1}
        if r["RecursoId"] in (201, 202)
        else r
        for r in opus_sintetico.recursos()
    ]
    return publicar_sintetico(obra, de_otro_archivo(recursos=recursos, mano_de_obra=[])).presupuesto


def _urbanizacion_sin_el_salario_del_peon(obra):
    """Una urbanización a la que le falta el salario base de una sola categoría, el peón: el del
    albañil sí lo trae."""
    sin_el_peon = de_otro_archivo(mano_de_obra=mano_de_obra_sin_el_peon())
    return publicar_sintetico(obra, sin_el_peon).presupuesto


AVISO = (
    "La cifra de la obra a salario base no está disponible: «Urbanización sintética» (versión 1) "
    "se publicó antes de que el importador leyera salarios (hay que publicar otra versión, "
    "generada con el importador de hoy)."
)
AVISO_DEL_PEON = (
    "La cifra de la obra a salario base no está disponible: a «Urbanización sintética» (versión "
    "1) le falta en Opus el salario base de «Peón» (MO-PEON) (hay que capturarlo en Opus, generar "
    "el archivo otra vez y publicar otra versión)."
)


# El detalle del contrato.


def test_en_un_destajo_la_columna_de_opus_es_su_mano_de_obra_a_salario_base(client, con_bolsa, d1):
    html = detalle(client, con_bolsa, d1)

    alcance = elemento(html, "[data-alcance]")
    assert columnas(alcance)[-1] == "Opus mano de obra"
    # 3,000 + 3,600; completo sin la bolsa serían 31,900; con ella, 32,197; a salario real, 9,900.
    renglon = _renglon_del_detalle(alcance, FIERRO)
    assert muestra_monto(elemento(renglon, "[data-opus-del-renglon]"), D("6600"))
    subtotal = elemento(alcance, "[data-subtotal-de-grupo]")
    assert muestra_monto(elemento(subtotal, "[data-segundo-subtotal]"), D("6600"))
    assert muestra_monto(elemento(alcance, "[data-opus-del-total]"), D("6600"))
    assert texto(elemento(html, "[data-nota-de-opus]")) == (
        "Opus mano de obra: la mano de obra a salario base de esas mismas partidas × lotes, al "
        "100 %, solo como referencia."
    )
    for otra in ("31900", "32197", "9900"):
        assert not muestra_monto(alcance, D(otra))
    assert elementos(html, "[data-sin-salarios]") == []


def test_en_un_destajo_la_mano_de_obra_es_la_misma_vea_o_no_la_bolsa(
    client, control, con_bolsa, d1
):
    assert _opus_del_renglon(client, con_bolsa, d1) == "$6,600.00"
    assert _opus_del_renglon(client, control, d1) == "$6,600.00"


def test_el_subtotal_de_opus_de_un_destajo_lo_ve_quien_ve_costos_aunque_no_vea_la_bolsa(
    client, control, con_bolsa, muro_n1, d1
):
    con_alcance(d1, muro_n1[MOLDE], D("1000"), 1, 2, 3)  # 3 × 1,200: el subtotal no es un renglón

    assert _opus_del_renglon(client, control, d1, MOLDE) == "$3,600.00"
    assert _subtotales_de_opus(client, control, d1) == ["$10,200.00"]  # 6,600 + 3,600
    assert _subtotales_de_opus(client, con_bolsa, d1) == ["$10,200.00"]
    alcance = elemento(detalle(client, control, d1), "[data-alcance]")
    assert texto(elemento(alcance, "[data-opus-del-total]")) == "$10,200.00"


def test_el_subtotal_de_opus_de_un_subcontrato_sigue_siendo_solo_para_quien_ve_la_bolsa(
    client, control, con_bolsa, s1
):
    assert _subtotales_de_opus(client, control, s1) == []
    # Control: a quien no la ve, el pie del grupo le sale con el subtotal del monto, y el renglón
    # con su Opus; quien la ve, ve el subtotal.
    alcance = elemento(detalle(client, control, s1), "[data-alcance]")
    pie = elemento(alcance, "[data-subtotal-de-grupo]")
    assert muestra_monto(elemento(pie, "[data-subtotal-monto]"), D("15000"))
    assert _opus_del_renglon(client, control, s1) == "$14,500.00"
    assert _subtotales_de_opus(client, con_bolsa, s1) == ["$14,635.00"]


def test_en_un_destajo_las_celdas_de_opus_se_rotulan_opus_mano_de_obra(client, control, d1, s1):
    alcance = elemento(detalle(client, control, d1), "[data-alcance]")

    assert _rotulos(_renglon_del_detalle(alcance, FIERRO)) == [
        "Precio por lote",
        "Monto",
        "Opus mano de obra",
    ]
    assert _rotulos(elemento(alcance, "[data-subtotal-de-grupo]")) == [
        "Subtotal",
        "Opus mano de obra",
    ]
    # El del total no se pinta en el celular (`app.css`, `.tabla--alcance tfoot`); dice lo mismo.
    assert _rotulos(elemento(alcance, "[data-total-del-alcance]")) == ["Monto", "Opus mano de obra"]
    # Control: en un subcontrato siguen «Opus».
    del_subcontrato = elemento(detalle(client, control, s1), "[data-alcance]")
    assert _rotulos(_renglon_del_detalle(del_subcontrato, FIERRO))[-1] == "Opus"
    assert _rotulos(elemento(del_subcontrato, "[data-subtotal-de-grupo]"))[-1] == "Opus"
    assert _rotulos(elemento(del_subcontrato, "[data-total-del-alcance]"))[-1] == "Opus"


def test_en_un_subcontrato_la_columna_de_opus_sigue_siendo_el_importe_completo(
    client, control, con_bolsa, s1
):
    html = detalle(client, control, s1)

    assert columnas(elemento(html, "[data-alcance]"))[-1] == "Opus"
    assert _opus_del_renglon(client, control, s1) == "$14,500.00"
    assert _opus_del_renglon(client, con_bolsa, s1) == "$14,635.00"
    assert texto(elemento(html, "[data-nota-de-opus]")) == (
        "Opus: el importe del presupuesto de esas mismas partidas × lotes, al 100 %, solo como "
        "referencia."
    )


def test_quien_no_ve_costos_no_ve_ninguna_cifra_de_opus_del_destajo(client, obra, direccion, d1):
    sin_costos = con_rol(obra, direccion, "Supervisor", "subcontratos.ver")
    con_costos = con_rol(obra, direccion, "Costos", "subcontratos.ver", "costos.ver")

    html = detalle(client, sin_costos, d1)

    assert "Opus" not in html
    for cifra in ("6600", "3000", "3600", "9900", "31900"):
        assert not muestra_monto(html, D(cifra))
    # Control: quien sí ve costos la ve.
    assert _opus_del_renglon(client, con_costos, d1) == "$6,600.00"


# Sin salario base en algún presupuesto vigente de la obra.


def test_si_a_un_presupuesto_de_la_obra_le_falta_el_salario_base_el_destajo_va_a_salario_real(
    client, obra, control, d1
):
    _urbanizacion_sin_salario_base(obra)  # D-1 no tiene nada de ella

    html = detalle(client, control, d1)

    # 4,500 + 5,400; con la herramienta en `(%)mo` de tipo 2 serían 10,197.
    assert _opus_del_renglon(client, control, d1) == "$9,900.00"
    assert not muestra_monto(elemento(html, "[data-alcance]"), D("10197"))
    assert texto(elemento(html, "[data-nota-de-opus]")) == (
        "Opus mano de obra: la mano de obra a salario real de esas mismas partidas × lotes, al "
        "100 %, solo como referencia."
    )
    assert texto(elemento(html, "[data-sin-salarios]")) == AVISO


def test_sin_salario_base_la_pantalla_del_renglon_dice_la_mano_de_obra_a_salario_real(
    client, obra, control, muro_n1, d1
):
    _urbanizacion_sin_salario_base(obra)

    html = _pantalla_del_renglon(client, control, d1, muro_n1[FIERRO])

    assert _opus_por_lote(html) == "Opus mano de obra por lote: de $4,500.00 a $5,400.00"
    assert texto(elemento(html, "[data-sin-salarios]")) == AVISO


def test_si_le_falta_el_salario_base_de_una_sola_categoria_el_destajo_va_a_salario_real(
    client, obra, control, d1
):
    _urbanizacion_sin_el_salario_del_peon(obra)  # D-1 no tiene nada de ella

    html = detalle(client, control, d1)

    assert _opus_del_renglon(client, control, d1) == "$9,900.00"  # a salario base, 6,600
    assert texto(elemento(html, "[data-nota-de-opus]")) == (
        "Opus mano de obra: la mano de obra a salario real de esas mismas partidas × lotes, al "
        "100 %, solo como referencia."
    )
    assert texto(elemento(html, "[data-sin-salarios]")) == AVISO_DEL_PEON


def test_con_una_sola_categoria_sin_salario_base_el_renglon_tambien_va_a_salario_real(
    client, obra, control, muro_n1, d1
):
    _urbanizacion_sin_el_salario_del_peon(obra)

    html = _pantalla_del_renglon(client, control, d1, muro_n1[FIERRO])

    assert _opus_por_lote(html) == "Opus mano de obra por lote: de $4,500.00 a $5,400.00"
    assert texto(elemento(html, "[data-sin-salarios]")) == AVISO_DEL_PEON


def test_una_urbanizacion_sin_mano_de_obra_no_le_falta_el_salario_base(client, obra, control, d1):
    _urbanizacion_sin_mano_de_obra(obra)

    html = detalle(client, control, d1)

    assert _opus_del_renglon(client, control, d1) == "$6,600.00"
    assert elementos(html, "[data-sin-salarios]") == []


def test_sin_salario_base_el_subcontrato_sigue_con_el_importe_completo_y_sin_aviso(
    client, obra, control, muro_n1, s1
):
    _urbanizacion_sin_salario_base(obra)

    html = detalle(client, control, s1)

    assert _opus_del_renglon(client, control, s1) == "$14,500.00"
    assert elementos(html, "[data-sin-salarios]") == []
    renglon = _pantalla_del_renglon(client, control, s1, muro_n1[FIERRO])
    assert _opus_por_lote(renglon) == "Opus por lote: de $14,500.00 a $17,400.00"
    assert elementos(renglon, "[data-sin-salarios]") == []


# La pantalla del renglón.


def test_junto_al_precio_va_el_rango_de_la_mano_de_obra_y_cada_casilla_dice_la_suya(
    client, control, muro_n1, d1
):
    html = _pantalla_del_renglon(client, control, d1, muro_n1[FIERRO])

    assert _opus_por_lote(html) == "Opus mano de obra por lote: de $3,000.00 a $3,600.00"
    assert _casillas(html) == {
        "Entrega de Edificio 1": "$3,000.00",
        "Entrega de Edificio 2": "$3,000.00",
        "Entrega de Edificio 3": "$3,600.00",
    }
    assert elementos(html, "[data-sin-salarios]") == []


def test_si_todos_los_lotes_valen_lo_mismo_va_una_sola_cifra_y_las_casillas_no_llevan(
    client, control, muro_n1, d1
):
    html = _pantalla_del_renglon(client, control, d1, muro_n1[MOLDE])

    assert _opus_por_lote(html) == "Opus mano de obra por lote: $1,200.00"
    assert _casillas(html) == {
        "Entrega de Edificio 1": "",
        "Entrega de Edificio 2": "",
        "Entrega de Edificio 3": "",
    }


def test_un_centavo_de_diferencia_ya_es_un_rango(client, obra, control):
    muro_n1 = publicar_muro_n1(obra, control, molde_en_el_3=D("1200.01"))
    d1 = contrato(obra, control, tipo="destajo")

    html = _pantalla_del_renglon(client, control, d1, muro_n1[MOLDE])

    assert _opus_por_lote(html) == "Opus mano de obra por lote: de $1,200.00 a $1,200.01"
    assert _casillas(html) == {
        "Entrega de Edificio 1": "$1,200.00",
        "Entrega de Edificio 2": "$1,200.00",
        "Entrega de Edificio 3": "$1,200.01",
    }


def test_menos_de_un_centavo_de_diferencia_sigue_siendo_una_sola_cifra(client, obra, control):
    # Con 1,200.004 m2 de molde, la mano de obra del Edificio 3 es $1,200.004: al centavo, los
    # $1,200.00 de los otros dos.
    muro_n1 = publicar_muro_n1(obra, control, molde_en_el_3=D("1200.004"))
    d1 = contrato(obra, control, tipo="destajo")

    html = _pantalla_del_renglon(client, control, d1, muro_n1[MOLDE])

    assert _opus_por_lote(html) == "Opus mano de obra por lote: $1,200.00"
    assert _casillas(html) == {
        "Entrega de Edificio 1": "",
        "Entrega de Edificio 2": "",
        "Entrega de Edificio 3": "",
    }


def test_en_un_subcontrato_el_rango_es_el_importe_completo_con_la_bolsa_solo_para_quien_la_ve(
    client, control, con_bolsa, muro_n1, s1
):
    sin_bolsa = _pantalla_del_renglon(client, control, s1, muro_n1[FIERRO])
    assert _opus_por_lote(sin_bolsa) == "Opus por lote: de $14,500.00 a $17,400.00"
    assert _casillas(sin_bolsa)["Entrega de Edificio 2"] == "$14,500.00"

    con_ella = _pantalla_del_renglon(client, con_bolsa, s1, muro_n1[FIERRO])
    assert _opus_por_lote(con_ella) == "Opus por lote: de $14,635.00 a $17,562.00"
    assert _casillas(con_ella)["Entrega de Edificio 2"] == "$14,635.00"


def test_el_lote_ocupado_por_otro_contrato_dice_su_cifra_y_cuenta_en_el_rango(
    client, control, direccion, muro_n1, d1, s1
):
    autorizado(s1, control, direccion)

    html = _pantalla_del_renglon(client, control, d1, muro_n1[FIERRO])

    (del_2,) = [o for o in elementos(html, "[data-opcion]") if "Entrega de Edificio 2" in o]
    assert re.search(r"<input[^>]* disabled", del_2)
    assert f"en el contrato {s1}" in texto(del_2)
    assert _casillas(html)["Entrega de Edificio 2"] == "$3,000.00"
    assert _opus_por_lote(html) == "Opus mano de obra por lote: de $3,000.00 a $3,600.00"


def test_el_lote_retirado_no_lleva_cifra_ni_cuenta_en_el_rango(client, obra, control):
    muro_n1 = publicar_muro_n1(obra, control, edificios=(1, 2, 3, 4))
    d1 = con_alcance(contrato(obra, control, tipo="destajo"), muro_n1[FIERRO], D("3200"), 1, 3, 4)
    publicar_sintetico(obra, muro_n1_y_escaleras((1, 2, 3)))  # el Edificio 4 se retira

    html = _pantalla_del_renglon(client, control, d1, muro_n1[FIERRO])

    assert _casillas(html) == {
        "Entrega de Edificio 1": "$3,000.00",
        "Entrega de Edificio 2": "$3,000.00",
        "Entrega de Edificio 3": "$3,600.00",
        "Entrega de Edificio 4": "",
    }
    assert _opus_por_lote(html) == "Opus mano de obra por lote: de $3,000.00 a $3,600.00"


@pytest.fixture
def con_el_muro_del_2_en_el_3(obra, control):
    """D-1 con «Fierro» en los tres edificios, y una versión que pasa el «MURO N1» del Edificio 2
    al 3, que conserva el suyo: el «Fierro» que el contrato tiene en el Edificio 2 ya es de otro
    lote, y en el 3 quedan pendientes para control de obra el suyo ($3,600.00) y el que llegó
    ($3,000.00). Devuelve D-1 y la posición de «Fierro»."""
    muro_n1 = publicar_muro_n1(obra, control)
    d1 = con_alcance(contrato(obra, control, tipo="destajo"), muro_n1[FIERRO], D("3200"), 1, 2, 3)
    publicar_sintetico(obra, muro_n1_y_escaleras(muro_del_2_en_el_3=True))
    return d1, muro_n1[FIERRO]


def test_la_casilla_de_una_partida_que_ya_es_de_otro_lote_no_lleva_cifra(
    client, control, con_el_muro_del_2_en_el_3
):
    d1, fierro = con_el_muro_del_2_en_el_3

    casillas = _opciones(_pantalla_del_renglon(client, control, d1, fierro))

    # Su partida vale $3,000.00 en el Edificio 3, donde está hoy: no es la cifra de esta casilla.
    (del_2,) = [c for c in casillas if "Entrega de Edificio 2" in c]
    assert del_2 == "Entrega de Edificio 2 en otro lote: no entra"
    # Control: la que sigue entrando dice la suya.
    assert casillas[0] == "Entrega de Edificio 1 $3,000.00"


def test_los_lotes_pendientes_dicen_su_cifra_y_cuentan_en_el_rango(
    client, control, con_el_muro_del_2_en_el_3
):
    d1, fierro = con_el_muro_del_2_en_el_3

    html = _pantalla_del_renglon(client, control, d1, fierro)

    pendiente = "pendiente para control de obra: no entra"
    assert [c for c in _opciones(html) if "Entrega de Edificio 3" in c] == [
        f"Entrega de Edificio 3 $3,600.00 {pendiente}",
        f"Entrega de Edificio 3 $3,000.00 {pendiente}",
    ]
    # Los $3,600.00 solo los tiene un lote pendiente: sin los pendientes no habría rango.
    assert _opus_por_lote(html) == "Opus mano de obra por lote: de $3,000.00 a $3,600.00"


def test_en_el_detalle_la_partida_que_ya_es_de_otro_lote_no_suma_en_su_lote_viejo(
    client, control, con_el_muro_del_2_en_el_3
):
    d1, _ = con_el_muro_del_2_en_el_3

    alcance = elemento(detalle(client, control, d1), "[data-alcance]")

    # El renglón sigue con su lote viejo, el Edificio 2, cuya partida vale hoy $3,000.00 en el 3:
    # ahí no suma, como un lote retirado. Control: suma sus otros dos lotes, 3,000 + 3,600.
    renglon = _renglon_del_detalle(alcance, FIERRO)
    assert "Entrega de Edificio 2" in texto(renglon)
    assert texto(elemento(renglon, "[data-opus-del-renglon]")) == "$6,600.00"
    assert texto(elemento(alcance, "[data-opus-del-total]")) == "$6,600.00"


def _guarniciones() -> bytes:
    """Una urbanización sin lotes con «Guarniciones» (renglón 3), en la que 100 m de guarnición
    (4) bajan a 10 jornales de guarnicionero ($2,000 a salario base, $3,000 a salario real) y 5
    m3 de concreto ($10,000)."""
    raiz, catalogo, vertical, *_ = opus_sintetico.renglones()
    plantilla = next(r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] == 22)
    total = D("13000")
    renglones = [
        {**raiz, "Total": total},
        {**catalogo, "Total": total},
        {
            **vertical,
            "RenglonDePresupuestoId": 3,
            "RenglonPadreId": 2,
            "Indice": 1,
            "Nivel": 1,
            "Descripcion": "Guarniciones",
            "Total": total,
        },
        {
            **plantilla,
            "RenglonDePresupuestoId": 4,
            "RenglonPadreId": 3,
            "Indice": 1,
            "Nivel": 2,
            "RecursoConceptoId": 803,
            "Cantidad": D("100"),
            "PrecioUnitario": D("130"),
            "Total": total,
        },
    ]
    respaldo = {
        **opus_sintetico.tablas().respaldo,
        "RecoveryForkID": "7E2A9C4B-0000-4000-8000-000000000826",
    }
    return archivo_sintetico(
        respaldo=respaldo,
        proyecto={
            **opus_sintetico.tablas().proyecto,
            "Nombre": "Guarniciones",
            "ImporteTotal": total,
        },
        renglones=renglones,
        recursos=[
            opus_sintetico.recurso(803, "C-GUARN", "Guarnición", "m", 7, "130", 2),
            opus_sintetico.recurso(823, "MO-GUARN", "Guarnicionero", "jor", 2, "300"),
            opus_sintetico.recurso(813, "MAT-CONC-G", "Concreto", "m3", 1, "2000"),
        ],
        componentes=[
            opus_sintetico.linea(803, 823, "0.1", "30"),
            opus_sintetico.linea(803, 813, "0.05", "100"),
        ],
        mano_de_obra=[{"RecursoId": 823, "SalarioBase": D("200"), "FactorDeSalarioReal": D("1.5")}],
    )


def test_sin_lotes_la_cifra_no_es_por_lote(client, obra, control):
    urbanizacion = publicar_sintetico(obra, _guarniciones()).presupuesto
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 3)])
    (guarniciones,) = vigente.posiciones(urbanizacion)
    destajo = contrato(obra, control, tipo="destajo")

    html = _pantalla_del_renglon(client, control, destajo, guarniciones)

    assert _opus_por_lote(html) == "Opus mano de obra: $2,000.00"
    assert _casillas(html) == {"Sin lotes": ""}


def test_en_un_presupuesto_con_lotes_la_cifra_es_por_lote_aunque_la_posicion_quede_fuera(client):
    g = arboleda()
    control = get_user_model().objects.get(username="control")
    cimentacion = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Cimentación")
    fuera = unica_cimentacion_fuera_de_los_lotes(g.obra, control)
    importe = vigente.importes(g.presupuesto, sin_porcentaje=True).partidas[fuera.pk]

    html = _pantalla_del_renglon(client, control, contrato(g.obra, control), cimentacion)

    # «Con lotes» lo dice el presupuesto (CONTEXT.md, «Tipo de presupuesto»), no la partida, que
    # quedó arriba de los lotes.
    assert _opus_por_lote(html) == f"Opus por lote: {pesos(importe)}"
    assert _casillas(html) == {"Sin lotes": ""}
