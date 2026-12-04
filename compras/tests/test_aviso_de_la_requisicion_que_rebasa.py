"""El aviso de la requisición que rebasa el saldo, «a quienes puedan» editar o autorizar pedidos
(spec #702, ticket #704): les llega a los mismos que antes, con el enlace a los mismos, y los
roles de los candidatos se leen en una consulta, con cualquier número de usuarios con rol en la
obra.

El caso base: Arboleda (`compras.tests.utiles.arboleda`), con control de obra, residente, compras
y dirección; Real de Minas, donde compras también tiene rol; y los de los avisos
(`obras.tests.utiles.con_los_de_los_avisos`): compras-rm, compras-todas, compras-baja y autoriza.
Los candidatos de Arboleda son 6: control de obra, residente, compras, dirección, compras-todas y
autoriza. Las lecturas de roles se cuentan con `tests.consultas.roles_leidos`."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import requisiciones
from compras.acceso import ve_todas_las_requisiciones
from compras.tests.utiles import arboleda, requisitar
from cuentas.acciones import Accion
from obras import avisos
from obras.models import AvisoRecibido
from obras.tests.utiles import asignar, con_los_de_los_avisos, crear_obra, crear_usuario
from tests.consultas import anotar_consultas, roles_leidos

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    g = arboleda()
    g.real_de_minas = crear_obra("Real de Minas")
    return con_los_de_los_avisos(g)


def _enlaces_de_los_avisados() -> dict[str, str]:
    """De cada quien recibió un aviso, el enlace con que le llegó ("" si sin él)."""
    return dict(AvisoRecibido.objects.values_list("usuario__username", "aviso__enlace"))


def _que_rebasa(g):
    """Una requisición de un renglón que rebasa el saldo (la explosión del cemento en Muros del
    Edificio 1 es de 4 bultos), sin enviar."""
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("10"), motivo="Rebasa la explosión"
    )
    return requisicion


# --- A quién le llega, y con qué enlace ------------------------------------------------------


def test_la_requisicion_que_rebasa_avisa_a_quienes_editan_o_autorizan_pedidos(g):
    requisitar(g, (g.muros(1), "MAT-CEM", "10"))

    # Ni al residente, que la envió, ni a control de obra, compras-rm o compras-baja.
    assert set(_enlaces_de_los_avisados()) == {"compras", "direccion", "compras-todas", "autoriza"}


def test_la_requisicion_que_rebasa_lleva_el_enlace_solo_a_quien_ve_requisiciones(g):
    requisicion = requisitar(g, (g.muros(1), "MAT-CEM", "10"))

    enlace = reverse("compras:requisicion", args=[requisicion.pk])
    assert _enlaces_de_los_avisados() == {
        "compras": enlace,
        "direccion": enlace,
        "compras-todas": enlace,
        "autoriza": "",  # no ve requisiciones
    }


# --- Una lectura de roles -------------------------------------------------------------------


def test_los_roles_de_los_candidatos_se_leen_en_una_consulta_con_los_que_sean(g):
    def emitir():
        with anotar_consultas() as consultas:
            avisos.avisar(
                g.obra,
                "R-1 de residente rebasa el saldo por requisitar en 1 renglón.",
                a_quienes_puedan=[Accion.EDITAR_PEDIDOS, Accion.AUTORIZAR_PEDIDOS],
                de=g.residente,
                enlace="/compras/requisiciones/1/",
                abre=ve_todas_las_requisiciones,
            )
        return consultas

    con_el_caso_base = emitir()
    almacenistas = [crear_usuario(f"almacenista-{n}") for n in range(1, 7)]
    for almacenista in almacenistas:
        asignar(almacenista, "almacenista", g.obra)
    con_6_almacenistas = emitir()

    assert len(con_6_almacenistas) == len(con_el_caso_base)
    assert roles_leidos(con_el_caso_base) == roles_leidos(con_6_almacenistas) == 1
    # Control: los 6 son candidatos (sus roles venían en la lectura) y no reciben el aviso.
    for almacenista in almacenistas:
        assert roles_leidos(con_6_almacenistas, de=almacenista) == 1
    assert not AvisoRecibido.objects.filter(usuario__in=almacenistas).exists()
    assert AvisoRecibido.objects.filter(usuario=g.compras).count() == 2


def test_el_residente_envia_la_requisicion_desde_su_pantalla_y_los_roles_se_leen_dos_veces(
    client, g
):
    requisicion = _que_rebasa(g)
    client.force_login(g.residente)

    with anotar_consultas() as consultas:
        respuesta = client.post(reverse("compras:enviar", args=[requisicion.pk]))

    assert respuesta.status_code == 302
    # La del residente, al entrar, y la de los candidatos, una para todos; el enlace de cada
    # destinatario no lee más.
    assert roles_leidos(consultas) == 2
    assert roles_leidos(consultas, de=g.residente) == 1
    enlace = reverse("compras:requisicion", args=[requisicion.pk])
    assert _enlaces_de_los_avisados() == {
        "compras": enlace,
        "direccion": enlace,
        "compras-todas": enlace,
        "autoriza": "",
    }
