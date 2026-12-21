"""La fecha de corte fija (#291): no se cambia una vez que la obra tiene saldo inicial de avance
o compras previas. `avance` y `compras` registran sus fuentes en `obras.ficha`; aquí se
reemplazan por dobles que se registran y se retiran."""

import datetime
from decimal import Decimal

import pytest
from django.urls import reverse

from cuentas.models import Cambio
from obras import ficha
from obras.forms import FormularioDeObra
from obras.tests.utiles import crear_administrador, crear_obra
from tests.elementos import elemento

pytestmark = pytest.mark.django_db

CORTE = datetime.date(2026, 10, 1)


def datos(nombre="Bosques Arboleda", fecha="2026-10-01", umbral="50000"):
    return {"nombre": nombre, "fecha_de_corte": fecha, "umbral_de_autorizacion": umbral}


def doble(nombre):
    obras: set[int] = set()
    real = ficha.registrar_usos_de_la_fecha_de_corte(nombre, lambda obra: obra.pk in obras)
    return obras, real


@pytest.fixture
def con_saldo():
    """Doble de `avance`: el conjunto de pk de las obras con saldo inicial de avance."""
    obras, real = doble("saldo inicial de avance")
    yield obras
    ficha.registrar_usos_de_la_fecha_de_corte("saldo inicial de avance", real)


@pytest.fixture
def con_previas():
    """Doble de `compras`: el conjunto de pk de las obras con compras previas."""
    obras, real = doble("compras previas")
    yield obras
    ficha.registrar_usos_de_la_fecha_de_corte("compras previas", real)


def editar(client, obra, **campos):
    client.force_login(crear_administrador())
    return client.post(reverse("obras:editar", args=[obra.pk]), datos(**campos))


def test_con_saldo_inicial_de_avance_la_fecha_de_corte_no_se_cambia(client, con_saldo, con_previas):
    arboleda = crear_obra(fecha_de_corte=CORTE)
    con_saldo.add(arboleda.pk)

    respuesta = editar(client, arboleda, fecha="2026-09-15")

    assert respuesta.status_code == 200
    error = elemento(respuesta.text, "#id_fecha_de_corte_error")
    assert "No se cambia: la obra ya tiene saldo inicial de avance." in error
    arboleda.refresh_from_db()
    assert arboleda.fecha_de_corte == CORTE


def test_con_saldo_y_compras_previas_el_rechazo_nombra_las_dos(client, con_saldo, con_previas):
    arboleda = crear_obra(fecha_de_corte=CORTE)
    con_saldo.add(arboleda.pk)
    con_previas.add(arboleda.pk)

    respuesta = editar(client, arboleda, fecha="2026-09-15")

    error = elemento(respuesta.text, "#id_fecha_de_corte_error")
    assert "la obra ya tiene compras previas y saldo inicial de avance." in error
    arboleda.refresh_from_db()
    assert arboleda.fecha_de_corte == CORTE


def test_sin_usos_la_fecha_de_corte_si_cambia(client, con_saldo, con_previas):
    arboleda = crear_obra(fecha_de_corte=CORTE)
    otra = crear_obra("Cumbres")
    con_saldo.add(otra.pk)
    con_previas.add(otra.pk)

    respuesta = editar(client, arboleda, fecha="2026-09-15")

    assert respuesta.status_code == 302
    arboleda.refresh_from_db()
    assert arboleda.fecha_de_corte == datetime.date(2026, 9, 15)


def _y_al_validar_ya_la_usa(monkeypatch, usadas: set, obra):
    """La obra empieza a usar su fecha de corte entre que se valida el formulario y se guarda."""
    original = FormularioDeObra.is_valid

    def mientras_tanto(form):
        valido = original(form)
        usadas.add(obra.pk)
        return valido

    monkeypatch.setattr(FormularioDeObra, "is_valid", mientras_tanto)


def test_si_la_obra_empieza_a_usar_su_fecha_al_guardar_tampoco_se_cambia(
    client, con_saldo, con_previas, monkeypatch
):
    arboleda = crear_obra(fecha_de_corte=CORTE)
    _y_al_validar_ya_la_usa(monkeypatch, con_previas, arboleda)

    respuesta = editar(client, arboleda, nombre="Arboleda II", fecha="2026-09-15", umbral="75000")

    assert respuesta.status_code == 200
    error = elemento(respuesta.text, "#id_fecha_de_corte_error")
    assert "No se cambia: la obra ya tiene compras previas." in error
    arboleda.refresh_from_db()
    assert (arboleda.nombre, arboleda.fecha_de_corte, arboleda.umbral_de_autorizacion) == (
        "Bosques Arboleda",
        CORTE,
        Decimal("50000"),
    )
    assert not Cambio.objects.exists()


def test_si_la_obra_empieza_a_usar_su_fecha_al_guardar_lo_demas_si_se_cambia(
    client, con_saldo, con_previas, monkeypatch
):
    arboleda = crear_obra(fecha_de_corte=CORTE)
    _y_al_validar_ya_la_usa(monkeypatch, con_previas, arboleda)

    assert editar(client, arboleda, umbral="75000").status_code == 302

    arboleda.refresh_from_db()
    assert arboleda.umbral_de_autorizacion == Decimal("75000")


def test_con_usos_el_nombre_y_el_umbral_se_guardan_sin_tocar_la_fecha(
    client, con_saldo, con_previas
):
    arboleda = crear_obra(fecha_de_corte=CORTE)
    con_saldo.add(arboleda.pk)
    con_previas.add(arboleda.pk)

    respuesta = editar(client, arboleda, nombre="Bosques Arboleda II", umbral="75000")

    assert respuesta.status_code == 302
    arboleda.refresh_from_db()
    assert arboleda.nombre == "Bosques Arboleda II"
    assert arboleda.umbral_de_autorizacion == Decimal("75000")
    assert arboleda.fecha_de_corte == CORTE
