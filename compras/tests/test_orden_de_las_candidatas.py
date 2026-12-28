"""El orden de las facturas por ligar del pedido elegido en «Pedidos por facturar» por sus pesos
emparejados (spec #129, ticket #142). Desde el ticket #161 de la spec #150 van en una sola lista,
sin el grupo «No se parecen a ninguna línea» ni el resumen de la fila
(`facturas.en_el_orden_del_pedido`).

Los datos comunes del ticket: Edificadora Cumbre (PE) le pidió el PE-412 a Tubos y Conexiones
Vértice en Los Olmos, emitido el 1 Dic 2026, sin ligadas ni egresos, con cinco líneas sin SKU (los
artículos de la bolsa de `compras.tests.facturas_con_conceptos`, cada uno su línea):

| L1 | Tubo PVC sanitario 4 pulg | 10 tramo  | $180.00 | $1,800.00  |
| L2 | Codo PVC 90° 4 pulg       | 40 pz     | $50.00  | $2,000.00  |
| L3 | Cemento gris 50 kg        | 100 bulto | $230.00 | $23,000.00 |
| L4 | Alambre recocido          | 50 kg     | $36.00  | $1,800.00  |
| L5 | Pegamento PVC 1 L         | 12 pz     | $100.00 | $1,200.00  |

Total con IVA $34,568.00, que es su falta por facturar. Las candidatas (`CANDIDATAS`) son facturas
por ligar de Tubos y Conexiones Vértice a Edificadora Cumbre, al 16 %, cada una creada solo en los
casos que la nombran. Marta liga en Los Olmos (el rol «compras»); Inés es administradora, sin rol en
ninguna obra.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from compras import comparacion_por_linea, cuadre, facturas
from compras.models import Comprobante, Pedido, Proveedor
from compras.tests.facturas_con_conceptos import (
    RFC_DEL_PROVEEDOR,
    Concepto,
    Escenario,
    Linea,
    en_la_app,
)
from compras.tests.ligar_en_facturas import pestana_del_pedido
from obras.tests.utiles import asignar, crear_administrador
from tests.elementos import elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db

L1 = Linea("Tubo PVC sanitario 4 pulg", "10", "tramo", "180.00")
L2 = Linea("Codo PVC 90° 4 pulg", "40", "pz", "50.00")
L3 = Linea("Cemento gris 50 kg", "100", "bulto", "230.00")
L4 = Linea("Alambre recocido", "50", "kg", "36.00")
L5 = Linea("Pegamento PVC 1 L", "12", "pz", "100.00")

CODOS = Concepto('Codo 90 4"', "40", "50.00", "pz", "H87")


def _flete(precio: str) -> Concepto:
    return Concepto("Flete", "1", precio, "servicio", "E48")


def _en_noviembre(dia: int, hora: int = 10) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime(2026, 11, dia, hora))


# Cada candidata: el día de diciembre en que se emitió y sus conceptos de la factura.
CANDIDATAS = {
    "BV-1301": (2, [Concepto('Tubo PVC 4"', "500", "180.00", "tramo", "XTU")]),
    "BV-1302": (3, [CODOS]),
    "BV-1303": (4, [CODOS, _flete("5000.00")]),
    "BV-1304": (5, [CODOS, _flete("6000.00")]),
    "BV-1305": (6, [Concepto("Alambre recocido negro", "50", "38.00", "kg", "KGM")]),
    "BV-1306": (7, [Concepto("Material varios", "1", "1800.00", "lote", "XLT")]),
    "BV-1307": (8, [Concepto("Anticipo", "1", "5000.00", "", "ACT", clave="84111506")]),
    "BV-1308": (9, [Concepto('Llave de paso 1/2"', "3", "145.00", "pz", "H87")]),
    "BV-1309": (10, [Concepto("Cinta teflón", "2", "28.00", "rollo", "XRO")]),
    "BV-1312": (12, [Concepto("Materiales según pedido", "1", "29800.00", "lote", "XLT")]),
    "BV-1313": (
        13,
        [
            Concepto('Tubo PVC 4"', "10", "180.00", "tramo", "XTU"),
            CODOS,
            Concepto("Pegamento PVC", "12", "96.00", "pz", "H87"),
            _flete("3000.00"),
        ],
    ),
    "BV-1340": (11, [Concepto('Codo 90 4"', "40", "3.00", "pz", "H87")]),
    "BV-1314": (2, [CODOS]),
    "BV-1315": (14, [Concepto("Cemento gris", "17", "230.00", "bulto", "XBG")]),
}
DE_LOS_DATOS_COMUNES = [
    "BV-1301",
    "BV-1302",
    "BV-1303",
    "BV-1304",
    "BV-1305",
    "BV-1306",
    "BV-1307",
    "BV-1308",
    "BV-1309",
    "BV-1312",
    "BV-1313",
    "BV-1340",
]
EN_USD = {"BV-1340"}


class Datos:
    def __init__(self, e: Escenario):
        self.e = e
        Proveedor.objects.filter(pk=e.proveedor.pk).update(
            rfc=RFC_DEL_PROVEEDOR, validado_en=timezone.now(), validado_por=e.admin
        )
        self.pe412 = e.pedido(L1, L2, L3, L4, L5)
        Pedido.objects.filter(pk=self.pe412.pk).update(numero=412, emitido_en=en_la_app(1))
        self.pe412.refresh_from_db()
        self.marta = e.compras
        self.ines = crear_administrador("ines")
        self.facturas: dict[str, Comprobante] = {}

    def __getitem__(self, folio: str) -> Comprobante:
        return self.facturas[folio]

    def factura(self, folio: str, *, emitida=None, subida=None) -> Comprobante:
        dia, conceptos = CANDIDATAS[folio]
        self.facturas[folio] = self.e.factura(
            folio,
            *conceptos,
            emitida=emitida or en_la_app(dia),
            subida=subida,
            moneda="USD" if folio in EN_USD else "MXN",
        )
        if folio == "BV-1304":  # NC-14, de $2,320.00, la acredita solo a ella
            self.facturas["NC-14"] = self.e.egreso("NC-14", "2000.00", self.facturas[folio])
        return self.facturas[folio]

    def con(self, *folios: str) -> None:
        for folio in folios:
            self.factura(folio)

    def todas(self) -> None:
        self.con(*DE_LOS_DATOS_COMUNES)

    def con_bv1290_ligada(self) -> None:
        """BV-1290 (30 Nov), 40 pz de codo a $50.00, ligada al PE-412: L2 queda cubierta."""
        bv1290 = self.e.factura("BV-1290", CODOS, emitida=_en_noviembre(30))
        self.e.ligar(bv1290, self.pe412, el=en_la_app(1, 12))


@pytest.fixture
def d(archivos_en_memoria):
    return Datos(Escenario(archivos_en_memoria))


def _pagina(client, quien, d: Datos, *, marcadas=(), desplegadas=()) -> str:
    """«Pedidos por facturar» con el PE-412 elegido, que abre `quien`."""
    client.force_login(quien)
    seleccion = [("marcada", d[f].pk) for f in marcadas] + [
        ("desplegada", d[f].pk) for f in desplegadas
    ]
    respuesta = client.get(pestana_del_pedido(d.pe412, seleccion))
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def _folios(html: str) -> list[str]:
    return [texto(elemento(c, "[data-folio]")) for c in elementos(html, "[data-candidata]")]


def _orden(html: str) -> list[str]:
    """Las facturas por ligar en el orden de la pestaña, en una sola lista."""
    return _folios(elemento(html, "[data-facturas-por-ligar]"))


def _fila(html: str, factura: Comprobante) -> str:
    return elemento(elemento(html, f"[data-candidata={factura.pk}]"), "[data-fila]")


def _marcada(html: str, factura: Comprobante) -> bool:
    return " checked" in etiqueta(_fila(html, factura), "[data-casilla]")


def _pesos(d: Datos) -> dict[str, D]:
    """Los pesos emparejados de cada candidata en pesos, comparada sola contra las ligadas, con
    los que la ordena `facturas.en_el_orden_del_pedido`."""
    en_pesos = [f for f in facturas.candidatas(d.marta, d.pe412) if f.moneda == cuadre.PESOS]
    comparaciones = comparacion_por_linea.de_varios(
        [(d.pe412, [f]) for f in en_pesos], ve_costos=True
    )
    return {
        f.folio_mostrado: comparacion.factura(f.pk).cifra_de_orden
        for f, comparacion in zip(en_pesos, comparaciones, strict=True)
    }


ORDEN_COMPLETO = [
    "BV-1312",
    "BV-1313",
    "BV-1303",
    "BV-1304",
    "BV-1302",
    "BV-1305",
    "BV-1301",
    "BV-1307",
    "BV-1306",
    "BV-1308",
    "BV-1309",
    "BV-1340",
]
# A quien no ve costos solo se le empareja por SKU y por cantidad, y cada grupo va de la más
# antigua a la más reciente, sin los pesos emparejados (ADR 0034, enmienda del 2026-12-21): se le
# parecen los codos (L2), el alambre (L4), el anticipo y los 10 tubos de BV-1313 (L1); los 500
# tubos de BV-1301, el lote de BV-1306 y el de BV-1312, sin desglose a quien ve costos, no.
ORDEN_DE_INES = [
    "BV-1302",
    "BV-1303",
    "BV-1304",
    "BV-1305",
    "BV-1307",
    "BV-1313",
    "BV-1301",
    "BV-1306",
    "BV-1308",
    "BV-1309",
    "BV-1312",
    "BV-1340",
]


# Primero, los pesos emparejados, de mayor a menor, con tope en lo que le queda a cada línea.


def test_los_500_tubos_cuentan_lo_que_le_queda_a_su_linea_y_no_su_importe(client, d):
    d.con("BV-1301", "BV-1302")

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1302", "BV-1301"]
    assert _pesos(d) == {"BV-1301": D("1800.00"), "BV-1302": D("2000.00")}


def test_la_pareja_por_cantidad_cuenta_y_el_empate_y_el_anticipo_cuentan_cero(client, d):
    """BV-1307 ($28,768.00) y BV-1306 ($32,480.00) están más cerca de la falta que BV-1305."""
    d.con("BV-1305", "BV-1306", "BV-1307")

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1305", "BV-1307", "BV-1306"]
    assert _pesos(d) == {"BV-1305": D("1800.00"), "BV-1306": D(0), "BV-1307": D(0)}


def test_el_concepto_sin_desglose_cuenta_su_importe(client, d):
    d.con("BV-1313", "BV-1312")

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1312", "BV-1313"]
    assert _pesos(d) == {"BV-1312": D("29800.00"), "BV-1313": D("4952.00")}


def test_cuenta_la_pareja_por_cantidad_dentro_de_una_factura_de_varios_conceptos(client, d):
    """Sin los $1,152.00 del pegamento, BV-1313 tendría $3,800.00 y BV-1315 ($3,910.00) iría
    primero."""
    d.con("BV-1315", "BV-1313")

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1313", "BV-1315"]
    assert _pesos(d) == {"BV-1313": D("4952.00"), "BV-1315": D("3910.00")}


def test_el_tope_es_lo_que_le_queda_a_la_linea_con_algo_ya_facturado(client, d):
    d.con_bv1290_ligada()
    d.con("BV-1302", "BV-1305")

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1305", "BV-1302"]
    assert _pesos(d) == {"BV-1302": D(0), "BV-1305": D("1800.00")}


# A los mismos pesos, la de menor distancia a la falta por facturar; a la misma, la más antigua.


def test_a_los_mismos_pesos_va_primero_la_mas_cercana_contando_el_egreso_de_ella_sola(client, d):
    """BV-1304 queda a $27,608.00 con NC-14; sin él, a $25,288.00, y quedaría primero."""
    d.con("BV-1302", "BV-1303", "BV-1304")

    html = _pagina(client, d.marta, d)

    assert _orden(html) == ["BV-1303", "BV-1304", "BV-1302"]
    assert facturas.cercanias(d.pe412, [d["BV-1304"]]) == {d["BV-1304"].pk: D("27608.00")}


def test_sin_el_egreso_la_que_queda_mas_cerca_va_primero(client, d):
    """El control del anterior: sin NC-14, BV-1304 ($25,288.00) va antes que BV-1303."""
    d.con("BV-1302", "BV-1303", "BV-1304")
    d["NC-14"].delete()

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1304", "BV-1303", "BV-1302"]


def test_a_los_mismos_pesos_la_mas_cercana_va_antes_aunque_sea_mas_reciente(client, d):
    d.con("BV-1301", "BV-1305")

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1305", "BV-1301"]


def _con_bv1314(d: Datos, **bv1314) -> list[str]:
    """Los datos comunes con BV-1314, lo mismo que BV-1302 ($2,320.00), y el orden de Marta
    de las de $2,000.00."""
    d.todas()
    d.factura("BV-1314", **bv1314)
    return ["BV-1303", "BV-1304"]


def test_a_la_misma_distancia_va_primero_la_emitida_antes_aunque_se_subiera_despues(client, d):
    antes = _con_bv1314(d, emitida=en_la_app(2))

    orden = _orden(_pagina(client, d.marta, d))

    assert orden[2:7] == [*antes, "BV-1314", "BV-1302", "BV-1305"]


def test_a_la_misma_distancia_la_emitida_despues_va_despues(client, d):
    antes = _con_bv1314(d, emitida=en_la_app(4))

    orden = _orden(_pagina(client, d.marta, d))

    assert orden[2:7] == [*antes, "BV-1302", "BV-1314", "BV-1305"]


@pytest.mark.parametrize(
    "subida_de_bv1314, orden",
    [
        (en_la_app(14), ["BV-1314", "BV-1302"]),
        (en_la_app(16), ["BV-1302", "BV-1314"]),
        (en_la_app(15), ["BV-1302", "BV-1314"]),  # a la misma subida, la de pk menor
    ],
)
def test_a_la_misma_emision_va_primero_la_subida_antes_y_luego_la_de_pk_menor(
    client, d, subida_de_bv1314, orden
):
    d.todas()
    Comprobante.objects.filter(pk=d["BV-1302"].pk).update(subido_en=en_la_app(15))
    d.factura("BV-1314", emitida=en_la_app(3), subida=subida_de_bv1314)

    assert _orden(_pagina(client, d.marta, d))[4:6] == orden
    # La misma regla, antes de los tramos: lo que leen la pantalla y la respuesta parcial
    # (`facturas.candidatas`) y las vistas que vuelven con la selección
    # (`candidatas_sin_conceptos`), que así ordenan los pares de su dirección.
    for leer in (facturas.candidatas, facturas.candidatas_sin_conceptos):
        leidas = [f.folio_mostrado for f in leer(d.marta, d.pe412)]
        assert [folio for folio in leidas if folio in orden] == orden
        assert leidas[-1] == "BV-1340"  # la de otra moneda, al final


# El orden completo: las que se parecen, las que no y las de otra moneda al final.


def test_el_orden_completo(client, d):
    d.todas()

    assert _orden(_pagina(client, d.marta, d)) == ORDEN_COMPLETO


def test_las_de_cero_pesos_que_se_parecen_van_antes_de_las_que_no_se_parecen(client, d):
    d.todas()

    orden = _orden(_pagina(client, d.marta, d))

    assert orden[7:11] == ["BV-1307", "BV-1306", "BV-1308", "BV-1309"]
    assert (_pesos(d)["BV-1306"], _pesos(d)["BV-1307"]) == (D(0), D(0))


def test_sin_bv1309_bv1308_va_sola_antes_de_la_de_otra_moneda(client, d):
    d.con(*(f for f in DE_LOS_DATOS_COMUNES if f != "BV-1309"))

    assert _orden(_pagina(client, d.marta, d))[9:] == ["BV-1308", "BV-1340"]


def test_sin_bv1308_ni_bv1309_la_de_otra_moneda_sigue_a_las_de_cero_pesos(client, d):
    d.con(*(f for f in DE_LOS_DATOS_COMUNES if f not in ("BV-1308", "BV-1309")))

    assert _orden(_pagina(client, d.marta, d))[8:] == ["BV-1306", "BV-1340"]


def test_la_de_otra_moneda_no_se_compara(client, d):
    d.todas()

    html = _pagina(client, d.marta, d)

    fila = _fila(html, d["BV-1340"])
    assert texto(elemento(fila, "[data-otra-moneda]")) == "en otra moneda: no se suma ni se compara"
    assert not elementos(_fila(html, d["BV-1302"]), "[data-otra-moneda]")  # control
    assert "BV-1340" not in _pesos(d)


# La factura repetida se queda en la lista, entre las que se parecen.


def test_la_factura_repetida_se_queda_en_la_lista(client, d):
    d.con_bv1290_ligada()
    d.con("BV-1302", "BV-1305", "BV-1308")

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1305", "BV-1302", "BV-1308"]
    assert facturas.cercanias(d.pe412, [d["BV-1302"]]) == {d["BV-1302"].pk: D("29928.00")}


def test_sin_la_ligada_la_repetida_sube_al_primer_lugar(client, d):
    d.con("BV-1302", "BV-1305", "BV-1308")

    assert _orden(_pagina(client, d.marta, d)) == ["BV-1302", "BV-1305", "BV-1308"]


# La administradora sin rol: por SKU y cantidad y por antigüedad, sin los pesos ni la distancia.


def test_la_administradora_sin_rol_ve_el_orden_por_antiguedad(client, d):
    d.todas()

    assert _orden(_pagina(client, d.ines, d)) == ORDEN_DE_INES


def test_quien_liga_ve_en_la_misma_pantalla_el_orden_con_la_distancia(client, d):
    d.todas()

    de_marta = _orden(_pagina(client, d.marta, d))

    assert de_marta == ORDEN_COMPLETO
    assert de_marta != ORDEN_DE_INES


def test_sin_parecerse_la_administradora_ve_la_mas_antigua_y_quien_liga_la_mas_cercana(client, d):
    d.con(*(f for f in DE_LOS_DATOS_COMUNES if f != "BV-1309"))
    d.factura("BV-1309", emitida=en_la_app(1))

    assert _orden(_pagina(client, d.ines, d))[6:11] == [
        "BV-1309",
        "BV-1301",
        "BV-1306",
        "BV-1308",
        "BV-1312",
    ]
    assert _orden(_pagina(client, d.marta, d))[9:11] == ["BV-1308", "BV-1309"]


def test_la_administradora_ve_los_importes(client, d):
    d.todas()

    html = _pagina(client, d.ines, d)

    assert "$9,224.32" in texto(elemento(_fila(html, d["BV-1313"]), "[data-importe]"))


def test_la_administradora_ve_la_repetida_en_la_lista(client, d):
    d.con_bv1290_ligada()
    d.con("BV-1302", "BV-1305", "BV-1308")

    assert _orden(_pagina(client, d.ines, d)) == ["BV-1305", "BV-1302", "BV-1308"]


def test_la_administradora_que_ademas_liga_en_la_obra_ve_el_orden_con_la_distancia(client, d):
    d.todas()
    asignar(d.ines, "compras", d.e.obra)

    html = _pagina(client, d.ines, d)

    assert _orden(html) == ORDEN_COMPLETO


# Las de otra moneda van después de las que no se parecen.


def test_la_de_otra_moneda_va_despues_de_las_que_no_se_parecen_aunque_sus_codos_se_parezcan(
    client, d
):
    d.todas()

    orden = _orden(_pagina(client, d.marta, d))

    assert orden[-3:] == ["BV-1308", "BV-1309", "BV-1340"]


def test_marcada_la_de_otra_moneda_sigue_al_final(client, d):
    d.todas()

    html = _pagina(client, d.marta, d, marcadas=["BV-1340"])

    assert _orden(html) == ORDEN_COMPLETO
    assert _marcada(html, d["BV-1340"])


def test_las_de_otra_moneda_van_de_la_mas_antigua_a_la_mas_reciente(client, d):
    d.todas()
    d.e.factura("BV-1341", Concepto("Codo", "10", "3.00", "pz"), emitida=en_la_app(9), moneda="USD")
    d.e.factura(
        "BV-1342", Concepto("Codo", "20", "3.00", "pz"), emitida=en_la_app(12), moneda="USD"
    )

    assert _orden(_pagina(client, d.marta, d))[-3:] == ["BV-1341", "BV-1340", "BV-1342"]


# Una fecha de emisión anterior a la del pedido no mueve ni marca la candidata.


@pytest.mark.parametrize("emitida", [_en_noviembre(25), en_la_app(13)])
def test_una_emitida_antes_que_el_pedido_queda_en_su_lugar(client, d, emitida):
    d.con(*(f for f in DE_LOS_DATOS_COMUNES if f != "BV-1313"))
    d.factura("BV-1313", emitida=emitida)

    html = _pagina(client, d.marta, d)

    assert _orden(html) == ORDEN_COMPLETO
    assert "pedido" not in texto(_fila(html, d["BV-1313"]))


# El orden no cambia al marcar.


def test_marcar_no_mueve_ninguna_fila(client, d):
    d.todas()

    sin_marcar = _pagina(client, d.marta, d)
    con_bv1302 = _pagina(client, d.marta, d, marcadas=["BV-1302"])

    assert _orden(con_bv1302) == _orden(sin_marcar) == ORDEN_COMPLETO
    assert _marcada(con_bv1302, d["BV-1302"])  # control: la marcada sí llegó


def test_marcada_entre_las_que_no_se_parecen_sigue_en_su_lugar(client, d):
    d.todas()

    html = _pagina(client, d.marta, d, marcadas=["BV-1308"])

    assert _orden(html) == ORDEN_COMPLETO


# El número de consultas no crece con las candidatas.


def _muchas(d: Datos, se_parecen: int, no_se_parecen: int) -> None:
    """Más candidatas: las que se parecen, codos a $50.00 (los de L2); las que no, llaves de paso,
    cada una a otro precio."""
    hechas = Comprobante.objects.count()
    for n in range(se_parecen):
        d.e.factura(f"BV-{5000 + hechas + n}", Concepto("Codo", f"{n + 1}", "50.00", "pz"))
    for n in range(no_se_parecen):
        d.e.factura(
            f"BV-{6000 + hechas + n}",
            Concepto("Llave de paso", "1", f"{900 + hechas + n}.00", "pz"),
        )


def _consultas(client, quien, d: Datos) -> int:
    client.force_login(quien)
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(pestana_del_pedido(d.pe412))
    assert respuesta.status_code == 200
    return len(consultas)


@pytest.mark.parametrize("quien", ["marta", "ines"])
def test_ordenar_no_crece_con_las_candidatas(client, d, quien):
    """10 candidatas (4 que se parecen, 5 que no y 1 en USD) y luego 60 (29, 30 y 1)."""
    quien = getattr(d, quien)
    d.factura("BV-1340")
    _muchas(d, 4, 5)
    con_10 = _consultas(client, quien, d)
    _muchas(d, 25, 25)
    con_60 = _consultas(client, quien, d)

    html = _pagina(client, quien, d)
    assert len(_orden(html)) == 60
    assert _orden(html)[-1] == "BV-1340"
    assert con_60 == con_10
