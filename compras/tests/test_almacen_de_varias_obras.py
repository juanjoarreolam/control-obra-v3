"""Recibir y devolver a proveedor en un almacén que surte a varias obras (#213): lo de cada pedido
entra a la existencia común y mueve el costo común; se devuelve lo que sigue en la bodega, lo haya
sacado quien sea, y vuelve a quedar por pedir en la requisición de su obra.

Cumbres Etapa 1 y Cumbres Etapa 2 comparten almacén; Los Fresnos tiene el suyo. En el sintético el
cemento gris (MAT-CEM) va en bulto."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, salidas, unidades
from compras import recepciones
from compras.models import Pedido
from compras.tests.cumbres import CEMENTO, Etapa, cumbres, etapa
from compras.tests.utiles import campos_por_insumo, envio_de_devolver
from cuentas.acciones import Accion
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from tests import hilos
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir
from tests.fotos import foto_subida

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 213"


def _pide(de: Etapa, bultos: str, precio: str) -> Pedido:
    """`bultos` de cemento a `precio` sin IVA."""
    return de.pide({CEMENTO: precio}, (de.muros(1), CEMENTO, bultos))


@pytest.fixture
def etapas() -> list[Etapa]:
    return cumbres()


@pytest.fixture
def fresnos() -> Etapa:
    return etapa("Los Fresnos")


def _renglon_en_existencias(client, quien, de: Etapa) -> str:
    client.force_login(quien)
    pagina = client.get(reverse("almacen:existencias", args=[de.obra.pk])).text
    return texto(elemento(pagina, f"[data-existencia={de.insumo(CEMENTO).pk}]"))


def _por_pedir(pedido) -> D:
    return pedido.renglones.get().renglon_de_requisicion.por_pedir


# ───── Recibir ─────


def test_lo_que_recibe_cada_obra_entra_a_la_existencia_y_al_costo_comunes(
    client, etapas, fresnos, archivos_en_memoria
):
    una, otra = etapas
    fresnos.recibe("15", "190", CEMENTO, bucket=archivos_en_memoria)

    for de, bultos, precio in ((una, "100", "200"), (otra, "20", "230")):
        pedido = _pide(de, bultos, precio)
        client.force_login(de.almacenista)
        url = reverse("compras:recibir", args=[pedido.pk])
        campo = campos_por_insumo(client.get(url).text)["Cemento gris"]
        foto = foto_subida(archivos_en_memoria, recepciones.prefijo_de_fotos(pedido), FOTO)
        envio = envio_al_abrir(client, url) | {campo: bultos, "foto": foto}
        assert client.post(url, envio).status_code == 302

    for de in (una, otra):
        renglon = _renglon_en_existencias(client, de.compras, de)
        assert "120 bulto" in renglon
        assert "$205.00 / bulto" in renglon
        assert "$24,600.00" in renglon
    renglon = _renglon_en_existencias(client, fresnos.compras, fresnos)
    assert "15 bulto" in renglon and "$190.00 / bulto" in renglon


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize(
    ("previos", "quedan"),
    [
        # La segunda espera a que la primera cree la existencia común.
        pytest.param(None, "120", id="primera-entrada"),
        # La existencia ya está: la segunda espera su fila, que tiene la primera.
        pytest.param("10", "130", id="con-existencia"),
    ],
)
def test_recibir_en_las_dos_obras_a_la_vez_no_pierde_nada(
    etapas, archivos_en_memoria, monkeypatch, previos, quedan
):
    una, otra = etapas
    if previos:
        una.recibe(previos, "205", CEMENTO, bucket=archivos_en_memoria)
    de_1, de_2 = _pide(una, "100", "200"), _pide(otra, "20", "230")
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primera, segunda = hilos.la_segunda_espera(
        detenida,
        lambda: una.le_llega(de_1, bucket=archivos_en_memoria),
        lambda: otra.le_llega(de_2, bucket=archivos_en_memoria),
    )

    primera.resultado()
    segunda.resultado()
    for de in (una, otra):
        assert libro.existencia(de.insumo(CEMENTO)) == D(quedan)
        assert libro.costo_promedio(de.insumo(CEMENTO)) == D("205")


# ───── Devolver a proveedor ─────


@pytest.fixture
def quedan_10(etapas, archivos_en_memoria):
    """Etapa 1 recibió sus 100 bultos y Etapa 2 sacó 90; Etapa 2 tiene, además, 7 por recibir. La
    recepción de Etapa 1 y los dos pedidos."""
    una, otra = etapas
    de_1 = _pide(una, "100", "200")
    recepcion = una.le_llega(de_1, bucket=archivos_en_memoria)
    salidas.registrar(
        otra.almacenista, otra.insumo(CEMENTO), otra.muros(1), D("90"), recibe=crear_usuario("cabo")
    )
    return recepcion, de_1, _pide(otra, "7", "230")


def _devolver(client, recepcion, bultos: str):
    envio = envio_de_devolver(client, recepcion, {"Cemento gris": bultos}, motivo="Rotos")
    return client.post(reverse("compras:devolver", args=[recepcion.pk]), envio)


def test_devolver_11_con_10_en_la_bodega_se_rechaza_y_devolver_10_no(client, etapas, quedan_10):
    una, otra = etapas
    recepcion, de_1, _ = quedan_10
    client.force_login(una.almacenista)

    rechazada = _devolver(client, recepcion, "11")

    assert rechazada.status_code == 200
    assert "hay 10 bulto" in texto(elemento(rechazada.text, "[data-errores-de-la-devolucion]"))
    assert not recepcion.devoluciones.exists()
    assert (libro.existencia(otra.insumo(CEMENTO)), _por_pedir(de_1)) == (D("10"), D("0"))

    assert _devolver(client, recepcion, "10").status_code == 302
    assert recepcion.devoluciones.count() == 1
    assert libro.existencia(una.insumo(CEMENTO)) == libro.existencia(otra.insumo(CEMENTO)) == D("0")


def test_lo_devuelto_vuelve_a_por_pedir_en_etapa_1_y_etapa_2_no_cambia(client, etapas, quedan_10):
    una, otra = etapas
    recepcion, de_1, de_2 = quedan_10
    sin_recibir = recepciones.sin_recibir(otra.obra)
    assert sin_recibir  # sus 7 bultos
    client.force_login(una.almacenista)

    assert _devolver(client, recepcion, "10").status_code == 302

    assert _por_pedir(de_1) == D("10")
    de_2.refresh_from_db()
    assert _por_pedir(de_2) == D("0")
    assert de_2.renglones.get().cantidad == D("7")
    assert recepciones.sin_recibir(otra.obra) == sin_recibir
    # El movimiento es de Etapa 1 y sale del almacén de las dos.
    (salio,) = libro.del_origen(recepcion.devoluciones.get().renglones.get())
    assert (salio.obra, salio.existencia.almacen.nombre) == (una.obra, "Cumbres")


# ───── La página de unidades de un insumo de la otra obra ─────


@pytest.fixture
def tabique(etapas) -> Insumo:
    """Solo está en Etapa 1: Etapa 2 lo ve con ese insumo."""
    una, _ = etapas
    return Insumo.objects.create(
        obra=una.obra,
        clave="MAT-TAB",
        descripcion="Tabique rojo recocido",
        unidad="pza",
        tipo=1,
        naturaleza="Material",
        costo=D("4"),
    )


def test_la_pagina_de_unidades_se_abre_y_da_de_alta_desde_otra_obra_del_almacen(
    client, etapas, fresnos, tabique
):
    _, otra = etapas
    url = reverse("compras:unidades", args=[tabique.pk])
    alta = {"nombre": "millar", "factor": "1000"}

    client.force_login(fresnos.almacenista)  # control: Los Fresnos no es de ese almacén
    assert client.get(url).status_code == 403
    assert client.post(url, alta).status_code == 403
    client.force_login(otra.almacenista)
    assert client.get(url).status_code == 200
    assert client.post(url, alta).status_code == 302

    (millar,) = unidades.de(tabique)
    assert (millar.factor, millar.obra) == (D("1000"), otra.obra)


def test_quien_solo_ve_en_la_otra_obra_abre_la_pagina_y_no_da_de_alta(client, etapas, tabique):
    _, otra = etapas
    unidades.definir(otra.almacenista, tabique, "millar", D("1000"), desde=otra.obra)
    consulta = crear_usuario("consulta")
    admin = crear_administrador("otro-admin")
    con_rol(admin, consulta, otra.obra, Accion.VER_ALMACEN)
    client.force_login(consulta)
    url = reverse("compras:unidades", args=[tabique.pk])

    pagina = client.get(url)

    assert pagina.status_code == 200
    (fila,) = elementos(pagina.text, "[data-unidad]")
    assert re.search(r"1 millar = 1,?000 pza", texto(fila))
    assert client.post(url, {"nombre": "caja", "factor": "12"}).status_code == 403
