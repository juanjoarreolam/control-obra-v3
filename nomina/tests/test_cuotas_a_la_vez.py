"""Dos envíos a la vez de las cuotas de mano de obra de un mes nuevo (spec #92, ticket #101):
el segundo se aplica como si hubiera llegado justo después del primero. Las cuotas no toman
candado (ADR 0010, enmienda del 2026-12-09) ni llevan marca contra el doble envío (ADR 0032): lo
único que ordena a los dos es la restricción de una cuota por obra, mes y tipo.

Para abrir la ventana, el primer envío se detiene con su primera cuota ya dada de alta, con
`hilos.detener` sobre el `save` del modelo: el segundo, que también la da por nueva, espera esa
alta en el índice único. Es una excepción a la regla de `tests/hilos.py`, que detiene en
funciones públicas de un module colaborador: `cuotas.guardar` no llama a ninguna entre leer lo
guardado y guardar, y la alta es lo único que los dos envíos se disputan.

Los montos distintos y el vacío que no se tocó, que no borra lo del primero, se prueban por la
operación (`cuotas.guardar`), que contesta lo que dice el aviso; lo demás, y otra vez el vacío que
no se tocó, por la pantalla.

Hoy es el martes 20 de octubre de 2026 a las 9 h (`conftest._martes`)."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import IntegrityError
from django.test import Client
from django.urls import reverse

from nomina import cuotas
from nomina.models import CuotaDeManoDeObra
from nomina.tests.a_la_vez import choca_el_primer_guardado
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests import hilos
from tests.elementos import mensajes
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

IMSS = CuotaDeManoDeObra.Tipo.IMSS
INFONAVIT = CuotaDeManoDeObra.Tipo.INFONAVIT
ISN = CuotaDeManoDeObra.Tipo.IMPUESTO_SOBRE_NOMINA
OCTUBRE = datetime.date(2026, 10, 1)
SEPTIEMBRE = datetime.date(2026, 9, 1)
ENVIO = {"monto-imss": "12345.67", "monto-infonavit": "4321.09", "monto-isn": "1500.00"}
DE_OCTUBRE = {IMSS: D("12345.67"), INFONAVIT: D("4321.09"), ISN: D("1500.00")}


@pytest.fixture
def arboleda():
    return crear_obra("Bosques Arboleda", fecha_de_corte=datetime.date(2026, 10, 1))


@pytest.fixture
def cumbres():
    return crear_obra("Las Cumbres")


def _de_recursos_humanos(nombre, *obras):
    usuario = crear_usuario(nombre)
    for obra in obras:
        asignar(usuario, "recursos-humanos", obra)
    return usuario


@pytest.fixture
def rh(arboleda, cumbres):
    return _de_recursos_humanos("rh", arboleda, cumbres)


@pytest.fixture
def rh2(arboleda, cumbres):
    return _de_recursos_humanos("rh2", arboleda, cumbres)


@pytest.fixture
def primera_detenida(monkeypatch):
    """El primer envío se detiene con su primera cuota ya dada de alta (sin confirmar)."""
    return hilos.detener(monkeypatch, CuotaDeManoDeObra, "save")


def _cliente(usuario) -> Client:
    cliente = Client()
    cliente.force_login(usuario)
    return cliente


def _cuotas(obra, mes=OCTUBRE) -> str:
    return f"{reverse('nomina:cuotas', args=[obra.pk])}?mes={mes:%Y-%m}"


def _mensajes(cliente, obra, mes=OCTUBRE) -> list[str]:
    return mensajes(cliente.get(_cuotas(obra, mes)).content.decode())


def _guardadas(obra, mes=OCTUBRE) -> dict:
    """{tipo: (monto, quién la capturó)} de las cuotas guardadas del mes."""
    return {
        c.tipo: (c.monto, c.capturada_por.username)
        for c in CuotaDeManoDeObra.objects.filter(obra=obra, mes=mes).select_related(
            "capturada_por"
        )
    }


def test_el_mismo_contenido_a_la_vez_no_da_error_y_el_segundo_dice_sin_cambios(
    primera_detenida, arboleda, rh
):
    uno, otro = hilos.dos_clientes(rh)

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: uno.post(_cuotas(arboleda), ENVIO),
        lambda: otro.post(_cuotas(arboleda), ENVIO),
    )

    assert [r["Location"] for r in (primera.resultado(), segunda.resultado())] == [
        _cuotas(arboleda)
    ] * 2
    assert _mensajes(uno, arboleda) == ["Cuotas de octubre de 2026 guardadas: 3 montos."]
    assert _mensajes(otro, arboleda) == ["Cuotas de octubre de 2026: sin cambios."]
    assert _guardadas(arboleda) == {
        IMSS: (D("12345.67"), "rh"),
        INFONAVIT: (D("4321.09"), "rh"),
        ISN: (D("1500.00"), "rh"),
    }


def test_los_tres_en_cero_a_la_vez_no_dan_error(primera_detenida, arboleda, rh):
    uno, otro = hilos.dos_clientes(rh)
    en_cero = {"monto-imss": "0.00", "monto-infonavit": "0.00", "monto-isn": "0.00"}

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: uno.post(_cuotas(arboleda), en_cero),
        lambda: otro.post(_cuotas(arboleda), en_cero),
    )

    assert [r.status_code for r in (primera.resultado(), segunda.resultado())] == [302, 302]
    assert _mensajes(otro, arboleda) == ["Cuotas de octubre de 2026: sin cambios."]
    assert _guardadas(arboleda) == {
        IMSS: (D("0.00"), "rh"),
        INFONAVIT: (D("0.00"), "rh"),
        ISN: (D("0.00"), "rh"),
    }


def _de_lo_guardado(guardado: cuotas.Guardado) -> tuple[list, int]:
    """(los tipos que guardó, cuántos borró): de lo que contesta `cuotas.guardar`."""
    return [cuota.tipo for cuota in guardado.guardadas], guardado.borradas


def test_con_un_monto_distinto_queda_el_del_que_choca_y_repite(primera_detenida, arboleda, rh, rh2):
    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE),
        lambda: cuotas.guardar(rh2, arboleda, OCTUBRE, {**DE_OCTUBRE, IMSS: D("13000.00")}),
    )

    assert _de_lo_guardado(primera.resultado()) == ([IMSS, INFONAVIT, ISN], 0)
    assert _de_lo_guardado(segunda.resultado()) == ([IMSS], 0)
    assert _guardadas(arboleda) == {
        IMSS: (D("13000.00"), "rh2"),
        INFONAVIT: (D("4321.09"), "rh"),
        ISN: (D("1500.00"), "rh"),
    }


def test_los_vacios_que_el_que_choca_no_toco_no_borran_lo_del_primero(
    primera_detenida, arboleda, rh, rh2
):
    solo_el_imss = {IMSS: D("13000.00"), INFONAVIT: None, ISN: None}
    se_abrio_vacio = {IMSS: None, INFONAVIT: None, ISN: None}

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE),
        lambda: cuotas.guardar(rh2, arboleda, OCTUBRE, solo_el_imss, mostrado=se_abrio_vacio),
    )

    assert _de_lo_guardado(primera.resultado()) == ([IMSS, INFONAVIT, ISN], 0)
    assert _de_lo_guardado(segunda.resultado()) == ([IMSS], 0)
    assert _guardadas(arboleda) == {
        IMSS: (D("13000.00"), "rh2"),
        INFONAVIT: (D("4321.09"), "rh"),
        ISN: (D("1500.00"), "rh"),
    }


def test_por_la_pantalla_el_que_choca_no_borra_la_cuota_que_no_toco(
    primera_detenida, arboleda, rh, rh2
):
    de_rh, de_rh2 = _cliente(rh), _cliente(rh2)
    abierta = envio_al_abrir(de_rh, _cuotas(arboleda), "[data-cuotas-del-mes]")
    abierta2 = envio_al_abrir(de_rh2, _cuotas(arboleda), "[data-cuotas-del-mes]")

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: de_rh.post(
            _cuotas(arboleda),
            {**abierta, "monto-imss": "12345.67", "monto-infonavit": "4321.09"},
        ),
        lambda: de_rh2.post(_cuotas(arboleda), {**abierta2, "monto-imss": "13000.00"}),
    )

    assert [r.status_code for r in (primera.resultado(), segunda.resultado())] == [302, 302]
    assert _mensajes(de_rh2, arboleda) == ["Cuotas de octubre de 2026 guardadas: 1 monto."]
    assert _guardadas(arboleda) == {
        IMSS: (D("13000.00"), "rh2"),
        INFONAVIT: (D("4321.09"), "rh"),
    }


def _mientras_la_primera_se_detiene(detenida, primera, *otras):
    """Arranca `primera` hasta que `detenida` la detiene con su primera cuota dada de alta, corre
    `otras` una tras otra y comprueba que cada una termina sin esperarla; luego la suelta, aunque
    la comprobación falle. Devuelve el hilo de la primera y lo que devolvió cada una de las
    otras."""
    uno = hilos.en_otro_hilo(primera)
    detenida.esperar()
    try:
        resultados = []
        for otra in otras:
            hilo = hilos.en_otro_hilo(otra)
            assert hilo.termina_en(hilos.PAUSA / 2), "esperó a la primera"
            resultados.append(hilo.resultado())
    finally:
        detenida.soltar()
    return uno, resultados


def test_si_el_segundo_solo_trae_vacios_no_espera_y_queda_lo_del_primero(
    primera_detenida, arboleda, rh, rh2
):
    de_rh, de_rh2 = _cliente(rh), _cliente(rh2)
    vacios = {"monto-imss": "", "monto-infonavit": "", "monto-isn": ""}

    primera, [segunda] = _mientras_la_primera_se_detiene(
        primera_detenida,
        lambda: de_rh.post(_cuotas(arboleda), ENVIO),
        lambda: de_rh2.post(_cuotas(arboleda), vacios),
    )

    assert segunda.status_code == 302
    assert primera.resultado().status_code == 302
    assert _mensajes(de_rh2, arboleda) == ["Cuotas de octubre de 2026: sin cambios."]
    assert _guardadas(arboleda) == {
        IMSS: (D("12345.67"), "rh"),
        INFONAVIT: (D("4321.09"), "rh"),
        ISN: (D("1500.00"), "rh"),
    }


def test_otro_mes_u_otra_obra_no_esperan_a_la_primera(primera_detenida, arboleda, cumbres, rh, rh2):
    """Control: el mismo mes de la misma obra sí espera (`hilos.la_segunda_espera`, en las de
    arriba)."""
    de_rh, de_rh2 = _cliente(rh), _cliente(rh2)

    primera, [septiembre, de_cumbres] = _mientras_la_primera_se_detiene(
        primera_detenida,
        lambda: de_rh.post(_cuotas(arboleda), ENVIO),
        lambda: de_rh2.post(_cuotas(arboleda, SEPTIEMBRE), {"monto-imss": "777.77"}),
        lambda: de_rh2.post(_cuotas(cumbres), {"monto-imss": "999.00"}),
    )

    assert [r.status_code for r in (septiembre, de_cumbres, primera.resultado())] == [302] * 3
    assert _mensajes(de_rh2, arboleda, SEPTIEMBRE) == [
        "Cuotas de septiembre de 2026 guardadas: 1 monto.",
        "Cuotas de octubre de 2026 guardadas: 1 monto.",
    ]
    assert _guardadas(arboleda, SEPTIEMBRE) == {IMSS: (D("777.77"), "rh2")}
    assert _guardadas(cumbres) == {IMSS: (D("999.00"), "rh2")}
    assert _guardadas(arboleda) == {
        IMSS: (D("12345.67"), "rh"),
        INFONAVIT: (D("4321.09"), "rh"),
        ISN: (D("1500.00"), "rh"),
    }


def test_si_choca_y_no_aparece_la_cuota_del_otro_el_error_sale_tal_cual(monkeypatch, arboleda, rh):
    """El alta choca con algo que no es la cuota de otro envío: no se repite."""
    chocadas = choca_el_primer_guardado(monkeypatch, CuotaDeManoDeObra, lambda cuota: cuota.tipo)

    with pytest.raises(IntegrityError, match="otra restricción"):
        cuotas.guardar(rh, arboleda, OCTUBRE, DE_OCTUBRE)

    assert chocadas == [IMSS]
    assert _guardadas(arboleda) == {}


def test_si_choca_el_alta_del_imss_no_cuenta_como_rival_el_isn_que_ya_estaba_guardado(
    monkeypatch, arboleda, rh
):
    """La cuota rival se busca solo entre las que este envío daba por nuevas: el ISN de octubre,
    ya guardado y que este envío cambia, no es la del otro envío, así que el error sale tal cual
    y nada se repite."""
    cuotas.guardar(rh, arboleda, OCTUBRE, {ISN: D("1500.00")})
    original = CuotaDeManoDeObra.save
    chocadas = []

    def chocar_la_primera_vez(self, *args, **kwargs):
        if not chocadas:
            chocadas.append(self.tipo)
            raise IntegrityError("otra restricción")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(CuotaDeManoDeObra, "save", chocar_la_primera_vez)

    with pytest.raises(IntegrityError, match="otra restricción"):
        cuotas.guardar(rh, arboleda, OCTUBRE, {IMSS: D("12345.67"), ISN: D("1600.00")})

    assert chocadas == [IMSS]
    assert _guardadas(arboleda) == {ISN: (D("1500.00"), rh.username)}
