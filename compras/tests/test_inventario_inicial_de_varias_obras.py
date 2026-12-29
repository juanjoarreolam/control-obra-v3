"""Un solo inventario inicial para las obras en curso de un almacén (#216): entran todas las que
surte y no han entrado en otro, y al autorizarlo cada diferencia se reparte entre ellas. El
sobrante, según lo que cada una compró antes de la app, y se le descuenta a sus compras previas; el
faltante, según lo que recibió, y es su consumo previo.

«Cumbres» surte a Cumbres Etapa 1 y a Cumbres Etapa 2 (`compras.tests.cumbres`)."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import ajustes, almacenes, conteos, libro
from almacen.models import EstadoDeConteo, ParteDeAjuste
from almacen.tests.inventario_inicial import direccion_de
from compras import devoluciones, previas
from compras.tests.cumbres import (
    ARENA,
    CEMENTO,
    conectar,
    cumbres,
    enviar,
    etapa,
    hacer,
    llega_por_traspaso,
    movido,
    partes,
)

pytestmark = pytest.mark.django_db

ETAPA_1, ETAPA_2, ETAPA_3 = (f"Cumbres Etapa {n}" for n in (1, 2, 3))


@pytest.fixture
def etapas():
    return cumbres()


# ── El sobrante ──


def test_el_sobrante_se_reparte_segun_lo_que_cada_obra_compro_antes(etapas):
    una, otra = etapas
    una.compro(300, 190)
    otra.compro(100, 210)

    conteo = hacer(una, {CEMENTO: "40"})

    entrada = movido(conteo)
    assert (entrada.cantidad, entrada.costo_unitario, entrada.obra) == (D(40), D(195), None)
    assert partes(conteo) == {ETAPA_1: D(30), ETAPA_2: D(10)}
    assert (una.consumo_previo, otra.consumo_previo) == (D("51150.00"), D("19050.00"))


def test_si_solo_una_obra_compro_el_sobrante_es_suyo_y_a_su_precio(etapas):
    una, otra = etapas
    una.compro(300, 190)
    otra.compro(10, 300, ARENA)  # otro insumo: a Etapa 2 no se le mueve

    conteo = hacer(otra, {CEMENTO: "40"})

    assert movido(conteo).costo_unitario == D(190)
    assert partes(conteo) == {ETAPA_1: D(40)}
    assert (una.consumo_previo, otra.consumo_previo) == (D(57000 - 7600), D(3000))


def test_lo_comprado_en_otra_unidad_pesa_en_la_de_opus(etapas):
    una, otra = etapas
    una.compro(300, 190)
    otra.compro(5, 4200, unidad="ton", factor=20)  # 100 bulto a 210

    conteo = hacer(una, {CEMENTO: "40"})

    assert movido(conteo).costo_unitario == D(195)
    assert partes(conteo) == {ETAPA_1: D(30), ETAPA_2: D(10)}
    assert (una.consumo_previo, otra.consumo_previo) == (D("51150.00"), D("19050.00"))


def test_las_partes_van_a_diez_decimales_y_suman_exacto_lo_contado(etapas):
    una, otra = etapas
    una.compro(1, 190)
    otra.compro(2, 210)

    conteo = hacer(una, {CEMENTO: "10"})

    assert partes(conteo) == {ETAPA_1: D("3.3333333333"), ETAPA_2: D("6.6666666667")}
    entrada = movido(conteo)
    guardadas = ParteDeAjuste.objects.filter(ajuste__conteo=conteo)
    assert sum(p.cantidad for p in guardadas) == entrada.cantidad == D(10)
    # A 203.3333333333 el bulto, con todos sus decimales.
    assert sum(p.importe for p in guardadas) == entrada.cantidad * entrada.costo_unitario


def test_a_ninguna_se_le_descuenta_mas_de_lo_que_compro_y_lo_que_rebasa_es_de_la_otra(etapas):
    una, otra = etapas
    una.compro(300, 190)
    otra.compro(100, 210)

    conteo = hacer(una, {CEMENTO: "400"})

    assert movido(conteo).costo_unitario == D(195)
    assert partes(conteo) == {ETAPA_1: D(300), ETAPA_2: D(100)}
    # A Etapa 1 le tocarían 58,500; los 1,500 que rebasan, a Etapa 2 además de sus 19,500.
    descontado = [previas.importes(e.obra, conteo.resuelto_en.date()).descontado for e in etapas]
    assert descontado == [D(57000), D(21000)]
    assert (una.consumo_previo, otra.consumo_previo) == (0, 0)


def test_con_mas_contado_de_lo_que_compraron_el_consumo_previo_nunca_es_negativo(etapas):
    una, otra = etapas
    una.compro(3, 190)
    otra.compro(1, 210)

    conteo = hacer(una, {CEMENTO: "8"})

    entrada = movido(conteo)
    assert (entrada.cantidad, entrada.costo_unitario) == (D(8), D(195))
    assert (una.consumo_previo, otra.consumo_previo) == (0, 0)


def test_lo_que_rebasa_en_una_obra_se_vuelve_a_repartir_si_otra_llega_a_su_tope():
    """Etapa 1 compró 10 a 100 ($1,000), Etapa 2, 10 a 205 ($2,050) y Etapa 3, 20 a 300 ($6,000):
    40 por $9,050, a $226.25. Se cuentan 36, que valen $8,145: 9, 9 y 18. A Etapa 1 le tocarían
    $2,036.25 y rebasa $1,036.25; de ellos, a Etapa 2 le tocarían $345.41…, pero solo admite $13.75,
    y lo demás es de Etapa 3."""
    una, otra, tercera = cumbres(3)
    una.compro(10, 100)
    otra.compro(10, 205)
    tercera.compro(20, 300)

    conteo = hacer(otra, {CEMENTO: "36"})

    assert movido(conteo).costo_unitario == D("226.25")
    assert partes(conteo) == {ETAPA_1: D(9), ETAPA_2: D(9), ETAPA_3: D(18)}
    assert (una.consumo_previo, otra.consumo_previo) == (0, 0)
    assert tercera.consumo_previo == D(9050 - 8145)


def test_lo_que_rebasa_en_una_obra_es_de_las_demas_en_la_misma_proporcion():
    """600 por $128,000: los 550 valen $117,333.33…, y a Etapa 1 le tocarían $58,666.67. Los
    $1,666.67 que rebasa son de Etapa 2 y Etapa 3 en proporción a sus partes, 1 a 2; por mitades,
    a Etapa 2 le quedarían $4,611.11, y según lo que pagó cada una, $4,857.59."""
    una, otra, tercera = cumbres(3)
    una.compro(300, 190)
    otra.compro(100, 250)
    tercera.compro(200, 230)

    hacer(una, {CEMENTO: "550"})

    quedan = [round(e.consumo_previo, 2) for e in (una, otra, tercera)]
    assert quedan == [0, D("4888.89"), D("5777.78")]


def test_a_una_fecha_pasada_no_cuenta_lo_que_otra_obra_compro_despues(etapas, time_machine):
    """Lo que rebasa en Etapa 1 al 20 de septiembre es de Etapa 2, aunque al 25 ya no rebase."""
    una, otra = etapas
    time_machine.move_to("2026-09-20 15:00", tick=False)
    una.compro(300, 190)
    otra.compro(100, 250)
    hacer(una, {CEMENTO: "400"})  # a 205: 61,500 de Etapa 1, que compró 57,000
    time_machine.move_to("2026-09-28 15:00", tick=False)

    una.compro(100, 190, fecha=datetime.date(2026, 9, 25))

    descontado = [
        previas.importes(otra.obra, datetime.date(2026, 9, dia)).descontado for dia in (20, 25)
    ]
    assert descontado == [D(25000), D(20500)]


def test_lo_que_nadie_compro_entra_al_costo_de_opus_y_no_se_le_descuenta_a_nadie(etapas):
    una, otra = etapas
    for e in etapas:
        e.tiene("MAT-CAL", "bulto", "90")
        e.compro(10, 200)

    conteo = hacer(una, {"MAT-CAL": "5"})

    entrada = movido(conteo, "MAT-CAL")
    assert (entrada.cantidad, entrada.costo_unitario) == (D(5), D(90))
    assert partes(conteo, "MAT-CAL") == {}
    assert (una.consumo_previo, otra.consumo_previo) == (D(2000), D(2000))


def test_por_la_parte_se_descuenta_a_cada_partida_y_lote_de_sus_compras(etapas):
    una, otra = etapas
    una.compro(100, 190, partida=una.muros(1))
    una.compro(200, 190)
    otra.compro(100, 210)
    hoy = hacer(una, {CEMENTO: "40"}).resuelto_en.date()

    de_una = previas.importes(una.obra, hoy)

    # 30 bulto a 195 son 5,850, un tercio a lo de Muros.
    muros = una.muros(1)
    assert de_una.por_partida == {(muros.pk, muros.lote_id): D(19000 - 1950)}
    assert de_una.sin_partida == D(38000 - 3900)


# ── El faltante ──


def test_el_faltante_se_reparte_segun_lo_que_cada_obra_recibio(etapas, archivos_en_memoria):
    una, otra = etapas
    recepcion = una.recibe("14", "300", bucket=archivos_en_memoria)
    devoluciones.devolver(
        una.almacenista, recepcion, {recepcion.renglones.get(): D(2)}, motivo="Traía grava"
    )
    otra.recibe("4", "300", bucket=archivos_en_memoria)
    # Lo que llegó directo al frente no estuvo en el almacén: no pesa.
    otra.recibe("50", "300", bucket=archivos_en_memoria, directo=True)
    assert libro.existencia(una.insumo(ARENA)) == 16

    conteo = hacer(otra, {ARENA: "8"})

    assert partes(conteo, ARENA) == {ETAPA_1: D(6), ETAPA_2: D(2)}
    assert (una.consumo_previo, otra.consumo_previo) == (D("1800.00"), D("600.00"))


def test_si_solo_una_obra_recibio_el_faltante_es_suyo(etapas, archivos_en_memoria):
    una, otra = etapas
    otra.recibe("4", "300", bucket=archivos_en_memoria)

    conteo = hacer(una, {ARENA: "3"})  # lo abre la que no recibió

    assert partes(conteo, ARENA) == {ETAPA_2: D(1)}
    assert (una.consumo_previo, otra.consumo_previo) == (0, D("300.00"))


def test_el_faltante_de_lo_que_ninguna_recibio_es_de_todas_por_igual(etapas):
    una, otra = etapas
    for e in etapas:
        e.tiene("MAT-MAL", "m2", "50")
    llega_por_traspaso(una, "MAT-MAL", "m2", "10", "50")

    conteo = hacer(una, {"MAT-MAL": "6"})

    assert partes(conteo, "MAT-MAL") == {ETAPA_1: D(2), ETAPA_2: D(2)}
    assert (una.consumo_previo, otra.consumo_previo) == (D("100.00"), D("100.00"))


def test_entre_tres_por_igual_la_ultima_se_lleva_el_resto_del_redondeo():
    todas = cumbres(3)
    for e in todas:
        e.tiene("MAT-MAL", "m2", "50")
    llega_por_traspaso(todas[0], "MAT-MAL", "m2", "20", "50")

    conteo = hacer(todas[0], {"MAT-MAL": "10"})

    tercio = D("3.3333333333")
    assert partes(conteo, "MAT-MAL") == {
        ETAPA_1: tercio,
        ETAPA_2: tercio,
        ETAPA_3: D("3.3333333334"),
    }


def test_lo_que_llega_despues_de_contar_no_pesa_en_el_faltante(
    etapas, archivos_en_memoria, time_machine
):
    una, otra = etapas
    time_machine.move_to("2026-10-20 15:00", tick=False)
    una.recibe("4", "300", bucket=archivos_en_memoria)
    time_machine.move_to("2026-10-20 16:00", tick=False)
    conteo = enviar(una, {ARENA: "3"})
    time_machine.move_to("2026-10-20 17:00", tick=False)
    otra.recibe("12", "300", bucket=archivos_en_memoria)

    conteos.autorizar(direccion_de(una.obra), conteo)

    assert partes(conteo, ARENA) == {ETAPA_1: D(1)}
    assert libro.existencia(una.insumo(ARENA)) == 15


# ── Nada se reparte hasta autorizar ──


@pytest.fixture
def enviado(etapas):
    """Etapa 1 compró 300 a 190 y Etapa 2, 100 a 210; se contaron 40 y falta autorizarlo."""
    una, otra = etapas
    una.compro(300, 190)
    otra.compro(100, 210)
    return enviar(una, {CEMENTO: "40"})


def _como_estaba(etapas) -> bool:
    una, otra = etapas
    return (
        libro.existencia(una.insumo(CEMENTO)) == 0
        and (una.consumo_previo, otra.consumo_previo) == (D(57000), D(21000))
        and not ParteDeAjuste.objects.exists()
    )


def test_enviado_o_rechazado_no_reparte_nada_y_se_puede_abrir_otro(etapas, enviado):
    una, otra = etapas
    assert _como_estaba(etapas)
    (ajuste,) = enviado.ajustes.all()
    assert conteos.importes(enviado).por_ajuste[ajuste.pk] == D("7800.00")  # lo que entraría
    assert conteos.reparto(enviado) == {ajuste.pk: {una.obra.pk: D(30), otra.obra.pk: D(10)}}

    conteos.rechazar(direccion_de(una.obra), enviado, "Falta contar el segundo patio")

    assert _como_estaba(etapas)
    otro = hacer(otra, {CEMENTO: "80"})
    assert partes(otro) == {ETAPA_1: D(60), ETAPA_2: D(20)}


def test_tras_uno_rechazado_el_siguiente_es_el_primero_y_su_faltante_es_consumo_previo(
    archivos_en_memoria,
):
    fresnos = etapa("Los Fresnos")
    fresnos.recibe("10", "300", bucket=archivos_en_memoria)
    conteos.rechazar(direccion_de(fresnos.obra), enviar(fresnos, {ARENA: "7"}), "Mal contado")

    conteo = hacer(fresnos, {ARENA: "8"})

    assert partes(conteo, ARENA) == {"Los Fresnos": D(2)}
    assert fresnos.consumo_previo == D("600.00")


def test_ya_autorizado_otra_compra_previa_no_mueve_las_partes(etapas, enviado):
    una, otra = etapas
    conteos.autorizar(direccion_de(una.obra), enviado)

    otra.compro(100, 250)

    assert partes(enviado) == {ETAPA_1: D(30), ETAPA_2: D(10)}
    assert (una.consumo_previo, otra.consumo_previo) == (D(51150), D(19050 + 25000))


def test_corregir_o_quitar_una_compra_previa_despues_mueve_el_tope_y_no_las_partes(etapas):
    una, otra = etapas
    una.compro(300, 190)
    suya = otra.compro(100, 210)
    conteo = hacer(una, {CEMENTO: "40"})

    previas.guardar(
        otra.compras,
        otra.obra,
        {"clave": CEMENTO, "cantidad": 5, "unidad": "bulto", "precio": 210, "fecha": suya.fecha},
        suya,
    )

    # A Etapa 2 le tocaban 1,950 y ya solo compró 1,050: los 900 que rebasan, a Etapa 1.
    assert (una.consumo_previo, otra.consumo_previo) == (D(57000 - 5850 - 900), 0)

    previas.quitar(otra.compras, previas.de(otra.obra).get())

    assert (una.consumo_previo, otra.consumo_previo) == (D(57000 - 5850 - 1950), 0)
    assert partes(conteo) == {ETAPA_1: D(30), ETAPA_2: D(10)}


def test_autorizar_dos_veces_o_su_ajuste_suelto_no_lo_reparte_otra_vez(etapas, enviado):
    una, _ = etapas
    quien = direccion_de(una.obra)
    (ajuste,) = enviado.ajustes.all()
    with pytest.raises(ajustes.AjusteRechazado, match="con su conteo físico"):
        ajustes.autorizar(quien, ajuste)
    assert _como_estaba(etapas)

    otra_pantalla = type(enviado).objects.get(pk=enviado.pk)
    conteos.autorizar(quien, enviado)
    with pytest.raises(conteos.ConteoRechazado, match="no está por autorizar"):
        conteos.autorizar(quien, otra_pantalla)

    assert partes(enviado) == {ETAPA_1: D(30), ETAPA_2: D(10)}
    assert libro.existencia(una.insumo(CEMENTO)) == 40


# ── Uno más ──


@pytest.fixture
def con_el_primero():
    """Etapa 1 hizo el suyo sola: compró 100 bulto a 195 y contó 20, que siguen ahí. Etapa 2 todavía
    tiene su propio almacén."""
    una, otra = etapa(ETAPA_1), etapa(ETAPA_2)
    una.compro(100, 195)
    hacer(una, {CEMENTO: "20"})
    return una, otra


@pytest.mark.parametrize("compro_antes", [True, False])
def test_se_hace_otro_solo_si_la_obra_que_llego_despues_compro_antes(con_el_primero, compro_antes):
    una, otra = con_el_primero
    if compro_antes:
        otra.compro(50, 210)
    conectar(una, otra)

    ofrece = [conteos.por_las_que_se_hace_otro(e.obra) for e in (una, otra)]

    if not compro_antes:
        assert ofrece == [[], []]
        for e in (una, otra):
            with pytest.raises(conteos.ConteoRechazado, match="ya tiene su inventario inicial"):
                conteos.crear_inventario_inicial(e.almacenista, e.obra)
        return
    assert ofrece == [[otra.obra], [otra.obra]]
    segundo = hacer(otra, {CEMENTO: "26"})
    assert conteos.entrantes(segundo) == [otra.obra]
    assert conteos.por_las_que_se_hace_otro(una.obra) == []
    with pytest.raises(conteos.ConteoRechazado, match="El almacén ya tiene su inventario inicial"):
        conteos.crear_inventario_inicial(una.almacenista, una.obra)


@pytest.mark.parametrize("desde", [0, 1], ids=["Etapa 1", "Etapa 2"])
def test_en_el_segundo_el_sobrante_es_de_la_que_entra_y_lo_demas_del_almacen(
    con_el_primero, archivos_en_memoria, desde
):
    una, otra = con_el_primero
    for e in (una, otra):
        e.tiene("MAT-MAL", "m2", "70")
    otra.compro(50, 210)
    conectar(una, otra)
    una.recibe("8", "300", bucket=archivos_en_memoria)
    llega_por_traspaso(una, "MAT-MAL", "m2", "5", "50")
    de_una = una.consumo_previo
    assert de_una == D(100 * 195 - 20 * 195)
    abre = (una, otra)[desde]

    segundo = enviar(abre, {CEMENTO: "26", ARENA: "7", "MAT-MAL": "6"})
    por_ajuste = {
        a.insumo.clave: conteos.importes(segundo).por_ajuste[a.pk]
        for a in segundo.ajustes.select_related("insumo")
    }
    assert por_ajuste == {CEMENTO: D(1260), ARENA: D(300), "MAT-MAL": D(50)}
    conteos.autorizar(direccion_de(una.obra), segundo)

    cemento, arena, malla = (movido(segundo, c) for c in (CEMENTO, ARENA, "MAT-MAL"))
    assert (cemento.cantidad, cemento.costo_unitario) == (D(6), D(210))
    assert partes(segundo) == {ETAPA_2: D(6)}
    assert (arena.sentido, arena.cantidad, partes(segundo, ARENA)) == ("salida", D(1), {})
    # Al promedio y no a los $70.00 de Opus.
    assert (malla.sentido, malla.cantidad, malla.costo_unitario) == ("entrada", D(1), D(50))
    assert partes(segundo, "MAT-MAL") == {}
    assert (una.consumo_previo, otra.consumo_previo) == (de_una, D("9240.00"))


def test_lo_que_nunca_ha_entrado_y_no_compro_la_que_entra_va_al_costo_de_opus(con_el_primero):
    una, otra = con_el_primero
    for e in (una, otra):
        e.tiene("MAT-CAL", "bulto", "90")
    otra.compro(50, 210)
    conectar(una, otra)

    segundo = hacer(otra, {"MAT-CAL": "5"})

    assert movido(segundo, "MAT-CAL").costo_unitario == D(90)
    assert partes(segundo, "MAT-CAL") == {}


def test_conectar_otra_obra_no_le_mueve_el_consumo_previo_a_la_que_ya_hizo_el_suyo(
    archivos_en_memoria,
):
    una, otra = etapa(ETAPA_1), etapa(ETAPA_2)
    una.compro(100, 195)
    una.recibe("8", "300", bucket=archivos_en_memoria)
    hacer(una, {CEMENTO: "20", ARENA: "5"})
    antes = una.consumo_previo
    assert antes == D(80 * 195 + 3 * 300)
    otra.compro(1000, 210)

    conectar(una, otra)

    assert (una.consumo_previo, otra.consumo_previo) == (antes, D(210000))


def test_uno_cerrado_sin_diferencias_tambien_cuenta_como_hecho(etapas):
    una, otra = etapas
    una.compro(300, 190)

    conteo = hacer(una, {CEMENTO: "0"})

    assert conteo.estado == EstadoDeConteo.CERRADO
    assert conteos.entrantes(conteo) == [una.obra, otra.obra]
    otra.compro(100, 210)
    assert conteos.por_las_que_se_hace_otro(otra.obra) == []
    # Etapa 2, sin movimientos ni compras del almacén, ya entró en él: no se separa.
    assert almacenes.con_historia([una.obra.pk, otra.obra.pk]) == {una.obra.pk, otra.obra.pk}


@pytest.mark.parametrize("como", ["rechazado", "descartado"])
def test_entrar_en_uno_que_no_se_hizo_no_cuenta(etapas, como):
    una, otra = etapas
    una.compro(300, 190)
    if como == "rechazado":
        conteos.rechazar(direccion_de(una.obra), enviar(una, {CEMENTO: "40"}), "Mal contado")
    else:
        conteos.descartar(conteos.crear_inventario_inicial(una.almacenista, una.obra))

    assert otra.obra.pk not in almacenes.con_historia([una.obra.pk, otra.obra.pk])
    conteo = conteos.crear_inventario_inicial(otra.almacenista, otra.obra)
    assert conteos.entrantes(conteo) == [una.obra, otra.obra]


# ── Las consultas ──


def test_ni_mas_insumos_ni_mas_obras_cuestan_mas_consultas():
    """Valuar, repartir, ofrecer otro y descontar cuestan lo mismo con 2 obras y un insumo que con 3
    y dos."""

    def cuestan(nombre: str, obras: int, claves: list[str]) -> list[int]:
        todas = cumbres(obras, nombre)
        for e in todas:
            for clave in claves:
                e.compro(10, 190, clave)
        una = todas[0]
        conteo = enviar(una, dict.fromkeys(claves, "4"))

        def consultas(leer) -> int:
            with CaptureQueriesContext(connection) as hechas:
                leer()
            return len(hechas)

        por_autorizar = [
            consultas(lambda: conteos.importes(conteo)),
            consultas(lambda: conteos.reparto(conteo)),
            consultas(lambda: conteos.por_las_que_se_hace_otro(una.obra)),
        ]
        conteos.autorizar(direccion_de(una.obra), conteo)
        hoy = conteo.resuelto_en.date()
        return [*por_autorizar, consultas(lambda: previas.importes(una.obra, hoy))]

    pocas = cuestan("Cumbres", 2, [CEMENTO])

    assert cuestan("Lomas", 3, [CEMENTO, ARENA]) == pocas
    assert pocas[-1] == 3
