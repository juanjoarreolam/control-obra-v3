"""La pantalla «Ligar facturas al pedido» (ticket #132 de la spec #129): el encabezado, las
facturas candidatas, las ligadas, quién la usa y quién la ve en solo lectura, y la selección en la
dirección. Los datos son los comunes de la spec (`compras.tests.ligar_al_pedido`)."""

import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.ligar_al_pedido import BV_1311, LIGADA, Concepto, dia, escenario
from cuentas.tests.montos import MENOS, muestra_monto
from tests.elementos import elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def e():
    return escenario()


def _url(pedido_pk: int, **seleccion) -> str:
    url = reverse("compras:ligar_facturas", args=[pedido_pk])
    pares = [(clave, valor) for clave, valores in seleccion.items() for valor in valores]
    return url + ("?" + "&".join(f"{c}={v}" for c, v in pares) if pares else "")


def _abrir(client, quien, pedido, **seleccion):
    """La pantalla del pedido (o su pk) que pide `quien`, con la selección: `marcada` y
    `desplegada`, cada una una lista de facturas."""
    client.force_login(quien)
    pk = getattr(pedido, "pk", pedido)
    return client.get(
        _url(pk, **{clave: [f.pk for f in facturas] for clave, facturas in seleccion.items()})
    )


def _html(respuesta) -> str:
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


# La pantalla abre cualquier pedido emitido o cerrado; los demás contestan 404.


def test_abre_el_pedido_emitido_con_su_titulo_y_su_folio(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))

    assert texto(elemento(html, "[data-titulo]")) == "Ligar facturas al pedido"
    assert "PE-412" in texto(elemento(html, "[data-encabezado]"))


def test_abre_los_cerrados_aunque_no_les_falte_nada_o_esten_rebasados(client, e):
    assert _abrir(client, e.renata, e.pedidos["PE-420"]).status_code == 200  # falta $0.00
    assert _abrir(client, e.renata, e.pedidos["PE-423"]).status_code == 200  # falta -$1,160.00


@pytest.mark.parametrize("cual", ["por autorizar", "rechazado", "PE-409"])
def test_un_pedido_por_autorizar_rechazado_o_cancelado_contesta_404(client, e, cual):
    assert _abrir(client, e.renata, e.pedidos[cual]).status_code == 404
    assert _abrir(client, e.renata, e.pe412).status_code == 200  # control


def test_un_pedido_que_no_existe_contesta_404(client, e):
    assert _abrir(client, e.renata, 999999).status_code == 404
    assert _abrir(client, e.renata, e.pe412).status_code == 200  # control


def test_habla_de_conceptos_de_la_factura_y_no_de_cuadrar_ni_de_lo_por_facturar(client, e):
    html = _html(_abrir(client, e.renata, e.pe412, desplegada=[e.facturas["BV-1311"]]))

    cuerpo = elemento(
        elemento(html, f"[data-candidata={e.facturas['BV-1311'].pk}]"), "[data-cuerpo]"
    )
    assert "conceptos de la factura" in texto(cuerpo).lower()
    # Salvo el aviso de desligar (#138), que dice cómo queda lo pagado de cada documento de lo
    # por pagar, y lo por facturar es uno de ellos.
    avisos = elementos(html, "[data-desligar]")
    assert avisos  # control: el aviso sí está, y es lo único que se quita
    for aviso in avisos:
        html = html.replace(aviso, "")
    pagina = texto(html).lower()
    for palabra in ("cuadrar", "conciliación", "lo por facturar"):
        assert palabra not in pagina


def _dato(html: str, dato: str) -> str:
    return texto(elemento(elemento(html, "[data-encabezado]"), f"[data-dato={dato}]"))


def _encabezado(html: str) -> dict[str, str]:
    return {
        dato: _dato(html, dato)
        for dato in ("folio", "obra", "estado", "total", "recibido", "facturado", "falta")
    }


def _egresos_que_restan(html: str) -> str | None:
    """El renglón «Egresos que restan» del encabezado, o None si no sale."""
    encabezado = elemento(html, "[data-encabezado]")
    renglon = elementos(encabezado, "[data-egresos-que-restan]")
    return texto(renglon[0]) if renglon else None


# El encabezado.


def test_el_encabezado_dice_folio_obra_estado_y_las_cifras_con_los_egresos_que_restan(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))

    assert _encabezado(html) == {
        "folio": "PE-412",
        "obra": "Residencial Encinos",
        "estado": "Emitido",
        "total": "$23,200.00",
        "recibido": "$18,339.60",
        "facturado": "$12,760.00",
        "falta": "$10,440.00",
    }
    assert _egresos_que_restan(html) == f"Egresos que restan: {MENOS}$1,160.00"


def test_un_cerrado_sin_egresos_que_resten_no_lleva_el_renglon(client, e):
    html = _html(_abrir(client, e.renata, e.pedidos["PE-420"]))

    assert (_dato(html, "estado"), _dato(html, "facturado"), _dato(html, "falta")) == (
        "Cerrado",
        "$9,280.00",
        "$0.00",
    )
    assert _egresos_que_restan(html) is None


def test_la_falta_por_facturar_puede_ser_negativa(client, e):
    html = _html(_abrir(client, e.renata, e.pedidos["PE-423"]))

    assert _dato(html, "falta") == f"{MENOS}$1,160.00"


# La falta por facturar es el total con IVA menos lo facturado del cuadre.


def test_la_falta_resta_los_egresos_que_restan_y_no_es_lo_por_facturar_de_lo_por_pagar(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))

    assert _dato(html, "falta") == "$10,440.00"  # = $23,200.00 - $12,760.00
    # Lo por facturar de lo por pagar no resta NC-12: $23,200.00 - $13,920.00.
    assert "$9,280.00" not in elemento(html, "[data-encabezado]")


def test_el_egreso_que_tambien_acredita_una_por_ligar_no_resta(client, e):
    """NC-15 acredita a BV-1302 (ligada) y a BV-1311 (por ligar): restarlo daría $11,020.00."""
    html = _html(_abrir(client, e.renata, e.pe412))

    assert _dato(html, "falta") == "$10,440.00"
    assert _egresos_que_restan(html) == f"Egresos que restan: {MENOS}$1,160.00"


def test_las_ligadas_que_no_cuentan_no_suman_y_la_retencion_no_baja_el_importe(client, e):
    """BV-1290, cancelada, daría $8,120.00; BV-1298, en USD, tampoco suma; y BV-1301 con su total
    sin la retención ($8,032.50) daría $10,527.50."""
    html = _html(_abrir(client, e.renata, e.pe412))

    assert (_dato(html, "facturado"), _dato(html, "falta")) == ("$12,760.00", "$10,440.00")


def test_con_bv_1301_sustituida_por_una_que_se_ligo_sola_cuenta_una_vez(client, e):
    """Contar las dos daría $2,320.00."""
    e.factura(
        "BV-1321", "8120.00", dia(10, 9), pedido=e.pe412, situacion=LIGADA, sustituye=("BV-1301",)
    )

    html = _html(_abrir(client, e.renata, e.pe412))

    assert _dato(html, "falta") == "$10,440.00"
    bv_1301 = elemento(html, f"[data-ligada={e.facturas['BV-1301'].pk}]")
    assert 'data-marca="sustituida"' in bv_1301
    bv_1321 = elemento(html, f"[data-ligada={e.facturas['BV-1321'].pk}]")
    assert "data-marca" not in bv_1321  # control: la sustituta cuenta


def _candidatas(html: str) -> list[str]:
    """Los folios de las candidatas, en su orden."""
    return [texto(elemento(c, "[data-folio]")) for c in elementos(html, "[data-candidata]")]


def _ligadas(html: str) -> list[str]:
    return [texto(elemento(f, "[data-folio]")) for f in elementos(html, "[data-ligada]")]


def _de(html: str, factura: Comprobante) -> str:
    """El elemento de `factura` entre las candidatas."""
    return elemento(html, f"[data-candidata={factura.pk}]")


def _dentro(html: str, selector: str) -> str | None:
    """El texto del elemento `selector` de `html`, o None si no lo trae."""
    hallados = elementos(html, selector)
    return texto(hallados[0]) if hallados else None


def _marcada(html: str, factura: Comprobante) -> bool:
    return " checked" in etiqueta(_de(html, factura), "[data-casilla]")


def _desplegar(candidata: str) -> str:
    """La dirección de la liga que despliega o pliega la candidata."""
    liga = etiqueta(candidata, "[data-desplegar]")
    return unescape(re.search(r'href="([^"]*)"', liga)[1])


def _seleccion_de(candidata: str) -> dict[str, list[str]]:
    """La selección que lleva la liga que despliega o pliega la candidata."""
    return parse_qs(urlsplit(_desplegar(candidata)).query)


def _conceptos(candidata: str) -> list[tuple[str, ...]]:
    return [
        tuple(texto(celda) for celda in elementos(renglon, "[data-de-concepto]"))
        for renglon in elementos(candidata, "[data-concepto]")
    ]


def _pie(candidata: str) -> dict[str, str]:
    pie = elemento(candidata, "[data-pie]")
    return {
        d: texto(elemento(pie, f"[data-dato={d}]"))
        for d in ("subtotal", "descuento", "iva", "total")
    }


def _sin_casillas_ni_botones(html: str) -> bool:
    contenido = elemento(html, "#contenido")
    return 'type="checkbox"' not in contenido and "<button" not in contenido


CANDIDATAS_DEL_412 = ["BV-1311", "BV-1310", "BV-1314", "BV-1318"]


# Las candidatas.


def test_las_candidatas_son_las_por_ligar_del_proveedor_a_la_empresa(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))

    assert _candidatas(html) == CANDIDATAS_DEL_412


def test_no_salen_canceladas_sustituidas_ni_no_es_de_pedido_ni_de_otro_pedido_empresa_o_proveedor(
    client, e
):
    """Renata ve en la bandeja las de Desarrollos Laguna y las de Materiales Ríos (les emitieron
    pedidos en Residencial Encinos): no salen por ser de otra empresa y de otro proveedor."""
    html = _html(_abrir(client, e.renata, e.pe412))

    candidatas = elemento(html, "[data-candidatas]")
    for folio in ("BV-1312", "BV-1313", "BV-1315", "BV-1316", "BV-1317", "MR-220"):
        assert folio not in candidatas
    assert _candidatas(html) == CANDIDATAS_DEL_412  # control: las cuatro sí salen, BV-1314 también


def test_son_de_cualquier_obra(client, e):
    pe415 = e.pedidos["PE-415"]

    de_hugo = _html(_abrir(client, e.hugo, pe415))

    # Las mismas; el orden es el del PE-415 (BV-1310 se empareja con su tubo a $400.00).
    assert sorted(_candidatas(de_hugo)) == sorted(CANDIDATAS_DEL_412)
    assert "BV-1316" in _ligadas(de_hugo)
    assert "BV-1316" not in elemento(de_hugo, "[data-candidatas]")
    assert _candidatas(_html(_abrir(client, e.renata, e.pe412))) == CANDIDATAS_DEL_412


def test_la_que_se_liga_a_otro_pedido_deja_de_ser_candidata(client, e):
    Comprobante.objects.filter(pk=e.facturas["BV-1311"].pk).update(
        situacion=SituacionDeLaFactura.LIGADA, pedido=e.pedidos["PE-415"]
    )

    html = _html(_abrir(client, e.renata, e.pe412))

    assert _candidatas(html) == ["BV-1310", "BV-1314", "BV-1318"]


# Cada candidata, plegada.


def test_van_de_la_mas_antigua_a_la_mas_reciente_por_su_emision_y_no_por_su_subida(client, e):
    """BV-1310 se subió antes que BV-1311, pero se emitió después."""
    assert _candidatas(_html(_abrir(client, e.renata, e.pe412))) == CANDIDATAS_DEL_412


def test_plegada_dice_folio_fecha_e_importe_sin_estatus_si_es_el_normal_y_sin_conceptos(client, e):
    bv_1311 = _de(_html(_abrir(client, e.renata, e.pe412)), e.facturas["BV-1311"])

    assert (
        _dentro(bv_1311, "[data-folio]"),
        _dentro(bv_1311, "[data-fecha]"),
        _dentro(bv_1311, "[data-importe]"),
    ) == ("BV-1311", "2 Nov 2026", "$6,960.00")
    assert _dentro(bv_1311, "[data-estatus]") is None
    assert _dentro(bv_1311, "[data-cuerpo]") is None
    assert "TUB-PVC-4" not in bv_1311


def test_plegada_dice_su_estatus_si_no_es_el_normal_y_su_moneda(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))

    bv_1310, bv_1318 = _de(html, e.facturas["BV-1310"]), _de(html, e.facturas["BV-1318"])
    assert _dentro(bv_1310, "[data-estatus]") == "Vigente · cancelación: en proceso"
    assert _dentro(bv_1318, "[data-estatus]") == "Sin consultar"
    assert _dentro(bv_1318, "[data-importe]") == "$400.00 USD"


def test_plegada_lleva_el_aviso_del_69b_con_el_texto_de_la_bandeja(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))
    client.force_login(e.renata)
    bandeja = client.get(
        reverse("compras:facturas"),
        {"empresa": e.promotora.pk, "pestana": "por_ligar", "factura": e.facturas["BV-1314"].pk},
    ).content.decode()

    bv_1314 = _de(html, e.facturas["BV-1314"])
    assert _dentro(bv_1314, "[data-69b]") == texto(elemento(bandeja, "[data-69b]"))
    assert "69-B" in _dentro(bv_1314, "[data-69b]")
    assert _dentro(bv_1314, "[data-estatus]") is None
    assert _dentro(_de(html, e.facturas["BV-1311"]), "[data-69b]") is None  # control


# Una candidata desplegada.


def test_desplegada_muestra_sus_conceptos_de_la_factura_y_su_pie(client, e):
    html = _html(_abrir(client, e.renata, e.pe412, desplegada=[e.facturas["BV-1311"]]))

    bv_1311 = _de(html, e.facturas["BV-1311"])
    assert _conceptos(bv_1311) == [
        ("TUB-PVC-4", "TUBO PVC SANIT 4 PULG", "10 pza", "$392.00", "$3,920.00"),
        ("CDO-90-4", "CODO PVC 4 X 90", "30 pza", "$54.00", "$1,620.00"),
        ("PEG-500", "PEGAMENTO PVC 500 ML", "4 pza", "$135.00", "$540.00"),
    ]
    assert _pie(bv_1311) == {
        "subtotal": "$6,080.00",
        "descuento": "$80.00",
        "iva": "$960.00",
        "total": "$6,960.00",
    }


def test_desplegar_una_no_despliega_las_demas(client, e):
    html = _html(_abrir(client, e.renata, e.pe412, desplegada=[e.facturas["BV-1311"]]))

    bv_1310 = _de(html, e.facturas["BV-1310"])
    assert _dentro(bv_1310, "[data-cuerpo]") is None
    assert "$4,000.00" not in bv_1310
    assert "$3,920.00" in _de(html, e.facturas["BV-1311"])  # control


# Las ligadas.


def test_las_ligadas_salen_todas_por_fecha_de_emision_con_su_marca(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))

    assert _ligadas(html) == ["BV-1290", "BV-1301", "BV-1302", "BV-1298"]
    renglones = {
        texto(elemento(f, "[data-folio]")): (
            _dentro(f, "[data-fecha]"),
            _dentro(f, "[data-importe]"),
            [m for m in ("cancelada", "sustituida", "otra_moneda") if f'data-marca="{m}"' in f],
        )
        for f in elementos(html, "[data-ligada]")
    }
    assert renglones == {
        "BV-1290": ("1 Oct 2026", "$2,320.00", ["cancelada"]),
        "BV-1301": ("8 Oct 2026", "$8,120.00", []),
        "BV-1302": ("15 Oct 2026", "$5,800.00", []),
        "BV-1298": ("20 Oct 2026", "$250.00 USD", ["otra_moneda"]),
    }


def test_ninguna_ligada_es_candidata_ni_al_reves(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))

    assert not set(_ligadas(html)) & set(_candidatas(html))
    assert _ligadas(html) and _candidatas(html)  # control: las dos listas traen algo


# La selección en la dirección.


def test_la_marcada_sale_marcada_y_las_demas_sin_marcar(client, e):
    html = _html(_abrir(client, e.renata, e.pe412, marcada=[e.facturas["BV-1310"]]))

    assert {f: _marcada(html, e.facturas[f]) for f in CANDIDATAS_DEL_412} == {
        "BV-1311": False,
        "BV-1310": True,
        "BV-1314": False,
        "BV-1318": False,
    }


def test_la_desplegada_sale_desplegada_y_sin_marcar(client, e):
    html = _html(_abrir(client, e.renata, e.pe412, desplegada=[e.facturas["BV-1311"]]))

    assert len(_conceptos(_de(html, e.facturas["BV-1311"]))) == 3
    assert not _marcada(html, e.facturas["BV-1311"])


def test_desplegar_conserva_las_marcadas_y_no_marca(client, e):
    bv_1310, bv_1311 = e.facturas["BV-1310"], e.facturas["BV-1311"]
    html = _html(_abrir(client, e.renata, e.pe412, marcada=[bv_1310]))

    href = _desplegar(_de(html, bv_1311))
    assert parse_qs(urlsplit(href).query) == {
        "marcada": [str(bv_1310.pk)],
        "desplegada": [str(bv_1311.pk)],
    }
    despues = _html(client.get(href))
    assert len(_conceptos(_de(despues, bv_1311))) == 3
    assert (_marcada(despues, bv_1310), _marcada(despues, bv_1311)) == (True, False)


def test_plegar_la_desplegada_conserva_lo_demas(client, e):
    bv_1310, bv_1311 = e.facturas["BV-1310"], e.facturas["BV-1311"]
    html = _html(
        _abrir(client, e.renata, e.pe412, marcada=[bv_1310], desplegada=[bv_1311, bv_1310])
    )

    assert _seleccion_de(_de(html, bv_1311)) == {
        "marcada": [str(bv_1310.pk)],
        "desplegada": [str(bv_1310.pk)],
    }


@pytest.mark.parametrize("folio", ["BV-1316", "MR-220"])
def test_una_factura_que_no_es_candidata_en_la_seleccion_no_sale(client, e, folio):
    ajena = e.facturas[folio]

    html = _html(_abrir(client, e.renata, e.pe412, marcada=[ajena], desplegada=[ajena]))

    assert folio not in html
    assert f'data-candidata="{ajena.pk}"' not in html
    assert _candidatas(html) == CANDIDATAS_DEL_412


# Quién la usa, quién la ve en solo lectura y quién no.


def test_quien_liga_en_la_obra_tiene_una_casilla_en_cada_candidata(client, e):
    html = _html(_abrir(client, e.renata, e.pe412))

    candidatas = elementos(html, "[data-candidata]")
    assert len(candidatas) == 4
    assert all(len(elementos(c, "[data-casilla]")) == 1 for c in candidatas)


@pytest.mark.parametrize("quien", ["tomas", "marta"])
def test_quien_ve_el_cuadre_la_ve_sin_casillas_ni_botones_con_el_encabezado_y_las_ligadas(
    client, e, quien
):
    html = _html(_abrir(client, getattr(e, quien), e.pe412))

    assert _sin_casillas_ni_botones(html)
    assert _dato(html, "folio") == "PE-412"
    assert _ligadas(html) == ["BV-1290", "BV-1301", "BV-1302", "BV-1298"]
    assert not _sin_casillas_ni_botones(_html(_abrir(client, e.renata, e.pe412)))  # control


def test_el_administrador_sin_rol_ve_las_candidatas_sin_casillas_ni_botones(client, e):
    html = _html(_abrir(client, e.paula, e.pe412))

    assert _candidatas(html) == CANDIDATAS_DEL_412
    assert _sin_casillas_ni_botones(html)


def test_quien_edita_pedidos_sin_ver_costos_recibe_403(client, e):
    assert _abrir(client, e.sergio, e.pe412).status_code == 403


def test_un_pedido_de_una_obra_donde_no_tiene_rol_contesta_404(client, e):
    pe415 = e.pedidos["PE-415"]

    assert _abrir(client, e.hugo, e.pe412).status_code == 404
    assert _abrir(client, e.marta, pe415).status_code == 404
    de_hugo = _html(_abrir(client, e.hugo, pe415))  # control: en su obra, la usa
    assert len(elementos(de_hugo, "[data-casilla]")) == 4


@pytest.mark.parametrize("quien", ["tomas", "marta"])
def test_quien_no_abre_la_bandeja_no_recibe_candidatas(client, e, quien):
    html = _html(_abrir(client, getattr(e, quien), e.pe412))

    for folio in ("BV-1310", "BV-1314", "BV-1318"):
        assert folio not in html
    assert (_dato(html, "folio"), _dato(html, "falta")) == ("PE-412", "$10,440.00")
    bv_1301 = elemento(html, f"[data-ligada={e.facturas['BV-1301'].pk}]")
    assert "BV-1301" in bv_1301
    assert "$8,120.00" in bv_1301
    assert _candidatas(_html(_abrir(client, e.renata, e.pe412))) == CANDIDATAS_DEL_412  # control


def test_ni_con_la_seleccion_en_la_direccion_recibe_candidatas_quien_no_abre_la_bandeja(client, e):
    bv_1310 = e.facturas["BV-1310"]

    html = _html(_abrir(client, e.tomas, e.pe412, marcada=[bv_1310], desplegada=[bv_1310]))

    assert "BV-1310" not in html
    assert "$4,000.00" not in html
    assert _dato(html, "folio") == "PE-412"
    assert "BV-1301" in _ligadas(html)


# Los montos del pedido, solo a quien ve costos en su obra.

MONTOS_DEL_412 = ("23200.00", "18339.60", "12760.00", "10440.00")


def test_los_montos_del_pedido_no_le_llegan_al_administrador_sin_rol(client, e):
    de_renata = _abrir(client, e.renata, e.pe412)
    de_paula = _abrir(client, e.paula, e.pe412)

    for monto in MONTOS_DEL_412:
        assert muestra_monto(de_renata.content.decode(), monto)
        assert not muestra_monto(de_paula.content.decode(), monto)
    assert "Egresos que restan" not in de_paula.content.decode()


def test_el_administrador_sin_rol_ve_las_facturas_con_sus_importes_y_sus_conceptos(client, e):
    html = _html(_abrir(client, e.paula, e.pe412, desplegada=[e.facturas["BV-1311"]]))

    for monto in ("6960.00", "8120.00", "3920.00", "6080.00"):
        assert muestra_monto(html, monto)


@pytest.mark.parametrize("quien", ["tomas", "marta"])
def test_quien_ve_costos_en_la_obra_recibe_la_falta_por_facturar(client, e, quien):
    assert muestra_monto(_html(_abrir(client, getattr(e, quien), e.pe412)), "10440.00")


# Consultas fijas.


def _consultas(client, url: str) -> int:
    with CaptureQueriesContext(connection) as consultas:
        assert client.get(url).status_code == 200
    return len(consultas)


def _candidatas_de_mas(e, desde: int, hasta: int) -> None:
    for n in range(desde, hasta):
        e.factura(f"BV-{2000 + n}", "1160.00", dia(11, 10), conceptos=BV_1311[:1])


def test_pintar_no_crece_con_las_candidatas_ni_sus_conceptos(client, e):
    muchos = tuple(Concepto(f"PZA-{n}", f"PIEZA {n}", "1", "pza", "10.00") for n in range(27))
    e.factura("BV-1999", "313.20", dia(11, 9), conceptos=muchos)
    _candidatas_de_mas(e, 0, 5)  # con las 4 y la de 27 conceptos, 10
    client.force_login(e.renata)

    def todas_desplegadas() -> str:
        pks = [f.pk for f in facturas_por_ligar()]
        return _url(e.pe412.pk, desplegada=pks)

    def facturas_por_ligar():
        return Comprobante.objects.filter(situacion=SituacionDeLaFactura.POR_LIGAR)

    con_10 = _consultas(client, todas_desplegadas())
    _candidatas_de_mas(e, 5, 55)
    con_60 = _consultas(client, todas_desplegadas())

    assert len(_candidatas(_html(client.get(todas_desplegadas())))) == 60
    assert con_60 == con_10


def test_pintar_no_crece_con_las_ligadas(client, e):
    pe420 = e.pedidos["PE-420"]
    e.factura("BV-1281", "116.00", dia(9, 21), pedido=pe420, situacion=LIGADA)
    client.force_login(e.renata)
    con_2 = _consultas(client, _url(pe420.pk))
    for n in range(6):
        e.factura(f"BV-{1290 + 50 + n}", "116.00", dia(9, 22), pedido=pe420, situacion=LIGADA)
    con_8 = _consultas(client, _url(pe420.pk))

    assert len(_ligadas(_html(client.get(_url(pe420.pk))))) == 8
    assert con_8 == con_2
