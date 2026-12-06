"""Valor ganado de mano de obra por semana de la obra y maistro (#235, ADR 0015 y su enmienda
del 12 nov, #524): el importe de mano de obra de la partida en su lote, a salario base y a salario
real, × el incremento de paso de cada captura con la versión vigente al consultar; nada se
guarda. Las cifras a salario base de `nomina.tests.utiles`."""

import datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from avance import capturas, saldo_inicial
from avance.tests.utiles import alcance_falso, edificio_1_con_diez
from compras.tests.utiles import arboleda
from nomina import valor_ganado
from nomina.tests.utiles import (
    antes_del_corte_7,
    dar_a_un_contratista,
    el_dia,
    muros_del_edificio_1_de,
    muros_del_edificio_1_de_2345_60_y_2600,
)
from obras.tests.utiles import asignar, crear_maistro, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    de_un_tercer_archivo,
    muros_del_3_en_el_edificio_4,
    publicar_sin_el_peon,
    publicar_sintetico,
    recursos_con,
)
from programa import semanas
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

# La obra empieza la semana en lunes: S es la del lunes 12/10; la siguiente, la del 19 (la en
# curso: hoy es el martes 20/10).
S = datetime.date(2026, 10, 12)
LUNES_ANTERIOR = datetime.date(2026, 10, 5)
MARTES, JUEVES = datetime.date(2026, 10, 13), datetime.date(2026, 10, 15)
MARTES_SIGUIENTE = datetime.date(2026, 10, 20)
TREINTA = tuple(f"Acabado {n}" for n in range(1, 31))


@pytest.fixture
def g():
    # Muros del Edificio 1 (100 m2): 5,891.07 de mano de obra a salario base y 8,000 a salario
    # real; los de los otros edificios (40 m2), 2,356.428 y 3,200.
    return arboleda(contenido=muros_del_edificio_1_de(100))


@pytest.fixture
def a(g):
    return crear_maistro(g.obra, nombre="Chuy Ibarra")


@pytest.fixture
def b(g):
    return crear_maistro(g.obra, nombre="Pedro Soto")


def _ganado(obra, inicio: datetime.date) -> dict:
    """El valor ganado a salario base de la semana que empieza ese día, por nombre del maistro
    (None, «sin maistro»)."""
    semana = semanas.de(obra, inicio)
    return {
        (m.nombre if m else None): importe.a_salario_base
        for m, importe in valor_ganado.de_la_semana(obra, semana).items()
    }


def _las_dos(ganado, obra, inicio: datetime.date) -> dict:
    """De la semana que empieza ese día, (a salario base, a salario real) por nombre del
    maistro."""
    return {
        (m.nombre if m else None): (importe.a_salario_base, importe.a_salario_real)
        for m, importe in ganado.de(semanas.de(obra, inicio)).items()
    }


def test_cada_semana_y_maistro_gana_a_salario_base_y_al_lado_a_salario_real(
    g, a, b, time_machine, archivos_en_memoria
):
    # Muros del Edificio 1, de cuadrilla dispareja: 5,891.07 a salario base y 8,000 a salario
    # real. Chuy la sube del 0 al 25 la semana anterior y Pedro, del 25 al 100 en S.
    el_dia(time_machine, LUNES_ANTERIOR + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=a)
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 100, maistro=b)

    ganado = valor_ganado.de_la_obra(g.obra)

    assert ganado.sin_salario_base == {}
    # 1,472.7675 y 4,418.3025 en centavos.
    assert _las_dos(ganado, g.obra, LUNES_ANTERIOR) == {"Chuy Ibarra": (D("1472.77"), D("2000"))}
    assert _las_dos(ganado, g.obra, S) == {"Pedro Soto": (D("4418.30"), D("6000"))}


def test_si_una_version_vigente_de_la_obra_no_trae_salarios_no_hay_cifra_a_salario_base(
    g, a, time_machine, archivos_en_memoria
):
    # La urbanización no trae salarios: aunque no tenga avance, ninguna partida de la obra lleva
    # cifra a salario base, para no mezclar las dos bases.
    urbanizacion = publicar_sintetico(g.obra, de_otro_archivo(mano_de_obra=[])).presupuesto
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=a)

    ganado = valor_ganado.de_la_obra(g.obra)

    assert list(ganado.sin_salario_base) == [urbanizacion]
    assert _las_dos(ganado, g.obra, S) == {"Chuy Ibarra": (None, D("4000"))}
    assert ganado.del_saldo_inicial == valor_ganado.Ganado(None, D("0"))  # sin saldo inicial


def test_si_a_una_version_vigente_solo_le_falta_el_salario_del_peon_toda_la_obra_va_a_salario_real(
    g, a, time_machine, archivos_en_memoria
):
    # A la urbanización solo le falta el peón en Opus: con eso basta.
    urbanizacion = publicar_sin_el_peon(g.obra).presupuesto
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=a)

    ganado = valor_ganado.de_la_obra(g.obra)

    assert list(ganado.sin_salario_base) == [urbanizacion]
    assert _las_dos(ganado, g.obra, S) == {"Chuy Ibarra": (None, D("4000"))}


def test_mas_presupuestos_vigentes_solo_suman_las_consultas_de_sus_partidas(
    g, a, time_machine, archivos_en_memoria
):
    # Saber si a cada presupuesto le falta un salario no lo explota: dos presupuestos más, con
    # mano de obra y sin partidas de control, solo cuestan listar sus partidas.
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=a)
    with CaptureQueriesContext(connection) as con_uno:
        antes = valor_ganado.de_la_obra(g.obra)
    otros = [
        publicar_sintetico(g.obra, de_otro_archivo("Urbanización Norte")).presupuesto,
        publicar_sintetico(g.obra, de_un_tercer_archivo("Cumbres")).presupuesto,
    ]
    sus_partidas = 0
    for presupuesto in otros:
        with CaptureQueriesContext(connection) as partidas:
            assert vigente.partidas(presupuesto) == []
        sus_partidas += len(partidas)

    with CaptureQueriesContext(connection) as con_tres:
        despues = valor_ganado.de_la_obra(g.obra)

    assert len(con_tres) - len(con_uno) == sus_partidas
    # Control: los tres son vigentes y las cifras no cambian.
    assert len(vigente.presupuestos(g.obra)) == 3
    assert despues.sin_salario_base == antes.sin_salario_base == {}
    assert _las_dos(despues, g.obra, S) == {"Chuy Ibarra": (D("2945.54"), D("4000"))}


def test_un_presupuesto_sin_mano_de_obra_no_es_uno_sin_salarios(
    g, a, time_machine, archivos_en_memoria
):
    # La urbanización no trae salarios, pero tampoco mano de obra: su albañil y su peón son
    # materiales (otras claves, para no cambiar los insumos de la obra).
    sin_mano_de_obra = [
        {**r, "Clave": f"MAT-{r['RecursoId']}", "TipoRecurso": 1}
        if r["RecursoId"] in (201, 202)
        else r
        for r in opus_sintetico.recursos()
    ]
    publicar_sintetico(g.obra, de_otro_archivo(recursos=sin_mano_de_obra, mano_de_obra=[]))
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=a)

    ganado = valor_ganado.de_la_obra(g.obra)

    assert ganado.sin_salario_base == {}
    assert _las_dos(ganado, g.obra, S) == {"Chuy Ibarra": (D("2945.54"), D("4000"))}


def test_el_incremento_de_paso_gana_y_bajar_resta_al_maistro_que_captura(
    g, a, b, time_machine, archivos_en_memoria
):
    muros = g.muros(1)
    el_dia(time_machine, LUNES_ANTERIOR + datetime.timedelta(days=1))
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=a)
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=a)
    # Del 25 al 75 % de 5,891.07: 2,945.535.
    assert _ganado(g.obra, S) == {"Chuy Ibarra": D("2945.54")}

    el_dia(time_machine, JUEVES)
    capturas.capturar(g.residente, g.obra, [muros], 50, maistro=a, motivo="Se demolió")
    assert _ganado(g.obra, S) == {"Chuy Ibarra": D("1472.77")}  # 25 %: 1,472.7675

    el_dia(time_machine, MARTES_SIGUIENTE)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 100, maistro=b)
    assert _ganado(g.obra, S) == {"Chuy Ibarra": D("1472.77")}
    assert _ganado(g.obra, MARTES_SIGUIENTE) == {"Pedro Soto": D("2945.54")}
    assert _ganado(g.obra, LUNES_ANTERIOR) == {"Chuy Ibarra": D("1472.77")}


def test_solo_suma_la_mano_de_obra_sin_lo_que_va_en_porcentaje(time_machine, archivos_en_memoria):
    # La herramienta menor (96 en los Muros de cada edificio) va en `(%)mo`: aunque sea de tipo
    # mano de obra no suma, ni le falta salario base. Tampoco el cemento, la arena ni la
    # revolvedora (4,536 la partida). En el sintético de siempre: 40 × 58.759 = 2,350.36.
    g = arboleda(contenido=archivo_sintetico(recursos=recursos_con("HE-MEN", TipoRecurso=2)))
    a = crear_maistro(g.obra, nombre="Chuy Ibarra")
    el_dia(time_machine, MARTES)

    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 100, maistro=a)

    assert _ganado(g.obra, S) == {"Chuy Ibarra": D("2350.36")}


def test_en_urbanizacion_la_partida_suma_sin_lote(time_machine, archivos_en_memoria):
    g = arboleda(nivel_de_lotificacion=None)  # sin lotes: los edificios son partidas
    a = crear_maistro(g.obra, nombre="Chuy Ibarra")
    edificio = next(
        p for p in vigente.partidas(g.presupuesto) if p.renglon.descripcion.endswith("Edificio 1")
    )
    el_dia(time_machine, MARTES)

    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [edificio], 50, maistro=a)

    # Muros (2,350.36) y Cimentación (705.1315036) del edificio, a la mitad: 1,527.7457518.
    assert _ganado(g.obra, S) == {"Chuy Ibarra": D("1527.75")}


def test_lo_capturado_antes_del_corte_7_cuenta_sin_maistro_y_lo_de_un_contratista_en_ningun_lado(
    g, a, time_machine, archivos_en_memoria
):
    el_dia(time_machine, MARTES)
    with alcance_falso() as alcance:
        dar_a_un_contratista(alcance, g.muros(3))
        antes_del_corte_7(
            capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 25, maistro=a)
        )
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 50
        )  # sin maistro: es del contrato
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=a)

        # El 25 % de los Muros del Edificio 1 (1,472.7675) y de los del 2 (589.107).
        assert _ganado(g.obra, S) == {"Chuy Ibarra": D("1472.77"), None: D("589.11")}


def test_lo_capturado_con_maistro_sigue_siendo_suyo_aunque_la_pareja_pase_a_un_contratista(
    g, a, time_machine, archivos_en_memoria
):
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=a)

    with alcance_falso() as alcance:
        dar_a_un_contratista(alcance, g.muros(1))  # un contrato nuevo se la da

        assert _ganado(g.obra, S) == {"Chuy Ibarra": D("2945.54")}


def test_una_version_nueva_cambia_el_ganado_de_semanas_pasadas(
    g, a, time_machine, archivos_en_memoria
):
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=a)
    assert _ganado(g.obra, S) == {"Chuy Ibarra": D("2945.54")}

    publicar_sintetico(g.obra, muros_del_edificio_1_de(50))  # 2,945.535 a salario base

    assert _ganado(g.obra, S) == {"Chuy Ibarra": D("1472.77")}


def test_lo_capturado_en_el_lote_del_que_salio_la_partida_no_cuenta(
    time_machine, archivos_en_memoria
):
    g = arboleda()
    a = crear_maistro(g.obra, nombre="Chuy Ibarra")
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 50, maistro=a)

    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # sigue vigente, en otro lote

    assert _ganado(g.obra, S) == {}


def test_el_saldo_inicial_gana_su_paso_sin_maistro_y_no_cuenta_en_ninguna_semana():
    # 32 partidas en el Edificio 1 del sintético de siempre: Muros (2,350.36 a salario base y
    # 3,200 a salario real), Cimentación (705.1315036 y 960.032) y 30 de un m2 de muro (58.759 y
    # 80 cada una), todas al 50 %: 2,409.1307518 y 3,280.016.
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    treinta_y_dos = edificio_1_con_diez(obra, control, otras=TREINTA)
    assert len(treinta_y_dos) == 32
    saldo_inicial.abrir(control, obra)
    lote = treinta_y_dos[0].lote
    presupuesto = vigente.presupuestos(obra)[0]
    saldo_inicial.guardar(presupuesto, lote, dict.fromkeys(treinta_y_dos, 50))
    saldo_inicial.cerrar(control, obra)

    ganado = valor_ganado.de_la_obra(obra)

    assert ganado.del_saldo_inicial == valor_ganado.Ganado(D("2409.13"), D("3280.02"))
    assert ganado.semanas == []


def test_el_ganado_se_redondea_una_vez_por_semana_y_maistro_no_por_captura(
    g, a, time_machine, archivos_en_memoria
):
    # La cimentación de cada edificio a la mitad gana 353.47598214 a salario base y 480.016 a
    # salario real. Dos de Chuy en la semana suman 706.95196428 y 960.032, que en centavos son
    # 706.95 y 960.03; redondeando cada captura serían 706.96 y 960.04.
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.cimentacion(1)], 50, maistro=a)
    antes_del_corte_7(
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.cimentacion(3)], 50, maistro=a
        )
    )
    el_dia(time_machine, JUEVES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.cimentacion(2)], 50, maistro=a)

    # Lo «sin maistro», una sola captura, también va en centavos.
    assert _las_dos(valor_ganado.de_la_obra(g.obra), g.obra, S) == {
        "Chuy Ibarra": (D("706.95"), D("960.03")),
        None: (D("353.48"), D("480.02")),
    }


def test_el_saldo_inicial_se_redondea_una_vez_no_por_partida(g):
    # Las cimentaciones de dos edificios a la mitad: 353.47598214 y 480.016 cada una;
    # 706.95196428 y 960.032 juntas.
    control = get_user_model().objects.get(username="control")
    saldo_inicial.abrir(control, g.obra)
    for edificio in (1, 2):
        cimentacion = g.cimentacion(edificio)
        saldo_inicial.guardar(g.presupuesto, cimentacion.lote, {cimentacion: 50})
    saldo_inicial.cerrar(control, g.obra)

    assert valor_ganado.de_la_obra(g.obra).del_saldo_inicial == valor_ganado.Ganado(
        D("706.95"), D("960.03")
    )


def test_el_saldo_inicial_de_lo_que_hoy_es_de_un_contratista_no_gana(g):
    control = get_user_model().objects.get(username="control")
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50, g.cimentacion(2): 50})
    saldo_inicial.cerrar(control, g.obra)

    with alcance_falso() as alcance:
        dar_a_un_contratista(alcance, g.cimentacion(2))

        # Los Muros del Edificio 2 a la mitad: 1,178.214 a salario base.
        assert valor_ganado.de_la_obra(g.obra).del_saldo_inicial.a_salario_base == D("1178.21")


def test_el_dia_de_corte_el_saldo_va_aparte_y_la_semana_gana_contra_el_saldo(
    g, a, time_machine, archivos_en_memoria
):
    # El mismo reparto que el reporte de costo por semana: el saldo al 50 % «antes de la app» y,
    # en la semana del corte, del 50 al 75 para el maistro que capturó.
    g.obra.fecha_de_corte = MARTES
    g.obra.save()
    el_dia(time_machine, MARTES)
    control = get_user_model().objects.get(username="control")
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 50})
    saldo_inicial.cerrar(control, g.obra)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 75, maistro=a)

    ganado = valor_ganado.de_la_obra(g.obra)

    assert ganado.del_saldo_inicial.a_salario_base == D("2945.54")  # el 50 % de 5,891.07
    assert ganado.semanas == [semanas.de(g.obra, S)]
    assert _ganado(g.obra, S) == {"Chuy Ibarra": D("1472.77")}  # del 50 al 75


def test_dos_maistros_que_suben_la_misma_partida_el_mismo_dia_ganan_cada_uno_su_incremento(
    g, a, b, time_machine, archivos_en_memoria
):
    el_dia(time_machine, MARTES)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=a)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 75, maistro=b)

    de_la_semana = _ganado(g.obra, S)

    # El 50 % de 5,891.07 (2,945.535) y el 25 % (1,472.7675), cada uno en centavos.
    assert de_la_semana == {"Chuy Ibarra": D("2945.54"), "Pedro Soto": D("1472.77")}


def test_el_valor_ganado_gana_el_porcentaje_libre_tal_cual(time_machine, archivos_en_memoria):
    """El % libre (#22): Muros del Edificio 1, propia, de $2,345.60 de mano de obra a salario base
    y $2,600.00 a salario real, sube de 0 a 40 % en S y de 40 a 67 % en la siguiente: Chuy gana el
    40 y luego el 27 % (no el 50 ni el 25, ni los pasos de 50 a 75). Su réplica del Edificio 2, de
    un contratista, sube de 0 a 40 % en S y no le gana nada a nadie."""
    g = arboleda(contenido=muros_del_edificio_1_de_2345_60_y_2600())
    muros = g.muros(1)
    assert vigente.mano_de_obra([muros])[muros.pk] == vigente.ManoDeObra(
        D("2345.60"), D("2600.00")
    )
    chuy = crear_maistro(g.obra, nombre="Chuy Ibarra")
    with alcance_falso() as alcance:
        dar_a_un_contratista(alcance, g.muros(2))
        el_dia(time_machine, MARTES)
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 40, maistro=chuy)
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 40)
        el_dia(time_machine, MARTES_SIGUIENTE)
        capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 67, maistro=chuy)

        ganado = valor_ganado.de_la_obra(g.obra)

    # No $1,172.80 y $1,300.00 (el 50 %) ni $586.40 y $650.00 (el 25 %); la réplica, nada.
    assert _las_dos(ganado, g.obra, S) == {"Chuy Ibarra": (D("938.24"), D("1040.00"))}
    # No $586.40 y $650.00, que darían los pasos de 50 a 75.
    assert _las_dos(ganado, g.obra, MARTES_SIGUIENTE - datetime.timedelta(days=1)) == {
        "Chuy Ibarra": (D("633.31"), D("702.00"))
    }
