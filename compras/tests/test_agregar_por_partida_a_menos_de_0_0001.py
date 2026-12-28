"""«Agregar por partida» y el paso 1 de «Agregar por insumo» leen el saldo con `saldo.lectura`
(spec #753, A1). El paso 3 de «Agregar por partida» lee cada insumo partida por partida: lo que a
cada partida (en su lote) le queda a menos de 0.0001 de cero cuenta 0, la suma se lee con el mismo
umbral y está agotada (en color de agotado) si no llega a 0.0001. La barra sigue con los valores
crudos; su título dice lo que se lee. El paso 1 lee un solo saldo, el de la obra, como hoy.

El paso 4 (A2) dice «Por requisitar» en la unidad de Opus con la misma lectura y, en cada unidad de
compra, lo que suman las partes del «Máx» de cada lote, con lo rebasado restando
(`saldo.se_lee_en`). Su bloque «Saldo de la obra» lee un solo saldo, el de la obra. El «Máx», el
reparto y el motivo no cambian.

En la obra sintética (`arboleda()`), en cada «Entrega de Edificio n» la Cimentación pide 61.20204
bulto de cemento gris y 0.240008 m3 de arena, y los Muros 4 bulto y 0.8 m3; en la obra, 195.60612
bulto y 3.120024 m3. 1 kilo = 0.02 bulto: 3,060.104 kilo son 61.20208 bulto."""

import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from almacen import unidades
from compras import requisiciones
from compras.tests.test_agregar_por_insumo import _paso as _paso_1
from compras.tests.test_agregar_por_insumo_a_menos_de_0_0001 import _compra_previa
from compras.tests.test_agregar_por_insumo_restos import _saldo_en_el_paso_1
from compras.tests.utiles import arboleda, requisitar
from tests.capturas import capturas
from tests.elementos import elemento, elementos, etiqueta, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def cemento(g):
    return g.insumo("MAT-CEM")


@pytest.fixture
def arena(g):
    return g.insumo("MAT-ARE")


@pytest.fixture
def kilo(g, cemento):
    return unidades.definir(g.compras, cemento, "kilo", D("0.02"))


@pytest.fixture
def caja(g, cemento):
    return unidades.definir(g.compras, cemento, "caja", D("7"))


def _paso_3(client, g, partidas) -> str:
    """El paso 3 de «Agregar por partida» («¿Qué insumos?») de un borrador nuevo con esos lotes
    de la partida elegidos."""
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    consulta = "&".join(f"p={p.pk}" for p in partidas)
    return client.get(f"{reverse('compras:agregar', args=[borrador.pk])}?{consulta}").text


def _por_requisitar(html: str, insumo) -> tuple[str, bool]:
    """Lo que el paso 3 dice del saldo del insumo y si lo pinta en color de agotado."""
    fila = elemento(html, f"[data-insumo={insumo.pk}]")
    clases = re.search(r'class="([^"]*)"', etiqueta(fila, "[data-por-requisitar]"))[1].split()
    return texto(elemento(fila, "[data-por-requisitar]")), "agotado" in clases


def _barra(html: str, insumo) -> str:
    """El título de la barra del insumo en el paso 3."""
    fila = elemento(html, f"[data-insumo={insumo.pk}]")
    return unescape(re.search(r'<meter[^>]*title="([^"]*)"', fila)[1])


def _valor_de_la_barra_del_paso_3(html: str, insumo) -> D:
    """El valor de la barra del insumo en el paso 3."""
    fila = elemento(html, f"[data-insumo={insumo.pk}]")
    return D(re.search(r'<meter[^>]*\bvalue="([^"]*)"', fila)[1])


# Criterio 2: el paso 3 de «Agregar por partida» lee cada insumo con la lectura.


def test_la_cimentacion_pedida_con_su_max_en_los_tres_lotes_se_lee_0_y_agotada(
    client, g, cemento, arena
):
    requisitar(g, *((g.cimentacion(n), "MAT-CEM", "61.202") for n in (1, 2, 3)))

    html = _paso_3(client, g, [g.cimentacion(n) for n in (1, 2, 3)])

    # Hoy «0.0001 bulto», sin color.
    assert _por_requisitar(html, cemento) == ("Por requisitar: 0 bulto", True)
    assert _barra(html, cemento) == "Por requisitar 0 de 183.6061 bulto de la explosión"
    # La barra sigue con los valores crudos: 0.00004 en cada lote.
    assert _valor_de_la_barra_del_paso_3(html, cemento) == D("0.00012")
    # Control: la arena, sin pedir.
    assert _por_requisitar(html, arena) == ("Por requisitar: 0.72 m3", False)


def test_la_cimentacion_pedida_con_su_max_en_un_lote_se_lee_0_y_agotada(client, g, cemento):
    requisitar(g, *((g.cimentacion(n), "MAT-CEM", "61.202") for n in (1, 2, 3)))

    html = _paso_3(client, g, [g.cimentacion(1)])

    # Hoy «0 bulto», sin color.
    assert _por_requisitar(html, cemento) == ("Por requisitar: 0 bulto", True)


@pytest.mark.parametrize(
    ("enviado", "se_lee"),
    [
        # Queda 0.0001.
        ("61.20194", ("Por requisitar: 0.0001 bulto", False)),
        # Quedan 0.00009 (hoy «0.0001 bulto», sin color).
        ("61.20195", ("Por requisitar: 0 bulto", True)),
    ],
)
def test_borde_lo_que_queda_en_la_cimentacion_del_edificio_1(client, g, cemento, enviado, se_lee):
    requisitar(g, (g.cimentacion(1), "MAT-CEM", enviado))

    assert _por_requisitar(_paso_3(client, g, [g.cimentacion(1)]), cemento) == se_lee


@pytest.mark.parametrize(
    ("en_kilo", "se_lee"),
    [
        # 61.20208 bulto: -0.00004 (hoy «-0 bulto»).
        ("3060.104", ("Por requisitar: 0 bulto", True)),
        # -0.00009 (hoy «-0.0001 bulto»).
        ("3060.1065", ("Por requisitar: 0 bulto", True)),
        # Borde: -0.0001, como hoy.
        ("3060.107", ("Por requisitar: -0.0001 bulto", True)),
    ],
)
def test_un_rebase_menor_a_0_0001_en_la_cimentacion_del_edificio_3_se_lee_0(
    client, g, cemento, kilo, en_kilo, se_lee
):
    requisitar(g, (g.cimentacion(3), "MAT-CEM", en_kilo, kilo))

    assert _por_requisitar(_paso_3(client, g, [g.cimentacion(3)]), cemento) == se_lee


def test_lo_rebasado_en_un_lote_resta_del_otro_como_hoy(client, g, cemento):
    requisitar(g, (g.muros(1), "MAT-CEM", "6"))  # -2

    html = _paso_3(client, g, [g.muros(1), g.muros(2)])

    assert _por_requisitar(html, cemento) == ("Por requisitar: 2 bulto", False)


def test_un_rebase_que_casi_anula_el_saldo_de_otro_lote_se_lee_0_y_agotado(
    client, g, cemento, kilo
):
    # 300.0015 kilo son 6.00003 bulto: -2.00003 en Muros del Edificio 1; a los del 2 les quedan 2.
    requisitar(g, (g.muros(1), "MAT-CEM", "300.0015", kilo), (g.muros(2), "MAT-CEM", "2"))

    html = _paso_3(client, g, [g.muros(1), g.muros(2)])

    # Hoy «-0 bulto».
    assert _por_requisitar(html, cemento) == ("Por requisitar: 0 bulto", True)
    assert _barra(html, cemento) == "Por requisitar 0 de 8 bulto de la explosión"
    # La barra, cruda: lo rebasado en un lote resta de lo que queda en el otro.
    assert _valor_de_la_barra_del_paso_3(html, cemento) == D("-0.00003")


# Criterio 4: el paso 1 de «Agregar por insumo» dice lo mismo que hoy, desde la lectura.


def test_el_paso_1_lee_la_obra_agotada_aunque_otras_partidas_tengan_saldo(
    client, g, cemento, arena
):
    """Lo decidido el 26 nov 2026: el paso 1 lee el saldo de toda la obra."""
    requisitar(g, (g.muros(1), "MAT-CEM", "195.60612"))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso_1(client, borrador).text

    assert _saldo_en_el_paso_1(html, cemento) == "Por requisitar en la obra: 0 bulto · Agotado"
    # Control: la arena, sin pedir.
    assert _saldo_en_el_paso_1(html, arena) == "Por requisitar en la obra: 3.12 m3"


@pytest.mark.parametrize(
    ("cargos", "se_lee"),
    [
        ([(1, "197.60612")], "Por requisitar en la obra: -2 bulto · Agotado"),
        ([(1, "98"), (2, "98")], "Por requisitar en la obra: -0.3939 bulto · Agotado"),
    ],
)
def test_el_paso_1_lee_lo_rebasado_en_la_obra_con_su_cifra(client, g, cemento, cargos, se_lee):
    requisitar(g, *((g.muros(n), "MAT-CEM", cantidad) for n, cantidad in cargos))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _saldo_en_el_paso_1(_paso_1(client, borrador).text, cemento) == se_lee


# El paso 4 de «Agregar por partida» (A2).


def _url_del_paso_4(borrador, partidas, insumo) -> str:
    consulta = "&".join(f"p={p.pk}" for p in partidas)
    return f"{reverse('compras:agregar', args=[borrador.pk])}?{consulta}&insumo={insumo.pk}"


def _paso_4(client, g, partidas, insumo) -> str:
    """El paso 4 de «Agregar por partida» («¿Cuánto?») de un borrador nuevo, con esos lotes de la
    partida elegidos y el insumo marcado."""
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    return client.get(_url_del_paso_4(borrador, partidas, insumo)).text


def _bloque(html: str, insumo) -> str:
    return elemento(html, f"[data-insumo={insumo.pk}]")


def _en_color_de_agotado(etiqueta_: str) -> bool:
    return "agotado" in re.search(r'class="([^"]*)"', etiqueta_)[1].split()


def _arriba(html: str, insumo) -> tuple[str, bool]:
    """Lo que el bloque del insumo dice bajo «Por requisitar», en la unidad de Opus, y si lo pinta
    en color de agotado."""
    bloque = _bloque(html, insumo)
    cifra = elemento(bloque, "[data-por-requisitar]")
    return texto(cifra), _en_color_de_agotado(etiqueta(bloque, "[data-por-requisitar]"))


def _de_opus(html: str, insumo) -> dict[str, str]:
    """Los datos del insumo en la unidad de Opus, los que el selector pone al volver a ella."""
    (en_unidades,) = capturas(_bloque(html, insumo))
    (en_opus,) = [u for u in en_unidades if u["opcion"] == ""]
    return en_opus


def _leyenda(html: str, insumo) -> str:
    """La leyenda bajo la barra del insumo. La que el selector pone al volver a la unidad de Opus
    dice lo mismo."""
    leyenda = texto(elemento(_bloque(html, insumo), "[data-muestra=leyenda]"))
    assert _de_opus(html, insumo)["leyenda"] == leyenda
    return leyenda


def _max(html: str, insumo) -> str:
    """El «Máx» del insumo en la unidad de Opus («0»: sin «Máx»)."""
    return _de_opus(html, insumo)["tope"]


def _maximos(html: str, insumo) -> dict[str, str]:
    """El «Máx» del insumo en cada unidad, por su nombre («0»: sin «Máx»)."""
    (en_unidades,) = capturas(_bloque(html, insumo))
    return {u["nombre"]: u["tope"] for u in en_unidades}


def _pide_motivo(respuesta, insumo) -> bool:
    """¿Rechazó el envío del paso 4 por falta de motivo? Si no, lo agregó."""
    if respuesta.status_code == 302:
        return False
    assert respuesta.status_code == 200
    motivo = elemento(_bloque(respuesta.text, insumo), "[data-motivo]")
    assert "Rebasa el saldo por requisitar" in motivo
    return True


def _en_cada_unidad(html: str, insumo) -> dict[str, str]:
    """Lo que el bloque del insumo dice en cada unidad, por su nombre: la cifra que el selector
    pone al elegirla. La lista de equivalencias dice lo mismo («= 0.002 kilo»)."""
    bloque = _bloque(html, insumo)
    (en_unidades,) = capturas(bloque)
    equivalencias = [texto(li) for li in elementos(bloque, "[data-en-unidad]")]
    assert equivalencias == [f"= {u['cifra']} {u['nombre']}" for u in en_unidades]
    return {u["nombre"]: u["cifra"] for u in en_unidades}


SE_AGOTO = (
    "El saldo de la obra de este insumo se agotó: lo comprado antes de la fecha de corte y lo ya "
    "requisitado cubren su explosión."
)


def _saldo_de_la_obra(html: str, insumo) -> tuple[str, bool, bool]:
    """Lo que el bloque «Saldo de la obra» del insumo dice, si lo pinta en color de agotado y si
    sale el aviso de que se agotó."""
    bloque = _bloque(html, insumo)
    cifra = texto(elemento(bloque, "[data-saldo-de-la-obra]"))
    agotado = _en_color_de_agotado(etiqueta(bloque, "[data-saldo-de-la-obra]"))
    return cifra, agotado, SE_AGOTO in texto(bloque)


def _valor_de_la_barra(html: str, insumo) -> D:
    """El valor de la barra del insumo en el paso 4. El que el selector pone al volver a la
    unidad de Opus es el mismo."""
    barra = etiqueta(_bloque(html, insumo), "[data-medida]")
    valor = D(re.search(r'value="([^"]*)"', barra)[1])
    assert D(_de_opus(html, insumo)["medida-valor"]) == valor
    return valor


def _barras(html: str, insumo) -> dict[str, D]:
    """El valor de la barra del insumo en cada unidad, por su nombre: el que el selector le pone
    a la barra al elegirla."""
    (en_unidades,) = capturas(_bloque(html, insumo))
    return {u["nombre"]: D(u["medida-valor"]) for u in en_unidades}


# Criterio 1: «Por requisitar», en la unidad de Opus, usa la lectura y su color.


def test_el_paso_4_lee_la_cimentacion_pedida_con_su_max_en_los_tres_lotes_0_y_agotada(
    client, g, cemento
):
    requisitar(g, *((g.cimentacion(n), "MAT-CEM", "61.202") for n in (1, 2, 3)))

    html = _paso_4(client, g, [g.cimentacion(n) for n in (1, 2, 3)], cemento)

    # «Por requisitar 0 bulto»; hoy «0.0001 bulto», sin color.
    assert _arriba(html, cemento) == ("0 bulto", True)
    assert _max(html, cemento) == "0"
    assert _leyenda(html, cemento) == "0 bulto de 183.6061 de la explosión"
    # La barra sigue con los valores crudos: 0.00004 en cada lote.
    assert _valor_de_la_barra(html, cemento) == D("0.00012")


def test_borde_el_paso_4_lee_0_0001_en_la_cimentacion_del_edificio_1_sin_color(client, g, cemento):
    requisitar(g, (g.cimentacion(1), "MAT-CEM", "61.20194"))

    html = _paso_4(client, g, [g.cimentacion(1)], cemento)

    assert _arriba(html, cemento) == ("0.0001 bulto", False)
    assert _max(html, cemento) == "0.0001"


def test_en_el_paso_4_lo_rebasado_en_un_lote_resta_del_otro_como_hoy(client, g, cemento):
    requisitar(g, (g.muros(1), "MAT-CEM", "6"))  # -2

    html = _paso_4(client, g, [g.muros(1), g.muros(2)], cemento)

    assert _arriba(html, cemento) == ("2 bulto", False)
    assert _max(html, cemento) == "4"


# Criterio 2: en una unidad de compra, la cifra es lo que suman las partes del «Máx» de cada lote,
# y lo rebasado resta.


def test_en_una_unidad_de_compra_un_resto_menor_a_0_0001_cuenta_su_parte_del_max(
    client, g, cemento, kilo, caja
):
    requisitar(g, (g.cimentacion(1), "MAT-CEM", "61.202"))  # quedan 0.00004

    html = _paso_4(client, g, [g.cimentacion(1)], cemento)

    assert _arriba(html, cemento) == ("0 bulto", True)
    assert _en_cada_unidad(html, cemento) == {"bulto": "0", "kilo": "0.002", "caja": "0"}


def test_en_una_unidad_de_compra_los_restos_de_tres_lotes_cuentan_cada_uno_su_parte(
    client, g, cemento, kilo, caja
):
    # 0.00044 en cada lote; 0.00132 en total.
    requisitar(g, *((g.cimentacion(n), "MAT-CEM", "61.2016") for n in (1, 2, 3)))
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url_del_paso_4(borrador, [g.cimentacion(n) for n in (1, 2, 3)], cemento)

    html = client.get(url).text

    assert _arriba(html, cemento) == ("0.0013 bulto", False)
    # Hoy «0.0002 caja».
    assert _en_cada_unidad(html, cemento) == {"bulto": "0.0013", "kilo": "0.066", "caja": "0"}
    # La barra de cada unidad sigue cruda: 0.00132 bulto, que en caja (de 7) no se lee «0».
    assert _barras(html, cemento) == {
        "bulto": D("0.00132"),
        "kilo": D("0.066"),
        "caja": D("0.0001885714"),
    }
    # En caja, sin «Máx»; en bulto, 0.0004 por lote.
    assert _maximos(html, cemento) == {"bulto": "0.0012", "kilo": "0.066", "caja": "0"}
    # Escribir 0.0013 bulto avisa y pide motivo, como hoy.
    assert _de_opus(html, cemento)["aviso-de-motivo"] == (
        "Te pasas por {exceso} bulto: pides {pides} y quedan 0.0012. Escribe el motivo."
    )
    assert _pide_motivo(client.post(url, {f"cantidad-{cemento.pk}": "0.0013"}), cemento)
    assert not borrador.renglones.exists()


@pytest.mark.parametrize(
    ("en_kilo", "arriba", "en_cada_unidad"),
    [
        # Rebase mínimo: -0.00004 (hoy «-0 bulto», «-0.002 kilo» y «-0 caja»).
        ("3060.104", ("0 bulto", True), {"bulto": "0", "kilo": "0", "caja": "0"}),
        # Borde del rebase: -0.0001 (hoy en caja «-0»: -0.0000142857, redondeada al par).
        (
            "3060.107",
            ("-0.0001 bulto", True),
            {"bulto": "-0.0001", "kilo": "-0.005", "caja": "-0.0001"},
        ),
    ],
)
def test_en_cada_unidad_un_rebase_menor_a_0_0001_en_la_cimentacion_del_edificio_3_se_lee_0(
    client, g, cemento, kilo, caja, en_kilo, arriba, en_cada_unidad
):
    requisitar(g, (g.cimentacion(3), "MAT-CEM", en_kilo, kilo))

    html = _paso_4(client, g, [g.cimentacion(3)], cemento)

    assert _arriba(html, cemento) == arriba
    assert _en_cada_unidad(html, cemento) == en_cada_unidad


def test_la_barra_de_cada_unidad_sigue_cruda_donde_se_lee_0(client, g, cemento, kilo, caja):
    requisitar(g, (g.cimentacion(3), "MAT-CEM", "3060.104", kilo))  # -0.00004

    html = _paso_4(client, g, [g.cimentacion(3)], cemento)

    assert _en_cada_unidad(html, cemento) == {"bulto": "0", "kilo": "0", "caja": "0"}
    assert _barras(html, cemento) == {
        "bulto": D("-0.00004"),
        "kilo": D("-0.002"),
        "caja": D("-0.0000057143"),
    }
    assert _valor_de_la_barra(html, cemento) == D("-0.00004")


def test_en_una_unidad_de_compra_el_equivalente_en_opus_es_lo_que_se_lee(
    client, g, cemento, kilo, caja
):
    requisitar(g, (g.cimentacion(3), "MAT-CEM", "3060.104", kilo))  # -0.00004

    html = _paso_4(client, g, [g.cimentacion(3)], cemento)

    # El que el selector pone bajo la cifra al elegir una de compra; hoy «= -0 bulto de Opus».
    (en_unidades,) = capturas(_bloque(html, cemento))
    assert {u["nombre"]: u["opus"] for u in en_unidades} == {
        "bulto": "",
        "kilo": "= 0 bulto de Opus",
        "caja": "= 0 bulto de Opus",
    }
    # El aviso de rebasar lo por requisitar dice el mismo equivalente; hoy «= -0 bulto de Opus».
    assert {u["nombre"]: u["aviso-de-motivo"] for u in en_unidades} == {
        "bulto": "Te pasas por {exceso} bulto: pides {pides} y quedan 0. Escribe el motivo.",
        "kilo": "Te pasas por {exceso} kilo: pides {pides} y quedan 0 kilo = 0 bulto de Opus. "
        "Escribe el motivo.",
        "caja": "Te pasas por {exceso} caja: pides {pides} y quedan 0 caja = 0 bulto de Opus. "
        "Escribe el motivo.",
    }


def test_en_cada_unidad_un_rebase_que_casi_anula_el_saldo_de_otro_lote_se_lee_0(
    client, g, cemento, kilo, caja
):
    # 300.0015 kilo son 6.00003 bulto: -2.00003 en Muros del Edificio 1; a los del 2 les quedan 2.
    requisitar(g, (g.muros(1), "MAT-CEM", "300.0015", kilo), (g.muros(2), "MAT-CEM", "2"))

    html = _paso_4(client, g, [g.muros(1), g.muros(2)], cemento)

    # Las sumas dan -0.0015 kilo y -0.0000186 caja; hoy «-0 bulto», «-0.0015 kilo» y «-0 caja».
    assert _arriba(html, cemento) == ("0 bulto", True)
    assert _en_cada_unidad(html, cemento) == {"bulto": "0", "kilo": "0", "caja": "0"}


def test_en_una_unidad_de_compra_lo_rebasado_en_un_lote_resta_como_hoy(client, g, cemento, kilo):
    requisitar(g, (g.muros(1), "MAT-CEM", "6"))  # -2; a los del Edificio 2 les quedan 4

    html = _paso_4(client, g, [g.muros(1), g.muros(2)], cemento)

    assert _en_cada_unidad(html, cemento) == {"bulto": "2", "kilo": "100"}


# Criterio 3: el bloque «Saldo de la obra» y su aviso usan el umbral de 0.0001.


@pytest.mark.parametrize(
    ("previas_", "de_la_obra"),
    [
        # Quedan 0.00004 en la obra (hoy «0 bulto», sin color ni aviso).
        ("195.60608", ("0 bulto", True, True)),
        # Borde: queda 0.0001.
        ("195.60602", ("0.0001 bulto", False, False)),
        # -0.00004 (hoy «-0 bulto»).
        ("195.60616", ("0 bulto", True, True)),
        # Control.
        ("194", ("1.6061 bulto", False, False)),
    ],
)
def test_el_saldo_de_la_obra_del_paso_4_y_su_aviso_usan_el_umbral_de_0_0001(
    client, g, cemento, previas_, de_la_obra
):
    _compra_previa(g, previas_)  # sin partida

    html = _paso_4(client, g, [g.muros(1)], cemento)

    assert _saldo_de_la_obra(html, cemento) == de_la_obra
    leyenda = texto(elemento(_bloque(html, cemento), "[data-leyenda-de-la-obra]"))
    assert leyenda == f"{de_la_obra[0]} de 195.6061 de toda la obra"
    # Arriba, lo de Muros del Edificio 1: las compras previas sin partida no lo descuentan.
    assert _arriba(html, cemento) == ("4 bulto", False)


# Criterio 4: el «Máx», el reparto y el motivo no cambian.


def test_con_0_00004_en_la_cimentacion_el_max_y_el_motivo_no_cambian(client, g, cemento, kilo):
    requisitar(g, (g.cimentacion(1), "MAT-CEM", "61.202"))  # quedan 0.00004
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _url_del_paso_4(borrador, [g.cimentacion(1)], cemento)

    assert _maximos(client.get(url).text, cemento) == {"bulto": "0", "kilo": "0.002"}
    # En bulto no hay «Máx»: 0.0001 pide motivo, como hoy.
    en_bulto = {f"cantidad-{cemento.pk}": "0.0001", f"unidad-{cemento.pk}": ""}
    assert _pide_motivo(client.post(url, en_bulto), cemento)
    # Control: en kilo, 0.002 se agrega sin motivo, como hoy.
    en_kilo = {f"cantidad-{cemento.pk}": "0.002", f"unidad-{cemento.pk}": kilo.pk}
    assert not _pide_motivo(client.post(url, en_kilo), cemento)
    renglon = borrador.renglones.get()
    assert (renglon.cantidad.normalize(), renglon.unidad, renglon.motivo_de_exceso) == (
        D("0.002"),
        "kilo",
        "",
    )
