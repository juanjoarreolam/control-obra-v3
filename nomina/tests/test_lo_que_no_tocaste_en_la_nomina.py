"""La nómina semanal no reescribe lo que la persona no tocó (spec #186, #193): cada casilla manda
lo que mostraba al abrir y solo se escribe la que cambió; si las dos personas cambiaron la misma,
queda lo último que se guardó. Rosa abre la pantalla, Lupe guarda, y Rosa manda después el
formulario tal como se le pintó.

Hoy es el martes 20 de octubre de 2026 a las 9 h (`conftest._martes`): la semana en curso es la
del lunes 19/10."""

import datetime
from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from nomina import semanal
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario
from programa import semanas
from tests.elementos import elemento, mensajes
from tests.envio import como_datos, envio_al_abrir, lo_que_manda

pytestmark = pytest.mark.django_db

EN_CURSO = datetime.date(2026, 10, 19)
FORMULARIO = "[data-nomina-de-la-semana]"
NOMINA = "Nómina de la semana del 19/10/2026"


@pytest.fixture
def obra():
    return crear_obra("Torre Arce")


@pytest.fixture
def chuy(obra):
    return crear_maistro(obra, nombre="Chuy Ibarra", categoria="Albañilería")


@pytest.fixture
def pedro(obra):
    return crear_maistro(obra, nombre="Pedro Soto", categoria="Yesería")


class _Persona:
    """Alguien de recursos humanos con su navegador."""

    def __init__(self, nombre, obra):
        self.usuario = crear_usuario(nombre)
        asignar(self.usuario, "recursos-humanos", obra)
        self.obra = obra
        self.url = reverse("nomina:semanal", args=[obra.pk])
        self.cliente = Client()
        self.cliente.force_login(self.usuario)

    def abre(self) -> dict:
        return envio_al_abrir(self.cliente, self.url, FORMULARIO)

    def manda(self, envio, montos=None) -> str:
        """Escribe `montos` ({maistro: texto}) en lo que tenía abierto y guarda; la página que
        ve después."""
        escrito = {f"monto-{maistro.pk}": monto for maistro, monto in (montos or {}).items()}
        return self.cliente.post(self.url, {**envio, **escrito}, follow=True).text

    def captura(self, montos) -> None:
        """Guarda por la operación, sin pantalla: {maistro: monto o None}."""
        semanal.guardar(self.usuario, self.obra, semanas.de(self.obra, EN_CURSO), montos)


@pytest.fixture
def rosa(obra, chuy, pedro):
    return _Persona("rosa", obra)


@pytest.fixture
def lupe(obra, chuy, pedro):
    return _Persona("lupe", obra)


def _guardado(obra) -> dict:
    """{maistro: (monto, quién lo capturó)} de la semana."""
    return {
        r.maistro: (r.monto, r.capturada_por.username)
        for r in semanal.de_la_semana(obra, semanas.de(obra, EN_CURSO))
        if r.nomina
    }


# La casilla que la persona no cambió.


@pytest.mark.parametrize(
    ("decia", "de_lupe", "queda"),
    [
        (None, "4500.00", (D("4500.00"), "lupe")),
        ("4500.00", "5000.00", (D("5000.00"), "lupe")),
        ("4500.00", None, None),
    ],
    ids=["vacia-y-lupe-la-llena", "con-monto-y-lupe-lo-cambia", "con-monto-y-lupe-lo-vacia"],
)
def test_la_casilla_que_rosa_no_toco_se_queda_como_la_dejo_lupe(
    obra, chuy, pedro, rosa, lupe, decia, de_lupe, queda
):
    if decia:
        rosa.captura({chuy: D(decia)})
    abierta = rosa.abre()
    lupe.captura({chuy: D(de_lupe) if de_lupe else None})

    html = rosa.manda(abierta, {pedro: "3000.00"})

    assert mensajes(html) == [f"{NOMINA} guardada: 1 monto."]
    esperado = {pedro: (D("3000.00"), "rosa")}
    assert _guardado(obra) == (esperado | {chuy: queda} if queda else esperado)


def test_guardar_sin_tocar_nada_no_borra_lo_que_puso_lupe(obra, chuy, rosa, lupe):
    abierta = rosa.abre()
    lupe.captura({chuy: D("4500.00")})

    html = rosa.manda(abierta)

    assert mensajes(html) == [f"{NOMINA}: sin cambios."]
    assert _guardado(obra) == {chuy: (D("4500.00"), "lupe")}


def test_el_mismo_monto_escrito_de_otra_forma_no_es_un_cambio(obra, chuy, pedro, rosa, lupe):
    rosa.captura({chuy: D("4500.00")})
    abierta = rosa.abre()
    lupe.captura({chuy: D("5000.00")})

    rosa.manda(abierta, {chuy: "4500", pedro: "3000"})

    assert _guardado(obra) == {chuy: (D("5000.00"), "lupe"), pedro: (D("3000.00"), "rosa")}


# El maistro que la pantalla no mostraba.


def test_el_maistro_que_la_pantalla_no_mostraba_conserva_su_monto(obra, pedro, rosa, lupe):
    abierta = rosa.abre()
    tomas = crear_maistro(obra, nombre="Tomás Vela", categoria="Herrería")
    lupe.captura({tomas: D("3200.00")})

    rosa.manda(abierta, {pedro: "3000.00"})

    assert _guardado(obra) == {tomas: (D("3200.00"), "lupe"), pedro: (D("3000.00"), "rosa")}


def test_tras_un_error_el_maistro_que_no_se_mostraba_sale_con_su_monto_y_no_se_toca(
    obra, pedro, rosa, lupe
):
    """También si Lupe se lo cambia entre el error y el reenvío: Rosa no lo tocó."""
    abierta = rosa.abre()
    tomas = crear_maistro(obra, nombre="Tomás Vela", categoria="Herrería")
    lupe.captura({tomas: D("3200.00")})

    html = rosa.manda(abierta, {pedro: "-50.00"})
    de_nuevo = como_datos(lo_que_manda(html, FORMULARIO))
    lupe.captura({tomas: D("3500.00")})
    rosa.manda(de_nuevo, {pedro: "3000.00"})

    assert de_nuevo[f"monto-{tomas.pk}"] == ["3200.00"]
    assert _guardado(obra) == {tomas: (D("3500.00"), "lupe"), pedro: (D("3000.00"), "rosa")}


# Las dos cambian la misma casilla: queda lo último.


def test_si_las_dos_cambian_la_misma_casilla_queda_lo_ultimo_sin_otro_aviso(obra, chuy, rosa, lupe):
    rosa.captura({chuy: D("4500.00")})
    abierta = rosa.abre()
    lupe.captura({chuy: D("5000.00")})

    html = rosa.manda(abierta, {chuy: "4800.00"})

    assert mensajes(html) == [f"{NOMINA} guardada: 1 monto."]
    assert _guardado(obra) == {chuy: (D("4800.00"), "rosa")}


def test_vaciar_la_casilla_que_lupe_cambio_la_deja_vacia(obra, chuy, pedro, rosa, lupe):
    rosa.captura({chuy: D("4500.00"), pedro: D("2800.00")})
    abierta = rosa.abre()
    lupe.captura({chuy: D("5000.00")})

    html = rosa.manda(abierta, {chuy: ""})

    assert mensajes(html) == [f"{NOMINA} guardada: 1 borrado."]
    assert _guardado(obra) == {pedro: (D("2800.00"), "rosa")}


def test_vaciar_la_casilla_que_lupe_ya_vacio_no_da_error(obra, chuy, pedro, rosa, lupe):
    rosa.captura({chuy: D("4500.00"), pedro: D("2800.00")})
    abierta = rosa.abre()
    lupe.captura({chuy: None})

    html = rosa.manda(abierta, {chuy: ""})

    assert mensajes(html) == [f"{NOMINA}: sin cambios."]
    assert _guardado(obra) == {pedro: (D("2800.00"), "rosa")}


def test_escribir_cero_donde_estaba_vacio_es_un_cambio(obra, chuy, rosa, lupe):
    abierta = rosa.abre()
    lupe.captura({chuy: D("4500.00")})

    rosa.manda(abierta, {chuy: "0"})

    assert _guardado(obra) == {chuy: (D("0.00"), "rosa")}


# Lo que no viene en el envío, y lo que llega sin lo mostrado.


def test_la_casilla_que_no_viene_no_se_toca(obra, chuy, pedro, rosa, lupe):
    lupe.captura({chuy: D("4500.00")})

    rosa.manda({f"monto-{pedro.pk}": "3000.00"})

    assert _guardado(obra) == {chuy: (D("4500.00"), "lupe"), pedro: (D("3000.00"), "rosa")}


def test_la_casilla_que_llega_vacia_y_mostraba_un_monto_se_borra(obra, chuy, pedro, rosa, lupe):
    lupe.captura({chuy: D("4500.00"), pedro: D("2800.00")})

    rosa.manda({f"monto-{chuy.pk}": "", f"initial-monto-{chuy.pk}": "4500.00"})

    assert _guardado(obra) == {pedro: (D("2800.00"), "lupe")}


@pytest.mark.parametrize("mostrado", [None, "mil", "NaN"], ids=["no-llega", "texto", "nan"])
def test_sin_lo_mostrado_se_guarda_lo_que_llega(obra, chuy, pedro, rosa, lupe, mostrado):
    """Una pantalla abierta antes de que mandara lo mostrado, o lo mostrado que no se lee."""
    lupe.captura({chuy: D("4500.00")})
    envio = {f"monto-{chuy.pk}": "", f"monto-{pedro.pk}": "3000.00"}
    if mostrado:
        envio |= {f"initial-{campo}": mostrado for campo in list(envio)}

    rosa.manda(envio)

    assert _guardado(obra) == {pedro: (D("3000.00"), "rosa")}


# Tras un error.


def test_tras_un_error_lo_no_tocado_sigue_como_no_tocado(obra, chuy, pedro, rosa, lupe):
    abierta = rosa.abre()
    lupe.captura({chuy: D("4500.00")})

    con_error = rosa.manda(abierta, {pedro: "-50.00"})
    antes = _guardado(obra)
    rosa.manda(como_datos(lo_que_manda(con_error, FORMULARIO)), {pedro: "3000.00"})

    assert "Revisa los montos marcados: no se guardó nada." in elemento(con_error, "[data-rechazo]")
    assert antes == {chuy: (D("4500.00"), "lupe")}
    assert _guardado(obra) == {chuy: (D("4500.00"), "lupe"), pedro: (D("3000.00"), "rosa")}


def test_tras_un_error_lo_escrito_sin_lo_mostrado_se_guarda_al_reenviar(
    obra, chuy, pedro, rosa, lupe
):
    """La pantalla vieja que vuelve con un error no da por mostrado lo que la persona escribió."""
    lupe.captura({chuy: D("4500.00")})

    con_error = rosa.manda({f"monto-{chuy.pk}": "4800.00", f"monto-{pedro.pk}": "-50.00"})
    rosa.manda(como_datos(lo_que_manda(con_error, FORMULARIO)), {pedro: "3000.00"})

    assert _guardado(obra) == {chuy: (D("4800.00"), "rosa"), pedro: (D("3000.00"), "rosa")}
