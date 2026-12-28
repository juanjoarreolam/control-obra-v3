"""El saldo inicial de avance en cantidad (#25, spec #20, ADR 0031): cada partida del lote con
medida del avance se captura en la cantidad acumulada hecha contra su total y su unidad en ese lote
(«de 40 M2») o en %, con el mismo control que la partida en un lote; sin medida, solo en %. El paso
del saldo guarda el % y, si se capturó en cantidad, la instantánea, que al cerrar pasa a la captura.
«Copiar del lote anterior» copia el %; «todo al 100 hasta esta partida» guarda la cantidad igual al
total donde hay medida.

Datos (`s`): `con_cimentacion_y_losas` en dos edificios (un lote cada uno), con el saldo abierto
y control de obra en la pantalla. En cada edificio, en este orden: «Cimentación» (el agrupador
«CIMENTACION EDIFICIO», sin medida), «Firme» (la cimbra de «LOSA N1», 51.80 M3), «Muros» (las
trabes de «LOSA N1», 40 M2 en el Edificio 1 y 36 M2 en el 2) y «Aplanado» (la malla de «LOSA N2»,
498.80 M2).

Las cantidades se leen con el formateador común (`cifras.con_sus_decimales`), sin ceros de
relleno: 51.80 se lee «51.8» y 498.80, «498.8», como en la partida en un lote (#23)."""

import datetime
import re
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.urls import reverse

from avance import reglas, saldo_inicial
from avance.models import CapturaDeAvance, PasoDelSaldoInicial
from avance.tests.utiles import CIMBRA_1, CIMENTACION_1, LOSA_DE_AZOTEA_1, MURO_DE_BLOCK_1, medir
from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    ANCLAJE,
    CIMBRA_DE_LOSA,
    CT0_25X35,
    CT0_25X40,
    CT2_25X35,
    EXCAVACION,
    LOSA_PLANA,
    MALLA_DE_LOSA,
    TRABES,
    archivo_sintetico,
    cimentacion,
    con_cimentacion_y_losas,
    concepto_de_la_cimentacion,
    concepto_de_la_losa,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, texto
from tests.envio import lo_que_manda

pytestmark = pytest.mark.django_db

FIRME = {1: CIMBRA_1, 2: concepto_de_la_losa(2, 1, CIMBRA_DE_LOSA)}
MUROS = {1: MURO_DE_BLOCK_1, 2: concepto_de_la_losa(2, 1, TRABES)}
APLANADO = {1: LOSA_DE_AZOTEA_1, 2: concepto_de_la_losa(2, 2, MALLA_DE_LOSA)}
CIMENTACION = {1: CIMENTACION_1, 2: cimentacion(2)}
MEDIDAS = {
    FIRME[1]: ("51.80", "M3"),
    MUROS[1]: ("40", "M2"),
    APLANADO[1]: ("498.80", "M2"),
    FIRME[2]: ("51.80", "M3"),
    MUROS[2]: ("36", "M2"),
    APLANADO[2]: ("498.80", "M2"),
}


def _medir(presupuesto, medidas: dict) -> None:
    for opus_id, (cantidad, unidad) in medidas.items():
        medir(presupuesto, opus_id, cantidad, unidad)


@pytest.fixture
def s(client):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    nombres = {
        renglon_de_opus(presupuesto, CIMENTACION[1]): "Cimentación",
        renglon_de_opus(presupuesto, FIRME[1]): "Firme",
        renglon_de_opus(presupuesto, MUROS[1]): "Muros",
        renglon_de_opus(presupuesto, APLANADO[1]): "Aplanado",
    }
    partidas.elegir(control, presupuesto, list(nombres), nombres=nombres)
    _medir(presupuesto, MEDIDAS)
    residente = crear_usuario("residente")
    asignar(residente, "residente", obra)
    saldo_inicial.abrir(control, obra)
    client.force_login(control)
    por_su_renglon = {p.renglon.opus_id: p for p in vigente.partidas(presupuesto)}
    return SimpleNamespace(
        obra=obra,
        presupuesto=presupuesto,
        control=control,
        residente=residente,
        **{
            nombre: {e: por_su_renglon[ids[e]] for e in (1, 2)}
            for nombre, ids in (
                ("cimentacion", CIMENTACION),
                ("firme", FIRME),
                ("muros", MUROS),
                ("aplanado", APLANADO),
            )
        },
    )


def _url(s, edificio: int = 1) -> str:
    lote = s.muros[edificio].lote_id
    return reverse("avance:saldo_del_lote", args=[s.presupuesto.pk, lote])


def _pantalla(client, s, edificio: int = 1) -> str:
    return client.get(_url(s, edificio)).content.decode()


def _formulario(html: str) -> dict:
    """Lo que manda el formulario del lote tal como se pinta, sin tocar nada (`tests.envio`):
    cada campo de texto con su valor y cada opción marcada."""
    return dict(lo_que_manda(html, "[data-saldo-del-lote]"))


def _guardar(client, s, edificio: int = 1, **cambios):
    """Manda el lote como está en la pantalla, con los `cambios` (`{campo: valor}`; None quita el
    campo, como un % que se desmarca), y «Guardar»."""
    datos = _formulario(_pantalla(client, s, edificio))
    for campo, valor in cambios.items():
        if valor is None:
            datos.pop(campo, None)
        else:
            datos[campo] = valor
    return client.post(_url(s, edificio), {"guardar": "1", **datos})


def _cantidad(partida, escrita: str) -> dict:
    """Escribe la cantidad y nada más: lo que la pantalla traiga marcado en % viaja con ella, como
    sin JavaScript, donde una opción marcada no se desmarca."""
    return {f"cantidad-{partida.pk}": escrita}


def _porcentaje(partida, escrito: str) -> dict:
    """Elige «Otra» con su % y borra la cantidad."""
    return {
        f"paso-{partida.pk}": "otra",
        f"otro-{partida.pk}": escrito,
        f"cantidad-{partida.pk}": "",
    }


def _con(**cambios) -> dict:
    return {campo: valor for grupo in cambios.values() for campo, valor in grupo.items()}


def _guardado(partida):
    """Lo guardado de la partida en el saldo: (%, cantidad, total, unidad); None si nada."""
    return (
        PasoDelSaldoInicial.objects.filter(partida=partida)
        .values_list("paso", "medida_cantidad", "medida_total", "medida_unidad")
        .first()
    )


def _guardar_en(s, edificio: int, valores: dict) -> None:
    saldo_inicial.guardar(s.presupuesto, s.muros[edificio].lote, valores)


def _renglon(html: str, partida) -> str:
    return elemento(html, f"#partida-{partida.pk}")


def _se_lee(html: str, partida) -> str:
    """Lo guardado de la partida como se lee en su renglón."""
    return texto(elemento(_renglon(html, partida), "[data-paso]"))


def _medida(html: str, partida) -> str:
    return texto(elemento(_renglon(html, partida), "[data-medida]"))


def _rechazo(respuesta) -> str:
    return texto(elemento(respuesta.content.decode(), "[data-rechazo]"))


# Cada partida con medida se captura en cantidad o en %, con su total y su unidad en ese lote


def test_junto_al_campo_se_leen_el_total_y_la_unidad_de_la_partida_en_su_lote(client, s):
    uno, dos = _pantalla(client, s, 1), _pantalla(client, s, 2)

    assert _medida(uno, s.muros[1]) == "de 40 M2"
    assert _medida(dos, s.muros[2]) == "de 36 M2"
    assert re.search(rf'name="cantidad-{s.muros[1].pk}"', _renglon(uno, s.muros[1]))
    # Con medida también se elige el %: los atajos y «Otra».
    assert f'name="paso-{s.muros[1].pk}" value="25"' in _renglon(uno, s.muros[1])
    assert f'name="otro-{s.muros[1].pk}"' in _renglon(uno, s.muros[1])


def test_la_cantidad_del_saldo_se_pide_a_la_fecha_de_corte_y_no_a_hoy(client, s):
    muros = elemento(_renglon(_pantalla(client, s), s.muros[1]), "[data-cantidad]")

    assert s.obra.fecha_de_corte == datetime.date(2026, 10, 1)
    assert texto(muros).startswith("Cantidad hecha al 01/10/2026")
    assert "hasta hoy" not in muros


def test_el_agrupador_solo_se_captura_en_porcentaje_y_muros_si_tiene_el_campo(client, s):
    html = _pantalla(client, s)

    cimentacion = _renglon(html, s.cimentacion[1])
    assert "cantidad-" not in cimentacion and "data-medida" not in cimentacion
    assert f'name="paso-{s.cimentacion[1].pk}" value="50"' in cimentacion
    # Control: Muros, en la misma pantalla, sí tiene el campo.
    assert f'name="cantidad-{s.muros[1].pk}"' in _renglon(html, s.muros[1])


@pytest.fixture
def variadas(client):
    """En el Edificio 1, con el saldo abierto: «Muros» (la cimbra de «LOSA N1», 40 M2);
    «Contraligas» (CT-0 25x40 en M2 y CT-0 25x35 en ML) y «Anclas» (el anclaje y las trabes de
    «LOSA N1», 12.50 «M2» y 27.50 «m2»), de varios conceptos; y como conceptos sueltos la
    excavación (en «%»), la losa plana (total en cero) y la CT-2 (sin unidad)."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = prototipo_de_cimentacion_y_losas(obra, edificios=2)
    sueltos = {
        CIMBRA_1: "Muros",
        concepto_de_la_cimentacion(1, EXCAVACION): "En porcentaje",
        concepto_de_la_cimentacion(1, LOSA_PLANA): "Total en cero",
        concepto_de_la_cimentacion(1, CT2_25X35): "Sin unidad",
    }
    nombres = {renglon_de_opus(presupuesto, i): nombre for i, nombre in sueltos.items()}
    partidas.elegir(control, presupuesto, list(nombres), nombres=nombres)
    contraligas = [concepto_de_la_cimentacion(1, c) for c in (CT0_25X40, CT0_25X35)]
    anclas = [concepto_de_la_losa(1, 1, c) for c in (ANCLAJE, TRABES)]
    for conceptos, nombre in ((contraligas, "Contraligas"), (anclas, "Anclas")):
        partidas.juntar(
            control, presupuesto, [renglon_de_opus(presupuesto, c) for c in conceptos], nombre
        )
    _medir(
        presupuesto,
        {
            CIMBRA_1: ("40", "M2"),
            contraligas[0]: ("12.50", "M2"),
            contraligas[1]: ("27.50", "ML"),
            anclas[0]: ("12.50", "M2"),
            anclas[1]: ("27.50", "m2"),
            concepto_de_la_cimentacion(1, EXCAVACION): ("10", "%"),
            concepto_de_la_cimentacion(1, LOSA_PLANA): ("0", "M2"),
            concepto_de_la_cimentacion(1, CT2_25X35): ("10", ""),
        },
    )
    saldo_inicial.abrir(control, obra)
    client.force_login(control)
    del_lote = {
        nombre: PartidaDeControl.objects.get(renglon__opus_id=opus_id)
        for opus_id, nombre in sueltos.items()
    } | {
        nombre: PartidaDeControl.objects.get(conceptos__renglon__opus_id=conceptos[0])
        for conceptos, nombre in ((contraligas, "Contraligas"), (anclas, "Anclas"))
    }
    url = reverse("avance:saldo_del_lote", args=[presupuesto.pk, del_lote["Muros"].lote_id])
    return SimpleNamespace(html=client.get(url).content.decode(), **del_lote)


def test_la_de_varios_conceptos_en_m2_y_ml_solo_en_porcentaje_y_la_de_m2_y_m2_con_campo(
    variadas,
):
    contraligas = _renglon(variadas.html, variadas.Contraligas)
    anclas = _renglon(variadas.html, variadas.Anclas)

    assert "cantidad-" not in contraligas and "data-medida" not in contraligas
    assert f'name="paso-{variadas.Contraligas.pk}" value="otra"' in contraligas
    # Control: la de «M2» y «m2» (12.50 + 27.50) sí, contra la suma: «de 40».
    assert f'name="cantidad-{variadas.Anclas.pk}"' in anclas
    assert _medida(variadas.html, variadas.Anclas) == "de 40 M2"


@pytest.mark.parametrize("nombre", ["En porcentaje", "Total en cero", "Sin unidad"])
def test_el_concepto_en_porcentaje_el_de_total_cero_y_el_sin_unidad_solo_en_porcentaje(
    variadas, nombre
):
    partida = vars(variadas)[nombre]
    renglon = _renglon(variadas.html, partida)

    assert "cantidad-" not in renglon and "data-medida" not in renglon
    assert f'name="paso-{partida.pk}" value="otra"' in renglon
    # Control: Muros, en la misma pantalla, sí tiene el campo.
    assert _medida(variadas.html, variadas.Muros) == "de 40 M2"


def test_la_pendiente_para_control_de_obra_sigue_sin_control_con_su_aviso(client, s):
    # Una versión mete a Firme en la Cimentación, que es partida: las dos quedan pendientes.
    publicar_sintetico(s.obra, con_cimentacion_y_losas(2, movidos={FIRME[1]: CIMENTACION[1]}))
    _medir(s.presupuesto, MEDIDAS)

    html = _pantalla(client, s)

    firme = _renglon(html, s.firme[1])
    assert "no entra en el saldo inicial" in texto(firme)
    assert "cantidad-" not in firme and "paso-" not in firme
    # Control: Muros sí se captura, con su campo.
    assert _medida(html, s.muros[1]) == "de 40 M2"


def test_sin_lotes_guarniciones_se_captura_en_cantidad_y_no_se_copia(client):
    obra = crear_obra("Urbanización")
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = publicar_sintetico(obra).presupuesto
    assert presupuesto.nivel_de_lotificacion is None
    renglon = renglon_de_opus(presupuesto, 22)
    partidas.elegir(control, presupuesto, [renglon], nombres={renglon: "Guarniciones"})
    medir(presupuesto, 22, "498.80", "ML")
    saldo_inicial.abrir(control, obra)
    (fila,) = saldo_inicial.filas(presupuesto)
    url = reverse("avance:saldo_del_presupuesto", args=[presupuesto.pk])
    client.force_login(control)

    html = client.get(url).content.decode()
    client.post(url, {**_formulario(html), f"cantidad-{fila.partida.pk}": "199.52", "guardar": "1"})

    assert _medida(html, fila.partida) == "de 498.8 ML"
    assert 'name="copiar"' not in html
    assert _guardado(fila.partida) == (40, D("199.52"), D("498.80"), "ML")


# La cantidad se convierte al % con la regla común


@pytest.mark.parametrize(
    ("total", "unidad", "escrita", "porcentaje"),
    [
        ("40", "M2", "18", 45),
        ("51.80", "M3", "25.90", 50),
        ("51.80", "M3", "17.10", 33),
        ("51.80", "M3", "17.09", 32),
        ("51.80", "M3", "51.79", 99),
        ("51.80", "M3", "51.80", 100),
        ("498.80", "M2", "199.52", 40),
        ("498.80", "M2", "199.51", 39),
        ("100", "M2", "99.9", 99),
        ("1", "PZA", "0.29", 29),
        ("40", "M2", "0", 0),
        ("40", "M2", "0.39", 0),
        ("40", "M2", "0.40", 1),
    ],
)
def test_la_cantidad_guardada_se_convierte_al_porcentaje_con_la_regla_comun(
    client, s, total, unidad, escrita, porcentaje
):
    medir(s.presupuesto, MUROS[1], total, unidad)

    _guardar(client, s, **_cantidad(s.muros[1], escrita))

    assert _guardado(s.muros[1]) == (porcentaje, D(escrita), D(total), unidad)


def test_sin_javascript_18_en_muros_guarda_45_con_18_de_40(client, s):
    """Lo que manda la pantalla de un lote recién abierto, con solo la cantidad escrita: ninguna
    opción de % viene marcada en una partida con medida, así que no choca con la cantidad."""
    html = _pantalla(client, s)
    datos = _formulario(html)
    assert f"paso-{s.muros[1].pk}" not in datos

    client.post(_url(s), {**datos, f"cantidad-{s.muros[1].pk}": "18", "guardar": "1"})

    assert _guardado(s.muros[1]) == (45, D("18"), D("40"), "M2")
    assert _se_lee(_pantalla(client, s), s.muros[1]) == "18 de 40 M2 · 45 %"


def test_sin_javascript_tras_el_primer_guardar_18_en_muros_guarda_45(client, s):
    """El primer «Guardar» del lote guarda también lo que no se tocó (Muros queda en 0 %). Al
    volver, Muros no trae ningún % marcado: escribir solo su cantidad no choca con él."""
    _guardar(client, s, **_cantidad(s.firme[1], "25.90"))
    assert _guardado(s.muros[1]) == (0, None, None, "")
    datos = _formulario(_pantalla(client, s))
    assert f"paso-{s.muros[1].pk}" not in datos
    # Control: la que no tiene medida sí vuelve con su % marcado.
    assert datos[f"paso-{s.cimentacion[1].pk}"] == "0"

    respuesta = client.post(_url(s), {**datos, f"cantidad-{s.muros[1].pk}": "18", "guardar": "1"})

    assert respuesta.status_code == 302
    assert _guardado(s.muros[1]) == (45, D("18"), D("40"), "M2")
    assert _guardado(s.firme[1]) == (50, D("25.90"), D("51.80"), "M3")


@pytest.mark.parametrize("en_porcentaje", [25, 33], ids=["un_atajo", "otra"])
def test_sin_javascript_muros_guardado_en_porcentaje_se_captura_en_cantidad(
    client, s, en_porcentaje
):
    _guardar_en(s, 1, {s.muros[1]: en_porcentaje, s.cimentacion[1]: 50})
    html = _pantalla(client, s)
    datos = _formulario(html)
    # Muros, con medida, vuelve sin % marcado ni escrito: lo guardado se lee en su renglón.
    assert f"paso-{s.muros[1].pk}" not in datos
    assert datos[f"otro-{s.muros[1].pk}"] == ""
    assert _se_lee(html, s.muros[1]) == f"{en_porcentaje} %"
    # Control: la Cimentación, sin medida, vuelve con su atajo marcado.
    assert datos[f"paso-{s.cimentacion[1].pk}"] == "50"

    respuesta = client.post(_url(s), {**datos, f"cantidad-{s.muros[1].pk}": "18", "guardar": "1"})

    assert respuesta.status_code == 302
    assert _guardado(s.muros[1]) == (45, D("18"), D("40"), "M2")
    assert _guardado(s.cimentacion[1]) == (50, None, None, "")


def test_tras_guardar_0_29_de_1_pza_se_lee_29(client, s):
    medir(s.presupuesto, MUROS[1], "1", "PZA")

    _guardar(client, s, **_cantidad(s.muros[1], "0.29"))

    assert _se_lee(_pantalla(client, s), s.muros[1]) == "0.29 de 1 PZA · 29 %"


# Un envío mezcla cantidad, % y renglones sin tocar


def test_un_envio_mezcla_cantidad_porcentaje_y_un_renglon_sin_tocar(client, s):
    _guardar_en(s, 1, {s.firme[1]: 75})

    _guardar(
        client,
        s,
        **_con(muros=_cantidad(s.muros[1], "18"), cimentacion=_porcentaje(s.cimentacion[1], "40")),
    )

    assert _guardado(s.muros[1]) == (45, D("18"), D("40"), "M2")
    assert _guardado(s.cimentacion[1]) == (40, None, None, "")
    assert _guardado(s.firme[1]) == (75, None, None, "")
    html = _pantalla(client, s)
    assert _se_lee(html, s.muros[1]) == "18 de 40 M2 · 45 %"
    assert _se_lee(html, s.cimentacion[1]) == "40 %"
    assert _se_lee(html, s.firme[1]) == "75 %"
    # Lo guardado en cantidad se lee en el renglón; su campo va vacío, sin cambio, y sin % marcado.
    assert re.search(rf'name="cantidad-{s.muros[1].pk}"[^>]*value=""', html)
    assert f"paso-{s.muros[1].pk}" not in _formulario(html)
    # Control: la que no tiene medida sí vuelve con su % marcado, en «Otra» con su 40.
    assert _formulario(html)[f"paso-{s.cimentacion[1].pk}"] == "otra"
    assert _formulario(html)[f"otro-{s.cimentacion[1].pk}"] == "40"


def test_muros_guardado_en_cantidad_y_capturado_despues_en_porcentaje_queda_sin_cantidad(client, s):
    _guardar_en(s, 1, {s.muros[1]: reglas.Cantidad(D("18"))})

    _guardar(client, s, **_porcentaje(s.muros[1], "40"))

    assert _guardado(s.muros[1]) == (40, None, None, "")
    assert _se_lee(_pantalla(client, s), s.muros[1]) == "40 %"


# Cuando la cantidad pasa del total


@pytest.mark.parametrize(
    ("escrita", "de_mas"),
    [("130", True), ("120", False), ("120.000001", True)],
)
def test_la_cantidad_que_pasa_del_total_guarda_100_con_la_real_y_se_marca(
    client, s, escrita, de_mas
):
    medir(s.presupuesto, APLANADO[1], "120", "M2")

    _guardar(client, s, **_cantidad(s.aplanado[1], escrita))

    assert _guardado(s.aplanado[1]) == (100, D(escrita), D("120"), "M2")
    renglon = _renglon(_pantalla(client, s), s.aplanado[1])
    assert ("más de lo presupuestado" in texto(renglon)) is de_mas


# Reenviar sin tocar nada no mueve lo guardado


def test_firme_en_33_por_ciento_reenviado_sin_tocar_no_baja_a_32(client, s):
    _guardar_en(s, 1, {s.firme[1]: 33})

    _guardar(client, s)

    assert _guardado(s.firme[1]) == (33, None, None, "")


def test_muros_en_18_de_40_reenviado_tras_una_version_de_36_no_se_mueve(client, s):
    _guardar_en(s, 1, {s.muros[1]: reglas.Cantidad(D("18"))})
    publicar_sintetico(s.obra, con_cimentacion_y_losas(2))
    _medir(s.presupuesto, {**MEDIDAS, MUROS[1]: ("36", "M2")})

    _guardar(client, s)

    assert _guardado(s.muros[1]) == (45, D("18"), D("40"), "M2")
    # Control, en la misma pantalla: escribir 20 sí lo mueve, contra los 36 de hoy.
    _guardar(client, s, **_cantidad(s.muros[1], "20"))
    assert _guardado(s.muros[1]) == (55, D("20"), D("36"), "M2")


def test_lo_que_otro_guardo_antes_del_candado_no_se_pisa_con_lo_que_se_leyo(s, monkeypatch):
    """Dos personas guardan el mismo lote a la vez. Lo que la otra guardó en Muros (20 de 40 M2,
    50 %) entre que este guardado leyó el lote y tomó el candado se queda: Muros no viene en este
    envío y conserva lo de bajo el candado, no los 18 de 40 que se leyeron antes."""
    _guardar_en(s, 1, {s.muros[1]: reglas.Cantidad(D("18"))})
    bloquear = saldo_inicial._bloquear

    def la_otra_guarda_antes(obra):
        PasoDelSaldoInicial.objects.filter(partida=s.muros[1]).update(
            paso=50, medida_cantidad=D("20")
        )
        return bloquear(obra)

    monkeypatch.setattr(saldo_inicial, "_bloquear", la_otra_guarda_antes)
    _guardar_en(s, 1, {s.firme[1]: 33, s.muros[1]: None})

    assert _guardado(s.muros[1]) == (50, D("20"), D("40"), "M2")
    assert _guardado(s.firme[1]) == (33, None, None, "")  # control: lo que este mandó


# Un valor inválido rechaza el envío entero


def test_muros_menos_1_y_firme_25_90_se_rechazan_juntos_y_conservan_lo_escrito(client, s):
    _guardar_en(s, 1, {s.muros[1]: 25, s.firme[1]: 0})

    respuesta = _guardar(
        client,
        s,
        **_con(muros=_cantidad(s.muros[1], "-1"), firme=_cantidad(s.firme[1], "25.90")),
    )

    assert _rechazo(respuesta) == "La cantidad hecha no puede ser negativa."
    assert _guardado(s.muros[1]) == (25, None, None, "")
    assert _guardado(s.firme[1]) == (0, None, None, "")
    html = respuesta.content.decode()
    assert re.search(rf'name="cantidad-{s.muros[1].pk}"[^>]*value="-1"', html)
    assert re.search(rf'name="cantidad-{s.firme[1].pk}"[^>]*value="25.90"', html)


@pytest.mark.parametrize(
    ("escrita", "porque"),
    [
        ("18.1234567", "La cantidad lleva a lo más 6 decimales."),
        ("dieciocho", "«dieciocho» no se lee como cifra: escribe la cantidad como 18 o 1,234.5."),
    ],
)
def test_una_cantidad_invalida_se_rechaza(client, s, escrita, porque):
    respuesta = _guardar(client, s, **_cantidad(s.muros[1], escrita))

    assert _rechazo(respuesta) == porque
    assert _guardado(s.muros[1]) is None


def test_una_cantidad_con_seis_decimales_se_guarda(client, s):
    _guardar(client, s, **_cantidad(s.muros[1], "18.123456"))

    assert _guardado(s.muros[1]) == (45, D("18.123456"), D("40"), "M2")


@pytest.mark.parametrize(
    ("escrito", "guardado"),
    [("101", None), ("100", 100), ("-5", None), ("0", 0), ("40.5", None), ("40", 40)],
)
def test_en_porcentaje_solo_un_entero_de_0_a_100(client, s, escrito, guardado):
    respuesta = _guardar(client, s, **_porcentaje(s.muros[1], escrito))

    if guardado is None:
        assert _rechazo(respuesta) == "El avance es un % entero de 0 a 100."
        assert _guardado(s.muros[1]) is None
    else:
        assert _guardado(s.muros[1]) == (guardado, None, None, "")


def test_una_cantidad_armada_para_la_cimentacion_sin_medida_se_rechaza(client, s):
    respuesta = _guardar(
        client,
        s,
        **{f"cantidad-{s.cimentacion[1].pk}": "18", f"paso-{s.cimentacion[1].pk}": None},
    )

    assert _rechazo(respuesta) == (
        "«Cimentación» no tiene medida del avance: su avance se captura en %, no en cantidad."
    )
    assert not PasoDelSaldoInicial.objects.exists()
    # Control: la misma cantidad en Muros se guarda.
    _guardar(client, s, **_cantidad(s.muros[1], "18"))
    assert _guardado(s.muros[1]) == (45, D("18"), D("40"), "M2")


# «Copiar del lote anterior» copia el %


def _en_el_1(s) -> None:
    _guardar_en(
        s,
        1,
        {
            s.muros[1]: reglas.Cantidad(D("18")),
            s.firme[1]: reglas.Cantidad(D("51.79")),
            s.cimentacion[1]: 40,
        },
    )


def test_copiar_lleva_el_porcentaje_de_cada_partida_sin_su_cantidad(client, s):
    _en_el_1(s)
    assert _guardado(s.firme[1]) == (99, D("51.79"), D("51.80"), "M3")

    _guardar(client, s, 2, copiar="1")

    assert _guardado(s.muros[2]) == (45, None, None, "")
    assert _guardado(s.firme[2]) == (99, None, None, "")
    assert _guardado(s.cimentacion[2]) == (40, None, None, "")


def test_lo_copiado_reemplaza_la_cantidad_que_traia_el_lote(client, s):
    _en_el_1(s)
    _guardar_en(s, 2, {s.muros[2]: reglas.Cantidad(D("10"))})
    assert _guardado(s.muros[2]) == (27, D("10"), D("36"), "M2")

    _guardar(client, s, 2, copiar="1")

    assert _guardado(s.muros[2]) == (45, None, None, "")
    assert _se_lee(_pantalla(client, s, 2), s.muros[2]) == "45 %"


def test_la_que_paso_del_total_se_copia_al_100_sin_cantidad_ni_marca(client, s):
    medir(s.presupuesto, APLANADO[1], "120", "M2")
    _guardar_en(s, 1, {s.aplanado[1]: reglas.Cantidad(D("130"))})

    _guardar(client, s, 2, copiar="1")

    assert _guardado(s.aplanado[2]) == (100, None, None, "")
    assert "más de lo presupuestado" not in texto(_renglon(_pantalla(client, s, 2), s.aplanado[2]))
    # Control: en el Edificio 1 sí lleva la marca.
    assert "más de lo presupuestado" in texto(_renglon(_pantalla(client, s, 1), s.aplanado[1]))


def _con_trazo_en_el_1_y_pretil_en_el_2() -> bytes:
    """El sintético con un agrupador «Trazo» (renglón 100, con un concepto, 200) solo en el
    Edificio 1 y antes de su «Cimentación» y sus «Muros», y un agrupador «Pretil» (renglón 300, con
    un concepto, 400) solo en el Edificio 2 y después de los suyos."""
    renglones = opus_sintetico.renglones()
    por_id = {r["RenglonDePresupuestoId"]: r for r in renglones}
    muros, muro = por_id[21], por_id[22]  # «Muros» del Edificio 1 y su concepto
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] in (21, 23):  # Muros y Cimentación, un lugar abajo
            renglon["Indice"] += 1
    importe = D("113.40")
    renglones += [
        {**muros, "RenglonDePresupuestoId": 100, "Indice": 1, "Descripcion": "Trazo"},
        {**muro, "RenglonDePresupuestoId": 200, "RenglonPadreId": 100, "Cantidad": D("1")},
        {
            **muros,
            "RenglonDePresupuestoId": 300,
            "RenglonPadreId": 10,
            "Indice": 3,
            "Descripcion": "Pretil",
        },
        {**muro, "RenglonDePresupuestoId": 400, "RenglonPadreId": 300, "Cantidad": D("1")},
    ]
    for renglon in renglones[-4:]:
        renglon["Total"] = importe
    proyecto = opus_sintetico.tablas().proyecto
    return archivo_sintetico(
        renglones=renglones,
        proyecto={**proyecto, "ImporteTotal": proyecto["ImporteTotal"] + 2 * importe},
    )


def test_copiar_sigue_casando_por_posicion(client):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    contenido = _con_trazo_en_el_1_y_pretil_en_el_2()
    presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=2).presupuesto
    for de_un_lote in ((21, 23, 100), (300,)):
        elegidos = [renglon_de_opus(presupuesto, opus_id) for opus_id in de_un_lote]
        partidas.elegir(control, presupuesto, elegidos)
    saldo_inicial.abrir(control, obra)
    uno, dos, _ = vigente.lotes(presupuesto)
    trazo, cimentacion_1, muros_1 = (f.partida for f in saldo_inicial.filas(presupuesto, uno))
    saldo_inicial.guardar(presupuesto, uno, {trazo: 100, cimentacion_1: 40, muros_1: 75})
    cimentacion_2, muros_2, pretil = (f.partida for f in saldo_inicial.filas(presupuesto, dos))
    assert [p.nombre for p in (cimentacion_2, muros_2, pretil)] == [
        "Cimentación",
        "Muros",
        "Pretil",
    ]
    client.force_login(control)

    client.post(
        reverse("avance:saldo_del_lote", args=[presupuesto.pk, dos.pk]),
        {
            **{f"paso-{p.pk}": "0" for p in (cimentacion_2, muros_2)},
            f"paso-{pretil.pk}": "otra",
            f"otro-{pretil.pk}": "25",
            "copiar": "1",
        },
    )

    filas = saldo_inicial.filas(presupuesto, dos)
    assert [(f.partida.nombre, f.paso) for f in filas] == [
        ("Cimentación", 40),
        ("Muros", 75),
        ("Pretil", 25),
    ]


def test_copiar_deja_fuera_a_la_pendiente_para_control_de_obra_y_copia_las_demas(client, s):
    _en_el_1(s)
    # Una versión mete al Firme del Edificio 2 en su Cimentación, que es partida: las dos quedan
    # pendientes y no entran en el saldo, aunque sus posiciones del Edificio 1 tengan qué copiar.
    publicar_sintetico(s.obra, con_cimentacion_y_losas(2, movidos={FIRME[2]: CIMENTACION[2]}))
    _medir(s.presupuesto, MEDIDAS)
    copiables = saldo_inicial.del_lote_anterior(s.presupuesto, s.muros[2].lote)
    assert copiables[s.cimentacion[2].pk] == 40

    respuesta = _guardar(client, s, 2, copiar="1")

    assert respuesta.status_code == 302
    assert _guardado(s.cimentacion[2]) is None and _guardado(s.firme[2]) is None
    # Control: Muros, que sí entra, se copió.
    assert _guardado(s.muros[2]) == (45, None, None, "")
    assert "no entra en el saldo inicial" in texto(
        _renglon(_pantalla(client, s, 2), s.cimentacion[2])
    )


def test_el_primer_lote_sigue_sin_copiar(client, s):
    _en_el_1(s)
    assert 'name="copiar"' not in _pantalla(client, s, 1)
    assert 'name="copiar"' in _pantalla(client, s, 2)  # control: el segundo sí


# «Todo al 100 hasta esta partida»


def _escritos(s) -> dict:
    return _con(
        firme=_cantidad(s.firme[1], "51.79"),
        muros=_cantidad(s.muros[1], "18"),
        aplanado=_cantidad(s.aplanado[1], "199.51"),
    )


def test_todo_al_100_hasta_muros_lleva_la_cantidad_al_total_y_deja_aplanado(client, s):
    _guardar(client, s, **_escritos(s), hasta=str(s.muros[1].pk))

    html = _pantalla(client, s)
    assert _guardado(s.cimentacion[1]) == (100, None, None, "")
    assert _se_lee(html, s.cimentacion[1]) == "100 %"
    assert _se_lee(html, s.firme[1]) == "51.8 de 51.8 M3 · 100 %"
    assert _se_lee(html, s.muros[1]) == "40 de 40 M2 · 100 %"
    assert _se_lee(html, s.aplanado[1]) == "199.51 de 498.8 M2 · 39 %"


def test_todo_al_100_hasta_la_primera_solo_sube_la_cimentacion(client, s):
    _guardar(client, s, **_escritos(s), hasta=str(s.cimentacion[1].pk))

    html = _pantalla(client, s)
    assert _se_lee(html, s.cimentacion[1]) == "100 %"
    assert _se_lee(html, s.firme[1]) == "51.79 de 51.8 M3 · 99 %"
    assert _se_lee(html, s.muros[1]) == "18 de 40 M2 · 45 %"


def test_todo_al_100_con_muros_en_50_de_40_queda_en_40_de_40_sin_marca(client, s):
    _guardar(client, s, **_cantidad(s.muros[1], "50"), hasta=str(s.muros[1].pk))

    renglon = _renglon(_pantalla(client, s), s.muros[1])
    assert texto(elemento(renglon, "[data-paso]")) == "40 de 40 M2 · 100 %"
    assert "más de lo presupuestado" not in texto(renglon)


def test_todo_al_100_con_aplanado_invalido_se_rechaza_entero(client, s):
    respuesta = _guardar(
        client,
        s,
        **_con(escritos=_escritos(s), aplanado=_cantidad(s.aplanado[1], "-1")),
        hasta=str(s.muros[1].pk),
    )

    assert _rechazo(respuesta) == "La cantidad hecha no puede ser negativa."
    assert _guardado(s.firme[1]) is None and _guardado(s.muros[1]) is None


# Al cerrar, cada captura lleva la instantánea guardada en el saldo


def _capturas() -> set:
    return set(
        CapturaDeAvance.objects.values_list(
            "partida", "paso", "medida_cantidad", "medida_total", "medida_unidad"
        )
    )


def test_al_cerrar_cada_captura_lleva_la_instantanea_del_saldo(s):
    medir(s.presupuesto, APLANADO[1], "120", "M2")
    _en_el_1(s)
    _guardar_en(s, 1, {s.aplanado[1]: reglas.Cantidad(D("130"))})

    cierre = saldo_inicial.cerrar(s.control, s.obra)

    assert len(cierre.capturas) == 4
    assert {(c.fecha, c.saldo_inicial) for c in cierre.capturas} == {(s.obra.fecha_de_corte, True)}
    assert _capturas() == {
        (s.muros[1].pk, 45, D("18"), D("40"), "M2"),
        (s.firme[1].pk, 99, D("51.79"), D("51.80"), "M3"),
        (s.aplanado[1].pk, 100, D("130"), D("120"), "M2"),
        (s.cimentacion[1].pk, 40, None, None, ""),
    }


def test_al_cerrar_tras_una_version_nueva_la_captura_lleva_la_medida_del_saldo(s):
    _guardar_en(s, 1, {s.muros[1]: reglas.Cantidad(D("18"))})
    publicar_sintetico(s.obra, con_cimentacion_y_losas(2))
    _medir(s.presupuesto, {**MEDIDAS, MUROS[1]: ("36", "M2")})

    saldo_inicial.cerrar(s.control, s.obra)

    assert _capturas() == {(s.muros[1].pk, 45, D("18"), D("40"), "M2")}


def test_al_cerrar_la_copiada_en_porcentaje_va_sin_instantanea(client, s):
    _guardar_en(s, 1, {s.muros[1]: reglas.Cantidad(D("18"))})
    _guardar(client, s, 2, copiar="1")

    saldo_inicial.cerrar(s.control, s.obra)

    assert (s.muros[2].pk, 45, None, None, "") in _capturas()


def test_al_cerrar_0_39_de_40_no_crea_captura_y_0_40_si(s):
    _guardar_en(s, 1, {s.muros[1]: reglas.Cantidad(D("0.39"))})
    medir(s.presupuesto, MUROS[2], "40", "M2")
    _guardar_en(s, 2, {s.muros[2]: reglas.Cantidad(D("0.40"))})

    saldo_inicial.cerrar(s.control, s.obra)

    assert _capturas() == {(s.muros[2].pk, 1, D("0.40"), D("40"), "M2")}


# Sin el permiso de los lotes, el saldo en solo lectura


@pytest.fixture
def muros_en_18_de_40(s):
    """Muros del Edificio 2 en 40 M2, guardado en 18 de 40 M2, y su Cimentación en 40 %; el
    Edificio 1, guardado: en el 2 se ofrecen los dos atajos."""
    _en_el_1(s)
    medir(s.presupuesto, MUROS[2], "40", "M2")
    _guardar_en(s, 2, {s.muros[2]: reglas.Cantidad(D("18")), s.cimentacion[2]: 40})
    return s


def test_el_residente_ve_el_saldo_con_sus_cantidades_sin_campos_ni_atajos(
    client, muros_en_18_de_40
):
    s = muros_en_18_de_40
    client.force_login(s.residente)

    html = _pantalla(client, s, 2)

    assert _se_lee(html, s.muros[2]) == "18 de 40 M2 · 45 %"
    assert _se_lee(html, s.cimentacion[2]) == "40 %"
    for campo in ('name="cantidad-', 'name="paso-', 'name="otro-'):
        assert campo not in html
    assert "Todo al 100 hasta esta partida" not in html
    assert 'name="copiar"' not in html and 'name="guardar"' not in html


def test_el_residente_que_manda_a_mano_recibe_403_y_no_cambia_nada(client, muros_en_18_de_40):
    s = muros_en_18_de_40
    client.force_login(s.residente)

    respuesta = client.post(_url(s, 2), {f"cantidad-{s.muros[2].pk}": "20", "guardar": "1"})

    assert respuesta.status_code == 403
    assert _guardado(s.muros[2]) == (45, D("18"), D("40"), "M2")


def test_control_de_obra_ve_el_campo_y_los_dos_atajos_y_guarda_20(client, muros_en_18_de_40):
    s = muros_en_18_de_40

    html = _pantalla(client, s, 2)
    _guardar(client, s, 2, **_cantidad(s.muros[2], "20"))

    assert _medida(html, s.muros[2]) == "de 40 M2"
    assert "Todo al 100 hasta esta partida" in texto(_renglon(html, s.muros[2]))
    assert 'name="copiar"' in html
    assert _se_lee(_pantalla(client, s, 2), s.muros[2]) == "20 de 40 M2 · 50 %"


def test_con_el_permiso_de_los_lotes_y_sin_capturar_avance_captura_en_cantidad(client, s):
    topografo = con_rol(
        crear_administrador("otro-admin"),
        crear_usuario("topografo"),
        s.obra,
        Accion.EDITAR_LOTES,
    )
    client.force_login(topografo)

    _guardar(client, s, **_cantidad(s.muros[1], "20"))

    assert _guardado(s.muros[1]) == (50, D("20"), D("40"), "M2")


def test_con_el_saldo_cerrado_se_lee_sin_campos_y_un_envio_se_rechaza(client, s):
    _guardar_en(s, 1, {s.muros[1]: reglas.Cantidad(D("18"))})
    saldo_inicial.cerrar(s.control, s.obra)

    html = _pantalla(client, s)
    respuesta = client.post(_url(s), {f"cantidad-{s.muros[1].pk}": "20", "guardar": "1"})

    assert _se_lee(html, s.muros[1]) == "18 de 40 M2 · 45 %"
    assert 'name="cantidad-' not in html
    assert "ya se cerró" in _rechazo(respuesta)
    assert "lo que falte se corrige con capturas" in _rechazo(respuesta)
    assert _guardado(s.muros[1]) == (45, D("18"), D("40"), "M2")
