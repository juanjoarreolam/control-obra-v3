"""La salida en un almacén que surte a varias obras, con requisiciones, pedidos y recepciones de
verdad (#214): cada obra propone solo las partidas de sus requisiciones, y sacar no cambia el pedido
de la que compró.

El almacén «Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2. Etapa 1 compra 100 bultos de cemento
a $200.00 para Cimentación y 500 tabiques, que solo ella tiene, para Muros; Etapa 2, 20 bultos a
$230.00 para Muros del Edificio 2."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, salidas
from compras import pagos
from compras.models import Pedido
from compras.tests.cumbres import CEMENTO, Etapa, conectar, etapa
from presupuesto.models import Insumo
from presupuesto.tests.utiles import con_tabique_en_la_explosion
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

TABIQUE = "MAT-TAB"
MUROS = {n: f"Muros · Entrega de Edificio {n}" for n in (1, 2, 3)}


@pytest.fixture
def etapas(archivos_en_memoria) -> tuple[Etapa, Etapa]:
    una = etapa("Cumbres Etapa 1", contenido=con_tabique_en_la_explosion())
    otra = etapa("Cumbres Etapa 2")
    conectar(una, otra)
    de_una = una.pide(
        {CEMENTO: "200", TABIQUE: "4"},
        (una.cimentacion(1), CEMENTO, "100"),
        (una.muros(1), TABIQUE, "300"),
        (una.muros(3), TABIQUE, "200"),
    )
    una.le_llega(de_una, bucket=archivos_en_memoria)
    de_otra = otra.pide({CEMENTO: "230"}, (otra.muros(2), CEMENTO, "20"))
    otra.le_llega(de_otra, bucket=archivos_en_memoria)
    return una, otra


def _abre(client, de: Etapa, insumo, resto: str = "") -> str:
    client.force_login(de.almacenista)
    return client.get(_url(de, insumo, resto)).text


def _url(de: Etapa, insumo, resto: str = "") -> str:
    nueva = reverse("almacen:nueva_salida", args=[de.obra.pk])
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
    for insumo in (una.insumo(CEMENTO), otra.insumo(CEMENTO)):
        assert _le_toca(_abre(client, otra, insumo)) == {MUROS[2]: "20 bulto"}
        assert _le_toca(_abre(client, una, insumo)) == {
            "Cimentación · Entrega de Edificio 1": "100 bulto"
        }


def test_el_tabique_que_requisito_etapa_1_no_le_propone_a_etapa_2_nada_de_ella(client, etapas):
    una, otra = etapas
    tabique = una.insumo(TABIQUE)
    # Control: en Etapa 1 abre la captura con sus conceptos.
    assert _le_toca(_abre(client, una, tabique)) == {MUROS[1]: "300 pza", MUROS[3]: "200 pza"}

    pagina = _abre(client, otra, tabique)

    assert elementos(pagina, "[data-concepto]") == []
    assert elementos(pagina, "[data-propuesta]") == []
    assert "hay 500 pza" in texto(elemento(pagina, "#contenido"))
    # Control: se elige entre las partidas de Etapa 2.
    assert [texto(fila) for fila in elementos(pagina, "[data-posicion]")] == [
        "Cimentación 3 lotes",
        "Muros 3 lotes",
    ]
    assert elementos(pagina, f"[data-posicion={otra.muros(1).pk}]")
    assert elementos(_abre(client, una, tabique, "&otro=1"), "[data-propuesta]")
    captura = texto(elemento(_abre(client, otra, tabique, f"&p={otra.muros(1).pk}"), "#contenido"))
    assert "Ya cargado 0 pza" in captura
    assert "No está en su explosión" in captura
    captura = texto(elemento(_abre(client, una, tabique, f"&p={una.muros(1).pk}"), "#contenido"))
    assert "Explosión de la partida 40 pza" in captura


def test_sacarlo_en_etapa_2_no_cambia_lo_que_le_toca_a_etapa_1(client, etapas):
    una, otra = etapas
    tabique = una.insumo(TABIQUE)
    url = _url(otra, tabique, f"&p={otra.muros(1).pk}")
    client.force_login(otra.almacenista)
    envio = envio_al_abrir(client, url) | {"cantidad": "40", "otro": "Don Chuy"}

    assert client.post(url, envio).status_code == 302

    (salida,) = salidas.de_la_obra(otra.obra)
    assert salida.insumo == Insumo.objects.get(obra=otra.obra, clave=TABIQUE)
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
        una.insumo(TABIQUE),
        otra.muros(1),
        D("40"),
        obra=otra.obra,
        recibe="Don Chuy",
    )
    otra.recibe("10", "5", TABIQUE, bucket=archivos_en_memoria)

    captura = _abre(client, otra, otra.insumo(TABIQUE))

    assert list(_le_toca(captura)) == [MUROS[1]]
    assert texto(elemento(captura, "[data-fuera-de-presupuestos]")) == (
        "No está en los presupuestos de Cumbres Etapa 2: la salida queda marcada «fuera de "
        "explosión»."
    )
    # Control: el cemento sí está, y Etapa 1 presupuesta el tabique.
    for de, clave in ((otra, CEMENTO), (una, TABIQUE)):
        captura = _abre(client, de, de.insumo(clave))
        assert _le_toca(captura)
        assert elementos(captura, "[data-fuera-de-presupuestos]") == []


def test_el_pedido_de_etapa_1_sigue_en_ella_con_el_mismo_importe_y_lo_mismo_por_pagar(etapas):
    una, otra = etapas
    pedido = Pedido.objects.get(obra=una.obra)

    def del_pedido():
        pedido.refresh_from_db()
        return pedido.obra, pedido.estado, pedido.total, pagos.lo_que_se_puede_pagar(pedido)

    antes = del_pedido()
    assert antes[2] > 0

    for de, bultos in ((otra, "50"), (una, "60")):
        salidas.registrar(
            de.almacenista, de.insumo(CEMENTO), de.muros(1), D(bultos), recibe="Don Chuy"
        )

    assert del_pedido() == antes
    assert libro.consumo(otra.obra) == {(otra.muros(1).pk, otra.muros(1).lote_id): D("10250")}
    assert libro.consumo(una.obra) == {(una.muros(1).pk, una.muros(1).lote_id): D("12300")}
