"""Traspasos entre almacenes de obras: el origen envía (sale al costo promedio) y el destino
recibe con lo que llegó (entra a ese costo). Mientras no se recibe, está en tránsito."""

from decimal import Decimal as D

import pytest

from almacen import libro, salidas, traspasos, unidades
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from obras.tests.utiles import crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import Insumo
from presupuesto.tests.utiles import archivo_sintetico, publicar_sintetico, renglon_de_opus

pytestmark = pytest.mark.django_db


@pytest.fixture
def almacenista():
    return crear_usuario("almacenista")


def _con_existencia(insumo, quien, cantidad, costo):
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D(costo), origen=insumo.obra, quien=quien
    )


def test_enviar_saca_del_origen_y_queda_en_transito_sin_entrar_al_destino(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda)
    _con_existencia(cemento, almacenista, "3", "4000")

    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1"))]
    )

    assert libro.existencia(cemento) == D("2")
    assert libro.existencias(alameda) == {}
    assert traspaso.en_transito
    assert list(traspasos.en_transito(arboleda)) == [traspaso]
    assert list(traspasos.en_transito(alameda)) == [traspaso]


def test_el_destino_recibe_lo_que_llego_al_costo_promedio_del_origen(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda)
    _con_existencia(cemento, almacenista, "1", "3900")
    _con_existencia(cemento, almacenista, "1", "4100")
    cemento_de_alameda = _insumo(alameda)
    _con_existencia(cemento_de_alameda, almacenista, "2", "5000")
    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1"))]
    )
    (renglon,) = traspaso.renglones.all()

    traspasos.recibir(almacenista, traspaso, {renglon: D("1")})

    assert libro.existencias(alameda) == {cemento_de_alameda.pk: D("3")}
    assert libro.costo_promedio(cemento_de_alameda) == D("4666.6666666667")
    assert not traspasos.en_transito(arboleda).exists()
    assert not traspasos.en_transito(alameda).exists()


def test_recibir_menos_de_lo_enviado_deja_el_faltante_para_ambas_obras(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda)
    _con_existencia(cemento, almacenista, "3", "4000")
    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("2"))]
    )
    (renglon,) = traspaso.renglones.all()

    traspasos.recibir(almacenista, traspaso, {renglon: D("1.5")}, nota="Se mojó medio bulto")

    assert libro.existencia(cemento) == D("1")
    assert libro.existencia(traspasos.renglones(traspaso)[0].insumo_destino) == D("1.5")
    for obra in (arboleda, alameda):
        (visto,) = traspasos.del_almacen_de(obra)
        assert visto == traspaso
        assert [r.faltante for r in traspasos.renglones(visto)] == [D("0.5")]


def test_no_se_envia_mas_de_la_existencia_y_no_queda_nada_a_medias(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento, varilla = _insumo(arboleda), _insumo(arboleda, "MAT-VAR")
    _con_existencia(cemento, almacenista, "3", "4000")
    _con_existencia(varilla, almacenista, "1", "18000")

    with pytest.raises(libro.MovimientoRechazado, match="Sale más de la existencia"):
        traspasos.enviar(
            almacenista,
            arboleda,
            alameda,
            [traspasos.PorEnviar(cemento, D("1")), traspasos.PorEnviar(varilla, D("2"))],
        )

    assert libro.existencia(cemento) == D("3")
    assert not traspasos.del_almacen_de(arboleda).exists()


def _enviado(quien, cantidad="2", existencia="3"):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda)
    _con_existencia(cemento, quien, existencia, "4000")
    traspaso = traspasos.enviar(
        quien, arboleda, alameda, [traspasos.PorEnviar(cemento, D(cantidad))]
    )
    (renglon,) = traspasos.renglones(traspaso)
    return traspaso, renglon


def test_no_se_recibe_mas_de_lo_enviado(almacenista):
    traspaso, renglon = _enviado(almacenista)

    with pytest.raises(traspasos.TraspasoRechazado, match="más de lo enviado"):
        traspasos.recibir(almacenista, traspaso, {renglon: D("2.5")})

    traspaso.refresh_from_db()
    assert traspaso.en_transito
    assert libro.existencia(renglon.insumo_destino) == 0


def test_un_traspaso_se_recibe_una_sola_vez(almacenista):
    traspaso, renglon = _enviado(almacenista)
    traspasos.recibir(almacenista, traspaso, {renglon: D("2")})

    with pytest.raises(traspasos.TraspasoRechazado, match="ya se recibió"):
        traspasos.recibir(almacenista, traspaso, {renglon: D("2")})

    assert libro.existencia(renglon.insumo_destino) == D("2")


def test_si_no_llego_nada_el_faltante_es_todo_lo_enviado(almacenista):
    traspaso, renglon = _enviado(almacenista)

    traspasos.recibir(almacenista, traspaso, {}, nota="Se volcó el camión")

    (renglon,) = traspasos.renglones(traspaso)
    assert renglon.faltante == D("2")
    assert libro.existencia(renglon.insumo_destino) == 0


@pytest.mark.parametrize(
    ("cantidad", "mensaje"), [("0", "mayor que cero"), ("-1", "mayor que cero")]
)
def test_no_se_envia_una_cantidad_que_no_sea_positiva(almacenista, cantidad, mensaje):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda)
    _con_existencia(cemento, almacenista, "3", "4000")

    with pytest.raises(libro.MovimientoRechazado, match=mensaje):
        traspasos.enviar(
            almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D(cantidad))]
        )


def test_no_se_envia_a_la_misma_obra_ni_sin_insumos(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda)
    _con_existencia(cemento, almacenista, "3", "4000")

    with pytest.raises(traspasos.TraspasoRechazado, match="otro almacén"):
        traspasos.enviar(almacenista, arboleda, arboleda, [traspasos.PorEnviar(cemento, D("1"))])
    with pytest.raises(traspasos.TraspasoRechazado, match="ningún insumo"):
        traspasos.enviar(almacenista, arboleda, alameda, [])


def test_solo_se_envian_insumos_del_almacen_de_origen(almacenista):
    arboleda, alameda, nogales = crear_obra(), crear_obra("Alameda"), crear_obra("Nogales")
    cemento_de_nogales = _insumo(nogales)
    _con_existencia(cemento_de_nogales, almacenista, "3", "4000")

    with pytest.raises(traspasos.TraspasoRechazado, match="no es de Bosques Arboleda"):
        traspasos.enviar(
            almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento_de_nogales, D("1"))]
        )


def test_se_envia_y_se_recibe_en_una_unidad_de_compra(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda)
    _con_existencia(cemento, almacenista, "3", "4000")
    saco = unidades.definir(almacenista, cemento, "saco", D("0.05"))
    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("40"), saco)]
    )
    (renglon,) = traspasos.renglones(traspaso)

    traspasos.recibir(almacenista, traspaso, {renglon: D("38")}, nota="Se rompieron 2 sacos")

    (renglon,) = traspasos.renglones(traspaso)
    assert (renglon.nombre_de_unidad, renglon.faltante) == ("saco", D("2"))
    assert libro.existencia(cemento) == D("1")
    assert libro.existencia(renglon.insumo_destino) == D("1.9")


def test_lo_que_sale_y_entra_en_un_traspaso_es_lo_que_registraria_una_salida(almacenista):
    """2.5 bolsitas de 0.3333333333 = 0.83333333325 bulto: el traspaso convierte como la
    salida (HALF_UP), al enviar y al recibir."""
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    presupuesto = publicar_sintetico(arboleda, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(almacenista, presupuesto, [renglon_de_opus(presupuesto, 21)])
    muros = vigente.partidas(presupuesto)[0]
    cemento = Insumo.objects.get(obra=arboleda, clave="MAT-CEM")
    _con_existencia(cemento, almacenista, "3", "4000")
    bolsita = unidades.definir(almacenista, cemento, "bolsita", D("0.3333333333"))
    salida = salidas.registrar(
        almacenista, cemento, muros, D("2.5"), unidad=bolsita, recibe="Cuadrilla"
    )

    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("2.5"), bolsita)]
    )
    (renglon,) = traspasos.renglones(traspaso)
    traspasos.recibir(almacenista, traspaso, {renglon: D("2.5")})
    (renglon,) = traspasos.renglones(traspaso)

    assert salida.cantidad_en_opus == D("0.8333333333")
    assert renglon.salida.cantidad == renglon.entrada.cantidad == salida.cantidad_en_opus
    assert libro.existencia(renglon.insumo_destino) == D("0.8333333333")


def test_el_renglon_en_unidad_de_opus_va_vacio_y_se_nombra_como_el_insumo(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda)
    _con_existencia(cemento, almacenista, "3", "4000")

    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1.5"))]
    )

    (renglon,) = traspasos.renglones(traspaso)
    assert (renglon.unidad, renglon.factor, renglon.nombre_de_unidad) == ("", D("1"), "ton")
    assert renglon.salida.cantidad == D("1.5")


def test_la_clave_que_no_esta_en_el_destino_se_da_de_alta_alli_y_se_senala(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    publicar_sintetico(arboleda, archivo_sintetico())
    cemento = Insumo.objects.get(obra=arboleda, clave="MAT-CEM")
    _con_existencia(cemento, almacenista, "3", "4000")

    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1"))]
    )

    (renglon,) = traspasos.renglones(traspaso)
    en_alameda = renglon.insumo_destino
    assert (en_alameda.obra, en_alameda.clave) == (alameda, cemento.clave)
    assert (en_alameda.unidad, en_alameda.descripcion) == (cemento.unidad, cemento.descripcion)
    assert traspasos.fuera_de_presupuestos(traspaso) == {renglon.pk}

    traspasos.recibir(almacenista, traspaso, {renglon: D("1")})

    assert libro.existencias(alameda) == {en_alameda.pk: D("1")}


def test_la_clave_que_esta_en_los_presupuestos_del_destino_no_se_senala(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    publicar_sintetico(arboleda, archivo_sintetico())
    publicar_sintetico(alameda, archivo_sintetico())
    cemento = Insumo.objects.get(obra=arboleda, clave="MAT-CEM")
    _con_existencia(cemento, almacenista, "3", "4000")

    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1"))]
    )

    (renglon,) = traspasos.renglones(traspaso)
    assert renglon.insumo_destino == Insumo.objects.get(obra=alameda, clave="MAT-CEM")
    assert traspasos.fuera_de_presupuestos(traspaso) == set()


def test_no_se_envia_si_en_el_destino_la_clave_esta_en_otra_unidad_de_opus(almacenista):
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    cemento = _insumo(arboleda, unidad="ton")
    _insumo(alameda, unidad="kg")
    _con_existencia(cemento, almacenista, "3", "4000")

    with pytest.raises(traspasos.TraspasoRechazado, match="en Alameda está en kg"):
        traspasos.enviar(almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1"))])

    assert libro.existencia(cemento) == D("3")


def test_se_envia_aunque_el_destino_escriba_la_unidad_de_opus_de_otra_forma(almacenista):
    """«Ton.» y «TON» son la misma unidad de Opus, como en el catálogo de unidades."""
    arboleda, alameda, fresnos = crear_obra(), crear_obra("Alameda"), crear_obra("Fresnos")
    cemento = _insumo(arboleda, unidad="TON")
    en_alameda = _insumo(alameda, unidad="Ton.")
    _insumo(fresnos, unidad="kg")
    _con_existencia(cemento, almacenista, "3", "4000")

    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(cemento, D("1"))]
    )

    (renglon,) = traspasos.renglones(traspaso)
    assert renglon.insumo_destino == en_alameda
    assert libro.existencia(cemento) == D("2")
    # Control: a la obra donde está en kg, no.
    with pytest.raises(traspasos.TraspasoRechazado, match="en Fresnos está en kg"):
        traspasos.enviar(almacenista, arboleda, fresnos, [traspasos.PorEnviar(cemento, D("1"))])


@pytest.mark.parametrize(
    ("llegan", "entra"), [("60", "10"), ("30", "5.000000001")], ids=["todas", "control-la-mitad"]
)
def test_el_traspaso_de_60_piezas_saca_los_10_m2_y_el_destino_recibe_lo_que_salio(
    almacenista, llegan, entra
):
    """60 PZA de 0.1666666667 M2 son 10.000000002 M2: del origen salen sus 10 y, si llegan
    todas, entra lo que salió. Si llega menos, lo recibido se convierte, como hoy."""
    arboleda, alameda = crear_obra(), crear_obra("Alameda")
    piso = _insumo(arboleda, "MAT-PIS", "M2")
    _con_existencia(piso, almacenista, "10", "300")
    pza = unidades.definir(almacenista, piso, "PZA", D("0.1666666667"))
    traspaso = traspasos.enviar(
        almacenista, arboleda, alameda, [traspasos.PorEnviar(piso, D("60"), pza)]
    )
    (renglon,) = traspasos.renglones(traspaso)

    # Lo que llega incompleto lleva su motivo.
    traspasos.recibir(almacenista, traspaso, {renglon: D(llegan)}, nota="Se rompieron")

    (renglon,) = traspasos.renglones(traspaso)
    assert (renglon.salida.cantidad, renglon.salida.saldo) == (D("10"), D("0"))
    assert libro.existencia(renglon.insumo_destino) == D(entra)
