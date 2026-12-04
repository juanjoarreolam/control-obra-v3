"""Un permiso de rol que solo, en la obra, no abre nada va con otro: la nota de su grupo del editor
de roles lo nombra y dice con cuál va (#473).

Para cada permiso de rol, un usuario con un rol hecho a la medida de ese solo permiso en la obra.
Lo que abre: las ligas del menú de la obra y de «General» que le pinta la casa de la obra, y la
ficha de la obra si se la deja editar. Si no abre nada, la nota de su grupo (`dependencia`) trae
su etiqueta, «entre comillas». Un permiso nuevo que no abre nada por sí solo pone roja esta prueba
hasta que la nota de su grupo lo nombre; otra nota del grupo no basta.

Vive en `tests/` y no en `cuentas/tests`: arma la obra y lee el menú de `config`, y cuentas es la
capa de abajo (`tests/arquitectura.py`).
"""

import pytest
from django.test import Client
from django.urls import reverse

from config.navegacion import GRUPOS_DE_LA_OBRA
from cuentas.acciones import ACCIONES_DE_ROL, GRUPOS_DE_PERMISOS, Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

# Lo que se abre fuera del menú de la obra: las ligas de «General» y editar la ficha, desde la
# casa de la obra.
GENERAL = "General"
EDITAR_LA_FICHA = "Editar la ficha de la obra"


def _grupo_de(permiso):
    return next(g for g in GRUPOS_DE_PERMISOS if permiso in g.permisos)


@pytest.fixture
def lo_que_abre():
    """Lo que abre quien solo tiene `permiso` en la obra: las ligas del menú de la obra y de
    «General», y `EDITAR_LA_FICHA` si la ficha le trae su formulario."""
    admin = crear_administrador()
    obra = crear_obra()
    casa = reverse("obras:obra", args=[obra.pk])
    ficha = reverse("obras:ficha", args=[obra.pk])

    def abre(permiso) -> list[str]:
        usuario = con_rol(admin, crear_usuario(f"solo-{permiso}"), obra, permiso)
        cliente = Client()
        cliente.force_login(usuario)
        respuesta = cliente.get(casa)
        assert respuesta.status_code == 200, permiso
        ligas = [
            ir.texto
            for grupo in respuesta.context["nav_grupos"]
            if grupo.titulo in GRUPOS_DE_LA_OBRA or grupo.titulo == GENERAL
            for ir in grupo.ligas
        ]
        de_la_ficha = cliente.get(ficha)
        assert de_la_ficha.status_code == 200, permiso
        return ligas + ([EDITAR_LA_FICHA] if de_la_ficha.context["form"] is not None else [])

    return abre


def test_el_permiso_que_solo_no_abre_nada_lo_nombra_la_nota_de_su_grupo(lo_que_abre):
    sueltos = [p for p in ACCIONES_DE_ROL if not lo_que_abre(p)]

    sin_nombrar = [
        f"{p} ({_grupo_de(p).nombre})"
        for p in sueltos
        if f"«{p.label}»" not in _grupo_de(p).dependencia
    ]
    assert sin_nombrar == [], (
        "Estos permisos, solos, no abren nada en la obra, y la nota de su grupo de "
        "`GRUPOS_DE_PERMISOS` (`dependencia`) no los nombra por su etiqueta para decir con cuál "
        "van: " + ", ".join(sin_nombrar)
    )
    # La regla se pregunta: hay permisos que solos no abren nada.
    assert Accion.CAPTURAR_PROGRAMA in sueltos


def test_ver_el_programa_solo_si_trae_su_liga(lo_que_abre):
    """El control positivo: el menú sí se pinta para un rol de un solo permiso."""
    assert "Programa semanal" in lo_que_abre(Accion.VER_PROGRAMA)


def test_lo_que_se_abre_fuera_del_menu_de_la_obra_tambien_cuenta(lo_que_abre):
    """Los maistros se abren en «General» y la ficha se edita desde la casa de la obra. Control:
    capturar el programa no abre ni lo uno ni lo otro."""
    assert "Maistros mayores" in lo_que_abre(Accion.MANTENER_MAISTROS)
    assert EDITAR_LA_FICHA in lo_que_abre(Accion.EDITAR_FICHA)
    assert lo_que_abre(Accion.CAPTURAR_PROGRAMA) == []
