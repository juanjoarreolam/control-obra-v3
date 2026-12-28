"""El historial de cambios enseña las cifras de un monto que cambió (el umbral de la obra) solo a
quien ve costos en la obra del renglón; quien no los ve lee la frase como siempre, sin cifras ni
señal de que las hay. Se pregunta renglón por renglón. El historial lo abre solo el
administrador: las cifras las ve el que además tiene en esa obra un rol que ve costos."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from cuentas import historial, roles
from cuentas.models import Cambio
from obras import parametros
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

CORTE = datetime.date(2026, 10, 1)
UMBRAL_DE_TORRE_NORTE = "umbral de autorización: $50,000.00 → $80,000.00"


@pytest.fixture
def torre_norte():
    return crear_obra("Torre Norte", fecha_de_corte=CORTE, umbral_de_autorizacion=D("50000"))


@pytest.fixture
def lomas():
    return crear_obra("Lomas", fecha_de_corte=CORTE, umbral_de_autorizacion=D("50000"))


@pytest.fixture
def ivan():
    """Administrador sin rol: no ve costos en ninguna obra."""
    return crear_administrador("ivan")


@pytest.fixture
def ines(ivan, torre_norte):
    """Administradora con Compras en Torre Norte: ve costos ahí y en ninguna otra."""
    ines = crear_administrador("ines")
    asignar(ines, "compras", torre_norte)
    return ines


def _cambiar(quien, obra, *, umbral="80000", fecha_de_corte=CORTE) -> Cambio:
    parametros.cambiar(
        quien,
        obra,
        nombre=obra.nombre,
        fecha_de_corte=fecha_de_corte,
        umbral_de_autorizacion=D(umbral),
    )
    return Cambio.objects.latest("pk")


def _historial(client, quien) -> str:
    client.force_login(quien)
    respuesta = client.get(reverse("cuentas:historial"))
    assert respuesta.status_code == 200
    return respuesta.text


def _renglon(pagina: str, cambio: Cambio) -> str:
    return elemento(pagina, f'[data-cambio="{cambio.pk}"]')


def test_quien_ve_costos_en_la_obra_ve_las_cifras_del_umbral_y_quien_no_solo_la_frase(
    client, ivan, ines, torre_norte
):
    cambio = _cambiar(ivan, torre_norte)

    de_ines = _renglon(_historial(client, ines), cambio)
    assert texto(elemento(de_ines, "[data-cifras-del-cambio]")) == UMBRAL_DE_TORRE_NORTE

    pagina_de_ivan = _historial(client, ivan)
    assert "Cambió la obra «Torre Norte»: umbral de autorización." in _renglon(
        pagina_de_ivan, cambio
    )
    assert "data-cifras-del-cambio" not in pagina_de_ivan
    assert "50,000" not in pagina_de_ivan and "80,000" not in pagina_de_ivan


def test_se_pregunta_renglon_por_renglon_por_la_obra_de_cada_uno(
    client, ivan, ines, torre_norte, lomas
):
    de_lomas = _cambiar(ivan, lomas)
    de_torre_norte = _cambiar(ivan, torre_norte)

    pagina = _historial(client, ines)

    renglon_de_lomas = _renglon(pagina, de_lomas)
    assert "Cambió la obra «Lomas»: umbral de autorización." in renglon_de_lomas
    assert "data-cifras-del-cambio" not in renglon_de_lomas
    assert "50,000" not in renglon_de_lomas
    cifras = elemento(_renglon(pagina, de_torre_norte), "[data-cifras-del-cambio]")
    assert texto(cifras) == UMBRAL_DE_TORRE_NORTE


def test_la_fecha_de_corte_va_en_la_frase_para_los_dos_y_las_cifras_solo_para_quien_ve_costos(
    client, ivan, ines, torre_norte
):
    cambio = _cambiar(ivan, torre_norte, fecha_de_corte=datetime.date(2026, 9, 15))
    fecha = "fecha de corte 01/10/2026 → 15/09/2026"

    de_ines = _renglon(_historial(client, ines), cambio)
    assert fecha in de_ines
    assert texto(elemento(de_ines, "[data-cifras-del-cambio]")) == UMBRAL_DE_TORRE_NORTE

    pagina_de_ivan = _historial(client, ivan)
    assert fecha in _renglon(pagina_de_ivan, cambio)
    assert "data-cifras-del-cambio" not in pagina_de_ivan
    assert "50,000" not in pagina_de_ivan and "80,000" not in pagina_de_ivan


def test_el_renglon_de_un_rol_y_uno_sin_montos_se_ven_igual_que_siempre(
    client, ivan, ines, torre_norte
):
    roles.crear_rol(ivan, nombre="Auditor", permisos=["costos.ver"])
    de_un_rol = Cambio.objects.latest("pk")
    sin_montos = historial.registrar(
        ivan,
        "Cambió la obra «Torre Norte»: umbral de autorización.",
        detalle={
            "obra": torre_norte.pk,
            "antes": {"umbral_de_autorizacion": "50000"},
            "despues": {"umbral_de_autorizacion": "80000"},
        },
    )
    con_montos = _cambiar(ivan, torre_norte, umbral="90000")  # control: este sí trae cifras

    pagina_de_ines, pagina_de_ivan = _historial(client, ines), _historial(client, ivan)

    for cambio in (de_un_rol, sin_montos):
        renglon = _renglon(pagina_de_ines, cambio)
        assert renglon == _renglon(pagina_de_ivan, cambio)
        assert "data-cifras-del-cambio" not in renglon
    assert "Creó el rol Auditor" in _renglon(pagina_de_ines, de_un_rol)
    assert "umbral de autorización." in _renglon(pagina_de_ines, sin_montos)
    assert "50,000" not in _renglon(pagina_de_ines, sin_montos)
    assert texto(elemento(_renglon(pagina_de_ines, con_montos), "[data-cifras-del-cambio]")) == (
        "umbral de autorización: $50,000.00 → $90,000.00"
    )


def test_un_renglon_sin_el_pk_de_su_obra_no_tiene_cifras_ni_para_quien_ve_costos_en_todas(
    client, ivan, torre_norte
):
    """`obra` en el detalle es el pk de la obra del renglón. Con otra cosa ahí (un nombre, como en
    los de los roles, o un booleano, que Python contaría como la obra 1) no dice de qué obra es:
    sin cifras, aun para quien ve costos en todas las obras."""
    rosa = crear_administrador("rosa")
    asignar(rosa, "compras")
    umbral = {"umbral_de_autorizacion": {"nombre": "umbral de autorización", "en_pesos": True}}
    sin_pk = [
        historial.registrar(
            ivan,
            "Cambió la obra «Torre Norte»: umbral de autorización.",
            detalle={
                "obra": obra,
                "antes": {"umbral_de_autorizacion": "50000"},
                "despues": {"umbral_de_autorizacion": "80000"},
                "montos": umbral,
            },
        )
        for obra in (True, "Torre Norte")
    ]
    con_pk = _cambiar(ivan, torre_norte)  # control: este sí trae cifras

    pagina = _historial(client, rosa)

    for cambio in sin_pk:
        assert "data-cifras-del-cambio" not in _renglon(pagina, cambio)
    cifras = elemento(_renglon(pagina, con_pk), "[data-cifras-del-cambio]")
    assert texto(cifras) == UMBRAL_DE_TORRE_NORTE


def test_direccion_sin_ser_administradora_no_abre_el_historial(client, ines, torre_norte):
    marta = crear_usuario("marta")
    asignar(marta, "direccion", torre_norte)

    client.force_login(marta)
    assert client.get(reverse("cuentas:historial")).status_code == 403

    _historial(client, ines)  # control: la administradora sí lo abre
