"""El consumo previo y el cuadre en el reporte de costo cuando varias obras en curso comparten
almacén y su inventario inicial se repartió entre ellas (#216, enmienda del 2026-12-28 del ADR
0016).

El cuadre de un almacén común es de todas sus obras: comprado, traspasos, ajustes y lo que queda son
las cifras del libro, y las compras previas, lo que se les descuenta y lo consumido, la suma de lo
que dice el reporte de cada una."""

import datetime
from decimal import Decimal as D
from typing import NamedTuple

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import conteos, libro
from almacen.tests.inventario_inicial import direccion_de
from compras import devoluciones, previas
from compras.tests.cumbres import (
    ARENA,
    CEMENTO,
    Etapa,
    conectar,
    cumbres,
    enviar,
    etapa,
    hacer,
)
from reportes import costo

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 20)


@pytest.fixture(autouse=True)
def _hoy(time_machine):
    time_machine.move_to("2026-10-20 15:00", tick=False)


def _reporte(e: Etapa):
    return costo.de_la_obra(e.obra, HOY, con_bolsa=True)


def _consumo_previo(e: Etapa) -> D:
    """Sin salidas ni nómina, todo el real de materiales es de antes de la app."""
    reporte = _reporte(e)
    return reporte.por_tipo[0].real + reporte.sin_partida.real


class _Comun(NamedTuple):
    compras_previas: D
    en_almacen: D
    consumido: D


def _cuadre_comun(*etapas: Etapa) -> _Comun:
    """Lo que dicen los reportes de las obras de un almacén, juntos; antes, que cierra."""
    del_libro = libro.cuadre(etapas[0].obra, HOY)
    suyos = [_reporte(e).cuadre for e in etapas]
    compras = sum(c.compras_previas for c in suyos)
    descontado = sum(previas.importes(e.obra, HOY).descontado for e in etapas)
    consumido = sum(c.consumido for c in suyos)
    ajustes = del_libro.ajustes - descontado
    entro = del_libro.comprado + compras + del_libro.traspasos + ajustes
    assert entro - del_libro.en_almacen == consumido
    return _Comun(compras, del_libro.en_almacen, consumido)


def test_el_sobrante_repartido_se_descuenta_del_consumo_previo_de_cada_obra():
    una, otra = etapas = cumbres()
    una.compro(300, 190, partida=una.muros(1))
    otra.compro(100, 210)
    conteo = enviar(una, {CEMENTO: "40"})
    assert [_consumo_previo(e) for e in etapas] == [D(57000), D(21000)]  # sin autorizar, igual

    conteos.autorizar(direccion_de(una.obra), conteo)

    assert [_consumo_previo(e) for e in etapas] == [D("51150.00"), D("19050.00")]
    assert _reporte(una).por_tipo[0].real == D("51150.00")  # en Muros, donde se compró
    assert _cuadre_comun(una, otra) == (D(78000), D(7800), D(70200))


def test_lo_que_rebasa_el_tope_de_una_obra_se_descuenta_a_la_otra_y_el_cuadre_cierra():
    una, otra = cumbres()
    una.compro(300, 190)
    otra.compro(100, 210)

    hacer(una, {CEMENTO: "400"})

    assert (_consumo_previo(una), _consumo_previo(otra)) == (0, 0)
    assert _cuadre_comun(una, otra) == (D("78000.00"), D("78000.00"), D("0.00"))


def test_con_mas_de_lo_comprado_antes_ninguna_queda_en_negativo_y_el_cuadre_cierra():
    una, otra = cumbres()
    una.compro(3, 190)
    otra.compro(1, 210)

    hacer(una, {CEMENTO: "8"})

    assert (_consumo_previo(una), _consumo_previo(otra)) == (0, 0)
    # Los 4 bulto que no compró nadie quedan en los ajustes.
    assert _cuadre_comun(una, otra) == (D(780), D(1560), 0)


def test_con_tres_obras_y_topes_en_cadena_el_cuadre_cierra_exacto():
    """A precio periódico (10,021 entre 49 bulto): Etapa 1 rebasa; con lo suyo, Etapa 2 también."""
    una, otra, tercera = etapas = cumbres(3)
    una.compro(11, 100)
    otra.compro(13, 207)
    tercera.compro(25, D("249.2"))

    hacer(otra, {CEMENTO: "46"})

    en_almacen = libro.cuadre(una.obra, HOY).en_almacen
    assert (_consumo_previo(una), _consumo_previo(otra)) == (0, 0)
    assert _consumo_previo(tercera) == D(10021) - en_almacen
    assert _cuadre_comun(*etapas) == (D(10021), en_almacen, D(10021) - en_almacen)
    assert D(600) < _consumo_previo(tercera) < D(620)  # 3 bulto, a unos $204.51


def test_el_faltante_repartido_es_consumo_previo_sin_partida_de_cada_obra(archivos_en_memoria):
    una, otra = cumbres()
    recepcion = una.recibe("14", "300", bucket=archivos_en_memoria)
    devoluciones.devolver(
        una.almacenista, recepcion, {recepcion.renglones.get(): D(2)}, motivo="Traía grava"
    )
    otra.recibe("4", "300", bucket=archivos_en_memoria)

    hacer(una, {ARENA: "8"})

    assert _reporte(una).sin_partida.real == D("1800.00")
    assert _reporte(otra).sin_partida.real == D("600.00")
    assert _cuadre_comun(una, otra) == (0, D(2400), D(2400))
    # Y en la vista por semana, antes de la app.
    por_semana = costo.por_semana(otra.obra, HOY, con_bolsa=True)
    assert por_semana.filas[0].real == D("600.00")


def test_en_el_segundo_lo_que_no_es_de_la_que_entra_no_es_costo_de_ninguna(archivos_en_memoria):
    una, otra = etapa("Cumbres Etapa 1"), etapa("Cumbres Etapa 2")
    una.compro(100, 195)
    una.recibe("9", "300", bucket=archivos_en_memoria)
    hacer(una, {CEMENTO: "20", ARENA: "8"})
    de_una = _reporte(una)
    otra.compro(50, 210)
    conectar(una, otra)

    # Conectar a Etapa 2, que no ha movido nada, no le cambia nada a Etapa 1.
    assert _reporte(una).cuadre == de_una.cuadre
    assert _consumo_previo(una) == D(80 * 195 + 300)

    hacer(otra, {CEMENTO: "26", ARENA: "7"})

    assert _consumo_previo(una) == D(80 * 195 + 300)
    assert _consumo_previo(otra) == D("9240.00")
    en_almacen = D(20 * 195 + 6 * 210 + 7 * 300)
    consumido = D(80 * 195 + 300 + 9240)
    assert _cuadre_comun(una, otra) == (D(19500 + 10500), en_almacen, consumido)


def test_en_un_almacen_de_una_sola_obra_es_el_de_siempre():
    fresnos = etapa("Los Fresnos")
    fresnos.compro(10, 300, ARENA)
    fresnos.compro(30, 400, ARENA)  # 40 m3 por $15,000.00

    hacer(fresnos, {ARENA: "8"})

    assert _consumo_previo(fresnos) == D("12000.00")
    cuadre = _reporte(fresnos).cuadre
    assert (cuadre.compras_previas, cuadre.ajustes, cuadre.en_almacen, cuadre.consumido) == (
        D(15000),
        0,
        D(3000),
        D(12000),
    )
    assert conteos.por_las_que_se_hace_otro(fresnos.obra) == []
    with pytest.raises(conteos.ConteoRechazado, match="La obra ya tiene su inventario inicial"):
        conteos.crear_inventario_inicial(fresnos.almacenista, fresnos.obra)


def test_el_reporte_no_hace_mas_consultas_con_mas_obras_ni_mas_insumos_repartidos():
    def cuesta(nombre: str, obras: int, claves: list[str]) -> int:
        todas = cumbres(obras, nombre)
        for e in todas:
            for clave in claves:
                e.compro(10, 190, clave)
        hacer(todas[0], dict.fromkeys(claves, "4"))
        _reporte(todas[0])  # llena los cachés
        with CaptureQueriesContext(connection) as hechas:
            _reporte(todas[0])
        return len(hechas)

    assert cuesta("Lomas", 3, [CEMENTO, ARENA]) == cuesta("Cumbres", 2, [CEMENTO])
