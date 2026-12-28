"""Dirección no autoriza un contrato con contratista, ni un cambio que le mete partidas, mientras
el saldo inicial de avance de la obra está abierto (spec #792, E9): el paso base de cada lote
sale del saldo, que aún no se conoce. Por las funciones de `subcontratos.contratos` y por la
pantalla del contrato.

El caso base: Arboleda (`compras.tests.utiles.arboleda`) como obra en curso, con fecha de corte
el lunes 02/11/2026. El martes 27/10 dirección autoriza un destajo con Muros del Edificio 2 a
$1,000 (el segundo destajo, para los cambios). El miércoles 28/10 control de obra abre el saldo
inicial, guarda Muros del Edificio 1 en 75 %, da de alta un destajo con Muros del Edificio 1 a
$1,000, sin lo ya estimado, y lo envía. Dirección lo abre el jueves 05/11; control de obra cierra
el saldo el martes 10/11. Otra obra sin saldo, con un destajo por autorizar, sirve de control."""

import datetime
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from avance import saldo_inicial
from avance.models import SaldoInicialDeAvance
from compras.tests.utiles import Arboleda, arboleda
from presupuesto import vigente
from subcontratos import contratos
from subcontratos.models import (
    CambioAlContrato,
    ContratoConContratista,
    EstadoDeCambio,
    EstadoDeContrato,
    PartidaDelAlcance,
)
from subcontratos.tests.utiles import BLOCK, HERRERIA, autorizado, contrato, envio_del_cambio
from tests.a_la_hora import a_las
from tests.consultas import anotar_consultas, lecturas_de
from tests.elementos import elemento, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

AVISO = (
    "La obra tiene abierto su saldo inicial de avance: el avance base de cada lote aún no se "
    "conoce. Se autoriza cuando control de obra lo cierre."
)
MARTES_27 = datetime.date(2026, 10, 27)
MIERCOLES_28 = datetime.date(2026, 10, 28)
FECHA_DE_CORTE = datetime.date(2026, 11, 2)
JUEVES_5 = datetime.date(2026, 11, 5)
MARTES_10 = datetime.date(2026, 11, 10)


def _posicion(g: Arboleda, nombre: str):
    return next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == nombre)


def _destajo(g: Arboleda, control, de: str, partida, precio=D("1000")) -> ContratoConContratista:
    """Un destajo en borrador de `de` con la partida a ese precio, sin lo ya estimado."""
    elegido = contrato(g.obra, control, de, tipo="destajo", iva=D("0"), retencion=D("0"))
    posicion = next(p for p in vigente.posiciones(g.presupuesto) if partida in p.partidas)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Entra(posicion.clave, [partida], precio)
    )
    return elegido


@dataclass
class Caso:
    g: Arboleda
    control: object
    destajo: ContratoConContratista  # por autorizar, con Muros del Edificio 1
    segundo: ContratoConContratista  # autorizado el 27/10, con Muros del Edificio 2


@pytest.fixture
def caso(time_machine) -> Caso:
    a_las(time_machine, MARTES_27)
    g = arboleda()
    g.obra.fecha_de_corte = FECHA_DE_CORTE
    g.obra.save(update_fields=["fecha_de_corte"])
    control = get_user_model().objects.get(username="control")
    segundo = autorizado(_destajo(g, control, HERRERIA, g.muros(2)), control, g.direccion)

    a_las(time_machine, MIERCOLES_28)
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 75})
    destajo = _destajo(g, control, BLOCK, g.muros(1))
    contratos.enviar(control, destajo)

    a_las(time_machine, JUEVES_5)
    return Caso(g, control, destajo, segundo)


def _cerrado(caso: Caso, time_machine) -> None:
    """Control de obra cierra el saldo el martes 10/11 y ese día sigue."""
    a_las(time_machine, MARTES_10)
    saldo_inicial.cerrar(caso.control, caso.g.obra)


def _detalle(client, quien, elegido) -> str:
    client.force_login(quien)
    respuesta = client.get(reverse("subcontratos:contrato", args=[elegido.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _autorizar(client, elegido) -> None:
    """Oprime «Autorizar contrato» en su página, con lo que su formulario manda."""
    envio = envio_al_abrir(
        client, reverse("subcontratos:contrato", args=[elegido.pk]), "[data-autorizar-contrato]"
    )
    client.post(reverse("subcontratos:autorizar", args=[elegido.pk]), envio)


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def _vigentes(partida) -> int:
    return PartidaDelAlcance.objects.filter(partida=partida, vigente=True).count()


def _cambio(caso: Caso, *modificaciones) -> CambioAlContrato:
    return contratos.proponer_cambio(
        caso.control, caso.segundo, "Cambio de prueba", *modificaciones
    )


def _mete_muros_del_3(caso: Caso):
    return contratos.Entra(_posicion(caso.g, "Muros").clave, [caso.g.muros(3)])


def _saca_muros_del_2(caso: Caso):
    return contratos.Sale([caso.g.muros(2)])


# El contrato con el saldo abierto.


def test_con_el_saldo_abierto_el_contrato_dice_el_aviso_en_lugar_de_autorizar(client, caso):
    autorizacion = elemento(_detalle(client, caso.g.direccion, caso.destajo), "[data-autorizacion]")

    assert AVISO in autorizacion
    assert "Autorizar contrato" not in autorizacion
    # El control: la sección sí está, con «Rechazar» y su ventana.
    assert 'popovertarget="rechazar">Rechazar<' in autorizacion
    assert texto(elemento(autorizacion, "#rechazar-titulo")) == "Rechazar contrato"


def test_con_el_saldo_abierto_la_peticion_de_autorizarlo_se_rechaza_con_el_aviso(client, caso):
    client.force_login(caso.g.direccion)

    respuesta = client.post(reverse("subcontratos:autorizar", args=[caso.destajo.pk]), follow=True)

    assert _mensajes(respuesta) == [AVISO]
    caso.destajo.refresh_from_db()
    assert caso.destajo.estado == EstadoDeContrato.POR_AUTORIZAR
    assert _vigentes(caso.g.muros(1)) == 0
    assert _vigentes(caso.g.muros(2)) == 1  # el control: el segundo destajo sí la tiene


def test_con_el_saldo_abierto_primero_se_pregunta_quien_autoriza(caso):
    with pytest.raises(contratos.ContratoRechazado, match="No puedes autorizar"):
        contratos.autorizar(caso.control, caso.destajo)
    with pytest.raises(contratos.ContratoRechazado, match="saldo inicial de avance"):
        contratos.autorizar(caso.g.direccion, caso.destajo)


def test_con_el_saldo_abierto_se_captura_y_se_envia_igual(caso):
    otro = _destajo(caso.g, caso.control, HERRERIA, caso.g.cimentacion(1))

    contratos.enviar(caso.control, otro)

    otro.refresh_from_db()
    assert otro.estado == EstadoDeContrato.POR_AUTORIZAR


def test_en_la_otra_obra_sin_saldo_el_contrato_se_autoriza(client, caso):
    otra = arboleda(obra="Bosques Arboleda II", sufijo="-2")
    control = get_user_model().objects.get(username="control-2")
    suyo = _destajo(otra, control, BLOCK, otra.muros(1))
    contratos.enviar(control, suyo)

    autorizacion = elemento(_detalle(client, otra.direccion, suyo), "[data-autorizacion]")
    assert "Autorizar contrato" in autorizacion
    assert AVISO not in autorizacion
    _autorizar(client, suyo)

    suyo.refresh_from_db()
    assert suyo.estado == EstadoDeContrato.AUTORIZADO


def test_con_el_saldo_abierto_rechazar_el_contrato_sigue_y_lo_regresa_a_borrador(client, caso):
    client.force_login(caso.g.direccion)

    client.post(
        reverse("subcontratos:rechazar", args=[caso.destajo.pk]), {"motivo": "Falta el precio"}
    )

    caso.destajo.refresh_from_db()
    assert caso.destajo.estado == EstadoDeContrato.BORRADOR
    assert caso.destajo.motivo_del_rechazo == "Falta el precio"


# Tras el cierre.


def test_tras_el_cierre_se_autoriza_y_el_paso_base_sale_del_saldo(client, caso, time_machine):
    _cerrado(caso, time_machine)
    autorizacion = elemento(_detalle(client, caso.g.direccion, caso.destajo), "[data-autorizacion]")
    assert "Autorizar contrato" in autorizacion
    assert AVISO not in autorizacion

    _autorizar(client, caso.destajo)

    detalle = _detalle(client, caso.g.direccion, caso.destajo)
    assert "base 75 % desde el 10 Nov 2026" in elemento(detalle, "[data-lote-del-alcance]")
    assert "$250.00" in elemento(detalle, "[data-monto-del-titulo]")


def test_antes_de_autorizarlo_el_monto_cuenta_con_el_paso_de_hoy(client, caso, time_machine):
    abierto = _detalle(client, caso.g.direccion, caso.destajo)
    assert "$1,000.00" in elemento(abierto, "[data-monto-del-titulo]")

    _cerrado(caso, time_machine)

    cerrado = _detalle(client, caso.g.direccion, caso.destajo)
    assert "$250.00" in elemento(cerrado, "[data-monto-del-titulo]")


# Los cambios al contrato.


def test_con_el_saldo_abierto_el_cambio_que_mete_partidas_dice_el_aviso_y_no_se_autoriza(
    client, caso
):
    cambio = _cambio(caso, _mete_muros_del_3(caso))

    del_cambio = elemento(_detalle(client, caso.g.direccion, caso.segundo), f"#cambio-{cambio.pk}")
    assert AVISO in elemento(del_cambio, "[data-hoy-no-se-autorizaria]")
    assert "Autorizar cambio" not in del_cambio
    respuesta = client.post(reverse("subcontratos:autorizar_cambio", args=[cambio.pk]), follow=True)

    assert _mensajes(respuesta) == [AVISO]
    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.POR_AUTORIZAR
    assert _vigentes(caso.g.muros(3)) == 0


def test_con_el_saldo_abierto_rechazar_el_cambio_sigue(client, caso):
    cambio = _cambio(caso, _mete_muros_del_3(caso))
    del_cambio = elemento(_detalle(client, caso.g.direccion, caso.segundo), f"#cambio-{cambio.pk}")
    # Su ventana dice de cuál es, que la pantalla puede traer varios por autorizar.
    ventana = elemento(del_cambio, f"#rechazar-{cambio.pk}")
    assert texto(elemento(ventana, f"#rechazar-{cambio.pk}-titulo")) == "Rechazar cambio"
    assert texto(elemento(ventana, f"#rechazar-{cambio.pk}-cual")) == "Cambio de prueba"
    assert f'popovertarget="rechazar-{cambio.pk}">Rechazar<' in del_cambio

    client.post(reverse("subcontratos:rechazar_cambio", args=[cambio.pk]), {"motivo": "Aún no"})

    cambio.refresh_from_db()
    assert (cambio.estado, cambio.motivo) == (EstadoDeCambio.RECHAZADO, "Aún no")


def test_con_el_saldo_abierto_el_que_saca_y_mete_partidas_tampoco_se_autoriza(client, caso):
    cambio = _cambio(caso, _saca_muros_del_2(caso), _mete_muros_del_3(caso))

    del_cambio = elemento(_detalle(client, caso.g.direccion, caso.segundo), f"#cambio-{cambio.pk}")
    assert AVISO in elemento(del_cambio, "[data-hoy-no-se-autorizaria]")
    assert "Autorizar cambio" not in del_cambio
    with pytest.raises(contratos.ContratoRechazado, match="saldo inicial de avance"):
        contratos.autorizar_cambio(caso.g.direccion, cambio)

    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.POR_AUTORIZAR
    assert (_vigentes(caso.g.muros(2)), _vigentes(caso.g.muros(3))) == (1, 0)


def test_con_el_saldo_abierto_el_que_solo_saca_partidas_se_autoriza(client, caso):
    """Lo que sale guarda el paso validado ese día: el del saldo abierto aún no cuenta, aunque lo
    traiga (revisión de #792, S2)."""
    saldo_inicial.guardar(caso.g.presupuesto, caso.g.muros(2).lote, {caso.g.muros(2): 25})
    cambio = _cambio(caso, _saca_muros_del_2(caso))
    del_cambio = elemento(_detalle(client, caso.g.direccion, caso.segundo), f"#cambio-{cambio.pk}")
    assert "Autorizar cambio" in del_cambio
    assert AVISO not in del_cambio

    url = reverse("subcontratos:autorizar_cambio", args=[cambio.pk])
    client.post(url, envio_del_cambio(client, cambio))

    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.AUTORIZADO
    quitada = PartidaDelAlcance.objects.get(partida=caso.g.muros(2))
    assert (quitada.vigente, quitada.quitada_el, quitada.paso_al_quitar) == (False, JUEVES_5, 0)


def test_con_el_saldo_abierto_el_que_solo_cambia_el_precio_se_autoriza(caso):
    cambio = _cambio(caso, contratos.Precio(_posicion(caso.g, "Muros").clave, D("1200")))

    contratos.autorizar_cambio(caso.g.direccion, cambio)

    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.AUTORIZADO
    (renglon,) = contratos.alcance(caso.segundo)
    assert renglon.precio == D("1200")


def test_tras_el_cierre_el_cambio_que_mete_partidas_se_autoriza(caso, time_machine):
    """Lo que entra toma su paso base del saldo cerrado (revisión de #792, S2)."""
    saldo_inicial.guardar(caso.g.presupuesto, caso.g.muros(3).lote, {caso.g.muros(3): 50})
    cambio = _cambio(caso, _mete_muros_del_3(caso))
    _cerrado(caso, time_machine)

    contratos.autorizar_cambio(caso.g.direccion, cambio)

    cambio.refresh_from_db()
    assert cambio.estado == EstadoDeCambio.AUTORIZADO
    entro = PartidaDelAlcance.objects.get(partida=caso.g.muros(3))
    assert (entro.vigente, entro.paso_base, entro.entro_el) == (True, 50, MARTES_10)


def test_la_pantalla_del_contrato_lee_el_saldo_una_vez(client, caso):
    """Con dos cambios por autorizar que meten partidas, el saldo se lee una vez, no una por
    cambio (revisión de #792, S29)."""
    muros = _cambio(caso, _mete_muros_del_3(caso))
    cimentacion = _cambio(
        caso,
        contratos.Entra(_posicion(caso.g, "Cimentación").clave, [caso.g.cimentacion(3)], D("500")),
    )
    client.force_login(caso.g.direccion)

    with anotar_consultas() as consultas:
        html = client.get(reverse("subcontratos:contrato", args=[caso.segundo.pk])).text

    assert lecturas_de(consultas, SaldoInicialDeAvance) == 1
    for cambio in (muros, cimentacion):
        del_cambio = elemento(html, f"#cambio-{cambio.pk}")
        assert AVISO in elemento(del_cambio, "[data-hoy-no-se-autorizaria]")
