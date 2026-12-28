"""Inventario inicial de punta a punta: lo recibido en la app entra a las existencias, el
almacenista cuenta en el celular y envía el inventario inicial, Dirección lo autoriza, y las
existencias quedan como se contaron. El faltante es consumo previo (sin partida); el sobrante
entra al precio de las compras previas, que da `compras`, o al costo de Opus.

En el sintético el cemento gris (MAT-CEM) va en bulto (500 kilos son 10 bultos) y la arena
(MAT-ARE) en m3.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from almacen import conteos, libro
from almacen.models import EstadoDeConteo
from almacen.tests.inventario_inicial import direccion_de
from compras import empresas, previas, proveedores, recepciones
from compras.tests.test_recepciones import FOTO
from compras.tests.utiles import arboleda, pedido_de_cemento_en_kilos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def almacenista(g):
    usuario = crear_usuario("almacenista")
    asignar(usuario, "almacenista", g.obra)
    return usuario


@pytest.fixture
def recibir(g, almacenista, archivos_en_memoria):
    """Recibe, con foto de la remisión, `bultos` de cemento pedidos en kilos a 4.10 por kilo."""
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )

    def recibir_cemento(bultos: str):
        pedido = pedido_de_cemento_en_kilos(g, cemex, robledo, bultos=bultos)
        subida = archivos.subida(recepciones.prefijo_de_fotos(pedido), "image/jpeg", len(FOTO))
        archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
        kilos = D(bultos) / D("0.02")
        recepciones.recibir(
            almacenista, pedido, {pedido.renglones.get(): kilos}, ficha_de_la_foto=subida.ficha
        )

    return recibir_cemento


def _texto(respuesta) -> str:
    return " ".join(respuesta.content.decode().split())


def _inventario_inicial(client, g, contado: dict, agregar=()) -> str:
    """Abre el inventario inicial desde la pantalla, agrega `agregar`, captura `contado`
    ({insumo: texto}) y lo envía a autorizar; Dirección lo autoriza. Devuelve el texto de la
    pantalla que quedó al enviarlo."""
    abierto = client.post(reverse("almacen:inventario_inicial", args=[g.obra.pk]))
    conteo = conteos.inventario_inicial(g.obra)
    for insumo in agregar:
        client.post(reverse("almacen:agregar_al_conteo", args=[conteo.pk]), {"insumo": insumo.pk})
    renglones = {r.insumo_id: r.pk for r in conteo.renglones.all()}
    datos = {f"c-{renglones[i.pk]}": cantidad for i, cantidad in contado.items()}
    enviado = _texto(client.post(abierto.url, {**datos, "accion": "terminar"}, follow=True))
    conteo.refresh_from_db()
    if conteo.estado == EstadoDeConteo.POR_AUTORIZAR:
        conteos.autorizar(direccion_de(g.obra), conteo)
    return enviado


def test_50_recibidos_y_30_contados_registran_20_de_consumo_previo_sin_partida(
    client, g, almacenista, recibir
):
    recibir("50")
    cemento = g.insumo("MAT-CEM")
    assert libro.existencia(cemento) == D("50")
    client.force_login(almacenista)

    cerrado = _inventario_inicial(client, g, {cemento: "30"})
    existencias = _texto(client.get(reverse("almacen:existencias", args=[g.obra.pk])))

    assert "Consumo previo 20 bulto" in cerrado
    (consumo,) = libro.del_origen(conteos.inventario_inicial(g.obra).ajustes.get())
    assert (consumo.sentido, consumo.cantidad, consumo.partida) == ("salida", D("20"), None)
    assert consumo.costo_unitario == D("205")  # 4.10 por kilo, al costo promedio
    assert libro.existencias(g.obra) == {cemento.pk: D("30")}
    assert "Inventario inicial del" in existencias and "30 bulto" in existencias


def test_un_insumo_contado_sin_compras_previas_entra_al_costo_de_opus(client, g, almacenista):
    arena = g.insumo("MAT-ARE")
    # Las compras previas de otro insumo no cuentan.
    previas.guardar(
        g.compras,
        g.obra,
        {"clave": "MAT-CEM", "cantidad": 10, "unidad": "bulto", "precio": 210.5,
         "fecha": datetime.date(2026, 8, 14)},
    )  # fmt: skip
    client.force_login(almacenista)

    _inventario_inicial(client, g, {arena: "5"}, agregar=[arena])

    (entrada,) = libro.del_origen(conteos.inventario_inicial(g.obra).ajustes.get(insumo=arena))
    assert (entrada.sentido, entrada.cantidad, entrada.partida) == ("entrada", D("5"), None)
    assert entrada.costo_unitario == arena.costo
    assert libro.existencias(g.obra) == {arena.pk: D("5")}


def test_el_sobrante_entra_al_precio_de_las_compras_previas(client, g, almacenista):
    arena = g.insumo("MAT-ARE")
    for cantidad, precio in ((10, 300), (30, 400)):
        previas.guardar(
            g.compras,
            g.obra,
            {"clave": "MAT-ARE", "cantidad": cantidad, "unidad": "m3", "precio": precio,
             "fecha": datetime.date(2026, 8, 14)},
        )  # fmt: skip
    client.force_login(almacenista)

    _inventario_inicial(client, g, {arena: "8"}, agregar=[arena])

    (entrada,) = libro.del_origen(conteos.inventario_inicial(g.obra).ajustes.get())
    # (10 × 300 + 30 × 400) / 40 = 375 por m3, no el costo de Opus.
    assert (entrada.cantidad, entrada.costo_unitario) == (D("8"), D("375"))
    assert libro.costo_promedio(arena) == D("375")
