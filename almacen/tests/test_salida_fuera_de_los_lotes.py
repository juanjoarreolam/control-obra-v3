"""Los pasos «¿a qué partida?» y «¿en qué lote?» de una salida del almacén con una partida que una
versión de Opus dejó vigente y sin lote, arriba del nivel de lotificación (spec #546): cuentan y
ofrecen solo los lotes que la posición sí tiene; la de fuera la dice un aviso. «Muros», con sus
tres lotes y nada fuera, es el control."""

import re

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from almacen import libro, salidas
from almacen.tests.test_salidas import Almacen, obra_con_almacen
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    cimentacion_fuera_de_los_lotes,
    de_otro_archivo,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
    unica_cimentacion_fuera_de_los_lotes,
)
from tests.consultas import Conteo, anotar_consultas, contar
from tests.elementos import elemento, elementos, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db


def _control(g):
    return get_user_model().objects.get(username=f"control-{g.obra.pk}")


def _nueva(obra, consulta) -> str:
    return reverse("almacen:nueva_salida", args=[obra.pk]) + consulta


def _fila(html, g, nombre) -> str:
    """La fila de la posición con ese nombre, por su clave: el nombre puede repetirse entre los
    presupuestos de la obra."""
    [posicion] = [p for p in vigente.posiciones(g.presupuesto) if p.nombre == nombre]
    return elemento(html, f'[data-posicion="{posicion.clave}"]')


def _celda_de_lotes(fila) -> str:
    return texto(elemento(fila, "[data-lotes]"))


def _lotes(html, insumo) -> list[tuple[str, str]]:
    """(pk de la partida, nombre del lote) de cada fila de la lista de lotes, en orden."""
    lista = elemento(html, "[data-lotes]")
    return re.findall(rf'href="\?insumo={insumo.pk}&amp;p=(\d+)">([^<]*)<', lista)


def _paso_de_partida(client, g, cemento) -> str:
    client.force_login(g.almacenista)
    return client.get(_nueva(g.obra, f"?insumo={cemento.pk}")).text


@pytest.fixture
def clave_fuera():
    """La obra con almacén tras la versión que sube la Cimentación del Edificio 1, la de la rama
    modelo, arriba de los lotes: `g.fuera`; `g.replicas`, las del Edificio 2 y del 3."""
    g = obra_con_almacen()
    g.fuera, g.replicas = cimentacion_fuera_de_los_lotes(g.obra, 1)
    return g


@pytest.fixture
def replica_fuera():
    """La obra con almacén tras la versión que sube la réplica del Edificio 2 arriba de los lotes:
    `g.fuera`; `g.en_sus_lotes`, las del Edificio 1 y del 3."""
    g = obra_con_almacen()
    g.fuera, g.en_sus_lotes = cimentacion_fuera_de_los_lotes(g.obra, 2)
    return g


def test_con_la_de_la_rama_modelo_fuera_la_posicion_cuenta_y_lista_sus_dos_lotes(
    client, clave_fuera
):
    g = clave_fuera
    cemento = g.entra("MAT-CEM", "10")

    html = _paso_de_partida(client, g, cemento)
    cimentacion, muros = _fila(html, g, "Cimentación"), _fila(html, g, "Muros")
    liga = re.search(rf'href="\?insumo={cemento.pk}&amp;posicion=(\d+)"', cimentacion)
    lotes = client.get(_nueva(g.obra, f"?insumo={cemento.pk}&posicion={liga.group(1)}")).text
    de_muros = client.get(_nueva(g.obra, f"?insumo={cemento.pk}&posicion={g.muros(1).pk}")).text

    assert _celda_de_lotes(cimentacion) == "2 lotes"
    assert "<h1>Cimentación: ¿en qué lote?</h1>" in lotes
    dos, tres = g.replicas
    # Con una de sus partidas en lote: la de fuera, primera en el árbol, no viaja en la URL.
    assert liga.group(1) == str(dos.pk)
    assert _lotes(lotes, cemento) == [
        (str(dos.pk), "Entrega de Edificio 2"),
        (str(tres.pk), "Entrega de Edificio 3"),
    ]
    # Control: la posición sin nada fuera de los lotes, con sus tres.
    assert _celda_de_lotes(muros) == "3 lotes"
    assert [nombre for _, nombre in _lotes(de_muros, cemento)] == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]


def test_con_una_replica_fuera_el_lote_no_la_ofrece_y_un_aviso_la_dice(client, replica_fuera):
    g = replica_fuera
    cemento = g.entra("MAT-CEM", "10")
    primera = ficha_del_lote.nueva_etapa(g.obra, "Primera")
    for partida in g.en_sus_lotes:
        ficha_del_lote.cambiar(partida.lote, manzana=None, etapa=primera)

    html = _paso_de_partida(client, g, cemento)
    paso = f"?insumo={cemento.pk}&posicion={g.en_sus_lotes[0].pk}"
    lotes = client.get(_nueva(g.obra, paso)).text
    de_muros = client.get(_nueva(g.obra, f"?insumo={cemento.pk}&posicion={g.muros(1).pk}")).text

    assert _celda_de_lotes(_fila(html, g, "Cimentación")) == "2 lotes"
    uno, tres = g.en_sus_lotes
    assert _lotes(lotes, cemento) == [
        (str(uno.pk), "Entrega de Edificio 1"),
        (str(tres.pk), "Entrega de Edificio 3"),
    ]
    assert "Fuera de los lotes" not in lotes
    assert [texto(b) for b in elementos(lotes, "[data-banda]")] == ["Primera 2"]
    assert texto(elemento(lotes, "[data-fuera-de-los-lotes]")) == (
        "1 partida de «Cimentación» quedó fuera de los lotes tras una versión nueva del "
        "presupuesto y está pendiente para control de obra: no sale en esta lista."
    )
    # Control: el paso de lotes de «Muros» no trae aviso, y sí sus tres lotes.
    assert "data-fuera-de-los-lotes" not in de_muros
    assert len(_lotes(de_muros, cemento)) == 3


def test_con_dos_fuera_el_aviso_va_en_plural(client):
    g = obra_con_almacen()
    publicar_sintetico(g.obra, arriba_de_los_lotes(13, 23))
    tres = partida_de_opus(33)
    cemento = g.entra("MAT-CEM", "10")
    client.force_login(g.almacenista)

    lotes = client.get(_nueva(g.obra, f"?insumo={cemento.pk}&posicion={tres.pk}")).text

    assert texto(elemento(lotes, "[data-fuera-de-los-lotes]")) == (
        "2 partidas de «Cimentación» quedaron fuera de los lotes tras una versión nueva del "
        "presupuesto y están pendientes para control de obra: no salen en esta lista."
    )
    assert _lotes(lotes, cemento) == [(str(tres.pk), "Entrega de Edificio 3")]


def test_con_una_en_lote_y_otra_fuera_la_liga_va_directo_a_la_del_lote_y_avisa_de_la_otra(client):
    g = obra_con_almacen()
    uno = g.cimentacion(1)
    partidas.quitar(_control(g), g.cimentacion(3))
    publicar_sintetico(g.obra, arriba_de_los_lotes(13))
    assert partida_de_opus(13).lote is None
    cemento = g.entra("MAT-CEM", "10")

    html = _paso_de_partida(client, g, cemento)
    cimentacion = _fila(html, g, "Cimentación")
    captura = f"?insumo={cemento.pk}&p={uno.pk}"
    _salir(client, g, captura)

    assert f'href="{captura.replace("&", "&amp;")}"' in cimentacion
    assert "&amp;posicion=" not in cimentacion
    # La celda avisa de la que quedó fuera (ticket #731); la salida sigue a la del lote.
    assert _celda_de_lotes(cimentacion) == (
        "Entrega de Edificio 1 Otra quedó fuera de los lotes: pendiente para control de obra."
    )
    assert texto(elemento(cimentacion, "[data-otras-fuera-de-los-lotes]")) == (
        "Otra quedó fuera de los lotes: pendiente para control de obra."
    )
    [salida] = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.lote.nombre, salida.cantidad) == (
        uno,
        "Entrega de Edificio 1",
        2,
    )
    # Control: «Muros», con sus tres lotes, sigue eligiendo el lote después, sin aviso.
    assert _celda_de_lotes(_fila(html, g, "Muros")) == "3 lotes"


def test_la_posicion_cuya_unica_partida_quedo_fuera_se_carga_a_ella_y_lo_dice(client):
    g = obra_con_almacen()
    unica = unica_cimentacion_fuera_de_los_lotes(g.obra, _control(g))
    cemento = g.entra("MAT-CEM", "10")

    cimentacion = _fila(_paso_de_partida(client, g, cemento), g, "Cimentación")
    captura = f"?insumo={cemento.pk}&p={unica.pk}"
    paso = client.get(_nueva(g.obra, captura)).text
    _salir(client, g, captura)

    assert f'href="{captura.replace("&", "&amp;")}"' in cimentacion
    assert _celda_de_lotes(cimentacion) == "Fuera de los lotes"
    # La liga abre la captura de esa partida, sin pasar por «¿en qué lote?», y la salida queda
    # en ella, sin lote.
    assert "¿en qué lote?" not in paso
    assert "Cimentación" in elemento(paso, "#contenido")
    [salida] = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.lote, salida.cantidad) == (unica, None, 2)


def test_sin_lotes_la_celda_lote_va_vacia_y_no_dice_fuera_de_los_lotes(client):
    obra = crear_obra("Urbanización del Valle")
    urbanizacion = publicar_sintetico(
        obra, de_otro_archivo("Accesos y vialidades"), nivel_de_lotificacion=None
    ).presupuesto
    control = crear_usuario(f"control-{obra.pk}")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, i) for i in (10, 20)])
    almacenista = crear_usuario(f"almacenista-{obra.pk}")
    asignar(almacenista, "almacenista", obra)
    g = Almacen(obra, urbanizacion, almacenista)
    cemento = g.entra("MAT-CEM", "10")

    html = _paso_de_partida(client, g, cemento)
    filas = elementos(html, "[data-posicion]")

    assert len(filas) == 2
    # Control: cada fila liga directo a su partida.
    assert all(f"?insumo={cemento.pk}&amp;p=" in fila for fila in filas)
    assert [_celda_de_lotes(fila) for fila in filas] == ["", ""]
    assert "Fuera de los lotes" not in html


# «¿a qué partida?» con una posición que tiene todas sus partidas fuera de los lotes (ticket #731):
# una fila por partida, ligada a su captura, sin «¿en qué lote?»; y la fila que liga directo a la
# partida de su único lote avisa de las que quedaron fuera. Las filas de una posición llevan la
# misma marca; se distinguen por el pk de su liga.


def _cimentaciones_fuera(g, *, etiqueta: str = "") -> tuple:
    """Control de obra quitó la «Cimentación» del Edificio 3 y una versión sube la del 1 (la de la
    rama modelo) y la del 2 arriba de los lotes. Con `etiqueta`, antes, se la pone a la del 1.
    Devuelve (la del 1, la del 2), ya sin lote."""
    if etiqueta:
        partidas.etiquetar(_control(g), g.presupuesto, {g.cimentacion(1): etiqueta})
    partidas.quitar(_control(g), g.cimentacion(3))
    publicar_sintetico(g.obra, arriba_de_los_lotes(13, 23))
    return partida_de_opus(23), partida_de_opus(13)


def _filas(html, clave) -> list[str]:
    return elementos(html, f'[data-posicion="{clave}"]')


def _liga(fila) -> str:
    return re.search(r'href="([^"]+)"', fila)[1].replace("&amp;", "&")


def _salir(client, g, liga) -> None:
    """Saca 2 desde la captura que abre `liga`, con su formulario abierto (spec #61)."""
    url = _nueva(g.obra, liga)
    envio = envio_al_abrir(client, url)
    client.post(url, {**envio, "cantidad": "2", "unidad": "", "recibe": "", "otro": "Don Chuy"})


def _aviso(fila) -> str:
    return texto(elemento(fila, "[data-otras-fuera-de-los-lotes]"))


def test_con_todas_fuera_cada_partida_va_en_su_fila_ligada_a_su_captura(client):
    g = obra_con_almacen()
    uno, dos = _cimentaciones_fuera(g)
    cemento = g.entra("MAT-CEM", "10")

    html = _paso_de_partida(client, g, cemento)
    filas = _filas(html, uno.pk)
    pasos = [client.get(_nueva(g.obra, _liga(fila))).text for fila in filas]

    # Hoy, una sola fila, ligada a la primera.
    assert [_liga(fila) for fila in filas] == [
        f"?insumo={cemento.pk}&p={uno.pk}",
        f"?insumo={cemento.pk}&p={dos.pk}",
    ]
    assert [texto(elemento(fila, "[data-partida]")) for fila in filas] == ["Cimentación"] * 2
    assert [_celda_de_lotes(fila) for fila in filas] == ["Fuera de los lotes"] * 2
    for paso in pasos:
        assert "¿en qué lote?" not in paso
        assert "Cimentación" in elemento(paso, "#contenido")
    # Control: «Muros», con sus tres lotes, en una fila.
    assert _celda_de_lotes(_fila(html, g, "Muros")) == "3 lotes"


def test_la_salida_por_la_fila_de_una_queda_en_ella_sin_lote(client):
    g = obra_con_almacen()
    uno, dos = _cimentaciones_fuera(g)
    cemento = g.entra("MAT-CEM", "10")

    filas = _filas(_paso_de_partida(client, g, cemento), uno.pk)
    [del_dos] = [_liga(fila) for fila in filas if _liga(fila).endswith(f"&p={dos.pk}")]
    _salir(client, g, del_dos)

    [salida] = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.lote, salida.cantidad, salida.recibe_nombre) == (
        dos,
        None,
        2,
        "Don Chuy",
    )
    assert libro.existencia(cemento) == 8
    assert not [s for s in salidas.de_la_obra(g.obra) if s.partida == uno]


@pytest.mark.parametrize(
    "etiqueta, celda", [("", "Fuera de los lotes"), ("PB", "Fuera de los lotes · PB")]
)
def test_con_una_sola_fuera_una_fila_y_la_salida_queda_en_ella_sin_lote(client, etiqueta, celda):
    g = obra_con_almacen()
    if etiqueta:
        partidas.etiquetar(_control(g), g.presupuesto, {g.cimentacion(1): etiqueta})
    unica = unica_cimentacion_fuera_de_los_lotes(g.obra, _control(g))
    cemento = g.entra("MAT-CEM", "10")

    html = _paso_de_partida(client, g, cemento)
    [fila] = _filas(html, unica.pk)
    _salir(client, g, _liga(fila))

    assert _liga(fila) == f"?insumo={cemento.pk}&p={unica.pk}"
    assert _celda_de_lotes(fila) == celda
    [salida] = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.lote, salida.cantidad) == (unica, None, 2)
    # Control: «Muros», con sus tres lotes.
    assert _celda_de_lotes(_fila(html, g, "Muros")) == "3 lotes"


def test_con_las_dos_fuera_el_paso_de_partida_hace_las_consultas_de_antes(client):
    g = obra_con_almacen()
    uno, _ = _cimentaciones_fuera(g)
    cemento = g.entra("MAT-CEM", "10")
    _paso_de_partida(client, g, cemento)

    with anotar_consultas() as consultas:
        html = client.get(_nueva(g.obra, f"?insumo={cemento.pk}")).text

    assert len(_filas(html, uno.pk)) == 2
    # Contadas antes del cambio, con estos mismos datos: 24, con una lectura de las partidas. Desde
    # la spec #210, una más: si el almacén surte a otras obras.
    assert (len(consultas), contar(consultas)) == (25, Conteo(arboles=0, lecturas=1))


def test_con_dos_fuera_y_una_en_su_lote_la_fila_avisa_en_plural(client):
    g = obra_con_almacen()
    publicar_sintetico(g.obra, arriba_de_los_lotes(13, 23))
    tres = partida_de_opus(33)
    cemento = g.entra("MAT-CEM", "10")

    fila = _fila(_paso_de_partida(client, g, cemento), g, "Cimentación")

    assert _liga(fila) == f"?insumo={cemento.pk}&p={tres.pk}"
    assert _celda_de_lotes(fila) == (
        "Entrega de Edificio 3 "
        "Otras 2 quedaron fuera de los lotes: pendientes para control de obra."
    )
    assert _aviso(fila) == "Otras 2 quedaron fuera de los lotes: pendientes para control de obra."


def test_con_solo_la_del_2_fuera_la_fila_dice_2_lotes_sin_aviso_y_su_paso_trae_el_suyo(
    client, replica_fuera
):
    g = replica_fuera
    cemento = g.entra("MAT-CEM", "10")

    html = _paso_de_partida(client, g, cemento)
    cimentacion = _fila(html, g, "Cimentación")
    lotes = client.get(_nueva(g.obra, _liga(cimentacion))).text

    assert _celda_de_lotes(cimentacion) == "2 lotes"
    assert _celda_de_lotes(_fila(html, g, "Muros")) == "3 lotes"
    assert "data-otras-fuera-de-los-lotes" not in html
    assert texto(elemento(lotes, "[data-fuera-de-los-lotes]")) == (
        "1 partida de «Cimentación» quedó fuera de los lotes tras una versión nueva del "
        "presupuesto y está pendiente para control de obra: no sale en esta lista."
    )


def test_en_un_mismo_presupuesto_la_cimentacion_toda_fuera_y_los_muros_con_un_lote_que_avisa(
    client,
):
    g = obra_con_almacen()
    partidas.quitar(_control(g), g.cimentacion(3))
    partidas.quitar(_control(g), g.muros(3))
    publicar_sintetico(g.obra, arriba_de_los_lotes(11, 13, 23))
    uno, dos, muros = partida_de_opus(23), partida_de_opus(13), partida_de_opus(21)
    cemento = g.entra("MAT-CEM", "10")

    html = _paso_de_partida(client, g, cemento)
    cimentaciones = _filas(html, uno.pk)
    [de_muros] = _filas(html, muros.pk)
    _salir(client, g, _liga(de_muros))

    assert [_liga(fila) for fila in cimentaciones] == [
        f"?insumo={cemento.pk}&p={uno.pk}",
        f"?insumo={cemento.pk}&p={dos.pk}",
    ]
    assert [_celda_de_lotes(fila) for fila in cimentaciones] == ["Fuera de los lotes"] * 2
    assert _liga(de_muros) == f"?insumo={cemento.pk}&p={muros.pk}"
    assert _celda_de_lotes(de_muros) == (
        "Entrega de Edificio 1 Otra quedó fuera de los lotes: pendiente para control de obra."
    )
    [salida] = salidas.de_la_obra(g.obra)
    assert (salida.partida, salida.lote.nombre, salida.cantidad) == (
        muros,
        "Entrega de Edificio 1",
        2,
    )
