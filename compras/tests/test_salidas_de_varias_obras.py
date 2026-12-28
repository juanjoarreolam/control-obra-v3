"""La salida en un almacén que surte a varias obras, con requisiciones, pedidos y recepciones de
verdad (#214): cada obra propone solo las partidas de sus requisiciones, y sacar no cambia el pedido
de la que compró.

El almacén «Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2. Etapa 1 compra 100 bultos de cemento
a $200.00 para Cimentación y 500 tabiques, que solo ella tiene, para Muros; Etapa 2, 20 bultos a
$230.00 para Muros del Edificio 2."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from almacen import almacenes, libro, salidas
from almacen.models import ObraDelAlmacen
from compras import cotizaciones, empresas, pagos, pedidos, proveedores, recepciones
from compras.cotizaciones import Precio
from compras.models import Empresa
from compras.tests.utiles import Arboleda, arboleda, requisitar
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from presupuesto.tests.utiles import con_tabique_en_la_explosion
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

CEMENTO, TABIQUE = "MAT-CEM", "MAT-TAB"
FOTO = b"\xff\xd8\xff remision 214"
MUROS = {n: f"Muros · Entrega de Edificio {n}" for n in (1, 2, 3)}


@dataclass
class _Etapa:
    g: Arboleda
    almacenista: object
    pedido: object = None


def _compra(archivos_en_memoria, de: _Etapa, precios: dict[str, str], *renglones):
    """Requisita, cotiza, pide y recibe entero al almacén."""
    g = de.g
    requisitar(g, *renglones)
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    cotizados = [Precio(g.insumo(clave), D(precio)) for clave, precio in precios.items()]
    cotizaciones.capturar(g.compras, g.obra, cemex, cotizados)
    propuesta = pedidos.propuesta(g.obra, cemex)
    empresa = Empresa.objects.get()
    de.pedido = pedidos.crear(g.compras, g.obra, cemex, empresa, propuesta)
    subida = archivos.subida(recepciones.prefijo_de_fotos(de.pedido), "image/jpeg", len(FOTO))
    archivos_en_memoria.subir(subida.url, FOTO, subida.cabeceras)
    recepciones.recibir(
        de.almacenista,
        de.pedido,
        {r: r.cantidad for r in de.pedido.renglones.all()},
        ficha_de_la_foto=subida.ficha,
    )


@pytest.fixture
def etapas(archivos_en_memoria) -> tuple[_Etapa, _Etapa]:
    empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )

    def etapa(nombre: str, **opciones) -> _Etapa:
        g = arboleda(obra=nombre, sufijo=f"-{nombre[-1]}", **opciones)
        almacenista = crear_usuario(f"almacenista-{nombre[-1]}")
        asignar(almacenista, "almacenista", g.obra)
        return _Etapa(g, almacenista)

    una = etapa("Cumbres Etapa 1", contenido=con_tabique_en_la_explosion())
    otra = etapa("Cumbres Etapa 2")
    almacen = almacenes.de(una.g.obra)
    ObraDelAlmacen.objects.filter(obra=otra.g.obra).update(almacen=almacen)
    _compra(
        archivos_en_memoria,
        una,
        {CEMENTO: "200", TABIQUE: "4"},
        (una.g.cimentacion(1), CEMENTO, "100"),
        (una.g.muros(1), TABIQUE, "300"),
        (una.g.muros(3), TABIQUE, "200"),
    )
    _compra(archivos_en_memoria, otra, {CEMENTO: "230"}, (otra.g.muros(2), CEMENTO, "20"))
    return una, otra


def _abre(client, de: _Etapa, insumo, resto: str = "") -> str:
    client.force_login(de.almacenista)
    return client.get(_url(de, insumo, resto)).text


def _url(de: _Etapa, insumo, resto: str = "") -> str:
    nueva = reverse("almacen:nueva_salida", args=[de.g.obra.pk])
    return f"{nueva}?insumo={insumo.pk}{resto}"


def _le_toca(pagina: str) -> dict[str, str]:
    """{concepto: su referencia} de la salida a varios conceptos."""
    return {
        texto(elemento(r, "[data-nombre]")): texto(elemento(r, "[data-referencia]"))
        for r in elementos(pagina, "[data-concepto]")
    }


def test_cada_obra_propone_solo_las_partidas_de_sus_requisiciones(client, etapas):
    una, otra = etapas

    # Con cualquiera de los dos insumos en la dirección: la obra pone el suyo.
    for insumo in (una.g.insumo(CEMENTO), otra.g.insumo(CEMENTO)):
        assert _le_toca(_abre(client, otra, insumo)) == {MUROS[2]: "20 bulto"}
        assert _le_toca(_abre(client, una, insumo)) == {
            "Cimentación · Entrega de Edificio 1": "100 bulto"
        }


def test_el_tabique_que_requisito_etapa_1_no_le_propone_a_etapa_2_nada_de_ella(client, etapas):
    una, otra = etapas
    tabique = una.g.insumo(TABIQUE)
    # Control: en Etapa 1 abre la captura con sus conceptos.
    assert _le_toca(_abre(client, una, tabique)) == {MUROS[1]: "300 pza", MUROS[3]: "200 pza"}

    pagina = _abre(client, otra, tabique)

    assert elementos(pagina, "[data-concepto]") == []
    assert elementos(pagina, "[data-propuesta]") == []
    assert "hay 500 pza" in texto(elemento(pagina, "#contenido"))
    ofrecidas = "".join(elementos(pagina, "[data-posicion]"))
    assert ofrecidas
    assert elementos(_abre(client, una, tabique, "&otro=1"), "[data-propuesta]")
    captura = texto(
        elemento(_abre(client, otra, tabique, f"&p={otra.g.muros(1).pk}"), "#contenido")
    )
    assert "Ya cargado 0 pza" in captura
    assert "No está en su explosión" in captura
    captura = texto(elemento(_abre(client, una, tabique, f"&p={una.g.muros(1).pk}"), "#contenido"))
    assert "Explosión de la partida 40 pza" in captura


def test_sacarlo_en_etapa_2_no_cambia_lo_que_le_toca_a_etapa_1(client, etapas):
    una, otra = etapas
    tabique = una.g.insumo(TABIQUE)
    url = _url(otra, tabique, f"&p={otra.g.muros(1).pk}")
    client.force_login(otra.almacenista)
    envio = envio_al_abrir(client, url) | {"cantidad": "40", "otro": "Don Chuy"}

    assert client.post(url, envio).status_code == 302

    (salida,) = salidas.de_la_obra(otra.g.obra)
    assert salida.insumo == Insumo.objects.get(obra=otra.g.obra, clave=TABIQUE)
    assert salida.fuera_de_explosion
    assert libro.existencia(tabique) == D("460")
    assert _le_toca(_abre(client, una, tabique)) == {MUROS[1]: "300 pza", MUROS[3]: "200 pza"}
    # Ya suya, tampoco le propone nada: no la requisitó.
    assert elementos(_abre(client, otra, tabique), "[data-concepto]") == []


def test_la_captura_por_concepto_dice_que_la_clave_no_esta_en_los_presupuestos(
    client, etapas, archivos_en_memoria
):
    """Etapa 2 ya sacó tabique, que no presupuesta, y luego lo requisitó y lo recibió."""
    una, otra = etapas
    salidas.registrar(
        otra.almacenista,
        una.g.insumo(TABIQUE),
        otra.g.muros(1),
        D("40"),
        obra=otra.g.obra,
        recibe="Don Chuy",
    )
    _compra(archivos_en_memoria, otra, {TABIQUE: "5"}, (otra.g.muros(1), TABIQUE, "10"))

    captura = _abre(client, otra, otra.g.insumo(TABIQUE))

    assert list(_le_toca(captura)) == [MUROS[1]]
    assert texto(elemento(captura, "[data-fuera-de-presupuestos]")) == (
        "No está en los presupuestos de Cumbres Etapa 2: la salida queda marcada «fuera de "
        "explosión»."
    )
    # Control: el cemento sí está, y Etapa 1 presupuesta el tabique.
    for de, clave in ((otra, CEMENTO), (una, TABIQUE)):
        captura = _abre(client, de, de.g.insumo(clave))
        assert _le_toca(captura)
        assert elementos(captura, "[data-fuera-de-presupuestos]") == []


def test_el_pedido_de_etapa_1_sigue_en_ella_con_el_mismo_importe_y_lo_mismo_por_pagar(etapas):
    una, otra = etapas

    def del_pedido():
        una.pedido.refresh_from_db()
        lectura = pagos.lo_que_se_puede_pagar(una.pedido)
        return una.pedido.obra, una.pedido.estado, una.pedido.total, lectura

    antes = del_pedido()
    assert antes[2] > 0

    for de, bultos in ((otra, "50"), (una, "60")):
        salidas.registrar(
            de.almacenista, de.g.insumo(CEMENTO), de.g.muros(1), D(bultos), recibe="Don Chuy"
        )

    assert del_pedido() == antes
    assert libro.consumo(otra.g.obra) == {(otra.g.muros(1).pk, otra.g.muros(1).lote_id): D("10250")}
    assert libro.consumo(una.g.obra) == {(una.g.muros(1).pk, una.g.muros(1).lote_id): D("12300")}
