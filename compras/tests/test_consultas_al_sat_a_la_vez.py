"""Las consultas al SAT a la vez (ADR 0035): a lo más dos esperan al SAT; la siguiente no espera
ni pregunta nada y dice «El SAT está ocupado, intenta en un momento.». Cada espera al SAT ocupa un
hilo del web: con el tope, quedan hilos para todo lo demás.

El SAT es el doble en memoria detenido (`sat_en_memoria.detener`): un SAT lento de verdad, que
retiene cada pregunta hasta que la prueba lo suelta. Cada revisión corre en su hilo, con su propia
conexión a la base, y sin el turno de los trabajos pesados (`archivos.turno`), que en un mismo
proceso ya las pondría en fila: aquí se vigila el tope del SAT.
"""

import contextlib
import time

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from archivos import turno
from cfdi.estatus import CANCELADO, LUGARES
from cfdi.memoria import CANCELADO as RESPUESTA_CANCELADO
from compras import empresas, facturas, token_del_script
from compras.models import Comprobante
from compras.tests.cfdis import EMISOR, RECEPTOR, facturas_distintas
from compras.tests.ligar_al_pedido import escenario
from tests import hilos
from tests.elementos import elemento, elementos, mensajes_con_su_nivel, texto
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

OCUPADO = "El SAT está ocupado, intenta en un momento."


@pytest.fixture(autouse=True)
def _sin_turno(monkeypatch):
    # Las pantallas, ya cargadas: las que lo usan de decorador se quedan con el de verdad.
    reverse("salud")
    monkeypatch.setattr(turno, "de_uno_en_uno", contextlib.nullcontext)


@pytest.fixture
def e():
    return escenario()


def _cliente(quien) -> Client:
    cliente = Client()
    cliente.force_login(quien)
    return cliente


def _revisar_la_factura(quien, factura, *, follow=False):
    return _cliente(quien).post(
        reverse("compras:revisar_estatus_de_la_factura", args=[factura.pk]), follow=follow
    )


def _revisar_el_pedido(quien, pedido):
    return _cliente(quien).post(
        reverse("compras:revisar_estatus_del_pedido", args=[pedido.pk]),
        {"volver": "pedido"},
        follow=True,
    )


def _revisar_las_marcadas(quien, pedido, *marcadas):
    return _cliente(quien).post(
        reverse("compras:revisar_estatus_de_las_marcadas", args=[pedido.pk]),
        {"marcada": [f.pk for f in marcadas]},
        follow=True,
    )


def _dos_revisiones_detenidas(sat_en_memoria, quien, *dos):
    """Dos «Revisar estatus» del detalle, cada una en su hilo, esperando al SAT detenido."""
    sat_en_memoria.detener()
    en_curso = [hilos.en_otro_hilo(lambda f=f: _revisar_la_factura(quien, f)) for f in dos]
    assert sat_en_memoria.esperar_en_curso(LUGARES)
    return en_curso


def _como_esta(factura) -> tuple:
    factura.refresh_from_db()
    return factura.estado, factura.consultado_en


def test_con_dos_revisiones_en_curso_los_tres_botones_dicen_que_el_sat_esta_ocupado_sin_cambiarlo(
    e, sat_en_memoria
):
    f = e.facturas
    for folio in ("BV-1302", "BV-1313"):
        sat_en_memoria.responder(f[folio].uuid, RESPUESTA_CANCELADO)
    antes = {folio: _como_esta(f[folio]) for folio in ("BV-1302", "BV-1313")}
    en_curso = _dos_revisiones_detenidas(sat_en_memoria, e.renata, f["BV-1310"], f["BV-1316"])

    try:
        respuestas = [
            _revisar_la_factura(e.renata, f["BV-1302"], follow=True),
            _revisar_el_pedido(e.renata, e.pe412),
            _revisar_las_marcadas(e.renata, e.pe412, f["BV-1313"]),
        ]
        consultadas = len(sat_en_memoria.expresiones)
    finally:
        sat_en_memoria.soltar()

    for respuesta in respuestas:
        assert respuesta.status_code == 200
        assert mensajes_con_su_nivel(respuesta.text) == [(OCUPADO, "error")]
    assert consultadas == 2  # solo las dos detenidas llegaron al SAT
    assert {folio: _como_esta(f[folio]) for folio in antes} == antes
    for hilo in en_curso:
        assert hilo.resultado().status_code == 302

    # Con los lugares libres, el siguiente sí consulta: BV-1302 sale cancelada.
    respuesta = _revisar_el_pedido(e.renata, e.pe412)
    assert mensajes_con_su_nivel(respuesta.text)[0][1] == "success"
    assert _como_esta(f["BV-1302"])[0] == CANCELADO


def test_al_terminar_una_de_las_dos_revisiones_pasa_la_siguiente(e, sat_en_memoria):
    f = e.facturas
    sat_en_memoria.detener()
    primera = hilos.en_otro_hilo(lambda: _revisar_la_factura(e.renata, f["BV-1310"]))
    assert sat_en_memoria.esperar_en_curso(1)
    sat_en_memoria.soltar()
    primera.resultado()
    sat_en_memoria.detener()
    (segunda,) = (hilos.en_otro_hilo(lambda: _revisar_la_factura(e.renata, f["BV-1316"])),)
    assert sat_en_memoria.esperar_en_curso(1)

    try:
        # Una de dos ocupada: la siguiente entra.
        tercera = hilos.en_otro_hilo(lambda: _revisar_la_factura(e.renata, f["BV-1302"]))
        assert sat_en_memoria.esperar_en_curso(2)
    finally:
        sat_en_memoria.soltar()
    assert [h.resultado().status_code for h in (segunda, tercera)] == [302, 302]
    assert len(sat_en_memoria.expresiones) == 3


def test_ocho_revisiones_a_la_vez_con_el_sat_lento_dos_llegan_al_sat_y_la_salud_contesta(
    e, sat_en_memoria
):
    f = e.facturas
    ocho = ["BV-1301", "BV-1302", "BV-1310", "BV-1311", "BV-1316", "BV-1280", "BV-1285", "BV-1290"]
    sat_en_memoria.detener()
    try:
        a_la_vez = hilos.a_la_vez(
            *(
                lambda folio=folio: _revisar_la_factura(e.renata, f[folio], follow=True)
                for folio in ocho
            )
        )
        assert sat_en_memoria.esperar_en_curso(LUGARES)
        # Las otras seis no esperan al SAT: contestan en el acto, con el mensaje.
        sin_lugar = _las_que_terminan(a_la_vez, 6)
        en_espera = [h for h in a_la_vez if h not in sin_lugar]
        salud = Client().get(reverse("salud"))
        en_el_sat = sat_en_memoria.en_curso
    finally:
        sat_en_memoria.soltar()

    assert (len(sin_lugar), len(en_espera), en_el_sat) == (6, 2, 2)
    for hilo in sin_lugar:
        assert mensajes_con_su_nivel(hilo.resultado().text) == [(OCUPADO, "error")]
    assert (salud.status_code, salud.text) == (200, "ok")
    for hilo in en_espera:
        assert mensajes_con_su_nivel(hilo.resultado().text)[0][1] == "success"
    assert len(sat_en_memoria.expresiones) == 2


def _las_que_terminan(en_curso: list, cuantas: int, espera: float = hilos.PAUSA) -> list:
    """Las de `en_curso` que terminaron en cuanto terminan `cuantas`, o a los `espera` s."""
    limite = time.monotonic() + espera
    while True:
        terminadas = [h for h in en_curso if h.termina_en(0)]
        if len(terminadas) >= cuantas or time.monotonic() > limite:
            return terminadas
        time.sleep(0.05)


# La subida con el SAT ocupado: guarda lo suyo, sin consultar.


@pytest.fixture
def demo(e):
    demo = empresas.dar_de_alta(e.admin, "Constructora Obra Demo", clave="CD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=e.admin)
    return demo


def _subir_a_mano(quien, archivos):
    return _cliente(quien).post(
        reverse("compras:subir_facturas"),
        {"xml": [_archivo(nombre, contenido) for nombre, contenido in archivos]},
    )


def _archivo(nombre, contenido):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(nombre, contenido, content_type="application/xml")


def _resultados(html: str) -> list[str]:
    """Lo que pasó con cada archivo, en la tabla de la subida: «Nueva», «Repetida»…"""
    return [
        texto(renglon).split()[1]
        for renglon in elementos(elemento(html, "[data-resultados]"), "[data-resultado]")
    ]


def test_la_subida_del_script_con_el_sat_ocupado_guarda_las_5_sin_consultar_y_sin_error(
    e, demo, sat_en_memoria, archivos_en_memoria
):
    token = token_del_script.generar(e.admin)
    en_curso = _dos_revisiones_detenidas(
        sat_en_memoria, e.renata, e.facturas["BV-1310"], e.facturas["BV-1316"]
    )
    try:
        respuesta = Client().post(
            reverse("compras:entrada_del_script"),
            {"xml": [_archivo(n, c) for n, c in facturas_distintas(1, 6)]},
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        sat_en_memoria.soltar()
    for hilo in en_curso:
        hilo.resultado()

    assert respuesta.status_code == 200
    # Lo mismo que con el SAT libre: el script no se entera.
    assert respuesta.json() == {
        "resultados": [
            {
                "archivo": f"F{n}.xml",
                "que_paso": "nueva",
                "motivo": "",
                "codigo": "",
                "uuid": f"5F3C9A1E-7B2D-4C8E-9A41-{n:012d}",
            }
            for n in range(1, 6)
        ]
    }
    guardadas = Comprobante.objects.filter(rfc_emisor=EMISOR)
    assert [c.sin_consultar for c in guardadas] == [True] * 5
    assert len(sat_en_memoria.expresiones) == 2  # solo las dos revisiones


def test_la_subida_a_mano_con_el_sat_ocupado_dice_nueva_y_avisa_que_quedo_sin_consultar(
    e, demo, sat_en_memoria, archivos_en_memoria
):
    en_curso = _dos_revisiones_detenidas(
        sat_en_memoria, e.renata, e.facturas["BV-1310"], e.facturas["BV-1316"]
    )
    try:
        respuesta = _subir_a_mano(e.admin, facturas_distintas(1, 6))
    finally:
        sat_en_memoria.soltar()
    for hilo in en_curso:
        hilo.resultado()

    assert respuesta.status_code == 200
    assert _resultados(respuesta.text) == ["Nueva"] * 5
    assert texto(elemento(respuesta.text, "[data-sat-ocupado]")) == (
        "El SAT está ocupado: el estatus de lo que subiste quedó sin consultar; revísalo en un "
        "momento."
    )
    guardadas = Comprobante.objects.filter(rfc_emisor=EMISOR)
    assert [c.sin_consultar for c in guardadas] == [True] * 5

    # Con el SAT libre, la misma pantalla no avisa nada (control).
    otra = _subir_a_mano(e.admin, facturas_distintas(6, 7))
    assert _resultados(otra.text) == ["Nueva"]
    assert "data-sat-ocupado" not in otra.text


def test_una_subida_de_puros_repetidos_ya_consultados_no_pide_lugar_al_sat(
    e, demo, sat_en_memoria, archivos_en_memoria
):
    facturas.subir(e.admin, facturas_distintas(1, 3))  # consultadas: vigentes
    antes = timezone.now()
    en_curso = _dos_revisiones_detenidas(
        sat_en_memoria, e.renata, e.facturas["BV-1310"], e.facturas["BV-1316"]
    )
    try:
        repetidas = _subir_a_mano(e.admin, facturas_distintas(1, 3))
        # Control: con algo nuevo, la misma subida sí lo pide, y no lo hay.
        con_una_nueva = _subir_a_mano(e.admin, facturas_distintas(1, 4))
    finally:
        sat_en_memoria.soltar()
    for hilo in en_curso:
        hilo.resultado()

    assert _resultados(repetidas.text) == ["Repetida"] * 2
    assert "data-sat-ocupado" not in repetidas.text
    assert _resultados(con_una_nueva.text) == ["Repetida", "Repetida", "Nueva"]
    assert elementos(con_una_nueva.text, "[data-sat-ocupado]")
    assert all(c.consultado_en < antes for c in Comprobante.objects.filter(rfc_emisor=EMISOR)[:2])
