"""El aviso de rebase de la bolsa de indirectos (spec #36, #55): tras cada recepción de artículos
de indirectos, gasto indirecto nuevo, corrección de uno hacia arriba o gasto que pasa de otra obra
(#74) que deja la bolsa rebasada,
avisa a quienes autorizan pedidos y a quienes registran pagos en la obra, salvo a quien lo hizo; no
a compras. No lleva montos, no bloquea y liga a la consulta de la bolsa solo a quien la abre. Con
el % en cero no avisa, y cambiar el % o publicar otro presupuesto tampoco.

Los datos están en `pagos.tests.casos_de_lo_recibido_de_indirectos`: Arboleda al 6.03 %, con
$814.54 disponibles después de lo recibido el 20 oct; Cumbres al 0 %.
"""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import devoluciones
from compras.models import Recepcion
from obras import indirectos
from obras.models import Aviso, AvisoRecibido
from pagos import bolsa_de_indirectos, gastos_indirectos
from pagos.models import GastoIndirecto
from pagos.tests.casos_de_lo_recibido_de_indirectos import Recibidos
from pagos.tests.casos_de_los_gastos_indirectos import HOY, VIGILANCIA, dia
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico

pytestmark = pytest.mark.django_db

TODOS = {"direccion", "c1", "c2", "u"}  # D, C1, C2 y U


@pytest.fixture
def c(time_machine, archivos_en_memoria) -> Recibidos:
    return Recibidos(time_machine, archivos_en_memoria)


def _avisos_tras(hacer) -> list[Aviso]:
    """Los avisos que emite `hacer()`."""
    antes = Aviso.objects.order_by("-pk").values_list("pk", flat=True).first() or 0
    hacer()
    return list(Aviso.objects.filter(pk__gt=antes).order_by("pk"))


def _a_quienes(avisos: list[Aviso]) -> set[str]:
    return set(
        AvisoRecibido.objects.filter(aviso__in=avisos).values_list("usuario__username", flat=True)
    )


def _disponible(obra) -> D:
    return bolsa_de_indirectos.de(obra).disponible


# Los pasos de la tabla del ticket, en orden, después de lo recibido el 20 oct.


def _paso_1(c):  # C2 corrige la vigilancia a $900.50
    gastos_indirectos.corregir(c.c2, c.vigilancia, VIGILANCIA, dia(10, 14), D("900.50"))


def _paso_2(c):  # C1 captura «Papelería» por $764.54
    c.papeleria = c.capturar(c.c1, c.arboleda, "Papelería", HOY, "764.54")


def _paso_3(c):  # A recibe 1 garrafón
    c.recepcion_del_paso_3 = c.recibir(c.ca1, {c.b2: "1"})


def _paso_4(c):  # A recibe otro garrafón
    c.recepcion_del_paso_4 = c.recibir(c.ca1, {c.b2: "1"})


def _paso_5(c):  # A recibe CA-2
    c.recibir(c.ca2)


def _paso_6(c):  # C1 captura «Fletes» por $10.00
    c.fletes = c.capturar(c.c1, c.arboleda, "Fletes", HOY, "10.00")


def _paso_7(c):  # C2 corrige «Fletes» a $20.00
    gastos_indirectos.corregir(c.c2, c.fletes, "Fletes", HOY, D("20.00"))


def _paso_8(c):  # C2 corrige «Fletes» a $15.00
    gastos_indirectos.corregir(c.c2, c.fletes, "Fletes", HOY, D("15.00"))


def _paso_9(c):  # C2 cambia el concepto de «Papelería» a «Papelería y copias»
    gastos_indirectos.corregir(c.c2, c.papeleria, "Papelería y copias", HOY, D("764.54"))


def _paso_10(c):  # C1 quita «Fletes»
    gastos_indirectos.quitar(c.c1, c.fletes)


PASOS = [_paso_1, _paso_2, _paso_3, _paso_4, _paso_5, _paso_6, _paso_7, _paso_8, _paso_9, _paso_10]


def _hasta(c, paso: int) -> list[Aviso]:
    """Da los pasos anteriores a `paso` y devuelve los avisos que emite ese."""
    for anterior in PASOS[: paso - 1]:
        anterior(c)
    return _avisos_tras(lambda: PASOS[paso - 1](c))


@pytest.mark.parametrize(
    ("paso", "disponible", "a_quienes"),
    [
        (1, "764.54", set()),  # sube sin rebasar
        (2, "0.00", set()),
        (3, "-35.00", TODOS),  # no a A ni a compras
        (4, "-70.00", TODOS),
        (5, "-70.00", set()),  # CA-2 no lleva indirectos
        (6, "-80.00", TODOS - {"c1"}),
        (7, "-90.00", TODOS - {"c2"}),
        (8, "-85.00", set()),  # baja
        (9, "-85.00", set()),  # el monto no sube
        (10, "-70.00", set()),
    ],
)
def test_cada_paso_avisa_a_quien_dice_la_tabla(c, paso, disponible, a_quienes):
    avisos = _hasta(c, paso)

    assert _disponible(c.arboleda) == D(disponible)
    assert _a_quienes(avisos) == a_quienes


def test_el_aviso_del_paso_3_nombra_la_recepcion_de_ca1(c):
    (aviso,) = {a.texto for a in _hasta(c, 3)}

    assert aviso == "La bolsa de indirectos quedó rebasada con la recepción del pedido CA-1."


def test_el_aviso_del_paso_6_nombra_el_gasto(c):
    (aviso,) = {a.texto for a in _hasta(c, 6)}

    assert aviso == "La bolsa de indirectos quedó rebasada con el gasto indirecto «Fletes»."


def test_ningun_aviso_lleva_una_cifra_en_pesos(c):
    avisos = []
    for paso in PASOS:
        avisos += _avisos_tras(lambda paso=paso: paso(c))

    assert {a.texto for a in avisos} == {  # control: los textos de los avisos de la tabla
        "La bolsa de indirectos quedó rebasada con la recepción del pedido CA-1.",
        "La bolsa de indirectos quedó rebasada con el gasto indirecto «Fletes».",
    }
    for aviso in avisos:
        assert "$" not in aviso.texto
        assert not re.search(r"\d+[.,]\d\d", aviso.texto), aviso.texto


def test_la_recepcion_del_paso_3_y_el_gasto_del_paso_6_quedan_guardados(c):
    assert _a_quienes(_hasta(c, 3))
    assert Recepcion.objects.filter(pk=c.recepcion_del_paso_3.pk).exists()

    for paso in PASOS[3:5]:
        paso(c)
    assert _a_quienes(_avisos_tras(lambda: _paso_6(c)))
    assert GastoIndirecto.objects.get(pk=c.fletes.pk).monto == D("10.00")


def test_d_recibe_el_aviso_del_paso_3_con_la_liga_a_la_consulta_y_u_sin_ella(c):
    avisos = _hasta(c, 3)

    def enlace(usuario) -> str:
        return AvisoRecibido.objects.get(aviso__in=avisos, usuario=usuario).aviso.enlace

    assert enlace(c.d) == reverse("reportes:indirectos", args=[c.arboleda.pk])
    assert enlace(c.c1) == reverse("reportes:indirectos", args=[c.arboleda.pk])
    assert enlace(c.u) == ""


def test_d2_de_direccion_solo_en_cumbres_no_recibe_el_aviso_del_paso_3(c):
    a_quienes = _a_quienes(_hasta(c, 3))

    assert "d2" not in a_quienes
    assert "direccion" in a_quienes  # control: D sí


def test_devolver_un_garrafon_tras_el_paso_4_no_avisa(c):
    _hasta(c, 4)
    recepcion = c.recepcion_del_paso_4
    garrafon = recepcion.renglones.get(renglon__articulo=c.b2)

    avisos = _avisos_tras(
        lambda: devoluciones.devolver(c.a, recepcion, {garrafon: D("1")}, motivo="Llegó roto")
    )

    assert _disponible(c.arboleda) == D("-35.00")
    assert avisos == []


# Con el % en cero no avisa; cambiar el % o publicar otro presupuesto tampoco.


def test_cumbres_al_cero_no_avisa_al_rebasarla_un_gasto(c):
    avisos = _avisos_tras(lambda: c.capturar(c.c1, c.cumbres, "Topografía", HOY, "500.00"))

    assert _disponible(c.cumbres) == D("-500.00")
    assert avisos == []

    # Control, en la misma obra: dirección la pone al 0.01 %, sin aviso…
    avisos = _avisos_tras(lambda: indirectos.fijar(c.d, c.cumbres, "0.01"))
    assert bolsa_de_indirectos.de(c.cumbres).total == D("5.33")
    assert avisos == []
    # …y otro gasto de $1.00 sí avisa a D y a C2.
    avisos = _avisos_tras(lambda: c.capturar(c.c1, c.cumbres, "Copias", HOY, "1.00"))
    assert {"direccion", "c2"} <= _a_quienes(avisos)
    assert "c1" not in _a_quienes(avisos)


def test_bajar_el_porcentaje_de_arboleda_la_rebasa_sin_avisar(c):
    assert _disponible(c.arboleda) == D("814.54")

    avisos = _avisos_tras(lambda: indirectos.fijar(c.d, c.arboleda, "1.00"))

    bolsa = bolsa_de_indirectos.de(c.arboleda)
    assert (bolsa.total, bolsa.disponible, bolsa.rebasada) == (D("533.17"), D("-1867.33"), True)
    assert avisos == []


def test_publicar_la_urbanizacion_con_la_bolsa_rebasada_no_avisa(c):
    indirectos.fijar(c.d, c.arboleda, "1.00")

    avisos = _avisos_tras(lambda: publicar_sintetico(c.arboleda, de_otro_archivo()))

    bolsa = bolsa_de_indirectos.de(c.arboleda)
    assert (bolsa.total, bolsa.rebasada) == (D("1066.35"), True)
    assert avisos == []


# Pasar un gasto indirecto a otra obra (#74) le carga su monto a la bolsa de indirectos de la obra
# a la que llega: avisa como al capturarlo, aunque el monto no suba o baje; la obra de la que sale
# no avisa, y corregir sin cambiarle la obra sigue la regla de siempre.


@pytest.mark.parametrize(
    ("monto", "disponible"), [("500.00", "-500.00"), ("400.00", "-400.00")], ids=["igual", "menor"]
)
def test_pasar_la_topografia_de_cumbres_a_arboleda_la_deja_rebasada_y_avisa(c, monto, disponible):
    _paso_1(c)
    _paso_2(c)  # Arboleda queda con $0.00 disponibles
    topografia = c.capturar(c.c1, c.cumbres, "Topografía", dia(10, 8), "500.00")

    avisos = _avisos_tras(
        lambda: gastos_indirectos.corregir(
            c.c2, topografia, "Topografía", dia(10, 8), D(monto), obra=c.arboleda
        )
    )

    assert _disponible(c.arboleda) == D(disponible)
    assert _a_quienes(avisos) == TODOS - {"c2"}
    assert {a.texto for a in avisos} == {
        "La bolsa de indirectos quedó rebasada con el gasto indirecto «Topografía»."
    }


def test_pasar_la_topografia_a_arboleda_sin_rebasarla_no_avisa(c):
    topografia = c.capturar(c.c1, c.cumbres, "Topografía", dia(10, 8), "500.00")

    avisos = _avisos_tras(
        lambda: gastos_indirectos.corregir(
            c.c2, topografia, "Topografía", dia(10, 8), D("500.00"), obra=c.arboleda
        )
    )

    assert _disponible(c.arboleda) == D("314.54")
    assert avisos == []


def test_sacar_un_gasto_indirecto_de_arboleda_rebasada_no_avisa(c):
    for paso in PASOS[:6]:  # hasta «Fletes»: Arboleda queda en -$80.00
        paso(c)

    avisos = _avisos_tras(
        lambda: gastos_indirectos.corregir(
            c.c2, c.fletes, "Fletes", HOY, D("10.00"), obra=c.cumbres
        )
    )

    assert _disponible(c.arboleda) == D("-70.00")  # sigue rebasada
    assert avisos == []


@pytest.mark.parametrize(
    ("concepto", "monto", "a_quienes"),
    [
        ("Fletes", "5.00", set()),  # baja
        ("Fletes y maniobras", "10.00", set()),  # solo el concepto
        ("Fletes", "20.00", TODOS - {"c2"}),  # control: sube
    ],
    ids=["baja", "concepto", "sube"],
)
def test_corregir_con_la_misma_obra_avisa_solo_si_sube(c, concepto, monto, a_quienes):
    """Como manda la pantalla: siempre con la obra, aquí la misma."""
    for paso in PASOS[:6]:  # Arboleda en -$80.00
        paso(c)

    avisos = _avisos_tras(
        lambda: gastos_indirectos.corregir(c.c2, c.fletes, concepto, HOY, D(monto), obra=c.arboleda)
    )

    assert _a_quienes(avisos) == a_quienes
