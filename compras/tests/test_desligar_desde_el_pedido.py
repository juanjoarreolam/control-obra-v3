"""Desligar desde el pedido elegido en «Pedidos por facturar» (spec #129, ticket #138; en la pestaña
desde el ticket #161 de la spec #150): cada ligada
lleva su Desligar, con el aviso de lo que mueve (las fechas de contabilidad que se borran, los
egresos que dejan de restar y cómo queda lo pagado, «con lo pagado al {hora}»); después, quien
liga se queda en la pestaña con el mismo pedido y un mensaje calculado con lo que quedó. Un
segundo envío, o uno desde un pedido al que la factura ya no está ligada, dice «ya no está ligada
a este pedido» sin tocar nada. En la bandeja de facturas, «Ligadas» ya no desliga: enlaza a la
pantalla del pedido, solo a quien la abre.

Los datos son los comunes del ticket: Edificadora Cumbre (PE) le pidió a Tubos y Conexiones
Vértice el PE-412 ($116,000.00 con IVA), el PE-415 y el PE-418 en Los Olmos y el PE-420 en Sur.
Al PE-412 están ligadas CV-1101 a CV-1105, de $18,960.20 cada una; NC-12 (-$1,160.00) acredita
solo a CV-1103, y se le pagaron $60,000.00. La hora de la app es UTC-6.
"""

import datetime
import re
from dataclasses import dataclass, field
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from compras import empresas, facturas
from compras.models import (
    Comprobante,
    Pedido,
    RenglonDeTransferencia,
    SituacionDeLaFactura,
    TipoDeComprobante,
    Transferencia,
)
from compras.tests.ligar_al_pedido import CANCELADA, LIGADA, Escenario, validado
from compras.tests.ligar_en_facturas import href_en, pestana_del_pedido
from cuentas.acciones import Accion
from cuentas.models import Cambio
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, mensajes, texto, texto_corrido
from tests.pagos_por_factura import transferencia

pytestmark = pytest.mark.django_db

CUMBRE = "ECU100101AA1"
VERTICE = "TCV120303BB2"
UTC = ZoneInfo("UTC")


def dic(dia: int) -> datetime.date:
    return datetime.date(2026, 12, dia)


def ene(dia: int) -> datetime.date:
    return datetime.date(2027, 1, dia)


@dataclass
class Caso:
    e: Escenario
    olmos: object
    sur: object
    marta: object  # liga en Los Olmos
    tomas: object  # liga en Sur
    julian: object  # liga en Los Olmos; en Sur edita pedidos sin ver costos
    elisa: object  # liga en Los Olmos; en Sur, Dirección (ve pedidos y costos)
    ruben: object  # contabilidad en Los Olmos: registra pagos y ve costos
    ines: object  # administradora, sin rol en ninguna obra
    pedidos: dict[str, Pedido] = field(default_factory=dict)

    def __getitem__(self, folio: str):
        """El pedido o la factura con ese folio, como está en la base."""
        if folio in self.pedidos:
            return Pedido.objects.select_related("obra").get(pk=self.pedidos[folio].pk)
        return Comprobante.objects.get(pk=self.e.facturas[folio].pk)

    def ligada(self, folio: str, pedido: str, importe: str = "18960.20", **datos):
        return self.e.factura(
            folio,
            importe,
            datos.pop("emitida"),
            empresa=self.e.promotora,
            emisor=VERTICE,
            pedido=self.pedidos[pedido],
            situacion=LIGADA,
            **datos,
        )

    def egreso(self, folio: str, importe: str, emitido: datetime.date, *acredita: str):
        return self.e.factura(
            folio,
            importe,
            emitido,
            empresa=self.e.promotora,
            emisor=VERTICE,
            tipo=TipoDeComprobante.EGRESO,
            acredita=acredita,
        )

    def pagar(self, pedido: str, monto: str) -> RenglonDeTransferencia:
        """Un pago sin factura al pedido, registrado el 12 Dic."""
        pagado = transferencia(self.e.admin, (self.pedidos[pedido], monto), fecha=dic(12))
        return pagado.renglones.get()

    def en_lugar_de_lo_pagado(self, pedido: str, monto: str | None) -> None:
        """Un solo pago al pedido, de `monto`, en lugar de los que tenía; con None, ninguno. Se
        va la transferencia entera: sus renglones siempre suman su monto."""
        Transferencia.objects.filter(renglones__pedido=self.pedidos[pedido]).delete()
        if monto is not None:
            self.pagar(pedido, monto)

    def poner_fechas(self, folio: str, *, vencimiento=None, programada=None) -> None:
        ahora = timezone.now()
        datos = {}
        if vencimiento:
            datos |= {
                "vencimiento_puesto": vencimiento,
                "vencimiento_puesto_por": self.ruben,
                "vencimiento_puesto_en": ahora,
            }
        if programada:
            datos |= {
                "programada_puesta": programada,
                "programada_puesta_por": self.ruben,
                "programada_puesta_en": ahora,
            }
        Comprobante.objects.filter(pk=self.e.facturas[folio].pk).update(**datos)


def caso() -> Caso:
    admin = crear_administrador("admin-del-138")
    cumbre = empresas.dar_de_alta(admin, "Edificadora Cumbre", clave="PE", rfc=CUMBRE)
    olmos, sur = crear_obra("Los Olmos"), crear_obra("Sur")
    vertice = validado(admin, "Tubos y Conexiones Vértice", VERTICE)
    e = Escenario(admin, cumbre, None, olmos, sur, None, vertice, None)
    c = Caso(
        e,
        olmos,
        sur,
        marta=con_rol(admin, crear_usuario("marta"), olmos, *_LIGA),
        tomas=con_rol(admin, crear_usuario("tomas"), sur, *_LIGA),
        julian=con_rol(
            admin,
            con_rol(admin, crear_usuario("julian"), olmos, *_LIGA),
            sur,
            Accion.EDITAR_PEDIDOS,
        ),
        elisa=con_rol(
            admin,
            con_rol(admin, crear_usuario("elisa"), olmos, *_LIGA),
            sur,
            Accion.VER_PEDIDOS,
            Accion.AUTORIZAR_PEDIDOS,
            Accion.VER_COSTOS,
        ),
        ruben=con_rol(
            admin, crear_usuario("ruben"), olmos, Accion.REGISTRAR_PAGOS, Accion.VER_COSTOS
        ),
        ines=crear_administrador("ines"),
    )
    for folio, obra, subtotal in (
        ("PE-412", olmos, "100000.00"),
        ("PE-415", olmos, "40000.00"),
        ("PE-418", olmos, "20000.00"),
        ("PE-420", sur, "30000.00"),
    ):
        c.pedidos[folio] = e.pedido(folio, obra, (("Tubería y conexiones", "1", subtotal),))
    for folio, dia in (("CV-1101", 1), ("CV-1102", 3), ("CV-1103", 5), ("CV-1104", 8)):
        c.ligada(folio, "PE-412", emitida=dic(dia))
    c.ligada("CV-1105", "PE-412", emitida=dic(10))
    c.egreso("NC-12", "1160.00", dic(6), "CV-1103")
    c.pagar("PE-412", "60000.00")
    c.poner_fechas("CV-1103", vencimiento=ene(15), programada=ene(22))
    c.poner_fechas("CV-1104", programada=ene(20))
    c.ligada("BV-1310", "PE-418", "11600.00", emitida=dic(2))
    c.ligada("BV-1311", "PE-418", "13920.00", emitida=dic(4))
    c.pagar("PE-418", "25520.00")
    c.ligada("BV-1320", "PE-420", "9280.00", emitida=dic(3))
    return c


_LIGA = (Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)


@pytest.fixture
def c():
    return caso()


def _pantalla(client, quien, pedido: Pedido):
    """«Pedidos por facturar» con `pedido` elegido, que abre `quien`: desde el ticket #161, ahí
    se desliga."""
    client.force_login(quien)
    respuesta = client.get(pestana_del_pedido(pedido))
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _desligar(client, quien, factura, pedido: Pedido, *, seguir: bool = False):
    client.force_login(quien)
    return client.post(
        reverse("compras:desligar_factura", args=[factura.pk]),
        {"pedido": pedido.pk},
        follow=seguir,
    )


def _desligados() -> list[str]:
    return list(
        Cambio.objects.filter(descripcion__startswith="Desligó")
        .order_by("pk")
        .values_list("descripcion", flat=True)
    )


# El servicio: desligar recibe el pedido de la pantalla.


def test_desligar_dos_veces_la_segunda_dice_que_ya_no_esta_ligada_a_este_pedido(c):
    facturas.desligar(c.marta, c["CV-1101"], c["PE-412"])  # control: la primera la desliga
    assert c["CV-1101"].situacion == SituacionDeLaFactura.POR_LIGAR

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.desligar(c.marta, c["CV-1101"], c["PE-412"])

    assert str(rechazo.value) == "La factura CV-1101 ya no está ligada a este pedido."
    assert _desligados() == [
        "Desligó la factura CV-1101 de Tubos y Conexiones Vértice del pedido PE-412 de Los Olmos."
    ]


def test_desligar_una_factura_que_ya_ligaron_a_otro_pedido_lo_rechaza_sin_nombrarlo(c):
    facturas.desligar(c.marta, c["CV-1103"], c["PE-412"])
    facturas.ligar(c.tomas, c["CV-1103"], c["PE-420"])

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.desligar(c.marta, c["CV-1103"], c["PE-412"])

    assert str(rechazo.value) == "La factura CV-1103 ya no está ligada a este pedido."
    assert c["CV-1103"].pedido_id == c.pedidos["PE-420"].pk


# Criterio 1: cada ligada lleva su Desligar, también las que ya no cuentan, solo a quien liga.


def _ligadas(html: str) -> str:
    return elemento(html, "[data-ligadas]")


def _de_la_ligada(html: str, factura) -> str:
    return elemento(_ligadas(html), f"[data-ligada={factura.pk}]")


def _aviso(html: str, factura) -> str:
    return elemento(_ligadas(html), f"[data-desligar={factura.pk}]")


def test_cada_ligada_trae_su_desligar_uno_por_factura_sin_casillas_ni_desligar_varias(client, c):
    html = _pantalla(client, c.marta, c["PE-412"])

    for folio in ("CV-1101", "CV-1102", "CV-1103", "CV-1104", "CV-1105"):
        ligada = _de_la_ligada(html, c[folio])
        assert len(elementos(ligada, "[data-desligar]")) == 1
        boton = texto_corrido(elemento(ligada, "[data-desligar]"))
        assert f"Desligar {folio}" in boton
    ligadas = _ligadas(html)
    assert len(elementos(ligadas, "[data-desligar]")) == 5
    assert 'type="checkbox"' not in ligadas
    # Un formulario por factura, cada uno a la suya.
    acciones = [
        reverse("compras:desligar_factura", args=[c[f].pk])
        for f in ("CV-1101", "CV-1102", "CV-1103", "CV-1104", "CV-1105")
    ]
    assert ligadas.count("<form") == 5
    assert all(ligadas.count(f'action="{a}"') == 1 for a in acciones)


def _sin_que_mueva_lo_pagado(client, c, folio: str) -> None:
    """La ligada que ya no cuenta trae su Desligar; su aviso deja a CV-1104 pagada en parte por
    $4,279.40, como hoy, y al desligarla queda por ligar con el mensaje de lo que quedó."""
    html = _pantalla(client, c.marta, c["PE-412"])
    aviso = _aviso(html, c[folio])
    assert texto(elemento(aviso, f"[data-documento={c['CV-1104'].pk}]")) == (
        "CV-1104: pagada en parte por $4,279.40."
    )
    assert not elementos(aviso, "[data-deja-de-restar]")

    respuesta = _desligar(client, c.marta, c[folio], c["PE-412"], seguir=True)

    assert c[folio].situacion == SituacionDeLaFactura.POR_LIGAR
    assert mensajes(respuesta.content.decode()) == [
        f"Desligaste {folio}: CV-1104 quedó pagada en parte por $4,279.40; saldo a favor $0.00"
    ]


def test_una_ligada_cancelada_en_el_sat_trae_su_desligar_y_no_mueve_lo_pagado(client, c):
    c.ligada("CV-1099", "PE-412", emitida=datetime.date(2026, 11, 28), sat=CANCELADA)
    html = _pantalla(client, c.marta, c["PE-412"])
    assert elementos(_de_la_ligada(html, c["CV-1099"]), "[data-marca=cancelada]")

    _sin_que_mueva_lo_pagado(client, c, "CV-1099")


def test_una_ligada_en_dolares_trae_su_desligar_y_no_mueve_lo_pagado(client, c):
    c.ligada("BV-1330", "PE-412", "500.00", emitida=dic(9), moneda="USD")
    html = _pantalla(client, c.marta, c["PE-412"])
    assert elementos(_de_la_ligada(html, c["BV-1330"]), "[data-marca=otra_moneda]")

    _sin_que_mueva_lo_pagado(client, c, "BV-1330")
    for folio in ("CV-1101", "CV-1102", "CV-1103", "CV-1104", "CV-1105"):
        assert c[folio].pedido_id == c.pedidos["PE-412"].pk


def test_una_ligada_sustituida_trae_su_desligar_y_no_mueve_lo_pagado(client, c):
    c.ligada("CV-1098", "PE-412", emitida=datetime.date(2026, 11, 27))
    c.e.factura(
        "CV-1097",
        "18960.20",
        datetime.date(2026, 11, 29),
        empresa=c.e.promotora,
        emisor=VERTICE,
        situacion=LIGADA,  # una sustituta por ligar no le quita lo que cuenta (ADR 0035)
        pedido=c.pedidos["PE-415"],
        sustituye=("CV-1098",),
    )
    html = _pantalla(client, c.marta, c["PE-412"])
    assert elementos(_de_la_ligada(html, c["CV-1098"]), "[data-marca=sustituida]")

    _sin_que_mueva_lo_pagado(client, c, "CV-1098")


def test_quien_la_ve_en_solo_lectura_no_tiene_ningun_desligar(client, c):
    html = _pantalla(client, c.ines, c["PE-412"])

    assert len(elementos(_ligadas(html), "[data-ligada]")) == 5  # sí ve las ligadas
    assert "data-desligar" not in html
    assert reverse("compras:desligar_factura", args=[c["CV-1101"].pk]) not in html
    # Control: Marta, en la misma pantalla, ve cinco.
    assert len(elementos(_pantalla(client, c.marta, c["PE-412"]), "[data-desligar]")) == 5


def test_contabilidad_no_abre_la_pestana_y_en_el_cuadre_ve_las_ligadas_sin_desligar(client, c):
    """Rubén no abre la bandeja (ticket #161): ve las facturas del pedido en el cuadre de sus
    pagos, sin desligar."""
    client.force_login(c.ruben)
    pe412 = c.pedidos["PE-412"]

    assert client.get(pestana_del_pedido(pe412)).status_code == 403
    pagos = client.get(reverse("compras:pagos_del_pedido", args=[pe412.pk])).content.decode()
    assert "CV-1101" in texto(elemento(pagos, "[data-cuadre]"))  # control: sí ve sus facturas
    assert "data-desligar" not in pagos
    assert reverse("compras:desligar_factura", args=[c["CV-1101"].pk]) not in pagos


# Criterio 2: el aviso, con cifras, antes de confirmar.


def _documentos(aviso: str) -> dict[str, str]:
    """Lo que dice el aviso de cada documento de lo por pagar, por su nombre."""
    leidos = {}
    for documento in elementos(aviso, "[data-documento]"):
        nombre, _, como = texto(documento).partition(": ")
        leidos[nombre] = como
    return leidos


def test_el_aviso_de_desligar_cv_1103_nombra_sus_fechas_su_egreso_y_como_queda_lo_pagado(client, c):
    aviso = _aviso(_pantalla(client, c.marta, c["PE-412"]), c["CV-1103"])

    assert texto(elemento(aviso, "[data-fechas]")) == (
        "Se borran el vencimiento 15 Ene 2027 y la fecha programada 22 Ene 2027, que "
        "contabilidad le puso en Pagos."
    )
    assert texto(elemento(aviso, f"[data-deja-de-restar={c['NC-12'].pk}]")) == (
        "NC-12 de \N{MINUS SIGN}$1,160.00 deja de restar."
    )
    assert _documentos(aviso) == {
        "CV-1101": "pagada.",
        "CV-1102": "pagada.",
        "CV-1104": "pagada (hoy, pagada en parte por $4,279.40).",
        "CV-1105": "pagada en parte por $3,119.40 (hoy, sin pago).",
        "Lo pedido aún sin factura ($40,159.20)": "sin pago.",
    }
    assert texto(elemento(aviso, "[data-a-favor]")) == "Saldo a favor: $0.00."


def test_el_aviso_de_desligar_cv_1101_sin_fechas_no_nombra_a_nc_12(client, c):
    aviso = _aviso(_pantalla(client, c.marta, c["PE-412"]), c["CV-1101"])

    assert not elementos(aviso, "[data-fechas]")
    assert not elementos(aviso, "[data-deja-de-restar]")
    assert "NC-12" not in aviso
    documentos = _documentos(aviso)
    assert documentos["CV-1104"] == "pagada (hoy, pagada en parte por $4,279.40)."
    assert documentos["CV-1105"] == "pagada en parte por $4,279.40 (hoy, sin pago)."


def test_el_aviso_con_una_sola_fecha_puesta_nombra_solo_esa(client, c):
    aviso = _aviso(_pantalla(client, c.marta, c["PE-412"]), c["CV-1104"])

    assert texto(elemento(aviso, "[data-fechas]")) == (
        "Se borra la fecha programada 20 Ene 2027, que contabilidad le puso en Pagos."
    )
    assert "vencimiento" not in aviso


def test_el_egreso_que_acredita_a_dos_ligadas_deja_de_restar_al_desligar_una(client, c):
    c.egreso("NC-9", "580.00", dic(9), "CV-1104", "CV-1105")
    html = _pantalla(client, c.marta, c["PE-412"])

    aviso = _aviso(html, c["CV-1105"])
    assert texto(elemento(aviso, f"[data-deja-de-restar={c['NC-9'].pk}]")) == (
        "NC-9 de \N{MINUS SIGN}$580.00 deja de restar."
    )
    # Control: desligar CV-1101 no la nombra.
    assert "NC-9" not in _aviso(html, c["CV-1101"])


def test_el_aviso_reparte_lo_pagado_con_el_total_que_ya_resta_la_retencion(client, c):
    Comprobante.objects.filter(pk=c.e.facturas["CV-1102"].pk).update(
        retenidos=D("1000.00"), total=D("17960.20")
    )
    documentos = _documentos(_aviso(_pantalla(client, c.marta, c["PE-412"]), c["CV-1103"]))

    assert documentos["CV-1104"] == "pagada (hoy, pagada en parte por $5,279.40)."
    assert documentos["CV-1105"] == "pagada en parte por $4,119.40 (hoy, sin pago)."


def test_el_aviso_con_lo_pagado_que_alcanza_a_lo_por_facturar(client, c):
    c.en_lugar_de_lo_pagado("PE-412", "80000.00")
    aviso = _aviso(_pantalla(client, c.marta, c["PE-412"]), c["CV-1103"])

    assert _documentos(aviso) == {
        "CV-1101": "pagada.",
        "CV-1102": "pagada.",
        "CV-1104": "pagada.",
        "CV-1105": "pagada (hoy, pagada en parte por $5,319.20).",
        "Lo pedido aún sin factura ($40,159.20)": "pagado en parte por $4,159.20 (hoy, sin pago).",
    }
    assert texto(elemento(aviso, "[data-a-favor]")) == "Saldo a favor: $0.00."


@pytest.mark.parametrize(("pagado", "a_favor"), [("25520.00", "$2,320.00"), ("23200.00", "$0.00")])
def test_el_aviso_dice_el_saldo_a_favor_que_dejaria_desligar(client, c, pagado, a_favor):
    c.en_lugar_de_lo_pagado("PE-418", pagado)
    aviso = _aviso(_pantalla(client, c.marta, c["PE-418"]), c["BV-1311"])

    documentos = _documentos(aviso)
    assert documentos["BV-1310"] == "pagada."
    assert documentos["Lo pedido aún sin factura ($11,600.00)"] == "pagado."
    assert texto(elemento(aviso, "[data-a-favor]")) == f"Saldo a favor: {a_favor}."


def test_el_aviso_sin_pagos_no_da_nada_por_pagado(client, c):
    c.en_lugar_de_lo_pagado("PE-412", None)
    aviso = _aviso(_pantalla(client, c.marta, c["PE-412"]), c["CV-1103"])

    assert set(_documentos(aviso).values()) == {"sin pago."}
    assert "pagad" not in texto(aviso).replace("lo pagado al", "")
    assert texto(elemento(aviso, "[data-a-favor]")) == "Saldo a favor: $0.00."


@pytest.mark.parametrize(
    ("instante", "dice"),
    [
        (datetime.datetime(2026, 12, 17, 5, 59, tzinfo=UTC), "16 Dic 2026, 23:59"),
        (datetime.datetime(2026, 12, 17, 6, 0, tzinfo=UTC), "17 Dic 2026, 00:00"),
    ],
)
def test_el_aviso_dice_la_hora_de_lo_pagado_en_la_hora_de_la_app(
    client, c, time_machine, instante, dice
):
    time_machine.move_to(instante, tick=False)

    aviso = _aviso(_pantalla(client, c.marta, c["PE-412"]), c["CV-1103"])

    assert f"Al desligar CV-1103, con lo pagado al {dice}:" in texto(aviso)
    assert timezone.get_current_timezone_name() == "America/Mexico_City"  # sin cambiarla


# Criterio 3: el aviso no impide desligar, y el mensaje sale de lo que quedó.


def test_desligar_cv_1103_vuelve_a_la_pantalla_del_pedido_con_lo_que_quedo(client, c):
    respuesta = _desligar(client, c.marta, c["CV-1103"], c["PE-412"])
    pantalla = pestana_del_pedido(c.pedidos["PE-412"], ancla="detalle")
    assert (respuesta.status_code, respuesta.url) == (302, pantalla)

    html = client.get(pantalla).content.decode()

    assert mensajes(html) == [
        "Desligaste CV-1103: CV-1105 quedó pagada en parte por $3,119.40; saldo a favor $0.00"
    ]
    cv1103 = c["CV-1103"]
    assert cv1103.situacion == SituacionDeLaFactura.POR_LIGAR
    assert (cv1103.vencimiento_puesto, cv1103.programada_puesta) == (None, None)
    encabezado = elemento(html, "[data-encabezado]")
    assert texto(elemento(encabezado, "[data-dato=falta]")) == "Falta por facturar $40,159.20"
    assert not elementos(_ligadas(html), f"[data-ligada={cv1103.pk}]")
    assert len(elementos(_ligadas(html), "[data-ligada]")) == 4


def test_un_pago_entre_pintar_y_desligar_no_lo_rechaza_y_el_mensaje_dice_lo_que_quedo(client, c):
    aviso = _aviso(_pantalla(client, c.marta, c["PE-412"]), c["CV-1103"])
    assert "pagada en parte por $3,119.40" in _documentos(aviso)["CV-1105"]
    transferencia(c.ruben, (c.pedidos["PE-412"], "10000.00"), fecha=dic(16), referencia="SPEI 2")

    respuesta = _desligar(client, c.marta, c["CV-1103"], c["PE-412"], seguir=True)

    assert mensajes(respuesta.content.decode()) == [
        "Desligaste CV-1103: CV-1105 quedó pagada en parte por $13,119.40; saldo a favor $0.00"
    ]
    assert c["CV-1103"].situacion == SituacionDeLaFactura.POR_LIGAR


def test_desligar_bv_1311_dice_el_saldo_a_favor_sin_nombrar_ninguna_pagada_en_parte(client, c):
    respuesta = _desligar(client, c.marta, c["BV-1311"], c["PE-418"])

    assert respuesta.url == pestana_del_pedido(c.pedidos["PE-418"], ancla="detalle")
    assert mensajes(client.get(respuesta.url).content.decode()) == [
        "Desligaste BV-1311: saldo a favor $2,320.00"
    ]


def test_desligar_cv_1103_con_80_000_pagados_dice_lo_pedido_aun_sin_factura_en_el_mensaje(
    client, c
):
    """Ticket #167: el mensaje nombra lo pedido aún sin factura, con el mismo reparto."""
    c.en_lugar_de_lo_pagado("PE-412", "80000.00")

    respuesta = _desligar(client, c.marta, c["CV-1103"], c["PE-412"], seguir=True)

    assert mensajes(respuesta.content.decode()) == [
        "Desligaste CV-1103: lo pedido aún sin factura quedó pagado en parte por $4,159.20; "
        "saldo a favor $0.00"
    ]


# Ticket #167 (antes, la prueba del #132 quitaba los avisos de desligar antes de buscar): en la
# pestaña con el pedido elegido no salen «cuadrar», «conciliación» ni «lo por facturar», tampoco
# en los avisos de desligar ni en el mensaje que sale al desligar.
PALABRAS_QUE_NO_SALEN = ("cuadrar", "conciliación", "lo por facturar")


def test_la_pestana_con_el_aviso_pintado_no_dice_lo_por_facturar(client, c):
    c.en_lugar_de_lo_pagado("PE-412", "80000.00")
    html = _pantalla(client, c.marta, c["PE-412"])

    # Control: el aviso sí está y nombra el importe y lo pagado.
    aviso = texto(elemento(_aviso(html, c["CV-1103"]), "[data-documento=por_facturar]"))
    assert aviso == (
        "Lo pedido aún sin factura ($40,159.20): pagado en parte por $4,159.20 (hoy, sin pago)."
    )
    pagina = texto(html).lower()
    for palabra in PALABRAS_QUE_NO_SALEN:
        assert palabra not in pagina


def test_la_pestana_con_el_mensaje_de_desligar_no_dice_lo_por_facturar(client, c):
    c.en_lugar_de_lo_pagado("PE-412", "80000.00")

    html = _desligar(client, c.marta, c["CV-1103"], c["PE-412"], seguir=True).content.decode()

    # Control: el mensaje sí salió y nombra lo pagado de lo pedido aún sin factura.
    assert "lo pedido aún sin factura quedó pagado en parte por $4,159.20" in mensajes(html)[0]
    assert elementos(html, "[data-desligar]")  # y siguen los avisos de las otras ligadas
    pagina = texto(html).lower()
    for palabra in PALABRAS_QUE_NO_SALEN:
        assert palabra not in pagina


def test_un_egreso_que_deja_de_restar_no_pide_nada_mas_que_la_confirmacion(client, c):
    html = _pantalla(client, c.marta, c["PE-412"])
    con_egreso, sin_egreso = _aviso(html, c["CV-1103"]), _aviso(html, c["CV-1101"])
    assert elementos(con_egreso, "[data-deja-de-restar]")
    assert not elementos(sin_egreso, "[data-deja-de-restar]")

    def campos(aviso: str) -> list[str]:
        return sorted(re.findall(r'<(?:input|select|textarea|button)[^>]*name="([^"]+)"', aviso))

    assert campos(con_egreso) == campos(sin_egreso) == ["csrfmiddlewaretoken", "pedido"]
    assert _desligar(client, c.marta, c["CV-1103"], c["PE-412"]).status_code == 302
    assert c["CV-1103"].situacion == SituacionDeLaFactura.POR_LIGAR


# Criterio 4: dos veces, o desde un pedido al que ya no está ligada.


def test_doble_clic_la_segunda_dice_que_ya_no_esta_ligada_y_no_deja_otro_renglon(client, c):
    primera = _desligar(client, c.marta, c["CV-1101"], c["PE-412"], seguir=True)
    assert c["CV-1101"].situacion == SituacionDeLaFactura.POR_LIGAR  # control
    assert mensajes(primera.content.decode())[0].startswith("Desligaste CV-1101:")

    segunda = _desligar(client, c.marta, c["CV-1101"], c["PE-412"], seguir=True)

    assert mensajes(segunda.content.decode()) == [
        "La factura CV-1101 ya no está ligada a este pedido."
    ]
    assert _desligados() == [
        "Desligó la factura CV-1101 de Tubos y Conexiones Vértice del pedido PE-412 de Los Olmos."
    ]


def test_reenviar_el_desligar_cuando_ya_la_ligaron_a_otro_pedido_no_toca_nada(client, c):
    _desligar(client, c.marta, c["CV-1103"], c["PE-412"], seguir=True)
    assert c["CV-1103"].situacion == SituacionDeLaFactura.POR_LIGAR  # control
    facturas.ligar(c.marta, c["CV-1103"], c["PE-415"])
    c.poner_fechas("CV-1103", programada=ene(29))
    ultimo = Cambio.objects.latest("pk")
    assert ultimo.descripcion.startswith("Ligó la factura CV-1103")

    respuesta = _desligar(client, c.marta, c["CV-1103"], c["PE-412"], seguir=True)

    assert mensajes(respuesta.content.decode()) == [
        "La factura CV-1103 ya no está ligada a este pedido."
    ]
    cv1103 = c["CV-1103"]
    assert (cv1103.situacion, cv1103.pedido_id) == (LIGADA, c.pedidos["PE-415"].pk)
    assert cv1103.programada_puesta == ene(29)
    assert Cambio.objects.latest("pk") == ultimo


def test_reenviar_cuando_la_ligaron_en_una_obra_donde_no_liga_no_es_403_ni_la_nombra(client, c):
    facturas.desligar(c.marta, c["CV-1103"], c["PE-412"])
    facturas.ligar(c.tomas, c["CV-1103"], c["PE-420"])

    respuesta = _desligar(client, c.marta, c["CV-1103"], c["PE-412"], seguir=True)

    assert respuesta.status_code == 200
    (mensaje,) = mensajes(respuesta.content.decode())
    assert mensaje == "La factura CV-1103 ya no está ligada a este pedido."
    assert "PE-420" not in mensaje and "Sur" not in mensaje
    assert c["CV-1103"].pedido_id == c.pedidos["PE-420"].pk


def test_desde_un_pedido_donde_liga_con_una_factura_de_otro_pedido_no_la_desliga(client, c):
    antes = _desligados()

    respuesta = _desligar(client, c.tomas, c["CV-1101"], c["PE-420"], seguir=True)

    assert mensajes(respuesta.content.decode()) == [
        "La factura CV-1101 ya no está ligada a este pedido."
    ]
    assert c["CV-1101"].pedido_id == c.pedidos["PE-412"].pk
    assert _desligados() == antes
    # Control: Tomás desliga BV-1320 desde el PE-420.
    assert _desligar(client, c.tomas, c["BV-1320"], c["PE-420"]).status_code == 302
    assert c["BV-1320"].situacion == SituacionDeLaFactura.POR_LIGAR


# Criterio 5: quien no liga en la obra del pedido.


@pytest.mark.parametrize("quien", ["ruben", "ines"])
def test_quien_no_liga_en_la_obra_del_pedido_recibe_403_y_no_desliga(client, c, quien):
    assert _desligar(client, getattr(c, quien), c["CV-1104"], c["PE-412"]).status_code == 403
    assert c["CV-1104"].situacion == LIGADA
    # Control: Marta, con el mismo envío, la desliga.
    assert _desligar(client, c.marta, c["CV-1104"], c["PE-412"]).status_code == 302
    assert c["CV-1104"].situacion == SituacionDeLaFactura.POR_LIGAR


def test_quien_edita_pedidos_sin_ver_costos_recibe_403(client, c):
    assert _desligar(client, c.julian, c["BV-1320"], c["PE-420"]).status_code == 403
    assert c["BV-1320"].situacion == LIGADA
    # Control: Tomás, que liga en Sur, la desliga.
    assert _desligar(client, c.tomas, c["BV-1320"], c["PE-420"]).status_code == 302
    assert c["BV-1320"].situacion == SituacionDeLaFactura.POR_LIGAR


def test_una_factura_que_salio_de_la_app_entre_pintar_y_desligar_da_404(client, c):
    _pantalla(client, c.marta, c["PE-412"])
    cv1104 = c["CV-1104"]
    # Salió de la app (`proveedores._sacar_de_la_app` la borra; quitar la validación no deja
    # hacerlo con ligadas, así que aquí se borra directo).
    Comprobante.objects.filter(pk=cv1104.pk).delete()

    assert _desligar(client, c.marta, cv1104, c["PE-412"]).status_code == 404
    assert _desligados() == []
    # Control: el mismo envío, con una que sigue en la app, la desliga.
    assert _desligar(client, c.marta, c["CV-1105"], c["PE-412"]).status_code == 302
    assert c["CV-1105"].situacion == SituacionDeLaFactura.POR_LIGAR


@pytest.mark.parametrize("enviado", [None, "", "abc", "-1", "999999"])
def test_un_pedido_enviado_que_no_se_lee_o_no_existe_da_404(client, c, enviado):
    client.force_login(c.marta)
    url = reverse("compras:desligar_factura", args=[c["CV-1105"].pk])

    respuesta = client.post(url, {} if enviado is None else {"pedido": enviado})

    assert respuesta.status_code == 404
    assert _desligados() == []
    # Control: con el pedido de la pantalla, la desliga.
    assert _desligar(client, c.marta, c["CV-1105"], c["PE-412"]).status_code == 302


# Criterio 6: «Ligadas» de la bandeja ya no desliga; enlaza a la pantalla del pedido.


def _en_ligadas(client, quien, factura) -> str:
    client.force_login(quien)
    respuesta = client.get(
        reverse("compras:facturas"),
        {"empresa": factura.empresa_id, "pestana": "ligadas", "factura": factura.pk},
    )
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _a_la_pantalla(pedido: Pedido) -> str:
    """El enlace de «Ligadas»: la pestaña «Pedidos por facturar» con su pedido elegido."""
    return pestana_del_pedido(pedido, ancla="detalle")


def test_ligadas_de_la_bandeja_no_desliga_y_enlaza_a_la_pantalla_del_pedido(client, c):
    html = _en_ligadas(client, c.marta, c["CV-1104"])

    assert "data-desligar" not in html and "Desligar" not in html
    assert reverse("compras:desligar_factura", args=[c["CV-1104"].pk]) not in html
    enlace = elemento(elemento(html, "[data-detalle]"), "[data-a-la-pantalla]")
    assert href_en(enlace, "[data-a-la-pantalla]") == _a_la_pantalla(c["PE-412"])
    pantalla = client.get(_a_la_pantalla(c["PE-412"])).content.decode()
    assert elementos(pantalla, f"[data-desligar={c['CV-1104'].pk}]")  # control


def test_el_enlace_de_ligadas_sale_solo_a_quien_abre_la_pantalla(client, c):
    bv1320, pe420 = c["BV-1320"], c["PE-420"]

    marta = elemento(_en_ligadas(client, c.marta, bv1320), "[data-detalle]")
    assert texto(elemento(marta, "[data-ligada]")).startswith("Ligada a un pedido de otra obra")
    assert "data-a-la-pantalla" not in marta and "PE-420" not in marta

    julian = elemento(_en_ligadas(client, c.julian, bv1320), "[data-detalle]")
    assert texto(elemento(julian, "[data-ligada]")).startswith("Ligada al pedido PE-420 · Sur")
    assert reverse("compras:pedido", args=[pe420.pk]) in elemento(julian, "[data-ligada]")
    assert "data-a-la-pantalla" not in julian

    for quien, desliga in ((c.elisa, False), (c.ines, False), (c.tomas, True)):
        detalle = elemento(_en_ligadas(client, quien, bv1320), "[data-detalle]")
        assert href_en(detalle, "[data-a-la-pantalla]") == _a_la_pantalla(pe420)
        pantalla = client.get(_a_la_pantalla(pe420))
        assert pantalla.status_code == 200
        assert bool(elementos(pantalla.content.decode(), "[data-desligar]")) is desliga
    ines = elemento(_en_ligadas(client, c.ines, bv1320), "[data-detalle]")
    assert texto(elemento(ines, "[data-ligada]")).startswith("Ligada a un pedido de otra obra")


@pytest.mark.parametrize("pestana", ["por_ligar", "ligadas", "no_son_de_pedido", "egresos_y_pagos"])
def test_nadie_ve_un_desligar_en_ninguna_pestana_de_la_bandeja(client, c, pestana):
    facturas.desligar(c.marta, c["CV-1101"], c["PE-412"])  # para que «Por ligar» no esté vacía
    for quien in (c.marta, c.julian, c.elisa, c.tomas, c.ines):
        client.force_login(quien)
        html = client.get(
            reverse("compras:facturas"), {"empresa": c.e.promotora.pk, "pestana": pestana}
        ).content.decode()
        assert "data-desligar" not in html
        assert "/desligar/" not in html
        assert elementos(html, "[data-pestana]")  # control: la bandeja se pintó


# Criterio 7: el historial, un renglón por factura desligada.


def test_cada_factura_desligada_deja_su_renglon_en_el_historial(client, c):
    _desligar(client, c.marta, c["CV-1103"], c["PE-412"])
    _desligar(client, c.marta, c["CV-1101"], c["PE-412"])
    _desligar(client, c.marta, c["CV-1101"], c["PE-412"])  # el rechazo no deja renglón

    assert _desligados() == [
        "Desligó la factura CV-1103 de Tubos y Conexiones Vértice del pedido PE-412 de Los Olmos.",
        "Desligó la factura CV-1101 de Tubos y Conexiones Vértice del pedido PE-412 de Los Olmos.",
    ]


# Consultas fijas: el aviso no crece con las ligadas.


def test_los_avisos_se_calculan_en_un_numero_fijo_de_consultas(client, c):
    def consultas() -> int:
        with CaptureQueriesContext(connection) as capturadas:
            _pantalla(client, c.marta, c["PE-412"])
        return len(capturadas)

    consultas()  # la primera, con lo que la sesión lee una sola vez
    con_cinco = consultas()
    for dia in (11, 12, 13):
        c.ligada(f"CV-11{dia}", "PE-412", "1160.00", emitida=dic(dia))
    c.egreso("NC-20", "116.00", dic(14), "CV-1111")

    assert consultas() == con_cinco
