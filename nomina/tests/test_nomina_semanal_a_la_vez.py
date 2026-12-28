"""Dos envíos a la vez de la nómina semanal de una semana nueva (spec #92, ticket #101): el
segundo se aplica como si hubiera llegado justo después del primero. La nómina semanal no toma
candado (ADR 0015) ni lleva marca contra el doble envío: fija un valor (ADR 0032). Lo único que
ordena a los dos es la restricción de una nómina por obra, maistro y semana.

Para abrir la ventana, el primer envío se detiene con su primera nómina ya dada de alta, con
`hilos.detener` sobre el `save` del modelo: el segundo, que también la da por nueva, espera esa
alta en el índice único. Es una excepción a la regla de `tests/hilos.py`, que detiene en
funciones públicas de un module colaborador: `semanal.guardar` no llama a ninguna entre leer lo
guardado y guardar, y la alta es lo único que los dos envíos se disputan.

Los montos distintos y el vacío que no se tocó, que no borra lo del primero, se prueban por la
operación (`semanal.guardar`), que contesta lo que dice el aviso; lo demás, y otra vez los vacíos
(el que no se tocó y el que sí), por la pantalla.

Hoy es el martes 20 de octubre de 2026 a las 9 h (`conftest._martes`): la semana en curso es la
del lunes 19/10."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import IntegrityError
from django.test import Client
from django.urls import reverse

from nomina import semanal
from nomina.models import NominaSemanal
from nomina.tests.a_la_vez import choca_el_primer_guardado
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario
from programa import semanas
from tests import hilos
from tests.elementos import mensajes
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

EN_CURSO = datetime.date(2026, 10, 19)
PASADA = datetime.date(2026, 10, 12)


@pytest.fixture
def arboleda():
    return crear_obra("Bosques Arboleda")


def _de_recursos_humanos(nombre, obra):
    usuario = crear_usuario(nombre)
    asignar(usuario, "recursos-humanos", obra)
    return usuario


@pytest.fixture
def rh(arboleda):
    return _de_recursos_humanos("rh", arboleda)


@pytest.fixture
def rosa(arboleda):
    return _de_recursos_humanos("rosa", arboleda)


@pytest.fixture
def lupe(arboleda):
    return _de_recursos_humanos("lupe", arboleda)


@pytest.fixture
def chuy(arboleda):
    return crear_maistro(arboleda, nombre="Chuy Ibarra", categoria="Albañilería")


@pytest.fixture
def pedro(arboleda):
    return crear_maistro(arboleda, nombre="Pedro Soto", categoria="Yesería")


@pytest.fixture
def primera_detenida(monkeypatch):
    """El primer envío se detiene con su primera nómina ya dada de alta (sin confirmar)."""
    return hilos.detener(monkeypatch, NominaSemanal, "save")


def _semanal(obra, semana=EN_CURSO) -> str:
    return f"{reverse('nomina:semanal', args=[obra.pk])}?semana={semana.isoformat()}"


def _mensajes(cliente, obra, semana=EN_CURSO) -> list[str]:
    return mensajes(cliente.get(_semanal(obra, semana)).content.decode())


def _guardadas(obra, semana=EN_CURSO) -> list[tuple[str, D, str]]:
    """(maistro, monto, quién la capturó) de cada nómina guardada de la semana, por maistro."""
    return [
        (n.maistro.nombre, n.monto, n.capturada_por.username)
        for n in NominaSemanal.objects.filter(obra=obra, semana=semana)
        .select_related("maistro", "capturada_por")
        .order_by("maistro__nombre")
    ]


@pytest.mark.parametrize("semana", [EN_CURSO, PASADA], ids=["la en curso", "la pasada"])
def test_el_mismo_contenido_a_la_vez_no_da_error_y_el_segundo_dice_sin_cambios(
    primera_detenida, arboleda, rh, chuy, pedro, semana
):
    uno, otro = hilos.dos_clientes(rh)
    envio = {f"monto-{chuy.pk}": "4500", f"monto-{pedro.pk}": "3800.50"}

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: uno.post(_semanal(arboleda, semana), envio),
        lambda: otro.post(_semanal(arboleda, semana), envio),
    )

    assert [r["Location"] for r in (primera.resultado(), segunda.resultado())] == [
        _semanal(arboleda, semana)
    ] * 2
    dia = f"{semana:%d/%m/%Y}"
    assert _mensajes(uno, arboleda, semana) == [
        f"Nómina de la semana del {dia} guardada: 2 montos."
    ]
    assert _mensajes(otro, arboleda, semana) == [f"Nómina de la semana del {dia}: sin cambios."]
    assert _guardadas(arboleda, semana) == [
        ("Chuy Ibarra", D("4500.00"), "rh"),
        ("Pedro Soto", D("3800.50"), "rh"),
    ]


def test_con_montos_distintos_queda_lo_del_que_choca_y_el_vacio_que_no_toco_no_borra(
    primera_detenida, arboleda, rh, chuy, pedro
):
    semana = semanas.de(arboleda, EN_CURSO)

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: semanal.guardar(rh, arboleda, semana, {chuy: D("4500"), pedro: D("3800.50")}),
        lambda: semanal.guardar(
            rh,
            arboleda,
            semana,
            {chuy: D("4700"), pedro: None},
            mostrado={chuy: None, pedro: None},
        ),
    )

    guardado = primera.resultado()
    assert ([n.maistro for n in guardado.guardadas], guardado.borradas) == ([chuy, pedro], 0)
    guardado = segunda.resultado()
    assert ([n.maistro for n in guardado.guardadas], guardado.borradas) == ([chuy], 0)
    assert _guardadas(arboleda) == [
        ("Chuy Ibarra", D("4700.00"), "rh"),
        ("Pedro Soto", D("3800.50"), "rh"),
    ]


def _abre(usuario, obra) -> tuple[Client, dict]:
    """El navegador de `usuario` y lo que manda la nómina que acaba de abrir."""
    cliente = Client()
    cliente.force_login(usuario)
    return cliente, envio_al_abrir(cliente, _semanal(obra), "[data-nomina-de-la-semana]")


def test_por_la_pantalla_el_que_choca_no_borra_al_maistro_que_no_toco(
    primera_detenida, arboleda, lupe, rosa, chuy, pedro
):
    de_lupe, abierta_de_lupe = _abre(lupe, arboleda)
    de_rosa, abierta_de_rosa = _abre(rosa, arboleda)

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: de_lupe.post(
            _semanal(arboleda),
            {**abierta_de_lupe, f"monto-{chuy.pk}": "4500.00", f"monto-{pedro.pk}": "2800.00"},
        ),
        lambda: de_rosa.post(
            _semanal(arboleda), {**abierta_de_rosa, f"monto-{chuy.pk}": "4700.00"}
        ),
    )

    assert [r.status_code for r in (primera.resultado(), segunda.resultado())] == [302, 302]
    assert _guardadas(arboleda) == [
        ("Chuy Ibarra", D("4700.00"), "rosa"),
        ("Pedro Soto", D("2800.00"), "lupe"),
    ]


def test_por_la_pantalla_el_que_choca_borra_el_monto_que_si_vacio(
    primera_detenida, arboleda, lupe, rosa, chuy, pedro
):
    semanal.guardar(lupe, arboleda, semanas.de(arboleda, EN_CURSO), {pedro: D("3800.50")})
    de_lupe, abierta_de_lupe = _abre(lupe, arboleda)
    de_rosa, abierta_de_rosa = _abre(rosa, arboleda)

    primera, segunda = hilos.la_segunda_espera(
        primera_detenida,
        lambda: de_lupe.post(
            _semanal(arboleda), {**abierta_de_lupe, f"monto-{chuy.pk}": "4500.00"}
        ),
        lambda: de_rosa.post(
            _semanal(arboleda),
            {**abierta_de_rosa, f"monto-{chuy.pk}": "4700.00", f"monto-{pedro.pk}": ""},
        ),
    )

    assert [r.status_code for r in (primera.resultado(), segunda.resultado())] == [302, 302]
    assert _guardadas(arboleda) == [("Chuy Ibarra", D("4700.00"), "rosa")]


def test_si_choca_y_no_aparece_la_nomina_del_otro_el_error_sale_tal_cual(
    monkeypatch, arboleda, rh, chuy, pedro
):
    """El alta choca con algo que no es la nómina de otro envío: no se repite."""
    chocadas = choca_el_primer_guardado(monkeypatch, NominaSemanal, lambda n: n.maistro.nombre)

    with pytest.raises(IntegrityError, match="otra restricción"):
        semanal.guardar(
            rh, arboleda, semanas.de(arboleda, EN_CURSO), {chuy: D("4500"), pedro: D("3800.50")}
        )

    assert chocadas == ["Chuy Ibarra"]
    assert _guardadas(arboleda) == []


def test_si_choca_el_alta_de_pedro_no_cuenta_como_rival_la_nomina_de_chuy_ya_guardada(
    monkeypatch, arboleda, rh, chuy, pedro
):
    """La nómina rival se busca solo entre las que este envío daba por nuevas: la de Chuy, ya
    guardada y que este envío cambia, no es la del otro envío, así que el error sale tal cual y
    nada se repite."""
    semana = semanas.de(arboleda, EN_CURSO)
    semanal.guardar(rh, arboleda, semana, {chuy: D("4500")})
    original = NominaSemanal.save
    chocadas = []

    def chocar_la_primera_vez(self, *args, **kwargs):
        if not chocadas:
            chocadas.append(self.maistro.nombre)
            raise IntegrityError("otra restricción")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(NominaSemanal, "save", chocar_la_primera_vez)

    with pytest.raises(IntegrityError, match="otra restricción"):
        semanal.guardar(rh, arboleda, semana, {pedro: D("3800.50"), chuy: D("4600")})

    assert chocadas == ["Pedro Soto"]
    assert _guardadas(arboleda) == [("Chuy Ibarra", D("4500"), rh.username)]
