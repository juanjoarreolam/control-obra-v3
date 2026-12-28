"""Lo que una versión retiró del alcance de un contrato se puede sacar: el renglón de una posición
retirada se abre con las filas que el contrato tiene de ella, en borrador se borran y autorizado
salen con un cambio. El monto no se recalcula solo: baja al sacarlas. Lo retirado que el contrato
no tenía sigue sin entrar."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from presupuesto.tests.utiles import con_edificios, publicar_sintetico
from subcontratos import caratula, contratos, estimaciones
from subcontratos.models import CambioAlContrato, EstadoDeContrato
from subcontratos.tests.utiles import (
    HERRERIA,
    autorizado,
    con_alcance,
    contrato,
    en_lotes,
    envio_del_cambio,
)
from tests.elementos import elemento, elementos, mensajes
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

RETIRADA = "«Muro N3» ya no está en el presupuesto vigente: no entra al alcance."
# Enviarlo nombra la partida × lote («Muro N3 · Entrega de Edificio 1»), no la posición.
NO_SE_ENVIA = "ya no está en el presupuesto vigente: no entra al alcance"


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _hoy(time_machine, dia: int):
    """Las 22 h de ese día en la obra: en UTC ya es el siguiente."""
    time_machine.move_to(datetime.datetime(2026, 10, dia + 1, 4, tzinfo=datetime.UTC), tick=False)


def _sin_muro_n3(obra):
    """Una versión retira la posición entera: ningún edificio trae «Muro N3»."""
    publicar_sintetico(obra, con_edificios(3, niveles=("PB", "N1", "N2")))


def _sin_el_edificio_3(obra):
    """Una versión retira un lote: las posiciones siguen vivas en los otros dos edificios."""
    publicar_sintetico(obra, con_edificios(3, sin=(3,)))


def _valor(partida) -> str:
    return f"{partida.pk}:{partida.lote_id}"


def _opciones(html: str) -> list[tuple[str, bool, bool]]:
    """Cada lote de la pantalla del renglón: su texto, si está marcado y si está desactivado."""
    filas = []
    for opcion in elementos(html, "[data-opcion]"):
        casilla = re.search(r"<input[^>]*>", opcion)[0]
        filas.append((_texto(opcion), " checked" in casilla, " disabled" in casilla))
    return filas


def test_en_borrador_el_renglon_de_una_posicion_retirada_se_abre_y_sacarla_deja_enviarlo(
    client, obra, control, muros
):
    n3 = muros["Muro N3"]
    elegido = contrato(obra, control)
    con_alcance(elegido, muros["Muro PB"], D("1000"), 1, 2)  # 2,000
    con_alcance(elegido, n3, D("700"), 1, 2)  # 1,400; el Edificio 3 no está en el contrato
    _sin_muro_n3(obra)
    assert contratos.monto(elegido) == D("3400")  # no se recalcula solo
    with pytest.raises(contratos.ContratoRechazado, match=NO_SE_ENVIA):
        contratos.enviar(control, elegido)
    client.force_login(control)
    url = _url("renglon", elegido.pk, n3.clave)

    assert _opciones(client.get(url).text) == [
        ("Entrega de Edificio 1 retirada: no entra", True, False),
        ("Entrega de Edificio 2 retirada: no entra", True, False),
    ]

    # Saca uno: el otro sigue contando y sigue sin dejar enviarlo.
    respuesta = client.post(url, {"precio": "700", "lote": _valor(en_lotes(n3, 1)[0])})
    assert respuesta.url == _url("contrato", elegido.pk)
    assert contratos.monto(elegido) == D("2700")
    with pytest.raises(contratos.ContratoRechazado, match=NO_SE_ENVIA):
        contratos.enviar(control, elegido)

    # Saca el otro: el renglón se va, el monto ya no la cuenta y se envía con lo que le queda.
    client.post(url, {"precio": "700"})
    assert [r.nombre for r in contratos.alcance(elegido)] == ["Muro PB"]
    assert contratos.monto(elegido) == D("2000")
    client.post(_url("enviar", elegido.pk))
    elegido.refresh_from_db()
    assert elegido.estado == EstadoDeContrato.POR_AUTORIZAR


def test_en_borrador_sin_nada_mas_que_lo_retirado_sacarlo_no_lo_deja_enviar(
    client, obra, control, muros
):
    n3 = muros["Muro N3"]
    elegido = con_alcance(contrato(obra, control), n3, D("700"), 1)
    _sin_muro_n3(obra)
    client.force_login(control)

    client.post(_url("renglon", elegido.pk, n3.clave), {"precio": "700"})

    assert contratos.monto(elegido) == D("0")
    with pytest.raises(contratos.ContratoRechazado, match="Agrega al menos una partida"):
        contratos.enviar(control, elegido)


def test_en_borrador_un_lote_retirado_de_una_posicion_viva_se_desmarca(
    client, obra, control, muros
):
    pb = muros["Muro PB"]
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1, 3)
    _sin_el_edificio_3(obra)
    client.force_login(control)
    url = _url("renglon", elegido.pk, pb.clave)

    # Los vigentes de la posición y, al final, el retirado que el contrato tiene.
    assert _opciones(client.get(url).text) == [
        ("Entrega de Edificio 1", True, False),
        ("Entrega de Edificio 2", False, False),
        ("Entrega de Edificio 3 lote retirado: no entra", True, False),
    ]
    with pytest.raises(contratos.ContratoRechazado, match="es de un lote retirado"):
        contratos.enviar(control, elegido)

    client.post(url, {"precio": "1000", "lote": _valor(en_lotes(pb, 1)[0])})

    assert contratos.monto(elegido) == D("1000")
    contratos.enviar(control, elegido)  # ya no lo rechaza


def test_autorizado_sacar_lo_retirado_es_un_cambio_y_la_siguiente_amortiza_con_el_monto_nuevo(
    client, obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    _hoy(time_machine, 6)
    pb, n3 = muros["Muro PB"], muros["Muro N3"]
    elegido = contrato(obra, control)
    con_alcance(elegido, pb, D("40000"), 1)
    con_alcance(elegido, n3, D("30000"), 1, 2)  # el monto es de 100,000
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(D("20000"), datetime.date(2026, 10, 5))
    )
    autorizado(elegido, control, direccion)

    def pb_a(paso):  # cada 25 % son 10,000 del contrato
        capturar_con_foto(
            archivos_en_memoria, residente, obra, en_lotes(pb, 1), paso, maistro=el_maistro(obra)
        )

    pb_a(25)
    enviada = estimaciones.enviar(control, elegido)  # por autorizar: 20 % de 10,000
    _sin_muro_n3(obra)
    assert contratos.monto(elegido) == D("100000")
    client.force_login(control)

    client.post(
        _url("renglon", elegido.pk, n3.clave),
        {"precio": "30000", "descripcion": "Muro N3 salió del presupuesto"},
    )

    cambio = CambioAlContrato.objects.get()
    assert cambio.estado == "por_autorizar"
    assert contratos.monto(elegido) == D("100000")  # aún no
    client.force_login(direccion)
    client.post(_url("autorizar_cambio", cambio.pk), envio_del_cambio(client, cambio))

    assert contratos.monto(elegido) == D("40000")
    de_n3 = next(r for r in contratos.alcance(elegido) if r.nombre == "Muro N3")
    assert (de_n3.partidas, [f.quitada_el for f in de_n3.quitadas]) == (
        [],
        [datetime.date(2026, 10, 6)] * 2,
    )
    # La enviada conserva lo que congeló, también al autorizarla después del cambio.
    estimaciones.autorizar(direccion, enviada)
    enviada.refresh_from_db()
    assert (enviada.monto_del_contrato, enviada.amortizacion_calculada) == (
        D("100000"),
        D("2000"),
    )
    congelada = caratula.de(enviada)
    assert (congelada.monto, congelada.saldo_por_ejercer) == (D("100000"), D("90000"))

    _hoy(time_machine, 8)
    pb_a(50)
    siguiente = estimaciones.borrador(elegido).caratula
    assert siguiente.monto == D("40000")
    assert siguiente.actual.importe == D("10000.00")
    assert siguiente.actual.amortizacion.aplicada == D("5000.00")  # con el viejo serían 2,000
    assert siguiente.saldo_por_amortizar == D("13000.00")
    assert siguiente.saldo_por_ejercer == D("20000.00")


def test_autorizado_sin_desmarcar_nada_no_hay_cambio_y_el_monto_sigue(
    client, obra, control, direccion, muros
):
    n3 = muros["Muro N3"]
    elegido = autorizado(con_alcance(contrato(obra, control), n3, D("700"), 1), control, direccion)
    _sin_muro_n3(obra)
    client.force_login(control)

    respuesta = client.post(
        _url("renglon", elegido.pk, n3.clave),
        {"precio": "700", "lote": _valor(en_lotes(n3, 1)[0]), "descripcion": "Nada"},
    )

    assert "No cambiaste nada del renglón." in elemento(respuesta.text, "[data-errores]")
    assert not CambioAlContrato.objects.exists()
    assert contratos.monto(elegido) == D("700")


def test_una_posicion_retirada_que_el_contrato_no_tiene_se_sigue_rechazando_con_su_mensaje(
    client, obra, control, muros
):
    n3 = muros["Muro N3"]
    la_tiene = con_alcance(contrato(obra, control), n3, D("700"), 1)
    no_la_tiene = con_alcance(contrato(obra, control, HERRERIA), muros["Muro PB"], D("1000"), 1)
    _sin_muro_n3(obra)

    with pytest.raises(contratos.ContratoRechazado, match=f"^{RETIRADA}$"):
        contratos.opciones(no_la_tiene, n3.clave)
    assert [o.lote for o in contratos.opciones(la_tiene, n3.clave)] == [  # control positivo
        "Entrega de Edificio 1"
    ]

    client.force_login(control)
    respuesta = client.get(_url("renglon", no_la_tiene.pk, n3.clave), follow=True)
    assert respuesta.redirect_chain[-1][0] == _url("alcance", no_la_tiene.pk)
    assert mensajes(respuesta.text) == [RETIRADA]


def test_una_posicion_que_el_contrato_saco_del_todo_tambien_se_rechaza(
    client, obra, control, direccion, muros
):
    n3 = muros["Muro N3"]
    elegido = autorizado(con_alcance(contrato(obra, control), n3, D("700"), 1), control, direccion)
    _sin_muro_n3(obra)
    cambio = contratos.proponer_cambio(
        control, elegido, "Sale", contratos.Sale([(en_lotes(n3, 1)[0], en_lotes(n3, 1)[0].lote_id)])
    )
    # Mientras no se autorice, sigue siendo suya.
    assert [o.lote for o in contratos.opciones(elegido, n3.clave)] == ["Entrega de Edificio 1"]

    contratos.autorizar_cambio(direccion, cambio)

    with pytest.raises(contratos.ContratoRechazado, match=f"^{RETIRADA}$"):
        contratos.opciones(elegido, n3.clave)


def test_el_renglon_retirado_que_ya_no_tiene_lotes_deja_de_enlazar_a_una_pantalla_que_lo_rechaza(
    client, obra, control, direccion, muros
):
    n3, n2 = muros["Muro N3"], muros["Muro N2"]
    elegido = con_alcance(contrato(obra, control), n3, D("700"), 1, 2)
    autorizado(con_alcance(elegido, n2, D("100"), 1), control, direccion)
    _sin_muro_n3(obra)
    client.force_login(control)

    def renglon_de(nombre: str) -> str:
        html = client.get(_url("contrato", elegido.pk)).text
        return next(r for r in elementos(html, "[data-renglon]") if nombre in r)

    # Control: mientras tenga lotes, enlaza, y es por donde se sacan.
    assert _url("renglon", elegido.pk, n3.clave) in renglon_de("Muro N3")
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Sale",
        contratos.Sale([(p, p.lote_id) for p in en_lotes(n3, 1, 2)]),
    )
    contratos.autorizar_cambio(direccion, cambio)

    sin_lotes = renglon_de("Muro N3")
    assert _url("renglon", elegido.pk, n3.clave) not in sin_lotes
    assert "Salieron 2" in _texto(sin_lotes)
    # Control: el renglón de una posición vigente sigue enlazando.
    assert _url("renglon", elegido.pk, n2.clave) in renglon_de("Muro N2")


def test_una_posicion_de_otra_obra_se_sigue_rechazando(obra, control, muros, otra_obra):
    _, _, de_valle = otra_obra
    elegido = con_alcance(contrato(obra, control), muros["Muro PB"], D("1000"), 1)

    with pytest.raises(contratos.ContratoRechazado, match="no es de un presupuesto de esta obra"):
        contratos.opciones(elegido, de_valle["Muro PB"].clave)
    assert contratos.opciones(elegido, muros["Muro PB"].clave)  # control positivo


def test_en_el_renglon_no_se_agrega_un_lote_retirado_que_el_contrato_no_tenia(
    client, obra, control, muros
):
    pb = muros["Muro PB"]
    elegido = con_alcance(contrato(obra, control), pb, D("1000"), 1)
    _sin_el_edificio_3(obra)
    client.force_login(control)
    url = _url("renglon", elegido.pk, pb.clave)

    assert _opciones(client.get(url).text) == [  # no se ofrece
        ("Entrega de Edificio 1", True, False),
        ("Entrega de Edificio 2", False, False),
    ]
    uno, dos, tres = (en_lotes(pb, n)[0] for n in (1, 2, 3))
    client.post(url, {"precio": "1000", "lote": [_valor(uno), _valor(dos), _valor(tres)]})

    # El vigente entra (control positivo) y el retirado no, aunque llegue en el POST.
    (renglon,) = contratos.alcance(elegido)
    assert [f.lote.nombre for f in renglon.partidas] == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
    ]
    assert contratos.monto(elegido) == D("2000")
    with pytest.raises(contratos.ContratoRechazado, match="no es de «Muro PB»"):
        contratos.editar(elegido.creado_por, elegido, contratos.Entra(pb.clave, [tres]))


def test_en_el_renglon_de_una_posicion_retirada_no_se_agrega_el_lote_que_no_tenia(
    client, obra, control, muros
):
    n3 = muros["Muro N3"]
    elegido = con_alcance(contrato(obra, control), n3, D("700"), 1)
    _sin_muro_n3(obra)
    client.force_login(control)
    uno, dos = (en_lotes(n3, n)[0] for n in (1, 2))

    client.post(
        _url("renglon", elegido.pk, n3.clave), {"precio": "700", "lote": [_valor(uno), _valor(dos)]}
    )

    (renglon,) = contratos.alcance(elegido)
    assert [f.lote.nombre for f in renglon.partidas] == ["Entrega de Edificio 1"]
    assert contratos.monto(elegido) == D("700")
    with pytest.raises(contratos.ContratoRechazado, match=f"^{RETIRADA}$"):
        contratos.editar(elegido.creado_por, elegido, contratos.Entra(n3.clave, [dos]))
