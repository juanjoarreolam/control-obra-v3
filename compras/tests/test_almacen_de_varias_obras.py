"""Recibir y devolver a proveedor en un almacén que surte a varias obras (#213): lo de cada pedido
entra a la existencia común y mueve el costo común; se devuelve lo que sigue en la bodega, lo haya
sacado quien sea, y vuelve a quedar por pedir en la requisición de su obra.

Cumbres Etapa 1 y Cumbres Etapa 2 comparten almacén; Los Fresnos tiene el suyo. En el sintético el
cemento gris (MAT-CEM) va en bulto."""

import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from almacen import almacenes, libro, salidas, unidades
from almacen.models import ObraDelAlmacen
from compras import cotizaciones, empresas, pedidos, proveedores, recepciones, requisiciones
from compras.cotizaciones import Precio
from compras.tests.utiles import Arboleda, arboleda, campos_por_insumo, envio_de_devolver
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from tests import hilos
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff remision 213"
CEMENTO = "MAT-CEM"


@dataclass
class _Etapa:
    """Una obra con su almacenista y lo que hace falta para pedir y recibir cemento en ella."""

    g: Arboleda
    almacenista: object
    empresa: object
    archivos_en_memoria: object

    @property
    def cemento(self) -> Insumo:
        return self.g.insumo(CEMENTO)

    def pedir(self, bultos: str, precio: str):
        """Requisita `bultos` de cemento y se los pide a Cemex a `precio` sin IVA."""
        g = self.g
        cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
        requisicion = requisiciones.crear(g.residente, g.obra)
        requisiciones.agregar(
            requisicion, [g.muros(1)], self.cemento, D(bultos), motivo="Para el colado"
        )
        requisiciones.enviar(g.residente, requisicion)
        cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(self.cemento, D(precio))])
        propuesta = pedidos.propuesta(g.obra, cemex)
        return pedidos.crear(g.compras, g.obra, cemex, self.empresa, propuesta)

    def subir_la_foto(self, pedido) -> str:
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        self.archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        return subida.ficha

    def recibir(self, pedido):
        """Llega entero al almacén."""
        renglones = {r: r.cantidad for r in pedido.renglones.all()}
        return recepciones.recibir(
            self.almacenista, pedido, renglones, ficha_de_la_foto=self.subir_la_foto(pedido)
        )


@pytest.fixture
def etapa(archivos_en_memoria):
    """`etapa(nombre)`: una obra con su almacén."""
    empresa = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )

    def dar(nombre: str) -> _Etapa:
        g = arboleda(obra=nombre, sufijo=f"-{nombre[-1]}")
        almacenista = crear_usuario(f"almacenista-{nombre[-1]}")
        asignar(almacenista, "almacenista", g.obra)
        return _Etapa(g, almacenista, empresa, archivos_en_memoria)

    return dar


@pytest.fixture
def etapas(etapa) -> tuple[_Etapa, _Etapa]:
    """Etapa 1 y Etapa 2, surtidas por el almacén «Cumbres»: su liga se mueve a mano."""
    una, otra = etapa("Cumbres Etapa 1"), etapa("Cumbres Etapa 2")
    almacen = almacenes.de(una.g.obra)
    almacen.nombre = "Cumbres"
    almacen.save()
    ObraDelAlmacen.objects.filter(obra=otra.g.obra).update(almacen=almacen)
    return una, otra


def _renglon_en_existencias(client, quien, de: _Etapa) -> str:
    client.force_login(quien)
    pagina = client.get(reverse("almacen:existencias", args=[de.g.obra.pk])).text
    return texto(elemento(pagina, f"[data-existencia={de.cemento.pk}]"))


def _por_pedir(pedido) -> D:
    return pedido.renglones.get().renglon_de_requisicion.por_pedir


# ───── Recibir ─────


def test_lo_que_recibe_cada_obra_entra_a_la_existencia_y_al_costo_comunes(client, etapas, etapa):
    una, otra = etapas
    fresnos = etapa("Los Fresnos")
    fresnos.recibir(fresnos.pedir("15", "190"))

    for de, bultos, precio in ((una, "100", "200"), (otra, "20", "230")):
        pedido = de.pedir(bultos, precio)
        client.force_login(de.almacenista)
        url = reverse("compras:recibir", args=[pedido.pk])
        campo = campos_por_insumo(client.get(url).text)["Cemento gris"]
        envio = envio_al_abrir(client, url) | {campo: bultos, "foto": de.subir_la_foto(pedido)}
        assert client.post(url, envio).status_code == 302

    for de in (una, otra):
        renglon = _renglon_en_existencias(client, de.g.compras, de)
        assert "120 bulto" in renglon
        assert "$205.00 / bulto" in renglon
        assert "$24,600.00" in renglon
    renglon = _renglon_en_existencias(client, fresnos.g.compras, fresnos)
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
def test_recibir_en_las_dos_obras_a_la_vez_no_pierde_nada(etapas, monkeypatch, previos, quedan):
    una, otra = etapas
    if previos:
        una.recibir(una.pedir(previos, "205"))
    de_1, de_2 = una.pedir("100", "200"), otra.pedir("20", "230")
    detenida = hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")

    primera, segunda = hilos.la_segunda_espera(
        detenida, lambda: una.recibir(de_1), lambda: otra.recibir(de_2)
    )

    primera.resultado()
    segunda.resultado()
    for de in (una, otra):
        assert libro.existencia(de.cemento) == D(quedan)
        assert libro.costo_promedio(de.cemento) == D("205")


# ───── Devolver a proveedor ─────


@pytest.fixture
def quedan_10(etapas):
    """Etapa 1 recibió sus 100 bultos y Etapa 2 sacó 90; Etapa 2 tiene, además, 7 por recibir. La
    recepción de Etapa 1 y los dos pedidos."""
    una, otra = etapas
    de_1 = una.pedir("100", "200")
    recepcion = una.recibir(de_1)
    salidas.registrar(
        otra.almacenista, otra.cemento, otra.g.muros(1), D("90"), recibe=crear_usuario("cabo")
    )
    return recepcion, de_1, otra.pedir("7", "230")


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
    assert (libro.existencia(otra.cemento), _por_pedir(de_1)) == (D("10"), D("0"))

    assert _devolver(client, recepcion, "10").status_code == 302
    assert recepcion.devoluciones.count() == 1
    assert libro.existencia(una.cemento) == libro.existencia(otra.cemento) == D("0")


def test_lo_devuelto_vuelve_a_por_pedir_en_etapa_1_y_etapa_2_no_cambia(client, etapas, quedan_10):
    una, otra = etapas
    recepcion, de_1, de_2 = quedan_10
    sin_recibir = recepciones.sin_recibir(otra.g.obra)
    assert sin_recibir  # sus 7 bultos
    client.force_login(una.almacenista)

    assert _devolver(client, recepcion, "10").status_code == 302

    assert _por_pedir(de_1) == D("10")
    de_2.refresh_from_db()
    assert _por_pedir(de_2) == D("0")
    assert de_2.renglones.get().cantidad == D("7")
    assert recepciones.sin_recibir(otra.g.obra) == sin_recibir
    # El movimiento es de Etapa 1 y sale del almacén de las dos.
    (salio,) = libro.del_origen(recepcion.devoluciones.get().renglones.get())
    assert (salio.obra, salio.existencia.almacen.nombre) == (una.g.obra, "Cumbres")


# ───── La página de unidades de un insumo de la otra obra ─────


@pytest.fixture
def tabique(etapas) -> Insumo:
    """Solo está en Etapa 1: Etapa 2 lo ve con ese insumo."""
    una, _ = etapas
    return Insumo.objects.create(
        obra=una.g.obra,
        clave="MAT-TAB",
        descripcion="Tabique rojo recocido",
        unidad="pza",
        tipo=1,
        naturaleza="Material",
        costo=D("4"),
    )


def test_la_pagina_de_unidades_se_abre_y_da_de_alta_desde_otra_obra_del_almacen(
    client, etapas, etapa, tabique
):
    _, otra = etapas
    fresnos = etapa("Los Fresnos")
    url = reverse("compras:unidades", args=[tabique.pk])
    alta = {"nombre": "millar", "factor": "1000"}

    client.force_login(fresnos.almacenista)  # control: Los Fresnos no es de ese almacén
    assert client.get(url).status_code == 403
    assert client.post(url, alta).status_code == 403
    client.force_login(otra.almacenista)
    assert client.get(url).status_code == 200
    assert client.post(url, alta).status_code == 302

    (millar,) = unidades.de(tabique)
    assert (millar.factor, millar.obra) == (D("1000"), otra.g.obra)


def test_quien_solo_ve_en_la_otra_obra_abre_la_pagina_y_no_da_de_alta(client, etapas, tabique):
    _, otra = etapas
    unidades.definir(otra.almacenista, tabique, "millar", D("1000"), desde=otra.g.obra)
    consulta = crear_usuario("consulta")
    admin = crear_administrador("otro-admin")
    con_rol(admin, consulta, otra.g.obra, Accion.VER_ALMACEN)
    client.force_login(consulta)
    url = reverse("compras:unidades", args=[tabique.pk])

    pagina = client.get(url)

    assert pagina.status_code == 200
    (fila,) = elementos(pagina.text, "[data-unidad]")
    assert re.search(r"1 millar = 1,?000 pza", texto(fila))
    assert client.post(url, {"nombre": "caja", "factor": "12"}).status_code == 403
