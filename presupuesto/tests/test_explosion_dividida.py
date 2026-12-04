"""La explosión dividida por partida de Opus o por concepto, con los lotes casados por su ruta
dentro del lote (spec #515, historias 12 a 15, 17, 18 y 21).

El prototipo de `con_partidas_de_opus` (tres edificios, lotes en el nivel 2), en m2 y en jornales
de albañil (0.1 por m2 de muro, 0.01 por m2 de firme; los mismos de peón):

| Sección | Edificio 1 | Edificio 2 | Edificio 3 | Jornales |
|---|---|---|---|---|
| Cimentación (firme) | 110 | 120 | 130 | 3.6 |
| Muros (muro) | 50 | 60 | 70 | 18 |
| Muros (firme) | | | 10 | 0.1 |
| Azotea (muro) | | | 7 | 0.7 |
| Muro directo en el lote | 5 | | | 0.5 |
| Firme fuera de los lotes | | | | 0.03 (3 m2) |

Por m2 de muro, la mano de obra es $80 a salario real (0.1 × 500 + 0.1 × 300) y $58.759 a
salario base (0.1 × 369.14 + 0.1 × 218.45); por m2 de firme, la décima parte."""

import re
from decimal import Decimal
from html import unescape

import pytest
from django.db import connection
from django.http import QueryDict
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas
from presupuesto.explosion import DeUnRenglon, Opciones, QuienConsulta, explotar
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_partidas_de_opus,
    con_partidas_de_urbanizacion,
    de_otro_archivo,
    edificio,
    prototipo_de_partidas_de_opus,
    publicar_sintetico,
    recursos_con,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

RAIZ = 1


@pytest.fixture
def obra():
    return crear_obra()


def _quien(client, rol, obra):
    usuario = crear_usuario(f"{rol}-explosion")
    asignar(usuario, rol, obra)
    client.force_login(usuario)
    return client


def _explosion(client, presupuesto, consulta="", opus_id=RAIZ) -> str:
    url = reverse(
        "presupuesto:explosion", args=[presupuesto.pk, renglon_de_opus(presupuesto, opus_id).pk]
    )
    respuesta = client.get(url + consulta)
    assert respuesta.status_code == 200
    return respuesta.text


def _secciones(html, division) -> list[str]:
    return elementos(elemento(html, f"[data-division={division}]"), "[data-seccion]")


def _etiqueta(seccion) -> str:
    return unescape(re.match(r'<tbody[^>]* data-seccion="([^"]*)"', seccion)[1])


def _cantidad(seccion, clave) -> str:
    """La cantidad del insumo `clave` en la sección."""
    (fila,) = [f for f in elementos(seccion, "[data-insumo]") if f">{clave}<" in f]
    return texto(elemento(fila, "[data-cantidad]"))


def _jornales_de_albanil(html, division) -> list[tuple[str, str]]:
    return [(_etiqueta(s), _cantidad(s, "MO-ALB")) for s in _secciones(html, division)]


def test_por_partida_de_opus_un_prototipo_junta_cada_partida_de_todos_sus_lotes(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)

    html = _explosion(_quien(client, "compras", obra), presupuesto, "?division=partida-de-opus")

    # Una sola «Cimentación» y un solo «Muros» con lo de los tres edificios; «Azotea», que solo
    # trae el 3, en la suya; al final, lo directo en un lote y lo de fuera de los lotes.
    assert _jornales_de_albanil(html, "partida-de-opus") == [
        ("Cimentación", "3.6000"),
        ("Muros", "18.1000"),
        ("Azotea", "0.7000"),
        ("Sin partida de Opus", "0.5000"),
        ("Fuera de los lotes", "0.0300"),
    ]
    assert _cantidad(elemento(html, "[data-total]"), "MO-ALB") == "22.9300"


def test_por_partida_de_opus_un_lote_da_sus_partidas_y_al_final_lo_directo_en_el_lote(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)

    html = _explosion(
        _quien(client, "compras", obra), presupuesto, "?division=partida-de-opus", edificio(1)
    )

    # Solo lo del Edificio 1: ni la azotea del 3 ni lo de fuera de los lotes.
    assert _jornales_de_albanil(html, "partida-de-opus") == [
        ("Cimentación", "1.1000"),
        ("Muros", "5"),
        ("Sin partida de Opus", "0.5000"),
    ]


def test_sin_lotes_la_partida_de_opus_es_el_agrupador_que_cuelga_del_catalogo(client, obra):
    presupuesto = publicar_sintetico(obra, con_partidas_de_urbanizacion()).presupuesto

    html = _explosion(_quien(client, "compras", obra), presupuesto, "?division=partida-de-opus")

    # No una sola sección «Presupuesto» (el catálogo, hijo de la raíz), ni «Banquetas» aparte:
    # va dentro de «Pavimentos» (30 m2 de firme y 15 de muro).
    assert _jornales_de_albanil(html, "partida-de-opus") == [
        ("Terracerías", "0.2000"),
        ("Pavimentos", "1.8000"),
        ("Sin partida de Opus", "0.4000"),
    ]
    assert elementos(html, "[data-en-lotes]") == []


def _conceptos(html) -> list[tuple[str, str, str, str]]:
    """(etiqueta, cantidad, unidad, jornales de albañil) de cada sección por concepto."""
    return [
        (
            _etiqueta(s),
            texto(elemento(s, "[data-cantidad-de-la-seccion]")),
            texto(elemento(s, "[data-unidad-de-la-seccion]")),
            _cantidad(s, "MO-ALB"),
        )
        for s in _secciones(html, "concepto")
    ]


def _en_lotes(html, division) -> dict[str, str]:
    return {
        _etiqueta(s): texto(elemento(s, "[data-en-lotes]"))
        for s in _secciones(html, division)
        if elementos(s, "[data-en-lotes]")
    }


def test_por_concepto_cada_concepto_junta_sus_lotes_con_su_cantidad_y_su_unidad(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)

    html = _explosion(_quien(client, "compras", obra), presupuesto, "?division=concepto")

    # El firme de «Muros», que solo trae el Edificio 3, no se junta con el de «Cimentación» ni
    # con el muro de «Muros»; lo de fuera de los lotes, al final.
    assert _conceptos(html) == [
        ("Muro de block", "5", "m2", "0.5000"),
        ("Cimentación › Firme de concreto", "360", "m2", "3.6000"),
        ("Muros › Muro de block", "180", "m2", "18"),
        ("Muros › Firme de concreto", "10", "m2", "0.1000"),
        ("Azotea › Muro de block", "7", "m2", "0.7000"),
        ("Fuera de los lotes › Firme de concreto", "3", "m2", "0.0300"),
    ]
    # Lo que no viene de los tres lotes lo dice; lo que sí, no.
    assert _en_lotes(html, "concepto") == {
        "Muro de block": "en 1 de 3 lotes",
        "Muros › Firme de concreto": "en 1 de 3 lotes",
        "Azotea › Muro de block": "en 1 de 3 lotes",
    }
    # Sin solo mano de obra, sin precio por unidad.
    assert elementos(html, "[data-precio-por-unidad]") == []


def test_el_mismo_lugar_en_otra_unidad_es_otra_seccion(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra, muro_en_piezas_en=(2,))

    html = _explosion(_quien(client, "compras", obra), presupuesto, "?division=concepto")

    # La etiqueta lleva la unidad solo donde dos secciones chocarían; las demás, sin ella.
    muros = [c for c in _conceptos(html) if c[0].startswith("Muros › Muro de block")]
    assert muros == [
        ("Muros › Muro de block (m2)", "120", "m2", "12"),
        ("Muros › Muro de block (pza)", "60", "pza", "6"),
    ]
    assert ("Cimentación › Firme de concreto", "360", "m2", "3.6000") in _conceptos(html)
    # Por partida de Opus, el muro en piezas sí es de «Muros»: no hay cantidad que sumar.
    por_partida = _explosion(client, presupuesto, "?division=partida-de-opus")
    assert ("Muros", "18.1000") in _jornales_de_albanil(por_partida, "partida-de-opus")


def _precios(html) -> dict[str, tuple[str | None, str | None]]:
    """{etiqueta: (precio de mano de obra por unidad a salario base, a salario real)}."""

    def cifra(seccion, marca):
        hallados = elementos(seccion, f"[data-precio-por-unidad-{marca}]")
        return texto(hallados[0]) if hallados else None

    return {
        _etiqueta(s): (cifra(s, "a-salario-base"), cifra(s, "a-salario-real"))
        for s in _secciones(html, "concepto")
    }


def test_por_concepto_con_solo_mano_de_obra_cada_seccion_trae_su_precio_por_unidad(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)
    _quien(client, "compras", obra)

    ambos = _precios(_explosion(client, presupuesto, "?division=concepto&tipos=2"))
    base = _precios(_explosion(client, presupuesto, "?division=concepto&tipos=2&salario=base"))
    con_material = _explosion(client, presupuesto, "?division=concepto&tipos=2&tipos=1")

    # Por m2 de muro, $58.759 a salario base y $80 a salario real; por m2 de firme, la décima.
    assert ambos["Muros › Muro de block"] == ("$58.76", "$80.00")
    assert ambos["Cimentación › Firme de concreto"] == ("$5.88", "$8.00")
    assert base["Muros › Muro de block"] == ("$58.76", None)
    # Con otro tipo marcado no hay precio de mano de obra, y la sección sigue ahí.
    assert elementos(con_material, "[data-precio-por-unidad]") == []
    assert ("Muros › Muro de block", "180", "m2", "18") in _conceptos(con_material)


def _subtotales(html) -> dict[str, tuple[str, str]]:
    """{etiqueta: (subtotal a salario base, a salario real)} de cada sección por concepto."""
    return {
        _etiqueta(s): tuple(
            texto(elemento(s, f"[data-subtotal-a-salario-{salario}]"))
            for salario in ("base", "real")
        )
        for s in _secciones(html, "concepto")
    }


def test_en_una_version_sin_salarios_cada_seccion_dice_no_disponible_a_salario_base(client, obra):
    """El sintético sin lotes, por concepto y solo mano de obra: cada muro (Muro × 40) son 4
    jornales de albañil y 4 de peón, $3,200.00 a salario real ($80.00 por m2) y $2,350.36 a
    salario base ($58.76 por m2)."""
    con = publicar_sintetico(obra).presupuesto
    sin = publicar_sintetico(obra, de_otro_archivo(mano_de_obra=[])).presupuesto
    _quien(client, "compras", obra)
    consulta = "?division=concepto&tipos=2"

    sin_salarios = _explosion(client, sin, consulta)
    con_salarios = _explosion(client, con, consulta)

    subtotales = _subtotales(sin_salarios)
    precios = _precios(sin_salarios)
    muros = [e for e in subtotales if e.endswith("Muro de block")]
    assert len(muros) == 3
    for etiqueta in muros:
        assert subtotales[etiqueta] == ("no disponible", "$3,200.00")
        assert precios[etiqueta] == ("no disponible", "$80.00")
    assert {base for base, _ in subtotales.values()} == {"no disponible"}
    assert {base for base, _ in precios.values()} == {"no disponible"}
    # El control: con salarios, las mismas secciones con su cifra a salario base.
    for etiqueta in muros:
        assert _subtotales(con_salarios)[etiqueta] == ("$2,350.36", "$3,200.00")
        assert _precios(con_salarios)[etiqueta] == ("$58.76", "$80.00")


# La herramienta menor (HE-MEN, `(%)mo`) traída de tipo 2: va en porcentaje y no tiene jornales.
# Cada muro (Muro × 40) del sintético sin lotes: $2,350.36 a salario base y $3,200.00 a salario
# real de mano de obra con jornales, más $96.00 de la herramienta; cada firme (Firme × 120.004), la
# décima parte por m2, más $0.24 por m2 de la herramienta (spec #716).
POR_CONCEPTO_Y_SOLO_MANO_DE_OBRA = "?division=concepto&tipos=2"


def _con_la_herramienta_de_mano_de_obra(**cambios) -> bytes:
    return archivo_sintetico(recursos=recursos_con("HE-MEN", TipoRecurso=2), **cambios)


def _de_cada(cifras: dict, concepto: str) -> list:
    """Las cifras de las secciones de `concepto` (una por edificio), en su orden."""
    suyas = [cifra for etiqueta, cifra in cifras.items() if etiqueta.endswith(concepto)]
    assert len(suyas) == 3
    return suyas


def _por_concepto(client, rol, obra, contenido=None) -> str:
    presupuesto = publicar_sintetico(obra, contenido).presupuesto
    return _explosion(_quien(client, rol, obra), presupuesto, POR_CONCEPTO_Y_SOLO_MANO_DE_OBRA)


def test_a_compras_el_precio_de_cada_muro_deja_fuera_la_herramienta_que_viene_de_mano_de_obra(
    client, obra
):
    html = _por_concepto(client, "compras", obra, _con_la_herramienta_de_mano_de_obra())

    assert _de_cada(_precios(html), "Muro de block") == [("$58.76", "$80.00")] * 3


def test_a_compras_el_precio_de_cada_firme_deja_fuera_la_herramienta_que_viene_de_mano_de_obra(
    client, obra
):
    html = _por_concepto(client, "compras", obra, _con_la_herramienta_de_mano_de_obra())

    assert _de_cada(_precios(html), "Firme de concreto") == [("$5.88", "$8.00")] * 3


def test_a_control_de_obra_el_precio_de_cada_muro_es_el_de_compras(client, obra):
    html = _por_concepto(client, "control-de-obra", obra, _con_la_herramienta_de_mano_de_obra())

    assert _de_cada(_precios(html), "Muro de block") == [("$58.76", "$80.00")] * 3


def test_con_la_herramienta_de_tipo_herramienta_compras_lee_el_mismo_precio(client, obra):
    html = _por_concepto(client, "compras", obra)

    assert _de_cada(_precios(html), "Muro de block") == [("$58.76", "$80.00")] * 3


def _herramienta(seccion) -> tuple[str, str]:
    """(importe a salario base, a salario real) de la fila de la herramienta en la sección."""
    (fila,) = [f for f in elementos(seccion, "[data-insumo]") if ">HE-MEN<" in f]
    return tuple(
        texto(elemento(fila, f"[data-importe-a-salario-{salario}]")) for salario in ("base", "real")
    )


def _muros(html) -> list[tuple]:
    """(herramienta, subtotal, precio) de cada sección de muro, cada cifra de la misma sección."""
    subtotales, precios = _subtotales(html), _precios(html)
    muros = [s for s in _secciones(html, "concepto") if _etiqueta(s).endswith("Muro de block")]
    assert len(muros) == 3
    return [(_herramienta(s), subtotales[_etiqueta(s)], precios[_etiqueta(s)]) for s in muros]


def test_a_compras_la_herramienta_de_mano_de_obra_se_ve_y_suma_en_el_subtotal_del_muro(
    client, obra
):
    html = _por_concepto(client, "compras", obra, _con_la_herramienta_de_mano_de_obra())

    assert (
        _muros(html) == [(("96.00", "96.00"), ("$2,446.36", "$3,296.00"), ("$58.76", "$80.00"))] * 3
    )


def test_a_control_de_obra_la_herramienta_sale_sin_importe_y_fuera_del_subtotal(client, obra):
    html = _por_concepto(client, "control-de-obra", obra, _con_la_herramienta_de_mano_de_obra())

    assert (
        _muros(html)
        == [
            (
                ("bolsa de la obra", "bolsa de la obra"),
                ("$2,350.36", "$3,200.00"),
                ("$58.76", "$80.00"),
            )
        ]
        * 3
    )


def test_sin_salarios_el_precio_a_salario_real_tampoco_lleva_la_herramienta(client, obra):
    con = publicar_sintetico(obra, _con_la_herramienta_de_mano_de_obra()).presupuesto
    sin = publicar_sintetico(
        obra, de_otro_archivo(recursos=recursos_con("HE-MEN", TipoRecurso=2), mano_de_obra=[])
    ).presupuesto
    _quien(client, "compras", obra)

    sin_salarios = _precios(_explosion(client, sin, POR_CONCEPTO_Y_SOLO_MANO_DE_OBRA))
    con_salarios = _precios(_explosion(client, con, POR_CONCEPTO_Y_SOLO_MANO_DE_OBRA))

    assert _de_cada(sin_salarios, "Muro de block") == [("no disponible", "$80.00")] * 3
    # El control: con salarios, el mismo muro con su precio a salario base.
    assert [base for base, _ in _de_cada(con_salarios, "Muro de block")] == ["$58.76"] * 3


def test_quien_no_ve_costos_ve_las_secciones_con_cantidades_sin_importes_ni_precios(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)

    html = _explosion(
        _quien(client, "almacenista", obra), presupuesto, "?division=concepto&tipos=2"
    )

    assert ("Muros › Muro de block", "180", "m2", "18") in _conceptos(html)
    for marca in (
        "[data-precio-por-unidad]",
        "[data-subtotal-de-grupo]",
        "[data-subtotal-a-salario-real]",
    ):
        assert elementos(html, marca) == []
    assert "58.76" not in html
    assert "80.00" not in html


def _explotar(presupuesto, consulta, *, bolsa=True, opus_id=RAIZ):
    alcance = DeUnRenglon(presupuesto, presupuesto.vigente, renglon_de_opus(presupuesto, opus_id))
    opciones = Opciones.de_la_consulta(QueryDict(consulta))
    return explotar(alcance, opciones, QuienConsulta(costos=True, bolsa=bolsa))


@pytest.mark.parametrize("division", ["partida-de-opus", "concepto"])
def test_la_suma_de_las_secciones_da_el_total_sin_dividir_con_cualquier_filtro(obra, division):
    presupuesto = prototipo_de_partidas_de_opus(obra)

    for tipos in ("", "tipos=1", "tipos=2", "tipos=2&tipos=3", "tipos=1&tipos=3&tipos=5"):
        for bolsa in (True, False):
            explosion = _explotar(presupuesto, f"division={division}&{tipos}", bolsa=bolsa)

            secciones = explosion.secciones
            assert len(secciones) >= 3
            filas = [f for s in secciones for f in s.filas]
            assert {f.clave for f in filas} == {f.clave for f in explosion.filas}
            for fila in explosion.filas:
                suyas = [f for f in filas if f.clave == fila.clave]
                if fila.cantidad is None:  # en porcentaje
                    assert {f.cantidad for f in suyas} == {None}
                else:
                    assert sum(f.cantidad for f in suyas) == fila.cantidad
            for salario in ("a_salario_base", "a_salario_real"):
                assert sum(getattr(s.subtotal, salario) for s in secciones) == getattr(
                    explosion.total, salario
                )


def test_sin_la_bolsa_los_subtotales_dejan_fuera_lo_que_va_en_porcentaje(obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)

    con = _explotar(presupuesto, "division=partida-de-opus&tipos=3")
    sin = _explotar(presupuesto, "division=partida-de-opus&tipos=3", bolsa=False)

    # La herramienta de «Muros»: 180 m2 de muro × $2.40 y 10 de firme × $0.24.
    assert [(s.etiqueta, s.subtotal.a_salario_real) for s in con.secciones][1] == (
        "Muros",
        Decimal("434.4"),
    )
    assert {s.subtotal.a_salario_real for s in sin.secciones} == {0}


def _consultas(presupuesto, consulta) -> int:
    with CaptureQueriesContext(connection) as consultas:
        _explotar(presupuesto, consulta)
    return len(consultas)


@pytest.mark.parametrize("division", ["partida-de-opus", "concepto"])
def test_las_consultas_no_crecen_con_los_lotes_ni_con_los_conceptos(division):
    chico = prototipo_de_partidas_de_opus(crear_obra("Chica"), edificios=3)
    grande = prototipo_de_partidas_de_opus(crear_obra("Grande"), edificios=6)
    consulta = f"division={division}&tipos=2"

    assert len(_explotar(grande, consulta).secciones) > 3
    assert _consultas(grande, consulta) == _consultas(chico, consulta)


def _divisiones(html) -> list[tuple[str, bool]]:
    """(valor, marcada) de cada opción de división, en orden."""
    return [
        (re.search(r'data-opcion-de-division="([^"]*)"', opcion)[1], " checked" in opcion)
        for opcion in elementos(elemento(html, "[data-opciones]"), "[data-opcion-de-division]")
    ]


def test_al_entrar_no_se_divide_y_la_division_por_partida_de_control_se_elige(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, edificio(1) + 200)])
    _quien(client, "compras", obra)

    al_entrar = _explosion(client, presupuesto, opus_id=edificio(1))
    elegida = _explosion(client, presupuesto, "?division=partida-de-control", edificio(1))
    desconocida = _explosion(client, presupuesto, "?division=por-lote", edificio(1))

    assert _divisiones(al_entrar) == [
        ("sin", True),
        ("partida-de-opus", False),
        ("concepto", False),
        ("partida-de-control", False),
    ]
    assert elementos(al_entrar, "[data-por-partida]") == []
    assert elementos(al_entrar, "[data-division]") == []
    assert _divisiones(desconocida) == _divisiones(al_entrar)
    assert elementos(desconocida, "[data-por-partida]") == []
    # Elegida, la de hoy: «Muros» es partida y lo demás, sin partida.
    por_partida = elemento(elegida, "[data-por-partida]")
    (muros,) = elementos(por_partida, "[data-partida]")
    assert "Muros" in texto(elemento(muros, "[data-banda]"))
    assert elementos(por_partida, "[data-sin-partida-de-control]") != []
    assert ("partida-de-control", True) in _divisiones(elegida)


def test_fuera_de_la_vigente_no_se_ofrece_la_division_por_partida_de_control(client, obra):
    presupuesto = prototipo_de_partidas_de_opus(obra)
    publicar_sintetico(obra, con_partidas_de_opus(muro_en_piezas_en=(2,)))
    _quien(client, "compras", obra)

    por_partida = _explosion(client, presupuesto, "?version=1&division=partida-de-control")
    por_concepto = _explosion(client, presupuesto, "?version=1&division=concepto")

    assert _divisiones(por_partida) == [
        ("sin", True),
        ("partida-de-opus", False),
        ("concepto", False),
    ]
    assert elementos(por_partida, "[data-por-partida]") == []
    assert elementos(por_partida, "[data-division]") == []
    # Las otras divisiones sí valen en la versión 1: su muro de «Muros» va todo en m2.
    assert ("Muros › Muro de block", "180", "m2", "18") in _conceptos(por_concepto)
