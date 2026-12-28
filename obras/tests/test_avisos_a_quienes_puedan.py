"""Un aviso «a quienes puedan» lee de una vez quiénes pueden en la obra (spec #702, ticket #704):
los roles de todos los candidatos (los usuarios activos con algún rol en la obra o en todas) en
una consulta, que entra a la memoria de los permisos del ámbito en curso; fuera de una petición,
el aviso abre el suyo mientras emite.

El caso base: Arboleda, con control de obra, residente, compras y dirección asignados en ella;
Real de Minas, donde compras también tiene rol; y los de los avisos
(`obras.tests.utiles.con_los_de_los_avisos`): compras-rm, compras-todas, compras-baja y autoriza.
Es el de `compras.tests.utiles.arboleda` sin su presupuesto, que aquí no hace falta (y `obras` no
importa de `compras`). Las lecturas de roles se cuentan con `tests.consultas.roles_leidos`."""

from types import SimpleNamespace

import pytest

from cuentas.acciones import Accion
from cuentas.permisos import ambito, tiene
from obras import avisos
from obras.asignaciones import quitar_rol
from obras.familias import Con
from obras.models import Asignacion, Aviso, AvisoRecibido
from obras.tests.utiles import asignar, con_los_de_los_avisos, crear_obra, crear_usuario
from tests.consultas import anotar_consultas, roles_leidos

pytestmark = pytest.mark.django_db

# La pregunta del aviso diario de obra sin programa (`programa.avisos.A_QUIENES`) y una como la
# de su enlace: `obras` no importa de `programa`.
A_QUIENES_DEL_PROGRAMA = [
    Accion.CAPTURAR_PROGRAMA,
    Accion.EDITAR_PRESUPUESTOS,
    Accion.AUTORIZAR_PEDIDOS,
]
VEN_EL_PROGRAMA = Con(Accion.VER_PROGRAMA)
# Como la de `compras.acceso.PEDIDOS`, la pantalla del enlace del aviso de la recepción.
ABREN_LOS_PEDIDOS = Con(Accion.VER_PEDIDOS, Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS)


@pytest.fixture
def g():
    g = SimpleNamespace(
        obra=crear_obra("Bosques Arboleda"), real_de_minas=crear_obra("Real de Minas")
    )
    for nombre, rol in (
        ("control", "control-de-obra"),
        ("residente", "residente"),
        ("compras", "compras"),
        ("direccion", "direccion"),
    ):
        setattr(g, nombre, crear_usuario(nombre))
        asignar(getattr(g, nombre), rol, g.obra)
    return con_los_de_los_avisos(g)


def _destinatarios(texto: str) -> set[str]:
    return set(
        AvisoRecibido.objects.filter(aviso__texto=texto).values_list("usuario__username", flat=True)
    )


# --- A quién le llega -----------------------------------------------------------------------


def test_un_aviso_a_quienes_editan_pedidos_llega_a_compras_y_a_compras_todas(g):
    texto = "La recepción 4 de P-2 trae más de lo pedido."

    avisos.avisar(
        g.obra,
        texto,
        a_quienes_puedan=[Accion.EDITAR_PEDIDOS],
        enlace="/recepcion/4/",
        abre=ABREN_LOS_PEDIDOS.en,
    )

    assert _destinatarios(texto) == {"compras", "compras-todas"}  # ni dirección ni autoriza


def test_a_quienes_autorizan_pedidos_en_real_de_minas_no_hay_nadie_y_en_arboleda_si(g):
    en_real_de_minas = avisos.avisar(
        g.real_de_minas, "P-3 espera autorización.", a_quienes_puedan=[Accion.AUTORIZAR_PEDIDOS]
    )

    assert en_real_de_minas is None
    # El caso base ya dejó uno: dirección supo que «autoriza» recibió un rol que autoriza pedidos.
    assert not Aviso.objects.filter(obra=g.real_de_minas).exists()

    avisos.avisar(g.obra, "P-5 espera autorización.", a_quienes_puedan=[Accion.AUTORIZAR_PEDIDOS])

    assert _destinatarios("P-5 espera autorización.") == {"direccion", "autoriza"}


def test_a_quienes_ven_la_obra_les_llega_con_cualquier_rol_en_ella_o_en_todas(g):
    """`VER_OBRA` es implícita: cuenta cualquier rol. Son los 6 candidatos de Arboleda."""
    avisos.avisar(g.obra, "Para todos", a_quienes_puedan=[Accion.VER_OBRA])

    assert _destinatarios("Para todos") == {
        "control",
        "residente",
        "compras",
        "direccion",
        "compras-todas",
        "autoriza",
    }  # ni compras-rm, que solo tiene rol en Real de Minas, ni compras-baja


def test_el_permiso_que_tiene_en_otra_obra_no_cuenta_en_esta(g):
    """Leer todos los roles de cada candidato no le da en Arboleda lo que puede en Real de Minas."""
    de_dos_obras = crear_usuario("residente-y-compras-rm")
    asignar(de_dos_obras, "residente", g.obra)
    asignar(de_dos_obras, "compras", g.real_de_minas)

    avisos.avisar(g.obra, "En Arboleda", a_quienes_puedan=[Accion.EDITAR_PEDIDOS])
    avisos.avisar(g.real_de_minas, "En Real de Minas", a_quienes_puedan=[Accion.EDITAR_PEDIDOS])

    assert _destinatarios("En Arboleda") == {"compras", "compras-todas"}
    assert _destinatarios("En Real de Minas") == {
        "compras",
        "compras-rm",
        "compras-todas",
        "residente-y-compras-rm",
    }


# --- Una lectura de roles -------------------------------------------------------------------


def test_dentro_de_un_ambito_el_aviso_deja_leidos_todos_los_roles_de_los_candidatos(g):
    with ambito():
        avisos.avisar(
            g.obra, "P-5 espera autorización.", a_quienes_puedan=[Accion.AUTORIZAR_PEDIDOS]
        )
        with anotar_consultas() as consultas:
            en_real_de_minas = tiene(g.compras, Accion.EDITAR_PEDIDOS, g.real_de_minas)
            en_arboleda = tiene(g.compras, Accion.EDITAR_PEDIDOS, g.obra)
            residente_en_real_de_minas = tiene(g.residente, Accion.EDITAR_PEDIDOS, g.real_de_minas)

    assert en_real_de_minas  # el aviso leyó todos sus roles, no solo los de Arboleda
    assert en_arboleda
    assert not residente_en_real_de_minas
    assert roles_leidos(consultas) == 0
    # Control: compras no recibió el aviso; sus roles se leyeron por ser candidato.
    assert _destinatarios("P-5 espera autorización.") == {"direccion", "autoriza"}


# --- Fuera de una petición ------------------------------------------------------------------


def _aviso_del_programa(g, texto: str):
    return avisos.avisar(
        g.obra,
        texto,
        a_quienes_puedan=A_QUIENES_DEL_PROGRAMA,
        enlace=f"/programa/{g.obra.pk}/",
        asunto="sin programa",
        abre=VEN_EL_PROGRAMA.en,
    )


def test_fuera_de_una_peticion_el_aviso_lee_los_roles_en_una_consulta(g):
    texto = "Falta el programa semanal de la semana del 26/10/2026."

    with anotar_consultas() as consultas:
        _aviso_del_programa(g, texto)

    assert _destinatarios(texto) == {"residente", "control", "direccion", "autoriza"}
    assert roles_leidos(consultas) == 1
    # Control: la pregunta del enlace sí se hizo (autoriza no ve el programa).
    enlaces = dict(
        AvisoRecibido.objects.filter(aviso__texto=texto).values_list(
            "usuario__username", "aviso__enlace"
        )
    )
    assert enlaces["autoriza"] == ""
    assert enlaces["residente"] == f"/programa/{g.obra.pk}/"


def test_lo_que_lee_el_aviso_fuera_de_una_peticion_no_se_queda(g):
    _aviso_del_programa(g, "Falta el programa semanal de la semana del 26/10/2026.")

    with anotar_consultas() as consultas:
        edita = tiene(g.residente, Accion.EDITAR_REQUISICIONES, g.obra)

    assert edita
    assert roles_leidos(consultas, de=g.residente) == 1


def test_sin_el_rol_de_residente_el_siguiente_aviso_ya_no_le_llega(g):
    _aviso_del_programa(g, "Falta el programa (1)")
    suya = Asignacion.objects.get(usuario=g.residente, obra=g.obra)
    quitar_rol(crear_usuario("admin-que-quita", es_administrador=True), suya)

    _aviso_del_programa(g, "Falta el programa (2)")

    assert "residente" in _destinatarios("Falta el programa (1)")  # el leído antes se queda
    assert "residente" not in _destinatarios("Falta el programa (2)")
    assert "control" in _destinatarios("Falta el programa (2)")
