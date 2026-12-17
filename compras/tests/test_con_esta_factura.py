"""La leyenda «Con esta factura» de cada candidata en pesos y el orden por cercanía a la falta por
facturar, en la pantalla «Ligar facturas al pedido» (ticket #135 de la spec #129).

Los datos son los del ticket: Constructora Ejemplar, las obras Sur y Norte, y los pedidos PE-412 y
PE-418 de Materiales Prueba, PE-415 de Ferretería Muestra y PE-419 de Aceros Ficticios. Ana liga
en Sur; Carla ve ahí el cuadre sin ligar; Rubén es administrador sin rol en ninguna obra; Lidia es
administradora con el rol Dirección en Sur."""

from dataclasses import dataclass

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from compras import empresas, proveedores
from compras.models import Proveedor, TipoDeComprobante
from compras.tests.ligar_al_pedido import CANCELADA, LIGADA, Escenario, dia
from cuentas.acciones import Accion
from cuentas.tests.montos import MENOS
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

CEJ = "EJE000101AA1"
MPR = "MPR000202BB2"
FMU = "FMU000303CC3"
AFI = "AFI000404DD4"
EGRESO = TipoDeComprobante.EGRESO


@dataclass
class Datos:
    e: Escenario
    sur: object
    norte: object
    ana: object  # liga en Sur
    carla: object  # ve el cuadre en Sur: ve pedidos y costos, no edita pedidos
    ruben: object  # administrador, sin rol en ninguna obra
    lidia: object  # administradora con el rol Dirección en Sur

    def factura(self, folio, importe, emitida, *, emisor=MPR, **kwargs):
        return self.e.factura(folio, importe, emitida, emisor=emisor, **kwargs)

    def egreso(self, folio, importe, acredita, *, emisor=MPR, **kwargs):
        return self.e.factura(
            folio, importe, dia(12, 11), emisor=emisor, tipo=EGRESO, acredita=acredita, **kwargs
        )

    def __getitem__(self, folio):
        return self.e.facturas[folio]

    def pedido(self, folio):
        return self.e.pedidos[folio]


def _validado(admin, nombre: str, rfc: str) -> Proveedor:
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor


@pytest.fixture
def base() -> Datos:
    """Los datos comunes sin las candidatas del PE-412: sus ligadas, PE-418, PE-415 con sus
    candidatas y PE-419 con la suya."""
    admin = crear_administrador("admin-del-135")
    cej = empresas.dar_de_alta(admin, "Constructora Ejemplar", clave="CEJ", rfc=CEJ)
    sur, norte = crear_obra("Sur"), crear_obra("Norte")
    materiales, ferreteria, aceros = (
        _validado(admin, nombre, rfc)
        for nombre, rfc in (
            ("Materiales Prueba", MPR),
            ("Ferretería Muestra", FMU),
            ("Aceros Ficticios", AFI),
        )
    )
    e = Escenario(admin, cej, None, sur, norte, None, materiales, None)
    d = Datos(
        e,
        sur,
        norte,
        ana=con_rol(admin, crear_usuario("ana"), sur, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS),
        carla=con_rol(admin, crear_usuario("carla"), sur, Accion.VER_PEDIDOS, Accion.VER_COSTOS),
        ruben=crear_administrador("ruben"),
        lidia=con_rol(
            admin,
            crear_administrador("lidia"),
            sur,
            Accion.VER_PEDIDOS,
            Accion.AUTORIZAR_PEDIDOS,
            Accion.VER_COSTOS,
        ),
    )
    pe412 = e.pedido("PE-412", sur, (("Varilla corrugada 3/8", "100", "200.00"),))
    d.factura("BV-1301", "8120.00", dia(11, 3), pedido=pe412, situacion=LIGADA)
    d.factura("BV-1302", "5800.00", dia(11, 10), pedido=pe412, situacion=LIGADA)
    d.egreso("NC-7", "1160.00", ("BV-1301",))
    pe418 = e.pedido("PE-418", norte, (("Alambre recocido", "10", "200.00"),))
    d.factura("BV-1290", "2320.00", dia(11, 1), pedido=pe418, situacion=LIGADA)

    e.pedido("PE-415", sur, (("Tornillería surtida", "1", "17241.38"),), proveedor=ferreteria)
    d.factura("FM-0201", "11600.00", dia(12, 1), emisor=FMU)
    d.factura("FM-0202", "8400.00", dia(12, 2), emisor=FMU)
    d.egreso("NC-9", "1160.00", ("FM-0201", "FM-0202"), emisor=FMU)

    pe419 = e.pedido("PE-419", sur, (("Ángulo de acero", "10", "500.00"),), proveedor=aceros)
    d.factura("AF-0501", "6380.00", dia(11, 5), emisor=AFI, pedido=pe419, situacion=LIGADA)
    d.factura("AF-0510", "1160.00", dia(12, 1), emisor=AFI)
    return d


@pytest.fixture
def d(base) -> Datos:
    """Los datos comunes, con las candidatas del PE-412."""
    base.factura("BV-1310", "11600.00", dia(12, 1))
    base.egreso("NC-12", "1160.00", ("BV-1310",))
    base.factura("BV-1352", "11000.00", dia(12, 2))
    base.factura("BV-1350", "10000.00", dia(12, 5))  # se sube antes que BV-1351
    base.factura("BV-1351", "10880.00", dia(12, 3))
    base.factura("BV-1353", "5000.00", dia(12, 4))
    base.factura("BV-1311", "11600.00", dia(12, 6), retenido="400.00")
    base.factura("BV-1315", "6960.00", dia(12, 7))
    base.egreso("NC-15", "1160.00", ("BV-1315",))
    base.egreso("NC-16", "580.00", ("BV-1315",), sustituye=("NC-15",))
    base.factura("BV-1313", "4640.00", dia(12, 8))
    base.egreso("NC-13", "464.00", ("BV-1313",), sat=CANCELADA)
    base.factura("BV-1312", "3480.00", dia(12, 9))
    base.egreso("NC-17", "580.00", ("BV-1302", "BV-1312"))
    base.factura("BV-1314", "2320.00", dia(12, 10))
    base.egreso("NC-14", "50.00", ("BV-1314",), moneda="USD")
    base.factura("BV-1316", "500.00", dia(11, 30), moneda="USD")
    return base


def _abrir(client, quien, pedido, **seleccion):
    client.force_login(quien)
    return client.get(reverse("compras:ligar_facturas", args=[pedido.pk]), seleccion)


def _html(respuesta) -> str:
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def _pagina(client, quien, d: Datos, folio: str = "PE-412", **seleccion) -> str:
    return _html(_abrir(client, quien, d.pedido(folio), **seleccion))


def _candidatas(html: str) -> list[str]:
    """Los folios de las candidatas, en su orden."""
    return [texto(elemento(c, "[data-folio]")) for c in elementos(html, "[data-candidata]")]


def _fila(html: str, factura) -> str:
    """La fila de `factura` entre las candidatas: lo que sale plegada y desplegada."""
    return elemento(elemento(html, f"[data-candidata={factura.pk}]"), "[data-fila]")


def _dentro(html: str, selector: str) -> str | None:
    hallados = elementos(html, selector)
    return texto(hallados[0]) if hallados else None


def _leyenda(html: str, factura) -> str | None:
    """La leyenda «Con esta factura» de la fila de `factura`, o None si no la lleva."""
    return _dentro(_fila(html, factura), "[data-ajuste]")


def _egresos(html: str, factura) -> str | None:
    """Los egresos que empezarían a restar con `factura` sola, como los nombra su fila."""
    return _dentro(_fila(html, factura), "[data-egresos-con-esta]")


def _incompletos(html: str, factura) -> list[str]:
    """Los egresos que empezarían a restar si se ligaran también otras, como los nombra su fila."""
    return [texto(x) for x in elementos(_fila(html, factura), "[data-egreso-incompleto]")]


# Cada candidata en pesos dice «igual», «parcial: faltarían $X» o «rebasa por $X».


def test_cada_candidata_dice_como_quedaria_la_falta_por_facturar(client, d):
    html = _pagina(client, d.ana, d)

    assert {f: _leyenda(html, d[f]) for f in ("BV-1350", "BV-1351", "BV-1352", "BV-1353")} == {
        "BV-1350": "parcial: faltarían $440.00",
        "BV-1351": "rebasa por $440.00",
        "BV-1352": "rebasa por $560.00",
        "BV-1353": "parcial: faltarían $5,440.00",
    }


def test_la_leyenda_dice_lo_mismo_plegada_y_desplegada(client, d):
    bv_1350 = d["BV-1350"]
    plegada = _pagina(client, d.ana, d)
    desplegada = _pagina(client, d.ana, d, desplegada=[bv_1350.pk])

    assert elementos(elemento(desplegada, f"[data-candidata={bv_1350.pk}]"), "[data-cuerpo]")
    assert _leyenda(plegada, bv_1350) == _leyenda(desplegada, bv_1350)
    assert _leyenda(desplegada, bv_1350) == "parcial: faltarían $440.00"


@pytest.mark.parametrize(
    ("importe", "leyenda"),
    [
        ("10441.00", "igual"),
        ("10441.01", "rebasa por $1.01"),
        ("10439.00", "igual"),
        ("10438.99", "parcial: faltarían $1.01"),
        ("9440.00", "parcial: faltarían $1,000.00"),
    ],
)
def test_a_un_peso_o_menos_de_la_falta_dice_igual(client, base, importe, leyenda):
    bv_1360 = base.factura("BV-1360", importe, dia(12, 1))

    html = _pagina(client, base.ana, base)

    assert _candidatas(html) == ["BV-1360"]
    assert _leyenda(html, bv_1360) == leyenda


def test_con_retencion_cuenta_su_importe_con_iva_y_no_su_total(client, d):
    """Con su total, $11,200.00, diría «rebasa por $760.00»."""
    assert _leyenda(_pagina(client, d.ana, d), d["BV-1311"]) == "rebasa por $1,160.00"


def test_con_la_falta_negativa_rebasa_por_lo_que_ya_rebasaba_mas_la_factura(client, d):
    assert _leyenda(_pagina(client, d.ana, d, "PE-419"), d["AF-0510"]) == "rebasa por $1,740.00"


def test_la_de_otra_moneda_no_lleva_leyenda_y_va_despues_de_las_de_pesos(client, d):
    html = _pagina(client, d.ana, d)

    fila = _fila(html, d["BV-1316"])
    assert _leyenda(html, d["BV-1316"]) is None
    for palabra in ("igual", "parcial", "rebasa"):
        assert palabra not in texto(fila)
    assert _candidatas(html)[-1] == "BV-1316"
    assert _leyenda(html, d["BV-1310"]) == "igual"  # control


# La cifra cuenta los egresos que empezarían a restar con la candidata sola, y la fila los nombra.


def test_cuenta_y_nombra_el_egreso_que_solo_la_acredita_a_ella(client, d):
    """Sin contar NC-12 diría «rebasa por $1,160.00»."""
    html = _pagina(client, d.ana, d)

    assert _leyenda(html, d["BV-1310"]) == "igual"
    assert _egresos(html, d["BV-1310"]) == f"con el egreso NC-12 de {MENOS}$1,160.00"


@pytest.mark.parametrize(
    ("importe", "leyenda"),
    [("12761.00", "igual"), ("12761.01", "rebasa por $1.01")],
)
def test_el_borde_de_un_peso_cuenta_el_egreso(client, base, importe, leyenda):
    bv_1361 = base.factura("BV-1361", importe, dia(12, 1))
    base.egreso("NC-21", "2320.00", ("BV-1361",))

    html = _pagina(client, base.ana, base)

    assert _leyenda(html, bv_1361) == leyenda
    assert _egresos(html, bv_1361) == f"con el egreso NC-21 de {MENOS}$2,320.00"


def test_del_egreso_sustituido_cuenta_y_nombra_solo_el_que_lo_sustituye(client, d):
    """Contando NC-15, o los dos, diría $4,640.00 o $5,220.00."""
    html = _pagina(client, d.ana, d)

    assert _leyenda(html, d["BV-1315"]) == "parcial: faltarían $4,060.00"
    assert _egresos(html, d["BV-1315"]) == f"con el egreso NC-16 de {MENOS}$580.00"
    assert "NC-15" not in _fila(html, d["BV-1315"])


def test_el_egreso_cancelado_no_cuenta_ni_se_nombra(client, d):
    """Restándolo diría $6,264.00."""
    html = _pagina(client, d.ana, d)

    assert _leyenda(html, d["BV-1313"]) == "parcial: faltarían $5,800.00"
    assert _egresos(html, d["BV-1313"]) is None
    assert "NC-13" not in _fila(html, d["BV-1313"])


def test_el_egreso_en_otra_moneda_no_cuenta_ni_se_nombra(client, d):
    html = _pagina(client, d.ana, d)

    assert _leyenda(html, d["BV-1314"]) == "parcial: faltarían $8,120.00"
    assert _egresos(html, d["BV-1314"]) is None
    assert "NC-14" not in _fila(html, d["BV-1314"])


def test_el_egreso_que_tambien_acredita_una_ligada_empieza_a_restar_con_la_candidata(client, d):
    html = _pagina(client, d.ana, d)

    assert _leyenda(html, d["BV-1312"]) == "parcial: faltarían $7,540.00"
    assert _egresos(html, d["BV-1312"]) == f"con el egreso NC-17 de {MENOS}$580.00"


def test_dos_egresos_de_una_factura_cuentan_y_se_nombran_los_dos(client, base):
    bv_1318 = base.factura("BV-1318", "5800.00", dia(12, 1))
    base.egreso("NC-19", "580.00", ("BV-1318",))
    base.egreso("NC-20", "232.00", ("BV-1318",))

    html = _pagina(client, base.ana, base)

    assert _leyenda(html, bv_1318) == "parcial: faltarían $5,452.00"
    assert _egresos(html, bv_1318) == (
        f"con los egresos NC-19 de {MENOS}$580.00 y NC-20 de {MENOS}$232.00"
    )


def test_el_egreso_que_acredita_una_ligada_a_otro_pedido_no_cuenta_ni_se_nombra(client, base):
    """NC-18 acredita también a BV-1290, ligada al PE-418: restándolo diría $9,396.00."""
    bv_1317 = base.factura("BV-1317", "1160.00", dia(12, 1))
    base.egreso("NC-18", "116.00", ("BV-1317", "BV-1290"))

    html = _pagina(client, base.ana, base)

    assert _leyenda(html, bv_1317) == "parcial: faltarían $9,280.00"
    assert "NC-18" not in _fila(html, bv_1317)


# Un egreso que acredita a varias candidatas no cuenta en la leyenda de ninguna sola.


def test_el_egreso_de_dos_candidatas_no_cuenta_y_cada_fila_dice_lo_que_le_falta(client, base):
    """Contando NC-9, FM-0201 diría «parcial: faltarían $9,560.00»."""
    html = _pagina(client, base.ana, base, "PE-415")

    fm_0201, fm_0202 = base["FM-0201"], base["FM-0202"]
    assert _leyenda(html, fm_0201) == "parcial: faltarían $8,400.00"
    assert _incompletos(html, fm_0201) == [
        f"NC-9 de {MENOS}$1,160.00 empezaría a restar si se liga también FM-0202"
    ]
    assert _leyenda(html, fm_0202) == "parcial: faltarían $11,600.00"
    assert _incompletos(html, fm_0202) == [
        f"NC-9 de {MENOS}$1,160.00 empezaría a restar si se liga también FM-0201"
    ]
    assert _egresos(html, fm_0201) is None


def test_el_egreso_de_tres_candidatas_nombra_las_otras_dos(client, base):
    fm_0203 = base.factura("FM-0203", "2900.00", dia(12, 3), emisor=FMU)
    base.egreso("NC-10", "348.00", ("FM-0201", "FM-0202", "FM-0203"), emisor=FMU)

    html = _pagina(client, base.ana, base, "PE-415")

    fm_0201 = base["FM-0201"]
    assert _leyenda(html, fm_0201) == "parcial: faltarían $8,400.00"
    assert _incompletos(html, fm_0201) == [
        f"NC-9 de {MENOS}$1,160.00 empezaría a restar si se liga también FM-0202",
        f"NC-10 de {MENOS}$348.00 empezaría a restar si se ligan también FM-0202 y FM-0203",
    ]
    assert _leyenda(html, fm_0203) == "parcial: faltarían $17,100.00"
    assert _incompletos(html, fm_0203) == [
        f"NC-10 de {MENOS}$348.00 empezaría a restar si se ligan también FM-0201 y FM-0202"
    ]
    assert "NC-9" not in _fila(html, fm_0203)


# Para quien ve costos, las candidatas en pesos van por cercanía a la falta por facturar.

POR_CERCANIA_DEL_412 = [
    "BV-1310",  # $0.00
    "BV-1351",  # $440.00, del 3 Dic
    "BV-1350",  # $440.00, del 5 Dic
    "BV-1352",  # $560.00
    "BV-1311",  # $1,160.00
    "BV-1315",  # $4,060.00
    "BV-1353",  # $5,440.00
    "BV-1313",  # $5,800.00
    "BV-1312",  # $7,540.00
    "BV-1314",  # $8,120.00
    "BV-1316",  # en USD
]

POR_ANTIGUEDAD_DEL_412 = [
    "BV-1310",  # 1 Dic
    "BV-1352",  # 2 Dic
    "BV-1351",  # 3 Dic
    "BV-1353",  # 4 Dic
    "BV-1350",  # 5 Dic
    "BV-1311",
    "BV-1315",
    "BV-1313",
    "BV-1312",
    "BV-1314",  # 10 Dic
    "BV-1316",  # en USD, del 30 Nov
]


def test_van_de_la_que_deja_la_falta_mas_cerca_de_cero_a_la_mas_lejana(client, d):
    """Sin contar NC-12, BV-1310 quedaría a $1,160.00, después de BV-1352. Por pk, o por la más
    reciente, BV-1350 iría antes que BV-1351."""
    assert d["BV-1350"].pk < d["BV-1351"].pk
    assert _candidatas(_pagina(client, d.ana, d)) == POR_CERCANIA_DEL_412


def test_a_la_misma_emision_va_primero_la_que_se_subio_antes_y_luego_la_de_pk_menor(client, base):
    bv_1362 = base.factura("BV-1362", "10000.00", dia(12, 2), subida=dia(12, 4))
    bv_1363 = base.factura("BV-1363", "10000.00", dia(12, 2), subida=dia(12, 3))
    assert bv_1362.pk < bv_1363.pk

    html = _pagina(client, base.ana, base)

    assert _candidatas(html) == ["BV-1363", "BV-1362"]
    assert _leyenda(html, bv_1362) == _leyenda(html, bv_1363) == "parcial: faltarían $440.00"


def test_a_la_misma_emision_y_subida_va_primero_la_de_pk_menor(client, base):
    bv_1365 = base.factura("BV-1365", "10000.00", dia(12, 2), subida=dia(12, 3))
    base.factura("BV-1364", "10000.00", dia(12, 2), subida=dia(12, 3))
    assert bv_1365.pk < base["BV-1364"].pk

    assert _candidatas(_pagina(client, base.ana, base)) == ["BV-1365", "BV-1364"]


def test_en_el_415_va_primero_la_que_deja_menos_por_facturar(client, base):
    assert _candidatas(_pagina(client, base.ana, base, "PE-415")) == ["FM-0201", "FM-0202"]


# La leyenda y el orden por cercanía solo le llegan a quien ve costos en la obra del pedido.


def test_el_administrador_sin_rol_no_recibe_la_leyenda(client, d):
    html = _pagina(client, d.ruben, d)

    for candidata in elementos(html, "[data-candidata]"):
        for palabra in ("parcial", "rebasa por", "faltarían"):
            assert palabra not in candidata
        assert not elementos(candidata, "[data-ajuste]")
    assert "$440.00" not in html
    assert len(elementos(html, "[data-candidata]")) == 11  # control: las ve todas
    assert _leyenda(_pagina(client, d.ana, d), d["BV-1350"]) == "parcial: faltarían $440.00"


def test_el_administrador_sin_rol_no_recibe_los_egresos_que_empezarian_a_restar(client, d):
    html = _pagina(client, d.ruben, d)
    del_415 = _pagina(client, d.ruben, d, "PE-415")

    assert "NC-12" not in _fila(html, d["BV-1310"])
    for folio in ("FM-0201", "FM-0202"):
        assert "NC-9" not in _fila(del_415, d[folio])
        assert "empezaría a restar" not in _fila(del_415, d[folio])
    # Control: Ana sí los recibe.
    assert _egresos(_pagina(client, d.ana, d), d["BV-1310"]) == (
        f"con el egreso NC-12 de {MENOS}$1,160.00"
    )
    assert _incompletos(_pagina(client, d.ana, d, "PE-415"), d["FM-0201"]) == [
        f"NC-9 de {MENOS}$1,160.00 empezaría a restar si se liga también FM-0202"
    ]


def test_el_administrador_sin_rol_ve_las_de_pesos_por_antiguedad_y_luego_las_demas(client, d):
    assert _candidatas(_pagina(client, d.ruben, d)) == POR_ANTIGUEDAD_DEL_412
    assert _candidatas(_pagina(client, d.ana, d)) == POR_CERCANIA_DEL_412  # control


def test_el_administrador_sin_rol_ve_los_importes_de_las_candidatas(client, d):
    html = _pagina(client, d.ruben, d)

    assert _dentro(_fila(html, d["BV-1310"]), "[data-importe]") == "$11,600.00"
    assert _dentro(_fila(html, d["BV-1350"]), "[data-importe]") == "$10,000.00"
    assert _dentro(_fila(html, d["BV-1316"]), "[data-importe]") == "$500.00 USD"


def test_la_administradora_que_ve_costos_en_la_obra_recibe_la_leyenda_aunque_no_ligue(client, d):
    html = _pagina(client, d.lidia, d)

    assert _leyenda(html, d["BV-1350"]) == "parcial: faltarían $440.00"
    assert _candidatas(html) == POR_CERCANIA_DEL_412


def test_quien_ve_el_cuadre_sin_abrir_la_bandeja_no_recibe_candidatas_ni_leyendas(client, d):
    html = _pagina(client, d.carla, d)

    for palabra in ("BV-1350", "faltarían", "NC-12"):
        assert palabra not in html
    assert "BV-1301" in elemento(html, "[data-ligadas]")  # la pantalla sí salió
    de_lidia = _pagina(client, d.lidia, d)  # control
    assert "BV-1350" in elemento(de_lidia, "[data-candidatas]")
    assert _leyenda(de_lidia, d["BV-1350"]) == "parcial: faltarían $440.00"


def test_el_administrador_que_ademas_liga_en_la_obra_recibe_la_leyenda_y_el_orden(client, d):
    con_rol(d.e.admin, d.ruben, d.sur, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)

    html = _pagina(client, d.ruben, d)

    assert _leyenda(html, d["BV-1350"]) == "parcial: faltarían $440.00"
    assert _candidatas(html) == POR_CERCANIA_DEL_412


# La leyenda y el orden salen en un número fijo de consultas.


def _muchas(d: Datos, desde: int, hasta: int) -> None:
    """Candidatas de cinco en cinco: una con su egreso, dos con un egreso que acredita a las dos,
    una con un egreso sustituido por otro y una sin egresos."""
    for n in range(desde, hasta, 5):
        a, b, c, s, sola = (f"BV-{5000 + n + i}" for i in range(5))
        for folio in (a, b, c, s, sola):
            d.factura(folio, f"{1000 + n}.00", dia(12, 1))
        d.egreso(f"NC-{a}", "116.00", (a,))
        d.egreso(f"NC-{b}", "58.00", (b, c))
        d.egreso(f"NC-{s}", "232.00", (s,))
        d.egreso(f"NC-{s}-2", "116.00", (s,), sustituye=(f"NC-{s}",))


def _consultas(client, quien, pedido) -> int:
    client.force_login(quien)
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(reverse("compras:ligar_facturas", args=[pedido.pk]))
    assert respuesta.status_code == 200
    return len(consultas)


def test_la_leyenda_y_el_orden_no_crecen_con_las_candidatas_ni_sus_egresos(client, base):
    pe412 = base.pedido("PE-412")
    _muchas(base, 0, 10)
    con_10 = _consultas(client, base.ana, pe412)
    _muchas(base, 10, 60)
    con_60 = _consultas(client, base.ana, pe412)

    html = _pagina(client, base.ana, base)
    assert len(_candidatas(html)) == 60
    assert _egresos(html, base["BV-5000"]) == f"con el egreso NC-BV-5000 de {MENOS}$116.00"
    assert con_60 == con_10
