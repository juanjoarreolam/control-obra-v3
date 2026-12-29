"""El cuadre de un almacén que surte a varias obras y Material entre obras, en el reporte de costo
(#220, ADR 0016): cuánto entró por cada obra, cuánto usó y cuánto tomó de más, por insumo.

El cuadre es de todas las obras del almacén y lo consumido se suma aparte de las otras cifras: que
cierre en cada caso es la prueba de que ningún movimiento se quedó fuera ni se contó dos veces."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import almacenes, conteos, libro, salidas
from almacen.tests.inventario_inicial import direccion_de
from compras import devoluciones
from compras.tests.cumbres import ARENA, CEMENTO, conectar, cumbres, enviar, etapa, hacer
from obras.models import Obra
from reportes import costo
from reportes.tests.cumbres_en_uso import (
    HOY,
    ajusta,
    cierra,
    cumbres_de_siempre,
    manda,
    material,
    movido,
    reporte,
    usa,
)

pytestmark = pytest.mark.django_db

UNA, OTRA, TERCERA = "Cumbres Etapa 1", "Cumbres Etapa 2", "Cumbres Etapa 3"
VARILLA = "MAT-VAR"


@pytest.fixture(autouse=True)
def _hoy(time_machine):
    time_machine.move_to("2026-10-20 15:00", tick=False)


def _cuadre_comun(*etapas, al=HOY) -> costo.Cuadre:
    """El que dice el reporte de cualquiera de las obras del almacén; antes, que todos dicen el
    mismo, que cierra y que lo consumido es lo que cuesta el material en los de todas."""
    reportes = [reporte(e, al) for e in etapas]
    cuadre = reportes[0].cuadre
    assert all(otro.cuadre == cuadre for otro in reportes)
    assert cierra(cuadre)
    assert cuadre.consumido == sum(material(suyo) for suyo in reportes)
    return cuadre


# ── El cuadre es del almacén ────────────────────────────────────────────────


def test_el_cuadre_es_del_almacen_y_cierra_igual_desde_cualquiera(archivos_en_memoria):
    una, otra = cumbres_de_siempre(archivos_en_memoria)

    cuadre = _cuadre_comun(una, otra)

    assert cuadre.comprado == D("24600.00")
    assert cuadre.en_almacen == D("2050.00")
    assert cuadre.consumido == D("22550.00")
    assert (cuadre.compras_previas, cuadre.traspasos, cuadre.ajustes) == (0, 0, 0)
    assert reporte(una).almacen_comun == (
        "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"
    )


def test_el_ajuste_autorizado_es_del_almacen_y_no_de_una_obra(archivos_en_memoria):
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    ajusta(otra, "1")

    cuadre = _cuadre_comun(una, otra)

    assert cuadre.ajustes == D("-205.00")
    assert cuadre.en_almacen == D("1845.00")
    assert cuadre.consumido == D("22550.00")
    assert movido(reporte(una))[OTRA][:2] == (20, 50)


def test_con_compras_previas_e_inventario_inicial_cierra():
    una, otra = cumbres()
    una.compro(300, 190)
    otra.compro(100, 210)
    hacer(una, {CEMENTO: "40"})

    cuadre = _cuadre_comun(una, otra)

    assert cuadre.compras_previas == D("78000.00")
    assert cuadre.en_almacen == D("7800.00")
    assert cuadre.consumido == D("70200.00")
    assert (cuadre.comprado, cuadre.ajustes) == (0, 0)


def test_lo_que_llega_de_otro_almacen_es_del_cuadre_y_no_entra_por_ninguna_obra(
    archivos_en_memoria,
):
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    fresnos = etapa("Los Fresnos")
    fresnos.recibe("30", "190", CEMENTO, bucket=archivos_en_memoria)
    manda(fresnos, una, "8")

    cuadre = _cuadre_comun(una, otra)

    assert cuadre.traspasos == D("1520.00")
    assert cuadre.comprado == D("24600.00")
    assert cuadre.en_almacen == D("3570.00")
    assert {o: m[0] for o, m in movido(reporte(una)).items()} == {UNA: 100, OTRA: 20}
    # Quien lo mandó tiene su propio almacén: su cuadre es el suyo.
    suyo = reporte(fresnos)
    assert (suyo.cuadre.traspasos, suyo.cuadre.en_almacen) == (D("-1520.00"), D("4180.00"))
    assert (suyo.entre_obras, suyo.almacen_comun, suyo.pagado_aparte) == (None, None, None)
    assert cierra(suyo.cuadre)


def test_a_cada_obra_le_cuesta_lo_que_uso(archivos_en_memoria):
    una, otra = cumbres_de_siempre(archivos_en_memoria)

    assert reporte(una).por_tipo[0].real == D("12300.00")
    assert reporte(otra).por_tipo[0].real == D("10250.00")


def test_con_todo_revuelto_cierra_cada_dia(archivos_en_memoria, time_machine):
    """Tres obras (una se conecta cuando otra ya tiene historia), con lo que mueve material de todas
    las formas que hay, un día cada una: cierra con el corte en cualquiera."""
    dias = [datetime.date(2026, 10, dia) for dia in range(1, 14)]

    def el(dia: int) -> None:
        time_machine.move_to(f"2026-10-{dia:02} 15:00", tick=False)

    bucket = archivos_en_memoria
    una, otra, tercera = (etapa(nombre) for nombre in (UNA, OTRA, TERCERA))
    fresnos = etapa("Los Fresnos")
    el(1)
    fresnos.recibe("50", "187.35", CEMENTO, bucket=bucket)
    una.compro(70, "191.33", partida=una.muros(1))
    otra.compro(31, "207.77")
    una.compro(9, 305, ARENA)
    recibida = una.recibe("100", "200.10", CEMENTO, bucket=bucket)
    el(2)
    usa(una, "33.3333")
    conectar(una, otra)
    el(3)
    una.recibe("12", "301.7", ARENA, bucket=bucket)
    otra.recibe("4", "299.9", ARENA, bucket=bucket)
    hacer(una, {CEMENTO: "80", ARENA: "8"})  # sobra cemento y falta arena
    el(4)
    otra.recibe("20", "230", CEMENTO, bucket=bucket)
    conectar(una, tercera)
    el(5)
    a_muros = usa(otra, "41.7")
    el(6)
    tercera.recibe("6", "233.33", CEMENTO, bucket=bucket, directo=True)
    el(7)
    manda(fresnos, tercera, "8")
    el(8)
    (cemento,) = recibida.renglones.all()
    devuelto = devoluciones.devolver(una.almacenista, recibida, {cemento: D("7")}, motivo="Rotos")
    el(9)
    salidas.devolver(otra.almacenista, a_muros, D("3.3"))
    el(10)
    usa(tercera, "5")
    usa(tercera, "1.5", ARENA)
    el(11)
    ajusta(una, "1.7")
    el(12)
    ajusta(tercera, "0.9", ARENA, en_mas=True)
    el(13)
    manda(una, fresnos, "2")

    cortes = {dia: _cuadre_comun(una, otra, tercera, al=dia) for dia in dias}

    # Cada día movió algo: ningún corte repite al anterior.
    assert len(set(map(repr, cortes.values()))) == len(dias)
    ultimo = cortes[dias[-1]]
    recibido = D("20010") + D("3620.4") + D("1199.6") + 4600 + D("1399.98")
    (salio,) = [m for r in devuelto.renglones.all() for m in libro.del_origen(r)]
    assert ultimo.comprado == recibido - 7 * salio.costo_unitario
    assert 0 < ultimo.traspasos < 8 * D("187.35")
    assert movido(reporte(una))[TERCERA][:3] == (0, 5, 5)


# ── Material entre obras ────────────────────────────────────────────────────


def test_dice_cuanto_entro_uso_y_tomo_cada_obra(archivos_en_memoria):
    una, otra = cumbres_de_siempre(archivos_en_memoria)

    suyo = reporte(una)

    assert movido(suyo) == {UNA: (100, 60, 0, 0), OTRA: (20, 50, 30, D("6150.00"))}
    assert movido(reporte(otra)) == movido(suyo)
    ((primero, segundo),) = [del_insumo.renglones for del_insumo in suyo.entre_obras]
    assert (primero.importe_de_lo_que_entro, primero.importe_de_lo_que_uso) == (20000, 12300)
    assert (segundo.importe_de_lo_que_entro, segundo.importe_de_lo_que_uso) == (4600, 10250)


def test_si_cada_una_usa_lo_que_compro_ninguna_tomo_aunque_cambie_el_precio(archivos_en_memoria):
    una, otra = cumbres()
    una.recibe("100", "200", CEMENTO, bucket=archivos_en_memoria)
    otra.recibe("100", "220", CEMENTO, bucket=archivos_en_memoria)
    usa(una, "100")
    usa(otra, "100")

    assert reporte(otra).por_tipo[0].real == D("21000.00")  # al promedio, $210.00
    assert movido(reporte(una)) == {UNA: (100, 100, 0, 0), OTRA: (100, 100, 0, 0)}


def test_lo_tomado_va_al_promedio_de_lo_que_uso(archivos_en_memoria):
    una, otra = cumbres()
    una.recibe("100", "200", CEMENTO, bucket=archivos_en_memoria)
    otra.recibe("20", "230", CEMENTO, bucket=archivos_en_memoria)
    usa(otra, "20")  # a $205.00
    una.recibe("100", "195", CEMENTO, bucket=archivos_en_memoria)
    usa(otra, "30")  # a $200.00

    assert movido(reporte(una))[OTRA] == (20, 50, 30, D("6060.00"))


def test_lo_que_sobra_de_un_insumo_no_tapa_lo_tomado_de_otro(archivos_en_memoria):
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    otra.tiene(VARILLA, "ton", "18000")
    otra.recibe("7", "1000", VARILLA, bucket=archivos_en_memoria)

    suyo = reporte(una)

    assert [d.insumo.clave for d in suyo.entre_obras] == [CEMENTO, VARILLA]
    assert movido(suyo)[OTRA] == (20, 50, 30, D("6150.00"))
    # Etapa 1 no tiene la varilla en su catálogo ni la usó: no lleva renglón.
    assert movido(suyo, VARILLA) == {OTRA: (7, 0, 0, 0)}


def test_los_insumos_van_por_su_descripcion_y_no_por_su_clave(archivos_en_memoria):
    """Como en Existencias. «MAT-CEM Cemento gris» va antes que «ACE-038 Insumo ACE-038», que por
    su clave iría primero."""
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    otra.tiene("ACE-038", "ton", "18000")
    otra.recibe("7", "1000", "ACE-038", bucket=archivos_en_memoria)

    van = [d.insumo for d in reporte(una).entre_obras]

    assert [insumo.clave for insumo in van] == [CEMENTO, "ACE-038"]
    assert [insumo.descripcion for insumo in van] == ["Cemento gris", "Insumo ACE-038"]


def test_del_sobrante_del_inventario_inicial_a_cada_obra_le_entra_su_parte():
    una, otra = cumbres()
    una.compro(300, 190)
    otra.compro(100, 210)
    hacer(una, {CEMENTO: "40"})
    usa(otra, "25")  # a $195.00

    assert movido(reporte(otra)) == {UNA: (30, 0, 0, 0), OTRA: (10, 25, 15, D("2925.00"))}
    _cuadre_comun(una, otra)


def test_del_faltante_del_inventario_inicial_cada_obra_uso_su_parte(archivos_en_memoria):
    una, otra = cumbres()
    una.recibe("12", "300", bucket=archivos_en_memoria)
    otra.recibe("4", "300", bucket=archivos_en_memoria)
    conteo = enviar(una, {ARENA: "8"})
    assert movido(reporte(una), ARENA) == {UNA: (12, 0, 0, 0), OTRA: (4, 0, 0, 0)}  # sin autorizar

    conteos.autorizar(direccion_de(una.obra), conteo)

    assert movido(reporte(una), ARENA) == {UNA: (12, 6, 0, 0), OTRA: (4, 2, 0, 0)}
    _cuadre_comun(una, otra)


def test_quien_no_tiene_la_clave_lee_la_descripcion_del_que_la_representa(archivos_en_memoria):
    """La varilla llegó por traspaso y nadie la recibió: lo que falta se parte en partes iguales, y
    a Etapa 2, que no la tiene en su catálogo, le toca la mitad."""
    una, otra = cumbres()
    fresnos = etapa("Los Fresnos")
    for e in (fresnos, una):
        e.tiene(VARILLA, "ton", "1000")
    una.obra.insumos.filter(clave=VARILLA).update(descripcion="Varilla de la 1")
    fresnos.recibe("10", "1000", VARILLA, bucket=archivos_en_memoria)
    manda(fresnos, una, "10", VARILLA)
    hacer(una, {VARILLA: "8"})

    suyo = reporte(otra)

    assert movido(suyo, VARILLA) == {UNA: (0, 1, 1, 1000), OTRA: (0, 1, 1, 1000)}
    assert [(r.insumo.descripcion, r.insumo.unidad) for r in suyo.entre_obras[0].renglones] == [
        ("Varilla de la 1", "ton")
    ] * 2
    _cuadre_comun(una, otra)


def test_cada_renglon_lleva_la_descripcion_y_la_unidad_de_su_obra(archivos_en_memoria):
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    otra.obra.insumos.filter(clave=CEMENTO).update(descripcion="Cemento saco", unidad="Bulto")

    (cemento,) = reporte(una).entre_obras

    assert [(r.insumo.descripcion, r.insumo.unidad) for r in cemento.renglones] == [
        (una.insumo(CEMENTO).descripcion, "bulto"),
        ("Cemento saco", "Bulto"),
    ]


def test_lo_directo_al_frente_no_pasa_por_la_bodega(archivos_en_memoria):
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    antes = _cuadre_comun(una, otra)
    otra.recibe("30", "230", CEMENTO, bucket=archivos_en_memoria, directo=True)

    cuadre = _cuadre_comun(una, otra)

    assert movido(reporte(una))[OTRA] == (20, 50, 30, D("6150.00"))
    assert cuadre.comprado - antes.comprado == D("6900.00")
    assert cuadre.consumido - antes.consumido == D("6900.00")
    assert cuadre.en_almacen == antes.en_almacen


def test_lo_devuelto_a_proveedor_no_entro_y_lo_devuelto_al_almacen_no_se_uso(archivos_en_memoria):
    una, otra = cumbres()
    una.recibe("100", "200", CEMENTO, bucket=archivos_en_memoria)
    recepcion = otra.recibe("20", "230", CEMENTO, bucket=archivos_en_memoria)
    salida = usa(otra, "50")
    (renglon,) = recepcion.renglones.all()
    devoluciones.devolver(otra.almacenista, recepcion, {renglon: D("4")}, motivo="Rotos")
    salidas.devolver(otra.almacenista, salida, D("11"))

    assert movido(reporte(una))[OTRA] == (16, 39, 23, D("4715.00"))
    _cuadre_comun(una, otra)


@pytest.mark.parametrize(
    ("de_una", "de_otra", "devuelve", "entro"),
    [("230", "200", "18", (2, 400)), ("200", "230", "19", (1, 230)), ("230", "200", "20", None)],
)
def test_lo_que_entro_vale_lo_que_costo_aunque_se_devuelva_a_otro_promedio(
    de_una, de_otra, devuelve, entro, archivos_en_memoria
):
    una, otra = cumbres()
    una.recibe("100", de_una, CEMENTO, bucket=archivos_en_memoria)
    recepcion = otra.recibe("20", de_otra, CEMENTO, bucket=archivos_en_memoria)
    (renglon,) = recepcion.renglones.all()
    devoluciones.devolver(otra.almacenista, recepcion, {renglon: D(devuelve)}, motivo="Rotos")

    (cemento,) = reporte(una).entre_obras

    entraron = {r.obra.nombre: (r.entro, r.importe_de_lo_que_entro) for r in cemento.renglones}
    assert entraron == {UNA: (100, 100 * D(de_una))} | ({OTRA: entro} if entro else {})
    _cuadre_comun(una, otra)


def test_el_sobrante_inicial_conserva_su_importe_aunque_se_devuelva_a_proveedor(
    archivos_en_memoria,
):
    una, otra = cumbres()
    una.compro(300, 190)
    otra.compro(100, 210)
    hacer(una, {CEMENTO: "40"})  # 10 de Etapa 2, a $195.00
    primera = otra.recibe("20", "230", CEMENTO, bucket=archivos_en_memoria)
    otra.recibe("20", "250", CEMENTO, bucket=archivos_en_memoria)
    (renglon,) = primera.renglones.all()
    devoluciones.devolver(otra.almacenista, primera, {renglon: D("10")}, motivo="Rotos")

    (cemento,) = reporte(una).entre_obras

    de_otra = cemento.renglones[1]
    # De los 40 recibidos, a $240.00 en promedio, se quedaron 30.
    assert (de_otra.entro, de_otra.importe_de_lo_que_entro) == (40, 30 * 240 + 1950)


def test_devolver_todo_lo_usado_a_otro_costo_no_deja_nada_tomado_ni_divide_entre_cero(
    archivos_en_memoria, time_machine
):
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    salida = usa(otra, "7")
    una.recibe("20", "310", CEMENTO, bucket=archivos_en_memoria)  # cambia el promedio
    time_machine.move_to("2026-10-22 15:00", tick=False)
    salidas.devolver(otra.almacenista, salida, D("7"))
    for otra_salida in salidas.de_la_obra(otra.obra).exclude(pk=salida.pk):
        salidas.devolver(otra.almacenista, otra_salida, otra_salida.cantidad)

    dia_22 = datetime.date(2026, 10, 22)
    assert movido(reporte(una))[OTRA] == (20, 57, 37, 37 * D("205"))
    assert movido(reporte(una, dia_22))[OTRA] == (20, 0, 0, 0)
    _cuadre_comun(una, otra, al=dia_22)


def test_todo_se_corta_a_la_fecha_del_reporte(archivos_en_memoria, time_machine):
    time_machine.move_to("2026-10-15 15:00", tick=False)
    una, otra = cumbres()
    una.recibe("100", "200", CEMENTO, bucket=archivos_en_memoria)
    otra.recibe("20", "230", CEMENTO, bucket=archivos_en_memoria)
    usa(una, "60")
    # 00:30 del 20 en México; las 23:30 del 19 serían las 05:30 UTC del 20.
    time_machine.move_to("2026-10-20T06:30:00+00:00", tick=False)
    usa(otra, "50")

    al_19 = datetime.date(2026, 10, 19)
    assert movido(reporte(una, al_19)) == {UNA: (100, 60, 0, 0), OTRA: (20, 0, 0, 0)}
    assert movido(reporte(una, HOY)) == {UNA: (100, 60, 0, 0), OTRA: (20, 50, 30, D("6150.00"))}
    assert _cuadre_comun(una, otra, al=al_19).consumido == D("12300.00")
    assert _cuadre_comun(una, otra).consumido == D("22550.00")


def test_las_partes_del_inventario_inicial_cuentan_desde_que_se_autoriza(
    archivos_en_memoria, time_machine
):
    time_machine.move_to("2026-10-19 15:00", tick=False)
    una, otra = cumbres()
    una.compro(300, 190)
    otra.compro(100, 210)
    una.recibe("12", "300", bucket=archivos_en_memoria)
    otra.recibe("4", "300", bucket=archivos_en_memoria)
    time_machine.move_to("2026-10-20 15:00", tick=False)
    hacer(una, {CEMENTO: "40", ARENA: "8"})

    antes, ya = reporte(una, datetime.date(2026, 10, 19)), reporte(una, HOY)

    assert movido(antes) == {}
    assert movido(ya) == {UNA: (30, 0, 0, 0), OTRA: (10, 0, 0, 0)}
    assert movido(antes, ARENA) == {UNA: (12, 0, 0, 0), OTRA: (4, 0, 0, 0)}
    assert movido(ya, ARENA) == {UNA: (12, 6, 0, 0), OTRA: (4, 2, 0, 0)}


def test_con_tres_obras_la_que_no_compro_tomo_todo_lo_que_uso(archivos_en_memoria):
    una, otra = cumbres_de_siempre(archivos_en_memoria)
    tercera = etapa(TERCERA)
    conectar(una, tercera)
    usa(tercera, "5")

    assert movido(reporte(tercera)) == {
        UNA: (100, 60, 0, 0),
        OTRA: (20, 50, 30, D("6150.00")),
        TERCERA: (0, 5, 5, D("1025.00")),
    }
    _cuadre_comun(una, otra, tercera)


def test_el_resto_de_convertir_entre_unidades_no_es_material_tomado(archivos_en_memoria):
    una, _ = cumbres_de_siempre(archivos_en_memoria)
    tercera = etapa(TERCERA)
    conectar(una, tercera)
    tercera.recibe("3", "205", CEMENTO, bucket=archivos_en_memoria)
    salida = usa(tercera, "3")
    libro.del_origen(salida).update(cantidad=D("3.00004"))
    assert movido(reporte(una))[TERCERA] == (3, D("3.00004"), 0, 0)

    libro.del_origen(salida).update(cantidad=D("3.0001"))  # esto ya se lee
    assert movido(reporte(una))[TERCERA][2] == D("0.0001")


# ── Los permisos ────────────────────────────────────────────────────────────


def test_quien_ve_costos_solo_en_una_no_recibe_nada_de_las_demas(archivos_en_memoria):
    _, otra = cumbres_de_siempre(archivos_en_memoria)

    suyo = costo.de_la_obra(
        otra.obra, HOY, con_bolsa=True, ve_costos_en=Obra.objects.filter(pk=otra.obra.pk)
    )

    assert movido(suyo) == {OTRA: (20, 50, 30, D("6150.00"))}
    assert (suyo.cuadre, suyo.almacen_comun, suyo.pagado_aparte) == (None, None, 0)
    assert suyo.por_tipo == reporte(otra).por_tipo
    # Sin decir dónde ve costos, nada más esta obra.
    assert movido(costo.de_la_obra(otra.obra, HOY, con_bolsa=True)) == movido(suyo)
    assert costo.de_la_obra(otra.obra, HOY, con_bolsa=True).cuadre is None


def test_quien_los_ve_en_dos_de_tres_recibe_esas_dos_y_no_el_cuadre(archivos_en_memoria):
    una, otra, tercera = cumbres_de_siempre(archivos_en_memoria, etapas=3)
    usa(tercera, "5")

    suyo = costo.de_la_obra(
        otra.obra, HOY, con_bolsa=True, ve_costos_en=Obra.objects.exclude(pk=una.obra.pk)
    )

    assert set(movido(suyo)) == {OTRA, TERCERA}
    assert suyo.cuadre is None


# ── Las consultas ───────────────────────────────────────────────────────────


def _cuestan(leer) -> int:
    leer()  # llena los cachés
    with CaptureQueriesContext(connection) as hechas:
        leer()
    return len(hechas)


def test_no_consulta_mas_con_mas_obras_ni_con_mas_insumos(archivos_en_memoria):
    def cuesta(nombre: str, obras: int, claves: list[str]) -> int:
        todas = cumbres(obras, nombre)
        for e in todas:
            for clave in claves:
                if clave not in (CEMENTO, ARENA):
                    e.tiene(clave, "ton", "18000")
                if clave == CEMENTO:
                    e.compro(10, 190)
                e.recibe("9", "200", clave, bucket=archivos_en_memoria)
        hacer(todas[0], dict.fromkeys(claves, "4"))
        for e in todas:
            usa(e, "1", claves[0])
        return _cuestan(lambda: reporte(todas[0]))

    assert cuesta("Lomas", 4, [CEMENTO, ARENA, VARILLA]) == cuesta("Cumbres", 2, [CEMENTO])


def test_la_obra_que_no_comparte_solo_pregunta_si_comparte(archivos_en_memoria, monkeypatch):
    fresnos = etapa("Los Fresnos")
    fresnos.recibe("9", "200", CEMENTO, bucket=archivos_en_memoria)
    usa(fresnos, "3")

    preguntando = _cuestan(lambda: reporte(fresnos))
    monkeypatch.setattr(almacenes, "comun", lambda obra: None)

    assert preguntando - _cuestan(lambda: reporte(fresnos)) == 1
