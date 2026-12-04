"""La hoja de avance, la captura y el saldo inicial preguntan qué partidas están pendientes antes
del candado de la obra (spec #581, ticket #585; desde #605 cada una pregunta directo por las
suyas): bajo el candado no se arma el árbol ni se pregunta qué está pendiente. Al guardar no se lee
ninguna partida, ni las de un lote (#604); al cerrar el saldo, solo las del saldo guardado. Y dicen
lo mismo que antes: la pendiente, la movida a otro lote y la retirada.

En la obra sintética (`compras.tests.utiles.arboleda`) cada «Entrega de Edificio n» es un lote
con «Cimentación» y «Muros» como partidas de control, en ese orden."""

import datetime

import pytest
from django.urls import reverse

from avance import capturas, saldo_inicial
from avance.saldo_inicial import SaldoRechazado
from avance.tests.utiles import el_maistro
from avance.views import MARCA_Y_ELIGE
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from presupuesto import partidas
from presupuesto.tests.utiles import (
    edificio_4_en_lugar_del_3,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_dentro_de_la_cimentacion,
    publicar_sintetico,
)
from tests.consultas import Conteo, alrededor_del_candado, anotar_consultas, contar, partidas_leidas
from tests.elementos import elemento, texto
from tests.fotos_de_avance import capturar_con_foto, foto_de_avance

pytestmark = pytest.mark.django_db

PENDIENTE_EN_LA_HOJA = "Pendiente para control de obra: su avance se ve, pero no se captura."
PENDIENTE_EN_EL_SALDO = "Pendiente para control de obra: no entra en el saldo inicial."


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def control(g):
    usuario = crear_usuario("control-del-saldo")
    asignar(usuario, "control-de-obra", g.obra)
    return usuario


@pytest.fixture
def despues_del_corte(time_machine):
    """El 20/10/2026, después de la fecha de corte de la obra (01/10/2026)."""
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)


def _hoja(g, lote_pk) -> str:
    return reverse("avance:lote", args=[g.presupuesto.pk, lote_pk])


def _renglon(html, partida) -> str:
    return elemento(html, f"[data-renglon={partida.pk}]")


def _captura(g, archivos_en_memoria, partida, paso) -> dict:
    return {
        "partida": [partida.pk],
        "paso": str(paso),
        "foto": [foto_de_avance(archivos_en_memoria, g.obra)],
        "maistro": el_maistro(g.obra).pk,
        "mandar": "1",
    }


# La hoja de avance


def test_la_hoja_dice_pendiente_sin_casilla_y_rechaza_el_envio_armado_a_mano(
    client, g, archivos_en_memoria
):
    muros = g.muros(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # Muros y su Cimentación, del 1
    client.force_login(g.residente)
    url = _hoja(g, muros.lote_id)

    html = client.get(url).text
    rechazo = client.post(url, _captura(g, archivos_en_memoria, muros, 50))
    otra = client.get(_hoja(g, g.muros(2).lote_id)).text

    for pendiente in (muros, g.cimentacion(1)):
        assert PENDIENTE_EN_LA_HOJA in texto(_renglon(html, pendiente))
        assert 'name="partida"' not in _renglon(html, pendiente)
    assert texto(elemento(_renglon(html, muros), "[data-paso]")) == "25 %"
    assert rechazo.status_code == 200
    assert "pendiente para control de obra tras la versión nueva del presupuesto" in texto(
        elemento(rechazo.text, "[data-rechazo]")
    )
    assert capturas.pasos([muros])[(muros.pk, muros.lote_id)] == 25
    # Control: en la hoja de otro lote, la misma partida se captura, con casilla y desde la hoja.
    assert 'name="partida"' in _renglon(otra, g.muros(2))
    assert PENDIENTE_EN_LA_HOJA not in texto(_renglon(otra, g.muros(2)))
    guardada = client.post(
        _hoja(g, g.muros(2).lote_id), _captura(g, archivos_en_memoria, g.muros(2), 50)
    )
    assert guardada.status_code == 302
    assert capturas.pasos([g.muros(2)])[(g.muros(2).pk, g.muros(2).lote_id)] == 50


def test_la_movida_a_otro_lote_sale_aparte_con_su_lote_de_hoy(client, g, archivos_en_memoria):
    muros = g.muros(3)
    lote_de_antes = muros.lote_id
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # Muros pasa al Edificio 4
    muros.refresh_from_db()
    assert muros.lote_id != lote_de_antes
    client.force_login(g.residente)

    html = client.get(_hoja(g, lote_de_antes)).text
    de_hoy = client.get(_hoja(g, muros.lote_id)).text

    fila = _renglon(elemento(html, "[data-otras]"), muros)
    assert "Ahora en Entrega de Edificio 4" in texto(fila)
    assert texto(elemento(fila, "[data-paso]")) == "25 %"
    assert 'name="partida"' not in fila
    # Control: en la hoja de su lote de hoy se captura, desde 0.
    assert 'name="partida"' in _renglon(de_hoy, muros)
    assert texto(elemento(_renglon(de_hoy, muros), "[data-paso]")) == "0 %"


def test_la_retirada_sale_aparte_y_la_otra_del_lote_se_captura(client, g, archivos_en_memoria):
    muros, cimentacion = g.muros(3), g.cimentacion(3)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»
    client.force_login(g.residente)

    html = client.get(_hoja(g, muros.lote_id)).text

    fila = _renglon(elemento(html, "[data-otras]"), muros)
    assert "Retirada" in texto(fila)
    assert texto(elemento(fila, "[data-paso]")) == "50 %"
    assert 'name="partida"' not in fila
    # Control: la Cimentación del mismo lote sigue en la hoja y se captura.
    assert 'name="partida"' in _renglon(html, cimentacion)
    assert f'data-renglon="{cimentacion.pk}"' not in elemento(html, "[data-otras]")


def test_la_retirada_con_avance_aqui_y_lote_en_otra_parte_sale_aparte(
    client, g, archivos_en_memoria
):
    """«Muros» del Edificio 3, con avance en él, pasa al Edificio 4 y después se retira: su lote
    guardado es el 4, y en la hoja del 3 sale por su avance."""
    muros = g.muros(3)
    lote_de_antes = muros.lote_id
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 25, maistro=el_maistro(g.obra)
    )
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # Muros pasa al Edificio 4
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())  # y el 4 trae otro «Muros»
    muros.refresh_from_db()
    assert muros.lote_id != lote_de_antes
    client.force_login(g.residente)

    html = client.get(_hoja(g, lote_de_antes)).text
    de_hoy = client.get(_hoja(g, muros.lote_id)).text

    fila = _renglon(elemento(html, "[data-otras]"), muros)
    assert "Retirada" in texto(fila)
    assert texto(elemento(fila, "[data-paso]")) == "25 %"
    # Control: en la hoja del lote que tiene guardado no tiene avance: sale retirada, en 0.
    assert texto(elemento(_renglon(de_hoy, muros), "[data-paso]")) == "0 %"


def test_tocar_un_paso_de_una_pendiente_no_abre_la_captura(client, g):
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # Muros y su Cimentación, del 1
    pendiente, otra = g.muros(1), g.muros(2)
    client.force_login(g.residente)

    rechazo = client.post(_hoja(g, pendiente.lote_id), {"tocar": f"{pendiente.pk}:50"})
    tocada = client.post(_hoja(g, otra.lote_id), {"tocar": f"{otra.pk}:50"})

    assert rechazo.status_code == 200
    assert texto(elemento(rechazo.text, "[data-rechazo]")) == MARCA_Y_ELIGE
    assert "data-tocada" not in rechazo.text
    # Control: tocar el paso de una que se captura abre el formulario con ella marcada.
    assert tocada.status_code == 200
    assert "data-rechazo" not in tocada.text
    assert "Sube las fotos y manda" in texto(elemento(tocada.text, "[data-tocada]"))
    assert f'name="partida" value="{otra.pk}" id="marcar-{otra.pk}" checked' in _renglon(
        tocada.text, otra
    )


def test_el_lote_sin_partidas_lo_dice_con_su_nombre_si_el_presupuesto_si_tiene(client, g, control):
    lote = g.muros(3).lote
    for partida in (g.cimentacion(3), g.muros(3)):
        partidas.quitar(control, partida)
    client.force_login(g.residente)

    html = client.get(_hoja(g, lote.pk)).text
    otra = client.get(_hoja(g, g.muros(2).lote_id)).text

    assert texto(elemento(html, "[data-sin-partidas]")) == (
        f"{lote.nombre} aún no tiene partidas de control: habla con control de obra."
    )
    assert lote.nombre != g.presupuesto.nombre  # control: no es el aviso del presupuesto vacío
    # Control: la hoja de un lote con partidas no lo dice y pinta sus renglones.
    assert "data-sin-partidas" not in otra
    assert _renglon(otra, g.muros(2))


def test_guardar_una_captura_desde_la_hoja_no_lee_el_presupuesto_con_la_obra_bloqueada(
    client, g, archivos_en_memoria
):
    muros = g.muros(2)
    client.force_login(g.residente)
    url = _hoja(g, muros.lote_id)
    datos = _captura(g, archivos_en_memoria, muros, 50)

    with anotar_consultas() as consultas:
        respuesta = client.post(url, datos)

    assert respuesta.status_code == 302
    antes, bajo = alrededor_del_candado(consultas)
    # Bajo el candado no lee ni las partidas de su lote.
    assert contar(bajo) == Conteo(arboles=0, lecturas=0)
    assert partidas_leidas(bajo) == 0
    # Sí revisó si se captura, antes del candado, sin leer todas las partidas.
    assert contar(antes) == Conteo(arboles=0, lecturas=0)
    assert partidas_leidas(antes) > 0
    assert capturas.pasos([muros])[(muros.pk, muros.lote_id)] == 50


# El saldo inicial


def _saldo_del_lote(g, edificio: int) -> str:
    return reverse("avance:saldo_del_lote", args=[g.presupuesto.pk, g.muros(edificio).lote_id])


def test_guardar_un_lote_del_saldo_no_lee_el_presupuesto_con_la_obra_bloqueada(client, g, control):
    saldo_inicial.abrir(control, g.obra)
    cimentacion, muros = g.cimentacion(1), g.muros(1)
    client.force_login(control)
    url = _saldo_del_lote(g, 1)

    with anotar_consultas() as consultas:
        respuesta = client.post(url, {f"paso-{cimentacion.pk}": 25, f"paso-{muros.pk}": 75})

    assert respuesta.status_code == 302
    antes, bajo = alrededor_del_candado(consultas)
    # Bajo el candado no lee ni las partidas de su lote.
    assert contar(bajo) == Conteo(arboles=0, lecturas=0)
    assert partidas_leidas(bajo) == 0
    # Sí revisó qué partidas entran, antes del candado, sin leer las de los otros lotes.
    assert contar(antes) == Conteo(arboles=0, lecturas=0)
    assert partidas_leidas(antes) > 0
    assert [f.paso for f in saldo_inicial.filas(g.presupuesto, muros.lote)] == [25, 75]


def test_cerrar_el_saldo_no_lee_el_presupuesto_con_la_obra_bloqueada(g, control, despues_del_corte):
    saldo_inicial.abrir(control, g.obra)
    cimentacion, muros = g.cimentacion(1), g.muros(1)
    saldo_inicial.guardar(g.presupuesto, muros.lote, {cimentacion: 25, muros: 75})

    with anotar_consultas() as consultas:
        cierre = saldo_inicial.cerrar(control, g.obra)

    antes, bajo = alrededor_del_candado(consultas)
    assert contar(bajo) == Conteo(arboles=0, lecturas=0)
    # Bajo el candado no pregunta cuáles están pendientes (#605, criterio 3): de las partidas lee
    # solo las dos del saldo guardado, con sus pasos y para saber si siguen admitiendo cargos en
    # su lote (`reglas.por_que_no`, con las pendientes ya preguntadas), dos veces cada una.
    assert partidas_leidas(bajo) == 2 * 2
    # Sí revisó las pendientes de la obra, antes del candado, y una sola vez: lee las partidas de
    # la obra para contarlas y otra vez para saber cuáles están pendientes.
    assert contar(antes) == Conteo(arboles=0, lecturas=2)
    corte = datetime.date(2026, 10, 1)
    assert sorted((c.partida_id, c.paso, c.fecha) for c in cierre.capturas) == sorted(
        [(cimentacion.pk, 25, corte), (muros.pk, 75, corte)]
    )
    assert not saldo_inicial.abierto(g.obra)


def test_el_saldo_dice_pendiente_sin_pasos_y_no_la_guarda_ni_cierra(
    client, g, control, despues_del_corte
):
    saldo_inicial.abrir(control, g.obra)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # Muros y su Cimentación, del 1
    muros = g.muros(1)
    client.force_login(control)

    html = client.get(_saldo_del_lote(g, 1)).text
    otro = client.get(_saldo_del_lote(g, 2)).text
    # Por la pantalla, el paso de la pendiente en un envío armado a mano no se guarda (se asienta
    # más abajo, con los pasos del lote); la orden lo rechaza con su porqué.
    client.post(_saldo_del_lote(g, 1), {f"paso-{muros.pk}": 50})
    with pytest.raises(SaldoRechazado) as al_guardar:
        saldo_inicial.guardar(g.presupuesto, muros.lote, {muros: 50})
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50})
    with pytest.raises(SaldoRechazado) as al_cerrar:
        saldo_inicial.cerrar(control, g.obra)

    for pendiente in (muros, g.cimentacion(1)):
        renglon = elemento(html, f"#partida-{pendiente.pk}")
        assert PENDIENTE_EN_EL_SALDO in texto(renglon)
        assert f'name="paso-{pendiente.pk}"' not in renglon
    assert "está pendiente para control de obra: no entra en el saldo inicial" in str(
        al_guardar.value
    )
    assert [f.paso for f in saldo_inicial.filas(g.presupuesto, muros.lote)] == [0, 0]
    assert (
        "El saldo inicial no se cierra mientras siga así: Por revisar, en las partidas de control, "
        "dice cómo se resuelve." in str(al_cerrar.value)
    )
    assert saldo_inicial.abierto(g.obra)
    # Control: la del otro lote entra en el saldo, con sus pasos, y se guarda.
    renglon = elemento(otro, f"#partida-{g.muros(2).pk}")
    assert f'name="paso-{g.muros(2).pk}"' in renglon
    assert PENDIENTE_EN_EL_SALDO not in texto(renglon)
    assert [f.paso for f in saldo_inicial.filas(g.presupuesto, g.muros(2).lote)] == [0, 50]
