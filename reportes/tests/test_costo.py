"""El reporte de costo de la obra (#240, ADR 0016): el presupuesto ganado y el costo real por tipo
de insumo, la bolsa, lo que no cubre ninguna partida de control y el cuadre del almacén, a una
fecha. Los datos se arman con las funciones de dominio de cada app.

En el sintético (nivel 2) cada «Entrega de Edificio n» tiene «Muros» y «Cimentación». Por lote,
sin `(%)mo`:

- Muros (40 m2 de muro): materiales y equipo 1,240 (cemento 800, arena 240, revolvedora 200),
  mano de obra 3,200; herramienta menor en `(%)mo`, 96.
- Cimentación (Firme × 120.004): materiales y equipo 12,372.4124, mano de obra 960.032;
  `(%)mo`, 28.80096.

Los tres edificios: materiales y equipo 40,837.2372, mano de obra 12,480.096 y bolsa
374.40288; 53,691.73608 la explosión entera. El reporte suma la bolsa al centavo, $374.40: su
total es 53,691.7332. El cemento se pide a 4 el kilo: 200 el bulto.
"""

import datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model

from almacen import conteos, salidas
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from avance.tests.utiles import el_maistro
from compras import bolsa, cotizaciones, pagos, pedidos, previas, recepciones
from compras.cotizaciones import Precio
from compras.tests import test_recepciones as base
from compras.tests.utiles import arboleda
from cuentas.models import Contratista
from nomina import previa, semanal
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import archivo_sintetico, recursos_con, renglon_de_opus
from programa import semanas
from reportes import costo
from subcontratos import contratos
from subcontratos.tests.utiles import empresa
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

almacenista, cemex, robledo, foto = base.almacenista, base.cemex, base.robledo, base.foto

HOY = datetime.date(2026, 10, 20)  # martes: la semana de la obra empieza el lunes 19
OCHO_DIAS_DESPUES = datetime.date(2026, 10, 28)
PREVIA_DEL_CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": 210.5,
    "fecha": datetime.date(2026, 8, 14),
}
PREVIA_DE_LA_ARENA = {
    "clave": "MAT-ARE",
    "cantidad": 2,
    "unidad": "m3",
    "precio": 300,
    "fecha": datetime.date(2026, 9, 1),
}


def _el_dia(time_machine, dia: datetime.date) -> None:
    time_machine.move_to(
        datetime.datetime.combine(dia, datetime.time(15), tzinfo=datetime.UTC), tick=False
    )


@pytest.fixture(autouse=True)
def _hoy(time_machine):
    _el_dia(time_machine, HOY)


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cabo():
    return crear_usuario("cabo")


@pytest.fixture
def rh(g):
    usuario = crear_usuario("recursos-humanos")
    asignar(usuario, "recursos-humanos", g.obra)
    return usuario


@pytest.fixture
def contabilidad(g):
    usuario = crear_usuario("contabilidad")
    asignar(usuario, "contabilidad", g.obra)
    return usuario


def _control(g):
    return get_user_model().objects.get(username="control")


def _recibir_cemento(g, almacenista, cemex, robledo, foto, kilos="500"):
    """Pide 10 bultos de cemento para Muros del Edificio 1 a 4 el kilo y recibe `kilos`."""
    pedido = base.pedido_de_cemento_en_kilos(g, cemex, robledo, precio_por_kilo="4")
    (renglon,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {renglon: D(kilos)}, ficha_de_la_foto=foto(pedido))
    return pedido


def _recibir_guantes(g, almacenista, cemex, robledo, foto):
    """12 pares de guantes de la bolsa a 10: 120 sin IVA."""
    guantes = bolsa.pedir(g.residente, g.obra, "Guantes de carnaza", "par", D("12"))
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(guantes, D("10"))])
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, pedidos.propuesta(g.obra, cemex))
    (pares,) = pedido.renglones.all()
    recepciones.recibir(almacenista, pedido, {pares: D("12")}, ficha_de_la_foto=foto(pedido))


def _destajo_de_muros_del_edificio_2(g, *, ya_estimado="1000"):
    """Un destajo autorizado de Muros del Edificio 2 a 1,500, con 1,000 ya estimados."""
    control = _control(g)
    muros = next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == "Muros")
    elegido = contratos.dar_de_alta(
        control,
        g.obra,
        tipo="destajo",
        contratista=Contratista.objects.get_or_create(nombre="Block y Acabados del Norte")[0],
        empresa=empresa(),
        dias_de_credito=0,
        iva=D("0"),
        ya_estimado=D(ya_estimado),
    )
    contratos.editar(
        elegido.creado_por, elegido, contratos.Entra(muros.clave, [g.muros(2)], D("1500"))
    )
    contratos.enviar(control, elegido)
    contratos.autorizar(g.direccion, elegido)
    return elegido


@pytest.fixture
def armada(g, almacenista, cemex, robledo, foto, cabo, rh, contabilidad, archivos_en_memoria):
    """La obra con un poco de todo al martes 20/10 (las cuentas, en cada prueba)."""
    pedido = _recibir_cemento(g, almacenista, cemex, robledo, foto)  # 10 bultos: 2,000
    pagos.registrar(contabilidad, pedido, fecha=HOY, monto=D("1000"), referencia="SPEI 1")
    cemento = g.insumo("MAT-CEM")
    a_muros = salidas.registrar(almacenista, cemento, g.muros(1), D("3"), recibe=cabo)
    salidas.registrar(almacenista, cemento, g.cimentacion(2), D("2"), recibe=cabo)
    salidas.devolver(almacenista, a_muros, D("1"))  # Muros 1: 400; Cimentación 2: 400
    _recibir_guantes(g, almacenista, cemex, robledo, foto)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
    )
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.cimentacion(2)], 25, maistro=el_maistro(g.obra)
    )
    _destajo_de_muros_del_edificio_2(g)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 50)  # 750 devengados
    maistro = el_maistro(g.obra)
    en_curso = semanas.en_curso(g.obra)
    semanal.guardar(rh, g.obra, en_curso.anterior(), {maistro: D("2000")})
    semanal.guardar(rh, g.obra, en_curso, {maistro: D("5000")})
    previa.guardar(rh, g.obra, datetime.date(2026, 9, 30), D("3000"))
    previas.guardar(g.compras, g.obra, {**PREVIA_DEL_CEMENTO, "partida": g.muros(1)})  # 2,105
    previas.guardar(g.compras, g.obra, PREVIA_DE_LA_ARENA)  # 600, sin partida
    return g


def _por_tipo(reporte):
    return {r.nombre: (r.presupuesto, r.ganado, r.real) for r in reporte.por_tipo}


def test_ganado_y_real_por_tipo_de_insumo_coinciden_con_lo_calculado_a_mano(armada):
    reporte = costo.de_la_obra(armada.obra, HOY, con_bolsa=True)

    assert _por_tipo(reporte) == {
        # Ganado: Muros 1 y 2 al 50 % (620 cada uno) y Cimentación 2 al 25 % (3,093.1031).
        # Real: 800 que salieron menos lo devuelto y 2,105 de compras previas de Muros 1.
        "Materiales y equipo": (D("40837.2372"), D("4333.1031"), D("2905")),
        # Ganado: 1,600 + 1,600 + 240.008. Real: la nómina previa y dos semanas.
        "Mano de obra": (D("12480.096"), D("3440.008"), D("10000")),
        # Real: lo devengado del destajo (750) y lo ya estimado (1,000).
        "Subcontrato": (0, 0, D("1750")),
    }
    assert (reporte.bolsa.presupuesto, reporte.bolsa.ganado, reporte.bolsa.real) == (
        D("374.40"),
        None,
        D("120"),
    )
    assert (reporte.sin_partida.presupuesto, reporte.sin_partida.real) == (0, D("600"))
    assert reporte.sin_partida.ganado is None
    total = reporte.total
    assert (total.presupuesto, total.ganado, total.real) == (
        D("53691.7332"),
        D("7773.1111"),
        D("15375"),
    )
    assert total.diferencia == D("7601.8889")
    # Opus redondea cada concepto: su total del sintético (Cimentación en 13,360.80) no es la
    # explosión con la bolsa al centavo.
    assert (reporte.importe_de_opus, reporte.redondeo_de_opus) == (D("53690.40"), D("-1.3332"))
    assert round(total.desviacion, 4) == D("97.7973")  # % de la diferencia sobre el ganado


def test_la_diferencia_es_real_menos_ganado_y_su_porcentaje_va_sobre_el_ganado(armada):
    materiales = costo.de_la_obra(armada.obra, HOY, con_bolsa=True).por_tipo[0]

    assert materiales.diferencia == D("2905") - D("4333.1031")
    assert round(materiales.desviacion, 2) == D("-32.96")


def test_el_cuadre_del_almacen_cierra_con_las_compras_previas(armada):
    cuadre = costo.de_la_obra(armada.obra, HOY, con_bolsa=True).cuadre

    assert (cuadre.comprado, cuadre.compras_previas, cuadre.traspasos, cuadre.ajustes) == (
        D("2000"),
        D("2705"),
        0,
        0,
    )
    assert (cuadre.en_almacen, cuadre.consumido) == (D("1200"), D("3505"))
    assert (
        cuadre.comprado
        + cuadre.compras_previas
        + cuadre.traspasos
        + cuadre.ajustes
        - cuadre.en_almacen
        == cuadre.consumido
    )
    assert cuadre.pagado == D("1000")  # de pedidos, con IVA: solo información


def test_contratistas_bolsa_y_nomina_tienen_enfrente_lo_suyo(armada):
    reporte = costo.de_la_obra(armada.obra, HOY, con_bolsa=True)

    (destajo,) = reporte.devengados
    assert (destajo.devengado, destajo.estimado, destajo.pagado) == (D("1750"), D("1000"), 0)
    assert (reporte.nomina.previa, reporte.nomina.semanales, reporte.nomina.total) == (
        D("3000"),
        D("7000"),
        D("10000"),
    )
    assert (reporte.bolsa.presupuesto, reporte.bolsa.real) == (D("374.40"), D("120"))


def test_lo_registrado_o_validado_despues_del_corte_no_cuenta(
    armada, almacenista, cabo, rh, time_machine, archivos_en_memoria
):
    _el_dia(time_machine, OCHO_DIAS_DESPUES)
    cemento = armada.insumo("MAT-CEM")
    salidas.registrar(almacenista, cemento, armada.muros(1), D("1"), recibe=cabo)
    capturar_con_foto(
        archivos_en_memoria,
        armada.residente,
        armada.obra,
        [armada.muros(1)],
        100,
        maistro=el_maistro(armada.obra),
    )
    capturar_con_foto(archivos_en_memoria, armada.residente, armada.obra, [armada.muros(2)], 100)
    semanal.guardar(
        rh, armada.obra, semanas.en_curso(armada.obra), {el_maistro(armada.obra): D("9000")}
    )

    al_corte = _por_tipo(costo.de_la_obra(armada.obra, HOY, con_bolsa=True))
    despues = _por_tipo(costo.de_la_obra(armada.obra, OCHO_DIAS_DESPUES, con_bolsa=True))

    assert al_corte["Materiales y equipo"][1:] == (D("4333.1031"), D("2905"))
    assert al_corte["Mano de obra"][1:] == (D("3440.008"), D("10000"))
    assert al_corte["Subcontrato"][2] == D("1750")
    assert despues["Materiales y equipo"][1:] == (D("5573.1031"), D("3105"))
    assert despues["Mano de obra"][1:] == (D("6640.008"), D("19000"))
    assert despues["Subcontrato"][2] == D("2500")


def test_un_contrato_autorizado_despues_del_corte_no_trae_lo_que_ya_tenia_estimado(armada):
    ayer = costo.de_la_obra(armada.obra, HOY - datetime.timedelta(days=1), con_bolsa=True)

    assert ayer.devengados == []
    assert _por_tipo(ayer)["Subcontrato"][2] == 0  # ni los 1,000 que el destajo ya traía


def test_lo_recibido_de_la_bolsa_no_entra_al_almacen_ni_al_consumo_de_las_partidas(
    g, almacenista, cemex, robledo, foto
):
    _recibir_guantes(g, almacenista, cemex, robledo, foto)

    reporte = costo.de_la_obra(g.obra, HOY, con_bolsa=True)

    assert reporte.bolsa.real == D("120")
    assert reporte.cuadre.comprado == 0
    assert reporte.cuadre.consumido == 0
    assert _por_tipo(reporte)["Materiales y equipo"][2] == 0


def test_el_faltante_del_inventario_inicial_es_consumo_sin_partida_de_control(
    g, almacenista, cemex, robledo, foto, cabo
):
    _recibir_cemento(g, almacenista, cemex, robledo, foto)  # 10 bultos a 200
    cemento = g.insumo("MAT-CEM")
    conteo = conteos.crear_inventario_inicial(almacenista, g.obra)
    conteos.contar(
        conteo.creado_por, conteo.renglones.get(insumo=cemento), D("9")
    )  # falta uno: 200
    hacer_inventario_inicial(almacenista, conteo)
    salidas.registrar(almacenista, cemento, g.muros(1), D("3"), recibe=cabo)  # 600

    reporte = costo.de_la_obra(g.obra, HOY, con_bolsa=True)

    assert _por_tipo(reporte)["Materiales y equipo"][2] == D("600")
    assert reporte.sin_partida.real == D("200")
    cuadre = reporte.cuadre
    assert (cuadre.comprado, cuadre.en_almacen, cuadre.consumido) == (
        D("2000"),
        D("1200"),
        D("800"),
    )


def test_lo_que_no_cubre_ninguna_partida_de_control_va_en_su_renglon_sin_la_bolsa():
    g = arboleda(con_partidas=False)
    control = _control(g)
    partidas.elegir(control, g.presupuesto, [renglon_de_opus(g.presupuesto, 21)])  # solo Muros

    reporte = costo.de_la_obra(g.obra, HOY, con_bolsa=True)

    # Cimentación de los tres edificios (40,083.73608) sin su `(%)mo` (86.40288), que es bolsa.
    assert reporte.sin_partida.presupuesto == D("39997.3332")
    assert reporte.bolsa.presupuesto == D("374.40")
    assert _por_tipo(reporte)["Materiales y equipo"][0] == D("3720")
    assert reporte.total.presupuesto == D("53691.7332")


def test_los_trabajos_a_precio_alzado_son_el_subcontrato(archivos_en_memoria):
    # La arena como trabajo a precio alzado (tipo 8): 240 en Muros y 72.0024 en Cimentación.
    g = arboleda(contenido=archivo_sintetico(recursos=recursos_con("MAT-ARE", TipoRecurso=8)))
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 50, maistro=el_maistro(g.obra)
    )

    por_tipo = _por_tipo(costo.de_la_obra(g.obra, HOY, con_bolsa=True))

    assert por_tipo["Subcontrato"][:2] == (D("936.0072"), D("120"))
    assert por_tipo["Materiales y equipo"][1] == D("500")  # (800 + 200) al 50 %


def test_en_urbanizacion_la_partida_no_tiene_lote(archivos_en_memoria):
    g = arboleda(nivel_de_lotificacion=None)  # Edificios 1 a 3 como partidas, sin lotes
    edificio_1 = vigente.partidas(g.presupuesto)[0]
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [edificio_1], 100, maistro=el_maistro(g.obra)
    )

    por_tipo = _por_tipo(costo.de_la_obra(g.obra, HOY, con_bolsa=True))

    assert por_tipo["Materiales y equipo"][1] == D("13612.4124")  # Muros y Cimentación
    assert por_tipo["Mano de obra"][1] == D("4160.032")
