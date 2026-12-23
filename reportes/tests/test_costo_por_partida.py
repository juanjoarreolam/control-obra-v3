"""El reporte de costo por partida de control (#241, ADR 0016): por partida × lote vigente, su
presupuesto, el paso validado a la fecha, el presupuesto ganado, el costo real atribuible (consumo
más devengado) y la diferencia; el memo de mano de obra de lo que no hizo un contratista; las
retiradas y lo cargado al lote anterior de una partida, con costo, en cero y marcados; los
renglones pendientes de asignar, contados al pie.

Misma obra que `test_costo` (`armada`). Por lote, sin `(%)mo`: Muros 4,440 (mano de obra 3,200)
y Cimentación 13,332.4444 (mano de obra 960.032).
"""

import datetime
import io
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse
from openpyxl import load_workbook

from almacen import conteos, libro, salidas, unidades
from almacen.tests.inventario_inicial import hacer_inventario_inicial
from avance import saldo_inicial
from avance.tests.utiles import el_maistro, muro_partido
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import Insumo, PartidaDeControl
from presupuesto.tests.utiles import (
    modificado_en_opus,
    muros_del_edificio_1_al_2,
    publicar_sintetico,
    renglon_de_opus,
)
from reportes import costo
from reportes.tests import test_costo as base
from reportes.tests.test_costo import (
    HOY,
    _control,
    _destajo_de_muros_del_edificio_2,
    _el_dia,
    _recibir_cemento,
)
from subcontratos import contratos
from tests.elementos import elemento, elementos
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

_hoy, g, armada = base._hoy, base.g, base.armada
almacenista, cemex, robledo, foto = base.almacenista, base.cemex, base.robledo, base.foto
cabo, rh, contabilidad = base.cabo, base.rh, base.contabilidad

LUNES_13 = datetime.date(2026, 10, 13)
JUEVES_15 = datetime.date(2026, 10, 15)


def _filas(reporte):
    return {
        r.nombre: (r.presupuesto, r.paso, r.ganado, r.real, r.mano_de_obra)
        for r in reporte.partidas
    }


def test_por_partida_y_lote_el_ganado_el_real_atribuible_y_el_memo_de_mano_de_obra(armada):
    reporte = costo.por_partida(armada.obra, HOY, con_bolsa=True)

    assert _filas(reporte) == {
        # Real: 400 que salieron menos lo devuelto y 2,105 de compras previas de Muros 1.
        "Muros · Entrega de Edificio 1": (D("4440"), 50, D("2220"), D("2505"), D("1600")),
        "Cimentación · Entrega de Edificio 1": (D("13332.4444"), 0, 0, 0, 0),
        # El destajo de Muros 2 devengó 750: es su real, y no lleva memo.
        "Muros · Entrega de Edificio 2": (D("4440"), 50, D("2220"), D("750"), None),
        "Cimentación · Entrega de Edificio 2": (
            D("13332.4444"),
            25,
            D("3333.1111"),
            D("400"),
            D("240.008"),
        ),
        "Muros · Entrega de Edificio 3": (D("4440"), 0, 0, 0, 0),
        "Cimentación · Entrega de Edificio 3": (D("13332.4444"), 0, 0, 0, 0),
    }
    muros_1 = reporte.partidas[1]  # en el orden del árbol: la cimentación va primero
    assert (muros_1.partida, muros_1.lote, muros_1.retirada) == (
        armada.muros(1),
        armada.muros(1).lote,
        False,
    )
    assert muros_1.diferencia == D("285")
    total = reporte.total
    assert (total.presupuesto, total.ganado, total.real) == (
        D("53317.3332"),
        D("7773.1111"),
        D("3655"),
    )
    assert reporte.mano_de_obra == D("1840.008")
    assert reporte.pendientes == 0


def test_la_suma_es_el_real_de_las_partidas_en_la_vista_de_la_obra_sin_lo_ya_estimado(armada):
    obra = costo.de_la_obra(armada.obra, HOY, con_bolsa=True)
    materiales, _, subcontrato = obra.por_tipo

    real = costo.por_partida(armada.obra, HOY, con_bolsa=True).total.real

    # La vista de la obra suma además lo que el destajo ya traía estimado (1,000), que no es de
    # ninguna partida; la nómina y lo sin partida tampoco están aquí.
    assert real == materiales.real + subcontrato.real - D("1000")
    assert costo.por_partida(armada.obra, HOY, con_bolsa=True).total.ganado == obra.total.ganado


def _memo_de_muros_2(g, al):
    reporte = costo.por_partida(g.obra, al, lote=g.muros(2).lote, con_bolsa=True)
    return _filas(reporte)["Muros · Entrega de Edificio 2"][4]


def _parametros(g, al) -> str:
    return f"?al={al.isoformat()}&lote={g.muros(2).lote.pk}"


def _memo_de_muros_2_en_la_pantalla(client, g, al) -> str:
    html = client.get(reverse("reportes:partidas", args=[g.obra.pk]) + _parametros(g, al)).text
    (fila,) = [
        f
        for f in elementos(html, "[data-fila-de-partida]")
        if "Muros · Entrega de Edificio 2" in elemento(f, "[data-nombre-de-la-partida]")
    ]
    celda = elemento(fila, "[data-etiqueta='Mano de obra ganada']")
    return " ".join(re.sub(r"<[^>]+>", " ", celda).split())


def _memo_de_muros_2_en_el_excel(client, g, al):
    respuesta = client.get(
        reverse("reportes:partidas_excel", args=[g.obra.pk]) + _parametros(g, al)
    )
    (hoja,) = load_workbook(io.BytesIO(respuesta.content)).worksheets
    encabezado, *filas = list(hoja.iter_rows(values_only=True))
    (fila,) = [f for f in filas if f[0] == "Muros · Entrega de Edificio 2"]
    return fila[encabezado.index("Mano de obra ganada")]


def test_lo_que_gano_un_maistro_sigue_en_el_memo_aunque_la_partida_pase_a_un_contratista(
    g, time_machine, archivos_en_memoria, client
):
    """Un maistro sube «Muros» del Edificio 2 (3,200 de mano de obra) a 50 el 13/10 y el 20 se
    autoriza un destajo con paso base 50: su 1,600 sigue en el memo, lo mismo que Pagado contra
    ganado le da a ese maistro. Así lo dicen la celda de la pantalla y la del Excel."""
    muros_2 = g.muros(2)
    _el_dia(time_machine, LUNES_13)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros_2], 50, maistro=el_maistro(g.obra)
    )
    _el_dia(time_machine, HOY)
    _destajo_de_muros_del_edificio_2(g)  # autorizado hoy: el 13 Muros 2 no era de nadie

    assert _memo_de_muros_2(g, LUNES_13) == D("1600")
    assert _memo_de_muros_2(g, HOY) == D("1600")
    client.force_login(g.direccion)
    for al in (LUNES_13, HOY):
        assert _memo_de_muros_2_en_la_pantalla(client, g, al) == "$1,600.00"
        assert _memo_de_muros_2_en_el_excel(client, g, al) == 1600


def test_el_saldo_inicial_de_lo_que_ese_dia_es_de_un_contratista_no_cuenta_en_el_memo(g):
    """El saldo inicial deja «Muros» y «Cimentación» del Edificio 2 al 50 y luego se autoriza un
    destajo de Muros 2: su saldo no tiene la marca de un contratista, pero ese día la pareja es de
    uno, así que no cuenta. Control: la cimentación, que no es de nadie, sí (960.032 al 50)."""
    control = _control(g)
    saldo_inicial.abrir(control, g.obra)
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50, g.cimentacion(2): 50})
    saldo_inicial.cerrar(control, g.obra)
    _destajo_de_muros_del_edificio_2(g)

    reporte = costo.por_partida(g.obra, HOY, lote=g.muros(2).lote, con_bolsa=True)

    filas = _filas(reporte)
    assert filas["Muros · Entrega de Edificio 2"][4] is None
    assert filas["Cimentación · Entrega de Edificio 2"][4] == D("480.016")


def test_el_memo_no_cuenta_lo_que_subio_un_contratista_aunque_un_cambio_le_quite_la_partida(
    g, time_machine, archivos_en_memoria
):
    """El destajo sube «Muros» del Edificio 2 de 0 a 50 el 13/10, un cambio autorizado el 15 la
    saca de su alcance sin que nadie la tome y el 20 un maistro la sube a 100: el memo es solo lo
    del maistro."""
    muros_2 = g.muros(2)
    _el_dia(time_machine, LUNES_13)
    destajo = _destajo_de_muros_del_edificio_2(g)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros_2], 50)  # del destajo
    _el_dia(time_machine, JUEVES_15)
    sale = contratos.proponer_cambio(
        _control(g), destajo, "Muros 2 lo termina la cuadrilla.", contratos.Sale([muros_2])
    )
    contratos.autorizar_cambio(g.direccion, sale)
    _el_dia(time_machine, HOY)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros_2], 100, maistro=el_maistro(g.obra)
    )

    assert _memo_de_muros_2(g, LUNES_13) is None  # del destajo: sin memo
    assert _memo_de_muros_2(g, JUEVES_15) == 0
    assert _memo_de_muros_2(g, HOY) == D("1600")


def test_filtrar_por_lote_deja_sus_partidas_y_sus_totales(armada):
    edificio_2 = armada.muros(2).lote

    reporte = costo.por_partida(armada.obra, HOY, lote=edificio_2, con_bolsa=True)

    assert list(_filas(reporte)) == [
        "Cimentación · Entrega de Edificio 2",
        "Muros · Entrega de Edificio 2",
    ]
    assert (reporte.total.ganado, reporte.total.real) == (D("5553.1111"), D("1150"))
    assert reporte.lote == edificio_2


def test_en_urbanizacion_cada_partida_va_sin_lote_y_se_filtra_por_presupuesto(archivos_en_memoria):
    g = arboleda(nivel_de_lotificacion=None)  # Edificios 1 a 3 como partidas, sin lotes
    edificio_1 = vigente.partidas(g.presupuesto)[0]
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [edificio_1], 100, maistro=el_maistro(g.obra)
    )

    reporte = costo.por_partida(g.obra, HOY, presupuesto=g.presupuesto, con_bolsa=True)

    assert [(r.partida.nombre, r.lote) for r in reporte.partidas] == [
        (str(p.renglon), None) for p in vigente.partidas(g.presupuesto)
    ]
    assert reporte.partidas[0].ganado == D("17772.4444")
    assert reporte.partidas[0].mano_de_obra == D("4160.032")


def test_una_retirada_con_salidas_sale_marcada_con_ganado_cero_y_su_consumo(
    g, almacenista, cemex, robledo, foto, cabo, archivos_en_memoria
):
    _recibir_cemento(g, almacenista, cemex, robledo, foto)
    muros_3 = g.muros(3)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), muros_3, D("2"), recibe=cabo)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros_3], 50, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    reporte = costo.por_partida(g.obra, HOY, con_bolsa=True)

    (retirada,) = [r for r in reporte.partidas if r.retirada]
    assert retirada.nombre == "Muros · Entrega de Edificio 3"
    assert (retirada.presupuesto, retirada.ganado, retirada.real) == (0, 0, D("400"))
    assert retirada.diferencia == D("400")
    assert retirada.mano_de_obra is None
    assert not retirada.lote_anterior
    assert reporte.total.real == D("400")


def test_una_retirada_cuyas_salidas_volvieron_enteras_al_almacen_no_sale(
    g, almacenista, cemex, robledo, foto, cabo
):
    _recibir_cemento(g, almacenista, cemex, robledo, foto)
    a_muros_3 = salidas.registrar(almacenista, g.insumo("MAT-CEM"), g.muros(3), D("2"), recibe=cabo)
    salidas.devolver(almacenista, a_muros_3, D("2"))
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»

    reporte = costo.por_partida(g.obra, HOY, con_bolsa=True)

    assert not [r for r in reporte.partidas if r.retirada]
    assert reporte.total.real == 0


def test_el_faltante_del_inventario_inicial_no_es_de_ninguna_partida(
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

    reporte = costo.por_partida(g.obra, HOY, con_bolsa=True)

    assert not [r for r in reporte.partidas if r.fuera_de_la_vigente]
    assert reporte.total.real == D("600")


def test_lo_cargado_a_la_partida_en_su_lote_anterior_sale_aparte_sin_llamarla_retirada(
    g, almacenista, cemex, robledo, foto, cabo
):
    _recibir_cemento(g, almacenista, cemex, robledo, foto)
    muros = g.muros(1)
    salidas.registrar(almacenista, g.insumo("MAT-CEM"), muros, D("2"), recibe=cabo)
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())  # «Muros» del 1 pasa al Edificio 2

    reporte = costo.por_partida(g.obra, HOY, con_bolsa=True)

    muros = PartidaDeControl.objects.get(pk=muros.pk)
    (anterior,) = [r for r in reporte.partidas if r.lote_anterior]
    assert (anterior.partida, anterior.nombre) == (muros, "Muros · Entrega de Edificio 1")
    assert not anterior.retirada  # la partida sigue en la vigente, en el Edificio 2
    assert (anterior.presupuesto, anterior.ganado, anterior.real) == (0, 0, D("400"))
    (vigente_en_el_2,) = [r for r in reporte.partidas if r.partida == muros and r is not anterior]
    assert (vigente_en_el_2.lote.nombre, vigente_en_el_2.real) == ("Entrega de Edificio 2", 0)


def test_el_pie_cuenta_los_renglones_pendientes_de_asignar_de_la_vigente():
    g = arboleda(con_partidas=False)
    partidas.elegir(_control(g), g.presupuesto, [renglon_de_opus(g.presupuesto, 21)])  # Muros

    # La cimentación de cada edificio queda sin partida de control.
    assert costo.por_partida(g.obra, HOY, con_bolsa=True).pendientes == 3
    assert costo.por_partida(g.obra, HOY, lote=g.muros(1).lote, con_bolsa=True).pendientes == 1


def test_el_fierro_el_molde_y_el_colado_de_un_muro_son_renglones_propios_con_su_ganado_y_su_real(
    cabo, archivos_en_memoria
):
    # «MURO N1» partido (ADR 0018) en dos edificios: molde $97 mil (todo mano de obra), fierro
    # $133 mil (100 pza de malla) y colado $215 mil (100 m3 de concreto).
    obra = crear_obra()
    control, almacenista = crear_usuario("control"), crear_usuario("almacenista")
    asignar(control, "control-de-obra", obra)
    asignar(almacenista, "almacenista", obra)
    muro = muro_partido(obra, control)
    molde, fierro, colado = (muro.en(p, 1) for p in muro.los_tres)
    for clave, costo_unitario, cantidad, partida in (
        ("MAT-MALLA", D("1200"), D("30"), fierro),
        ("MAT-CONC", D("2000"), D("5"), colado),
    ):
        insumo = Insumo.objects.get(obra=obra, clave=clave)
        libro.registrar_entrada(
            insumo,
            unidades.Cantidad(cantidad),
            costo_unitario=costo_unitario,
            origen=obra,
            quien=almacenista,
        )
        salidas.registrar(almacenista, insumo, partida, cantidad, recibe=cabo)
    for partida, paso in ((molde, 100), (fierro, 50), (colado, 25)):
        capturar_con_foto(
            archivos_en_memoria, control, obra, [partida], paso, maistro=el_maistro(obra)
        )

    reporte = costo.por_partida(obra, HOY, con_bolsa=True)

    assert {
        nombre: (presupuesto, paso, ganado, real)
        for nombre, (presupuesto, paso, ganado, real, _) in _filas(reporte).items()
    } == {
        "MURO N1 › Cimbra de muro · Entrega de Edificio 1": (D("97000"), 100, D("97000"), 0),
        "MURO N1 › Malla electrosoldada en muro · Entrega de Edificio 1": (
            D("133000"),
            50,
            D("66500"),
            D("36000"),
        ),
        "MURO N1 › Concreto en muro · Entrega de Edificio 1": (
            D("215000"),
            25,
            D("53750"),
            D("10000"),
        ),
        "MURO N1 › Cimbra de muro · Entrega de Edificio 2": (D("97000"), 0, 0, 0),
        "MURO N1 › Malla electrosoldada en muro · Entrega de Edificio 2": (D("133000"), 0, 0, 0),
        "MURO N1 › Concreto en muro · Entrega de Edificio 2": (D("215000"), 0, 0, 0),
    }
    # La mano de obra del memo es solo la del molde: el fierro y el colado no traen.
    assert reporte.mano_de_obra == D("97000")
    assert (reporte.total.ganado, reporte.total.real) == (D("217250"), D("46000"))
