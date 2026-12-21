"""Lo que el navegador manda en el almacén y no es una cifra o trae un carácter nulo
(`cuentas.enviados`): la búsqueda y el motivo se leen sin él, y una cifra que no cabe en la
columna de las cantidades se contesta como la que no es una cifra, nunca con un error 500."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import ajustes, conteos, libro, unidades
from almacen.models import EstadoDeAjuste, EstadoDeConteo
from almacen.tests.test_ajustes import _con_existencia
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto.models import Insumo, TipoRecurso
from tests.elementos import elemento
from tests.enviados import NO_SON_CIFRAS

pytestmark = pytest.mark.django_db

# Catorce cifras enteras y diez decimales: lo más que guarda la columna de una cantidad.
LO_MAS = "99999999999999.9999999999"
LA_SIGUIENTE = "100000000000000"


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def almacenista(arboleda):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", arboleda)
    return usuario


@pytest.fixture
def direccion(arboleda):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", arboleda)
    return usuario


@pytest.fixture
def cemento(arboleda, almacenista):
    """Con 10 ton en el almacén."""
    return _con_existencia(arboleda, almacenista, "10")


@pytest.fixture
def tubo(arboleda):
    """Sin existencia: solo sale al buscarlo."""
    return Insumo.objects.create(
        obra=arboleda,
        clave="MAT-TUB",
        descripcion="Tubo PVC",
        unidad="pza",
        tipo=TipoRecurso.MATERIAL,
        costo=10,
    )


def _ofrecidos(html: str) -> list[int]:
    return [int(pk) for pk in re.findall(r'data-insumo="(\d+)"', elemento(html, "[data-insumos]"))]


def test_la_busqueda_del_ajuste_y_la_del_conteo_se_leen_sin_el_caracter_nulo(
    client, arboleda, almacenista, cemento, tubo
):
    conteo = conteos.crear(almacenista, arboleda, todos=False)
    client.force_login(almacenista)

    for url in (
        reverse("almacen:nuevo_ajuste", args=[arboleda.pk]),
        reverse("almacen:agregar_al_conteo", args=[conteo.pk]),
    ):
        respuesta = client.get(url, {"q": "tu\0b"})

        assert respuesta.status_code == 200, url
        assert _ofrecidos(respuesta.text) == [tubo.pk], url
        assert 'value="tub"' in elemento(respuesta.text, "#contenido"), url
        # Solo el carácter nulo: es como no buscar, y ofrece lo que tiene existencia.
        assert _ofrecidos(client.get(url, {"q": "\0"}).text) == [cemento.pk], url


def test_la_busqueda_de_la_salida_se_lee_sin_el_caracter_nulo(
    client, arboleda, almacenista, cemento, tubo
):
    url = reverse("almacen:nueva_salida", args=[arboleda.pk])
    client.force_login(almacenista)

    respuesta = client.get(url, {"q": cemento.clave[:3] + "\0" + cemento.clave[3:]})

    assert respuesta.status_code == 200
    assert [o.insumo for o in respuesta.context["opciones"]] == [cemento]
    # Control: otra búsqueda no lo trae.
    assert client.get(url, {"q": "tub"}).context["opciones"] == []


def test_el_motivo_del_rechazo_se_guarda_sin_el_caracter_nulo(
    client, arboleda, almacenista, direccion, cemento
):
    ajuste = ajustes.solicitar(almacenista, cemento, D("2"), en_mas=False, motivo="merma")
    client.force_login(direccion)
    client.post(reverse("almacen:rechazar_ajuste", args=[ajuste.pk]), {"motivo": "Re\0cuenta"})
    conteo = conteos.crear(almacenista, arboleda, todos=True)
    conteos.contar(conteo.creado_por, conteo.renglones.get(), D("9"))
    conteos.terminar(almacenista, conteo)
    client.post(reverse("almacen:rechazar_conteo", args=[conteo.pk]), {"motivo": "Re\0cuenten"})

    ajuste.refresh_from_db()
    conteo.refresh_from_db()
    assert (ajuste.estado, ajuste.motivo_de_rechazo) == (EstadoDeAjuste.RECHAZADO, "Recuenta")
    assert (conteo.estado, conteo.motivo_de_rechazo) == (EstadoDeConteo.RECHAZADO, "Recuenten")


# La conversión de lo escrito al cambiar de unidad.


def _convierte(client, insumo, **datos):
    url = reverse("almacen:convertir_unidad", args=[insumo.pk])
    return client.get(url, {"de": "", "a": "", "decimales": "4", **datos})


@pytest.mark.parametrize("mala", [*NO_SON_CIFRAS, LA_SIGUIENTE, f"-{LA_SIGUIENTE}"])
def test_una_cifra_que_no_cabe_se_contesta_como_la_que_no_es_una_cifra(
    client, almacenista, cemento, mala
):
    client.force_login(almacenista)
    kilo = unidades.definir(almacenista, cemento, "kilo", D("0.02"))
    no_es = {"error": f"«{mala}» no es una cifra."}

    for datos in (
        {"cantidad": mala},
        {"precio": mala, "decimales_del_precio": "4"},
        {"cantidad": "5", "tope_de": mala, "tope_a": "3"},
        {"cantidad": "5", "tope_de": "3", "tope_a": mala},
        {"cifra.cifra": mala},
        {"parte": mala},
        {"acepta": mala},
    ):
        respuesta = _convierte(client, cemento, a=kilo.pk, **datos)

        assert (respuesta.status_code, respuesta.json()) == (400, no_es), datos
    varias = client.post(
        reverse("almacen:convertir_cantidades", args=[cemento.pk]),
        {"decimales": "4", "entradas": [{"a": str(kilo.pk), "cantidad": mala}]},
        content_type="application/json",
    )
    assert (varias.status_code, varias.json()) == (400, no_es)


def test_la_cifra_mas_grande_que_cabe_si_se_convierte(client, almacenista, cemento):
    client.force_login(almacenista)

    respuesta = _convierte(client, cemento, cantidad=LO_MAS, decimales="10")

    assert respuesta.status_code == 200
    assert respuesta.json()["cantidad"] == LO_MAS


def test_lo_que_ya_convertido_no_cabe_se_dice_sin_convertir_nada(client, almacenista, cemento):
    """Lo escrito cabe; convertido a una unidad diez mil millones de veces más chica, ya no."""
    grano = unidades.definir(almacenista, cemento, "grano", D("0.0000000001"))
    client.force_login(almacenista)
    no_cabe = {"error": "Esa cantidad, en la otra unidad, es demasiado grande."}

    una = _convierte(client, cemento, a=grano.pk, cantidad=LO_MAS, decimales="10")
    varias = client.post(
        reverse("almacen:convertir_cantidades", args=[cemento.pk]),
        {"decimales": "10", "entradas": [{"a": str(grano.pk), "cantidad": LO_MAS}]},
        content_type="application/json",
    )

    assert (una.status_code, una.json()) == (400, no_cabe)
    assert (varias.status_code, varias.json()) == (400, no_cabe)
    # Control: una tonelada sí se convierte a esa unidad.
    cabe = _convierte(client, cemento, a=grano.pk, cantidad="1", decimales="10")
    assert cabe.json()["cantidad"] == "10000000000"
    assert libro.existencia(cemento) == D("10")
