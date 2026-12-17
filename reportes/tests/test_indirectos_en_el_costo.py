"""El renglón «Indirectos» del reporte de costo (#56, spec #36): su presupuesto es el total de la
bolsa de indirectos, no tiene ganado y su real es lo cargado a la fecha del reporte (los gastos
indirectos por su fecha y lo recibido de los artículos de indirectos por su recepción, sin IVA).
Su presupuesto entra al total y al % de costo; el redondeo de Opus, el ganado y el % físico no lo
cuentan. Lo ve todo el que abre el reporte, vea o no la bolsa de la obra.

Las obras de `test_costo`: la armada al martes 20 oct para la vista de la obra y la de por semanas
de `test_costo_por_semana` para la vista por semana, las dos con su fecha de corte el 1 oct y
semanas que empiezan en lunes. Sin indirectos:

- la armada tiene, con la bolsa al centavo, presupuesto total $53,691.7332, ganado $7,773.1111 y
  real $15,375.00; sin ella, presupuesto $53,317.3332 y real $15,255.00;
- la de por semanas acumula $13,175.00 con la bolsa y $13,055.00 sin ella.

`_cargar` les pone el % de indirectos en 6.03 (el total de la bolsa, $3,215.04) y estos cargos. Un
pedido a Cemex (el CA-9 del ticket) lleva garrafones y tóner de la bolsa de indirectos y cinta de la
bolsa de la obra.

    Cargo                                        Fecha                      Sin IVA  Semana
    Gasto «Renta de la oficina de obra»          mié 30 sep               $1,200.00  Antes de la app
    Gasto «Vigilancia nocturna»                  mar 14 oct                 $850.50  del 12 oct
    Gasto «Papelería»                            mié 21 oct                  $99.00  no cuenta al 20
    Garrafones (indirectos), 10 de 20 a $35.00   recibidos el mar 6 oct     $350.00  del 5 oct
    Tóner (indirectos), 1 a $480.00              recibido el mar 20 oct     $480.00  del 19 oct
    Cinta (bolsa de la obra), 2 rollos a $45.00  recibidos el mar 20 oct     $90.00  del 19 oct

La renta es de antes de la fecha de corte. Los gastos se capturan con el reloj en el jueves 22 oct
a las 10:00, hora de la app. Al 20 oct, lo cargado a la bolsa de indirectos es $2,880.50, y lo
recibido de la bolsa de la obra sube de $120.00 a $210.00.
"""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import bolsa, cotizaciones, devoluciones, pedidos, recepciones
from compras.cotizaciones import Precio
from compras.models import BolsaDelArticulo, RenglonDeRecepcion
from obras import indirectos
from pagos import gastos_indirectos
from reportes import costo, notas
from reportes.tests import test_costo as base
from reportes.tests import test_costo_por_semana as de_las_semanas
from reportes.tests.test_costo import HOY, _el_dia
from reportes.tests.test_excel import _bloque, _libro, _numero
from reportes.tests.test_excel import _filas as _filas_del_libro
from tests.a_la_hora import a_las
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

_hoy, g, armada, por_semanas = base._hoy, base.g, base.armada, de_las_semanas.por_semanas
almacenista, cemex, robledo, foto, cabo, rh, contabilidad = (
    base.almacenista,
    base.cemex,
    base.robledo,
    base.foto,
    base.cabo,
    base.rh,
    base.contabilidad,
)

MARTES_6 = datetime.date(2026, 10, 6)
LUNES_13 = datetime.date(2026, 10, 13)
MIERCOLES_14 = datetime.date(2026, 10, 14)
MIERCOLES_21 = datetime.date(2026, 10, 21)
JUEVES_22 = datetime.date(2026, 10, 22)
RENTA = ("Renta de la oficina de obra", datetime.date(2026, 9, 30), "1200.00")
VIGILANCIA = ("Vigilancia nocturna", datetime.date(2026, 10, 14), "850.50")
PAPELERIA = ("Papelería", datetime.date(2026, 10, 21), "99.00")


def _fijar(g, porcentaje: str = "6.03") -> None:
    """El % de indirectos de la obra, como lo fija dirección en la casa de la obra."""
    indirectos.fijar(g.direccion, g.obra, porcentaje)


def _pedir_ca_9(g, cemex, robledo):
    """Los garrafones (20) y el tóner (1) de la bolsa de indirectos y la cinta (2 rollos) de la
    bolsa de la obra, cotizados a Cemex a $35.00, $480.00 y $45.00, en un pedido."""
    indirectos_ = BolsaDelArticulo.INDIRECTOS
    garrafones = bolsa.pedir(
        g.residente, g.obra, "Garrafones de agua", "pza", D("20"), bolsa=indirectos_
    )
    toner = bolsa.pedir(g.residente, g.obra, "Tóner", "pza", D("1"), bolsa=indirectos_)
    cinta = bolsa.pedir(
        g.residente, g.obra, "Cinta de precaución", "rollo", D("2"), bolsa=BolsaDelArticulo.OBRA
    )
    cotizaciones.capturar(
        g.compras,
        g.obra,
        cemex,
        [Precio(garrafones, D("35")), Precio(toner, D("480")), Precio(cinta, D("45"))],
    )
    articulos = (garrafones, toner, cinta)
    propuesta = [r for r in pedidos.propuesta(g.obra, cemex) if r.fila in articulos]
    pedido = pedidos.crear(g.compras, g.obra, cemex, robledo, propuesta)
    return pedido, garrafones, toner, cinta


def _recibir(almacenista, pedido, foto, llegaron: dict) -> None:
    """El almacenista recibe de `pedido` lo de cada artículo de `llegaron`: {artículo: cantidad}."""
    recepciones.recibir(
        almacenista,
        pedido,
        {pedido.renglones.get(articulo=a): D(cantidad) for a, cantidad in llegaron.items()},
        ficha_de_la_foto=foto(pedido),
    )


def _devolver(almacenista, pedido, articulo, cantidad: str) -> None:
    """El almacenista devuelve al proveedor `cantidad` de lo recibido de `articulo`."""
    recibido = RenglonDeRecepcion.objects.get(renglon__pedido=pedido, renglon__articulo=articulo)
    devoluciones.devolver(
        almacenista, recibido.recepcion, {recibido: D(cantidad)}, motivo="Llegaron rotos"
    )


def _con_garrafones_devueltos(g, almacenista, cemex, robledo, foto, time_machine) -> None:
    """El % en 6.03; 10 garrafones recibidos el martes 6 oct ($350.00) y 4 de ellos devueltos al
    proveedor el miércoles 14 oct ($140.00). El reloj queda en `HOY`."""
    _fijar(g)
    _el_dia(time_machine, MARTES_6)
    pedido, garrafones, _, _ = _pedir_ca_9(g, cemex, robledo)
    _recibir(almacenista, pedido, foto, {garrafones: "10"})
    _el_dia(time_machine, MIERCOLES_14)
    _devolver(almacenista, pedido, garrafones, "4")
    _el_dia(time_machine, HOY)


def _capturar(contabilidad, obra, time_machine, *gastos) -> None:
    """Contabilidad captura `gastos` con el reloj en el jueves 22 oct a las 10:00."""
    a_las(time_machine, JUEVES_22)
    for concepto, fecha, monto in gastos:
        gastos_indirectos.capturar(contabilidad, obra, concepto, fecha, D(monto))


def _cargar(g, almacenista, cemex, robledo, foto, contabilidad, time_machine) -> None:
    """El % en 6.03 y los cargos del docstring del módulo."""
    _fijar(g)
    _el_dia(time_machine, MARTES_6)
    pedido, garrafones, toner, cinta = _pedir_ca_9(g, cemex, robledo)
    _recibir(almacenista, pedido, foto, {garrafones: "10"})
    _el_dia(time_machine, HOY)
    _recibir(almacenista, pedido, foto, {toner: "1", cinta: "2"})
    _capturar(contabilidad, g.obra, time_machine, RENTA, VIGILANCIA, PAPELERIA)


@pytest.fixture
def cargada(armada, almacenista, cemex, robledo, foto, contabilidad, time_machine):
    """La obra armada con el % y los cargos, y el reloj en el jueves 22 oct."""
    _cargar(armada, almacenista, cemex, robledo, foto, contabilidad, time_machine)
    return armada


@pytest.fixture
def por_semanas_cargada(por_semanas, almacenista, cemex, robledo, foto, contabilidad, time_machine):
    """La de por semanas con el % y los cargos, y el reloj en el jueves 22 oct."""
    _cargar(por_semanas, almacenista, cemex, robledo, foto, contabilidad, time_machine)
    return por_semanas


def _de(reporte, nombre: str) -> costo.RenglonDelCosto:
    (renglon,) = [r for r in reporte.renglones if r.nombre == nombre]
    return renglon


def _cifras(renglon) -> tuple:
    return (renglon.presupuesto, renglon.ganado, renglon.real)


# La vista de la obra.


def test_al_20_oct_el_renglon_lleva_el_total_de_la_bolsa_sin_ganado_y_lo_cargado(cargada):
    reporte = costo.de_la_obra(cargada.obra, HOY, con_bolsa=True)

    # Sin la papelería del 21 oct: con ella serían $2,979.50.
    assert _cifras(_de(reporte, notas.INDIRECTOS)) == (D("3215.04"), None, D("2880.50"))


def test_al_lunes_13_oct_el_real_es_la_renta_y_los_garrafones(cargada):
    reporte = costo.de_la_obra(cargada.obra, LUNES_13, con_bolsa=True)

    assert _de(reporte, notas.INDIRECTOS).real == D("1550.00")


def test_al_21_oct_el_real_lleva_la_papeleria_de_ese_dia(cargada):
    reporte = costo.de_la_obra(cargada.obra, MIERCOLES_21, con_bolsa=True)

    # El gasto con la fecha del día del reporte cuenta: sin él serían $2,880.50.
    assert _de(reporte, notas.INDIRECTOS).real == D("2979.50")


def test_lo_devuelto_al_proveedor_resta_del_real_desde_el_dia_de_la_devolucion(
    armada, almacenista, cemex, robledo, foto, time_machine
):
    _con_garrafones_devueltos(armada, almacenista, cemex, robledo, foto, time_machine)

    antes = costo.de_la_obra(armada.obra, LUNES_13, con_bolsa=True)
    despues = costo.de_la_obra(armada.obra, HOY, con_bolsa=True)

    # Los 4 garrafones devueltos el 14 oct restan $140.00: sumándolos serían $490.00.
    assert _de(antes, notas.INDIRECTOS).real == D("350.00")
    assert _de(despues, notas.INDIRECTOS).real == D("210.00")
    assert despues.total.real == D("15585.00")  # los $15,375.00 que traía más $210.00


def test_con_la_bolsa_su_presupuesto_entra_al_total_y_el_ganado_es_el_mismo(cargada):
    reporte = costo.de_la_obra(cargada.obra, HOY, con_bolsa=True)

    total = reporte.total
    assert (total.presupuesto, total.ganado, total.real, total.diferencia) == (
        D("56906.7732"),
        D("7773.1111"),
        D("18345.50"),
        D("10572.3889"),
    )
    assert _de(reporte, notas.BOLSA_DE_LA_OBRA).real == D("210.00")
    assert _de(reporte, notas.INDIRECTOS).real == D("2880.50")


def test_sin_la_bolsa_su_presupuesto_tambien_entra_al_total(cargada):
    reporte = costo.de_la_obra(cargada.obra, HOY, con_bolsa=False)

    assert (reporte.total.presupuesto, reporte.total.real) == (D("56532.3732"), D("18135.50"))


def test_el_redondeo_de_opus_no_cuenta_los_indirectos(cargada):
    reporte = costo.de_la_obra(cargada.obra, HOY, con_bolsa=True)

    # Restándole el presupuesto total con los indirectos daría -3,216.3732.
    assert (reporte.importe_de_opus, reporte.redondeo_de_opus) == (D("53690.40"), D("-1.3332"))


def test_al_0_por_ciento_y_sin_nada_cargado_no_hay_renglon(armada):
    reporte = costo.de_la_obra(armada.obra, HOY, con_bolsa=True)

    nombres = [r.nombre for r in reporte.renglones]
    assert notas.INDIRECTOS not in nombres
    assert reporte.indirectos is None
    assert notas.SIN_PARTIDA_DE_CONTROL in nombres  # control: el de lo sin partida sí sale


def test_al_0_por_ciento_con_solo_la_renta_el_renglon_sale(armada, contabilidad, time_machine):
    _capturar(contabilidad, armada.obra, time_machine, RENTA)

    reporte = costo.de_la_obra(armada.obra, HOY, con_bolsa=True)

    assert _cifras(_de(reporte, notas.INDIRECTOS)) == (D("0.00"), None, D("1200.00"))


def test_al_6_03_por_ciento_sin_nada_cargado_el_renglon_sale_en_cero(armada):
    _fijar(armada)

    reporte = costo.de_la_obra(armada.obra, HOY, con_bolsa=True)

    assert _cifras(_de(reporte, notas.INDIRECTOS)) == (D("3215.04"), None, D("0.00"))


def _pantalla(client, usuario, vista: str, obra, al=HOY) -> str:
    client.force_login(usuario)
    return client.get(reverse(vista, args=[obra.pk]), {"al": al.isoformat()}).text


def test_contabilidad_que_no_ve_la_bolsa_ve_el_renglon_de_indirectos(client, cargada, contabilidad):
    html = _pantalla(client, contabilidad, "reportes:obra", cargada.obra)

    renglon = texto(elemento(html, "[data-renglon-de-indirectos]"))
    assert "Indirectos" in renglon
    assert "$3,215.04" in renglon
    assert "$2,880.50" in renglon
    assert "data-renglon-de-la-bolsa" not in html


def test_direccion_ve_los_dos_renglones(client, cargada):
    html = _pantalla(client, cargada.direccion, "reportes:obra", cargada.obra)

    renglon = texto(elemento(html, "[data-renglon-de-indirectos]"))
    assert "$3,215.04" in renglon
    assert "$2,880.50" in renglon
    assert "$210.00" in texto(elemento(html, "[data-renglon-de-la-bolsa]"))


# El presupuesto ganado y el % físico no cambian.


def test_el_ganado_no_cambia_con_los_gastos_y_los_articulos_y_el_real_si(
    armada, almacenista, cemex, robledo, foto, contabilidad, time_machine
):
    antes = costo.de_la_obra(armada.obra, HOY, con_bolsa=True).total

    _cargar(armada, almacenista, cemex, robledo, foto, contabilidad, time_machine)

    despues = costo.de_la_obra(armada.obra, HOY, con_bolsa=True).total
    assert antes.ganado == despues.ganado == D("7773.1111")
    # Control: el real sí sube.
    assert (antes.real, despues.real) == (D("15375.00"), D("18345.50"))


def _de_avance(client, g) -> str:
    client.force_login(g.direccion)
    html = client.get(reverse("avance:obra", args=[g.obra.pk])).text
    return re.search(r">([\d.]+ %)<", elemento(html, "[data-avance-fisico]")).group(1)


def test_el_fisico_de_por_semana_y_el_de_avance_no_cambian(
    client, por_semanas, almacenista, cemex, robledo, foto, contabilidad, time_machine
):
    antes = costo.por_semana(por_semanas.obra, HOY, con_bolsa=True)
    de_avance_antes = _de_avance(client, por_semanas)

    _cargar(por_semanas, almacenista, cemex, robledo, foto, contabilidad, time_machine)

    despues = costo.por_semana(por_semanas.obra, HOY, con_bolsa=True)
    assert round(antes.filas[-1].fisico, 4) == round(despues.filas[-1].fisico, 4) == D("14.5790")
    assert de_avance_antes == _de_avance(client, por_semanas) == "14.6 %"
    # Control: el real sí sube.
    assert (antes.filas[-1].real_acumulado, despues.filas[-1].real_acumulado) == (
        D("13175.00"),
        D("16145.50"),
    )


# La vista por semana.

LUNES_28_SEP = datetime.date(2026, 9, 28)
LUNES_5 = datetime.date(2026, 10, 5)
LUNES_12 = datetime.date(2026, 10, 12)
LUNES_19 = datetime.date(2026, 10, 19)


def _filas(reporte) -> list[tuple]:
    return [(f.semana and f.semana.inicio, f.real, f.real_acumulado) for f in reporte.filas]


def _semana(reporte, inicio: datetime.date) -> costo.DeLaSemana:
    (fila,) = [f for f in reporte.filas if (f.semana and f.semana.inicio) == inicio]
    return fila


def test_al_20_oct_cada_cargo_cae_en_su_semana_y_la_renta_antes_de_la_app(por_semanas_cargada):
    reporte = costo.por_semana(por_semanas_cargada.obra, HOY, con_bolsa=True)

    # Sin los cargos: 6,905, 600, 0 y 5,670. La papelería del 21 oct no sale en ninguna fila.
    assert _filas(reporte) == [
        (None, D("8105.00"), D("8105.00")),
        (LUNES_5, D("950.00"), D("9055.00")),
        (LUNES_12, D("850.50"), D("9905.50")),
        (LUNES_19, D("6240.00"), D("16145.50")),
    ]


def test_al_21_oct_la_semana_del_19_lleva_la_papeleria_de_ese_dia(por_semanas_cargada):
    reporte = costo.por_semana(por_semanas_cargada.obra, MIERCOLES_21, con_bolsa=True)

    # Los $6,240.00 del 20 oct más los $99.00 del gasto con la fecha del día del reporte.
    assert _semana(reporte, LUNES_19).real == D("6339.00")
    assert reporte.filas[-1].real_acumulado == D("16244.50")


def test_lo_devuelto_al_proveedor_resta_en_la_semana_de_la_devolucion(
    por_semanas, almacenista, cemex, robledo, foto, time_machine
):
    _con_garrafones_devueltos(por_semanas, almacenista, cemex, robledo, foto, time_machine)

    reporte = costo.por_semana(por_semanas.obra, HOY, con_bolsa=True)

    # Sin indirectos: 6,905, 600, 0 y 5,670. Los garrafones llegan en la semana del 5 oct y los
    # 4 devueltos restan en la del 12 oct; sumándolos, esa semana daría $140.00.
    assert _filas(reporte) == [
        (None, D("6905.00"), D("6905.00")),
        (LUNES_5, D("950.00"), D("7855.00")),
        (LUNES_12, D("-140.00"), D("7715.00")),
        (LUNES_19, D("5670.00"), D("13385.00")),
    ]


def test_antes_de_la_app_lleva_su_parte_de_gastos_indirectos(por_semanas_cargada):
    antes = costo.por_semana(por_semanas_cargada.obra, HOY, con_bolsa=True).antes_de_la_app

    assert (
        antes.compras_previas - antes.descontado,
        antes.nomina_previa,
        antes.inventario_inicial,
        antes.ya_estimado,
        antes.gastos_indirectos,
    ) == (D("2705.00"), D("3000.00"), D("200.00"), D("1000.00"), D("1200.00"))
    assert antes.real == D("8105.00")


def test_un_gasto_del_dia_de_la_fecha_de_corte_cae_en_su_semana(g, contabilidad, time_machine):
    _capturar(contabilidad, g.obra, time_machine, ("Fianza", g.obra.fecha_de_corte, "500.00"))

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert g.obra.fecha_de_corte == datetime.date(2026, 10, 1)
    assert _semana(reporte, LUNES_28_SEP).real == D("500.00")
    assert reporte.antes_de_la_app.gastos_indirectos == 0
    assert reporte.filas[0].real == 0


def test_los_garrafones_recibidos_antes_de_la_fecha_de_corte_caen_en_su_semana(
    g, almacenista, cemex, robledo, foto, time_machine
):
    _el_dia(time_machine, datetime.date(2026, 9, 29))  # martes
    pedido, garrafones, _, _ = _pedir_ca_9(g, cemex, robledo)
    _recibir(almacenista, pedido, foto, {garrafones: "10"})
    _el_dia(time_machine, HOY)

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert _semana(reporte, LUNES_28_SEP).real == D("350.00")
    assert reporte.filas[0].real == 0  # no van a «Antes de la app»


def test_el_toner_recibido_el_domingo_a_las_23_30_cae_en_la_semana_de_ese_domingo(
    g, almacenista, cemex, robledo, foto, time_machine
):
    a_las(time_machine, datetime.date(2026, 10, 18), 23, 30)  # 05:30 del 19 oct en UTC
    pedido, _, toner, _ = _pedir_ca_9(g, cemex, robledo)
    _recibir(almacenista, pedido, foto, {toner: "1"})
    _el_dia(time_machine, HOY)

    reporte = costo.por_semana(g.obra, HOY, con_bolsa=True)

    assert _semana(reporte, LUNES_12).real == D("480.00")
    assert _semana(reporte, LUNES_19).real == 0


@pytest.mark.parametrize("con_bolsa", [True, False])
@pytest.mark.parametrize("al", [LUNES_13, HOY])
def test_la_ultima_fila_acumula_lo_mismo_que_la_vista_de_la_obra(
    por_semanas_cargada, al, con_bolsa
):
    de_la_obra = costo.de_la_obra(por_semanas_cargada.obra, al, con_bolsa=con_bolsa)

    reporte = costo.por_semana(por_semanas_cargada.obra, al, con_bolsa=con_bolsa)

    assert reporte.filas[-1].real_acumulado == de_la_obra.total.real
    assert reporte.presupuesto == de_la_obra.total.presupuesto


def test_con_la_bolsa_el_de_costo_divide_entre_el_total_mas_los_indirectos(por_semanas_cargada):
    reporte = costo.por_semana(por_semanas_cargada.obra, HOY, con_bolsa=True)

    assert reporte.presupuesto == D("56906.7732")
    # $16,145.50 entre $56,906.7732; sin sumar los indirectos al divisor daría 30.0707.
    assert round(reporte.filas[-1].de_costo, 4) == D("28.3718")


def test_sin_la_bolsa_el_de_costo_tambien_suma_los_indirectos(por_semanas_cargada):
    reporte = costo.por_semana(por_semanas_cargada.obra, HOY, con_bolsa=False)

    assert reporte.presupuesto == D("56532.3732")
    ultima = reporte.filas[-1]
    assert ultima.real_acumulado == D("15935.50")  # sin la cinta
    # Sin sumar los indirectos al divisor daría 29.8880.
    assert round(ultima.de_costo, 4) == D("28.1883")


# La vista por partida no lleva indirectos.


def test_la_vista_por_partida_no_lleva_indirectos(cargada):
    reporte = costo.por_partida(cargada.obra, HOY, con_bolsa=True)

    assert reporte.total.real == D("3655.00")
    # Control: la vista de la obra sí los lleva.
    de_la_obra = costo.de_la_obra(cargada.obra, HOY, con_bolsa=True)
    assert _de(de_la_obra, notas.INDIRECTOS).real == D("2880.50")


@pytest.mark.parametrize("con_bolsa", [True, False])
def test_la_nota_del_real_por_partida_dice_que_los_indirectos_son_de_la_obra(cargada, con_bolsa):
    reporte = costo.por_partida(cargada.obra, HOY, con_bolsa=con_bolsa)

    nota = notas.por_partida(reporte).real

    assert "los indirectos" in nota
    assert "son de la obra: están en su vista" in nota


# El Excel lleva lo mismo que la pantalla.


def _del_excel(client, usuario, vista: str, obra, al=HOY) -> list[tuple]:
    client.force_login(usuario)
    return _filas_del_libro(_libro(client.get(reverse(vista, args=[obra.pk]), {"al": al})))


def test_el_excel_de_la_obra_lleva_la_fila_de_indirectos(client, cargada):
    filas = _del_excel(client, cargada.direccion, "reportes:obra_excel", cargada.obra)

    (fila,) = [f for f in _bloque(filas, "Tipo de insumo") if f[0] == notas.INDIRECTOS]
    assert (_numero(fila[1]), fila[2], _numero(fila[3])) == (D("3215.04"), None, D("2880.50"))
    assert fila[6] == notas.DE_INDIRECTOS


def test_el_excel_por_semana_lleva_las_filas_y_los_gastos_indirectos_de_antes(
    client, por_semanas_cargada
):
    obra = por_semanas_cargada.obra

    filas = _del_excel(client, por_semanas_cargada.direccion, "reportes:semanas_excel", obra)

    semanas = [(f[0], _numero(f[3]), _numero(f[6])) for f in _bloque(filas, "Semana del")]
    assert semanas == [
        (notas.ANTES_DE_LA_APP, D("8105.00"), D("8105.00")),
        (datetime.datetime(2026, 10, 5), D("950.00"), D("9055.00")),
        (datetime.datetime(2026, 10, 12), D("850.50"), D("9905.50")),
        (datetime.datetime(2026, 10, 19), D("6240.00"), D("16145.50")),
    ]
    de_antes = {f[0]: f[1] for f in _bloque(filas, notas.ANTES_DE_LA_APP, "Importe")}
    assert _numero(de_antes["Gastos indirectos"]) == D("1200.00")
    assert _numero(de_antes["Nómina previa"]) == D("3000.00")  # control: lo que ya traía


# Los textos.


def test_la_nota_del_renglon_dice_de_donde_salen_su_presupuesto_y_su_real(client, cargada):
    html = _pantalla(client, cargada.direccion, "reportes:obra", cargada.obra)

    nota = texto(elemento(html, "[data-renglon-de-indirectos]"))
    assert (
        "Su presupuesto es el % de indirectos sobre el importe de Opus sin la bolsa de la obra; "
        "su real, lo recibido de artículos de indirectos y los gastos indirectos, sin IVA."
    ) in nota


def test_a_quien_no_ve_la_bolsa_la_nota_del_renglon_no_la_nombra(client, cargada, contabilidad):
    html = _pantalla(client, contabilidad, "reportes:obra", cargada.obra)

    nota = texto(elemento(html, "[data-renglon-de-indirectos]"))
    assert "bolsa" not in nota
    # Control: dice lo mismo de su presupuesto y de su real.
    assert (
        "Su presupuesto es el % de indirectos sobre el importe de Opus; su real, lo recibido de "
        "artículos de indirectos y los gastos indirectos, sin IVA."
    ) in nota


def test_la_nota_del_redondeo_de_opus_dice_que_los_indirectos_no_son_de_opus(cargada, armada):
    con_ellos = notas.de_la_obra(costo.de_la_obra(cargada.obra, HOY, con_bolsa=True))

    assert "$53,690.40" in con_ellos.redondeo_de_opus
    assert "los indirectos, que no son de Opus" in con_ellos.redondeo_de_opus


def test_sin_indirectos_la_nota_del_redondeo_no_los_nombra(armada):
    sin_ellos = notas.de_la_obra(costo.de_la_obra(armada.obra, HOY, con_bolsa=True))

    assert "indirectos" not in sin_ellos.redondeo_de_opus
    assert "$53,690.40" in sin_ellos.redondeo_de_opus  # control: la nota sale


def test_las_notas_de_la_vista_por_semana_nombran_los_indirectos(client, por_semanas_cargada):
    obra = por_semanas_cargada.obra

    html = _pantalla(client, por_semanas_cargada.direccion, "reportes:semanas", obra)

    semanas = texto(elemento(html, "[data-nota-de-las-semanas]"))
    assert "lo recibido de indirectos" in semanas
    assert "los gastos indirectos" in semanas
    antes = texto(elemento(html, "[data-antes-de-la-app]"))
    assert "los gastos indirectos de antes de la fecha de corte ($1,200.00)" in antes
    assert "la nómina previa ($3,000.00)" in antes  # control: lo que ya nombraba
    porcentajes = texto(elemento(html, "[data-base-de-los-porcentajes]"))
    assert (
        "El % de costo es el real entre el presupuesto total de la versión vigente con la bolsa de "
        "la obra al centavo más la bolsa de indirectos, $56,906.77."
    ) in porcentajes


def test_a_quien_no_ve_la_bolsa_el_de_costo_tambien_dice_que_suma_los_indirectos(
    client, por_semanas_cargada, contabilidad
):
    obra = por_semanas_cargada.obra

    html = _pantalla(client, contabilidad, "reportes:semanas", obra)

    porcentajes = texto(elemento(html, "[data-base-de-los-porcentajes]"))
    assert (
        "El % de costo es el real entre el presupuesto total de la versión vigente más la bolsa "
        "de indirectos, $56,532.37."
    ) in porcentajes
    assert "sin la bolsa" not in porcentajes  # control: no nombra la de la obra
    assert "con la bolsa de la obra al centavo" not in porcentajes
