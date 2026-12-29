"""Los pasos de partida y de lotes de la captura de una requisición con una partida que una versión
de Opus dejó vigente y sin lote, arriba del nivel de lotificación (spec #546): cuentan y ofrecen
los lotes que la posición sí tiene; la de fuera no es casilla y un aviso lo dice."""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras import requisiciones
from compras.tests import test_requisicion_enviada_por_insumo as por_insumo
from compras.tests.utiles import arboleda
from presupuesto import ficha_del_lote, partidas
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    cimentacion_fuera_de_los_lotes,
    partida_de_opus,
    publicar_sintetico,
    unica_cimentacion_fuera_de_los_lotes,
)
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, elementos, mensajes
from tests.elementos import texto as _texto

pytestmark = pytest.mark.django_db


def _control():
    return get_user_model().objects.get(username="control")


def _agregar(requisicion, consulta=""):
    return reverse("compras:agregar", args=[requisicion.pk]) + consulta


def _liga(html: str) -> str:
    return unescape(re.search(r'href="([^"]+)"', html)[1])


def _casillas(html: str) -> dict[str, str]:
    """{pk de la partida: nombre del lote} de cada casilla."""
    return {
        pk: nombre.strip()
        for pk, nombre in re.findall(
            r'<input type="checkbox" name="p" value="(\d+)"[^>]*>([^<]*)</label>', html
        )
    }


@pytest.fixture
def clave_fuera():
    """Arboleda tras la versión que sube la Cimentación del Edificio 1, la de la rama modelo,
    arriba de los lotes: `g.fuera` sin lote; `g.replicas`, las de los Edificios 2 y 3."""
    g = arboleda()
    g.fuera, g.replicas = cimentacion_fuera_de_los_lotes(g.obra, 1)
    return g


@pytest.fixture
def replica_fuera():
    """Arboleda tras la versión que sube la réplica del Edificio 2 arriba de los lotes:
    `g.fuera` sin lote; `g.en_sus_lotes`, las de los Edificios 1 y 3."""
    g = arboleda()
    g.fuera, g.en_sus_lotes = cimentacion_fuera_de_los_lotes(g.obra, 2)
    return g


def _celda_de_lotes(fila: str) -> str:
    return _texto(elemento(fila, "[data-lotes]"))


def test_con_la_de_la_rama_modelo_fuera_la_fila_cuenta_sus_dos_lotes_y_lleva_a_elegirlos(
    client, clave_fuera
):
    g = clave_fuera
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    cimentacion = elemento(html, f"[data-posicion={g.fuera.pk}]")
    muros = elemento(html, f"[data-posicion={g.muros(1).pk}]")
    lotes = client.get(_agregar(requisicion, _liga(cimentacion))).text

    assert "Cimentación" in cimentacion
    assert _celda_de_lotes(cimentacion) == "2 lotes"
    # Con una de sus partidas en lote: la de fuera, primera en el árbol, no viaja en la URL.
    assert _liga(cimentacion) == f"?p={g.replicas[0].pk}&lotes=1"
    assert "Cimentación: ¿para qué lotes?" in _texto(elemento(lotes, "#contenido"))
    # Control: la posición sin nada fuera, en la misma tabla.
    assert _celda_de_lotes(muros) == "3 lotes"


def test_con_la_replica_fuera_el_paso_de_lotes_ofrece_las_dos_y_avisa_de_la_de_fuera(
    client, replica_fuera
):
    g = replica_fuera
    primera = ficha_del_lote.nueva_etapa(g.obra, "Primera")
    for partida in [*g.en_sus_lotes, g.muros(2)]:
        ficha_del_lote.cambiar(partida.lote, manzana=None, etapa=primera)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    uno, tres = g.en_sus_lotes

    html = client.get(_agregar(requisicion, f"?p={uno.pk}&lotes=1")).text
    de_muros = client.get(_agregar(requisicion, f"?p={g.muros(1).pk}&lotes=1")).text

    lista = elemento(html, "[data-lotes]")
    assert _casillas(lista) == {
        str(uno.pk): "Entrega de Edificio 1",
        str(tres.pk): "Entrega de Edificio 3",
    }
    assert "Todos los lotes (2)" in _texto(lista)
    todos = re.search(r'href="([^"]+)"[^>]*>Todos los lotes', lista)[1]
    assert unescape(todos) == f"?p={uno.pk}&p={tres.pk}"
    assert _texto(elemento(html, "[data-fuera-de-los-lotes]")) == (
        "1 partida de «Cimentación» quedó fuera de los lotes tras una versión nueva del "
        "presupuesto y está pendiente para control de obra: no sale en esta lista."
    )
    bandas = [_texto(banda) for banda in elementos(html, "[data-banda]")]
    assert bandas and not any("Fuera de los lotes" in banda for banda in bandas)
    # Control: la posición sin nada fuera, con sus tres lotes y sin el aviso.
    assert len(_casillas(elemento(de_muros, "[data-lotes]"))) == 3
    assert "Todos los lotes (3)" in _texto(elemento(de_muros, "[data-lotes]"))
    assert "data-fuera-de-los-lotes" not in de_muros


def test_con_dos_fuera_el_aviso_va_en_plural_y_queda_un_solo_lote(client):
    g = arboleda()
    publicar_sintetico(g.obra, arriba_de_los_lotes(13, 23))
    clave, tres = partida_de_opus(23), partida_de_opus(33)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    partida = client.get(_agregar(requisicion)).text
    html = client.get(_agregar(requisicion, f"?p={tres.pk}&lotes=1")).text

    assert _celda_de_lotes(elemento(partida, f"[data-posicion={clave.pk}]")) == "1 lote"
    assert _texto(elemento(html, "[data-fuera-de-los-lotes]")) == (
        "2 partidas de «Cimentación» quedaron fuera de los lotes tras una versión nueva del "
        "presupuesto y están pendientes para control de obra: no salen en esta lista."
    )
    assert _casillas(elemento(html, "[data-lotes]")) == {str(tres.pk): "Entrega de Edificio 3"}


def test_todos_los_lotes_lleva_a_las_dos_en_lote_y_los_renglones_son_de_ellas(
    client, replica_fuera
):
    g = replica_fuera
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    uno, tres = g.en_sus_lotes
    cemento = g.insumo("MAT-CEM")

    lotes = elemento(client.get(_agregar(requisicion, f"?p={uno.pk}&lotes=1")).text, "[data-lotes]")
    todos = unescape(re.search(r'href="([^"]+)"[^>]*>Todos los lotes', lotes)[1])
    url = _agregar(requisicion, f"{todos}&insumo={cemento.pk}")
    paso = client.get(url).text
    solo_tres = client.get(_agregar(requisicion, f"?p={tres.pk}&insumo={cemento.pk}")).text
    client.post(url, {f"cantidad-{cemento.pk}": "6"})

    # Sin etapas ni manzanas, la lista sin agrupar: las dos casillas, con su lote.
    assert _casillas(lotes) == {
        str(uno.pk): "Entrega de Edificio 1",
        str(tres.pk): "Entrega de Edificio 3",
    }
    linea = elemento(paso, "[data-partida-y-lotes]")
    assert "todos los lotes (2)" in _texto(linea)
    assert ">cambiar</a>" in linea
    assert {r.partida_id for r in requisicion.renglones.all()} == {uno.pk, tres.pk}
    assert not requisicion.renglones.filter(partida=g.fuera).exists()
    # Control: con un solo lote, la línea lo nombra.
    assert "Entrega de Edificio 3" in _texto(elemento(solo_tres, "[data-partida-y-lotes]"))


def test_con_la_de_fuera_tecleada_en_la_url_la_linea_la_nombra_y_no_dice_todos_los_lotes(
    client, replica_fuera
):
    """Ninguna liga lleva ahí, pero la URL con su pk se sigue aceptando."""
    g = replica_fuera
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    uno, tres = g.en_sus_lotes
    cemento = g.insumo("MAT-CEM")

    def linea(consulta: str) -> str:
        paso = client.get(_agregar(requisicion, f"{consulta}&insumo={cemento.pk}")).text
        return _texto(elemento(paso, "[data-partida-y-lotes]"))

    # Dos elegidas, como las dos que la posición tiene en lote, pero una es la de fuera.
    assert linea(f"?p={uno.pk}&p={g.fuera.pk}") == (
        "Cimentación Entrega de Edificio 1, Fuera de los lotes cambiar"
    )
    assert linea(f"?p={g.fuera.pk}") == "Cimentación Fuera de los lotes cambiar"
    # Control: las dos en lote, en el otro orden, sí son todos sus lotes.
    assert linea(f"?p={tres.pk}&p={uno.pk}") == "Cimentación todos los lotes (2) cambiar"


def test_la_posicion_con_su_unica_partida_fuera_se_lista_y_lleva_directo_a_sus_insumos(client):
    g = arboleda()
    clave = unica_cimentacion_fuera_de_los_lotes(g.obra, _control()).pk
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    cimentacion = elemento(html, f"[data-posicion={clave}]")
    paso = client.get(_agregar(requisicion, _liga(cimentacion))).text

    assert "Cimentación" in cimentacion
    assert _celda_de_lotes(cimentacion) == "Fuera de los lotes"
    assert _liga(cimentacion) == f"?p={clave}"
    # La liga abre los insumos de esa partida, sin pasar por los lotes ni ofrecer cambiarlos.
    assert "¿Qué insumos?" in _texto(elemento(paso, "#contenido"))
    assert _texto(elemento(paso, "[data-partida-y-lotes]")) == "Cimentación"
    # Control: la posición con lotes sí pasa por ellos.
    muros = _liga(elemento(html, f"[data-posicion={g.muros(1).pk}]"))
    assert "¿para qué lotes?" in _texto(
        elemento(client.get(_agregar(requisicion, muros)).text, "#contenido")
    )


def test_sin_lotes_la_celda_de_lotes_va_vacia_y_no_dice_fuera_de_los_lotes(client):
    g = arboleda(nivel_de_lotificacion=None)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    filas = elementos(html, "[data-posicion]")

    assert len(filas) == 3
    assert [_celda_de_lotes(fila) for fila in filas] == ["", "", ""]
    assert "Fuera de los lotes" not in html


# La requisición por insumo dice «Fuera de los lotes» de lo cargado así (ticket #697), llegue por
# donde llegue: agregado a la partida de fuera o enviado después de la versión que la sacó.


def _lotes(client, requisicion, cemento) -> list[tuple[str, str]]:
    """(nombre, cantidad) de cada lote de la tabla de lotes del cemento."""
    html = por_insumo._pantalla(client, requisicion, insumo=cemento.pk)
    return [(nombre, cantidad) for nombre, cantidad, _ in por_insumo._lotes(html)]


def _enviar(client, requisicion):
    return client.post(reverse("compras:enviar", args=[requisicion.pk]), follow=True)


def test_agregado_por_partida_a_la_de_fuera_se_lee_fuera_de_los_lotes_antes_y_despues_de_enviar(
    client,
):
    g = arboleda()
    clave = unica_cimentacion_fuera_de_los_lotes(g.obra, _control()).pk
    requisicion = requisiciones.crear(g.residente, g.obra)
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)

    liga = _liga(elemento(client.get(_agregar(requisicion)).text, f"[data-posicion={clave}]"))
    client.post(
        _agregar(requisicion, f"{liga}&insumo={cemento.pk}"), {f"cantidad-{cemento.pk}": "2"}
    )
    sin_enviar = _lotes(client, requisicion, cemento)
    envio = _enviar(client, requisicion)
    enviada = _lotes(client, requisicion, cemento)

    assert liga == f"?p={clave}"
    assert mensajes(envio.text) == ["R-1 enviada a compras."]
    assert sin_enviar == [("Todos los lotes 1", "2 bulto"), ("Fuera de los lotes", "2 bulto")]
    assert enviada == [("Todos los lotes 1", "2 bulto"), ("Fuera de los lotes", "2 bulto")]


def test_el_borrador_enviado_despues_de_la_version_avisa_y_se_lee_fuera_de_los_lotes(client):
    g = arboleda()
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.cimentacion(1)], cemento, D("3"))
    cimentacion_fuera_de_los_lotes(g.obra, 1)
    client.force_login(g.residente)

    respuesta = _enviar(client, requisicion)

    assert mensajes(respuesta.text) == [
        "R-1 enviada a compras.",
        "Estos renglones cambiaron de lote porque una versión movió su partida: "
        "«MAT-CEM Cemento gris · Cimentación», de Entrega de Edificio 1 a ningún lote.",
    ]
    assert _lotes(client, requisicion, cemento) == [
        ("Todos los lotes 1", "3 bulto"),
        ("Fuera de los lotes", "3 bulto"),
    ]


# «¿Para qué partida?» con una posición que tiene todas sus partidas fuera de los lotes (ticket
# #731): una fila por partida, en el orden del árbol, ligada a ella sin paso de lotes. Las filas
# de una posición llevan la misma marca; se distinguen por el pk de su liga.


def _cimentaciones_fuera(g, *, etiqueta: str = "") -> tuple:
    """Control de obra quitó la «Cimentación» del Edificio 3 y una versión sube la del 1 (la de la
    rama modelo) y la del 2 arriba de los lotes: la posición se queda sin partidas en un lote.
    Con `etiqueta`, antes, se la pone a la del 1 (las réplicas la heredan). Devuelve (la del 1, la
    del 2), ya sin lote."""
    if etiqueta:
        partidas.etiquetar(_control(), g.presupuesto, {g.cimentacion(1): etiqueta})
    partidas.quitar(_control(), g.cimentacion(3))
    publicar_sintetico(g.obra, arriba_de_los_lotes(13, 23))
    return partida_de_opus(23), partida_de_opus(13)


def _filas(html: str, clave: int) -> list[str]:
    return elementos(html, f"[data-posicion={clave}]")


def _por_requisitar(paso: str, insumo) -> str:
    """Lo que «¿Qué insumos?» dice del saldo del insumo."""
    return _texto(elemento(elemento(paso, f"[data-insumo={insumo.pk}]"), "[data-por-requisitar]"))


def _partidas_del_paso(paso: str) -> list[str]:
    """Las partidas (sus pk) que el formulario de un paso lleva en la URL."""
    return re.findall(r'<input type="hidden" name="p" value="(\d+)">', paso)


def test_con_todas_fuera_de_los_lotes_cada_partida_va_en_su_fila_y_liga_a_sus_insumos(client):
    g = arboleda()
    uno, dos = _cimentaciones_fuera(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    filas = _filas(html, uno.pk)
    pasos = [client.get(_agregar(requisicion, _liga(fila))).text for fila in filas]

    # Hoy, una sola fila, ligada a la primera.
    assert [_liga(fila) for fila in filas] == [f"?p={uno.pk}", f"?p={dos.pk}"]
    assert [_texto(elemento(fila, "[data-partida]")) for fila in filas] == ["Cimentación"] * 2
    assert [_celda_de_lotes(fila) for fila in filas] == ["Fuera de los lotes"] * 2
    for paso, partida in zip(pasos, (uno, dos), strict=True):
        assert "¿Qué insumos?" in _texto(elemento(paso, "#contenido"))
        assert _partidas_del_paso(paso) == [str(partida.pk)]
    # Control: la posición con sus tres lotes, en una fila.
    [muros] = _filas(html, g.muros(1).pk)
    assert _celda_de_lotes(muros) == "3 lotes"


def test_lo_agregado_por_la_fila_de_una_va_a_ella_sin_lote_y_cada_una_conserva_su_saldo(client):
    g = arboleda()
    uno, dos = _cimentaciones_fuera(g)
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    def liga_de(elegida, partida) -> str:
        filas = _filas(client.get(_agregar(elegida)).text, uno.pk)
        [liga] = [_liga(fila) for fila in filas if _liga(fila) == f"?p={partida.pk}"]
        return liga

    url = _agregar(requisicion, f"{liga_de(requisicion, dos)}&insumo={cemento.pk}")
    agregado = client.post(url, {f"cantidad-{cemento.pk}": "2"}, follow=True)
    envio = _enviar(client, requisicion)
    otra = requisiciones.crear(g.residente, g.obra)
    saldos = {
        partida: _por_requisitar(client.get(_agregar(otra, liga_de(otra, partida))).text, cemento)
        for partida in (dos, uno)
    }

    assert mensajes(agregado.text) == ["Cemento gris agregado."]
    assert mensajes(envio.text) == ["R-1 enviada a compras."]
    renglones = [(r.partida_id, r.lote_id, r.cantidad) for r in requisicion.renglones.all()]
    assert renglones == [(dos.pk, None, D("2"))]
    assert not requisicion.renglones.filter(partida=uno).exists()
    assert saldos == {
        dos: "Por requisitar: 59.202 bulto",
        uno: "Por requisitar: 61.202 bulto",
    }


@pytest.mark.parametrize(
    "etiqueta, celda", [("", "Fuera de los lotes"), ("PB", "Fuera de los lotes · PB")]
)
def test_con_una_sola_fuera_de_los_lotes_una_fila_ligada_a_ella_con_su_etiqueta(
    client, etiqueta, celda
):
    g = arboleda()
    if etiqueta:
        partidas.etiquetar(_control(), g.presupuesto, {g.cimentacion(1): etiqueta})
    unica = unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    [fila] = _filas(html, unica.pk)

    assert _liga(fila) == f"?p={unica.pk}"
    assert _celda_de_lotes(fila) == celda
    # Control: la posición con sus tres lotes.
    assert _celda_de_lotes(elemento(html, f"[data-posicion={g.muros(1).pk}]")) == "3 lotes"


def test_con_etiqueta_las_filas_de_la_posicion_van_juntas_bajo_su_banda(client):
    g = arboleda()
    uno, dos = _cimentaciones_fuera(g, etiqueta="PB")
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    pb = elemento(html, '[data-grupo="PB"]')
    filas = _filas(pb, uno.pk)
    sin_etiqueta = elemento(html, '[data-grupo="Todo el edificio"]')

    assert [_liga(fila) for fila in filas] == [f"?p={uno.pk}", f"?p={dos.pk}"]
    assert [_celda_de_lotes(fila) for fila in filas] == ["Fuera de los lotes · PB"] * 2
    assert len(_filas(html, uno.pk)) == 2  # ninguna fuera de su banda
    # La banda cuenta posiciones, como el encabezado del presupuesto: una.
    assert _texto(elemento(pb, "[data-banda]")) == "PB 1"
    # Control: «Muros», sin etiqueta, en su banda y con sus tres lotes.
    assert _celda_de_lotes(elemento(sin_etiqueta, f"[data-posicion={g.muros(1).pk}]")) == "3 lotes"


def test_con_solo_la_del_2_fuera_una_fila_con_sus_dos_lotes_y_su_paso_avisa(client, replica_fuera):
    g = replica_fuera
    uno, tres = g.en_sus_lotes
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    [fila] = _filas(html, uno.pk)
    lotes = client.get(_agregar(requisicion, _liga(fila))).text

    assert _celda_de_lotes(fila) == "2 lotes"
    assert "Cimentación: ¿para qué lotes?" in _texto(elemento(lotes, "#contenido"))
    assert _casillas(elemento(lotes, "[data-lotes]")) == {
        str(uno.pk): "Entrega de Edificio 1",
        str(tres.pk): "Entrega de Edificio 3",
    }
    assert _texto(elemento(lotes, "[data-fuera-de-los-lotes]")) == (
        "1 partida de «Cimentación» quedó fuera de los lotes tras una versión nueva del "
        "presupuesto y está pendiente para control de obra: no sale en esta lista."
    )


def test_con_las_dos_fuera_el_paso_de_partida_hace_las_consultas_de_antes(client):
    g = arboleda()
    uno, _ = _cimentaciones_fuera(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    client.get(_agregar(requisicion))

    with anotar_consultas() as consultas:
        html = client.get(_agregar(requisicion)).text

    assert len(_filas(html, uno.pk)) == 2
    # Contadas antes del cambio, con estos mismos datos: 21, con una lectura de las partidas; 22
    # desde la liga «Por pagar a contratistas» de General (#909), que cuenta toda página con menú,
    # 23 desde la de «Pagos» (#41), y otra vez 22 desde que el residente perdió «Ver pagos» (#46):
    # sin «Ver pagos» ni «Registrar pagos» en ninguna obra, la liga «Pagos» ya no pregunta a la
    # base; y 21 desde que los ajustes y los conteos por autorizar son del almacén (#215 de la #210):
    # la cuenta de «Pendientes» del menú ya no lee aparte en qué obras puede autorizarlos.
    assert (len(consultas), contar(consultas)) == (21, Conteo(arboles=0, lecturas=1))


def test_con_una_en_su_lote_y_otra_fuera_la_fila_dice_1_lote_sin_aviso_y_su_paso_avisa(client):
    """La requisición no cambia aquí: su paso de lotes es el que avisa."""
    g = arboleda()
    uno = g.cimentacion(1)
    partidas.quitar(_control(), g.cimentacion(3))
    publicar_sintetico(g.obra, arriba_de_los_lotes(13))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    [fila] = _filas(html, uno.pk)
    lotes = client.get(_agregar(requisicion, _liga(fila))).text

    assert _celda_de_lotes(fila) == "1 lote"
    assert "data-otras-fuera-de-los-lotes" not in html
    assert _casillas(elemento(lotes, "[data-lotes]")) == {str(uno.pk): "Entrega de Edificio 1"}
    assert _texto(elemento(lotes, "[data-fuera-de-los-lotes]")) == (
        "1 partida de «Cimentación» quedó fuera de los lotes tras una versión nueva del "
        "presupuesto y está pendiente para control de obra: no sale en esta lista."
    )


def test_en_un_mismo_presupuesto_la_cimentacion_toda_fuera_y_los_muros_con_un_lote(client):
    g = arboleda()
    partidas.quitar(_control(), g.cimentacion(3))
    partidas.quitar(_control(), g.muros(3))
    publicar_sintetico(g.obra, arriba_de_los_lotes(11, 13, 23))
    uno, dos, muros = partida_de_opus(23), partida_de_opus(13), partida_de_opus(21)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = client.get(_agregar(requisicion)).text
    cimentaciones = _filas(html, uno.pk)
    [de_muros] = _filas(html, muros.pk)

    assert [_liga(fila) for fila in cimentaciones] == [f"?p={uno.pk}", f"?p={dos.pk}"]
    assert [_celda_de_lotes(fila) for fila in cimentaciones] == ["Fuera de los lotes"] * 2
    assert _celda_de_lotes(de_muros) == "1 lote"
    assert _liga(de_muros) == f"?p={muros.pk}&lotes=1"
