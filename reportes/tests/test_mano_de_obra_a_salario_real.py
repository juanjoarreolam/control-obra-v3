"""El reporte de costo no cambia con el salario base (#524, enmienda del 12 nov al ADR 0015): su
mano de obra sigue a salario real, como el presupuesto de Opus, y conserva su nota, aunque la
versión vigente traiga el salario base y la nómina compare con él. Su memo se coteja con la
columna «A salario real» de Pagado contra ganado (#792, E12): sin filtros y a hoy cuentan los
mismos cambios de paso, salvo centavos; a una fecha pasada, cada pantalla con su fecha.

El sintético de cuadrilla dispareja (`con_jornales_distintos`): por edificio, «Muros» lleva 3,200
de mano de obra a salario real y 2,356.428 a salario base; «Cimentación», 960.032 y
706.95196428.
"""

import datetime
import io
from decimal import Decimal as D

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from avance import saldo_inicial
from compras.tests.utiles import arboleda
from nomina import comparacion
from nomina.tests.utiles import antes_del_corte_7
from obras.tests.utiles import crear_maistro
from presupuesto.tests.utiles import con_jornales_distintos
from reportes import costo
from reportes.tests.test_costo import _control, _destajo_de_muros_del_edificio_2
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

HOY = datetime.date(2026, 10, 20)


def _el_dia(time_machine, dia: datetime.date) -> None:
    time_machine.move_to(
        datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC), tick=False
    )


@pytest.fixture
def g(time_machine, archivos_en_memoria):
    """La obra de cuadrilla dispareja, con un maistro que subió «Muros» del Edificio 2 a 50."""
    g = arboleda(contenido=con_jornales_distintos())
    _el_dia(time_machine, datetime.date(2026, 10, 13))
    g.chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 50, maistro=g.chuy)
    _el_dia(time_machine, HOY)
    return g


def test_la_mano_de_obra_del_reporte_sigue_a_salario_real_con_su_nota(client, g):

    de_la_obra = costo.de_la_obra(g.obra, HOY, con_bolsa=True)
    por_partida = costo.por_partida(g.obra, HOY, lote=g.muros(2).lote, con_bolsa=True)

    # Tres edificios: 3 × (3,200 + 960.032). A salario base serían 9,190.13989284.
    (mano_de_obra,) = [r for r in de_la_obra.por_tipo if r.nombre == "Mano de obra"]
    assert mano_de_obra.presupuesto == D("12480.096")
    # El memo de Muros 2: la mitad de 3,200 (a salario base, 1,178.214).
    (muros_2,) = [r for r in por_partida.partidas if r.nombre == "Muros · Entrega de Edificio 2"]
    assert muros_2.mano_de_obra == D("1600")
    client.force_login(g.direccion)
    html = client.get(reverse("reportes:obra", args=[g.obra.pk])).text
    assert "el real es la nómina más las cuotas de mano de obra" in elemento(html, "#contenido")
    # Control: la nómina de la misma obra compara contra el ganado a salario base.
    assert comparacion.de_la_obra(g.obra, HOY).total.ganado == D("1178.21")


MUROS_2 = "Muros · Entrega de Edificio 2"
# La oración con que la nota dice cómo se coteja con Pagado contra ganado (#792, E12).
COTEJO = (
    "Sin filtros y con «Acumulado al» de hoy, el total coincide con el de allá salvo centavos: "
    "allá se redondea por semana y maistro."
)


def _mano_de_obra_de_muros_2(pagina: str) -> str:
    (fila,) = [f for f in elementos(pagina, "[data-fila-de-partida]") if MUROS_2 in f]
    return elemento(fila, '[data-etiqueta="Mano de obra ganada"]')


def test_la_nota_del_memo_dice_que_va_a_salario_real_y_con_que_columna_se_compara(client, g):
    client.force_login(g.direccion)

    pagina = client.get(reverse("reportes:partidas", args=[g.obra.pk])).text

    nota = texto(elemento(pagina, "[data-nota-de-mano-de-obra]"))
    assert "a salario real" in nota
    assert "Pagado contra ganado se compara con la columna «A salario real»" in nota
    assert "se compara con la columna «A salario real», no con «Ganado a salario base»" in nota
    assert "Es memo: no se suma al ganado ni al real" in nota
    assert COTEJO in nota
    assert _mano_de_obra_de_muros_2(pagina).endswith("$1,600.00</td>")


def test_la_columna_que_nombra_la_nota_es_la_que_cuadra_con_el_memo(client, g):
    client.force_login(g.direccion)

    pagina = client.get(reverse("nomina:comparacion", args=[g.obra.pk])).text
    del_reporte = client.get(reverse("reportes:partidas", args=[g.obra.pk])).text

    acumulado = elemento(pagina, "[data-acumulado]")
    de_ganado = texto(elemento(acumulado, "[data-encabezado-de-ganado]"))
    a_salario_real = texto(elemento(acumulado, "[data-encabezado-a-salario-real]"))
    assert (de_ganado, a_salario_real) == ("Ganado a salario base", "A salario real")
    # La nota las nombra como se llaman en la pantalla de la nómina.
    nota = texto(elemento(del_reporte, "[data-nota-de-mano-de-obra]"))
    assert f"se compara con la columna «{a_salario_real}», no con «{de_ganado}»" in nota
    chuy = elemento(acumulado, f"[data-maistro={g.chuy.pk}]")
    assert texto(elemento(chuy, "[data-a-salario-real]")) == "$1,600.00"
    assert texto(elemento(chuy, "[data-ganado]")) == "$1,178.21"


def test_el_excel_por_partida_trae_la_nota_del_memo_de_la_pantalla(client, g):
    client.force_login(g.direccion)

    pagina = client.get(reverse("reportes:partidas", args=[g.obra.pk])).text
    respuesta = client.get(reverse("reportes:partidas_excel", args=[g.obra.pk]))

    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    filas = [tuple(f) for f in hoja.iter_rows(values_only=True)]
    columna = filas[0].index("Mano de obra ganada")
    (muros_2,) = [f for f in filas if f[0] == MUROS_2]
    assert muros_2[columna] == 1600
    de_la_pantalla = texto(elemento(pagina, "[data-nota-de-mano-de-obra]"))
    notas_al_pie = [f[1] for f in filas if f[0] == "Nota"]
    (memo,) = [n for n in notas_al_pie if n.startswith("Mano de obra ganada:")]
    assert de_la_pantalla == memo
    assert COTEJO in memo


# El cotejo con Pagado contra ganado (#792, E12). La fecha de corte es el lunes 05/10: el saldo
# inicial deja Muros de los Edificios 1 y 2 al 50 %. Chuy sube Cimentación del Edificio 1 al 50 %
# el martes 06/10 y la del Edificio 2 el martes 13/10 (480.016 cada semana: allá, 480.02); una
# captura sin maistro ni marca sube Muros del Edificio 3 al 25 % el miércoles 07/10. Un destajo
# toma Muros del Edificio 2 el miércoles 14/10 y su contratista la sube al 75 % el jueves 15/10.

CORTE = datetime.date(2026, 10, 5)
MARTES_13 = datetime.date(2026, 10, 13)
MUROS_1 = "Muros · Entrega de Edificio 1"
MUROS_3 = "Muros · Entrega de Edificio 3"


def _cotejo(time_machine, archivos_en_memoria, *, con_las_cimentaciones=True):
    g = arboleda(contenido=con_jornales_distintos())
    g.obra.fecha_de_corte = CORTE
    g.obra.save(update_fields=["fecha_de_corte"])
    _el_dia(time_machine, CORTE)
    control = _control(g)
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 50})
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50})
    saldo_inicial.cerrar(control, g.obra)
    g.chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")

    def capturar(dia, partida, paso, **opciones):
        _el_dia(time_machine, dia)
        return capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [partida], paso, **opciones
        )

    if con_las_cimentaciones:
        capturar(datetime.date(2026, 10, 6), g.cimentacion(1), 50, maistro=g.chuy)
    antes_del_corte_7(capturar(datetime.date(2026, 10, 7), g.muros(3), 25, maistro=g.chuy))
    if con_las_cimentaciones:
        capturar(MARTES_13, g.cimentacion(2), 50, maistro=g.chuy)
    _el_dia(time_machine, datetime.date(2026, 10, 14))
    _destajo_de_muros_del_edificio_2(g)
    capturar(datetime.date(2026, 10, 15), g.muros(2), 75)  # del destajo
    _el_dia(time_machine, HOY)
    return g


@pytest.fixture
def cotejo(time_machine, archivos_en_memoria):
    return _cotejo(time_machine, archivos_en_memoria)


def _del_reporte(client, g, al=None) -> str:
    url = reverse("reportes:partidas", args=[g.obra.pk])
    return client.get(f"{url}?al={al.isoformat()}" if al else url).text


def _de_pagado_contra_ganado(client, g) -> str:
    return client.get(reverse("nomina:comparacion", args=[g.obra.pk])).text


def _memo(pagina: str, partida: str | None = None) -> str:
    """Lo que dice la celda del memo en la fila de `partida`, o en la del total sin ella."""
    if partida is None:
        fila = elemento(pagina, "[data-total]")
    else:
        (fila,) = [
            f
            for f in elementos(pagina, "[data-fila-de-partida]")
            if texto(elemento(f, "[data-nombre-de-la-partida]")) == partida
        ]
    return texto(elemento(fila, '[data-etiqueta="Mano de obra ganada"]'))


def _a_salario_real(pagina: str, renglon: str) -> str:
    """Lo que dice «A salario real» en el renglón del acumulado (`total-de-la-obra`,
    `sin-maistro` o `previa`, el de la nómina previa contra el saldo inicial)."""
    acumulado = elemento(pagina, "[data-acumulado]")
    return texto(
        elemento(elemento(acumulado, f"[data-renglon={renglon}]"), "[data-a-salario-real]")
    )


def test_sin_filtros_y_a_hoy_el_memo_y_pagado_contra_ganado_difieren_solo_en_centavos(
    client, cotejo
):
    client.force_login(cotejo.direccion)

    del_reporte = _del_reporte(client, cotejo)
    de_la_nomina = _de_pagado_contra_ganado(client, cotejo)

    # 1,600 + 800 + 2 × 480.016; allá, 1,600 + 800 + 2 × 480.02.
    assert _memo(del_reporte) == "$3,360.03"
    assert _a_salario_real(de_la_nomina, "total-de-la-obra") == "$3,360.04"


def test_sin_las_dos_cimentaciones_el_memo_y_pagado_contra_ganado_dicen_lo_mismo(
    client, time_machine, archivos_en_memoria
):
    g = _cotejo(time_machine, archivos_en_memoria, con_las_cimentaciones=False)
    client.force_login(g.direccion)

    assert _memo(_del_reporte(client, g)) == "$2,400.00"
    assert _a_salario_real(_de_pagado_contra_ganado(client, g), "total-de-la-obra") == "$2,400.00"


def test_el_saldo_propio_cuenta_en_el_memo_y_en_el_saldo_inicial_de_la_nomina(client, cotejo):
    client.force_login(cotejo.direccion)

    assert _memo(_del_reporte(client, cotejo), MUROS_1) == "$1,600.00"
    assert _a_salario_real(_de_pagado_contra_ganado(client, cotejo), "previa") == "$1,600.00"


def test_lo_sin_maistro_ni_marca_cuenta_en_el_memo_y_en_lo_sin_maistro(client, cotejo):
    client.force_login(cotejo.direccion)

    assert _memo(_del_reporte(client, cotejo), MUROS_3) == "$800.00"
    assert _a_salario_real(_de_pagado_contra_ganado(client, cotejo), "sin-maistro") == "$800.00"


def test_lo_del_destajo_no_cuenta_ni_en_el_memo_ni_en_pagado_contra_ganado(client, cotejo):
    """Muros del Edificio 2: su saldo (1,600) y lo que subió el contratista (800)."""
    client.force_login(cotejo.direccion)

    del_reporte = _del_reporte(client, cotejo)
    de_la_nomina = _de_pagado_contra_ganado(client, cotejo)

    assert _memo(del_reporte, MUROS_2) == ""
    # El saldo inicial de allá es solo el de Muros del Edificio 1: el control, que sí sale en
    # las dos.
    assert _a_salario_real(de_la_nomina, "previa") == "$1,600.00"
    assert _memo(del_reporte, MUROS_1) == "$1,600.00"
    # Y lo del contratista no está en ningún renglón: el total es el del saldo propio, lo sin
    # maistro y lo de Chuy.
    chuy = elemento(elemento(de_la_nomina, "[data-acumulado]"), f"[data-maistro={cotejo.chuy.pk}]")
    assert texto(elemento(chuy, "[data-a-salario-real]")) == "$960.04"
    assert _a_salario_real(de_la_nomina, "total-de-la-obra") == "$3,360.04"


def test_a_una_fecha_pasada_el_memo_cuenta_el_saldo_de_lo_que_despues_tomo_el_destajo(
    client, cotejo
):
    """El martes 13/10 Muros del Edificio 2 aún no era del destajo; Pagado contra ganado no tiene
    fecha: lo cuenta como hoy, del contratista."""
    client.force_login(cotejo.direccion)

    assert _memo(_del_reporte(client, cotejo, MARTES_13), MUROS_2) == "$1,600.00"
    assert _a_salario_real(_de_pagado_contra_ganado(client, cotejo), "previa") == "$1,600.00"
    # Control: a hoy, vacío.
    assert _memo(_del_reporte(client, cotejo, HOY), MUROS_2) == ""
