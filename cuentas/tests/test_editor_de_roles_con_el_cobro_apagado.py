"""Con el interruptor «Cobro al cliente» apagado (#487), el editor de roles no ofrece los permisos
que no abren nada: los del cobro al cliente y el del programa de entregas (#488). Los roles los
conservan guardados: guardar desde el editor, apagado, no se los quita, y al encender vuelven
marcados. Encendido, el editor queda como siempre (`test_editor_de_roles.py`).

Los datos: un rol con los tres, más tres permisos de otros grupos («ver el programa», «ver pagos»
y «ver costos»), y otro con solo dos de los tres: guardar no le pone el que no tenía.
"""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from cuentas.models import Cambio, Rol
from cuentas.tests.test_editor_de_roles import (
    _encabezado,
    _lo_que_manda_el_navegador,
    _marcados,
    _valores,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

DEL_COBRO = ["entregas.editar", "estimaciones.preparar", "estimaciones.ver"]
OTROS = ["costos.ver", "pagos.ver", "programa.ver"]


@pytest.fixture
def como_admin(client):
    admin = get_user_model().objects.create_user("admin", password="x", es_administrador=True)
    client.force_login(admin)
    return client


@pytest.fixture
def con_el_cobro():
    return Rol.objects.create(nombre="Cobro y más", permisos=sorted(DEL_COBRO + OTROS))


def _ofrecidos(html: str) -> list[str]:
    permisos = elemento(html, "#permisos-del-rol")
    return re.findall(r'<input[^>]*type="checkbox"[^>]*value="([^"]+)"', permisos)


def test_apagado_el_editor_no_ofrece_los_permisos_del_cobro_ni_su_grupo(
    como_admin, settings, con_el_cobro
):
    settings.COBRO_AL_CLIENTE = False
    pantalla = como_admin.get(reverse("cuentas:rol", args=[con_el_cobro.pk])).text

    for permiso in DEL_COBRO:
        assert f'value="{permiso}"' not in pantalla
    assert 'data-grupo-de-permisos="cobro"' not in pantalla
    assert "Cobro al cliente" not in elemento(pantalla, "#permisos-del-rol")
    # El control: la misma pantalla ofrece «ver el programa», en su grupo, que se llama «Programa»,
    # y marca lo que el rol tiene de los otros grupos.
    programa = elemento(pantalla, "[data-grupo-de-permisos=programa]")
    assert _encabezado(programa) == "Programa"
    assert 'value="programa.ver"' in programa
    assert _marcados(elemento(pantalla, "#permisos-del-rol")) == set(OTROS)
    assert len(_ofrecidos(pantalla)) == 30 == pantalla.count('type="checkbox"')
    assert len(elementos(pantalla, "[data-grupo-de-permisos]")) == 10


def test_apagado_guardar_el_rol_no_le_quita_los_del_cobro_y_al_encender_siguen_marcados(
    como_admin, settings, con_el_cobro
):
    url = reverse("cuentas:rol", args=[con_el_cobro.pk])
    settings.COBRO_AL_CLIENTE = False
    datos = _lo_que_manda_el_navegador(como_admin.get(url).text)
    datos["permisos"].remove("pagos.ver")
    datos["permisos"].append("almacen.ver")

    respuesta = como_admin.post(url, datos)

    assert respuesta.status_code == 302
    assert Rol.objects.get(pk=con_el_cobro.pk).permisos == sorted(
        [*DEL_COBRO, "almacen.ver", "costos.ver", "programa.ver"]
    )
    cambio = Cambio.objects.get().detalle
    assert (cambio["agrego"], cambio["quito"]) == (["almacen.ver"], ["pagos.ver"])

    settings.COBRO_AL_CLIENTE = True
    pantalla = como_admin.get(url).text
    marcados = _marcados(elemento(pantalla, "#permisos-del-rol"))
    assert marcados == {*DEL_COBRO, "almacen.ver", "costos.ver", "programa.ver"}
    assert _encabezado(elemento(pantalla, "[data-grupo-de-permisos=programa]")) == (
        "Programa y entregas"
    )


def test_apagado_un_rol_con_dos_de_los_tres_conserva_justo_esos_dos(como_admin, settings):
    dos = ["entregas.editar", "estimaciones.ver"]
    rol = Rol.objects.create(nombre="Dos del cobro", permisos=sorted([*dos, *OTROS]))
    url = reverse("cuentas:rol", args=[rol.pk])
    settings.COBRO_AL_CLIENTE = False

    respuesta = como_admin.post(url, _lo_que_manda_el_navegador(como_admin.get(url).text))

    assert respuesta.status_code == 302
    assert Rol.objects.get(pk=rol.pk).permisos == sorted([*dos, *OTROS])


def test_encendido_quitarle_uno_de_los_tres_se_guarda(como_admin, settings, con_el_cobro):
    url = reverse("cuentas:rol", args=[con_el_cobro.pk])
    settings.COBRO_AL_CLIENTE = True
    datos = _lo_que_manda_el_navegador(como_admin.get(url).text)
    datos["permisos"].remove("estimaciones.preparar")

    respuesta = como_admin.post(url, datos)

    assert respuesta.status_code == 302
    assert Rol.objects.get(pk=con_el_cobro.pk).permisos == sorted(
        ["entregas.editar", "estimaciones.ver", *OTROS]
    )
    assert Cambio.objects.get().detalle["quito"] == ["estimaciones.preparar"]


def test_apagado_un_rol_nuevo_no_trae_los_del_cobro(como_admin, settings):
    settings.COBRO_AL_CLIENTE = False
    url = reverse("cuentas:rol_nuevo")
    ofrecidos = _ofrecidos(como_admin.get(url).text)

    respuesta = como_admin.post(url, {"nombre": "Con todo lo ofrecido", "permisos": ofrecidos})

    assert respuesta.status_code == 302
    nuevo = Rol.objects.get(nombre="Con todo lo ofrecido")
    assert [p for p in DEL_COBRO if p in nuevo.permisos] == []
    # El control: trae todo lo demás que se ofrece, «ver el programa» incluido.
    assert "programa.ver" in nuevo.permisos
    assert len(nuevo.permisos) == 30

    # Ni a mano: el permiso que el editor no ofrece no entra.
    a_mano = como_admin.post(url, {"nombre": "A mano", "permisos": ["entregas.editar"]})
    assert a_mano.status_code == 200
    assert not Rol.objects.filter(nombre="A mano").exists()


# «Ver precio de venta» salió del catálogo (ADR 0002): «Obra y montos» ofrece lo mismo con el cobro
# encendido y apagado. Cuántos permisos ofrece el editor lo dicen, apagado,
# `test_apagado_el_editor_no_ofrece_los_permisos_del_cobro_ni_su_grupo` y
# `test_apagado_un_rol_nuevo_no_trae_los_del_cobro` y, encendido, `test_editor_de_roles.py`.

PRECIO = "precio_de_venta.ver"

NOTA_DE_OBRA_Y_MONTOS = (
    "«Ver el reporte de costo de la obra» exige además «Ver costos e importes», y con él abre "
    "también el reporte de ahorro de compra. «Ver costos e importes» no abre nada solo: muestra "
    "los montos de lo que abren los demás permisos. «Fijar el % de indirectos» se fija en la casa "
    "de la obra: no abre ninguna liga del menú."
)


def _obra_y_montos(pantalla: str) -> str:
    return elemento(pantalla, "[data-grupo-de-permisos=obra-y-montos]")


def _nota(grupo: str) -> str:
    return texto(elemento(grupo, "[data-nota-de-grupo]"))


@pytest.mark.parametrize("con_cobro", [False, True])
def test_obra_y_montos_ofrece_los_mismos_cuatro_y_la_misma_nota(como_admin, settings, con_cobro):
    settings.COBRO_AL_CLIENTE = con_cobro
    pantalla = como_admin.get(reverse("cuentas:rol_nuevo")).text
    grupo = _obra_y_montos(pantalla)

    assert _valores(grupo) == ["costos.ver", "reportes.ver", "ficha.editar", "indirectos.fijar"]
    assert _nota(grupo) == NOTA_DE_OBRA_Y_MONTOS
    assert f'value="{PRECIO}"' not in pantalla
    assert "precio de venta" not in pantalla.lower()


@pytest.mark.parametrize("con_cobro", [False, True])
def test_el_precio_de_venta_mandado_a_mano_no_crea_el_rol(como_admin, settings, con_cobro):
    settings.COBRO_AL_CLIENTE = con_cobro
    url = reverse("cuentas:rol_nuevo")

    a_mano = como_admin.post(url, {"nombre": "A mano", "permisos": ["costos.ver", PRECIO]})

    assert a_mano.status_code == 200
    assert not Rol.objects.filter(nombre="A mano").exists()
    # Control: sin ese valor, sí se crea.
    sin_el = como_admin.post(url, {"nombre": "A mano", "permisos": ["costos.ver"]})
    assert sin_el.status_code == 302
    assert Rol.objects.get(nombre="A mano").permisos == ["costos.ver"]
