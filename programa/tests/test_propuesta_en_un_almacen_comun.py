"""Requisición propuesta y programa de suministros en un almacén que surte a varias obras (spec
#210, ticket #219): la existencia común no se resta, porque las dos obras contarían con los mismos
bultos; la propuesta sin enviar dice cuánto hay y que no se restó, y el programa de
suministros, que es del almacén común.

El almacén «Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2; el de Los Fresnos, solo a ella. El
programa de la semana del 26/10/2026 pide 80 bulto de cemento en cada una de las tres."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import almacenes, conexiones, libro, unidades
from almacen.models import Almacen
from compras import propuestas as de_compras
from compras import requisiciones
from compras.models import Requisicion
from compras.tests.utiles import arboleda, constructora_robledo, pedido_de_cemento
from obras.tests.utiles import crear_administrador
from presupuesto.models import InsumoPorUnidad
from programa import propuestas, semanas
from programa.tests.utiles import programar, semana
from tests.almacen_compartido import comparten
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db


class Mundo:
    """Las tres obras con el mismo presupuesto, en el que los muros de cada lote llevan 80 bulto de
    cemento, y los del Edificio 1 programados enteros para la semana 1."""

    def __init__(self, *, conectadas: bool = True):
        self.uno = arboleda(obra="Cumbres Etapa 1", sufijo="-1")
        self.dos = arboleda(obra="Cumbres Etapa 2", sufijo="-2")
        self.fresnos = arboleda(obra="Los Fresnos", sufijo="-3")
        self.robledo = constructora_robledo()
        # 40 m2 de muro por lote × 2 bulto.
        muros = InsumoPorUnidad.objects.filter(insumo__clave="MAT-CEM", cantidad=D("0.1"))
        assert muros.update(cantidad=D("2"))
        if conectadas:
            comparten(self.dos.obra, con=self.uno.obra)
            Almacen.objects.filter(surte__obra=self.uno.obra).update(nombre="Cumbres")
        for g in (self.uno, self.dos, self.fresnos):
            programar(g.residente, g.obra, g.muros(1), 1, 100)

    def hay(self, g, bultos: str, clave: str = "MAT-CEM") -> None:
        """Entran `bultos` al almacén de la obra de `g`."""
        libro.registrar_entrada(
            g.insumo(clave),
            unidades.Cantidad(D(bultos)),
            costo_unitario=D("195"),
            origen=g.obra,
            quien=g.compras,
        )

    def pide(self, g, bultos: str) -> None:
        """La obra de `g` tiene `bultos` de cemento pedidos sin recibir."""
        pedido_de_cemento(g, self.robledo, bultos)


@pytest.fixture
def m():
    return Mundo()


def _generar(g, **como) -> Requisicion:
    return propuestas.generar(g.obra, semanas.visibles(g.obra)[1], **como)


def _cemento(propuesta) -> list[D]:
    """Lo propuesto de cemento, renglón por renglón."""
    renglones = propuesta.renglones.filter(insumo__clave="MAT-CEM")
    return [r.cantidad_propuesta for r in renglones]


def test_la_existencia_comun_no_se_resta_y_la_propia_si(m):
    m.hay(m.uno, "50")
    m.hay(m.fresnos, "50")
    m.pide(m.uno, "10")
    m.pide(m.fresnos, "10")

    assert _cemento(_generar(m.uno)) == [D("70")]
    assert _cemento(_generar(m.dos)) == [D("80")]
    assert _cemento(_generar(m.fresnos)) == [D("20")]


def test_con_existencia_de_sobra_en_el_almacen_comun_se_propone_igual(m):
    m.hay(m.dos, "500")
    m.hay(m.fresnos, "500")

    assert _cemento(_generar(m.dos)) == [D("80")]
    de_fresnos = _generar(m.fresnos)
    assert _cemento(de_fresnos) == []
    # Control: lo que no cubre su existencia sí entra a la propuesta de Los Fresnos.
    assert de_fresnos.renglones.filter(insumo__clave="MAT-ARE").exists()


@pytest.mark.parametrize(("pedidos", "propone"), [("80", []), ("79", [D("1")])])
def test_lo_pedido_sin_recibir_de_la_obra_se_sigue_restando(m, pedidos, propone):
    m.pide(m.uno, pedidos)

    propuesta = _generar(m.uno)

    assert _cemento(propuesta) == propone
    assert propuesta.renglones.filter(insumo__clave="MAT-ARE").exists()  # control: no salió vacía
    assert _cemento(_generar(m.dos)) == [D("80")]  # control: lo pedido es de Etapa 1


def test_en_un_almacen_comun_el_rechazo_no_dice_que_la_existencia_lo_cubre(m):
    """Ahí la existencia no se restó. La semana 2 no tiene actividades: no pide nada."""

    def rechazo(g) -> str:
        with pytest.raises(de_compras.PropuestaRechazada) as error:
            propuestas.generar(g.obra, semanas.visibles(g.obra)[2])
        return str(error.value)

    assert rechazo(m.uno) == (
        "La semana del 02/11/2026 no deja nada que requisitar: el programa no pide insumos o lo "
        "pedido sin recibir ya los cubre."
    )
    assert rechazo(m.fresnos) == (
        "La semana del 02/11/2026 no deja nada que requisitar: el programa no pide insumos o la "
        "existencia y lo pedido sin recibir ya lo cubren."
    )


# --- La pantalla de la requisición propuesta ----------------------------------------------------

NOTA = "[data-existencia-comun]"


def _abre(client, g, requisicion) -> str:
    """La requisición abierta en el cemento, como la ve el residente."""
    client.force_login(g.residente)
    url = reverse("compras:requisicion", args=[requisicion.pk])
    respuesta = client.get(f"{url}?insumo={g.insumo('MAT-CEM').pk}")
    assert respuesta.status_code == 200
    return respuesta.text


def _en_la_lista(html: str, g, clave: str = "MAT-CEM") -> str:
    """El renglón de ese insumo en la lista de insumos de la requisición."""
    return elemento(elemento(html, "[data-insumos]"), f"[data-insumo={g.insumo(clave).pk}]")


def test_la_propuesta_dice_cuanto_hay_en_el_almacen_comun_y_que_no_se_resto(client, m):
    m.hay(m.uno, "50")
    m.hay(m.uno, "7", "MAT-ARE")
    propuesta = _generar(m.dos)

    html = _abre(client, m.dos, propuesta)

    hay_50 = "Hay 50 bulto en el almacén común: no se restaron."
    assert texto(elemento(_en_la_lista(html, m.dos), NOTA)) == hay_50
    assert texto(elemento(elemento(html, "[data-detalle]"), NOTA)) == hay_50
    arena = _en_la_lista(html, m.dos, "MAT-ARE")
    assert texto(elemento(arena, NOTA)) == "Hay 7 m3 en el almacén común: no se restaron."
    revolvedora = _en_la_lista(html, m.dos, "EQ-REV")
    assert texto(elemento(revolvedora, NOTA)) == "Hay 0 hora en el almacén común."

    libro.registrar_salida(
        m.uno.insumo("MAT-CEM"),
        unidades.Cantidad(D("20")),
        origen=m.uno.obra,
        quien=m.uno.compras,
        partida=m.uno.muros(1),
        lote=m.uno.muros(1).lote,
    )

    html = _abre(client, m.dos, propuesta)
    renglon = _en_la_lista(html, m.dos)
    assert texto(elemento(renglon, NOTA)) == "Hay 30 bulto en el almacén común: no se restaron."
    assert "Propuesto: 80" in texto(elemento(renglon, "[data-propuesto]"))
    assert _cemento(propuesta) == [D("80")]


def test_quien_no_comparte_no_lee_nada_del_almacen_comun(client, m):
    m.hay(m.fresnos, "50")
    propuesta = _generar(m.fresnos)

    html = _abre(client, m.fresnos, propuesta)

    assert "Propuesto: 30" in texto(_en_la_lista(html, m.fresnos))  # control: sí se restó
    assert "data-existencia-comun" not in html and "almacén común" not in html


def test_un_borrador_y_una_propuesta_ya_enviada_no_lo_dicen(client, m):
    m.hay(m.uno, "50")
    borrador = requisiciones.crear(m.dos.residente, m.dos.obra)
    requisiciones.agregar(borrador, [m.dos.muros(2)], m.dos.insumo("MAT-CEM"), D("5"))
    propuesta = _generar(m.dos)
    assert "data-existencia-comun" in _abre(client, m.dos, propuesta)  # control: sin enviar, sí

    requisiciones.enviar(m.dos.residente, propuesta)

    for requisicion, cuanto in ((borrador, "5 bulto"), (propuesta, "80 bulto")):
        html = _abre(client, m.dos, requisicion)
        assert cuanto in texto(_en_la_lista(html, m.dos))
        assert "data-existencia-comun" not in html and "almacén común" not in html


def test_conectar_una_obra_no_toca_la_propuesta_que_ya_estaba(client):
    m = Mundo(conectadas=False)
    m.hay(m.uno, "50")
    m.pide(m.uno, "10")
    propuesta = _generar(m.uno)
    assert _cemento(propuesta) == [D("20")]

    conexiones.conectar(crear_administrador("ines"), m.dos.obra, almacenes.de(m.uno.obra))

    assert almacenes.comparte(m.uno.obra)
    assert _cemento(propuesta) == [D("20")]
    html = _abre(client, m.uno, propuesta)
    assert "20 bulto" in texto(_en_la_lista(html, m.uno))
    assert "data-aviso-del-programa" not in html and "cambió" not in html
    assert "data-existencia-comun" not in html  # en esa sí se restó

    nueva = _generar(m.uno, reemplazar=True)

    assert _cemento(nueva) == [D("70")]
    nota = elemento(_en_la_lista(_abre(client, m.uno, nueva), m.uno), NOTA)
    assert texto(nota) == "Hay 50 bulto en el almacén común: no se restaron."


def test_si_la_obra_se_separa_la_propuesta_deja_de_hablar_del_almacen_comun(client, m):
    m.hay(m.uno, "50")
    propuesta = _generar(m.dos)
    assert "data-existencia-comun" in _abre(client, m.dos, propuesta)  # control: mientras comparte

    conexiones.separar(crear_administrador("ines"), m.dos.obra)

    html = _abre(client, m.dos, propuesta)
    assert "80 bulto" in texto(_en_la_lista(html, m.dos))
    assert "data-existencia-comun" not in html


# --- El programa de suministros -----------------------------------------------------------------


def _existencia_en_suministros(client, g) -> str:
    """La celda de la existencia del cemento en el programa de suministros."""
    client.force_login(g.residente)
    url = reverse("programa:suministros", args=[g.obra.pk])
    html = client.get(f"{url}?semana={semana(1).isoformat()}").text
    fila = elemento(html, f"[data-insumo={g.insumo('MAT-CEM').pk}]")
    return texto(elemento(fila, "[data-existencia]"))


def test_el_programa_de_suministros_ensena_la_misma_existencia_y_dice_que_es_comun(client, m):
    m.hay(m.uno, "50")
    m.hay(m.fresnos, "35")

    for g in (m.uno, m.dos):
        assert _existencia_en_suministros(client, g) == "Existencia 50 bulto del almacén común"
    assert _existencia_en_suministros(client, m.fresnos) == "Existencia 35 bulto"
