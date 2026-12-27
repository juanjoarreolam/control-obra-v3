"""Pagos sale de Compras (spec #35, ticket #46): lo que pierden compras, control de obra y
residente con la migración de sus roles de serie, el cuadre de los pedidos que se queda en Compras,
la navegación inferior sin el atajo de «Registrar pagos» y las ligas de regreso a Pagos.

Los datos están en `pagos.tests.casos` (Arboleda con CA-1: importe $11,600.00 y pagado $6,000.00)
y `pagos.tests.casos_de_contratos` (Arboleda con C-1, autorizado). Los usuarios tienen sus roles
de serie en Arboleda: compras, residente y dirección (`compras.tests.utiles.arboleda`), control de
obra, contabilidad y el almacenista; y «registra-sin-costos», con solo «Registrar pagos» ahí.
"""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.models import Rol
from obras.asignaciones import asignar_rol
from pagos.tests import casos_de_lo_retenido
from pagos.tests.casos import Casos
from pagos.tests.casos_de_contratos import AHORA, Contratos
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

PAGOS = reverse("pagos:lo_por_pagar")
POR_PAGAR_A_CONTRATISTAS = reverse("reportes:por_pagar")
FONDO = "Fondo de garantía"
# Nada recibido y $8,120.00 facturados (F1 y F2), bajo lo pedido: una sola diferencia.
DIFERENCIAS_DE_CA1 = ["Facturado mayor que lo recibido por $8,120.00"]
_TEXTO_DE_LA_LIGA = re.compile(r'<span class="nav__texto">([^<]+)</span>')


@pytest.fixture
def reloj(time_machine):
    time_machine.move_to(AHORA, tick=False)


@pytest.fixture
def c(reloj, archivos_en_memoria):
    casos = Casos(archivos_en_memoria)
    casos.contratos = Contratos(casos)
    casos.control = casos.contratos.control
    casos.c1 = casos.contratos.c1
    casos.registra_sin_costos = _con_un_rol(
        casos.admin, "registra-sin-costos", casos.arboleda, Accion.REGISTRAR_PAGOS
    )
    return casos


def _con_un_rol(admin, nombre: str, obra, *permisos):
    """Un usuario con un rol a la medida, con solo esos permisos, en `obra`."""
    usuario = get_user_model().objects.create_user(username=nombre)
    rol = Rol.objects.create(nombre=f"Solo {nombre}", permisos=[str(p) for p in permisos])
    asignar_rol(admin, usuario, rol, obra)
    return usuario


def _con_su_rol_de_serie(admin, nombre: str, clave: str, obra):
    usuario = get_user_model().objects.create_user(username=nombre)
    asignar_rol(admin, usuario, Rol.objects.get(clave=clave), obra)
    return usuario


def _abrir(client, usuario, url: str, **filtros):
    client.force_login(usuario)
    return client.get(url, filtros)


def _pantalla(client, usuario, url: str, **filtros) -> str:
    respuesta = _abrir(client, usuario, url, **filtros)
    assert respuesta.status_code == 200, url
    return respuesta.text


def _casa(client, usuario, obra) -> str:
    return _pantalla(client, usuario, reverse("obras:obra", args=[obra.pk]))


def _modulo(html: str, titulo: str) -> str:
    """El módulo `titulo` del menú; vacío si no sale."""
    menu = elemento(html, "#menu")
    return elemento(menu, f'[data-modulo="{titulo}"]') if f'data-modulo="{titulo}"' in menu else ""


def _ligas(modulo: str) -> list[str]:
    """El texto de cada liga del módulo (de uno de una sola liga, su título)."""
    return _TEXTO_DE_LA_LIGA.findall(modulo)


def _cuadre(obra) -> str:
    return reverse("compras:cuadre", args=[obra.pk])


def _pagos_del_pedido(pedido) -> str:
    return reverse("compras:pagos_del_pedido", args=[pedido.pk])


def _pagos_del_contrato(contrato) -> str:
    return reverse("subcontratos:pagos", args=[contrato.pk])


def _a_pagos_de(obra) -> str:
    return f'href="{PAGOS}?obra={obra.pk}"'


# Compras pierde Pagos y conserva el cuadre de los pedidos.


def test_compras_no_ve_pagos_ni_por_pagar_a_contratistas_en_general(client, c):
    menu = elemento(_casa(client, c.g.compras, c.arboleda), "#menu")

    assert f'href="{PAGOS}"' not in menu
    assert f'href="{POR_PAGAR_A_CONTRATISTAS}"' not in menu
    # Control: el menú sí lleva lo suyo, el cuadre de los pedidos de Arboleda.
    assert f'href="{_cuadre(c.arboleda)}"' in menu


def test_la_pagina_de_pagos_de_ca1_le_responde_403_a_compras(client, c):
    assert _abrir(client, c.g.compras, _pagos_del_pedido(c.ca1)).status_code == 403
    # Control: contabilidad sí la abre.
    assert _abrir(client, c.contabilidad, _pagos_del_pedido(c.ca1)).status_code == 200


def test_el_pedido_ca1_ya_no_le_muestra_a_compras_el_boton_pagos(client, c):
    pedido = reverse("compras:pedido", args=[c.ca1.pk])

    html = _pantalla(client, c.g.compras, pedido)

    assert f'href="{_pagos_del_pedido(c.ca1)}"' not in html
    assert "CA-1" in elemento(html, "#contenido")  # control: es el pedido
    # Control: a contabilidad sí se lo muestra.
    assert f'href="{_pagos_del_pedido(c.ca1)}"' in _pantalla(client, c.contabilidad, pedido)


def test_compras_abre_el_cuadre_de_arboleda_con_las_cifras_de_ca1(client, c):
    html = _pantalla(client, c.g.compras, _cuadre(c.arboleda))

    renglon = elemento(html, "[data-pedido=CA-1]")
    importe_y_pagado = texto(elemento(renglon, "[data-importe-y-pagado]"))
    assert importe_y_pagado == "importe $11,600.00 pagado $6,000.00"
    assert texto(elemento(renglon, "[data-cifra=recibido]")) == "$0.00"
    assert texto(elemento(renglon, "[data-cifra=facturado]")) == "$8,120.00"
    assert [texto(d) for d in elementos(renglon, "[data-diferencia]")] == DIFERENCIAS_DE_CA1
    assert "Cuadre de los pedidos" in texto(elemento(html, "[data-migas]"))


def test_el_cuadre_tiene_su_filtro_con_sin_factura(client, c):
    filtro = elemento(_pantalla(client, c.g.compras, _cuadre(c.arboleda)), "#filtro-del-cuadre")

    assert 'value="sin_factura"' in filtro
    assert "Sin factura" in texto(filtro)


def test_el_folio_de_ca1_lleva_a_compras_al_pedido_y_a_contabilidad_a_sus_pagos(client, c):
    folio = elemento(_pantalla(client, c.g.compras, _cuadre(c.arboleda)), "[data-pedido=CA-1]")

    assert f'href="{reverse("compras:pedido", args=[c.ca1.pk])}"' in folio
    assert f'href="{_pagos_del_pedido(c.ca1)}"' not in folio
    # Control: a contabilidad, que abre sus pagos, la lleva a ellos.
    de_contabilidad = elemento(
        _pantalla(client, c.contabilidad, _cuadre(c.arboleda)), "[data-pedido=CA-1]"
    )
    assert f'href="{_pagos_del_pedido(c.ca1)}"' in de_contabilidad


def test_el_cuadre_no_lleva_los_contratos_ni_el_por_pagar_de_la_obra(client, c):
    html = _pantalla(client, c.contabilidad, _cuadre(c.arboleda))

    assert "Contratos con contratistas" not in html
    assert "Por pagar en la obra" not in html
    assert f'href="{_pagos_del_contrato(c.c1)}"' not in html
    # Control: Arboleda sí tiene a C-1 autorizado, y el renglón de CA-1 sí está.
    assert c.c1.estado == "autorizado"
    assert "CA-1" in texto(elemento(html, "[data-pedido=CA-1]"))


def test_el_almacenista_no_ve_el_cuadre_y_le_responde_403(client, c):
    assert "Cuadre de los pedidos" not in _ligas(
        _modulo(_casa(client, c.almacenista, c.arboleda), "Compras")
    )
    assert _abrir(client, c.almacenista, _cuadre(c.arboleda)).status_code == 403
    # Control: compras sí lo ve y lo abre.
    assert "Cuadre de los pedidos" in _ligas(
        _modulo(_casa(client, c.g.compras, c.arboleda), "Compras")
    )
    assert _abrir(client, c.g.compras, _cuadre(c.arboleda)).status_code == 200


def test_la_fila_compras_pagos_ya_no_esta_para_nadie(client, c):
    for usuario in (
        c.g.compras,
        c.contabilidad,
        c.direccion,
        c.control,
        c.g.residente,
        c.almacenista,
        c.registra_sin_costos,
    ):
        assert "Pagos" not in _ligas(_modulo(_casa(client, usuario, c.arboleda), "Compras"))
    # Control: contabilidad ve «Cuadre de los pedidos» en Compras y «Pagos» en General.
    casa = _casa(client, c.contabilidad, c.arboleda)
    assert "Cuadre de los pedidos" in _ligas(_modulo(casa, "Compras"))
    assert "Pagos" in _ligas(_modulo(casa, "General"))


# Control de obra y residente pierden Pagos y conservan lo de cada contrato.


def test_control_de_obra_no_ve_pagos_y_si_por_pagar_a_contratistas(client, c):
    menu = elemento(_casa(client, c.control, c.arboleda), "#menu")

    assert f'href="{PAGOS}"' not in menu
    assert f'href="{POR_PAGAR_A_CONTRATISTAS}"' in menu


def test_residente_no_ve_pagos_y_si_por_pagar_a_contratistas(client, c):
    menu = elemento(_casa(client, c.g.residente, c.arboleda), "#menu")

    assert f'href="{PAGOS}"' not in menu
    assert f'href="{POR_PAGAR_A_CONTRATISTAS}"' in menu


@pytest.mark.parametrize("quien", ["control", "residente"])
def test_abre_los_pagos_de_c1_sin_liga_a_pagos(client, c, quien):
    usuario = c.control if quien == "control" else c.g.residente

    html = _pantalla(client, usuario, _pagos_del_contrato(c.c1))

    assert "Pagos del C-1" in texto(elemento(html, "#contenido"))
    assert f'href="{PAGOS}' not in elemento(html, "#contenido")
    # Control: contabilidad abre la misma página con la liga a Pagos, con Arboleda elegida.
    de_contabilidad = _pantalla(client, c.contabilidad, _pagos_del_contrato(c.c1))
    assert _a_pagos_de(c.arboleda) in elemento(de_contabilidad, "#contenido")


@pytest.fixture
def retenido():
    """Los casos de lo retenido (#43), con un residente de serie en Arboleda."""
    casos = casos_de_lo_retenido.Casos()
    casos.residente = _con_su_rol_de_serie(casos.admin, "residente", "residente", casos.arboleda)
    return casos


@pytest.mark.parametrize("quien", ["control", "residente"])
def test_lo_retenido_les_responde_403_y_desde_el_contrato_ven_lo_retenido_y_lo_devuelto_del_fondo(
    client, retenido, quien
):
    usuario = getattr(retenido, quien)

    assert _abrir(client, usuario, reverse("pagos:lo_retenido")).status_code == 403
    contrato = _pantalla(client, usuario, reverse("subcontratos:contrato", args=[retenido.c1.pk]))
    assert "5 %" in texto(elemento(contrato, f'[data-retencion-del-contrato="{FONDO}"]'))
    # Lo devuelto se ve en la carátula de la estimación que lo devolvió, a la que se llega desde
    # el contrato por sus estimaciones.
    estimaciones = reverse("subcontratos:estimaciones", args=[retenido.c1.pk])
    assert f'href="{estimaciones}"' in elemento(contrato, "[data-acciones-del-contrato]")
    (estimacion,) = retenido.c1.estimaciones.all()
    de_la_estimacion = reverse("subcontratos:estimacion", args=[estimacion.pk])
    lista = _pantalla(client, usuario, estimaciones)
    assert f'href="{de_la_estimacion}"' in elemento(lista, "#contenido")
    caratula = _pantalla(client, usuario, de_la_estimacion)
    assert texto(elemento(caratula, f'[data-retenido-de-la-retencion="{FONDO}"]')) == "$3,000.00"
    assert texto(elemento(caratula, f'[data-devuelto-de-la-retencion="{FONDO}"]')) == "$1,000.00"
    # Control: contabilidad sí abre lo retenido.
    assert _abrir(client, retenido.contabilidad, reverse("pagos:lo_retenido")).status_code == 200


# La navegación inferior de la obra ya no lleva el atajo de «Registrar pagos».


def _atajos(html: str) -> list[str]:
    return re.findall(r'href="([^"]+)"', elemento(html, "[data-navegacion-inferior]"))


def test_ningun_atajo_de_contabilidad_lleva_a_pagos_ni_al_cuadre(client, c):
    atajos = _atajos(_casa(client, c.contabilidad, c.arboleda))

    assert atajos  # control: sí tiene atajos
    assert not [a for a in atajos if a.startswith(PAGOS) or a == _cuadre(c.arboleda)]
    # Control: compras conserva sus atajos de cotizaciones y pedidos.
    de_compras = _atajos(_casa(client, c.g.compras, c.arboleda))
    assert reverse("compras:cotizaciones", args=[c.arboleda.pk]) in de_compras
    assert reverse("compras:pedidos", args=[c.arboleda.pk]) in de_compras


# Las ligas de regreso a Pagos salen solo a quien abre Pagos en esa obra.


@pytest.mark.parametrize("quien", ["contabilidad", "direccion"])
def test_la_pagina_de_pagos_de_ca1_lleva_la_miga_a_pagos(client, c, quien):
    html = _pantalla(client, getattr(c, quien), _pagos_del_pedido(c.ca1))

    assert _a_pagos_de(c.arboleda) in elemento(html, "[data-migas]")


def test_quien_registra_sin_ver_costos_abre_los_pagos_de_ca1_sin_la_miga_a_pagos(client, c):
    html = _pantalla(client, c.registra_sin_costos, _pagos_del_pedido(c.ca1))

    # Ninguna liga a lo por pagar, con filtros o sin ellos. El enlace a «Registrar pago», que
    # también cuelga de Pagos, sí sale: ella registra pagos (spec #172, ticket #178).
    assert not re.search(rf'href="{re.escape(PAGOS)}(\?[^"]*)?"', html)
    assert "CA-1" in texto(elemento(html, "[data-migas]"))  # control: sí lleva sus migas
    assert elementos(html, "[data-registrar-pago]")
