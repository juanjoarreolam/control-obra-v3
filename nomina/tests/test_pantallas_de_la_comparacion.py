"""Pantalla de pagado contra valor ganado de mano de obra (#235, ADR 0015): por obra, las semanas
en filas con lo pagado, el ganado a salario base, el de salario real al lado y la diferencia de
cada maistro (#524), los acumulados y el total de la obra. Con alguna versión vigente sin
salarios, todo a salario real con su aviso. En el celular, una semana a la vez (`?semana=`, por
omisión la en curso). ADR 0004: sin «ver la nómina» no se entra; sin «ver costos» se ve lo
pagado y no el ganado ni la diferencia."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from nomina import semanal
from nomina.tests.utiles import antes_del_corte_7, el_dia, muros_del_edificio_1_de
from obras.tests.utiles import asignar, crear_maistro, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import (
    de_los_cuatro_presupuestos,
    de_otro_archivo,
    publicar_sin_el_peon,
    publicar_sin_el_peon_ni_el_fierrero,
    publicar_sin_salarios,
    publicar_sintetico,
)
from programa import semanas
from subcontratos import contratos
from subcontratos.tests.utiles import autorizado, contrato
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

S = datetime.date(2026, 10, 12)  # hoy es el martes 20/10: la en curso es la del 19
EN_CURSO = datetime.date(2026, 10, 19)
PAGADO = D("987654.32")
# Muros del Edificio 1 al 100 % (150 m2, `nomina.tests.utiles`): 8,836.605 a salario base.
GANADO = D("8836.61")
A_SALARIO_REAL = D("12000")
DIFERENCIA = D("978817.71")  # se pinta con el signo menos (U+2212) delante del «$»
MENOS = "\N{MINUS SIGN}"
# Las dos categorías sin salario de `publicar_sin_el_peon_ni_el_fierrero`, como se nombran.
FIERRERO_Y_PEON = "«Fierrero» (MO-FIE) y «Peón» (MO-PEON)"


@pytest.fixture
def g():
    return arboleda(contenido=muros_del_edificio_1_de(150))


@pytest.fixture
def rh(g):
    usuario = crear_usuario("recursos-humanos")
    asignar(usuario, "recursos-humanos", g.obra)
    return usuario


@pytest.fixture
def chuy(g, rh, time_machine, archivos_en_memoria):
    """Chuy Ibarra subió los Muros del Edificio 1 al 100 % en S y se le pagaron 987,654.32."""
    return _chuy_con_pago(archivos_en_memoria, g, rh, time_machine, PAGADO)


def _chuy_con_pago(archivos_en_memoria, g, rh, time_machine, pagado):
    """Chuy Ibarra sube los Muros del Edificio 1 al 100 % en S (8,836.61 ganado a salario
    base, 12,000 a salario real) y la nómina de esa semana le paga `pagado`."""
    chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    el_dia(time_machine, S + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=chuy)
    el_dia(time_machine, EN_CURSO + datetime.timedelta(days=1))
    semanal.guardar(rh, g.obra, semanas.de(g.obra, S), {chuy: pagado})
    return chuy


def _url(obra, semana=None) -> str:
    url = reverse("nomina:comparacion", args=[obra.pk])
    return f"{url}?semana={semana.isoformat()}" if semana else url


def _elegida(html: str) -> str:
    """El día de inicio de la semana que se ve en el celular."""
    (inicio,) = re.findall(
        r'class="comparacion__semana comparacion__semana--elegida"[^>]*data-semana="([\d-]+)"', html
    )
    return inicio


def _de_la_semana(html: str, maistro) -> str:
    """El renglón del maistro en la tabla de la semana S (no en el acumulado ni en los totales,
    que con una sola semana repiten sus cifras)."""
    return elemento(
        elemento(html, f"[data-semana={S.isoformat()}]"), f"[data-maistro={maistro.pk}]"
    )


def _diferencias(html: str, nombre: str) -> list[str]:
    """Lo que dice la celda de la diferencia en cada renglón de `nombre`, en orden."""
    return re.findall(
        rf'<td class="comparacion__maistro">{re.escape(nombre)}</td>'
        r'(?:(?!</tr>).)*?data-etiqueta="Ganado menos pagado">(.*?)</td>',
        html,
        re.DOTALL,
    )


def test_quien_ve_costos_ve_lo_pagado_el_ganado_y_la_diferencia_de_cada_semana(client, g, chuy):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    de_la_semana = _de_la_semana(html, chuy)
    assert "Chuy Ibarra" in de_la_semana
    assert muestra_monto(de_la_semana, PAGADO)
    assert muestra_monto(de_la_semana, GANADO)
    assert muestra_monto(de_la_semana, DIFERENCIA)
    # Se le pagó más de lo que ganó: en el acumulado y en la semana S.
    assert _diferencias(html, "Chuy Ibarra") == [f"{MENOS}$978,817.71"] * 2
    assert "Semana del 12/10/2026" in html and "Semana del 19/10/2026" in html
    assert "<script>" not in html


def test_la_columna_de_la_diferencia_dice_que_se_resta(client, g, chuy):
    """Aquí el negativo es lo pagado de más, y en el reporte de costo lo gastado de menos: cada
    columna dice su resta, en la tabla y en la tarjeta del celular."""
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    encabezados = re.findall(r"<th[^>]*>([^<]*)</th>", html)
    assert encabezados.count("Ganado menos pagado") == encabezados.count("Pagado") > 1
    assert "Diferencia" not in encabezados
    renglon = _de_la_semana(html, chuy)
    assert re.findall(r'data-etiqueta="([^"]*)"', renglon)[-1] == "Ganado menos pagado"


def test_al_lado_del_ganado_va_el_de_salario_real_que_no_entra_en_la_diferencia(client, g, chuy):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    de_la_semana = _de_la_semana(html, chuy)
    assert elemento(de_la_semana, "[data-ganado]").endswith("$8,836.61</td>")
    assert elemento(de_la_semana, "[data-a-salario-real]").endswith("$12,000.00</td>")
    total = elemento(elemento(html, "[data-acumulado]"), "[data-renglon=total-de-la-obra]")
    assert elemento(total, "[data-a-salario-real]").endswith("$12,000.00</td>")
    # La diferencia, contra el de salario base (con el de salario real serían 975,654.32).
    assert _diferencias(html, "Chuy Ibarra") == [f"{MENOS}$978,817.71"] * 2
    assert "data-sin-salario-base" not in html


def test_a_la_cuadrilla_que_cobra_lo_que_valio_su_avance_le_sale_diferencia_cero(
    client, g, rh, time_machine, archivos_en_memoria
):
    _chuy_con_pago(archivos_en_memoria, g, rh, time_machine, GANADO)
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert _diferencias(html, "Chuy Ibarra") == ["$0.00"] * 2


def test_si_ganaron_mas_de_lo_pagado_la_diferencia_va_con_mas(
    client, g, rh, time_machine, archivos_en_memoria
):
    _chuy_con_pago(archivos_en_memoria, g, rh, time_machine, D("8000"))  # contra 8,836.61
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert _diferencias(html, "Chuy Ibarra") == ["+$836.61"] * 2


def test_con_un_presupuesto_sin_salarios_todo_va_a_salario_real_y_se_dice_cual_falta(
    client, g, rh, time_machine, archivos_en_memoria
):
    publicar_sintetico(g.obra, de_otro_archivo("Urbanización Norte", mano_de_obra=[]))
    chuy = _chuy_con_pago(archivos_en_memoria, g, rh, time_machine, PAGADO)
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    aviso = elemento(html, "[data-sin-salario-base]")
    assert "«Urbanización Norte»" in aviso
    assert g.presupuesto.nombre not in aviso  # el que sí trae salarios no falta
    assert "salario real" in aviso
    de_la_semana = _de_la_semana(html, chuy)
    assert elemento(de_la_semana, "[data-ganado]").endswith("$12,000.00</td>")
    assert _diferencias(html, "Chuy Ibarra") == [f"{MENOS}$975,654.32"] * 2
    assert "data-a-salario-real" not in html
    # Quien no ve costos no ve el ganado: tampoco el aviso.
    client.force_login(rh)
    html = client.get(_url(g.obra)).text
    assert muestra_monto(html, PAGADO)
    assert "data-sin-salario-base" not in html


def test_el_aviso_dice_de_cada_presupuesto_por_que_le_falta_el_salario_base(
    client, g, rh, time_machine, archivos_en_memoria
):
    """Spec #566: uno publicado antes de que el importador leyera salarios y otro al que le falta
    en Opus el del peón, junto al de Arboleda, que los trae todos."""
    publicar_sin_salarios(g.obra, "Urbanización Norte")
    publicar_sin_el_peon(g.obra, "Cumbres")
    _chuy_con_pago(archivos_en_memoria, g, rh, time_machine, PAGADO)
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    aviso = texto(elemento(html, "[data-sin-salario-base]"))
    assert aviso.startswith("El valor ganado va a salario real")
    norte, cumbres = sorted(aviso.split(":", 1)[1].split(";"), key=lambda c: "Cumbres" in c)
    assert "«Urbanización Norte» se publicó antes de que el importador leyera salarios" in norte
    assert "importador de hoy" in norte
    assert "Peón" not in norte
    assert "Opus" not in norte
    assert (
        "a «Cumbres» le falta en Opus el salario base de «Peón» (MO-PEON) (hay que capturarlo "
        "en Opus, generar el archivo otra vez y publicar otra versión)" in cumbres
    )
    assert "importador" not in cumbres
    assert g.presupuesto.nombre not in aviso  # el que trae todos los salarios no falta
    encabezados = {texto(e) for e in elementos(html, "[data-encabezado-de-ganado]")}
    assert encabezados == {"Ganado a salario real"}
    assert "Ganado a salario base" not in html
    # Quien no ve costos no ve el aviso; lo pagado, sí.
    client.force_login(rh)
    html = client.get(_url(g.obra)).text
    assert muestra_monto(html, PAGADO)
    assert "data-sin-salario-base" not in html


def test_recursos_humanos_ve_lo_pagado_sin_el_ganado_ni_la_diferencia(
    client, g, rh, chuy, archivos_en_memoria
):
    # Avance capturado antes del corte 7, sin maistro: dirección lo ve como «Sin maistro».
    antes_del_corte_7(
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 25, maistro=chuy)
    )
    client.force_login(g.direccion)
    assert "Sin maistro" in client.get(_url(g.obra)).text
    client.force_login(rh)

    html = client.get(_url(g.obra)).text

    assert muestra_monto(html, PAGADO)
    assert not muestra_monto(html, GANADO)
    assert not muestra_monto(html, A_SALARIO_REAL)
    assert not muestra_monto(html, DIFERENCIA)
    assert 'data-etiqueta="Ganado"' not in html
    assert "data-a-salario-real" not in html
    assert "Sin maistro" not in html


def test_sin_ver_costos_el_ganado_y_la_diferencia_no_llegan_a_la_plantilla(
    client, g, rh, chuy, archivos_en_memoria
):
    antes_del_corte_7(
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 25, maistro=chuy)
    )
    client.force_login(rh)

    de_la_obra = client.get(_url(g.obra)).context["comparacion"]

    renglones = [
        *(r for s in de_la_obra.semanas for r in [*s.renglones, s.total]),
        *de_la_obra.acumulado,
        de_la_obra.previa,
        de_la_obra.total,
    ]
    assert PAGADO in [r.pagado for r in renglones]
    assert {(r.ganado, r.diferencia, r.a_salario_real) for r in renglones} == {(None, None, None)}
    assert all(r.maistro for s in de_la_obra.semanas for r in s.renglones)  # ni lo «sin maistro»


def test_en_el_celular_se_ve_una_semana_a_la_vez_por_omision_la_en_curso(client, g, chuy):
    client.force_login(g.direccion)

    assert _elegida(client.get(_url(g.obra)).text) == EN_CURSO.isoformat()
    html = client.get(_url(g.obra, S)).text
    assert _elegida(html) == S.isoformat()
    assert f'href="{_url(g.obra, EN_CURSO)}"' in html  # a la semana siguiente
    assert client.get(_url(g.obra, datetime.date(2026, 10, 13))).status_code == 404
    assert client.get(_url(g.obra, datetime.date(2026, 10, 26))).status_code == 404
    assert client.get(_url(g.obra, datetime.date(2026, 10, 5))).status_code == 404


def test_una_semana_con_avance_y_sin_nomina_muestra_el_pagado_vacio_sin_aviso(
    client, g, time_machine, archivos_en_memoria
):
    chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    el_dia(time_machine, S + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=chuy)
    el_dia(time_machine, EN_CURSO + datetime.timedelta(days=1))
    client.force_login(g.direccion)

    html = client.get(_url(g.obra, S)).text

    de_la_semana = _de_la_semana(html, chuy)
    assert muestra_monto(de_la_semana, GANADO)
    assert "Sin capturar" in de_la_semana
    assert 'class="mensaje' not in html


def _destajo_de_muros(g, *partidas):
    """Un destajo de «Muros» en esas partidas, autorizado hoy por dirección."""
    control = get_user_model().objects.get(username="control")
    muros = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Muros")
    elegido = contrato(g.obra, control, tipo="destajo")
    contratos.editar(
        elegido.creado_por, elegido, contratos.Entra(muros.clave, list(partidas), D("1500"))
    )
    return autorizado(elegido, control, g.direccion)


def _ganado_del_acumulado(html: str, renglon: str) -> str:
    """La celda del ganado del renglón (`sin-maistro`, `total-de-la-obra` o `maistro=<pk>`) en
    el acumulado de la obra."""
    marca = f"[data-{renglon}]" if renglon.startswith("maistro=") else f"[data-renglon={renglon}]"
    return elemento(elemento(elemento(html, "[data-acumulado]"), marca), "[data-etiqueta=Ganado]")


def test_lo_que_subio_un_contratista_no_pasa_a_sin_maistro_si_un_cambio_le_quita_la_partida(
    client, g, time_machine, archivos_en_memoria
):
    """El destajo sube «Muros» del Edificio 2 (2,356.428 de mano de obra a salario base) de 0 a
    50 y un cambio autorizado la saca de su alcance sin que nadie la tome; luego Chuy la sube a
    100 (1,178.214). También sube los Muros del Edificio 1 al 25 %, que siguen siendo suyos. Lo
    «sin maistro» es solo lo de antes del corte 7: los Muros del Edificio 3 al 25 % (589.107)."""
    chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    muros_1, muros_2 = g.muros(1), g.muros(2)
    el_dia(time_machine, S + datetime.timedelta(days=1))
    antes_del_corte_7(
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 25, maistro=chuy)
    )
    destajo = _destajo_de_muros(g, muros_1, muros_2)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros_1], 25)  # del destajo
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros_2], 50)  # del destajo
    el_dia(time_machine, S + datetime.timedelta(days=3))
    control = get_user_model().objects.get(username="control")
    sale = contratos.proponer_cambio(
        control, destajo, "Muros 2 lo termina la cuadrilla.", contratos.Sale([muros_2])
    )
    contratos.autorizar_cambio(g.direccion, sale)
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert "$589.11" in _ganado_del_acumulado(html, "sin-maistro")
    assert "$589.11" in _ganado_del_acumulado(html, "total-de-la-obra")

    el_dia(time_machine, EN_CURSO + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros_2], 100, maistro=chuy)

    html = client.get(_url(g.obra)).text

    assert "$1,178.21" in _ganado_del_acumulado(html, f"maistro={chuy.pk}")
    assert "$589.11" in _ganado_del_acumulado(html, "sin-maistro")
    assert "$1,767.32" in _ganado_del_acumulado(html, "total-de-la-obra")


def test_sin_nomina_ni_avance_con_maistro_lo_dice(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert "Aún no hay nómina semanal ni avance capturado con maistro" in html


# ADR 0004: sin «ver la nómina» no se entra.


@pytest.mark.parametrize("clave", ["residente", "compras", "almacenista", None])
def test_sin_ver_la_nomina_no_se_entra(client, g, clave):
    usuario = crear_usuario("sin-nomina")
    if clave:
        asignar(usuario, clave, g.obra)
    client.force_login(usuario)

    assert client.get(_url(g.obra)).status_code == 403


def test_el_aviso_nombra_en_plural_a_las_categorias_sin_salario_de_un_presupuesto(
    client, g, rh, time_machine, archivos_en_memoria
):
    """Spec #566: a «Cumbres» le faltan en Opus los salarios del peón y del fierrero, y sí guardó
    el del albañil."""
    publicar_sin_el_peon_ni_el_fierrero(g.obra, "Cumbres")
    _chuy_con_pago(archivos_en_memoria, g, rh, time_machine, PAGADO)
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    aviso = texto(elemento(html, "[data-sin-salario-base]"))
    assert aviso.endswith(
        f": a «Cumbres» le falta en Opus el salario base de {FIERRERO_Y_PEON} (hay que "
        "capturarlos en Opus, generar el archivo otra vez y publicar otra versión)."
    )
    assert "Albañil" not in aviso


def test_el_aviso_nombra_los_presupuestos_sin_salario_base_en_el_orden_comun(
    client, g, rh, time_machine, archivos_en_memoria
):
    """Spec #572: tres presupuestos publicados sin salarios, junto al de Arboleda, que los trae;
    el aviso los nombra con la vivienda primero y en orden natural."""
    de_los_cuatro_presupuestos(g.obra, "Prototipo 10", "Accesos", "Prototipo 2", mano_de_obra=[])
    _chuy_con_pago(archivos_en_memoria, g, rh, time_machine, PAGADO)
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    aviso = texto(elemento(html, "[data-sin-salario-base]"))
    nombrados = re.findall(r"«(Prototipo 2|Prototipo 10|Accesos)»", aviso)
    assert nombrados == ["Prototipo 2", "Prototipo 10", "Accesos"]
    assert g.presupuesto.nombre not in aviso  # el que trae todos los salarios no falta
