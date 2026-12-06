"""La captura recibe un valor por cargo: un % o la cantidad acumulada hecha (#23, spec #20, ADR
0031). La medida contra la que se convierte la cantidad la pone el servidor, leída antes del
candado; la captura guarda el % y, junto a él, la instantánea de la cantidad, el total y la unidad.
Conserva lo de hoy: el motivo al bajar, de una a cinco fotos al subir (comunes a todo el envío),
el maistro mayor solo si cambia algo propio y nada si el % no cambia.

Datos (`avance.tests.utiles.con_medidas`), en el Edificio 1: «Cimbra de losa», 40 M2, propia;
«Losa de azotea», 51.80 M3, de un contratista; «Muro de block», 120 M2, propia; y el agrupador
«CIMENTACION», sin medida. Maistro mayor activo: «Maistro A»."""

from decimal import Decimal as D

import pytest

from avance import capturas
from avance.models import CapturaDeAvance
from avance.reglas import Cantidad
from avance.tests.utiles import CIMBRA_1, alcance_falso, con_medidas, version_nueva_con, ya_en
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from tests.consultas import alrededor_del_candado, anotar_consultas, renglones_leidos
from tests.fotos_de_avance import foto_de_avance

pytestmark = pytest.mark.django_db


@pytest.fixture
def m():
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    with alcance_falso() as alcance:
        datos = con_medidas(obra, control)
        alcance.dar(datos.losa)
        yield datos


@pytest.fixture
def fotos(archivos_en_memoria, m):
    def fotos(cuantas: int) -> list[str]:
        return [foto_de_avance(archivos_en_memoria, m.obra) for _ in range(cuantas)]

    return fotos


def _capturar(m, valores, **opciones):
    return capturas.capturar_valores(m.residente, m.obra, valores, **opciones)


def _instantanea(captura) -> tuple | None:
    if captura.medida_total is None:
        return None
    return (captura.medida_cantidad, captura.medida_total, captura.medida_unidad)


def _ultima(m, partida) -> CapturaDeAvance:
    return capturas.historial(partida, partida.lote)[0]


def _pasos(m, *partidas) -> list[int]:
    return [capturas.pasos([p])[(p.pk, p.lote_id)] for p in partidas]


# Un valor por cargo


def test_un_envio_registra_cada_cargo_con_su_porcentaje_y_las_fotos_comunes(m, fotos):
    ya_en(m, m.losa, 25)
    ya_en(m, m.muro, 75)
    del_envio = fotos(2)

    creadas = _capturar(
        m,
        {m.cimbra: Cantidad(D("18")), m.losa: 60, m.muro: 75},
        fotos=del_envio,
        maistro=m.maistro,
    )

    assert {c.partida_id: (c.paso, _instantanea(c)) for c in creadas} == {
        m.cimbra.pk: (45, (D("18"), D("40"), "M2")),
        m.losa.pk: (60, None),
    }
    claves = [{f.clave for f in captura.fotos.all()} for captura in creadas]
    assert [len(suyas) for suyas in claves] == [2, 2]
    assert claves[0] == claves[1]  # las mismas dos fotos del envío en cada una
    assert len(capturas.historial(m.muro, m.muro.lote)) == 1  # ya estaba en 75: nada nuevo


def test_cada_cantidad_lleva_su_propio_total_y_su_unidad(m, fotos):
    _capturar(
        m,
        {m.cimbra: Cantidad(D("18")), m.losa: Cantidad(D("17.10"))},
        fotos=fotos(1),
        maistro=m.maistro,
    )

    cimbra, losa = _ultima(m, m.cimbra), _ultima(m, m.losa)
    assert (cimbra.paso, _instantanea(cimbra)) == (45, (D("18"), D("40"), "M2"))
    assert (losa.paso, _instantanea(losa)) == (33, (D("17.10"), D("51.80"), "M3"))


def test_capturada_en_porcentaje_no_lleva_instantanea(m, fotos):
    _capturar(m, {m.cimbra: 40}, fotos=fotos(1), maistro=m.maistro)

    captura = _ultima(m, m.cimbra)
    assert (captura.paso, _instantanea(captura)) == (40, None)
    assert (captura.medida_cantidad, captura.medida_total, captura.medida_unidad) == (
        None,
        None,
        "",
    )


def test_la_cantidad_se_convierte_con_la_medida_de_la_version_vigente(m, fotos):
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))
    version_nueva_con(m.presupuesto, {CIMBRA_1: ("36", "M2")})

    with pytest.raises(capturas.CapturaRechazada, match="pide al menos una foto"):
        _capturar(m, {m.cimbra: Cantidad(D("18"))}, maistro=m.maistro)  # sube: pide foto
    _capturar(m, {m.cimbra: Cantidad(D("18"))}, fotos=fotos(1), maistro=m.maistro)

    captura = _ultima(m, m.cimbra)
    assert (captura.paso, _instantanea(captura)) == (50, (D("18"), D("36"), "M2"))


def test_la_cantidad_cero_es_una_captura_de_0_con_su_instantanea(m):
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))

    _capturar(m, {m.cimbra: Cantidad(D("0"))}, motivo="se volvió a medir", maistro=m.maistro)

    captura = _ultima(m, m.cimbra)
    assert (captura.paso, _instantanea(captura), captura.motivo) == (
        0,
        (D("0"), D("40"), "M2"),
        "se volvió a medir",
    )


# Sin medida


def test_una_cantidad_para_una_partida_sin_medida_rechaza_el_envio_entero(m, fotos):
    with pytest.raises(capturas.CapturaRechazada) as rechazo:
        _capturar(
            m,
            {m.cimbra: Cantidad(D("18")), m.cimentacion: Cantidad(D("5"))},
            fotos=fotos(1),
            maistro=m.maistro,
        )

    assert "«CIMENTACION» no tiene medida" in str(rechazo.value)
    assert not CapturaDeAvance.objects.exists()
    # Control: «Cimbra de losa» sola sí se registra.
    _capturar(m, {m.cimbra: Cantidad(D("18"))}, fotos=fotos(1), maistro=m.maistro)
    assert _pasos(m, m.cimbra) == [45]


# Motivo al bajar, fotos al subir


def test_bajar_por_cantidad_pide_motivo_y_con_el_se_registra_sin_fotos(m):
    ya_en(m, m.cimbra, 50, ("20", "40", "M2"))

    with pytest.raises(capturas.CapturaRechazada) as sin_motivo:
        _capturar(m, {m.cimbra: Cantidad(D("18"))}, maistro=m.maistro)

    assert str(sin_motivo.value) == f"Para bajar «{m.cimbra}» de 50 a 45 % escribe el motivo."
    assert _pasos(m, m.cimbra) == [50]
    _capturar(m, {m.cimbra: Cantidad(D("18"))}, motivo="se volvió a medir", maistro=m.maistro)
    captura = _ultima(m, m.cimbra)
    assert (captura.paso, captura.motivo, captura.fotos.count()) == (45, "se volvió a medir", 0)


def test_subir_por_cantidad_pide_una_foto_y_va_sin_motivo(m, fotos):
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))

    with pytest.raises(capturas.CapturaRechazada) as sin_foto:
        _capturar(m, {m.cimbra: Cantidad(D("22"))}, maistro=m.maistro)

    assert str(sin_foto.value) == "Subir el avance pide al menos una foto (hasta 5) de cómo quedó."
    assert _pasos(m, m.cimbra) == [45]
    _capturar(m, {m.cimbra: Cantidad(D("22"))}, fotos=fotos(1), maistro=m.maistro)
    captura = _ultima(m, m.cimbra)
    assert (captura.paso, captura.motivo) == (55, "")


def test_subir_por_cantidad_admite_cinco_fotos_y_no_seis(m, fotos):
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))

    with pytest.raises(capturas.CapturaRechazada, match="a lo más 5 fotos"):
        _capturar(m, {m.cimbra: Cantidad(D("22"))}, fotos=fotos(6), maistro=m.maistro)
    assert _pasos(m, m.cimbra) == [45]

    (captura,) = _capturar(m, {m.cimbra: Cantidad(D("22"))}, fotos=fotos(5), maistro=m.maistro)
    assert (captura.paso, captura.fotos.count()) == (55, 5)


def test_una_baja_por_cantidad_y_una_subida_por_porcentaje_piden_motivo_y_foto(m, fotos):
    ya_en(m, m.cimbra, 50, ("20", "40", "M2"))
    ya_en(m, m.losa, 25)
    valores = {m.cimbra: Cantidad(D("18")), m.losa: 60}

    with pytest.raises(capturas.CapturaRechazada, match="escribe el motivo"):
        _capturar(m, valores, fotos=fotos(1), maistro=m.maistro)
    with pytest.raises(capturas.CapturaRechazada, match="pide al menos una foto"):
        _capturar(m, valores, motivo="se volvió a medir", maistro=m.maistro)
    assert _pasos(m, m.cimbra, m.losa) == [50, 25]

    _capturar(m, valores, motivo="se volvió a medir", fotos=fotos(1), maistro=m.maistro)

    cimbra, losa = _ultima(m, m.cimbra), _ultima(m, m.losa)
    assert (cimbra.paso, cimbra.motivo) == (45, "se volvió a medir")
    assert (losa.paso, losa.motivo) == (60, "")  # el motivo queda solo en la que baja


def test_de_mas_de_lo_presupuestado_bajar_a_110_de_120_baja_a_91_y_pide_motivo(m):
    ya_en(m, m.muro, 100, ("130", "120", "M2"))

    with pytest.raises(capturas.CapturaRechazada) as sin_motivo:
        _capturar(m, {m.muro: Cantidad(D("110"))}, maistro=m.maistro)

    assert "de 100 a 91 %" in str(sin_motivo.value)
    _capturar(m, {m.muro: Cantidad(D("110"))}, motivo="se volvió a medir", maistro=m.maistro)
    assert _pasos(m, m.muro) == [91]


# El maistro mayor


def test_lo_propio_que_cambia_pide_el_maistro_y_lo_del_contratista_va_sin_el(m, fotos):
    ya_en(m, m.losa, 25)
    valores = {m.cimbra: Cantidad(D("18")), m.losa: 60}

    with pytest.raises(capturas.CapturaRechazada, match="Elige el maistro mayor"):
        _capturar(m, valores, fotos=fotos(1))
    assert not CapturaDeAvance.objects.filter(paso__in=[45, 60]).exists()

    _capturar(m, valores, fotos=fotos(1), maistro=m.maistro)

    cimbra, losa = _ultima(m, m.cimbra), _ultima(m, m.losa)
    assert (cimbra.maistro, cimbra.de_contratista) == (m.maistro, False)
    assert (losa.maistro, losa.de_contratista) == (None, True)


def test_lo_propio_que_sigue_en_su_porcentaje_no_pide_maistro(m, fotos):
    ya_en(m, m.cimbra, 45, ("18", "40", "M2"))
    ya_en(m, m.losa, 25)

    creadas = _capturar(m, {m.cimbra: Cantidad(D("18.2")), m.losa: 60}, fotos=fotos(1))

    assert [(c.partida_id, c.paso, c.maistro) for c in creadas] == [(m.losa.pk, 60, None)]
    assert _pasos(m, m.cimbra) == [45]
    assert len(capturas.historial(m.cimbra, m.cimbra.lote)) == 1


# Más de lo presupuestado


@pytest.mark.parametrize(
    ("escrita", "marcada"),
    [("130", True), ("120", False), ("120.000001", True)],
    ids=["130", "120", "120.000001"],
)
def test_pasar_del_total_guarda_100_con_la_cantidad_real_y_la_marca(m, fotos, escrita, marcada):
    ya_en(m, m.muro, 75, ("90", "120", "M2"))

    (captura,) = _capturar(m, {m.muro: Cantidad(D(escrita))}, fotos=fotos(1), maistro=m.maistro)

    assert (captura.paso, _instantanea(captura)) == (100, (D(escrita), D("120"), "M2"))
    assert captura.mas_de_lo_presupuestado is marcada


# El mismo %


def test_una_cantidad_que_deja_el_mismo_porcentaje_no_crea_nada_ni_pide_fotos_ni_maistro(m, fotos):
    ya_en(m, m.muro, 75, ("90", "120", "M2"))

    assert _capturar(m, {m.muro: Cantidad(D("91"))}) == []  # 75.8 %: sigue en 75

    assert len(capturas.historial(m.muro, m.muro.lote)) == 1
    # Control: 92.4 de 120 es 77 %, y sí registra.
    (captura,) = _capturar(m, {m.muro: Cantidad(D("92.4"))}, fotos=fotos(1), maistro=m.maistro)
    assert captura.paso == 77


def test_de_mas_sobre_una_partida_al_100_no_crea_nada_ni_la_marca(m):
    ya_en(m, m.muro, 100, ("120", "120", "M2"))

    assert _capturar(m, {m.muro: Cantidad(D("130"))}) == []

    (ultima,) = capturas.historial(m.muro, m.muro.lote)
    assert (ultima.paso, ultima.mas_de_lo_presupuestado) == (100, False)


def test_la_cantidad_del_mismo_porcentaje_que_una_captura_en_porcentaje_no_crea_nada(m):
    ya_en(m, m.cimbra, 50)

    assert _capturar(m, {m.cimbra: Cantidad(D("20"))}) == []
    assert len(capturas.historial(m.cimbra, m.cimbra.lote)) == 1


# La captura de hoy, como atajo


def test_la_captura_de_hoy_con_un_mismo_paso_sigue_igual(m, fotos):
    ya_en(m, m.cimbra, 25)
    ya_en(m, m.muro, 25)

    creadas = capturas.capturar(
        m.residente, m.obra, [m.cimbra, m.muro], 50, fotos=fotos(1), maistro=m.maistro
    )

    assert [(c.partida_id, c.paso, _instantanea(c)) for c in creadas] == [
        (m.cimbra.pk, 50, None),
        (m.muro.pk, 50, None),
    ]


# La medida, antes del candado


def test_la_medida_se_lee_antes_de_tomar_el_candado_de_la_obra(m, fotos):
    del_envio = fotos(1)

    with anotar_consultas() as consultas:
        _capturar(m, {m.cimbra: Cantidad(D("18"))}, fotos=del_envio, maistro=m.maistro)

    antes, bajo = alrededor_del_candado(consultas)
    assert renglones_leidos(bajo) == 0  # bajo el candado no se lee la versión vigente
    assert renglones_leidos(antes) > 0  # la medida sí, antes
    captura = _ultima(m, m.cimbra)
    assert (captura.paso, _instantanea(captura)) == (45, (D("18"), D("40"), "M2"))
