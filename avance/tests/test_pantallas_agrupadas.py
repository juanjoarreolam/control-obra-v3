"""Las pantallas de avance que listan lotes los agrupan según «Agrupar por» (#342, spec #329):
el avance de la obra y del presupuesto, con el % de cada grupo ponderado como el de la obra; el
saldo inicial y una partida en todos los lotes. Con «ninguno», planas.

Los datos (`importes_redondos`): Edificio 1 con partidas de 400 (Muros 100 al 100 %) y
Edificios 2 y 3 de 17,896.80 cada uno (17,772.4444 sin la bolsa), en 0. Manzana 2: Edificios 1 y 3
(no consecutivos en el orden del presupuesto); Manzana 10: Edificio 2. Primera etapa: Edificio 1;
los otros sin etapa. El % de la Manzana 2 es 100 / 18,172.4444 = 0.6 % (el promedio de sus lotes
daría 12.5 %).

La obra, sus usuarios y el presupuesto clasificado se arman una sola vez por módulo (`_mundo`) y
cada prueba los recibe recién leídos de la base. La captura de Muros (`con_muros`) sigue por
prueba: con ella el saldo inicial ya no se abre, y su prueba lo abre sobre el mismo mundo."""

import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import override_settings
from django.urls import reverse

from avance import saldo_inicial
from avance.tests.utiles import con_importes_redondos, el_maistro
from cuentas.acciones import Accion
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.models import Obra
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, vigente
from presupuesto.models import Presupuesto
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

EDIFICIO_1, EDIFICIO_2, EDIFICIO_3 = (f"Entrega de Edificio {n}" for n in (1, 2, 3))
_HASHER_RAPIDO = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(scope="module")
def _mundo(django_db_setup, django_db_blocker) -> dict[str, int]:
    """Los pk de la obra, de control, de dirección y del presupuesto clasificado, armados una vez
    para el módulo y deshechos al terminar. El hasher barato de `conftest._hasher_rapido`, que aún
    no corre a esta altura, se pone aquí."""
    with (
        django_db_blocker.unblock(),
        override_settings(PASSWORD_HASHERS=_HASHER_RAPIDO),
        transaction.atomic(),
    ):
        yield _armar()
        transaction.set_rollback(True)


def _armar() -> dict[str, int]:
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion", obra)
    presupuesto = _clasificar(obra, control)
    return {
        "obra": obra.pk,
        "control": control.pk,
        "direccion": direccion.pk,
        "presupuesto": presupuesto.pk,
    }


# Recién leídos: tras el rollback de cada prueba, un objeto compartido quedaría viejo.


@pytest.fixture
def obra(_mundo):
    return Obra.objects.get(pk=_mundo["obra"])


@pytest.fixture
def control(_mundo):
    return get_user_model().objects.get(pk=_mundo["control"])


@pytest.fixture
def direccion(_mundo):
    return get_user_model().objects.get(pk=_mundo["direccion"])


@pytest.fixture
def residente_sin_costos(obra):
    rol = Rol.objects.get(clave="residente")
    rol.permisos = [p for p in rol.permisos if p != Accion.VER_COSTOS]
    rol.save()
    usuario = crear_usuario("residente")
    asignar(usuario, "residente", obra)
    return usuario


@pytest.fixture
def clasificado(_mundo):
    """El presupuesto con sus lotes en manzanas y etapas, sin capturas."""
    return Presupuesto.objects.get(pk=_mundo["presupuesto"])


def _clasificar(obra, control):
    presupuesto = con_importes_redondos(obra, control)
    lotes = _lotes(presupuesto)
    dos = ficha_del_lote.nueva_manzana(obra, "Manzana 2")
    diez = ficha_del_lote.nueva_manzana(obra, "Manzana 10")
    primera = ficha_del_lote.nueva_etapa(obra, "Primera etapa")
    ficha_del_lote.cambiar(lotes[EDIFICIO_1], manzana=dos, etapa=primera)
    ficha_del_lote.cambiar(lotes[EDIFICIO_2], manzana=diez, etapa=None)
    ficha_del_lote.cambiar(lotes[EDIFICIO_3], manzana=dos, etapa=None)
    return presupuesto


@pytest.fixture
def con_muros(obra, control, clasificado, archivos_en_memoria):
    """Muros del Edificio 1 al 100 %."""
    capturar_con_foto(
        archivos_en_memoria,
        control,
        obra,
        [_muros(clasificado, EDIFICIO_1)],
        100,
        maistro=el_maistro(obra),
    )
    return clasificado


def _lotes(presupuesto) -> dict:
    return {lote.nombre: lote for lote in vigente.lotes(presupuesto)}


def _muros(presupuesto, edificio):
    return next(
        p
        for p in vigente.partidas(presupuesto)
        if p.nombre == "Muros" and p.lote.nombre == edificio
    )


def _html(respuesta) -> str:
    assert respuesta.status_code == 200
    return re.sub(r"\s+", " ", respuesta.content.decode())


def _grupos(html: str) -> list[str]:
    return re.findall(r'data-grupo="([^"]*)"', html)


def _lotes_del_grupo(html: str, grupo: str) -> set[str]:
    return set(re.findall(r'data-lote="(\d+)"', elemento(html, f'[data-grupo="{grupo}"]')))


def _pks(presupuesto, *nombres) -> set[str]:
    lotes = _lotes(presupuesto)
    return {str(lotes[n].pk) for n in nombres}


def _avance_del_grupo(html: str, grupo: str) -> str:
    return elemento(elemento(html, f'[data-grupo="{grupo}"]'), "[data-avance-del-grupo]")


def test_el_presupuesto_agrupa_sus_lotes_por_manzana_con_el_porcentaje_de_cada_una(
    client, control, con_muros
):
    client.force_login(control)

    html = _html(
        client.get(reverse("avance:presupuesto", args=[con_muros.pk]), {"agrupar": "manzana"})
    )

    assert _grupos(html) == ["Manzana 2", "Manzana 10"]
    assert _lotes_del_grupo(html, "Manzana 2") == _pks(con_muros, EDIFICIO_1, EDIFICIO_3)
    assert _lotes_del_grupo(html, "Manzana 10") == _pks(con_muros, EDIFICIO_2)
    assert ">0.6 %<" in _avance_del_grupo(html, "Manzana 2")
    assert ">0 %<" in _avance_del_grupo(html, "Manzana 10")


def test_el_presupuesto_agrupa_por_etapa_si_la_obra_tiene_etapas(client, control, con_muros):
    client.force_login(control)

    html = _html(client.get(reverse("avance:presupuesto", args=[con_muros.pk])))

    assert _grupos(html) == ["Primera etapa", "Sin etapa"]
    assert _lotes_del_grupo(html, "Primera etapa") == _pks(con_muros, EDIFICIO_1)
    assert ">25 %<" in _avance_del_grupo(html, "Primera etapa")
    assert 'value="etapa" selected' in elemento(html, "#contenido")


def test_con_ninguno_el_presupuesto_sale_plano(client, control, con_muros):
    client.force_login(control)

    html = _html(
        client.get(reverse("avance:presupuesto", args=[con_muros.pk]), {"agrupar": "ninguno"})
    )

    assert _grupos(html) == []
    assert set(re.findall(r'data-lote="(\d+)"', elemento(html, "[data-lotes]"))) == _pks(
        con_muros, EDIFICIO_1, EDIFICIO_2, EDIFICIO_3
    )


def test_el_filtro_por_etapa_sigue_filtrando_los_lotes_agrupados(client, control, con_muros):
    client.force_login(control)

    html = _html(
        client.get(
            reverse("avance:presupuesto", args=[con_muros.pk]),
            {"etapa": ficha_del_lote.SIN, "agrupar": "manzana"},
        )
    )

    assert _lotes_del_grupo(html, "Manzana 2") == _pks(con_muros, EDIFICIO_3)
    assert _lotes_del_grupo(html, "Manzana 10") == _pks(con_muros, EDIFICIO_2)


def test_cada_lote_dice_su_manzana_y_su_etapa_en_una_celda_que_el_celular_no_oculta(
    client, control, con_muros
):
    client.force_login(control)
    lotes = _lotes(con_muros)

    html = _html(client.get(reverse("avance:presupuesto", args=[con_muros.pk])))

    celda = elemento(elemento(html, f"[data-lote={lotes[EDIFICIO_1].pk}]"), "[data-clasificacion]")
    assert "Manzana 2" in celda and "Primera etapa" in celda
    assert "celda--oculta" not in celda
    otra = elemento(elemento(html, f"[data-lote={lotes[EDIFICIO_2].pk}]"), "[data-clasificacion]")
    assert "Manzana 10" in otra and "Sin etapa" in otra


def test_la_obra_da_el_porcentaje_de_cada_grupo_de_lotes(client, obra, control, con_muros):
    client.force_login(control)
    url = reverse("avance:obra", args=[obra.pk])

    html = _html(client.get(url, {"agrupar": "manzana"}))
    plana = _html(client.get(url, {"agrupar": "ninguno"}))

    assert _grupos(html) == ["Manzana 2", "Manzana 10"]
    assert ">0.6 %<" in _avance_del_grupo(html, "Manzana 2")
    assert ">0 %<" in _avance_del_grupo(html, "Manzana 10")
    assert ">2<" in elemento(elemento(html, '[data-grupo="Manzana 2"]'), "[data-cuenta]")
    assert _grupos(plana) == []
    assert con_muros.nombre in elemento(plana, "[data-presupuestos]")  # control positivo


def test_el_importe_de_cada_grupo_solo_a_quien_ve_costos(
    client, obra, direccion, residente_sin_costos, con_muros
):
    url = reverse("avance:presupuesto", args=[con_muros.pk])
    de_la_obra = reverse("avance:obra", args=[obra.pk])
    # Manzana 2: 400 + 17,896.80.
    client.force_login(direccion)
    for pantalla in (url, de_la_obra):
        html = _html(client.get(pantalla, {"agrupar": "manzana"}))
        assert muestra_monto(elemento(html, '[data-grupo="Manzana 2"]'), D("18296.80")), pantalla

    client.force_login(residente_sin_costos)
    for pantalla in (url, de_la_obra):
        html = _html(client.get(pantalla, {"agrupar": "manzana"}))
        assert ">0.6 %<" in _avance_del_grupo(html, "Manzana 2"), pantalla
        assert not muestra_monto(html, D("18296.80")), pantalla


def test_una_partida_en_todos_los_lotes_agrupa_sus_lotes_con_su_porcentaje(
    client, control, con_muros
):
    client.force_login(control)
    url = reverse("avance:posicion", args=[_muros(con_muros, EDIFICIO_1).pk])
    lotes = _lotes(con_muros)

    html = _html(client.get(url, {"agrupar": "manzana"}))
    plana = _html(client.get(url, {"agrupar": "ninguno"}))

    assert _grupos(html) == ["Manzana 2", "Manzana 10"]
    assert _lotes_del_grupo(html, "Manzana 2") == _pks(con_muros, EDIFICIO_1, EDIFICIO_3)
    # Muros: 100 en el Edificio 1, al 100 %, y 4,440 en cada uno de los otros, sin la bolsa.
    assert ">2.2 %<" in _avance_del_grupo(html, "Manzana 2")
    assert ">0 %<" in _avance_del_grupo(html, "Manzana 10")
    celda = elemento(elemento(html, f"[data-lote={lotes[EDIFICIO_1].pk}]"), "[data-clasificacion]")
    assert "Manzana 2" in celda and "Primera etapa" in celda
    assert _grupos(plana) == []
    assert set(re.findall(r'data-lote="(\d+)"', elemento(plana, "[data-lotes]"))) == _pks(
        con_muros, EDIFICIO_1, EDIFICIO_2, EDIFICIO_3
    )


def test_el_saldo_inicial_agrupa_los_lotes_de_cada_presupuesto(client, obra, control, clasificado):
    saldo_inicial.abrir(control, obra)
    client.force_login(control)
    url = reverse("avance:saldo", args=[obra.pk])
    lotes = _lotes(clasificado)

    html = _html(client.get(url, {"agrupar": "manzana"}))
    por_etapa = _html(client.get(url))
    plana = _html(client.get(url, {"agrupar": "ninguno"}))

    assert _grupos(html) == ["Manzana 2", "Manzana 10"]
    assert _lotes_del_grupo(html, "Manzana 2") == _pks(clasificado, EDIFICIO_1, EDIFICIO_3)
    assert _grupos(por_etapa) == ["Primera etapa", "Sin etapa"]
    celda = elemento(elemento(html, f"[data-lote={lotes[EDIFICIO_3].pk}]"), "[data-clasificacion]")
    assert "Manzana 2" in celda and "Sin etapa" in celda
    assert _grupos(plana) == []
    assert len(elementos(plana, "[data-lote]")) == 3
