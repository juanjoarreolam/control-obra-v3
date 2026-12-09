"""La explosión de insumos de la obra: la suma por insumo de las versiones vigentes de sus
presupuestos, con su selector de presupuestos (spec #515, historias 8, 9, 11 y 16).

La obra de `obra_de_dos_presupuestos` (tres edificios), calculada a mano. La vivienda
(`prototipo_de_partidas_de_opus`) trae 192 m2 de muro y 373 de firme; la urbanización
(`con_grava_en_el_firme`, sin lotes), 120 m2 de muro y 360.012 de firme, con grava en lugar del
cemento directo del firme. Por m2 de muro, 0.1 jornales de cada categoría y 0.1 bultos de cemento;
por m2 de firme, la décima parte de un muro más 0.5 bultos de cemento (vivienda) o 0.5 m3 de grava
(urbanización):

| Insumo | Vivienda | Urbanización | La obra |
|---|---|---|---|
| MO-ALB Albañil (jor) | 22.93 | 15.60012 | 38.53012 |
| MAT-CEM Cemento (bulto) | 209.43 | 15.60012 | 225.03012 |
| MAT-GRA Grava (m3) | | 180.006 | 180.006 |

El albañil, a salario real ($500): $11,465.00 + $7,800.06 = $19,265.06; a salario base ($369.14):
$8,464.38 + $5,758.63 = $14,223.01."""

import re
from decimal import Decimal
from html import unescape

import pytest
from django.db import connection
from django.http import QueryDict
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.explosion import DeLaObra, Opciones, QuienConsulta, explotar
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    EN_EL_ORDEN_COMUN,
    de_los_cuatro_presupuestos,
    edificio,
    obra_de_dos_presupuestos,
    publicar_sin_el_peon,
    publicar_sin_el_peon_ni_el_fierrero,
    publicar_sin_salarios,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.consultas import anotar_consultas, contar
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

# Las dos categorías sin salario de `publicar_sin_el_peon_ni_el_fierrero`, como se nombran.
FIERRERO_Y_PEON = "«Fierrero» (MO-FIE) y «Peón» (MO-PEON)"


@pytest.fixture
def obra():
    return crear_obra()


def _quien(client, rol, obra):
    usuario = crear_usuario(f"{rol}-explosion")
    asignar(usuario, rol, obra)
    client.force_login(usuario)
    return client


def _url(obra) -> str:
    return reverse("presupuesto:explosion_de_la_obra", args=[obra.pk])


def _modulos(client, obra) -> str:
    return elemento(client.get(reverse("obras:obra", args=[obra.pk])).text, "[data-modulos]")


def test_la_pagina_de_la_obra_liga_a_su_explosion_a_quien_ve_presupuestos(client, obra):
    obra_de_dos_presupuestos(obra)

    modulos = _modulos(_quien(client, "compras", obra), obra)

    assert f'href="{_url(obra)}"' in modulos
    assert "Explosión de insumos" in modulos
    assert client.get(_url(obra)).status_code == 200


def test_quien_no_ve_presupuestos_no_tiene_la_liga_y_la_url_le_responde_403(client, obra):
    obra_de_dos_presupuestos(obra)

    modulos = _modulos(_quien(client, "recursos-humanos", obra), obra)

    assert f'href="{_url(obra)}"' not in modulos
    # El control: la misma página sí le liga lo suyo.
    assert f'href="{reverse("nomina:semanal", args=[obra.pk])}"' in modulos
    assert client.get(_url(obra)).status_code == 403


def _explosion(client, obra, consulta="") -> str:
    respuesta = client.get(_url(obra) + consulta)
    assert respuesta.status_code == 200
    return respuesta.text


def _fila(html, clave) -> str:
    (fila,) = [f for f in elementos(html, "[data-insumo]") if f">{clave}<" in f]
    return fila


def _celda(fila, columna) -> str:
    return texto(elemento(fila, f"[data-{columna}]"))


def _claves(html) -> list[str]:
    return [texto(elemento(fila, "[data-clave]")) for fila in elementos(html, "[data-insumo]")]


def _casillas(html) -> list[tuple[str, str, bool]]:
    """(pk, nombre, marcada) de cada casilla del selector de presupuestos, en orden."""
    return [
        (
            re.search(r'data-casilla-de-presupuesto="([^"]*)"', casilla)[1],
            texto(casilla),
            " checked" in casilla,
        )
        for casilla in elementos(
            elemento(html, "[data-presupuestos]"), "[data-casilla-de-presupuesto]"
        )
    ]


def test_sin_dividir_cada_insumo_sale_una_vez_con_la_suma_de_los_presupuestos(client, obra):
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)

    html = _explosion(_quien(client, "compras", obra), obra)

    assert _casillas(html) == [
        (str(vivienda.pk), "Arboleda sintético", True),
        (str(urbanizacion.pk), "Urbanización sintética", True),
    ]
    total = elemento(html, "[data-total]")
    assert _claves(total).count("MO-ALB") == 1
    assert _celda(_fila(total, "MO-ALB"), "cantidad") == "38.5301"
    assert _celda(_fila(total, "MAT-CEM"), "cantidad") == "225.0301"
    assert _celda(_fila(total, "MAT-GRA"), "cantidad") == "180.0060"
    assert _celda(_fila(total, "MO-ALB"), "importe-a-salario-real") == "19,265.06"
    assert _celda(_fila(total, "MO-ALB"), "importe-a-salario-base") == "14,223.01"


def test_al_desmarcar_un_presupuesto_cada_insumo_sale_solo_con_lo_del_otro(client, obra):
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)

    solo_vivienda = _explosion(client, obra, f"?presupuestos={vivienda.pk}")
    solo_urbanizacion = _explosion(client, obra, f"?presupuestos={urbanizacion.pk}")

    assert _casillas(solo_vivienda) == [
        (str(vivienda.pk), "Arboleda sintético", True),
        (str(urbanizacion.pk), "Urbanización sintética", False),
    ]
    de_la_vivienda = elemento(solo_vivienda, "[data-total]")
    assert _celda(_fila(de_la_vivienda, "MO-ALB"), "cantidad") == "22.9300"
    assert _celda(_fila(de_la_vivienda, "MAT-CEM"), "cantidad") == "209.4300"
    # La grava es solo de la urbanización.
    assert "MAT-GRA" not in _claves(de_la_vivienda)
    de_la_urbanizacion = elemento(solo_urbanizacion, "[data-total]")
    assert _celda(_fila(de_la_urbanizacion, "MO-ALB"), "cantidad") == "15.6001"
    assert _celda(_fila(de_la_urbanizacion, "MAT-GRA"), "cantidad") == "180.0060"


def test_un_presupuesto_ajeno_o_sin_marcar_vale_lo_que_vale_al_entrar(client, obra):
    _, urbanizacion = obra_de_dos_presupuestos(obra)
    ajeno = publicar_sintetico(crear_obra("Otra obra")).presupuesto
    _quien(client, "compras", obra)

    con_el_ajeno = _explosion(client, obra, f"?presupuestos={ajeno.pk}&presupuestos=uno")
    con_el_ajeno_y_uno = _explosion(
        client, obra, f"?presupuestos={ajeno.pk}&presupuestos={urbanizacion.pk}"
    )

    # Nada válido marcado: todos, como al entrar.
    assert [marcada for _, _, marcada in _casillas(con_el_ajeno)] == [True, True]
    assert _celda(_fila(elemento(con_el_ajeno, "[data-total]"), "MO-ALB"), "cantidad") == (
        "38.5301"
    )
    assert str(ajeno.pk) not in [pk for pk, _, _ in _casillas(con_el_ajeno)]
    # El válido de la misma consulta sí vale.
    assert [marcada for _, _, marcada in _casillas(con_el_ajeno_y_uno)] == [False, True]


def test_una_obra_sin_presupuestos_vigentes_responde_con_su_vacio(client, obra):
    con_presupuestos = crear_obra("Con presupuestos")
    obra_de_dos_presupuestos(con_presupuestos)
    usuario = crear_usuario("compras-de-las-dos")
    asignar(usuario, "compras", obra)
    asignar(usuario, "compras", con_presupuestos)
    client.force_login(usuario)

    html = _explosion(client, obra)
    otra = _explosion(client, con_presupuestos)

    assert "no tiene presupuestos publicados" in texto(elemento(html, "[data-sin-presupuestos]"))
    assert elementos(html, "[data-total]") == []
    assert elementos(html, "[data-presupuestos]") == []
    # El control: en la obra con presupuestos, la misma persona sí tiene su explosión.
    assert "MO-ALB" in _claves(elemento(otra, "[data-total]"))
    assert elementos(otra, "[data-sin-presupuestos]") == []


def _secciones(html, presupuesto, division) -> list[tuple[str, str]]:
    """(etiqueta, jornales de albañil) de cada sección del presupuesto en la explosión dividida."""
    suyo = elemento(html, f"[data-presupuesto={presupuesto.pk}]")
    return [
        (unescape(re.match(r'<tbody[^>]* data-seccion="([^"]*)"', s)[1]), _cantidad(s, "MO-ALB"))
        for s in elementos(elemento(suyo, f"[data-division={division}]"), "[data-seccion]")
    ]


def _cantidad(html, clave) -> str:
    return _celda(_fila(html, clave), "cantidad")


def test_dividida_hay_una_seccion_por_presupuesto_marcado_con_sus_divisiones_dentro(client, obra):
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)

    html = _explosion(client, obra, "?division=partida-de-opus")
    solo_urbanizacion = _explosion(
        client, obra, f"?division=partida-de-opus&presupuestos={urbanizacion.pk}"
    )

    # La vivienda junta sus lotes; la urbanización, sin lotes, cuelga todo de «Vivienda
    # vertical». No se casa ni se suma entre presupuestos.
    assert _secciones(html, vivienda, "partida-de-opus") == [
        ("Cimentación", "3.6000"),
        ("Muros", "18.1000"),
        ("Azotea", "0.7000"),
        ("Sin partida de Opus", "0.5000"),
        ("Fuera de los lotes", "0.0300"),
    ]
    assert _secciones(html, urbanizacion, "partida-de-opus") == [("Vivienda vertical", "15.6001")]
    assert _cantidad(elemento(html, "[data-total]"), "MO-ALB") == "38.5301"
    # Desmarcada, la vivienda no tiene sección; la urbanización sí.
    assert elementos(solo_urbanizacion, f"[data-presupuesto={vivienda.pk}]") == []
    assert _secciones(solo_urbanizacion, urbanizacion, "partida-de-opus") == [
        ("Vivienda vertical", "15.6001")
    ]


def test_dividida_cada_presupuesto_trae_su_subtotal(client, obra):
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)

    html = _explosion(_quien(client, "compras", obra), obra, "?division=concepto&tipos=2")

    def subtotal(presupuesto, salario):
        suyo = elemento(html, f"[data-presupuesto={presupuesto.pk}]")
        return texto(elemento(suyo, f"[data-subtotal-del-presupuesto-a-salario-{salario}]"))

    # 22.93 jornales de cada categoría por $800 y 15.60012 por $800.
    assert subtotal(vivienda, "real") == "$18,344.00"
    assert subtotal(urbanizacion, "real") == "$12,480.10"
    assert muestra_monto(elemento(html, "[data-total-a-salario-real]"), "30824.10")
    # A salario base, por $587.59 (369.14 + 218.45): 13,473.4387 y 9,166.4745.
    assert subtotal(vivienda, "base") == "$13,473.44"
    assert subtotal(urbanizacion, "base") == "$9,166.47"


def _con_partidas(obra, presupuestos):
    """Hace partida de control «Muros» del Edificio 1 de la vivienda (que se replica en sus otros
    lotes) y «Muros» del Edificio 1 de la urbanización (renglón 21)."""
    vivienda, urbanizacion = presupuestos
    control = crear_usuario(f"control-{obra.pk}")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, vivienda, [renglon_de_opus(vivienda, edificio(1) + 200)])
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 21)])


def _explotar(obra, consulta, *, bolsa=True):
    consulta = QueryDict(consulta)
    return explotar(
        DeLaObra.de_la_consulta(obra, consulta),
        Opciones.de_la_consulta(consulta),
        QuienConsulta(costos=True, bolsa=bolsa),
    )


def _secciones_de(explosion) -> list[tuple[list, object]]:
    """(filas, subtotal) de cada sección de la explosión de un presupuesto, con cualquier
    división; sin partidas que la dividan, sus filas y su total."""
    if explosion.secciones:
        return [(s.filas, s.subtotal) for s in explosion.secciones]
    if explosion.todo_sin_partida:
        return [(explosion.filas, explosion.total)]
    grupos = [
        *explosion.partidas,
        *(g for lote in explosion.lotes for g in lote.filas),
        *([explosion.sin_partida] if explosion.sin_partida else []),
    ]
    return [(g.filas, g.subtotal) for g in grupos]


@pytest.mark.parametrize("division", ["partida-de-opus", "concepto", "partida-de-control"])
def test_la_suma_de_las_secciones_de_los_presupuestos_da_el_total_sin_dividir(obra, division):
    _con_partidas(obra, obra_de_dos_presupuestos(obra))

    for tipos in ("", "tipos=1", "tipos=2", "tipos=2&tipos=3", "tipos=1&tipos=3&tipos=5"):
        for bolsa in (True, False):
            explosion = _explotar(obra, f"division={division}&{tipos}", bolsa=bolsa)

            assert len(explosion.por_presupuesto) == 2
            secciones = [s for p in explosion.por_presupuesto for s in _secciones_de(p.explosion)]
            assert len(secciones) >= 4
            filas = [f for suyas, _ in secciones for f in suyas]
            assert {f.clave for f in filas} == {f.clave for f in explosion.filas}
            for fila in explosion.filas:
                suyas = [f for f in filas if f.clave == fila.clave]
                if fila.cantidad is None:  # en porcentaje
                    assert {f.cantidad for f in suyas} == {None}
                else:
                    assert sum(f.cantidad for f in suyas) == fila.cantidad
            for salario in ("a_salario_base", "a_salario_real"):
                assert sum(getattr(subtotal, salario) for _, subtotal in secciones) == getattr(
                    explosion.total, salario
                )


def _consultas(obra, consulta) -> int:
    with CaptureQueriesContext(connection) as consultas:
        _explotar(obra, consulta)
    return len(consultas)


@pytest.mark.parametrize("division", ["sin", "partida-de-opus", "concepto", "partida-de-control"])
def test_las_consultas_no_crecen_con_los_lotes_ni_con_las_partidas(division):
    chica, grande = crear_obra("Chica"), crear_obra("Grande")
    _con_partidas(chica, obra_de_dos_presupuestos(chica, edificios=2))
    _con_partidas(grande, obra_de_dos_presupuestos(grande, edificios=4))
    consulta = f"division={division}"

    explosion = _explotar(grande, consulta)
    if division == "partida-de-control":
        (vivienda, _) = explosion.por_presupuesto
        assert sum(len(lote.filas) for lote in vivienda.explosion.lotes) == 4
    assert _consultas(grande, consulta) == _consultas(chica, consulta)


def test_dividida_por_partida_de_control_lee_las_partidas_de_cada_presupuesto_una_vez(obra):
    _con_partidas(obra, obra_de_dos_presupuestos(obra))

    with anotar_consultas() as consultas:
        explosion = _explotar(obra, "division=partida-de-control")

    # Las que ocupan lo que cuelga de la raíz de cada uno (`vigente.partidas_alrededor`), con
    # las que se explota cada partida (spec #725; antes, 6: también por su pk y en su tramo).
    assert contar(consultas).lecturas == 2
    # Control: los dos se dividieron por sus partidas, la vivienda por lote.
    vivienda, urbanizacion = explosion.por_presupuesto
    assert sum(len(lote.filas) for lote in vivienda.explosion.lotes) == 3
    assert [g.etiqueta for g in urbanizacion.explosion.partidas] == ["Muros"]


def _casillas_de_tipo(html) -> list[tuple[str, bool]]:
    return [
        (re.search(r'data-tipo="([^"]*)"', casilla)[1], " checked" in casilla)
        for casilla in elementos(elemento(html, "[data-opciones]"), "[data-tipo]")
    ]


def test_el_filtro_de_tipos_vale_en_el_total_y_en_cada_presupuesto(client, obra):
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)

    html = _explosion(_quien(client, "compras", obra), obra, "?tipos=1&division=partida-de-opus")

    assert _casillas_de_tipo(html) == [("1", True), ("2", False), ("3", False), ("5", False)]
    total = elemento(html, "[data-total]")
    assert _claves(total) == ["MAT-ARE", "MAT-CEM", "MAT-GRA"]
    # 225.03012 bultos de cemento y 180.006 m3 de grava por $200, y 7.706024 m3 de arena (0.02
    # por m2 de muro y 0.002 por m2 de firme, de 312 y 733.012 m2) por $300.
    assert muestra_monto(elemento(total, "[data-total-a-salario-real]"), "83319.03")
    for presupuesto in (vivienda, urbanizacion):
        suyo = elemento(html, f"[data-presupuesto={presupuesto.pk}]")
        assert "MAT-CEM" in _claves(suyo)
        assert "MO-ALB" not in _claves(suyo)


@pytest.mark.parametrize("campo", ["tipos", "presupuestos"])
def test_un_tipo_o_un_presupuesto_que_no_es_un_entero_se_ignora(client, obra, campo):
    """4,301 cifras (más de las que `int` lee) daban error 500; como «²» o «abc», se ignoran."""
    vivienda, _ = obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)
    bueno = "1" if campo == "tipos" else str(vivienda.pk)
    consulta = f"?division=partida-de-opus&{campo}={bueno}"

    con_malos = _explosion(client, obra, consulta + f"&{campo}={'1' * 4301}&{campo}=%C2%B2")

    assert _claves(elemento(con_malos, "[data-total]")) == _claves(
        elemento(_explosion(client, obra, consulta), "[data-total]")
    )
    # Control: el filtro bueno sí filtra (sin él, la obra trae más insumos).
    assert _claves(elemento(con_malos, "[data-total]")) != _claves(
        elemento(_explosion(client, obra, "?division=partida-de-opus"), "[data-total]")
    )


def test_dividida_un_presupuesto_que_el_filtro_deja_vacio_no_sale(client, obra):
    """La urbanización trae, en lugar de la grava, una bomba de concreto de tipo 4 (Equipo): el
    único insumo de ese tipo en la obra."""
    bomba = {
        **opus_sintetico.recurso(103, "EQ-BOMBA", "Bomba de concreto", "hora", 5, "200"),
        "TipoRecurso": 4,
        "Naturaleza": "Equipo",
    }
    vivienda, urbanizacion = obra_de_dos_presupuestos(
        obra, recursos=[*opus_sintetico.recursos(), bomba]
    )
    _quien(client, "compras", obra)

    solo_equipo = _explosion(client, obra, "?tipos=4&division=partida-de-opus")
    con_material = _explosion(client, obra, "?tipos=4&tipos=1&division=partida-de-opus")

    assert _claves(elemento(solo_equipo, "[data-total]")) == ["EQ-BOMBA"]
    assert elementos(solo_equipo, f"[data-presupuesto={vivienda.pk}]") == []
    assert "EQ-BOMBA" in _claves(elemento(solo_equipo, f"[data-presupuesto={urbanizacion.pk}]"))
    # El control: con el material marcado, la vivienda sí sale.
    assert "MAT-CEM" in _claves(elemento(con_material, f"[data-presupuesto={vivienda.pk}]"))
    assert elementos(con_material, f"[data-presupuesto={urbanizacion.pk}]") != []


def test_con_salario_base_el_total_de_la_obra_usa_esa_cifra(client, obra):
    obra_de_dos_presupuestos(obra)

    total = elemento(
        _explosion(_quien(client, "compras", obra), obra, "?salario=base&tipos=2"), "[data-total]"
    )

    # 38.53012 jornales de cada categoría por $587.59 (369.14 + 218.45).
    assert muestra_monto(elemento(total, "[data-total-a-salario-base]"), "22639.91")
    assert elementos(total, "[data-total-a-salario-real]") == []
    # Los dos presupuestos traen el mismo salario: la fila lo dice.
    albanil = _fila(total, "MO-ALB")
    assert [_celda(albanil, c) for c in ("salario-base", "fsr")] == ["369.14", "1.3545"]


def _fila_en(html, clave) -> str:
    """La primera fila del insumo `clave` (una explosión dividida lo repite)."""
    return next(f for f in elementos(html, "[data-insumo]") if f">{clave}<" in f)


def test_si_dos_presupuestos_traen_otro_salario_la_fila_de_la_obra_no_dice_uno(client, obra):
    otro_salario = [
        {
            "RecursoId": 201,
            "SalarioBase": Decimal("380.00"),
            "FactorDeSalarioReal": Decimal("1.3158"),
        },
        *[m for m in opus_sintetico.mano_de_obra() if m["RecursoId"] != 201],
    ]
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra, mano_de_obra=otro_salario)
    _quien(client, "compras", obra)

    total = elemento(_explosion(client, obra), "[data-total]")
    dividida = _explosion(client, obra, "?division=concepto")

    albanil = _fila(total, "MO-ALB")
    assert [_celda(albanil, c) for c in ("salario-base", "fsr")] == [
        "distinto por presupuesto",
        "distinto por presupuesto",
    ]
    assert "369.14" not in albanil
    assert "380.00" not in albanil
    # Los importes sí se suman: 22.93 × 369.14 + 15.60012 × 380 = 8,464.3802 + 5,928.0456.
    assert _celda(albanil, "importe-a-salario-base") == "14,392.43"
    # El control: el peón trae el mismo salario en los dos y la fila lo dice; dividida, cada
    # presupuesto dice el suyo.
    assert _celda(_fila(total, "MO-PEON"), "salario-base") == "218.45"
    de_la_urbanizacion = elemento(dividida, f"[data-presupuesto={urbanizacion.pk}]")
    assert _celda(_fila_en(de_la_urbanizacion, "MO-ALB"), "salario-base") == "380.00"
    de_la_vivienda = elemento(dividida, f"[data-presupuesto={vivienda.pk}]")
    assert _celda(_fila_en(de_la_vivienda, "MO-ALB"), "salario-base") == "369.14"


@pytest.mark.parametrize(
    ("salario_base", "fsr"),
    [("369.14", "1.3158"), ("380.00", "1.3545")],
    ids=["otro-fsr", "otro-salario-base"],
)
def test_basta_otro_fsr_u_otro_salario_base_para_que_la_fila_no_diga_uno(
    client, obra, salario_base, fsr
):
    """El albañil de la vivienda es de $369.14 con FSR 1.3545; el de la urbanización cambia solo
    el FSR o solo el salario base."""
    otro = {
        "RecursoId": 201,
        "SalarioBase": Decimal(salario_base),
        "FactorDeSalarioReal": Decimal(fsr),
    }
    mano_de_obra = [otro, *[m for m in opus_sintetico.mano_de_obra() if m["RecursoId"] != 201]]
    obra_de_dos_presupuestos(obra, mano_de_obra=mano_de_obra)
    _quien(client, "compras", obra)

    total = elemento(_explosion(client, obra), "[data-total]")

    assert [_celda(_fila(total, "MO-ALB"), c) for c in ("salario-base", "fsr")] == [
        "distinto por presupuesto",
        "distinto por presupuesto",
    ]
    # El control: el peón, igual en los dos, dice el suyo.
    assert [_celda(_fila(total, "MO-PEON"), c) for c in ("salario-base", "fsr")] == [
        "218.45",
        "1.37332",
    ]


def test_si_un_presupuesto_no_trae_salarios_el_total_a_salario_base_no_esta_disponible(
    client, obra
):
    vivienda, _ = obra_de_dos_presupuestos(obra, mano_de_obra=[])
    _quien(client, "compras", obra)

    html = _explosion(client, obra)
    sin_la_urbanizacion = _explosion(client, obra, f"?presupuestos={vivienda.pk}")

    total = elemento(html, "[data-total]")
    albanil = _fila(total, "MO-ALB")
    assert _celda(albanil, "importe-a-salario-base") == "no disponible"
    assert _celda(albanil, "importe-a-salario-real") == "19,265.06"
    assert texto(elemento(total, "[data-total-a-salario-base]")) == "no disponible"
    aviso = texto(elemento(html, "[data-sin-salarios]"))
    assert "«Urbanización sintética»" in aviso
    assert "Arboleda" not in aviso
    assert "publicar otra versión" in aviso
    # El control: sin la urbanización, el total a salario base sí está y no hay aviso. La
    # vivienda: 192 m2 de muro por $113.40 y 373 de firme por $111.34 (63,302.62), con su mano
    # de obra (22.93 jornales de cada categoría) a $587.59 en lugar de $800.
    assert muestra_monto(elemento(sin_la_urbanizacion, "[data-total-a-salario-base]"), "58432.06")
    assert elementos(sin_la_urbanizacion, "[data-sin-salarios]") == []


def _clausulas(aviso) -> dict[str, str]:
    """Lo que el aviso dice de cada presupuesto, por su nombre entre comillas: las cláusulas van
    separadas por «;»."""
    return {
        re.search(r"«([^»]*)» \(versión", clausula)[1]: clausula
        for clausula in aviso.split(":", 1)[1].split(";")
    }


@pytest.mark.parametrize("division", ["", "?division=concepto"])
def test_cada_presupuesto_al_que_le_falta_el_salario_va_con_su_causa(client, obra, division):
    """Spec #566: el completo, uno publicado antes de que el importador leyera salarios y otro
    al que le falta en Opus el del peón. Sin dividir y dividida, el mismo aviso."""
    completo = publicar_sintetico(obra).presupuesto
    ninguno = publicar_sin_salarios(obra, "Urbanización Norte").presupuesto
    sin_peon = publicar_sin_el_peon(obra, "Cumbres").presupuesto
    _quien(client, "compras", obra)

    aviso = texto(elemento(_explosion(client, obra, division), "[data-sin-salarios]"))

    clausulas = _clausulas(aviso)
    assert set(clausulas) == {ninguno.nombre, sin_peon.nombre}
    assert completo.nombre not in aviso
    assert "antes de que el importador leyera salarios" in clausulas[ninguno.nombre]
    assert "importador de hoy" in clausulas[ninguno.nombre]
    assert "Peón" not in clausulas[ninguno.nombre]
    assert "Opus" not in clausulas[ninguno.nombre]
    assert "le falta en Opus el salario base de «Peón» (MO-PEON)" in clausulas[sin_peon.nombre]
    assert "Albañil" not in clausulas[sin_peon.nombre]
    assert "importador" not in clausulas[sin_peon.nombre]
    # El control: sin los dos, el completo no avisa.
    solo_el_completo = _explosion(client, obra, f"?presupuestos={completo.pk}")
    assert elementos(solo_el_completo, "[data-sin-salarios]") == []
    assert texto(elemento(solo_el_completo, "[data-total-a-salario-base]")).startswith("$")


def test_a_quien_no_ve_la_bolsa_lo_que_va_en_porcentaje_le_sigue_sin_importe(client, obra):
    obra_de_dos_presupuestos(obra)
    _quien(client, "compras", obra)
    con_bolsa = elemento(_explosion(client, obra, "?tipos=3"), "[data-total]")

    total = elemento(
        _explosion(_quien(client, "residente", obra), obra, "?tipos=3&tipos=2"), "[data-total]"
    )

    herramienta = _fila(total, "HE-MEN")
    assert _celda(herramienta, "importe-a-salario-real") == "bolsa de la obra"
    assert "sin lo que va en porcentaje" in texto(total)
    # Solo la mano de obra: 38.53012 jornales de cada categoría por $800.
    assert muestra_monto(elemento(total, "[data-total-a-salario-real]"), "30824.10")
    # La herramienta: $2.40 por m2 de muro y $0.24 por m2 de firme, de 312 y 733.012 m2.
    assert not muestra_monto(total, "924.72")
    assert muestra_monto(_fila(con_bolsa, "HE-MEN"), "924.72")


def test_quien_no_ve_costos_tiene_la_explosion_de_la_obra_sin_importes(client, obra):
    vivienda, _ = obra_de_dos_presupuestos(obra)

    html = _explosion(_quien(client, "almacenista", obra), obra, "?division=partida-de-opus")

    assert _cantidad(elemento(html, "[data-total]"), "MO-ALB") == "38.5301"
    assert elementos(html, f"[data-presupuesto={vivienda.pk}]")
    for marca in ("importe-a-salario-real", "salario-base", "total-a-salario-real"):
        assert elementos(html, f"[data-{marca}]") == []
    assert elementos(html, "[data-subtotal-del-presupuesto]") == []
    for monto in ("19265.06", "14223.01", "369.14"):
        assert not muestra_monto(html, monto)


def test_el_aviso_de_la_obra_nombra_en_plural_a_las_categorias_de_cada_presupuesto(client, obra):
    """Spec #566: a «Cumbres» le faltan en Opus dos salarios; a «Urbanización Norte», uno."""
    los_dos = publicar_sin_el_peon_ni_el_fierrero(obra, "Cumbres").presupuesto
    sin_peon = publicar_sin_el_peon(obra, "Urbanización Norte").presupuesto
    _quien(client, "compras", obra)

    clausulas = _clausulas(texto(elemento(_explosion(client, obra), "[data-sin-salarios]")))

    assert (
        f"le falta en Opus el salario base de {FIERRERO_Y_PEON} (hay que capturarlos en "
        "Opus," in clausulas[los_dos.nombre]
    )
    assert "Albañil" not in clausulas[los_dos.nombre]
    assert (
        "le falta en Opus el salario base de «Peón» (MO-PEON) (hay que capturarlo en Opus,"
        in clausulas[sin_peon.nombre]
    )
    assert "Fierrero" not in clausulas[sin_peon.nombre]


def test_a_quien_no_ve_costos_la_explosion_de_la_obra_no_le_avisa_de_los_salarios(client, obra):
    publicar_sin_salarios(obra)
    publicar_sin_el_peon(obra)

    sin_costos = _explosion(_quien(client, "almacenista", obra), obra, "?salario=base")
    con_costos = _explosion(_quien(client, "compras", obra), obra, "?salario=base")

    assert elementos(sin_costos, "[data-sin-salarios]") == []
    # El control: la explosión sí salió, con la mano de obra de los dos presupuestos, y a compras
    # sí le avisa.
    assert "MO-PEON" in _claves(elemento(sin_costos, "[data-total]"))
    assert len(elementos(con_costos, "[data-sin-salarios]")) == 1


def test_lo_que_falta_en_la_obra_va_por_presupuesto_y_dividida_cada_uno_dice_lo_suyo(obra):
    """La obra no tiene una versión ni una causa: su `sin_salarios` va sin categorías y lo que
    falta lo dice `sin_salarios_en`; dividida, la explosión de cada presupuesto, con los salarios
    de su versión y no con los juntos de la obra."""
    ninguno = publicar_sin_salarios(obra, "Urbanización Norte").presupuesto
    sin_peon = publicar_sin_el_peon(obra, "Cumbres").presupuesto

    explosion = _explotar(obra, "division=concepto")

    def lo_que_falta(falta):
        return [c.clave for c in falta.categorias], falta.anterior_al_importador

    esperado = {ninguno: (["MO-ALB", "MO-PEON"], True), sin_peon: (["MO-PEON"], False)}
    assert explosion.sin_salarios.categorias == []
    assert {p: lo_que_falta(f) for p, f in explosion.sin_salarios_en.items()} == esperado
    de_cada = {
        d.presupuesto: lo_que_falta(d.explosion.sin_salarios) for d in explosion.por_presupuesto
    }
    assert de_cada == esperado


# El orden común de los presupuestos de una obra (spec #572): la vivienda antes que la
# urbanización y, dentro de cada tipo, por nombre en orden natural (`EN_EL_ORDEN_COMUN`).
# `de_los_cuatro_presupuestos` los da de alta en otro orden y con otro alfabético.


def _de_cada_uno(obra, presupuestos) -> Decimal:
    """El total a salario real de la obra sumando la explosión de cada presupuesto marcado solo:
    lo que da con cualquier orden."""
    return sum(
        explotar(
            DeLaObra.de_la_consulta(obra, QueryDict(f"presupuestos={p.pk}")),
            Opciones.de_la_consulta(QueryDict("")),
            QuienConsulta(True, True),
        ).total.a_salario_real
        for p in presupuestos
    )


def test_las_casillas_de_presupuesto_siguen_el_orden_comun(client, obra):
    publicados = de_los_cuatro_presupuestos(obra)

    html = _explosion(_quien(client, "compras", obra), obra)

    assert _casillas(html) == [(str(publicados[n].pk), n, True) for n in EN_EL_ORDEN_COMUN]
    # Control: el total de la obra no depende del orden.
    total = _de_cada_uno(obra, publicados.values())
    assert muestra_monto(elemento(html, "[data-total-a-salario-real]"), f"{total:.2f}")


def _secciones_por_presupuesto(html) -> list[str]:
    return [
        re.search(r'data-presupuesto="(\d+)"', suyo)[1]
        for suyo in elementos(html, "[data-presupuesto]")
    ]


def test_dividida_las_secciones_por_presupuesto_siguen_el_orden_comun(client, obra):
    publicados = de_los_cuatro_presupuestos(obra)
    _quien(client, "compras", obra)
    sin_banquetas = "&".join(
        f"presupuestos={publicados[n].pk}" for n in ("Prototipo 10", "Accesos", "Prototipo 2")
    )

    todos = _explosion(client, obra, "?division=concepto")
    tres = _explosion(client, obra, f"?division=concepto&{sin_banquetas}")

    assert _secciones_por_presupuesto(todos) == [str(publicados[n].pk) for n in EN_EL_ORDEN_COMUN]
    assert _secciones_por_presupuesto(tres) == [
        str(publicados[n].pk) for n in EN_EL_ORDEN_COMUN[:3]
    ]
    # Control: «Banquetas» desmarcado no sale, y sí se ofrece en su casilla.
    assert f'data-presupuesto="{publicados["Banquetas"].pk}"' not in tres
    assert "Banquetas" in texto(elemento(tres, "[data-presupuestos]"))
