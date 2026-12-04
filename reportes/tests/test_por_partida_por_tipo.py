"""El reporte de costo por partida filtra por tipo de presupuesto (#535, spec #525 punto 4): un
filtro «Tipo» junto al de presupuesto, solo cuando la obra trae vivienda y urbanización, que deja
los presupuestos de ese tipo con el total de lo filtrado. Un presupuesto o un lote elegidos mandan
sobre el tipo; un tipo que la obra no trae da 404. El filtro de presupuesto dice el tipo de cada
uno, y el Excel conserva el filtro y lo escribe entre los suyos.

La obra trae un presupuesto de vivienda y dos de urbanización, con importes distintos: un filtro
que no filtra, o que deja un solo presupuesto del tipo, da otro total."""

import io
import re
from urllib.parse import urlencode

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from openpyxl import load_workbook

from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from presupuesto import partidas
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    publicar_sintetico,
    renglon_de_opus,
)
from reportes import costo
from reportes.tests import test_costo as base
from tests.elementos import elegida, elemento, elementos, opciones, texto

pytestmark = pytest.mark.django_db

_hoy = base._hoy

SINTETICA = "Urbanización sintética"
NORTE = "Accesos del norte"  # antes en el alfabeto que la vivienda: por nombre iría primero


def _url(vista, obra, **parametros) -> str:
    return f"{reverse(vista, args=[obra.pk])}?{urlencode(parametros)}"


def _urbanizacion(obra, contenido, opus_ids):
    """Un presupuesto sin lotes en la obra, con esas partidas de control."""
    presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=None).presupuesto
    control = get_user_model().objects.get(username="control")
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, o) for o in opus_ids])
    return presupuesto


def _de_otro_fork(nombre: str) -> bytes:
    """El sintético como si viniera de un tercer archivo de Opus."""
    tablas = opus_sintetico.tablas()
    respaldo = {**tablas.respaldo, "RecoveryForkID": "7E2A9C4B-0000-4000-8000-0000000000BB"}
    return archivo_sintetico(respaldo=respaldo, proyecto={**tablas.proyecto, "Nombre": nombre})


@pytest.fixture
def g():
    """Arboleda (vivienda, Muros y Cimentación en tres lotes: todo el árbol) con dos de
    urbanización: la sintética con el Edificio 1 y la norte con el 2. Con los tres edificios, la
    urbanización sumaría lo mismo que la vivienda."""
    g = arboleda()
    g.sintetica = _urbanizacion(g.obra, de_otro_archivo(SINTETICA), (10,))
    g.norte = _urbanizacion(g.obra, _de_otro_fork(NORTE), (20,))
    return g


def _total_de(g, *presupuestos):
    return sum(
        costo.por_partida(g.obra, base.HOY, presupuesto=p, con_bolsa=True).total.presupuesto
        for p in presupuestos
    )


def _pantalla(client, g, **filtros) -> str:
    client.force_login(g.direccion)
    respuesta = client.get(_url("reportes:partidas", g.obra, **filtros))
    assert respuesta.status_code == 200
    return respuesta.text


def _grupos(html) -> list[str]:
    """Los presupuestos de los bloques de la tabla (`data-presupuesto`, su nombre), en su orden."""
    nombres = (
        bloque.split('data-presupuesto="', 1)[1].split('"', 1)[0]
        for bloque in elementos(html, "[data-presupuesto]")
    )
    return list(dict.fromkeys(nombres))


def test_filtrar_por_tipo_deja_sus_presupuestos_con_su_total(client, g):
    de_urbanizacion = _total_de(g, g.sintetica, g.norte)
    de_vivienda = _total_de(g, g.presupuesto)
    # Que cada total delate un filtro equivocado: sin filtrar, o un solo presupuesto del tipo.
    de_uno = {_total_de(g, g.sintetica), _total_de(g, g.norte)}
    assert len({de_urbanizacion, de_vivienda, de_urbanizacion + de_vivienda, *de_uno}) == 4

    urbanizacion = _pantalla(client, g, tipo="urbanizacion")
    vivienda = _pantalla(client, g, tipo="vivienda")

    assert _grupos(urbanizacion) == [NORTE, SINTETICA]
    total = elemento(urbanizacion, "[data-total]")
    assert muestra_monto(total, de_urbanizacion)
    assert not muestra_monto(total, de_urbanizacion + de_vivienda)
    assert elegida(elemento(urbanizacion, "#tipo")) == "urbanizacion"

    assert _grupos(vivienda) == [g.presupuesto.nombre]
    total = elemento(vivienda, "[data-total]")
    assert muestra_monto(total, de_vivienda)
    assert not muestra_monto(total, de_urbanizacion + de_vivienda)
    assert elegida(elemento(vivienda, "#tipo")) == "vivienda"


def _filas_del_excel(client, g, **filtros) -> list[tuple]:
    client.force_login(g.direccion)
    respuesta = client.get(_url("reportes:partidas_excel", g.obra, **filtros))
    assert respuesta.status_code == 200
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    return [tuple(fila) for fila in hoja.iter_rows(values_only=True)]


def _presupuestos_del_excel(filas) -> list[str]:
    """Los presupuestos de las filas de partidas (su segunda columna), en su orden."""
    hasta = next(i for i, fila in enumerate(filas) if fila[0] == "Total")
    return list(dict.fromkeys(fila[1] for fila in filas[1:hasta]))


def test_los_grupos_van_con_la_vivienda_primero_en_la_pantalla_y_en_el_excel(client, g):
    assert NORTE < g.presupuesto.nombre < SINTETICA
    en_orden = [g.presupuesto.nombre, NORTE, SINTETICA]

    pantalla = _pantalla(client, g)
    excel = _filas_del_excel(client, g)

    assert _grupos(pantalla) == en_orden
    assert _presupuestos_del_excel(excel) == en_orden


def test_el_filtro_de_tipo_sale_solo_con_los_dos_tipos(client, g):
    de_un_tipo = arboleda(
        obra="Alameda", sufijo="-alameda", nivel_de_lotificacion=None
    )  # urbanización
    _urbanizacion_de(de_un_tipo)
    client.force_login(de_un_tipo.direccion)

    html = client.get(_url("reportes:partidas", de_un_tipo.obra)).text
    con_los_dos = _pantalla(client, g)

    assert len(opciones(elemento(html, "#presupuesto"))) == 3  # los dos y «Todos»: hay filtros
    assert 'name="tipo"' not in html
    assert opciones(elemento(con_los_dos, "#tipo")) == [
        ("", "Todos"),
        ("vivienda", "Vivienda"),
        ("urbanizacion", "Urbanización"),
    ]


def _urbanizacion_de(g):
    """Un segundo presupuesto de urbanización en una obra que ya es de urbanización."""
    publicar_sintetico(g.obra, de_otro_archivo(SINTETICA), nivel_de_lotificacion=None)


def test_con_un_tipo_los_conceptos_sin_partida_son_solo_los_de_ese_tipo(client, g):
    """Las dos urbanizaciones dejan conceptos sin partida (eligieron un edificio de tres); la
    vivienda, ninguno."""
    de_vivienda = _pantalla(client, g, tipo="vivienda")
    de_urbanizacion = _pantalla(client, g, tipo="urbanizacion")

    assert "data-aviso-sin-partida" not in de_vivienda
    assert "sin partida de control: su importe no está en esta vista" not in de_vivienda
    # Control: con el otro tipo, el aviso sale con las dos urbanizaciones, en su orden.
    aviso = elemento(de_urbanizacion, "[data-aviso-sin-partida]")
    assert re.findall(r"<strong>([^<]*)</strong>", aviso) == [
        f"{NORTE} · Urbanización",
        f"{SINTETICA} · Urbanización",
    ]


def test_el_selector_de_lote_ofrece_solo_los_del_tipo_elegido(client, g):
    de_vivienda = _pantalla(client, g, tipo="vivienda")
    de_urbanizacion = _pantalla(client, g, tipo="urbanizacion")

    # La urbanización no tiene lotes: con ella elegida no hay qué ofrecer.
    assert 'name="lote"' not in de_urbanizacion
    # Control: con vivienda, sus tres lotes; y el filtro de presupuesto sí salió en las dos.
    assert [nombre.split(" · ")[0] for _, nombre in opciones(elemento(de_vivienda, "#lote"))] == [
        "Todos",
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]
    assert len(opciones(elemento(de_urbanizacion, "#presupuesto"))) == 4


def test_el_titulo_de_la_tabla_dice_el_tipo_elegido(client, g):
    de_urbanizacion = _pantalla(client, g, tipo="urbanizacion")
    de_todo = _pantalla(client, g)

    assert texto(elemento(de_urbanizacion, "#partidas")) == "Urbanización"
    assert texto(elemento(de_todo, "#partidas")) == "Toda la obra"


def test_sin_filtrar_por_tipo_el_excel_no_trae_su_fila(client, g):
    filas = _filas_del_excel(client, g, presupuesto=g.norte.pk)

    hasta = next(i for i, fila in enumerate(filas) if fila[0] == "Total")
    datos = {fila[0]: fila[1] for fila in filas[hasta + 1 :] if fila[0]}
    assert "Tipo de presupuesto" not in datos
    # Control: los otros filtros sí van entre los datos.
    assert datos["Presupuesto"] == NORTE
    assert datos["Lote"] == "Todos"


def test_el_filtro_de_tipo_se_llama_tipo_de_presupuesto(client, g):
    html = _pantalla(client, g)

    assert texto(elemento(html, "[data-filtro-de-tipo]")).startswith("Tipo de presupuesto ")


def test_las_listas_del_reporte_nombran_cada_presupuesto_con_su_tipo(client, g):
    vivienda = g.presupuesto.nombre
    edificio_1 = g.muros(1).lote

    todo = _pantalla(client, g)
    de_uno = _pantalla(client, g, presupuesto=g.norte.pk)

    (norte,) = elementos(todo, f'[data-presupuesto="{NORTE}"]')
    assert f">{NORTE} · Urbanización <" in elemento(norte, "[data-banda]")
    assert f">Subtotal de {NORTE} · Urbanización<" in elemento(
        norte, "[data-subtotal-del-presupuesto]"
    )
    primero, *_, ultimo = elementos(todo, f'[data-presupuesto="{vivienda}"]')
    assert f">{vivienda} · Vivienda <" in elemento(primero, "[data-banda]")
    assert f">Subtotal de {vivienda} · Vivienda<" in elemento(
        ultimo, "[data-subtotal-del-presupuesto]"
    )
    assert (str(edificio_1.pk), f"{edificio_1.nombre} · {vivienda} · Vivienda") in opciones(
        elemento(todo, "#lote")
    )
    assert f"<strong>{SINTETICA} · Urbanización</strong>" in elemento(
        todo, "[data-aviso-sin-partida]"
    )
    assert texto(elemento(de_uno, "#partidas")) == f"{NORTE} · Urbanización"


def test_el_filtro_de_presupuesto_dice_el_tipo_de_cada_uno(client, g):
    html = _pantalla(client, g)

    assert opciones(elemento(html, "#presupuesto")) == [
        ("", "Todos"),
        (str(g.presupuesto.pk), f"{g.presupuesto.nombre} · Vivienda"),
        (str(g.norte.pk), f"{NORTE} · Urbanización"),
        (str(g.sintetica.pk), f"{SINTETICA} · Urbanización"),
    ]


def test_un_presupuesto_o_un_lote_mandan_sobre_el_tipo(client, g):
    edificio_2 = g.muros(2).lote

    por_presupuesto = _pantalla(client, g, tipo="vivienda", presupuesto=g.norte.pk)
    por_lote = _pantalla(client, g, tipo="urbanizacion", lote=edificio_2.pk)
    del_mismo_tipo = _pantalla(client, g, tipo="urbanizacion", presupuesto=g.norte.pk)

    assert _grupos(por_presupuesto) == [NORTE]
    assert muestra_monto(elemento(por_presupuesto, "[data-total]"), _total_de(g, g.norte))
    assert " selected" not in elemento(por_presupuesto, "#tipo")  # el tipo quedó en «Todos»
    assert _grupos(por_lote) == [g.presupuesto.nombre]
    assert 'data-grupo="Entrega de Edificio 2"' in elemento(por_lote, "[data-presupuesto]")
    assert " selected" not in elemento(por_lote, "#tipo")
    # El presupuesto del tipo elegido no lo cambia: el tipo sigue elegido.
    assert _grupos(del_mismo_tipo) == [NORTE]
    assert elegida(elemento(del_mismo_tipo, "#tipo")) == "urbanizacion"


def test_un_tipo_que_la_obra_no_trae_no_existe(client, g):
    de_un_tipo = arboleda(obra="Alameda", sufijo="-alameda")  # solo vivienda
    client.force_login(de_un_tipo.direccion)

    def estado(obra, tipo):
        return client.get(_url("reportes:partidas", obra, tipo=tipo)).status_code

    assert estado(de_un_tipo.obra, "vivienda") == 200
    assert estado(de_un_tipo.obra, "urbanizacion") == 404
    assert estado(de_un_tipo.obra, "Comercial") == 404
    client.force_login(g.direccion)
    assert estado(g.obra, "urbanizacion") == 200
    # Viaja el valor del tipo, no su texto en pantalla.
    assert estado(g.obra, "Urbanización") == 404
    assert estado(g.obra, "Comercial") == 404
    assert client.get(_url("reportes:partidas_excel", g.obra, tipo="Comercial")).status_code == 404


def test_el_excel_conserva_el_tipo_y_lo_nombra(client, g):
    client.force_login(g.direccion)
    pantalla = client.get(_url("reportes:partidas", g.obra, tipo="urbanizacion"))

    respuesta = client.get(pantalla.context["excel"])

    assert respuesta.status_code == 200
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    filas = [tuple(fila) for fila in hoja.iter_rows(values_only=True)]
    hasta = next(i for i, fila in enumerate(filas) if fila[0] == "Total")
    assert {fila[1] for fila in filas[1:hasta]} == {SINTETICA, NORTE}
    datos = {fila[0]: fila[1] for fila in filas[hasta + 1 :] if fila[0]}
    assert datos["Tipo de presupuesto"] == "Urbanización"
    assert "Tipo" not in datos  # «tipo» a secas es el de insumo
    assert datos["Presupuesto"] == "Todos"
