"""«Revisar estatus de las marcadas» en la barra de «Pedidos por facturar» (ticket #139 de la spec
#129; ahí desde el ticket #161 de la spec #150): consulta al SAT las marcadas con su cadena de
sustituciones y, después, los egresos que empezarían a restar con cada una sola o con todas juntas
(`cuadre.como_quedarian`), con los que los siguen en su cadena; nada más. Con los límites de hoy,
sin el turno de los trabajos pesados, y de vuelta a la pestaña con la selección. Los datos son los
del ticket."""

import datetime
import re
from urllib.parse import parse_qs, urlsplit

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from archivos import turno
from cfdi.memoria import CANCELADO
from compras import cuadre, empresas, facturas, proveedores
from compras.models import Comprobante, Proveedor, SituacionDeLaFactura, TipoDeComprobante
from compras.tests.ligar_al_pedido import CANCELADA, LIGADA, SIN_CONSULTAR, VIGENTE, Escenario, dia
from compras.tests.ligar_en_facturas import pestana_del_pedido
from cuentas.acciones import Accion
from cuentas.tests.montos import MENOS
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, elementos, mensajes, texto
from tests.envio import a_donde_envia, envio_al_abrir

pytestmark = pytest.mark.django_db

ENCINAL = "CEN100101AA1"
BAJIO = "MBA120303AB1"
EL_5_DIC = timezone.make_aware(datetime.datetime(2026, 12, 5, 10))
CIFRAS_CAMBIARON = "Las cifras cambiaron: se reordenaron las candidatas."


def _uuid(folio: str) -> str:
    """El del ticket: «00000000-0000-4000-8000-00000000» y los cuatro dígitos del folio o, en
    los egresos, «00» y sus dos dígitos."""
    return f"00000000-0000-4000-8000-00000000{folio.rpartition('-')[2]:0>4}"


class _Datos(Escenario):
    """Los datos comunes del ticket, sobre los ayudantes de `ligar_al_pedido`."""

    def comprobante(self, folio: str, importe: str, emitido, **kw) -> Comprobante:
        """Con el UUID del ticket y, si el SAT ya respondió, consultado el 5 Dic."""
        c = self.factura(folio, importe, emitido, emisor=BAJIO, **kw)
        consultado = {} if kw.get("sat", VIGENTE) is SIN_CONSULTAR else {"consultado_en": EL_5_DIC}
        Comprobante.objects.filter(pk=c.pk).update(uuid=_uuid(folio), **consultado)
        c.refresh_from_db()
        self.facturas[folio] = c
        return c

    def egreso_(self, folio: str, importe: str, emitido, **kw) -> Comprobante:
        return self.comprobante(folio, importe, emitido, tipo=TipoDeComprobante.EGRESO, **kw)

    def __getitem__(self, folio: str) -> Comprobante:
        return self.facturas[folio]


def _datos(sat, *, bv_1312=VIGENTE) -> _Datos:
    """Los del ticket; el SAT simulado (`sat`) responde lo mismo que ya dijo de cada uno: «Vigente»,
    salvo BV-1305 y NC-27, cancelados."""
    admin = crear_administrador("admin-del-139")
    encinal = empresas.dar_de_alta(admin, "Constructora Encinal", clave="CE", rfc=ENCINAL)
    arce = crear_obra("Torre Arce")
    bajio = proveedores.dar_de_alta(admin, "Materiales del Bajío", rfc=BAJIO)
    Proveedor.objects.filter(pk=bajio.pk).update(validado_en=timezone.now(), validado_por=admin)
    bajio.refresh_from_db()
    d = _Datos(admin, encinal, None, arce, None, None, bajio, None)
    # $20,000.00 más IVA de 16 %: $23,200.00.
    pe412 = d.pedido("PE-412", arce, (("Block hueco 15 cm", "1000", "20.00"),))
    d.comprobante("BV-1300", "5800.00", dia(11, 28), pedido=pe412, situacion=LIGADA)
    d.comprobante("BV-1305", "4640.00", dia(11, 30), sat=CANCELADA)
    d.comprobante("BV-1310", "6960.00", dia(12, 3))
    d.comprobante("BV-1311", "4640.00", dia(12, 2), sustituye=("BV-1305",))
    d.comprobante("BV-1312", "3480.00", dia(12, 4), sat=bv_1312)
    d.comprobante("BV-1316", "4640.00", dia(12, 6))
    # NC-21 se emitió antes que BV-1312: el orden de las preguntas no es solo el de las fechas.
    d.egreso_("NC-21", "580.00", dia(12, 3), acredita=("BV-1310",))
    d.egreso_("NC-27", "580.00", dia(12, 8), sat=CANCELADA, sustituye=("NC-21",))
    d.egreso_("NC-22", "348.00", dia(12, 9), acredita=("BV-1311", "BV-1312"))
    d.egreso_("NC-24", "116.00", dia(12, 10), acredita=("BV-1316",))
    d.tomas = con_rol(admin, crear_usuario("tomas"), arce, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS)
    d.paula = con_rol(admin, crear_usuario("paula"), arce, Accion.VER_PAGOS, Accion.VER_COSTOS)
    d.ines = crear_administrador("ines")
    for cancelado in ("BV-1305", "NC-27"):
        sat.responder(d[cancelado].uuid, CANCELADO)
    return d


@pytest.fixture
def d(sat_en_memoria):
    return _datos(sat_en_memoria)


def _pantalla(pedido, **seleccion) -> str:
    """«Pedidos por facturar» con `pedido` elegido y esta selección (`marcada=[…]`,
    `desplegada=[…]`): desde el ticket #161, ahí se revisa el estatus de las marcadas."""
    pares = [(clave, f.pk) for clave, facturas in seleccion.items() for f in facturas]
    return pestana_del_pedido(pedido, pares)


def _revisar(
    client,
    quien,
    d,
    *,
    marcadas=("BV-1310", "BV-1311", "BV-1312"),
    desplegadas=("BV-1316",),
    follow=False,
):
    """Pulsa «Revisar estatus de las marcadas» en la pestaña con PE-412 y esta selección."""
    client.force_login(quien)
    return client.post(
        reverse("compras:revisar_estatus_de_las_marcadas", args=[d.pe412.pk]),
        {
            "marcada": [d[f].pk for f in marcadas],
            "desplegada": [d[f].pk for f in desplegadas],
        },
        follow=follow,
    )


def _html(respuesta) -> str:
    assert respuesta.status_code == 200, respuesta.status_code
    return respuesta.content.decode()


def _preguntados(sat, d) -> list[str]:
    """Los folios por los que se le preguntó al SAT, en orden."""
    folios = {c.uuid.upper(): folio for folio, c in d.facturas.items()}
    return [folios[re.search(r"[?&]id=([^&]+)", x)[1].upper()] for x in sat.expresiones]


def _consultado_en(d, folio: str):
    return Comprobante.objects.get(pk=d[folio].pk).consultado_en


# El botón consulta las marcadas con su cadena y, después, los egresos que nombran sus filas o la
# suma con los que los siguen en su cadena; nada más.


def test_consulta_primero_las_marcadas_con_su_cadena_y_luego_sus_egresos(client, d, sat_en_memoria):
    html = _html(_revisar(client, d.tomas, d, follow=True))

    preguntados = _preguntados(sat_en_memoria, d)
    assert len(preguntados) == 7
    assert set(preguntados[:4]) == {"BV-1310", "BV-1311", "BV-1305", "BV-1312"}
    assert set(preguntados[4:]) == {"NC-21", "NC-27", "NC-22"}
    assert "El SAT respondió por los 7 comprobantes." in mensajes(html)


def test_no_consulta_la_desplegada_sin_marcar_ni_su_egreso_ni_las_ligadas(
    client, d, sat_en_memoria
):
    _revisar(client, d.tomas, d)

    preguntados = _preguntados(sat_en_memoria, d)
    assert "BV-1310" in preguntados  # control
    for folio in ("BV-1316", "NC-24", "BV-1300"):
        assert folio not in preguntados


def test_con_solo_la_desplegada_marcada_consulta_ella_y_su_egreso(client, d, sat_en_memoria):
    html = _html(_revisar(client, d.tomas, d, marcadas=("BV-1316",), follow=True))

    assert _preguntados(sat_en_memoria, d) == ["BV-1316", "NC-24"]
    assert "El SAT respondió por los 2 comprobantes." in mensajes(html)


def test_el_egreso_de_dos_no_se_consulta_con_una_sola_y_el_mensaje_va_en_singular(
    client, d, sat_en_memoria
):
    """NC-22 también acredita a BV-1311: con BV-1312 sola no empezaría a restar."""
    html = _html(_revisar(client, d.tomas, d, marcadas=("BV-1312",), follow=True))

    assert _preguntados(sat_en_memoria, d) == ["BV-1312"]
    assert "El SAT respondió por el comprobante." in mensajes(html)


def test_una_ligada_enviada_como_marcada_no_se_consulta(client, d, sat_en_memoria):
    """Solo cuentan las marcadas que son candidatas: BV-1300 ya está ligada."""
    _revisar(client, d.tomas, d, marcadas=("BV-1300", "BV-1316"))

    assert _preguntados(sat_en_memoria, d) == ["BV-1316", "NC-24"]


# Los límites de hoy, primero las marcadas, y lo que no alcanza sigue como estaba.


def test_con_5_s_por_consulta_responde_por_las_cinco_primeras(client, d, sat_en_memoria):
    sat_en_memoria.tarda = 5
    html = _html(_revisar(client, d.tomas, d, follow=True))

    assert (
        "El SAT respondió por 5 de los 7 comprobantes: los demás siguen como estaban."
        in mensajes(html)
    )
    for folio in ("BV-1310", "BV-1311", "BV-1305", "BV-1312"):
        assert _consultado_en(d, folio) != EL_5_DIC, folio
    egresos = [_consultado_en(d, folio) for folio in ("NC-21", "NC-27", "NC-22")]
    assert egresos.count(EL_5_DIC) == 2


def test_con_5_01_s_por_consulta_no_responde_por_ninguna(client, d, sat_en_memoria):
    sat_en_memoria.tarda = 5.01
    html = _html(_revisar(client, d.tomas, d, follow=True))

    assert (
        "El SAT respondió por 0 de los 7 comprobantes: los demás siguen como estaban."
        in mensajes(html)
    )
    for folio in ("BV-1310", "BV-1311", "BV-1305", "BV-1312", "NC-21", "NC-27", "NC-22"):
        assert _consultado_en(d, folio) == EL_5_DIC, folio


def test_la_que_el_sat_no_contesta_sigue_como_estaba(client, d, sat_en_memoria):
    sat_en_memoria.sin_respuesta.add(d["BV-1311"].uuid.upper())
    html = _html(_revisar(client, d.tomas, d, follow=True))

    assert (
        "El SAT respondió por 6 de los 7 comprobantes: los demás siguen como estaban."
        in mensajes(html)
    )
    bv_1311 = Comprobante.objects.get(pk=d["BV-1311"].pk)
    assert (bv_1311.estatus, bv_1311.consultado_en) == ("Vigente", EL_5_DIC)
    for folio in ("BV-1310", "BV-1305", "BV-1312", "NC-21", "NC-27", "NC-22"):
        assert _consultado_en(d, folio) != EL_5_DIC, folio


def test_no_espera_el_turno_de_los_trabajos_pesados(client, d, sat_en_memoria, monkeypatch):
    """Una subida de XML en curso tiene el turno: si la revisión lo pidiera, contestaría 503."""
    control = _html(_revisar(client, d.tomas, d, follow=True))
    assert "El SAT respondió por los 7 comprobantes." in mensajes(control)

    monkeypatch.setattr(turno, "ESPERA", 0.05)
    with turno.de_uno_en_uno():
        html = _html(_revisar(client, d.tomas, d, follow=True))

    assert "El SAT respondió por los 7 comprobantes." in mensajes(html)


# Después de consultar, la pantalla vuelve con la selección.


def test_vuelve_a_la_pestana_con_las_marcadas_y_las_desplegadas(client, d):
    respuesta = _revisar(client, d.tomas, d)

    assert respuesta.status_code == 302
    destino = urlsplit(respuesta["Location"])
    assert destino.path == reverse("compras:facturas")
    seleccion = parse_qs(destino.query)
    assert seleccion["pedido"] == [str(d.pe412.pk)]
    assert sorted(seleccion["marcada"]) == sorted(
        str(d[f].pk) for f in ("BV-1310", "BV-1311", "BV-1312")
    )
    assert seleccion["desplegada"] == [str(d["BV-1316"].pk)]
    html = _html(client.get(respuesta["Location"]))
    for folio in ("BV-1310", "BV-1311", "BV-1312"):
        assert _marcada(html, d, folio), folio
    assert not _marcada(html, d, "BV-1316")
    assert elementos(_candidata(html, d, "BV-1316"), "[data-cuerpo]")


def _candidata(html: str, d, folio: str) -> str:
    return elemento(elemento(html, "[data-facturas-por-ligar]"), f"[data-candidata={d[folio].pk}]")


def _marcada(html: str, d, folio: str) -> bool:
    return " checked" in elemento(_candidata(html, d, folio), "[data-casilla]")


def _orden(html: str) -> list[int]:
    return [
        int(re.search(r'data-candidata="(\d+)"', c)[1])
        for c in elementos(elemento(html, "[data-facturas-por-ligar]"), "[data-candidata]")
    ]


# La marcada que sale cancelada se queda en su lugar, marcada, con su estatus, sin poder ligarse y
# con su motivo.


def test_la_marcada_que_sale_cancelada_se_queda_marcada_con_su_motivo(client, d, sat_en_memoria):
    client.force_login(d.tomas)
    antes = _orden(_html(client.get(_pantalla(d.pe412))))
    sat_en_memoria.responder(d["BV-1312"].uuid, CANCELADO)

    html = _html(_revisar(client, d.tomas, d, follow=True))

    assert _orden(html) == antes
    bv_1312 = _candidata(html, d, "BV-1312")
    assert _marcada(html, d, "BV-1312")
    assert texto(elemento(bv_1312, "[data-estatus]")) == "Cancelado"
    assert (
        texto(elemento(bv_1312, "[data-ya-no-se-liga]"))
        == "La factura BV-1312 está cancelada en el SAT: ya no se liga."
    )
    for folio in ("BV-1310", "BV-1311"):  # control
        assert _marcada(html, d, folio), folio
        assert "data-ya-no-se-liga" not in _candidata(html, d, folio), folio


def test_la_marcada_que_sale_cancelada_no_entra_a_la_suma_ni_al_boton(client, d, sat_en_memoria):
    """«Sin poder ligarse»: la suma y el botón son los de BV-1310 y BV-1311. De $17,400.00 que
    faltan, menos $6,960.00 y $4,640.00, más NC-21 ($580.00, de BV-1310): $6,380.00. NC-22 acredita
    a BV-1311 y a BV-1312: con BV-1312 fuera ya no empieza a restar."""
    client.force_login(d.tomas)
    las_tres = [d[f] for f in ("BV-1310", "BV-1311", "BV-1312")]
    antes = elemento(_html(client.get(_pantalla(d.pe412, marcada=las_tres))), "[data-barra]")
    sat_en_memoria.responder(d["BV-1312"].uuid, CANCELADO)

    html = _html(_revisar(client, d.tomas, d, follow=True))

    lo_marcado = elemento(html, "[data-barra]")
    assert _marcada(html, d, "BV-1312")
    assert texto(elemento(lo_marcado, "[data-renglon=falta]")) == "falta por facturar $6,380.00"
    assert texto(elemento(lo_marcado, "[data-renglon=egresos]")) == (
        f"con el egreso NC-21 de {MENOS}$580.00"
    )
    assert texto(elemento(lo_marcado, "[data-ligar-marcadas]")) == "Ligar 2 facturas"
    # Control: antes de la revisión contaban las tres, con NC-22.
    assert texto(elemento(antes, "[data-renglon=falta]")) == "falta por facturar $3,248.00"
    assert "NC-22" in texto(elemento(antes, "[data-renglon=egresos]"))
    assert texto(elemento(antes, "[data-ligar-marcadas]")) == "Ligar 3 facturas"


def test_la_marcada_que_ya_estaba_cancelada_al_pulsar_sigue_marcada_y_se_vuelve_a_consultar(
    client, sat_en_memoria
):
    """La segunda pulsada: BV-1312 ya estaba cancelada, y sigue marcada, cuando Tomás vuelve a
    pulsar «Revisar estatus de las marcadas». No sale de la selección ni deja de consultarse."""
    d = _datos(sat_en_memoria, bv_1312=CANCELADA)
    sat_en_memoria.responder(d["BV-1312"].uuid, CANCELADO)

    respuesta = _revisar(
        client, d.tomas, d, marcadas=("BV-1310", "BV-1312"), desplegadas=("BV-1305",)
    )

    # BV-1305, cancelada y sin marcar, no es candidata: no vuelve (control).
    vuelve = parse_qs(urlsplit(respuesta["Location"]).query)
    assert vuelve["marcada"] == [str(d["BV-1310"].pk), str(d["BV-1312"].pk)]
    assert "desplegada" not in vuelve
    assert "BV-1312" in _preguntados(sat_en_memoria, d)
    html = _html(client.get(respuesta["Location"]))
    assert _marcada(html, d, "BV-1312")
    assert (
        texto(elemento(_candidata(html, d, "BV-1312"), "[data-ya-no-se-liga]"))
        == "La factura BV-1312 está cancelada en el SAT: ya no se liga."
    )


def _ligar(client, d, *folios):
    """Abre la pantalla de PE-412 con `folios` marcadas y pulsa el botón de ligar (#137)."""
    client.force_login(d.tomas)
    envio = envio_al_abrir(
        client, _pantalla(d.pe412, marcada=[d[f] for f in folios]), boton="[data-ligar-marcadas]"
    )
    return client.post(reverse("compras:ligar_facturas", args=[d.pe412.pk]), envio, follow=True)


def _situaciones(d, *folios) -> dict[str, tuple[str, int | None]]:
    return {
        f: tuple(Comprobante.objects.filter(pk=d[f].pk).values_list("situacion", "pedido")[0])
        for f in folios
    }


def test_ligar_con_la_cancelada_marcada_se_rechaza_entero_y_al_desmarcarla_se_ligan_las_otras(
    client, d, sat_en_memoria
):
    sat_en_memoria.responder(d["BV-1312"].uuid, CANCELADO)
    _revisar(client, d.tomas, d)
    por_ligar = (SituacionDeLaFactura.POR_LIGAR, None)

    con_ella = _html(_ligar(client, d, "BV-1310", "BV-1311", "BV-1312"))

    motivos = elementos(elemento(con_ella, "[data-no-se-ligo]"), "[data-motivo]")
    assert [texto(m) for m in motivos] == [
        "La factura BV-1312 está cancelada en el SAT: ya no se liga."
    ]
    assert _situaciones(d, "BV-1310", "BV-1311", "BV-1312") == {
        "BV-1310": por_ligar,
        "BV-1311": por_ligar,
        "BV-1312": por_ligar,
    }

    _ligar(client, d, "BV-1310", "BV-1311")

    assert _situaciones(d, "BV-1310", "BV-1311", "BV-1312") == {
        "BV-1310": (LIGADA, d.pe412.pk),
        "BV-1311": (LIGADA, d.pe412.pk),
        "BV-1312": por_ligar,
    }


def test_el_motivo_es_el_mismo_con_el_que_se_rechaza_ligarla(d, sat_en_memoria):
    sat_en_memoria.responder(d["BV-1312"].uuid, CANCELADO)
    facturas.revisar_estatus(
        [Comprobante.objects.select_related("empresa").get(pk=d["BV-1312"].pk)]
    )

    with pytest.raises(facturas.FacturaRechazada) as rechazo:
        facturas.ligar(d.tomas, Comprobante.objects.get(pk=d["BV-1312"].pk), d.pe412)
    assert str(rechazo.value) == "La factura BV-1312 está cancelada en el SAT: ya no se liga."


# Si cambió algún estatus, la pantalla se repinta con todo recalculado y lo dice; si no, no.


def test_la_marcada_que_sale_cancelada_cambia_las_cifras(client, d, sat_en_memoria):
    sat_en_memoria.responder(d["BV-1312"].uuid, CANCELADO)

    html = _html(_revisar(client, d.tomas, d, follow=True))

    assert CIFRAS_CAMBIARON in mensajes(html)


def _egresos_de_la_barra(html: str) -> str:
    """El renglón de la barra con los egresos que empezarían a restar al ligar las marcadas."""
    return texto(elemento(elemento(html, "[data-barra]"), "[data-renglon=egresos]"))


def test_el_egreso_que_sale_cancelado_cambia_las_cifras_y_ya_no_empieza_a_restar(
    client, d, sat_en_memoria
):
    bv_1310 = d["BV-1310"]
    antes = cuadre.como_quedaria(d.pe412, mas=[bv_1310]).empiezan_a_restar
    assert [e.egreso.folio_mostrado for e in antes] == ["NC-21"]  # control
    client.force_login(d.tomas)
    seleccion = {"marcada": [d[f] for f in ("BV-1310", "BV-1311", "BV-1312")]}
    al_pintar = _html(client.get(_pantalla(d.pe412, **seleccion, desplegada=[d["BV-1316"]])))
    assert "NC-21" in _egresos_de_la_barra(al_pintar)
    sat_en_memoria.responder(d["NC-21"].uuid, CANCELADO)

    html = _html(_revisar(client, d.tomas, d, follow=True))

    assert CIFRAS_CAMBIARON in mensajes(html)
    assert cuadre.como_quedaria(d.pe412, mas=[bv_1310]).empiezan_a_restar == []
    # La barra se recalcula: NC-21 ya no empieza a restar; NC-22 sí (control).
    assert "NC-21" not in _egresos_de_la_barra(html)
    assert "NC-22" in _egresos_de_la_barra(html)


def test_si_todos_siguen_vigentes_no_lo_dice(client, d):
    html = _html(_revisar(client, d.tomas, d, follow=True))

    assert "El SAT respondió por los 7 comprobantes." in mensajes(html)  # control
    assert CIFRAS_CAMBIARON not in html


def test_la_que_pasa_de_sin_consultar_a_vigente_no_cambia_las_cifras(client, sat_en_memoria):
    d = _datos(sat_en_memoria, bv_1312=SIN_CONSULTAR)
    assert Comprobante.objects.get(pk=d["BV-1312"].pk).estatus == "Sin consultar"

    html = _html(_revisar(client, d.tomas, d, follow=True))

    assert Comprobante.objects.get(pk=d["BV-1312"].pk).estatus == "Vigente"
    assert CIFRAS_CAMBIARON not in html


# El botón solo lo tiene quien liga en la obra del pedido, y sin marcadas no consulta nada.


def test_solo_quien_liga_tiene_el_boton(client, d):
    """En la barra de las marcadas, que quien solo compara también tiene (ticket #155)."""
    marcada = {"marcada": [d["BV-1310"]]}
    client.force_login(d.tomas)
    tomas = _html(client.get(_pantalla(d.pe412, **marcada)))
    boton = elemento(elemento(tomas, "[data-barra]"), "[data-revisar-marcadas]")
    assert texto(boton) == "Revisar estatus"

    # Inés, administradora sin rol en la obra, solo compara: tiene la barra, sin el botón.
    client.force_login(d.ines)
    html = _html(client.get(_pantalla(d.pe412, **marcada)))
    assert "data-revisar-marcadas" not in html
    # Control: su barra sí sale, de quien solo compara, con «Ver comparación».
    barra = elemento(html, "[data-barra]")
    assert texto(elemento(barra, "[data-solo-compara]")) == "Solo lectura: comparas, no ligas"
    assert elementos(barra, "[data-ver-comparacion]")
    # Paula, que ve pagos y costos en la obra, no abre la bandeja: ni la pestaña ni el botón.
    client.force_login(d.paula)
    assert client.get(_pantalla(d.pe412, **marcada)).status_code == 403


@pytest.mark.parametrize("quien", ["paula", "ines"])
def test_quien_no_liga_recibe_403_y_no_se_consulta_nada(client, d, sat_en_memoria, quien):
    respuesta = _revisar(client, getattr(d, quien), d, marcadas=("BV-1310",))

    assert respuesta.status_code == 403
    assert sat_en_memoria.expresiones == []
    assert _revisar(client, d.tomas, d, marcadas=("BV-1310",)).status_code == 302  # control


def test_sin_marcadas_no_consulta_nada(client, d, sat_en_memoria):
    html = _html(_revisar(client, d.tomas, d, marcadas=(), follow=True))

    assert sat_en_memoria.expresiones == []
    assert "Marca las facturas cuyo estatus quieres revisar." in mensajes(html)


def test_quien_no_tiene_rol_en_la_obra_recibe_404_y_no_se_consulta_nada(client, d, sat_en_memoria):
    otra = crear_obra("Casa Olmo")
    ximena = con_rol(
        d.admin, crear_usuario("ximena"), otra, Accion.EDITAR_PEDIDOS, Accion.VER_COSTOS
    )

    assert _revisar(client, ximena, d, marcadas=("BV-1310",)).status_code == 404
    assert sat_en_memoria.expresiones == []


def test_el_boton_envia_las_casillas_con_su_token_contra_la_falsificacion(d, sat_en_memoria):
    """El botón va en el formulario de la selección: envía por POST las casillas marcadas y las
    desplegadas, con el token de CSRF del formulario. Se envía con el método y a la dirección que
    dice el botón: por GET, la vista contesta 405."""
    navegador = Client(enforce_csrf_checks=True)
    navegador.force_login(d.tomas)
    seleccion = {"marcada": [d["BV-1316"]], "desplegada": [d["BV-1316"]]}
    html = _html(navegador.get(_pantalla(d.pe412, **seleccion)))
    formulario = elemento(html, "[data-casillas]")
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', formulario)[1]
    metodo, direccion = a_donde_envia(html, "[data-casillas]", "[data-revisar-marcadas]")

    respuesta = getattr(navegador, metodo)(
        direccion,
        {
            "csrfmiddlewaretoken": token,
            "marcada": [d["BV-1316"].pk],
            "desplegada": re.findall(r'name="desplegada" value="(\d+)"', formulario),
        },
    )

    assert metodo == "post"
    assert direccion == reverse("compras:revisar_estatus_de_las_marcadas", args=[d.pe412.pk])
    assert respuesta.status_code == 302
    assert _preguntados(sat_en_memoria, d) == ["BV-1316", "NC-24"]


def test_por_get_no_se_consulta_nada(client, d, sat_en_memoria):
    client.force_login(d.tomas)
    revisar = reverse("compras:revisar_estatus_de_las_marcadas", args=[d.pe412.pk])

    assert client.get(revisar, {"marcada": [d["BV-1316"].pk]}).status_code == 405
    assert sat_en_memoria.expresiones == []


def test_la_marcada_sustituida_tambien_se_queda_con_su_motivo(client, d):
    """BV-1319, que se sube después, sustituye a BV-1311. Sin marcar, BV-1311 ya no sale."""
    d.comprobante("BV-1319", "4640.00", dia(12, 11), sustituye=("BV-1311",))
    client.force_login(d.tomas)

    marcada = _html(client.get(_pantalla(d.pe412, marcada=[d["BV-1311"]])))
    sin_marcar = _html(client.get(_pantalla(d.pe412)))

    assert texto(elemento(_candidata(marcada, d, "BV-1311"), "[data-ya-no-se-liga]")) == (
        "La factura BV-1311 está sustituida por BV-1319: ya no se liga. Liga BV-1319 en su lugar."
    )
    assert "data-ya-no-se-liga" not in _candidata(marcada, d, "BV-1319")  # control
    assert f'data-candidata="{d["BV-1311"].pk}"' not in sin_marcar
    assert f'data-candidata="{d["BV-1319"].pk}"' in sin_marcar  # control
    # La cancelada que no se marcó tampoco sale.
    assert f'data-candidata="{d["BV-1305"].pk}"' not in marcada


# En un número fijo de lecturas, sean cuantas sean las marcadas.


def _lecturas(client, d, marcadas) -> int:
    """Las consultas de «Revisar estatus de las marcadas» con `marcadas`, sin los UPDATE: se
    guarda, una por una, la respuesta de cada comprobante por el que respondió el SAT."""
    client.force_login(d.tomas)
    revisar = reverse("compras:revisar_estatus_de_las_marcadas", args=[d.pe412.pk])
    with CaptureQueriesContext(connection) as consultas:
        respuesta = client.post(revisar, {"marcada": [d[f].pk for f in marcadas]})
    assert respuesta.status_code == 302
    return sum(1 for q in consultas if not q["sql"].startswith("UPDATE"))


def test_las_lecturas_no_crecen_con_las_marcadas(client, d):
    """Con 2 y con 12 marcadas, cada una con la factura a la que sustituye en su cadena y un
    egreso propio que empezaría a restar con ella."""
    folios = []
    for n in range(12):
        d.comprobante(f"BV-15{n:02d}", "116.00", dia(11, 20))
        d.comprobante(f"BV-14{n:02d}", f"{100 + n}.00", dia(12, 1), sustituye=(f"BV-15{n:02d}",))
        d.egreso_(f"NC-4{n:02d}", "11.60", dia(12, 2), acredita=(f"BV-14{n:02d}",))
        folios.append(f"BV-14{n:02d}")

    con_2 = _lecturas(client, d, folios[:2])
    con_12 = _lecturas(client, d, folios)

    assert con_12 == con_2
    # Control: con las 12 se consultó cada una, la factura a la que sustituye y su egreso.
    html = _html(_revisar(client, d.tomas, d, marcadas=folios, desplegadas=(), follow=True))
    assert "El SAT respondió por los 36 comprobantes." in mensajes(html)
