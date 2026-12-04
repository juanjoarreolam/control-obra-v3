"""Pantalla del programa de suministros (#216): la semana elegida entre las 5 visibles, cada insumo
con su necesidad, existencia, pedido sin recibir y saldo por requisitar, y su desglose por partida
y lote; filtro por texto. Hoy es el martes 20/10/2026 (`conftest`); en la obra sintética la
explosión de «Muros» en cada lote lleva 4 bulto de cemento gris (MAT-CEM)."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import libro, unidades
from avance.tests.utiles import el_maistro
from compras.tests.utiles import arboleda, requisitar
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import de_los_cuatro_presupuestos
from programa.tests.test_suministros import _pedir
from programa.tests.utiles import programado, programar, semana
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _texto(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _url(g, **parametros) -> str:
    consulta = "&".join(f"{clave}={valor}" for clave, valor in parametros.items())
    return reverse("programa:suministros", args=[g.obra.pk]) + (f"?{consulta}" if consulta else "")


def _filas(respuesta) -> dict[str, object]:
    return {f.insumo.clave: f for f in respuesta.context["filas"]}


def test_dos_lotes_al_50_suman_y_cada_lote_dice_cuanto_pide(client, g):
    uno, dos = g.muros(1), g.muros(2)
    programar(g.residente, g.obra, uno, 1, 50)
    programar(g.residente, g.obra, dos, 1, 50)
    client.force_login(g.residente)

    respuesta = client.get(_url(g))

    cemento = _filas(respuesta)["MAT-CEM"]
    assert cemento.cantidad == D("4")
    assert [c.cantidad for c in cemento.cargos] == [D("2"), D("2")]
    html = respuesta.text
    assert "Programa de suministros" in html and "semana del 26/10/2026" in html
    fila = elemento(html, f"[data-insumo={cemento.insumo.pk}]")
    assert _texto(elemento(fila, "[data-necesidad]")) == "4 bulto"
    (muros,) = elementos(fila, "[data-partida]")
    assert "<details" not in fila  # se ve sin abrir nada
    assert "en 2 lotes" in elemento(muros, "[data-encabezado-de-partida]")
    for lote, partida in zip(elementos(muros, "[data-lote]"), (uno, dos), strict=True):
        assert (
            partida.lote.nombre in lote
            and _texto(elemento(lote, "[data-cantidad-del-lote]")) == "2 bulto"
        )


def test_quitado_lo_programado_al_100_ya_no_se_pide_por_esa_partida(client, g, archivos_en_memoria):
    """Lo que distingue es que las dos actividades se borran: desde que la necesidad parte del
    mayor entre lo programado antes y el avance, el muro al 100 % ya no pide nada, se quite o
    no."""
    muros, otros = g.muros(1), g.muros(2)
    programar(g.residente, g.obra, muros, 1, 50)
    programar(g.residente, g.obra, muros, 2, 100)
    programar(g.residente, g.obra, otros, 2, 50)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 100, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)
    assert programado(muros) == {1: 50, 2: 100}  # control: hay qué quitar

    client.post(
        reverse("programa:lote", args=[g.presupuesto.pk, muros.lote_id]),
        {f"paso-{muros.pk}-{semana(n).isoformat()}": "" for n in (1, 2)},
    )

    assert programado(muros) == {}
    assert programado(otros) == {2: 50}  # control: solo se quitó lo de esos Muros
    respuesta = client.get(_url(g, semana=semana(2).isoformat()))
    piden = {c.partida for fila in respuesta.context["filas"] for c in fila.cargos}
    assert muros not in piden
    assert otros in piden  # control: la semana sí pide por los Muros del Edificio 2


def test_cada_partida_es_un_encabezado_con_su_total_y_sus_lotes_debajo_en_el_orden_del_arbol(
    client, g
):
    # En el árbol, Cimentación va antes que Muros; en la captura (y por pk), Muros primero.
    # Cemento por lote al 100 %: Muros 4, Cimentación 61.20204.
    programar(g.residente, g.obra, g.muros(1), 1, 50)  # 2
    programar(g.residente, g.obra, g.cimentacion(1), 1, 100)  # 61.20204
    programar(g.residente, g.obra, g.muros(2), 1, 100)  # 4
    programar(g.residente, g.obra, g.cimentacion(2), 1, 50)  # 30.60102
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.residente)

    fila = elemento(client.get(_url(g)).text, f"[data-insumo={cemento.pk}]")

    assert _texto(elemento(fila, "[data-necesidad]")) == "97.8031 bulto"
    cimentacion, muros = elementos(fila, "[data-partida]")
    encabezado = elemento(cimentacion, "[data-encabezado-de-partida]")
    assert g.cimentacion(1).nombre in encabezado and "Muros" not in encabezado
    assert "Todo el edificio" in encabezado  # sin nivel: la etiqueta de ubicación
    assert "91.8031 bulto" in encabezado and "en 2 lotes" in encabezado
    encabezado = elemento(muros, "[data-encabezado-de-partida]")
    assert g.muros(1).nombre in encabezado and "6 bulto" in encabezado
    lotes = elementos(cimentacion, "[data-lote]")
    assert [g.cimentacion(n).lote.nombre in lote for n, lote in enumerate(lotes, 1)] == [True] * 2
    assert _texto(elemento(lotes[0], "[data-cantidad-del-lote]")) == "61.202 bulto"
    assert _texto(elemento(lotes[1], "[data-cantidad-del-lote]")) == "30.601 bulto"
    lotes = elementos(muros, "[data-lote]")
    assert _texto(elemento(lotes[0], "[data-cantidad-del-lote]")) == "2 bulto"
    assert _texto(elemento(lotes[1], "[data-cantidad-del-lote]")) == "4 bulto"


def test_junto_a_la_necesidad_van_la_existencia_lo_pedido_sin_recibir_y_el_saldo(client, g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 100)  # cemento: 4
    cemento = g.insumo("MAT-CEM")
    libro.registrar_entrada(
        cemento, unidades.Cantidad(D("2")), costo_unitario=D("1"), origen=g.obra, quien=g.compras
    )
    _pedir(g, cemento, muros, D("3"))  # requisitado y pedido: el saldo de Muros 1 queda en 1
    client.force_login(g.residente)

    fila = elemento(client.get(_url(g)).text, f"[data-insumo={cemento.pk}]")

    assert _texto(elemento(fila, "[data-necesidad]")) == "4 bulto"
    assert "<dt>Existencia</dt><dd>2 bulto</dd>" in fila
    assert "<dt>Pedido sin recibir</dt><dd>3 bulto</dd>" in fila
    assert "<dt>Saldo por requisitar</dt><dd>1 bulto</dd>" in fila


def test_por_omision_es_la_semana_siguiente_y_se_elige_otra_de_las_visibles(client, g):
    programar(g.residente, g.obra, g.muros(1), 3, 50)
    client.force_login(g.residente)

    assert _filas(client.get(_url(g))) == {}
    assert "no pide insumos" in client.get(_url(g)).text
    elegida = client.get(_url(g, semana=semana(3).isoformat()))
    assert elegida.context["semana"].inicio == semana(3)
    assert "MAT-CEM" in _filas(elegida)
    for fuera in (semana(5).isoformat(), "mañana"):  # fuera de las visibles: la siguiente
        assert client.get(_url(g, semana=fuera)).context["semana"].inicio == semana(1)


def test_el_filtro_por_texto_deja_los_insumos_que_coinciden(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 50)
    client.force_login(g.residente)

    assert set(_filas(client.get(_url(g, q="arena")))) == {"MAT-ARE"}
    assert set(_filas(client.get(_url(g, q="eq-rev")))) == {"EQ-REV"}
    nada = client.get(_url(g, q="acero"))
    assert _filas(nada) == {} and "Ningún insumo de esta semana coincide" in nada.text


@pytest.mark.parametrize("clave", ["almacenista", "contabilidad", None])
def test_quien_no_ve_el_programa_no_entra(client, g, clave):
    usuario = crear_usuario(clave or "sin-rol")
    if clave:
        asignar(usuario, clave, g.obra)
    client.force_login(usuario)

    assert client.get(_url(g)).status_code == 403


def test_no_muestra_importes_ni_a_quien_ve_costos(client, g):
    # «Muros» de cada edificio: 4,536.00 en Opus (el cemento, 800.00); «Cimentación»,
    # 13,360.80. Dirección ve costos.
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    programar(g.residente, g.obra, g.cimentacion(1), 1, 100)
    client.force_login(g.direccion)
    renglon = reverse("presupuesto:renglon", args=[g.presupuesto.pk, g.muros(1).renglon_id])
    assert muestra_monto(client.get(renglon), D("4536.00"))

    for quien in (g.direccion, g.compras):
        client.force_login(quien)
        respuesta = client.get(_url(g))
        assert respuesta.status_code == 200
        assert "MAT-CEM" in _filas(respuesta)
        for monto in (D("4536.00"), D("13360.80"), D("800.00")):
            assert not muestra_monto(respuesta, monto), monto
        assert "$" not in respuesta.text


def test_el_programa_semanal_lleva_a_los_suministros(client, g):
    """La liga del menú la vigila la prueba genérica (`config/tests/test_la_navegacion_ofrece_lo_
    que_abre.py`); aquí, el botón del programa."""
    enlace = f'href="{_url(g)}"'
    client.force_login(g.compras)
    programa = client.get(reverse("programa:obra", args=[g.obra.pk])).text
    assert enlace in elemento(programa, "#contenido")  # el botón, no el menú


def _con_cemento(presupuesto):
    """Su primera partida de control en el orden del árbol, que pide cemento gris: la
    Cimentación del primer lote en la vivienda, «Entrega de Edificio 1» en la urbanización."""
    return vigente.partidas(presupuesto)[0]


def test_lo_piden_va_en_el_orden_comun_de_los_presupuestos(client):
    # Dados de alta «Prototipo 10, Accesos, Prototipo 2»: el alfabético diría Accesos primero y
    # el alta, Prototipo 10.
    obra = crear_obra("Los Fresnos")
    control = crear_usuario("control-de-los-fresnos")
    asignar(control, "control-de-obra", obra)
    residente = crear_usuario("residente-de-los-fresnos")
    asignar(residente, "residente", obra)
    publicados = de_los_cuatro_presupuestos(
        obra, "Prototipo 10", "Accesos", "Prototipo 2", control=control
    )
    partidas = {nombre: _con_cemento(p) for nombre, p in publicados.items()}
    programar(residente, obra, partidas["Prototipo 10"], 1, 100)  # 61.20204 bulto
    programar(residente, obra, partidas["Accesos"], 1, 50)  # 32.60102 bulto
    programar(residente, obra, partidas["Prototipo 2"], 1, 50)  # 30.60102 bulto
    client.force_login(residente)

    respuesta = client.get(reverse("programa:suministros", args=[obra.pk]))

    cemento = _filas(respuesta)["MAT-CEM"]
    fila = elemento(respuesta.text, f"[data-insumo={cemento.insumo.pk}]")
    piden = [int(pk) for pk in re.findall(r'<li data-partida="(\d+)"', fila)]
    assert piden == [partidas[n].pk for n in ("Prototipo 2", "Prototipo 10", "Accesos")]
    # El control: la necesidad sigue siendo la suma de las tres.
    assert _texto(elemento(fila, "[data-necesidad]")) == "124.4041 bulto"


# El «Saldo por requisitar» de cada insumo se lee partida por partida, como el paso 3 de «Agregar
# por partida» (`compras.saldo.lectura`, spec #753 A1). En cada lote la Cimentación pide 61.20204
# bulto de cemento y 0.240008 m3 de arena; los Muros, 4 bulto. 1 kilo = 0.02 bulto.


def _saldo(html: str, insumo) -> str:
    fila = elemento(html, f"[data-insumo={insumo.pk}]")
    return texto(elemento(fila, "[data-saldo-por-requisitar]"))


def test_la_cimentacion_pedida_con_su_max_en_dos_lotes_se_lee_0(client, g):
    for n in (1, 2):
        programar(g.residente, g.obra, g.cimentacion(n), 1, 100)
    requisitar(g, (g.cimentacion(1), "MAT-CEM", "61.202"), (g.cimentacion(2), "MAT-CEM", "61.202"))
    client.force_login(g.residente)

    html = client.get(_url(g)).text

    # Hoy «0.0001 bulto».
    assert _saldo(html, g.insumo("MAT-CEM")) == "Saldo por requisitar 0 bulto"
    # Control: la arena, sin pedir.
    assert _saldo(html, g.insumo("MAT-ARE")) == "Saldo por requisitar 0.48 m3"


@pytest.mark.parametrize(
    ("enviado", "se_lee"),
    [
        # 61.20208 bulto: -0.00004 (hoy «-0 bulto»).
        (("3060.104", "kilo"), "Saldo por requisitar 0 bulto"),
        # Borde: queda 0.0001.
        (("61.20194",), "Saldo por requisitar 0.0001 bulto"),
    ],
)
def test_lo_que_queda_en_la_cimentacion_del_edificio_1_a_menos_de_0_0001_se_lee_0(
    client, g, enviado, se_lee
):
    programar(g.residente, g.obra, g.cimentacion(1), 1, 100)
    cantidad, *en = enviado
    if en:
        en = [unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))]
    requisitar(g, (g.cimentacion(1), "MAT-CEM", cantidad, *en))
    client.force_login(g.residente)

    assert _saldo(client.get(_url(g)).text, g.insumo("MAT-CEM")) == se_lee


def test_lo_rebasado_en_un_lote_resta_del_otro_como_hoy(client, g):
    for n in (1, 2):
        programar(g.residente, g.obra, g.muros(n), 1, 100)
    requisitar(g, (g.muros(1), "MAT-CEM", "6"))  # -2
    client.force_login(g.residente)

    assert _saldo(client.get(_url(g)).text, g.insumo("MAT-CEM")) == "Saldo por requisitar 2 bulto"
