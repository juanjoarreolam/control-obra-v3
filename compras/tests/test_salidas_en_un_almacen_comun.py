"""La salida de un almacén que surte a varias obras, con pedidos y requisiciones de por medio (spec
#210, ticket #214): lo que saca una obra no cambia el pedido de la otra, y cada una propone las
partidas de sus propias requisiciones. Las reglas de la salida, en
`almacen/tests/test_salidas_de_un_almacen_comun.py`.

El almacén de Cumbres Etapa 1 surte también a Cumbres Etapa 2. Etapa 1 pidió y recibió 100 bulto de
cemento a $200.00 y Etapa 2, 20 a $230.00."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, salidas
from compras import pagos
from compras.tests.test_recibir_y_devolver_en_un_almacen_comun import Mundo
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


@pytest.fixture
def m(archivos_en_memoria):
    """Etapa 1 requisitó el cemento para Cimentación del Edificio 1 y Etapa 2, para sus Muros."""
    mundo = Mundo(archivos_en_memoria)
    mundo.de_uno = mundo.recibe(mundo.uno, "100", "200", mundo.uno.cimentacion(1)).pedido
    mundo.de_dos = mundo.recibe(mundo.dos, "20", "230", mundo.dos.muros(1)).pedido
    return mundo


def _nueva(g) -> str:
    url = reverse("almacen:nueva_salida", args=[g.obra.pk])
    return f"{url}?insumo={g.insumo('MAT-CEM').pk}"


def _saca(client, m, g, partida, bultos):
    """Tomás saca `bultos` a `partida` en la captura de sus requisiciones."""
    client.force_login(m.tomas)
    envio = envio_al_abrir(client, _nueva(g)) | {
        f"cantidad-{partida.pk}": bultos,
        "otro": "Don Chuy",
    }
    assert client.post(_nueva(g), envio).status_code == 302


def test_lo_que_saca_etapa_2_no_cambia_el_pedido_de_etapa_1(client, m):
    def del_pedido(pedido):
        (renglon,) = pedido.renglones.all()
        return pedido.obra, renglon.comprometida, pedido.total, pagos.saldo_por_pagar(pedido)

    antes = [del_pedido(m.de_uno), del_pedido(m.de_dos)]
    assert antes == [
        (m.uno.obra, D("100"), D("23200"), D("23200")),
        (m.dos.obra, D("20"), D("5336"), D("5336")),
    ]

    _saca(client, m, m.dos, m.dos.muros(1), "50")  # más de lo que pidió: es material de las dos
    _saca(client, m, m.uno, m.uno.cimentacion(1), "60")

    assert [del_pedido(m.de_uno), del_pedido(m.de_dos)] == antes
    assert sum(libro.consumo(m.dos.obra).values()) == D("10250")
    assert sum(libro.consumo(m.uno.obra).values()) == D("12300")
    assert m.lee(m.uno) == m.lee(m.dos) == ["10 bulto", "$205.00 / bulto", "$2,050.00"]


def test_cada_obra_propone_las_partidas_de_sus_requisiciones(client, m):
    client.force_login(m.tomas)

    def propone(g) -> list[str]:
        conceptos = elementos(client.get(_nueva(g)).text, "[data-concepto]")
        return [texto(elemento(c, "[data-nombre]")) for c in conceptos]

    assert propone(m.dos) == ["Muros · Entrega de Edificio 1"]
    assert propone(m.uno) == ["Cimentación · Entrega de Edificio 1"]


def test_una_partida_de_la_otra_obra_en_la_captura_no_saca_nada(client, m):
    client.force_login(m.tomas)
    ajena = m.uno.cimentacion(1)
    envio = envio_al_abrir(client, _nueva(m.dos)) | {"otro": "Don Chuy"}

    rechazado = client.post(
        _nueva(m.dos),
        envio | {f"cantidad-{m.dos.muros(1).pk}": "2", f"cantidad-{ajena.pk}": "5"},
    )

    errores = texto(elemento(rechazado.text, "[data-errores-de-la-salida]"))
    assert "La lista de partidas cambió mientras capturabas" in errores
    assert not salidas.de_la_obra(m.dos.obra).exists()
    assert not salidas.de_la_obra(m.uno.obra).exists()
