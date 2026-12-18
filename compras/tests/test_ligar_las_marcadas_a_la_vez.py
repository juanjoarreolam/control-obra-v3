"""Ligar las marcadas a la vez (ticket #137 de la spec #129; ADR 0010 y 0032), con hilos y
transacciones reales: cada envío corre en su hilo, con su propia conexión y su propio cliente.

`facturas.ligar_varias` toma el pedido una vez y luego todas las facturas, por pk, en una sola
consulta: dos tandas que comparten facturas se forman en fila sin interbloquearse, y la segunda ve
lo que ligó la primera. La primera se detiene ya con todo tomado, dentro de su transacción, en el
renglón del historial de cambios de su primera factura (`historial.registrar`). Ligar no toma el
turno de los trabajos pesados (`archivos.turno`): estas pruebas no lo tocan.

Una factura que sale de la app mientras ligar espera su candado (Inés le quita la validación a
Ferretería Olivo, que la toma y la borra) dice «ya no está disponible», con 200, sin 404 ni 500.
"""

import pytest
from django.test import Client
from django.urls import reverse

from compras import proveedores
from compras.models import Comprobante, SituacionDeLaFactura
from compras.tests.ligar_en_facturas import pestana_del_pedido
from compras.tests.ligar_varias import escenario
from compras.views_facturas import LAS_CIFRAS_CAMBIARON
from cuentas import historial
from cuentas.models import Cambio
from tests import hilos
from tests.elementos import elemento, elementos, mensajes_con_su_nivel, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

YA_SE_HABIA_ENVIADO = (
    "Ese formulario ya se había enviado: no se ligaron otras facturas. Para ligar otras, abre la "
    "pantalla de nuevo."
)
NO_DISPONIBLE = "Una factura que marcaste ya no está disponible."
LIGADA, POR_LIGAR = SituacionDeLaFactura.LIGADA, SituacionDeLaFactura.POR_LIGAR


@pytest.fixture
def e():
    return escenario()


def _url(pedido) -> str:
    return reverse("compras:ligar_facturas", args=[pedido.pk])


def _cliente(quien) -> Client:
    cliente = Client()
    cliente.force_login(quien)
    return cliente


def _abierta(cliente, e, pedido, *folios) -> dict[str, list[str]]:
    url = pestana_del_pedido(pedido, [("marcada", e.facturas[f].pk) for f in folios])
    return envio_al_abrir(cliente, url, boton="[data-ligar-marcadas]")


def _pedido_de(e, *folios) -> dict[str, int | None]:
    return {f: Comprobante.objects.get(pk=e.facturas[f].pk).pedido_id for f in folios}


def _motivos(respuesta) -> list[str]:
    html = respuesta.content.decode()
    if not elementos(html, "[data-no-se-ligo]"):
        return []
    return [texto(m) for m in elementos(elemento(html, "[data-no-se-ligo]"), "[data-motivo]")]


def _mensajes(respuesta) -> list[tuple[str, str]]:
    return mensajes_con_su_nivel(respuesta.content.decode())


def _ligo() -> list[str]:
    return list(
        Cambio.objects.filter(descripcion__startswith="Ligó")
        .order_by("pk")
        .values_list("descripcion", flat=True)
    )


def _detenida_en_su_historial(monkeypatch):
    return hilos.detener(monkeypatch, historial, "registrar")


# Dos tandas a la vez se forman en fila sin interbloquearse, y la segunda ve lo que hizo la primera.


def test_dos_tandas_al_mismo_pedido_una_liga_y_la_otra_se_rechaza(monkeypatch, e):
    tomas, renata = _cliente(e.tomas), _cliente(e.renata)
    de_tomas = _abierta(tomas, e, e.pe412, "BV-1310", "BV-1311")
    de_renata = _abierta(renata, e, e.pe412, "BV-1311", "BV-1312")

    primera, segunda = hilos.la_segunda_espera(
        _detenida_en_su_historial(monkeypatch),
        lambda: tomas.post(_url(e.pe412), de_tomas),
        lambda: renata.post(_url(e.pe412), de_renata),
    )

    assert primera.resultado().status_code == 302
    rechazo = segunda.resultado()
    assert rechazo.status_code == 200
    assert (LAS_CIFRAS_CAMBIARON, "warning") in _mensajes(rechazo)
    assert _motivos(rechazo) == ["La factura BV-1311 ya está ligada al pedido PE-412."]
    assert _pedido_de(e, "BV-1310", "BV-1311", "BV-1312") == {
        "BV-1310": e.pe412.pk,
        "BV-1311": e.pe412.pk,
        "BV-1312": None,
    }
    assert len(_ligo()) == 2  # un renglón por cada factura ligada


def test_dos_tandas_a_pedidos_distintos_con_una_factura_comun(monkeypatch, e):
    pe415 = e.pedidos["PE-415"]
    tomas, renata = _cliente(e.tomas), _cliente(e.renata)
    de_tomas = _abierta(tomas, e, e.pe412, "BV-1310", "BV-1311")
    de_renata = _abierta(renata, e, pe415, "BV-1311", "BV-1316")

    primera, segunda = hilos.la_segunda_espera(
        _detenida_en_su_historial(monkeypatch),
        lambda: tomas.post(_url(e.pe412), de_tomas),
        lambda: renata.post(_url(pe415), de_renata),
    )

    assert primera.resultado().status_code == 302
    rechazo = segunda.resultado()
    assert rechazo.status_code == 200
    assert _motivos(rechazo) == ["La factura BV-1311 ya está ligada al pedido PE-412."]
    assert _pedido_de(e, "BV-1311", "BV-1316") == {"BV-1311": e.pe412.pk, "BV-1316": None}
    # Las cifras de PE-415 no cambiaron.
    assert LAS_CIFRAS_CAMBIARON not in rechazo.content.decode()


def test_dos_tandas_con_las_mismas_facturas_en_orden_contrario_no_se_interbloquean(e):
    pe415 = e.pedidos["PE-415"]
    tomas, renata = _cliente(e.tomas), _cliente(e.renata)
    de_tomas = _abierta(tomas, e, e.pe412, "BV-1310", "BV-1311")
    de_renata = _abierta(renata, e, pe415, "BV-1311", "BV-1310")

    una, otra = hilos.a_la_vez(
        lambda: tomas.post(_url(e.pe412), de_tomas),
        lambda: renata.post(_url(pe415), de_renata),
    )

    respuestas = sorted([una.resultado(), otra.resultado()], key=lambda r: r.status_code)
    assert [r.status_code for r in respuestas] == [200, 302]
    (pedido,) = set(_pedido_de(e, "BV-1310", "BV-1311").values())
    assert pedido in (e.pe412.pk, pe415.pk)
    assert len(_motivos(respuestas[0])) == 2
    assert len(_ligo()) == 2


# La factura que sale de la app mientras ligar espera su candado.


def _de_ferreteria(e):
    pe440 = e.pedidos["PE-440"]
    tomas = _cliente(e.tomas)
    return pe440, tomas, _abierta(tomas, e, pe440, "FO-0201", "FO-0202")


def test_la_que_sale_de_la_app_mientras_espera_su_candado_ya_no_esta_disponible(monkeypatch, e):
    pe440, tomas, envio = _de_ferreteria(e)

    quita, liga = hilos.la_segunda_espera(
        _detenida_en_su_historial(monkeypatch),
        lambda: proveedores.quitar_la_validacion(e.ines, e.olivo),
        lambda: tomas.post(_url(pe440), envio),
    )

    assert quita.resultado() == 2
    respuesta = liga.resultado()
    assert respuesta.status_code == 200
    assert _motivos(respuesta) == [NO_DISPONIBLE, NO_DISPONIBLE]
    html = respuesta.content.decode()
    for delata in ("FO-0201", "FO-0202"):
        assert delata not in html
    assert not Comprobante.objects.filter(rfc_emisor=e.olivo.rfc).exists()
    assert _ligo() == []


def test_sin_que_salga_de_la_app_la_misma_tanda_liga_las_dos(e):
    pe440, tomas, envio = _de_ferreteria(e)

    respuesta = tomas.post(_url(pe440), envio, follow=True)

    assert _mensajes(respuesta) == [
        ("Ligaste 2 facturas al PE-440: falta por facturar $1,160.00", "success")
    ]
    assert _pedido_de(e, "FO-0201", "FO-0202") == {"FO-0201": pe440.pk, "FO-0202": pe440.pk}


# Dos envíos a la vez del mismo formulario.


def test_el_mismo_formulario_desde_dos_clientes_a_la_vez_liga_una_sola_tanda(monkeypatch, e):
    clientes = hilos.dos_clientes(e.tomas)
    envio = _abierta(clientes[0], e, e.pe412, "BV-1311", "BV-1310", "BV-1312")

    primero, segundo = hilos.la_segunda_espera(
        _detenida_en_su_historial(monkeypatch),
        lambda: clientes[0].post(_url(e.pe412), envio),
        lambda: clientes[1].post(_url(e.pe412), envio),
    )

    for respuesta in (primero.resultado(), segundo.resultado()):
        assert respuesta.status_code == 302
        assert respuesta["Location"] == pestana_del_pedido(e.pe412, ancla="detalle")
    assert len(_ligo()) == 3
    pantalla = clientes[1].get(pestana_del_pedido(e.pe412))
    assert _mensajes(pantalla) == [(YA_SE_HABIA_ENVIADO, "info")]
    assert "las cifras cambiaron" not in pantalla.content.decode().lower()
