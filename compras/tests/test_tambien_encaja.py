"""«También encaja en…»: el aviso de que otro pedido del proveedor le queda mejor a una candidata,
en la pantalla «Ligar facturas al pedido» (ticket #144 de la spec #129).

Los datos son los del ticket: Constructora Ejemplar (sus pedidos van con la clave PE, para que sus
folios sean los del ticket) e Inmobiliaria Muestra (IM); las obras Norte, Sur y Poniente; los
proveedores Materiales Prueba y Ferretería Muestra. Ana liga en Norte y en Sur, y en Poniente ve
pedidos y costos sin editarlos; Bruno liga en las tres; Carla ve el cuadre en Norte; Rubén es
administrador sin rol en ninguna obra.

Los pedidos que nunca se nombran (el por autorizar, PE-423 cancelado, IM-102 de la otra empresa y
PE-430 de Ferretería Muestra, todos en Sur con las líneas de PE-415) están en todos los casos.
"""

import datetime
from dataclasses import dataclass

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from cfdi import estatus
from compras import empresas, proveedores
from compras.models import Comprobante, EstadoDePedido, Pedido, Proveedor, TipoDeComprobante
from compras.tests.ligar_al_pedido import LIGADA, Concepto, Escenario, dia
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

EJEMPLAR = "EJE000101AA1"
MUESTRA = "IMU000505EE5"
MATERIALES = "MPR000202BB2"
FERRETERIA = "FMU000303CC3"

LIGA = (Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
VE_EL_CUADRE = (Accion.VER_PEDIDOS, Accion.VER_COSTOS)
EGRESO = TipoDeComprobante.EGRESO

LINEAS_DEL_412 = (("Codo PVC 4 pulg", "40", "30.00"), ("Tubo PVC 4 pulg", "20", "392.00"))
LINEAS_DEL_415 = (('Codo 90 PVC 4"', "40", "30.00"), ('Cople PVC 4"', "32", "71.25"))

CODO = Concepto("COD-4", "CODO PVC 4", "40", "pza", "30.00")
COPLE = Concepto("COP-4", "COPLE PVC 4", "32", "pza", "71.25")
TUBO = Concepto("TUB-4", "TUBO PVC 4", "20", "pza", "392.00")


@dataclass
class Datos:
    e: Escenario
    norte: object
    sur: object
    poniente: object
    muestra: object  # Inmobiliaria Muestra
    ferreteria: Proveedor
    ana: object
    bruno: object
    carla: object
    ruben: object

    def __getitem__(self, folio):
        return self.e.facturas[folio]

    def pedido(self, folio) -> Pedido:
        return self.e.pedidos[folio]

    def pe415(self) -> Pedido:
        return self.e.pedido("PE-415", self.sur, LINEAS_DEL_415)

    def pe416(self) -> Pedido:
        """Cerrado, en Sur: solo el cople."""
        return self.e.pedido(
            "PE-416", self.sur, (LINEAS_DEL_415[1],), estado=EstadoDePedido.CERRADO
        )

    def pe418(self) -> Pedido:
        return self.e.pedido(
            "PE-418", self.norte, (LINEAS_DEL_412[0], ("Tubo PVC 4 pulg", "10", "250.00"))
        )

    def pe417(self) -> Pedido:
        """En Sur, con las mismas líneas que PE-412."""
        return self.e.pedido("PE-417", self.sur, LINEAS_DEL_412)


def _validado(admin, nombre: str, rfc: str) -> Proveedor:
    proveedor = proveedores.dar_de_alta(admin, nombre, rfc=rfc)
    Proveedor.objects.filter(pk=proveedor.pk).update(validado_en=timezone.now(), validado_por=admin)
    proveedor.refresh_from_db()
    return proveedor


@pytest.fixture
def sin_415() -> Datos:
    """Los datos comunes sin PE-415."""
    admin = crear_administrador("admin-del-144")
    ejemplar = empresas.dar_de_alta(admin, "Constructora Ejemplar", clave="PE", rfc=EJEMPLAR)
    muestra = empresas.dar_de_alta(admin, "Inmobiliaria Muestra", clave="IM", rfc=MUESTRA)
    norte, sur, poniente = (crear_obra(n) for n in ("Norte", "Sur", "Poniente"))
    materiales = _validado(admin, "Materiales Prueba", MATERIALES)
    ferreteria = _validado(admin, "Ferretería Muestra", FERRETERIA)
    e = Escenario(admin, ejemplar, muestra, norte, sur, poniente, materiales, ferreteria)

    ana = crear_usuario("ana")
    for obra in (norte, sur):
        con_rol(admin, ana, obra, *LIGA)
    con_rol(admin, ana, poniente, *VE_EL_CUADRE)
    bruno = crear_usuario("bruno")
    for obra in (norte, sur, poniente):
        con_rol(admin, bruno, obra, *LIGA)
    d = Datos(
        e,
        norte,
        sur,
        poniente,
        muestra,
        ferreteria,
        ana=ana,
        bruno=bruno,
        carla=con_rol(admin, crear_usuario("carla"), norte, *VE_EL_CUADRE),
        ruben=crear_administrador("ruben"),
    )

    e.pedido("PE-412", norte, LINEAS_DEL_412)
    e.pedido("PE-420", poniente, (LINEAS_DEL_412[0], ("Tubo PVC 2 pulg", "5", "100.00")))
    # Los que nunca se nombran: cada uno le daría a BV-1330 «igual, 2 de 2 conceptos».
    e.pedido(
        "por autorizar", sur, LINEAS_DEL_415, estado=EstadoDePedido.POR_AUTORIZAR, emitido=False
    )
    e.pedido("PE-423", sur, LINEAS_DEL_415, estado=EstadoDePedido.CANCELADO)
    e.pedido("IM-102", sur, LINEAS_DEL_415, empresa=muestra)
    e.pedido("PE-430", sur, LINEAS_DEL_415, proveedor=ferreteria)

    e.factura("BV-1330", "4036.80", dia(12, 2), emisor=MATERIALES, conceptos=(CODO, COPLE))
    e.factura("BV-1331", "9094.40", dia(12, 3), emisor=MATERIALES, conceptos=(TUBO,))
    e.factura("BV-1335", "500.00", dia(12, 4), emisor=MATERIALES, moneda="USD")
    return d


@pytest.fixture
def d(sin_415) -> Datos:
    """Los datos comunes, con PE-415."""
    sin_415.pe415()
    return sin_415


def _abrir(client, quien, pedido, **seleccion):
    client.force_login(quien)
    return client.get(reverse("compras:ligar_facturas", args=[pedido.pk]), seleccion)


def _pagina(client, quien, d: Datos, folio: str = "PE-412", **seleccion) -> str:
    respuesta = _abrir(client, quien, d.pedido(folio), **seleccion)
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def _candidatas(html: str) -> list[str]:
    """Los folios de las candidatas, en su orden."""
    return [texto(elemento(c, "[data-folio]")) for c in elementos(html, "[data-candidata]")]


def _fila(html: str, factura) -> str:
    """La fila de `factura` entre las candidatas: lo que sale plegada y desplegada."""
    return elemento(elemento(html, f"[data-candidata={factura.pk}]"), "[data-fila]")


def _aviso(html: str, factura) -> str | None:
    """El aviso «También encaja en…» de la fila de `factura`, o None si no lo lleva."""
    hallados = elementos(_fila(html, factura), "[data-tambien-encaja]")
    return texto(hallados[0]) if hallados else None


def _avisos(html: str, d: Datos) -> dict[str, str | None]:
    return {f: _aviso(html, d[f]) for f in ("BV-1330", "BV-1331", "BV-1335")}


# Una candidata dice «También encaja en…» cuando otro pedido tiene una clave de orden
# estrictamente mejor: más pesos emparejados o, con los mismos, menos distancia a su falta.


def test_otro_pedido_que_empareja_mas_pesos_se_nombra(client, d):
    """BV-1330 empareja $3,480.00 en PE-415 contra $1,200.00 en PE-412. BV-1331, en la misma
    pantalla, no lleva aviso: ningún otro pedido le queda mejor."""
    html = _pagina(client, d.ana, d)

    assert _avisos(html, d) == {
        "BV-1330": "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos",
        "BV-1331": None,
        "BV-1335": None,
    }


def test_desde_el_otro_pedido_el_aviso_va_al_reves(client, d):
    """En PE-415, PE-412 le queda peor a BV-1330; a BV-1331 le queda mejor: empareja $7,840.00
    en PE-412 y $0.00 en PE-415."""
    html = _pagina(client, d.ana, d, "PE-415")

    assert _aviso(html, d["BV-1330"]) is None
    assert _aviso(html, d["BV-1331"]) == (
        "También encaja en PE-412 (obra Norte): parcial: faltarían $1,392.00, 1 de 1 concepto"
    )


def test_con_los_mismos_pesos_gana_el_que_queda_mas_cerca_de_su_falta(client, sin_415):
    """PE-418 y PE-412 emparejan $1,200.00; la distancia es $255.20 contra $6,449.60."""
    sin_415.pe418()

    html = _pagina(client, sin_415.ana, sin_415)

    assert _aviso(html, sin_415["BV-1330"]) == (
        "También encaja en PE-418 (obra Norte): parcial: faltarían $255.20, 1 de 2 conceptos"
    )


def test_un_pedido_cerrado_cuenta(client, sin_415):
    sin_415.pe416()

    html = _pagina(client, sin_415.ana, sin_415)

    assert _aviso(html, sin_415["BV-1330"]) == (
        "También encaja en PE-416 (obra Sur): rebasa por $1,392.00, 1 de 2 conceptos"
    )


def test_las_ligadas_del_otro_pedido_cuentan_en_su_orden(client, d):
    """Con BV-1300 ligada, a la L2 de PE-415 no le queda nada: empareja $1,200.00, como en
    PE-412, pero queda más cerca: $2,644.80 contra $6,449.60."""
    d.e.factura(
        "BV-1300",
        "2644.80",
        dia(11, 20),
        emisor=MATERIALES,
        conceptos=(COPLE,),
        pedido=d.pedido("PE-415"),
        situacion=LIGADA,
    )

    html = _pagina(client, d.ana, d)

    assert _aviso(html, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): rebasa por $2,644.80, 2 de 2 conceptos"
    )


def test_los_egresos_del_otro_pedido_cuentan(client, d):
    """NC-30 acredita solo a BV-1330: en PE-415 empezaría a restar con ella. No dice «igual»."""
    d.e.factura(
        "NC-30", "556.80", dia(12, 5), emisor=MATERIALES, tipo=EGRESO, acredita=("BV-1330",)
    )

    html = _pagina(client, d.ana, d)

    assert _aviso(html, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): parcial: faltarían $556.80, 2 de 2 conceptos"
    )


# Con claves iguales no sale el aviso.


def test_con_claves_iguales_no_sale_el_aviso(client, sin_415):
    """PE-412 y PE-417 dan $1,200.00 y $6,449.60, de un lado y del otro."""
    sin_415.pe417()

    del_412 = _pagina(client, sin_415.ana, sin_415)
    del_417 = _pagina(client, sin_415.ana, sin_415, "PE-417")

    assert _aviso(del_412, sin_415["BV-1330"]) is None
    assert _aviso(del_417, sin_415["BV-1330"]) is None
    assert _candidatas(del_412) == _candidatas(del_417) == ["BV-1331", "BV-1330", "BV-1335"]


def test_una_ligada_sin_pareja_acerca_la_falta_del_otro_pedido(client, sin_415):
    """El control: con BV-1296, cuyo FLETE no está en el pedido, la falta de PE-417 baja a
    $9,326.40, y BV-1330 queda más cerca ahí."""
    pe417 = sin_415.pe417()
    flete = Concepto("FLE", "FLETE", "1", "servicio", "1000.00")
    sin_415.e.factura(
        "BV-1296",
        "1160.00",
        dia(11, 25),
        emisor=MATERIALES,
        conceptos=(flete,),
        pedido=pe417,
        situacion=LIGADA,
    )

    html = _pagina(client, sin_415.ana, sin_415)

    assert _aviso(html, sin_415["BV-1330"]) == (
        "También encaja en PE-417 (obra Sur): parcial: faltarían $5,289.60, 1 de 2 conceptos"
    )


# Solo se nombran y se cuentan los pedidos emitidos o cerrados del mismo proveedor y la misma
# empresa, en obras donde quien mira liga.


def test_cada_quien_cuenta_solo_los_pedidos_de_las_obras_donde_liga(client, d):
    """Bruno liga también en Poniente, donde PE-420 le queda mejor a BV-1330 que PE-412."""
    de_bruno = _pagina(client, d.bruno, d)
    de_ana = _pagina(client, d.ana, d)

    assert _aviso(de_bruno, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos y 1 más"
    )
    assert _aviso(de_ana, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos"
    )


def test_sin_pe415_el_pedido_de_poniente_solo_se_nombra_a_quien_liga_ahi(client, sin_415):
    de_ana = _pagina(client, sin_415.ana, sin_415)
    de_bruno = _pagina(client, sin_415.bruno, sin_415)

    assert _aviso(de_ana, sin_415["BV-1330"]) is None
    assert _aviso(de_bruno, sin_415["BV-1330"]) == (
        "También encaja en PE-420 (obra Poniente): rebasa por $2,064.80, 1 de 2 conceptos"
    )


def test_no_se_nombran_los_pedidos_que_no_se_ligan_ni_los_de_otra_empresa_o_proveedor(
    client, sin_415
):
    """El por autorizar, PE-423 (cancelado después de emitirse), IM-102 (de Inmobiliaria
    Muestra) y PE-430 (de Ferretería Muestra) le darían a BV-1330 «igual, 2 de 2 conceptos»."""
    html = _pagina(client, sin_415.ana, sin_415)

    assert _candidatas(html) == ["BV-1331", "BV-1330", "BV-1335"]
    assert _aviso(html, sin_415["BV-1330"]) is None
    for folio in ("PE-423", "IM-102", "PE-430", "Sin folio"):
        assert folio not in html


def test_los_pedidos_que_no_cuentan_tampoco_suman_en_y_n_mas(client, d):
    """Los cuatro que nunca se nombran también le quedarían mejor que PE-412: no dice «y 4 más»."""
    html = _pagina(client, d.ana, d)

    assert _aviso(html, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos"
    )


def test_en_solo_lectura_se_comparan_los_pedidos_de_las_obras_donde_liga(client, d):
    """Ana no liga en Poniente. En PE-420 BV-1330 empareja $1,200.00 a $2,064.80; PE-412, en
    Norte, donde liga, le queda peor ($1,200.00 a $6,449.60): no se nombra ni se cuenta."""
    html = _pagina(client, d.ana, d, "PE-420")

    assert not elementos(html, "[data-casilla]")  # solo lectura
    assert _aviso(html, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos"
    )


def test_quien_no_recibe_candidatas_ni_el_administrador_sin_rol_ven_el_aviso(client, d):
    de_carla = _pagina(client, d.carla, d)
    de_ruben = _pagina(client, d.ruben, d)
    de_ana = _pagina(client, d.ana, d)

    assert "BV-1330" not in de_carla
    assert "También encaja" not in de_carla
    assert "BV-1330" in _candidatas(de_ruben)
    assert "También encaja" not in de_ruben
    assert _aviso(de_ana, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos"
    )


def test_el_administrador_sin_rol_en_la_obra_del_pedido_no_ve_el_aviso_aunque_ligue_en_otra(
    client, d
):
    """Paco es administrador y liga en Sur y en Poniente, sin rol en Norte: en PE-412 ve las
    candidatas sin leyenda ni aviso. En PE-420, donde liga, sí ve el aviso de BV-1330."""
    paco = crear_administrador("paco")
    for obra in (d.sur, d.poniente):
        con_rol(d.e.admin, paco, obra, *LIGA)

    del_412 = _pagina(client, paco, d)
    del_420 = _pagina(client, paco, d, "PE-420")

    assert "BV-1330" in _candidatas(del_412)
    assert "También encaja" not in del_412
    assert _aviso(del_420, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos"
    )


def test_quien_no_liga_en_ninguna_obra_no_ve_el_aviso(client, d):
    """Un administrador que ve el cuadre en Norte y no liga en ninguna obra: recibe las
    candidatas (abre la bandeja), con su leyenda, y sin el aviso."""
    lidia = con_rol(d.e.admin, crear_administrador("lidia"), d.norte, *VE_EL_CUADRE)

    html = _pagina(client, lidia, d)

    assert elementos(_fila(html, d["BV-1330"]), "[data-ajuste]")  # control: ve costos
    assert _aviso(html, d["BV-1330"]) is None


# Si varios pedidos le quedan mejor, el aviso nombra el mejor y agrega «y N más».


def test_nombra_el_mejor_y_cuenta_los_demas(client, d):
    """Los otros dos son PE-416, con $2,280.00, y PE-418, con $1,200.00 a $255.20. A Bruno se
    le suma PE-420."""
    d.pe416()
    d.pe418()

    de_ana = _pagina(client, d.ana, d)
    de_bruno = _pagina(client, d.bruno, d)

    assert _aviso(de_ana, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos y 2 más"
    )
    assert _aviso(de_bruno, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos y 3 más"
    )


def test_los_pesos_van_antes_que_la_distancia(client, sin_415):
    """PE-416 empareja $2,280.00; PE-418 queda más cerca, a $255.20, pero empareja $1,200.00."""
    sin_415.pe418()
    sin_415.pe416()

    html = _pagina(client, sin_415.ana, sin_415)

    assert _aviso(html, sin_415["BV-1330"]) == (
        "También encaja en PE-416 (obra Sur): rebasa por $1,392.00, 1 de 2 conceptos y 1 más"
    )


def test_entre_dos_mejores_que_empatan_nombra_el_mas_antiguo(client, sin_415):
    """PE-417 y PE-427, de las mismas líneas, quedan igual de bien; PE-427 se creó antes, aunque
    se guardó después."""
    pe417 = sin_415.pe417()
    pe427 = sin_415.e.pedido("PE-427", sin_415.sur, LINEAS_DEL_412)
    Pedido.objects.filter(pk=pe427.pk).update(
        creado_en=pe417.creado_en - datetime.timedelta(days=1)
    )
    flete = Concepto("FLE", "FLETE", "1", "servicio", "1000.00")
    for folio, pedido in (("BV-1296", pe417), ("BV-1297", pe427)):
        sin_415.e.factura(
            folio,
            "1160.00",
            dia(11, 25),
            emisor=MATERIALES,
            conceptos=(flete,),
            pedido=pedido,
            situacion=LIGADA,
        )

    html = _pagina(client, sin_415.ana, sin_415)

    assert _aviso(html, sin_415["BV-1330"]) == (
        "También encaja en PE-427 (obra Sur): parcial: faltarían $5,289.60, 1 de 2 conceptos"
        " y 1 más"
    )


# El aviso no mueve el orden de las candidatas. Sale en la fila plegada y en el cuerpo, y nunca
# en una candidata en otra moneda.


@pytest.mark.parametrize("con_415", [True, False])
def test_el_aviso_no_mueve_el_orden(client, sin_415, con_415):
    """BV-1334 empareja $784.00 en PE-412, a $9,576.96, y ningún otro pedido le queda mejor."""
    tubo_corto = Concepto("TUB-4", "TUBO PVC 4", "2", "pza", "392.00")
    sin_415.e.factura("BV-1334", "909.44", dia(12, 6), emisor=MATERIALES, conceptos=(tubo_corto,))
    if con_415:
        sin_415.pe415()

    html = _pagina(client, sin_415.ana, sin_415)

    assert _candidatas(html) == ["BV-1331", "BV-1330", "BV-1334", "BV-1335"]
    avisos = {f: _aviso(html, sin_415[f]) is not None for f in ("BV-1331", "BV-1330", "BV-1334")}
    assert avisos == {"BV-1331": False, "BV-1330": con_415, "BV-1334": False}


def test_sale_en_la_fila_plegada_y_en_el_cuerpo_de_la_desplegada(client, d):
    bv_1330 = d["BV-1330"]
    plegada = _pagina(client, d.ana, d)
    desplegada = _pagina(client, d.ana, d, desplegada=[bv_1330.pk])

    aviso = "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos"
    assert _aviso(plegada, bv_1330) == aviso
    assert not elementos(elemento(plegada, f"[data-candidata={bv_1330.pk}]"), "[data-cuerpo]")
    cuerpo = elemento(elemento(desplegada, f"[data-candidata={bv_1330.pk}]"), "[data-cuerpo]")
    assert texto(elemento(cuerpo, "[data-tambien-encaja]")) == aviso
    assert _aviso(desplegada, bv_1330) == aviso


def test_la_marcada_que_ya_no_se_liga_no_dice_que_tambien_encaja_en_otro_pedido(client, d):
    """Cruce con #139: BV-1330, marcada en PE-412, sale cancelada en el SAT. Se queda en la
    pantalla por estar marcada, con su motivo: ya no es candidata de ningún pedido."""
    bv_1330 = d["BV-1330"]
    antes = _pagina(client, d.ana, d, marcada=[bv_1330.pk])
    Comprobante.objects.filter(pk=bv_1330.pk).update(
        estado=estatus.CANCELADO, consultado_en=timezone.now()
    )

    html = _pagina(client, d.ana, d, marcada=[bv_1330.pk])

    candidata = elemento(html, f"[data-candidata={bv_1330.pk}]")
    assert texto(elemento(candidata, "[data-ya-no-se-liga]")) == (
        "La factura BV-1330 está cancelada en el SAT: ya no se liga."
    )
    # Ni en su fila ni en su cuerpo (marcada, sale desplegada).
    assert not elementos(candidata, "[data-tambien-encaja]")
    assert elementos(candidata, "[data-cuerpo]")
    # Control: antes de la cancelación lo decía, en los dos lugares.
    aviso = "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos"
    de_antes = elementos(elemento(antes, f"[data-candidata={bv_1330.pk}]"), "[data-tambien-encaja]")
    assert [texto(a) for a in de_antes] == [aviso, aviso]


def test_una_candidata_en_otra_moneda_no_lleva_aviso(client, d):
    html = _pagina(client, d.ana, d)

    assert _aviso(html, d["BV-1335"]) is None
    assert "También encaja" not in _fila(html, d["BV-1335"])
    assert _aviso(html, d["BV-1330"]) is not None  # control


def test_la_que_no_se_parece_a_ninguna_linea_lleva_el_aviso_en_su_fila_del_grupo(client, d):
    """Cruce con #142: BV-1332, del 5 Dic, con un solo concepto, «COPLE PVC 4», 32 pz a $71.25
    ($2,280.00; importe con IVA $2,644.80). En PE-412 no se parece a ninguna línea."""
    d.e.factura("BV-1332", "2644.80", dia(12, 5), emisor=MATERIALES, conceptos=(COPLE,))

    html = _pagina(client, d.ana, d)

    grupo = elemento(elemento(html, "[data-candidatas]"), "[data-no-se-parecen]")
    en_el_grupo = elementos(grupo, "[data-candidata]")
    assert [texto(elemento(c, "[data-folio]")) for c in en_el_grupo] == ["BV-1332"]
    assert _aviso(grupo, d["BV-1332"]) == (
        "También encaja en PE-415 (obra Sur): parcial: faltarían $1,392.00, 1 de 1 concepto"
    )
    # Control: BV-1330, que sí se parece, lleva su aviso fuera del grupo.
    assert (
        _aviso(html, d["BV-1330"]) == "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos"
    )


# Cada otro pedido se calcula una sola vez para todas las candidatas, en un número fijo de
# consultas.


def _consultas(client, quien, pedido) -> int:
    client.force_login(quien)
    url = reverse("compras:ligar_facturas", args=[pedido.pk])
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.get(url)
    assert respuesta.status_code == 200
    return len(consultas)


def _mas_pedidos(d: Datos, cuantos: int) -> None:
    for n in range(cuantos):
        d.e.pedido(f"PE-{500 + n}", d.sur if n % 2 else d.norte, LINEAS_DEL_415)


def _mas_candidatas(d: Datos, desde: int, hasta: int) -> None:
    for n in range(desde, hasta):
        d.e.factura(
            f"BV-{2000 + n}",
            "4036.80",
            dia(11, 1 + n % 28),
            emisor=MATERIALES,
            conceptos=(CODO, COPLE) if n % 2 else (TUBO,),
        )


def test_con_1_y_con_30_otros_pedidos_las_mismas_consultas(client, d):
    """Ana, en sus obras, tiene un otro pedido del proveedor (PE-415); luego, 30."""
    pe412 = d.pedido("PE-412")
    con_uno = _consultas(client, d.ana, pe412)
    _mas_pedidos(d, 29)

    con_30 = _consultas(client, d.ana, pe412)

    assert con_30 == con_uno
    html = _pagina(client, d.ana, d)
    assert _aviso(html, d["BV-1330"]) == (
        "También encaja en PE-415 (obra Sur): igual, 2 de 2 conceptos y 29 más"
    )


def test_con_10_y_con_60_candidatas_las_mismas_consultas(client, d):
    pe412 = d.pedido("PE-412")
    _mas_pedidos(d, 29)
    _mas_candidatas(d, 0, 7)  # con BV-1330, BV-1331 y BV-1335, 10
    con_10 = _consultas(client, d.ana, pe412)
    _mas_candidatas(d, 7, 57)

    con_60 = _consultas(client, d.ana, pe412)

    assert con_60 == con_10
    assert len(_candidatas(_pagina(client, d.ana, d))) == 60
