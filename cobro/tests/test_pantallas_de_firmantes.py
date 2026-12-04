"""Pantallas de los firmantes del contrato (#201): solo el administrador los da de alta o los
cambia y solo él ve la imagen de firma; cada cambio queda en el historial (ADR 0007). Su pantalla
no muestra montos del contrato: el administrador no tiene la obra por serlo (ADR 0004)."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from cobro import firmantes
from cobro.models import Firmante, Papel
from cobro.tests.utiles import contrato
from cuentas.models import Cambio
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

FIRMA = b"\x89PNG firma inventada"
MONTO = D("9876543.21")


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def del_valle(obra, control):
    return contrato(obra, quien=control, monto_original=MONTO)


@pytest.fixture
def admin():
    return crear_administrador()


def _subir_firma(client, doble, del_valle) -> str:
    datos = client.post(
        reverse("cobro:subida_de_firma", args=[del_valle.pk]),
        {"tipo": "image/png", "tamano": len(FIRMA)},
    ).json()
    doble.subir(datos["url"], FIRMA, datos["cabeceras"])
    return datos["ficha"]


def _dar_de_alta(client, doble, del_valle, papel="realizo") -> None:
    respuesta = client.post(
        reverse("cobro:firmantes", args=[del_valle.pk]),
        {
            "papel": papel,
            "nombre": "Ing. Rosa Treviño",
            "cargo": "Superintendente",
            "firma": _subir_firma(client, doble, del_valle),
        },
    )
    assert respuesta.status_code == 302


def test_el_administrador_da_de_alta_un_firmante_ve_su_firma_y_queda_en_el_historial(
    client, admin, del_valle, archivos_en_memoria
):
    client.force_login(admin)

    _dar_de_alta(client, archivos_en_memoria, del_valle)
    html = client.get(reverse("cobro:firmantes", args=[del_valle.pk])).text

    firmante = Firmante.objects.get()
    assert firmante.papel == Papel.REALIZO and firmante.nombre == "Ing. Rosa Treviño"
    assert f"{firmante.firma}?firma=descarga" in html
    cambio = Cambio.objects.get(descripcion__contains="firmante")
    assert cambio.quien == admin and "Realizó" in cambio.descripcion


def test_la_pantalla_de_firmantes_no_muestra_montos_del_contrato(client, admin, del_valle):
    client.force_login(admin)

    html = client.get(reverse("cobro:firmantes", args=[del_valle.pk])).text
    lista = client.get(reverse("cobro:todos_los_firmantes")).text

    assert del_valle.numero in html and del_valle.numero in lista
    assert not muestra_monto(html, MONTO)
    assert not muestra_monto(lista, MONTO)


def test_quien_prepara_estimaciones_no_sube_ni_ve_la_imagen_de_firma(
    client, admin, control, del_valle, archivos_en_memoria
):
    client.force_login(admin)
    _dar_de_alta(client, archivos_en_memoria, del_valle)
    firmante = Firmante.objects.get()
    client.force_login(control)

    subida = client.post(
        reverse("cobro:subida_de_firma", args=[del_valle.pk]),
        {"tipo": "image/png", "tamano": len(FIRMA)},
    )
    pantalla = client.get(reverse("cobro:firmantes", args=[del_valle.pk]))
    cambio = client.post(
        reverse("cobro:firmantes", args=[del_valle.pk]),
        {"papel": "realizo", "nombre": "Otra persona", "cargo": "Otro"},
    )
    lista = client.get(reverse("cobro:todos_los_firmantes"))
    vista = client.get(reverse("cobro:contrato", args=[del_valle.pk])).text

    assert subida.status_code == pantalla.status_code == cambio.status_code == 403
    assert lista.status_code == 403
    # En la vista del contrato ve quién firma, pero ni la clave ni la URL de la imagen.
    assert "Ing. Rosa Treviño" in vista
    assert firmante.firma not in vista
    assert "firma=descarga" not in vista
    assert Firmante.objects.get().nombre == "Ing. Rosa Treviño"


def test_el_administrador_cambia_el_cargo_sin_volver_a_subir_la_firma(
    client, admin, del_valle, archivos_en_memoria
):
    client.force_login(admin)
    _dar_de_alta(client, archivos_en_memoria, del_valle, papel="autorizo")
    antes = Firmante.objects.get().firma

    client.post(
        reverse("cobro:firmantes", args=[del_valle.pk]),
        {"papel": "autorizo", "nombre": "Ing. Rosa Treviño", "cargo": "Gerente", "firma": ""},
    )

    firmante = Firmante.objects.get()
    assert firmante.cargo == "Gerente" and firmante.firma == antes
    assert Cambio.objects.filter(descripcion__contains="firmante").count() == 2


def test_el_administrador_llega_a_los_firmantes_desde_administracion(client, admin, del_valle):
    client.force_login(admin)

    html = client.get(reverse("inicio")).text

    assert reverse("cobro:todos_los_firmantes") in html


def test_un_firmante_nuevo_sin_firma_muestra_el_rechazo(client, admin, del_valle):
    client.force_login(admin)

    respuesta = client.post(
        reverse("cobro:firmantes", args=[del_valle.pk]),
        {"papel": "realizo", "nombre": "Rosa", "cargo": "Super", "firma": ""},
    )

    assert respuesta.status_code == 200
    assert "Sube la imagen de firma." in respuesta.text
    assert not Firmante.objects.exists()
    assert firmantes.de(del_valle)[0][1] is None
