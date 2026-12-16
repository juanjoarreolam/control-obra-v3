"""El escritor común de lo que vuelve a quedar por pedir (spec #92, ticket #96): el mensaje de
Cancelar, Rechazar, Cerrar con faltante y Devolver, armado con lo que contestó
`comprometido.regresar` y, en Devolver, lo que era de más de lo pedido.

Las reglas que Cancelar y Rechazar no pueden mostrar en su pantalla (regresan todo lo
comprometido, así que nunca les falta una parte que vuelve) se prueban aquí, directo, con los
datos del regreso y los textos aprobados de Cerrar con faltante y de Devolver.

Los renglones de pedido se arman en memoria, sin base, con su origen y su insumo ya puestos: el
escritor no consulta nada que ya tenga cargado. Las claves son las de Arboleda: EQ-REV
Revolvedora, MAT-ARE Arena y MAT-CEM Cemento gris; la pantalla del pedido los ordena por su clave
y deja al final los de la bolsa, por folio."""

from dataclasses import dataclass
from decimal import Decimal as D
from itertools import count

import pytest

from compras import lo_que_volvio
from compras.comprometido import Regreso
from compras.models import ArticuloDeLaBolsa, RenglonDePedido, RenglonDeRequisicion
from presupuesto.models import Insumo

CERRAR, DEVOLVER = lo_que_volvio.CERRAR, lo_que_volvio.DEVOLVER
CANCELAR, RECHAZAR = lo_que_volvio.CANCELAR, lo_que_volvio.RECHAZAR

_pks = count(1)


@dataclass(frozen=True)
class _Insumo:
    clave: str
    descripcion: str
    unidad: str


REVOLVEDORA = _Insumo("EQ-REV", "Revolvedora", "hora")
ARENA = _Insumo("MAT-ARE", "Arena", "m3")
CEMENTO = _Insumo("MAT-CEM", "Cemento gris", "TON")
_INSUMOS = {}


def _de_opus(de: _Insumo) -> Insumo:
    """El mismo insumo (y pk) cada vez que se pide: los renglones del mismo se juntan."""
    if de.clave not in _INSUMOS:
        _INSUMOS[de.clave] = Insumo(
            pk=next(_pks), clave=de.clave, descripcion=de.descripcion, unidad=de.unidad
        )
    return _INSUMOS[de.clave]


def _renglon(de: _Insumo, unidad: str | None = None, factor: str = "1") -> RenglonDePedido:
    """Un renglón de pedido de un renglón de requisición de `de`, en su unidad de Opus o en
    `unidad` (con su `factor`)."""
    insumo = _de_opus(de)
    origen = RenglonDeRequisicion(pk=next(_pks), insumo=insumo)
    return RenglonDePedido(
        pk=next(_pks),
        renglon_de_requisicion=origen,
        articulo=None,
        descripcion=de.descripcion,
        unidad=unidad or de.unidad,
        factor=D(factor),
        precio=D("195"),
        tasa_de_iva=16,
    )


def _de_la_bolsa(descripcion: str, unidad: str, folio: int) -> RenglonDePedido:
    articulo = ArticuloDeLaBolsa(
        pk=next(_pks), numero=folio, descripcion=descripcion, unidad=unidad
    )
    return RenglonDePedido(
        pk=next(_pks),
        renglon_de_requisicion=None,
        articulo=articulo,
        descripcion=descripcion,
        unidad=unidad,
        factor=None,
        precio=D("40"),
        tasa_de_iva=16,
    )


def _regreso(renglon, dejo: str, volvio: str) -> Regreso:
    return Regreso(renglon, dejo_de_contar=D(dejo), volvio=D(volvio))


# Por insumo, en el orden de la pantalla del pedido, separados por punto y coma.


def test_dice_los_insumos_en_el_orden_de_la_pantalla_del_pedido_y_no_en_el_del_regreso():
    """El regreso trae primero el cemento y luego la arena; la pantalla pone la arena antes."""
    regresos = [
        _regreso(_renglon(CEMENTO), "0.8", "0.55"),
        _regreso(_renglon(ARENA), "0.5", "0.5"),
    ]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: volvieron a quedar por pedir 0.5 m3 de «Arena»; volvieron a quedar por "
        "pedir 0.55 TON de «Cemento gris»; las otras 0.25 TON del faltante eran excedente del "
        "pedido y no vuelven."
    )


def test_junta_los_renglones_del_mismo_insumo_en_una_clausula_con_las_sumas():
    """A dejó de contar 0.25 y volvió 0; B dejó de contar 1.25 y volvió 1."""
    regresos = [
        _regreso(_renglon(CEMENTO), "0.25", "0"),
        _regreso(_renglon(CEMENTO), "1.25", "1"),
    ]

    assert lo_que_volvio.mensaje(DEVOLVER, regresos) == (
        "Devolución registrada: volvieron a quedar por pedir 1 TON de «Cemento gris»; las otras "
        "0.5 TON cubrían el excedente del pedido: dejaron de contar en el pedido y no vuelven."
    )


# En cada insumo: lo que volvió, lo que cubría el excedente y lo que era de más.


def test_las_tres_partes_van_en_su_orden():
    b = _renglon(CEMENTO)

    assert lo_que_volvio.mensaje(DEVOLVER, [_regreso(b, "0.5", "0.25")], [(b, D("0.2"))]) == (
        "Devolución registrada: volvieron a quedar por pedir 0.25 TON de «Cemento gris»; las "
        "otras 0.25 TON cubrían el excedente del pedido: dejaron de contar en el pedido y no "
        "vuelven; las otras 0.2 TON eran de más de lo pedido y no cambian el pedido."
    )


def test_lo_que_volvio_y_lo_de_mas():
    renglon = _renglon(CEMENTO, "bulto", "0.05")

    assert lo_que_volvio.mensaje(DEVOLVER, [_regreso(renglon, "5", "5")], [(renglon, D("10"))]) == (
        "Devolución registrada: volvieron a quedar por pedir 5 bulto de «Cemento gris»; las otras "
        "10 bulto eran de más de lo pedido y no cambian el pedido."
    )


# Una parte que con las cifras de la pantalla del pedido se escribiría «0» no se menciona.


def test_la_parte_que_vuelve_que_se_escribiria_0_no_se_menciona():
    regresos = [_regreso(_renglon(CEMENTO), "0.0973", "0.0000027027")]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: lo que no llegó (0.0973 TON de «Cemento gris») era excedente del "
        "pedido: dejó de contar en el pedido y nada volvió a quedar por pedir."
    )


def test_control_la_parte_que_vuelve_que_se_escribe_0_0001_si_se_menciona():
    regresos = [_regreso(_renglon(CEMENTO), "0.0974", "0.0001027027")]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: volvieron a quedar por pedir 0.0001 TON de «Cemento gris»; las otras "
        "0.0973 TON del faltante eran excedente del pedido y no vuelven."
    )


def test_la_parte_del_excedente_que_se_escribiria_0_no_se_menciona():
    regresos = [_regreso(_renglon(CEMENTO), "0.5", "0.4999827027")]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: volvieron a quedar por pedir 0.5 TON de «Cemento gris»."
    )


# «Nada volvió a quedar por pedir» solo si ningún insumo tiene una parte que vuelve.


def test_solo_excedente_al_cerrar_dice_que_nada_volvio():
    regresos = [_regreso(_renglon(CEMENTO), "0.1", "0")]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: lo que no llegó (0.1 TON de «Cemento gris») era excedente del pedido: "
        "dejó de contar en el pedido y nada volvió a quedar por pedir."
    )


def test_si_otro_insumo_vuelve_el_que_solo_tiene_excedente_dice_que_no_vuelve():
    regresos = [
        _regreso(_renglon(ARENA), "0.5", "0.5"),
        _regreso(_renglon(CEMENTO), "0.1", "0"),
    ]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: volvieron a quedar por pedir 0.5 m3 de «Arena»; lo que no llegó (0.1 TON "
        "de «Cemento gris») era excedente del pedido: dejó de contar en el pedido y no vuelve."
    )


def test_solo_excedente_al_devolver_dice_que_nada_volvio():
    regresos = [_regreso(_renglon(CEMENTO), "0.2", "0")]

    assert lo_que_volvio.mensaje(DEVOLVER, regresos) == (
        "Devolución registrada: las 0.2 TON de «Cemento gris» cubrían el excedente del pedido: "
        "dejaron de contar en el pedido y nada volvió a quedar por pedir."
    )


def test_solo_lo_de_mas_al_devolver_dice_que_el_pedido_no_cambia_y_nada_volvio():
    """Nada pasó por regresar."""
    renglon = _renglon(CEMENTO, "bulto", "0.05")

    assert lo_que_volvio.mensaje(DEVOLVER, [], [(renglon, D("10"))]) == (
        "Devolución registrada: las 10 bulto de «Cemento gris» eran de más de lo pedido: el pedido "
        "no cambia y nada volvió a quedar por pedir."
    )


def test_excedente_y_lo_de_mas_sin_nada_que_vuelva_lo_dice_aparte():
    b = _renglon(CEMENTO)

    assert lo_que_volvio.mensaje(DEVOLVER, [_regreso(b, "0.2", "0")], [(b, D("0.2"))]) == (
        "Devolución registrada: las 0.2 TON de «Cemento gris» cubrían el excedente del pedido: "
        "dejaron de contar en el pedido; las otras 0.2 TON eran de más de lo pedido y no cambian "
        "el pedido. Nada volvió a quedar por pedir."
    )


def test_dos_insumos_sin_nada_que_vuelva_lo_dicen_una_vez_aparte():
    regresos = [
        _regreso(_renglon(ARENA), "0.3", "0"),
        _regreso(_renglon(CEMENTO), "0.1", "0"),
    ]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: lo que no llegó (0.3 m3 de «Arena») era excedente del pedido: dejó de "
        "contar en el pedido; lo que no llegó (0.1 TON de «Cemento gris») era excedente del "
        "pedido: dejó de contar en el pedido. Nada volvió a quedar por pedir."
    )


def test_sin_ninguna_parte_dice_que_nada_volvio():
    regresos = [_regreso(_renglon(CEMENTO), "0.00001", "0.00001")]

    assert lo_que_volvio.mensaje(CANCELAR, regresos) == (
        "Pedido cancelado: nada volvió a quedar por pedir."
    )
    assert (
        lo_que_volvio.mensaje(CANCELAR, []) == "Pedido cancelado: nada volvió a quedar por pedir."
    )


# El singular con 1; las cifras en la unidad del renglón de pedido.


def test_con_exactamente_1_la_parte_del_excedente_va_en_singular():
    guantes = _de_la_bolsa("Guantes de carnaza", "par", 1)

    assert lo_que_volvio.mensaje(CERRAR, [_regreso(guantes, "1.5", "0.5")]) == (
        "Pedido cerrado: volvieron a quedar por pedir 0.5 par de «Guantes de carnaza»; la otra 1 "
        "par del faltante era excedente del pedido y no vuelve."
    )


def test_control_en_plural_y_en_la_unidad_del_renglon_de_pedido():
    """En kilos, como en la pantalla del pedido: no 0.1 bulto."""
    kilos = _renglon(CEMENTO, "kilo", "0.001")

    assert lo_que_volvio.mensaje(CERRAR, [_regreso(kilos, "15", "5")]) == (
        "Pedido cerrado: volvieron a quedar por pedir 5 kilo de «Cemento gris»; las otras 10 kilo "
        "del faltante eran excedente del pedido y no vuelven."
    )


def test_en_singular_al_devolver():
    b = _renglon(CEMENTO)

    assert lo_que_volvio.mensaje(DEVOLVER, [_regreso(b, "1", "0")], [(b, D("1"))]) == (
        "Devolución registrada: la 1 TON de «Cemento gris» cubría el excedente del pedido: dejó de "
        "contar en el pedido; la otra 1 TON era de más de lo pedido y no cambia el pedido. Nada "
        "volvió a quedar por pedir."
    )


def test_las_cifras_van_como_en_la_pantalla_del_pedido_con_miles_y_hasta_cuatro_decimales():
    regresos = [_regreso(_renglon(ARENA), "1234.56789", "1234.56789")]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: volvieron a quedar por pedir 1,234.5679 m3 de «Arena»."
    )


# Con más de tres insumos, los tres primeros y cuántos más.


def _tres():
    """En el orden del regreso: cemento, arena y revolvedora; en la pantalla del pedido van
    revolvedora, arena y cemento."""
    return [
        _regreso(_renglon(CEMENTO, "bulto", "0.05"), "3", "3"),
        _regreso(_renglon(ARENA), "0.8", "0.8"),
        _regreso(_renglon(REVOLVEDORA), "2", "2"),
    ]


TRES = (
    "Pedido cerrado: volvieron a quedar por pedir 2 hora de «Revolvedora»; volvieron a quedar por "
    "pedir 0.8 m3 de «Arena»; volvieron a quedar por pedir 3 bulto de «Cemento gris»"
)


def test_tres_insumos_van_todos():
    assert lo_que_volvio.mensaje(CERRAR, _tres()) == f"{TRES}."


def test_cuatro_insumos_dicen_los_tres_primeros_y_uno_mas():
    """Los guantes, de la bolsa, van después del cemento en la pantalla del pedido."""
    guantes = _regreso(_de_la_bolsa("Guantes de carnaza", "par", 1), "2", "2")

    assert lo_que_volvio.mensaje(CERRAR, [guantes, *_tres()]) == (
        f"{TRES}… y 1 insumo más: el detalle está en el pedido."
    )


def test_cinco_insumos_dicen_los_tres_primeros_y_dos_mas():
    guantes = _regreso(_de_la_bolsa("Guantes de carnaza", "par", 1), "2", "2")
    botas = _regreso(_de_la_bolsa("Botas", "par", 2), "3", "3")

    assert lo_que_volvio.mensaje(CERRAR, [botas, guantes, *_tres()]) == (
        f"{TRES}… y 2 insumos más: el detalle está en el pedido."
    )


def test_los_de_la_bolsa_van_por_folio_y_cuentan_entre_los_tres():
    """Solo un insumo de Opus y tres de la bolsa: el tercero de la bolsa queda en «1 más»."""
    regresos = [
        _regreso(_de_la_bolsa("Botas", "par", 7), "3", "3"),
        _regreso(_de_la_bolsa("Casco", "pieza", 5), "1", "1"),
        _regreso(_de_la_bolsa("Guantes de carnaza", "par", 6), "2", "2"),
        _regreso(_renglon(ARENA), "0.8", "0.8"),
    ]

    assert lo_que_volvio.mensaje(CERRAR, regresos) == (
        "Pedido cerrado: volvieron a quedar por pedir 0.8 m3 de «Arena»; volvieron a quedar por "
        "pedir 1 pieza de «Casco»; volvieron a quedar por pedir 2 par de «Guantes de carnaza»… y "
        "1 insumo más: el detalle está en el pedido."
    )


# Las frases de Cancelar y de Rechazar.


def test_cancelar_con_1_de_excedente_dice_la_restante():
    regresos = [
        _regreso(_renglon(CEMENTO), "3.75", "3"),
        _regreso(_renglon(CEMENTO), "1.25", "1"),
    ]

    assert lo_que_volvio.mensaje(CANCELAR, regresos) == (
        "Pedido cancelado: volvieron a quedar por pedir 4 TON de «Cemento gris»; la 1 TON "
        "restante era excedente del pedido y no vuelve."
    )


def test_rechazar_con_0_75_de_excedente_dice_las_restantes():
    regresos = [
        _regreso(_renglon(CEMENTO), "2.5", "2"),
        _regreso(_renglon(CEMENTO), "1.25", "1"),
    ]

    assert lo_que_volvio.mensaje(RECHAZAR, regresos) == (
        "Pedido rechazado: volvieron a quedar por pedir 3 TON de «Cemento gris»; las 0.75 TON "
        "restantes eran excedente del pedido y no vuelven."
    )


@pytest.mark.parametrize("frases", [CERRAR, CANCELAR, RECHAZAR])
def test_solo_devolver_trae_lo_de_mas(frases):
    renglon = _renglon(CEMENTO)

    with pytest.raises(ValueError):
        lo_que_volvio.mensaje(frases, [], [(renglon, D("1"))])
    # Control: sin lo de más, sí.
    assert lo_que_volvio.mensaje(frases, [_regreso(renglon, "1", "1")]).endswith(
        "volvieron a quedar por pedir 1 TON de «Cemento gris»."
    )
