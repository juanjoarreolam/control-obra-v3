"""La partida que una versión de Opus deja vigente y sin lote, con avance en su lote de antes
(ADR 0005: la versión no se bloquea por lo que rompe). La hoja de ese lote y las pantallas de sus
partidas abren, con ella en solo lectura, y «en todos los lotes» la pone en su propio grupo."""

import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from avance import capturas, reglas
from avance.tests.utiles import (
    barda_y_losa_en_el_edificio_1,
    el_maistro,
    publicar_la_version_de_barda_y_losa,
)
from compras.tests.utiles import arboleda
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.models import PartidaDeControl
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    arriba_de_los_lotes,
    con_el_firme_en_su_edificio,
    con_etiqueta,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto, foto_de_avance

pytestmark = pytest.mark.django_db


def _sube_la_cimentacion_del_1(g, archivos_en_memoria):
    """Cimentación del Edificio 1 al 50 % y Muros del 1 al 25 %, y una versión que sube esa
    Cimentación arriba del nivel de lotificación: `g.fuera` y `g.de_antes`, su lote de antes;
    `g.otra`, Muros del 1, que sigue en él."""
    cimentacion, muros = g.cimentacion(1), g.muros(1)
    maistro = el_maistro(g.obra)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [cimentacion], 50, maistro=maistro)
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=maistro)
    g.de_antes = cimentacion.lote
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))
    g.fuera = PartidaDeControl.objects.get(pk=cimentacion.pk)
    assert g.fuera.lote is None
    g.otra = muros
    return g


@pytest.fixture
def g(archivos_en_memoria):
    """Arboleda con la Cimentación del Edificio 1 fuera de los lotes (`_sube_la_cimentacion_del_1`)
    y sus réplicas en los otros dos."""
    return _sube_la_cimentacion_del_1(arboleda(), archivos_en_memoria)


def _html(respuesta) -> str:
    assert respuesta.status_code == 200
    return respuesta.content.decode()


def _hoja_de_antes(g) -> str:
    return reverse("avance:lote", args=[g.presupuesto.pk, g.de_antes.pk])


def _en_todos_los_lotes(g) -> str:
    return reverse("avance:posicion", args=[g.fuera.pk])


def test_la_hoja_del_lote_rotula_en_solo_lectura_la_que_quedo_fuera_con_su_paso(client, g):
    client.force_login(g.residente)

    html = _html(client.get(_hoja_de_antes(g)))

    fila = elemento(html, f"[data-renglon={g.fuera.pk}]")
    assert "Ahora fuera de los lotes" in fila
    assert ">50 %<" in elemento(fila, "[data-paso]")
    assert 'name="partida"' not in fila
    assert 'name="tocar"' not in fila
    # Control: la otra del lote, con su paso, se captura.
    otra = elemento(html, f"[data-renglon={g.otra.pk}]")
    assert ">25 %<" in elemento(otra, "[data-paso]")
    assert 'name="partida"' in otra
    assert 'name="tocar"' in otra
    assert "fuera de los lotes" not in otra


def test_las_demas_del_lote_se_capturan_desde_la_hoja_y_la_que_quedo_fuera_no(
    client, g, archivos_en_memoria
):
    client.force_login(g.residente)

    def mandar(partida):
        return client.post(
            _hoja_de_antes(g),
            {
                "partida": [partida.pk],
                "paso": 75,
                "foto": [foto_de_avance(archivos_en_memoria, g.obra)],
                "maistro": el_maistro(g.obra).pk,
                "mandar": 1,
            },
        )

    rechazo = elemento(_html(mandar(g.fuera)), "[data-rechazo]")
    capturada = mandar(g.otra)

    assert "Marca al menos una partida" in rechazo
    assert capturada.status_code == 302
    pasos = capturas.pasos([(g.otra, g.de_antes), (g.fuera, g.de_antes)])
    assert pasos[(g.otra.pk, g.de_antes.pk)] == 75
    assert pasos[(g.fuera.pk, g.de_antes.pk)] == 50


def test_la_pantalla_de_otra_partida_de_ese_lote_abre_con_su_captura(client, g):
    client.force_login(g.residente)

    html = _html(client.get(reverse("avance:partida", args=[g.otra.pk])))

    assert ">25 %" in elemento(html, "[data-paso-de-hoy]")
    assert 'name="paso"' in elemento(html, "[data-captura-de-avance]")
    assert "data-solo-lectura" not in html


def test_la_pantalla_de_la_que_quedo_fuera_en_su_lote_de_antes_es_de_solo_lectura(client, g):
    client.force_login(g.residente)

    html = _html(client.get(reverse("avance:partida", args=[g.fuera.pk]), {"lote": g.de_antes.pk}))

    assert "Ahora fuera de los lotes" in elemento(html, "[data-solo-lectura]")
    assert ">50 %" in elemento(html, "[data-paso-de-hoy]")
    assert 'name="paso"' not in html


def _bajo_su_nombre(html: str) -> list[str]:
    """Lo que el título de la pantalla de la partida dice bajo su nombre, pieza por pieza (el
    estilo las separa con « · »)."""
    return re.findall(r"<span[^>]*>(.*?)</span>", elemento(html, "[data-bajo-su-nombre]"), re.S)


def _de_la_partida(client, partida, lote=None) -> str:
    consulta = {} if lote is None else {"lote": lote.pk}
    return _html(client.get(reverse("avance:partida", args=[partida.pk]), consulta))


def test_el_titulo_de_la_que_quedo_fuera_dice_su_lote_de_antes_sin_rotulo(client, g):
    """Sin etiqueta, ni «Sin área» (el rótulo de urbanización) ni «Todo el edificio»: no está en
    el edificio (decisión D1 de la tarjeta 17 de la spec #808)."""
    client.force_login(g.residente)

    html = _de_la_partida(client, g.fuera, g.de_antes)

    assert _bajo_su_nombre(html) == ["Entrega de Edificio 1", g.presupuesto.nombre]
    titulo = elemento(html, "[data-bajo-su-nombre]")
    assert "Sin área" not in titulo
    assert "Todo el edificio" not in titulo
    assert "<span></span>" not in titulo
    assert texto(elemento(html, "[data-solo-lectura]")) == (
        "Ahora fuera de los lotes: su avance se ve, pero no se captura."
    )


def test_con_etiqueta_el_titulo_de_la_que_quedo_fuera_la_dice_antes_del_lote(client, g):
    con_etiqueta(g.fuera, "PB")
    client.force_login(g.residente)

    html = _de_la_partida(client, g.fuera, g.de_antes)

    assert _bajo_su_nombre(html) == ["PB", "Entrega de Edificio 1", g.presupuesto.nombre]


def test_el_titulo_de_otra_del_lote_dice_el_rotulo_de_todo_el_edificio(client, g):
    """Control: «Muros» del Edificio 1, en su lote."""
    client.force_login(g.residente)

    html = _de_la_partida(client, g.otra)

    assert _bajo_su_nombre(html) == [
        "Todo el edificio",
        "Entrega de Edificio 1",
        g.presupuesto.nombre,
    ]


def test_en_urbanizacion_el_titulo_dice_su_area_o_solo_el_presupuesto(client):
    """Control: sin lotes, lo sin etiqueta no dice «Sin área» bajo su nombre, como hoy."""
    g = arboleda(nivel_de_lotificacion=None)
    partida = vigente.partidas(g.presupuesto)[0]
    con_etiqueta(partida, "")
    client.force_login(g.residente)

    sin_etiqueta = _de_la_partida(client, partida)
    con_etiqueta(partida, "Área 1")
    con_area = _de_la_partida(client, partida)

    assert _bajo_su_nombre(sin_etiqueta) == [g.presupuesto.nombre]
    assert "Sin área" not in sin_etiqueta
    assert _bajo_su_nombre(con_area) == ["Área 1", g.presupuesto.nombre]


def test_capturarla_en_su_lote_de_antes_se_rechaza_y_dice_que_quedo_fuera(g):
    otro_lote = next(lote for lote in vigente.lotes(g.presupuesto) if lote.pk != g.de_antes.pk)

    with pytest.raises(capturas.CapturaRechazada) as fuera:
        capturas.capturar(g.residente, g.obra, [(g.fuera, g.de_antes)], 75)
    with pytest.raises(capturas.CapturaRechazada) as en_otro:
        capturas.capturar(g.residente, g.obra, [(g.otra, otro_lote)], 75)

    assert str(fuera.value) == (
        "«Cimentación» ahora está fuera de los lotes: su avance se ve, pero no se captura."
    )
    # Control: la que de verdad es de otro lote sigue diciendo cuál.
    assert str(en_otro.value) == "«Muros» ya es de otro lote: Entrega de Edificio 1. Captura ahí."


def test_un_post_a_su_pantalla_en_el_lote_de_antes_no_captura_y_la_pantalla_abre(
    client, g, archivos_en_memoria
):
    """El formulario no sale, pero nada impide teclear el POST."""
    client.force_login(g.residente)
    url = reverse("avance:partida", args=[g.fuera.pk]) + f"?lote={g.de_antes.pk}"

    html = _html(
        client.post(
            url,
            {
                "paso": 75,
                "foto": [foto_de_avance(archivos_en_memoria, g.obra)],
                "maistro": el_maistro(g.obra).pk,
            },
        )
    )

    assert "Ahora fuera de los lotes" in elemento(html, "[data-solo-lectura]")
    assert ">50 %" in elemento(html, "[data-paso-de-hoy]")
    assert capturas.pasos([(g.fuera, g.de_antes)])[(g.fuera.pk, g.de_antes.pk)] == 50


@pytest.fixture
def replica_fuera(archivos_en_memoria):
    """Arboleda con la Cimentación del Edificio 2, una réplica, al 50 %, y una versión que la sube
    arriba de los lotes: `g.fuera` y `g.de_antes`, su lote de antes; `g.del_3`, la réplica del
    Edificio 3, que sigue en el suyo. La réplica queda pendiente (enmienda del 2026-11-11 al ADR
    0011, #486)."""
    g = arboleda()
    replica, g.del_3 = g.cimentacion(2), g.cimentacion(3)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [replica], 50, maistro=el_maistro(g.obra)
    )
    g.de_antes = replica.lote
    publicar_sintetico(g.obra, arriba_de_los_lotes(13))
    g.fuera = PartidaDeControl.objects.get(pk=replica.pk)
    assert g.fuera.lote is None
    return g


PENDIENTE = (
    "«Cimentación»: pendiente para control de obra tras la versión nueva del presupuesto. Su "
    "avance se ve, pero no se captura hasta que control de obra la revise."
)


def test_capturar_sin_lote_la_replica_que_quedo_fuera_se_rechaza_como_pendiente(
    replica_fuera, archivos_en_memoria
):
    """Antes se capturaba: su pantalla, tecleada, la guardaba sin lote."""
    g = replica_fuera

    with pytest.raises(capturas.CapturaRechazada) as rechazo:
        capturar_con_foto(
            archivos_en_memoria, g.residente, g.obra, [g.fuera], 75, maistro=el_maistro(g.obra)
        )
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.del_3], 75, maistro=el_maistro(g.obra)
    )

    assert str(rechazo.value) == PENDIENTE
    assert capturas.pasos([(g.fuera, None)])[(g.fuera.pk, None)] == 0
    # Control: la réplica del 3, en su lote, se captura.
    assert capturas.pasos([g.del_3])[(g.del_3.pk, g.del_3.lote_id)] == 75


def test_lo_capturado_en_su_lote_de_antes_se_conserva_y_se_ve(client, replica_fuera):
    g = replica_fuera
    client.force_login(g.residente)

    html = _html(client.get(_hoja_de_antes(g)))

    fila = elemento(html, f"[data-renglon={g.fuera.pk}]")
    assert "Ahora fuera de los lotes" in fila
    assert ">50 %<" in elemento(fila, "[data-paso]")
    assert 'name="tocar"' not in fila
    assert capturas.pasos([(g.fuera, g.de_antes)])[(g.fuera.pk, g.de_antes.pk)] == 50
    # Control: los Muros del mismo lote sí se capturan desde la hoja.
    assert 'name="tocar"' in elemento(html, f"[data-renglon={g.muros(2).pk}]")


def test_la_version_que_la_regresa_a_su_lote_la_vuelve_a_capturar(
    replica_fuera, archivos_en_memoria
):
    g = replica_fuera

    publicar_sintetico(g.obra)
    de_vuelta = PartidaDeControl.objects.get(pk=g.fuera.pk)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [de_vuelta], 75, maistro=el_maistro(g.obra)
    )

    assert de_vuelta.lote == g.de_antes
    assert vigente.pendientes([de_vuelta]) == set()
    assert capturas.pasos([de_vuelta])[(de_vuelta.pk, g.de_antes.pk)] == 75


def test_la_hoja_del_lote_retirado_rotula_la_que_quedo_fuera(client, archivos_en_memoria):
    """Opus sube el Edificio 3 arriba del nivel de lotificación: su lote se retira y su Firme, que
    cuelga directo de él, sigue vigente y sin lote."""
    g = arboleda(contenido=con_el_firme_en_su_edificio(), con_partidas=False)
    firme = renglon_de_opus(g.presupuesto, 34)
    control = get_user_model().objects.get(username="control")
    partidas.elegir(control, g.presupuesto, [firme], etiquetas={firme: "PB"})
    antes = partida_de_opus(34)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [antes], 50, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, con_el_firme_en_su_edificio(edificio_3_arriba=True))
    assert partida_de_opus(34).lote is None
    client.force_login(g.residente)

    html = _html(client.get(reverse("avance:lote", args=[g.presupuesto.pk, antes.lote_id])))

    assert "Lote retirado" in elemento(html, "[data-lote-retirado]")
    fila = elemento(html, f"[data-renglon={antes.pk}]")
    assert "Ahora fuera de los lotes" in fila
    assert ">50 %<" in elemento(fila, "[data-paso]")
    assert 'name="tocar"' not in fila


@pytest.fixture
def clasificado(g):
    """El Edificio 2 en una manzana y una etapa; el 3 sin ellas (`g.edificio_3`). La posición tiene
    una réplica en cada uno y, antes que ellas en el árbol, la que quedó fuera."""
    lotes = {lote.nombre: lote for lote in vigente.lotes(g.presupuesto)}
    ficha_del_lote.cambiar(
        lotes["Entrega de Edificio 2"],
        manzana=ficha_del_lote.nueva_manzana(g.obra, "Manzana 7"),
        etapa=ficha_del_lote.nueva_etapa(g.obra, "Primera etapa"),
    )
    g.edificio_3 = lotes["Entrega de Edificio 3"]
    return g


def _grupos(html: str) -> list[str]:
    return re.findall(r'data-grupo="([^"]*)"', html)


@pytest.mark.parametrize(
    ("agrupar", "grupos"),
    [
        ("etapa", ["Primera etapa", "Sin etapa", "Fuera de los lotes"]),
        ("manzana", ["Manzana 7", "Sin manzana", "Fuera de los lotes"]),
    ],
)
def test_en_todos_los_lotes_la_que_quedo_fuera_va_en_su_grupo_al_final(
    client, clasificado, agrupar, grupos
):
    g = clasificado
    client.force_login(g.residente)

    html = _html(client.get(_en_todos_los_lotes(g), {"agrupar": agrupar}))

    assert _grupos(html) == grupos
    (fila,) = elementos(elemento(html, '[data-grupo="Fuera de los lotes"]'), "[data-sin-lote]")
    assert "Cimentación" in fila
    assert "Fuera de los lotes" in elemento(fila, "[data-clasificacion]")
    # Sin cifra ni barra: su avance se quedó en el lote de antes.
    assert "%" not in fila
    assert "<meter" not in fila
    assert fila.count("<td") == 3  # alineada con las columnas de los lotes
    # Control: el lote sin ficha va en el suyo: no es lo mismo que no tener lote. Lleva su paso.
    sin_ficha = elemento(html, f'[data-grupo="{grupos[1]}"]')
    assert re.findall(r'data-lote="(\d+)"', sin_ficha) == [str(g.edificio_3.pk)]
    assert "data-sin-lote" not in sin_ficha
    replica = elemento(sin_ficha, f"[data-lote={g.edificio_3.pk}]")
    assert ">0 %<" in replica
    assert "<meter" in replica


def test_con_la_que_quedo_fuera_primero_la_pantalla_sigue_siendo_de_lotes(client, clasificado):
    """La primera fila no tiene lote y el presupuesto sí: el «Agrupar por» y la columna de la
    manzana y la etapa siguen saliendo."""
    g = clasificado
    client.force_login(g.residente)

    html = _html(client.get(_en_todos_los_lotes(g), {"agrupar": "ninguno"}))

    assert _grupos(html) == []
    assert 'name="agrupar"' in elemento(html, "[data-agrupar-lotes]")
    assert "Manzana y etapa" in elemento(html, "[data-columna-de-clasificacion]")
    plana = elemento(html, "[data-lotes]")
    assert "Fuera de los lotes" in elemento(
        elemento(plana, "[data-sin-lote]"), "[data-clasificacion]"
    )
    assert len(re.findall(r'data-lote="\d+"', plana)) == 2  # sus réplicas en los otros edificios


def test_la_que_quedo_fuera_no_liga_a_su_captura_desde_todos_los_lotes(client, clasificado):
    """Capturarla sin lote no es de este ticket: la pantalla no abre esa puerta."""
    g = clasificado
    client.force_login(g.residente)

    html = _html(client.get(_en_todos_los_lotes(g)))

    fuera = elemento(html, "[data-sin-lote]")
    assert "href" not in fuera
    # Control: las filas de los lotes sí ligan a su partida.
    (edificio_2,) = elementos(html, '[data-grupo="Primera etapa"]')
    assert "/avance/partida/" in edificio_2


def test_el_encabezado_no_cuenta_como_lote_la_que_quedo_fuera(client, clasificado):
    g = clasificado
    client.force_login(g.residente)

    html = _html(client.get(_en_todos_los_lotes(g), {"agrupar": "ninguno"}))

    assert ">2 lotes<" in elemento(html, "[data-cuantos-lotes]")
    # Control: la pantalla sí trae las tres filas, las dos réplicas y la que quedó fuera.
    plana = elemento(html, "[data-lotes]")
    assert len(re.findall(r'data-lote="\d+"', plana)) == 2
    assert len(elementos(plana, "[data-sin-lote]")) == 1


def test_en_todos_los_lotes_la_que_quedo_fuera_no_cuenta_en_el_porcentaje(
    client, g, archivos_en_memoria
):
    """Tres réplicas de igual importe: la que quedó fuera, una al 100 % y otra en 0. Con ella en la
    división, el encabezado y la lista decían 33.3 %."""
    al_100, en_0 = partida_de_opus(13), partida_de_opus(33)  # la Cimentación del Edificio 2 y del 3
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [al_100], 100, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)

    html = _html(client.get(_en_todos_los_lotes(g), {"agrupar": "etapa"}))
    lista = _html(client.get(reverse("avance:posiciones", args=[g.presupuesto.pk])))

    assert ">50 %<" in elemento(html, "[data-avance-de-la-posicion]")
    assert ">2 lotes<" in elemento(html, "[data-cuantos-lotes]")
    fila = elemento(lista, f"[data-posicion={g.fuera.pk}]")
    assert ">50 %<" in fila
    assert "1 de 2 lotes al 100 %" in fila
    assert "Fuera de los lotes" not in fila
    # Su fila y su grupo no llevan cifra ni barra: no tienen de qué.
    grupo = elemento(html, '[data-grupo="Fuera de los lotes"]')
    assert "%" not in grupo
    assert "<meter" not in grupo
    assert "data-avance-del-grupo" not in grupo
    # Control: cada réplica dice su paso, y su grupo, su %.
    assert ">100 %<" in elemento(html, f"[data-lote={al_100.lote_id}]")
    assert ">0 %<" in elemento(html, f"[data-lote={en_0.lote_id}]")
    assert ">50 %<" in elemento(
        elemento(html, '[data-grupo="Sin etapa"]'), "[data-avance-del-grupo]"
    )


@pytest.fixture
def sola(archivos_en_memoria):
    """Como `g`, pero control le quitó antes sus réplicas: `g.fuera` es lo único de su posición.
    Muros sigue en sus tres lotes."""
    g = arboleda()
    control = get_user_model().objects.get(username="control")
    partidas.quitar(control, partida_de_opus(13))
    partidas.quitar(control, partida_de_opus(33))
    return _sube_la_cimentacion_del_1(g, archivos_en_memoria)


def test_en_la_lista_la_posicion_que_solo_tiene_la_de_fuera_lo_dice_sin_cifra_ni_barra(
    client, sola
):
    """Se leía «0 de 0 lotes al 100 % sin importe»: la partida sí tiene importe, lo que no tiene es
    lote."""
    g = sola
    client.force_login(g.residente)

    lista = _html(client.get(reverse("avance:posiciones", args=[g.presupuesto.pk])))

    fila = elemento(lista, f"[data-posicion={g.fuera.pk}]")
    assert "Cimentación" in fila
    assert fila.count("Fuera de los lotes") == 1
    assert "lotes al 100" not in fila
    assert "sin importe" not in fila
    assert "%" not in fila
    assert "<meter" not in fila
    # Control: Muros, en la misma lista, dice su cifra y lleva su barra.
    muros = elemento(lista, f"[data-posicion={g.otra.pk}]")
    assert "0 de 3 lotes al 100 %" in muros
    assert ">8.3 %<" in muros  # (25 + 0 + 0) / 3
    assert "<meter" in muros
    assert "Fuera de los lotes" not in muros


def test_el_encabezado_de_la_posicion_que_solo_tiene_la_de_fuera_lo_dice_una_vez_sin_cifra(
    client, sola
):
    """Se leía «sin importe | 0 lotes»."""
    g = sola
    client.force_login(g.residente)

    html = _html(client.get(_en_todos_los_lotes(g)))
    de_muros = _html(client.get(reverse("avance:posicion", args=[g.otra.pk])))

    cuantos = elemento(html, "[data-cuantos-lotes]")
    assert "Fuera de los lotes" in cuantos
    assert "Fuera de los lotes" in elemento(html, "[data-avance-de-la-posicion]")
    assert cuantos == elemento(html, "[data-avance-de-la-posicion]")  # no lo repite
    assert "sin importe" not in html
    assert "0 lotes" not in html
    assert "ponderado por el importe" not in html
    # Control: el encabezado de Muros sigue diciendo su cifra y sus lotes.
    assert ">8.3 %<" in elemento(de_muros, "[data-avance-de-la-posicion]")
    assert ">3 lotes<" in elemento(de_muros, "[data-cuantos-lotes]")
    assert "ponderado por el importe" in de_muros


def _con_la_cimentacion_en_cero() -> bytes:
    """El sintético con el Firme de las tres Cimentaciones en cero: la partida está en sus tres
    lotes y no tiene importe con qué ponderar."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid in (14, 24, 34):
            renglon.update(Cantidad=D(0), PrecioUnitario=D(0), Total=D(0))
        if rid in (13, 23, 33):
            renglon["Total"] = D(0)
        if rid in (10, 20, 30):
            renglon["Total"] = D("4536.00")
        if rid in (1, 2, 3):
            renglon["Total"] = D("13608.00")
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D("13608.00")}
    return archivo_sintetico(renglones=renglones, proyecto=proyecto)


def test_una_posicion_de_verdad_sin_importe_sigue_diciendolo(client):
    """Control de las que dicen «Fuera de los lotes»: esta tiene sus lotes, y su importe es cero."""
    g = arboleda(contenido=_con_la_cimentacion_en_cero())
    cimentacion = g.cimentacion(1)
    client.force_login(g.residente)

    lista = _html(client.get(reverse("avance:posiciones", args=[g.presupuesto.pk])))
    html = _html(client.get(reverse("avance:posicion", args=[cimentacion.pk])))

    fila = elemento(lista, f"[data-posicion={cimentacion.pk}]")
    assert "sin importe" in fila
    assert "0 de 3 lotes al 100 %" in fila
    assert "<meter" not in fila
    assert "sin importe" in elemento(html, "[data-avance-de-la-posicion]")
    assert ">3 lotes<" in elemento(html, "[data-cuantos-lotes]")
    assert "ponderado por el importe" in html
    assert "Fuera de los lotes" not in lista
    assert "Fuera de los lotes" not in html
    # Control: Muros, en la misma lista, sí tiene con qué ponderar.
    muros = elemento(lista, f"[data-posicion={g.muros(1).pk}]")
    assert ">0 %<" in muros
    assert "<meter" in muros


def test_una_posicion_sin_nada_fuera_da_la_misma_cifra_que_antes(client, g, archivos_en_memoria):
    """Control de la anterior: Muros tiene sus tres réplicas en sus lotes y todas cuentan."""
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(2)], 75, maistro=el_maistro(g.obra)
    )
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(3)], 50, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)

    html = _html(client.get(reverse("avance:posicion", args=[g.otra.pk])))
    lista = _html(client.get(reverse("avance:posiciones", args=[g.presupuesto.pk])))

    assert ">50 %<" in elemento(html, "[data-avance-de-la-posicion]")  # (25 + 75 + 50) / 3
    fila = elemento(lista, f"[data-posicion={g.otra.pk}]")
    assert ">50 %<" in fila
    assert "0 de 3 lotes al 100 %" in fila


def _solo_la_cimentacion_del_1() -> bytes:
    """El sintético tras dejar en Opus solo la Cimentación del Edificio 1, con su concepto, arriba
    del nivel de los lotes: los tres edificios desaparecen y sus lotes se retiran todos."""
    importe = D("13360.80")
    renglones = [
        r for r in opus_sintetico.renglones() if r["RenglonDePresupuestoId"] in (1, 2, 23, 24)
    ]
    for renglon in renglones:
        rid = renglon["RenglonDePresupuestoId"]
        if rid in (1, 2):
            renglon["Total"] = importe
        if rid == 23:
            renglon.update(RenglonPadreId=2, Indice=0, Nivel=1)
        if rid == 24:
            renglon["Nivel"] = 2
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": importe}
    return archivo_sintetico(renglones=renglones, proyecto=proyecto)


def test_con_todos_los_lotes_retirados_sigue_rotulada_fuera_y_sin_liga(client, g):
    """El presupuesto sigue teniendo lotificación aunque hoy no le quede ningún lote: la fila no
    es de un presupuesto sin lotes."""
    publicar_sintetico(g.obra, _solo_la_cimentacion_del_1())
    assert vigente.lotes(g.presupuesto) == []
    client.force_login(g.residente)

    plana = _html(client.get(_en_todos_los_lotes(g), {"agrupar": "ninguno"}))
    agrupada = _html(client.get(_en_todos_los_lotes(g), {"agrupar": "etapa"}))

    fuera = elemento(plana, "[data-sin-lote]")
    assert "Cimentación" in fuera
    assert "Fuera de los lotes" in elemento(fuera, "[data-clasificacion]")
    assert "href" not in fuera
    assert "%" not in fuera
    assert "Manzana y etapa" in elemento(plana, "[data-columna-de-clasificacion]")
    assert "Fuera de los lotes" in elemento(plana, "[data-cuantos-lotes]")
    assert "0 lotes" not in plana
    assert _grupos(agrupada) == ["Fuera de los lotes"]
    assert "data-avance-del-grupo" not in agrupada


def test_en_un_presupuesto_sin_lotes_la_partida_no_esta_fuera_de_ellos(client):
    """Tampoco trae lote, pero no porque una versión se lo quitara: liga a su pantalla, sin rótulo
    ni columna de manzana y etapa, y el encabezado cuenta su fila."""
    g = arboleda(nivel_de_lotificacion=None)
    partida = vigente.partidas(g.presupuesto)[0]
    client.force_login(g.residente)

    html = _html(client.get(reverse("avance:posicion", args=[partida.pk])))

    assert reverse("avance:partida", args=[partida.pk]) in elemento(html, "[data-lotes]")
    assert ">0 %<" in elemento(html, "[data-lotes]")  # su fila dice su paso
    assert "<meter" in elemento(html, "[data-lotes]")
    assert ">1 lote<" in elemento(html, "[data-cuantos-lotes]")
    assert "data-sin-lote" not in html
    assert "Fuera de los lotes" not in html
    assert "Manzana y etapa" not in html


# Dónde está hoy la partida que una versión sacó del lote (#853). Caso base: en «Entrega de
# Edificio 1», «Cimentación», «Muros», «Barda» y «Losa»; la versión pasa «Muros» a «Entrega de
# Edificio 2», deja «Cimentación» fuera de los lotes y quita «Barda»; «Losa» se queda.


@pytest.fixture
def barda_y_losa():
    """El caso base antes de la versión (`avance.tests.utiles.barda_y_losa_en_el_edificio_1`):
    `g.e1` y `g.e2`, los lotes, y las cuatro partidas del Edificio 1. `_la_version(g)` la
    publica."""
    return barda_y_losa_en_el_edificio_1()


def _la_version(g) -> list[PartidaDeControl]:
    """Publica la versión del caso base y devuelve las cuatro partidas releídas: Muros,
    Cimentación, Barda y Losa."""
    publicar_la_version_de_barda_y_losa(g)
    return [g.muros_1, g.cimentacion_1, g.barda, g.losa]


def test_las_reglas_distinguen_la_movida_con_su_lote_de_hoy_de_la_que_quedo_fuera(barda_y_losa):
    g = barda_y_losa
    muros, cimentacion, barda, losa = _la_version(g)

    pares = [(p, g.e1.pk) for p in (muros, cimentacion, barda, losa)]
    motivos = reglas.por_que_no(g.obra, pares)

    assert [motivos[par] for par in pares] == [
        reglas.NoSeCaptura.EN_OTRO_LOTE,
        reglas.NoSeCaptura.FUERA_DE_LOS_LOTES,
        reglas.NoSeCaptura.PARTIDA_RETIRADA,
        None,
    ]
    assert reglas.donde_esta_hoy(motivos[pares[0]], muros) == "ahora en Entrega de Edificio 2"
    assert reglas.donde_esta_hoy(motivos[pares[1]], cimentacion) == "ahora fuera de los lotes"
    # Control: la retirada y la que se captura no dicen dónde están.
    assert reglas.donde_esta_hoy(motivos[pares[2]], barda) is None
    assert reglas.donde_esta_hoy(motivos[pares[3]], losa) is None


def test_la_hoja_de_avance_dice_donde_esta_hoy_cada_una(client, barda_y_losa, archivos_en_memoria):
    g = barda_y_losa
    capturar_con_foto(
        archivos_en_memoria,
        g.residente,
        g.obra,
        [g.muros_1, g.cimentacion_1, g.barda],
        25,
        maistro=el_maistro(g.obra),
    )
    muros, cimentacion, barda, losa = _la_version(g)
    client.force_login(g.residente)

    html = _html(client.get(reverse("avance:lote", args=[g.presupuesto.pk, g.e1.pk])))

    def fila(partida) -> str:
        return texto(elemento(html, f"[data-renglon={partida.pk}]"))

    assert "Ahora en Entrega de Edificio 2: su avance se ve, pero no se captura." in fila(muros)
    assert "Ahora fuera de los lotes: su avance se ve, pero no se captura." in fila(cimentacion)
    assert "Retirada: su avance se ve, pero no se captura." in fila(barda)
    # Control: la que se queda se captura y no lleva rótulo.
    assert 'name="tocar"' in elemento(html, f"[data-renglon={losa.pk}]")
    assert "Ahora" not in fila(losa)


def test_capturar_la_movida_o_la_de_fuera_en_su_lote_viejo_dice_donde_esta_hoy(
    barda_y_losa, archivos_en_memoria
):
    g = barda_y_losa
    muros, cimentacion, _, losa = _la_version(g)
    chuy = el_maistro(g.obra)

    with pytest.raises(capturas.CapturaRechazada) as movida:
        capturas.capturar(g.residente, g.obra, [(muros, g.e1)], 75, maistro=chuy)
    with pytest.raises(capturas.CapturaRechazada) as fuera:
        capturas.capturar(g.residente, g.obra, [(cimentacion, g.e1)], 75, maistro=chuy)

    assert str(movida.value) == "«Muros» ya es de otro lote: Entrega de Edificio 2. Captura ahí."
    assert str(fuera.value) == (
        "«Cimentación» ahora está fuera de los lotes: su avance se ve, pero no se captura."
    )
    # Control: la que se queda se captura en su lote.
    capturar_con_foto(archivos_en_memoria, g.residente, g.obra, [(losa, g.e1)], 25, maistro=chuy)
    assert capturas.pasos([(losa, g.e1)])[(losa.pk, g.e1.pk)] == 25
