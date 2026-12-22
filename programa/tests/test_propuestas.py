"""Requisición propuesta desde el programa de suministros (#217, ADR 0013): por insumo, necesidad
de la semana - existencia - pedido sin recibir, repartida entre las partidas que lo piden; una por
obra y semana, editable salvo los cargos de lo propuesto, y al enviarla una requisición más.

En la obra sintética (`compras.tests.utiles.arboleda`) la explosión de «Muros» en cada lote lleva
4 bulto de cemento gris (MAT-CEM), 0.8 m3 de arena (MAT-ARE) y 2 hora de revolvedora (EQ-REV). Hoy
es el martes 20/10/2026 (`conftest`): la semana 1 es la del 26/10/2026."""

from decimal import Decimal as D

import pytest

from almacen import libro, unidades
from almacen.models import TipoDeDocumento
from avance.tests.utiles import el_maistro
from compras import propuestas as de_compras
from compras import requisiciones, saldo
from compras.models import EstadoDeRequisicion, RenglonDeRequisicion, Requisicion
from compras.tests.utiles import arboleda, renglon_repetido
from presupuesto.models import InsumoPorUnidad
from programa import propuestas, semanas
from programa.tests.test_suministros import _capturar, _congelada, _pedir
from programa.tests.utiles import programar
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _semana(g, n: int = 1):
    return semanas.visibles(g.obra)[n]


def _entrada(g, clave: str, cantidad: D) -> None:
    libro.registrar_entrada(
        g.insumo(clave),
        unidades.Cantidad(cantidad),
        costo_unitario=D("1"),
        origen=g.obra,
        quien=g.compras,
    )


def _de(propuesta, clave: str) -> list[tuple[object, D]]:
    """[(partida, cantidad)] de los renglones de un insumo, en orden de pk."""
    return [
        (r.partida, r.cantidad)
        for r in propuesta.renglones.filter(insumo__clave=clave).select_related("partida")
    ]


def _editar(g, renglon, cantidad: D, **como):
    """«Editar cantidades» del insumo del renglón, con solo la cantidad de ese renglón escrita
    (`requisiciones.editar_cantidades`; `como`: su `motivo` y su `unidad`)."""
    return requisiciones.editar_cantidades(
        g.residente, renglon.requisicion, renglon.insumo, {renglon.pk: cantidad}, **como
    )


def test_la_cantidad_es_la_necesidad_menos_la_existencia_y_lo_pedido_sin_recibir(g):
    uno, dos, tres = g.muros(1), g.muros(2), g.muros(3)
    for partida, paso in ((uno, 100), (dos, 100), (tres, 50)):
        programar(g.residente, g.obra, partida, 1, paso)  # cemento: 4 + 4 + 2 = 10
    _entrada(g, "MAT-CEM", D("3"))
    _pedir(g, g.insumo("MAT-CEM"), g.cimentacion(1), D("4"))  # pedido sin recibir

    propuesta = propuestas.generar(g.obra, _semana(g))

    # 10 - 3 - 4 = 3, repartido en proporción a lo que pide cada partida (4, 4 y 2).
    assert _de(propuesta, "MAT-CEM") == [(uno, D("1.2")), (dos, D("1.2")), (tres, D("0.6"))]
    assert propuesta.estado == EstadoDeRequisicion.PROPUESTA
    assert propuesta.semana == _semana(g).inicio and propuesta.pedida_por is None
    assert {r.cantidad_propuesta for r in propuesta.renglones.filter(insumo__clave="MAT-CEM")} == {
        D("1.2"),
        D("0.6"),
    }


def test_el_insumo_que_la_existencia_ya_cubre_no_entra(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)  # cemento: 4
    _entrada(g, "MAT-CEM", D("8"))

    propuesta = propuestas.generar(g.obra, _semana(g))

    assert _de(propuesta, "MAT-CEM") == []
    assert _de(propuesta, "MAT-ARE") == [(g.muros(1), D("0.8"))]


def test_el_reparto_es_proporcional_a_lo_que_pide_cada_partida_con_cuatro_decimales(g):
    uno, dos, tres = g.muros(1), g.muros(2), g.muros(3)
    programar(g.residente, g.obra, uno, 1, 75)  # cemento: 3
    programar(g.residente, g.obra, dos, 1, 50)  # cemento: 2
    programar(g.residente, g.obra, tres, 1, 25)  # cemento: 1
    _entrada(g, "MAT-CEM", D("5"))

    propuesta = propuestas.generar(g.obra, _semana(g))

    # 1 en 3:2:1, de 0.0001 en 0.0001: lo que sobra del redondeo va a la más lejos de lo suyo.
    assert _de(propuesta, "MAT-CEM") == [
        (uno, D("0.5")),
        (dos, D("0.3333")),
        (tres, D("0.1667")),
    ]
    # La regla con las cifras del criterio: 3 entre partidas que piden 6 y 4.
    assert requisiciones.repartir(D("3.0000"), [D(6), D(4)], [D(6), D(4)]) == [D("1.8"), D("1.2")]


def test_sin_nada_que_requisitar_no_se_genera(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    for clave, cantidad in (("MAT-CEM", "4"), ("MAT-ARE", "1"), ("EQ-REV", "2")):
        _entrada(g, clave, D(cantidad))

    with pytest.raises(de_compras.PropuestaRechazada, match="no deja nada que requisitar"):
        propuestas.generar(g.obra, _semana(g))
    assert not Requisicion.objects.exists()


def test_generar_otra_vez_la_misma_semana_pide_confirmar_y_descarta_lo_editado(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    primera = propuestas.generar(g.obra, _semana(g))
    cemento = primera.renglones.get(insumo__clave="MAT-CEM")
    _editar(g, cemento, D("3"))

    with pytest.raises(de_compras.YaHayPropuesta) as error:
        propuestas.generar(g.obra, _semana(g))
    assert error.value.propuesta == primera
    assert Requisicion.objects.count() == 1

    nueva = propuestas.generar(g.obra, _semana(g), reemplazar=True)

    assert not Requisicion.objects.filter(pk=primera.pk).exists()
    assert not RenglonDeRequisicion.objects.filter(pk=cemento.pk).exists()
    assert _de(nueva, "MAT-CEM") == [(g.muros(1), D("4"))]  # no conserva el 3 editado


def test_un_residente_con_borrador_abierto_genera_y_envia_la_propuesta(g):
    borrador = requisiciones.crear(g.residente, g.obra)
    otra = arboleda(obra="Los Fresnos", sufijo="-fresnos")
    programar(otra.residente, otra.obra, otra.muros(1), 1, 100)
    propuestas.generar(otra.obra, _semana(otra))  # otra obra con propuesta no estorba
    programar(g.residente, g.obra, g.muros(1), 1, 100)

    propuesta = propuestas.generar(g.obra, _semana(g))
    requisiciones.enviar(g.residente, propuesta)

    propuesta.refresh_from_db()
    assert propuesta.estado == EstadoDeRequisicion.ENVIADA
    assert propuesta.pedida_por == g.residente and propuesta.folio == "R-1"
    assert requisiciones.borrador_de(g.residente, g.obra) == borrador


def test_editar_lo_propuesto_no_cambia_su_cargo_y_lo_agregado_lleva_el_cargo_elegido(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    programar(g.residente, g.obra, g.muros(2), 1, 100)
    propuesta = propuestas.generar(g.obra, _semana(g))
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM", partida=g.muros(1))

    _editar(g, cemento, D("3"))

    cemento.refresh_from_db()
    assert (cemento.cantidad, cemento.partida, cemento.lote) == (
        D("3"),
        g.muros(1),
        g.muros(1).lote,
    )
    (agregado,) = requisiciones.agregar(propuesta, [g.cimentacion(2)], g.insumo("MAT-CEM"), D("1"))
    assert agregado.partida == g.cimentacion(2) and agregado.lote == g.cimentacion(2).lote
    assert agregado.cantidad_propuesta is None


def test_la_cantidad_y_la_unidad_de_un_renglon_propuesto_se_cambian(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    propuesta = propuestas.generar(g.obra, _semana(g))
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")
    tonelada = unidades.definir(g.compras, g.insumo("MAT-CEM"), "tonelada", D("20"))

    _editar(g, cemento, D("0.15"), unidad=tonelada)

    cemento.refresh_from_db()
    assert (cemento.cantidad, cemento.unidad, cemento.cantidad_en_opus) == (
        D("0.15"),
        "tonelada",
        D("3"),
    )
    assert (cemento.partida, cemento.cantidad_propuesta) == (g.muros(1), D("4"))  # no cambian


def test_si_el_programa_cambia_despues_de_generar_se_marca_el_renglon_y_se_avisa(g):
    uno, dos = g.muros(1), g.muros(2)
    programar(g.residente, g.obra, uno, 1, 50)
    programar(g.residente, g.obra, dos, 1, 50)
    propuesta = propuestas.generar(g.obra, _semana(g))
    assert de_compras.revision(propuesta).cambio is False

    programar(g.residente, g.obra, uno, 1, 100)  # sube de 50 a 100

    revision = de_compras.revision(propuesta)
    assert revision.cambio is True
    marcados = set(propuesta.renglones.filter(pk__in=revision.renglones).values_list("partida"))
    assert marcados == {(uno.pk,)}  # cemento, arena y revolvedora de Muros 1; Muros 2 no
    assert len(revision.renglones) == 3
    assert f"?semana={_semana(g).inicio.isoformat()}" in revision.enlace


def test_una_existencia_nueva_no_es_un_cambio_del_programa(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    propuesta = propuestas.generar(g.obra, _semana(g))

    _entrada(g, "MAT-CEM", D("2"))

    assert de_compras.revision(propuesta).cambio is False


def test_el_avance_capturado_despues_de_generar_no_es_un_cambio_del_programa(
    g, archivos_en_memoria
):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)  # sin semana anterior: de 0 (el avance) a 50
    propuesta = propuestas.generar(g.obra, _semana(g))

    # el avance sube; el programa, no
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )

    assert de_compras.revision(propuesta).cambio is False
    programar(g.residente, g.obra, muros, 1, 75)  # el programa sí cambia
    revision = de_compras.revision(propuesta)
    assert revision.cambio is True and len(revision.renglones) == 3


def test_la_propuesta_parte_del_avance_que_rebasa_la_semana_anterior_programada(
    g, archivos_en_memoria
):
    uno = g.muros(1)
    _congelada(g, uno, 0, 25)
    programar(g.residente, g.obra, uno, 1, 100)
    _capturar(g, archivos_en_memoria, uno, 75)

    propuesta = propuestas.generar(g.obra, _semana(g))

    assert _de(propuesta, "MAT-CEM") == [(uno, D("1"))]  # de 75 a 100 %, no de 25


def test_la_generada_antes_de_capturar_sigue_igual_y_sin_avisar(g, archivos_en_memoria):
    uno = g.muros(1)
    _congelada(g, uno, 0, 25)
    programar(g.residente, g.obra, uno, 1, 100)
    propuesta = propuestas.generar(g.obra, _semana(g))
    assert _de(propuesta, "MAT-CEM") == [(uno, D("3"))]

    _capturar(g, archivos_en_memoria, uno, 75)

    assert de_compras.revision(propuesta).cambio is False
    assert _de(propuesta, "MAT-CEM") == [(uno, D("3"))]
    # La de hoy ya pediría 1: la revisión partió del avance guardado al generarla.
    assert _de(propuestas.generar(g.obra, _semana(g), reemplazar=True), "MAT-CEM") == [
        (uno, D("1"))
    ]


def test_lo_agregado_a_mano_no_se_marca_aunque_cambie_lo_que_pide_su_cargo(g):
    """Donde el programa no propuso el insumo (ADR 0026: donde sí, lo agregado se le suma)."""
    uno, cimentacion = g.muros(1), g.cimentacion(1)
    programar(g.residente, g.obra, uno, 1, 50)
    propuesta = propuestas.generar(g.obra, _semana(g))
    (a_mano,) = requisiciones.agregar(propuesta, [cimentacion], g.insumo("MAT-CEM"), D("1"))

    programar(g.residente, g.obra, uno, 1, 100)
    programar(g.residente, g.obra, cimentacion, 1, 100)  # ahora su cargo también pide cemento

    revision = de_compras.revision(propuesta)
    assert revision.cambio is True
    assert a_mano.pk not in revision.renglones and len(revision.renglones) == 3


@pytest.fixture
def con_4_propuestos(g):
    """La propuesta de «Muros» del Edificio 1 completa: 4 bulto de cemento propuestos."""
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    return propuestas.generar(g.obra, _semana(g))


def _cemento(propuesta) -> list[tuple[object, D, D | None, str]]:
    """(partida, cantidad, cantidad propuesta, motivo) de cada renglón de cemento, por pk."""
    return [
        (r.partida, r.cantidad, r.cantidad_propuesta, r.motivo_de_exceso)
        for r in propuesta.renglones.filter(insumo__clave="MAT-CEM").order_by("pk")
    ]


def test_sumar_donde_el_programa_propuso_conserva_lo_propuesto(g, con_4_propuestos):
    (sumado,) = requisiciones.agregar(
        con_4_propuestos, [g.muros(1)], g.insumo("MAT-CEM"), D("1"), motivo="Merma"
    )

    assert _cemento(con_4_propuestos) == [(g.muros(1), D("5"), D("4"), "Merma")]
    assert sumado.es_propuesto


def test_donde_el_programa_no_propuso_el_insumo_lo_agregado_va_aparte(g, con_4_propuestos):
    requisiciones.agregar(con_4_propuestos, [g.cimentacion(1)], g.insumo("MAT-CEM"), D("1"))

    assert _cemento(con_4_propuestos) == [
        (g.muros(1), D("4"), D("4"), ""),
        (g.cimentacion(1), D("1"), None, ""),
    ]


def test_lo_sumado_a_lo_propuesto_se_sigue_marcando_si_el_programa_cambia(g, con_4_propuestos):
    (sumado,) = requisiciones.agregar(
        con_4_propuestos, [g.muros(1)], g.insumo("MAT-CEM"), D("1"), motivo="Merma"
    )
    (aparte,) = requisiciones.agregar(
        con_4_propuestos, [g.cimentacion(1)], g.insumo("MAT-CEM"), D("1")
    )
    assert de_compras.revision(con_4_propuestos).cambio is False  # control: aún no cambia

    programar(g.residente, g.obra, g.muros(1), 1, 50)

    revision = de_compras.revision(con_4_propuestos)
    assert sumado.pk in revision.renglones and aparte.pk not in revision.renglones


def test_con_un_repetido_en_la_celda_lo_nuevo_se_suma_al_propuesto(g, con_4_propuestos):
    """Aunque el repetido se capturó después que lo propuesto, no es el capturado primero lo que
    decide: lo propuesto va antes."""
    repetido = renglon_repetido(con_4_propuestos, g.muros(1), g.insumo("MAT-CEM"), D("0.5"))
    # Con un pk menor que los de lo propuesto, como si se hubiera capturado antes.
    RenglonDeRequisicion.objects.filter(pk=repetido.pk).update(
        id=min(con_4_propuestos.renglones.values_list("pk", flat=True)) - 1
    )

    requisiciones.agregar(
        con_4_propuestos, [g.muros(1)], g.insumo("MAT-CEM"), D("1"), motivo="Merma"
    )

    assert _cemento(con_4_propuestos) == [
        (g.muros(1), D("0.5"), None, ""),
        (g.muros(1), D("5"), D("4"), "Merma"),
    ]


def test_lo_requisitado_sin_pedir_no_se_resta_y_al_rebasar_el_motivo_lo_pone_la_app(g):
    muros = g.muros(1)
    requisitada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisitada, [muros], g.insumo("MAT-CEM"), D("3"))
    requisiciones.enviar(g.residente, requisitada)  # saldo de Muros 1: 4 - 3 = 1
    programar(g.residente, g.obra, muros, 1, 100)

    propuesta = propuestas.generar(g.obra, _semana(g))
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")
    assert cemento.cantidad == D("4")  # el ADR resta existencia y pedido, no lo requisitado

    requisiciones.enviar(g.residente, propuesta)  # sin pedir motivo

    cemento.refresh_from_db()
    assert cemento.exceso == D("3")
    assert cemento.motivo_de_exceso == "programa de la semana del 26/10/2026"


def test_lo_propuesto_que_el_residente_sube_y_rebasa_pide_motivo(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)  # cemento: 2 de un saldo de 4
    propuesta = propuestas.generar(g.obra, _semana(g))
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")

    _editar(g, cemento, D("4"))  # sube sin rebasar: no pide motivo
    with pytest.raises(requisiciones.FaltaMotivo) as error:
        _editar(g, cemento, D("5"))
    assert error.value.exceso == D("1")
    cemento.refresh_from_db()
    assert cemento.cantidad == D("4")  # no cambió

    _editar(g, cemento, D("5"), motivo="Se moja en la lluvia")
    requisiciones.enviar(g.residente, propuesta)

    cemento.refresh_from_db()
    assert (cemento.exceso, cemento.motivo_de_exceso) == (D("1"), "Se moja en la lluvia")


def test_al_enviar_lo_subido_que_rebasa_sin_motivo_lo_pide(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)  # cemento: 2 de un saldo de 4
    propuesta = propuestas.generar(g.obra, _semana(g))
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")
    _editar(g, cemento, D("3"))  # sube sin rebasar
    otra = requisiciones.crear(g.residente, g.obra)  # otro deja el saldo en 2 mientras tanto
    requisiciones.agregar(otra, [muros], g.insumo("MAT-CEM"), D("2"))
    requisiciones.enviar(g.residente, otra)

    with pytest.raises(requisiciones.FaltaMotivo) as error:
        requisiciones.enviar(g.residente, propuesta)
    assert [r.pk for r in error.value.renglones] == [cemento.pk]


def test_la_propuesta_no_descuenta_el_saldo_hasta_enviarla_y_lleva_su_origen(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 100)
    cemento = g.insumo("MAT-CEM")

    propuesta = propuestas.generar(g.obra, _semana(g))
    assert saldo.de(muros, cemento).por_requisitar == D("4")
    assert saldo.de(muros, cemento, borrador=propuesta).por_requisitar == D("0")

    requisiciones.enviar(g.residente, propuesta)

    assert saldo.de(muros, cemento).por_requisitar == D("0")
    propuesta.refresh_from_db()
    assert propuesta.origen == "programa, semana del 26/10/2026"


def test_descartada_no_queda_rastro(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    propuesta = propuestas.generar(g.obra, _semana(g))

    requisiciones.descartar(g.residente, propuesta)

    assert not Requisicion.objects.exists()
    assert not RenglonDeRequisicion.objects.exists()


def test_enviada_ya_no_es_la_propuesta_de_la_semana_y_se_puede_generar_otra(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    propuesta = propuestas.generar(g.obra, _semana(g))
    requisiciones.enviar(g.residente, propuesta)

    assert de_compras.de(g.obra, _semana(g).inicio) is None
    assert de_compras.revision(propuesta) is None
    otra = propuestas.generar(g.obra, _semana(g))
    assert otra.pk != propuesta.pk


def test_editar_la_propuesta_que_otro_genero_de_nuevo_lo_rechaza(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    vieja = propuestas.generar(g.obra, _semana(g))
    cemento = vieja.renglones.get(insumo__clave="MAT-CEM")  # el editor la tiene abierta
    propuestas.generar(g.obra, _semana(g), reemplazar=True)  # otro la genera de nuevo

    with pytest.raises(requisiciones.RequisicionRechazada, match="ya no existe"):
        _editar(g, cemento, D("3"))


def test_el_motivo_escrito_para_un_cambio_que_no_rebasa_no_se_guarda(g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)  # cemento: 2 de un saldo de 4
    propuesta = propuestas.generar(g.obra, _semana(g))
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")

    _editar(g, cemento, D("5"), motivo="Se moja en la lluvia")
    _editar(g, cemento, D("3"), motivo="Por si acaso")  # ya no rebasa
    cemento.refresh_from_db()
    assert cemento.motivo_de_exceso == ""

    requisiciones.enviar(g.residente, propuesta)

    cemento.refresh_from_db()
    assert (cemento.exceso, cemento.motivo_de_exceso) == (None, "")


def test_lo_propuesto_pasado_a_una_unidad_que_no_divide_exacto_conserva_el_motivo_de_la_app(g):
    muros = g.muros(1)
    requisitada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisitada, [muros], g.insumo("MAT-CEM"), D("3"))
    requisiciones.enviar(g.residente, requisitada)  # saldo de Muros 1: 4 - 3 = 1
    programar(g.residente, g.obra, muros, 1, 75)  # cemento: 3
    propuesta = propuestas.generar(g.obra, _semana(g))
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")
    caja = unidades.definir(g.compras, g.insumo("MAT-CEM"), "caja", D("7"))

    # 3 bulto son 0.428571… caja; a 4 decimales, 0.4286 caja (3.0002 bulto) es lo propuesto.
    _editar(g, cemento, D("0.4286"), unidad=caja)
    with pytest.raises(requisiciones.FaltaMotivo):
        _editar(g, cemento, D("0.4287"), unidad=caja)
    requisiciones.enviar(g.residente, propuesta)

    cemento.refresh_from_db()
    assert cemento.motivo_de_exceso == "programa de la semana del 26/10/2026"


def test_cada_insumo_se_propone_en_la_ultima_unidad_con_que_se_requisito_en_la_obra(g):
    fresnos = arboleda(obra="Fresnos", sufijo="-f")  # comparte las claves y sus unidades
    uno, dos, tres = g.muros(1), g.muros(2), g.muros(3)
    for partida, paso in ((uno, 100), (dos, 100), (tres, 50)):
        programar(g.residente, g.obra, partida, 1, paso)  # cemento: 4 + 4 + 2 = 10
    programar(fresnos.residente, fresnos.obra, fresnos.muros(1), 1, 100)  # cemento: 4
    _entrada(g, "MAT-CEM", D("7"))
    cemento = g.insumo("MAT-CEM")
    saco = unidades.definir(g.compras, cemento, "saco", D("0.0672"))
    unidades.definir(g.compras, g.insumo("MAT-ARE"), "lata", D("0.019"))  # no se ha requisitado
    unidades.anotar(cemento, TipoDeDocumento.REQUISICION, saco)

    propuesta = propuestas.generar(g.obra, _semana(g))

    # 10 - 7 = 3 bulto en 1.2, 1.2 y 0.6: 17.857142… y 8.928571… saco, a 4 decimales.
    en_sacos = propuesta.renglones.filter(insumo=cemento).order_by("pk")
    assert [(r.partida, r.cantidad, r.unidad, r.unidad_de_compra) for r in en_sacos] == [
        (uno, D("17.8571"), "saco", saco),
        (dos, D("17.8571"), "saco", saco),
        (tres, D("8.9286"), "saco", saco),
    ]
    # Lo que propuso el programa se guarda en la de Opus.
    assert [r.cantidad_propuesta for r in en_sacos] == [D("1.2"), D("1.2"), D("0.6")]
    # La arena tiene lata, pero nunca se requisitó en ella: en la de Opus.
    en_m3 = propuesta.renglones.filter(insumo__clave="MAT-ARE").order_by("pk")
    assert [(r.cantidad, r.unidad, r.unidad_de_compra) for r in en_m3] == [
        (D("0.8"), "m3", None),
        (D("0.8"), "m3", None),
        (D("0.4"), "m3", None),
    ]

    # Fresnos comparte la clave y el saco, pero no ha requisitado en él: en la de Opus.
    en_fresnos = propuestas.generar(fresnos.obra, _semana(fresnos))
    assert [
        (r.cantidad, r.unidad, r.unidad_de_compra)
        for r in en_fresnos.renglones.filter(insumo__clave="MAT-CEM")
    ] == [(D("4"), "bulto", None)]


def test_lo_que_en_la_ultima_unidad_no_llega_a_los_decimales_de_la_captura_va_en_la_de_opus(g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)  # cemento: 4; arena: 0.8
    _entrada(g, "MAT-CEM", D("3.9999"))
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    tonelada = unidades.definir(g.compras, cemento, "tonelada", D("20"))
    lata = unidades.definir(g.compras, arena, "lata", D("0.019"))
    unidades.anotar(cemento, TipoDeDocumento.REQUISICION, tonelada)
    unidades.anotar(arena, TipoDeDocumento.REQUISICION, lata)

    propuesta = propuestas.generar(g.obra, _semana(g))

    # 0.0001 bulto son 0.000005 tonelada: a 4 decimales, nada. 0.8 m3 son 42.105263… latas:
    # como siempre serían 42.1053, que rebasan por 0.0000070 m3 los 0.8 del saldo.
    assert [
        (r.insumo, r.cantidad, r.unidad, r.unidad_de_compra)
        for r in propuesta.renglones.filter(insumo__in=[cemento, arena]).order_by("insumo__clave")
    ] == [(arena, D("42.1052"), "lata", lata), (cemento, D("0.0001"), "bulto", None)]


def test_cada_renglon_se_redondea_desde_lo_exacto_sin_rebasar_su_saldo(g):
    """La cimentación pide 61.20204 bulto; con 0.00008 en el almacén, 61.20196: a 4 decimales,
    61.2020, que rebasa si es justo lo que queda del saldo."""
    cimentacion, cemento = g.cimentacion(1), g.insumo("MAT-CEM")
    programar(g.residente, g.obra, cimentacion, 1, 100)
    _entrada(g, "MAT-CEM", D("0.00008"))
    con_holgura = propuestas.generar(g.obra, _semana(g))
    assert _de(con_holgura, "MAT-CEM") == [(cimentacion, D("61.2020"))]  # control
    requisitada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisitada, [cimentacion], cemento, D("0.00008"))
    requisiciones.enviar(g.residente, requisitada)

    justa = propuestas.generar(g.obra, _semana(g), reemplazar=True)

    assert _de(justa, "MAT-CEM") == [(cimentacion, D("61.2019"))]


def test_al_que_en_el_reparto_le_toca_cero_a_cuatro_decimales_no_lleva_renglon(g):
    """De cemento quedan 0.0005 bulto entre los 61.20204 de la cimentación y los 4 de los muros:
    0.00047 y 0.00003. De revolvedora quedan 0.00004 hora entre las dos."""
    cimentacion, muros = g.cimentacion(1), g.muros(1)
    for partida in (cimentacion, muros):
        programar(g.residente, g.obra, partida, 1, 100)
    _entrada(g, "MAT-CEM", D("65.20154"))
    _entrada(g, "EQ-REV", D("2.59998"))  # de 2.60002: 0.60002 de la cimentación y 2 de los muros

    propuesta = propuestas.generar(g.obra, _semana(g))

    assert _de(propuesta, "MAT-CEM") == [(cimentacion, D("0.0005"))]
    assert _de(propuesta, "EQ-REV") == []
    # Control: de la arena, que no está en el almacén, las dos llevan el suyo.
    assert dict(_de(propuesta, "MAT-ARE")) == {cimentacion: D("0.2400"), muros: D("0.8")}


def test_lo_que_pide_con_mas_de_diez_decimales_no_rebasa_el_saldo_al_repartirse(g):
    """«Muros» de cada lote lleva 40 m2 × 0.1000016666667 = 4.000066666668 bulto. A diez decimales,
    al medio hacia arriba, pasaría de lo que pide: 4.0001 a cuatro, que rebasan su saldo."""
    InsumoPorUnidad.objects.filter(insumo__clave="MAT-CEM", cantidad=D("0.1")).update(
        cantidad=D("0.1000016666667")
    )
    uno, dos = g.muros(1), g.muros(2)
    programar(g.residente, g.obra, uno, 1, 100)  # todo su saldo
    programar(g.residente, g.obra, dos, 1, 75)  # 3.000050000001: a su saldo le sobra

    propuesta = propuestas.generar(g.obra, _semana(g))

    # Control: el del Edificio 2, que cabe, va al medio hacia arriba.
    assert _de(propuesta, "MAT-CEM") == [(uno, D("4")), (dos, D("3.0001"))]
