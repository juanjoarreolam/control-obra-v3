"""Pantallas del cumplimiento semanal (#215): la obra, el presupuesto y el lote en una semana
congelada, de lectura con «ver el programa»; y la reprogramación sugerida en la hoja del lote,
que se acepta o descarta con «capturar el programa». Hoy es el martes 20/10/2026 (`conftest`): la
semana pasada es la del 12/10 y la en curso, la del 19/10."""

import datetime
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, renglon_de_opus
from programa.tests.en_el_tiempo import DEL_12, DEL_19, capturado_el, programada_antes
from programa.tests.utiles import programado, programar, semana
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db


@pytest.fixture
def g(time_machine, archivos_en_memoria):
    """Arboleda con lo de la semana pasada: en el Edificio 1, Muros al 50 (cumplida) y
    Cimentación al 75 (alcanzó 25); en el Edificio 2, Muros al 50 (no cumplida). En la en curso,
    Muros del Edificio 3 al 25."""
    g = arboleda()
    for partida, paso in [(g.muros(1), 50), (g.cimentacion(1), 75), (g.muros(2), 50)]:
        programada_antes(time_machine, g.residente, g.obra, partida, DEL_12, paso)
    programada_antes(time_machine, g.residente, g.obra, g.muros(3), DEL_19, 25)
    capturado_el(
        time_machine,
        archivos_en_memoria,
        datetime.date(2026, 10, 15),
        g.residente,
        g.obra,
        [g.cimentacion(1)],
        25,
    )
    capturado_el(
        time_machine,
        archivos_en_memoria,
        datetime.date(2026, 10, 16),
        g.residente,
        g.obra,
        [g.muros(1)],
        50,
    )
    return g


def _con_rol(clave, obra):
    usuario = crear_usuario(clave)
    asignar(usuario, clave, obra)
    return usuario


def _de_la_obra(g, **consulta):
    url = reverse("programa:cumplimiento", args=[g.obra.pk])
    return f"{url}?semana={consulta['semana']}" if consulta else url


def _del_presupuesto(g):
    return reverse("programa:cumplimiento_del_presupuesto", args=[g.presupuesto.pk])


def _del_lote(g, partida):
    return reverse("programa:cumplimiento_del_lote", args=[g.presupuesto.pk, partida.lote_id])


def _hoja(partida):
    return reverse("programa:lote", args=[partida.presupuesto.pk, partida.lote_id])


def _sugerencia(partida):
    return reverse("programa:sugerencia_del_lote", args=[partida.presupuesto.pk, partida.lote_id])


def _pantallas(g):
    return [_de_la_obra(g), _del_presupuesto(g), _del_lote(g, g.muros(1))]


def test_la_obra_muestra_la_ultima_semana_terminada_con_su_porcentaje_y_el_de_cada_presupuesto(
    time_machine, client, g
):
    # Otro presupuesto, sin lotes, con una actividad no cumplida esa semana: la vivienda (1 de 3) y
    # la urbanización (0 de 1) dan cifras distintas, y juntas darían otra (1 de 4, 25 %).
    urbanizacion = _con_urbanizacion(time_machine, g)
    client.force_login(g.compras)

    html = client.get(_de_la_obra(g)).text

    assert 'value="2026-10-12" selected' in html
    arriba = elemento(html, "[data-de-la-obra]")
    de_vivienda = elemento(arriba, "[data-cifra-de=vivienda]")
    assert ">Cumplimiento de vivienda<" in de_vivienda
    assert "1 de 3 actividades cumplida" in de_vivienda and "33.3 %" in de_vivienda
    de_urbanizacion = elemento(arriba, "[data-cifra-de=urbanizacion]")
    assert ">Cumplimiento de urbanización<" in de_urbanizacion
    assert "0 de 1 actividad cumplida" in de_urbanizacion and "0 %" in de_urbanizacion
    # Negativa: ni otra cifra arriba, ni la combinada, ni su título.
    assert len(elementos(arriba, "[data-resumen-del-cumplimiento]")) == 2
    assert "1 de 4" not in html and "25 %" not in html
    assert "Cumplimiento de la obra" not in html
    # La lista de presupuestos sigue igual.
    renglon = elemento(html, f"[data-presupuesto={g.presupuesto.pk}]")
    assert "Arboleda sintético" in renglon
    assert ">1 de 3<" in renglon and "33.3 %" in renglon
    renglon = elemento(html, f"[data-presupuesto={urbanizacion.pk}]")
    assert "Urbanización sintética" in renglon
    assert ">0 de 1<" in renglon and "0 %" in renglon


def test_la_lista_de_presupuestos_dice_el_tipo_de_cada_uno(time_machine, client, g):
    """El de urbanización se llama «Urbanización sintética»: el tipo va tras el nombre."""
    urbanizacion = _con_urbanizacion(time_machine, g)
    client.force_login(g.compras)

    html = client.get(_de_la_obra(g)).text

    de_vivienda = elemento(html, f"[data-presupuesto={g.presupuesto.pk}]")
    assert "Arboleda sintético · Vivienda<" in de_vivienda
    de_urbanizacion = elemento(html, f"[data-presupuesto={urbanizacion.pk}]")
    assert "Urbanización sintética · Urbanización<" in de_urbanizacion


def test_una_obra_solo_de_vivienda_dice_esa_cifra_sin_la_de_urbanizacion(client, g):
    client.force_login(g.compras)

    html = client.get(_de_la_obra(g)).text

    assert "1 de 3 actividades cumplida" in elemento(html, "[data-cifra-de=vivienda]")
    assert 'data-cifra-de="urbanizacion"' not in html
    assert "Cumplimiento de urbanización" not in html
    assert len(elementos(html, "[data-resumen-del-cumplimiento]")) == 1


def test_una_obra_solo_de_urbanizacion_dice_esa_cifra_sin_la_de_vivienda(client, time_machine):
    g = arboleda(nivel_de_lotificacion=None)
    programada_antes(
        time_machine, g.residente, g.obra, vigente.partidas(g.presupuesto)[0], DEL_12, 25, lote=None
    )
    client.force_login(g.residente)

    html = client.get(_de_la_obra(g)).text

    assert "0 de 1 actividad cumplida" in elemento(html, "[data-cifra-de=urbanizacion]")
    assert 'data-cifra-de="vivienda"' not in html
    assert "Cumplimiento de vivienda" not in html
    assert len(elementos(html, "[data-resumen-del-cumplimiento]")) == 1


def test_una_de_las_dos_sin_actividades_esa_semana_lo_dice_en_vez_de_inventar_un_cero(
    time_machine, client, g
):
    """La urbanización no tiene actividades la semana del 19/10: su cifra sale, sin 0 %."""
    _con_urbanizacion(time_machine, g)
    client.force_login(g.compras)

    html = client.get(_de_la_obra(g, semana=DEL_19.isoformat())).text

    de_urbanizacion = elemento(html, "[data-cifra-de=urbanizacion]")
    assert "sin actividades" in de_urbanizacion and "0 %" not in de_urbanizacion
    # Control: la de vivienda sí tiene su actividad de esa semana.
    assert "0 de 1 actividad cumplida" in elemento(html, "[data-cifra-de=vivienda]")


def _con_urbanizacion(time_machine, g):
    """Otro presupuesto, sin lotes, con una actividad no cumplida la semana del 12/10."""
    urbanizacion = publicar_sintetico(g.obra, de_otro_archivo()).presupuesto
    control = get_user_model().objects.get(username="control")
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, 10)])
    (partida,) = vigente.partidas(urbanizacion)
    programada_antes(time_machine, g.residente, g.obra, partida, DEL_12, 50)
    return urbanizacion


def test_con_un_filtro_la_obra_no_cuenta_ni_lista_lo_de_urbanizacion(time_machine, client, g):
    urbanizacion = _con_urbanizacion(time_machine, g)
    client.force_login(g.compras)

    html = client.get(_de_la_obra(g), {"etapa": ficha_del_lote.SIN}).text

    # Sin el 0 de 1 de urbanización: serían 1 de 4.
    assert "1 de 3 actividades cumplida" in elemento(html, "[data-cifra-de=vivienda]")
    assert f'data-presupuesto="{urbanizacion.pk}"' not in html
    assert 'data-cifra-de="urbanizacion"' not in html
    assert "Cumplimiento de urbanización" not in html
    assert len(elementos(html, "[data-resumen-del-cumplimiento]")) == 1
    assert ">1 de 3<" in elemento(html, f"[data-presupuesto={g.presupuesto.pk}]")


def test_una_obra_solo_con_urbanizacion_filtrada_no_dice_que_no_hay_presupuestos(
    client, time_machine
):
    g = arboleda(nivel_de_lotificacion=None)
    programada_antes(
        time_machine, g.residente, g.obra, vigente.partidas(g.presupuesto)[0], DEL_12, 25, lote=None
    )
    client.force_login(g.residente)

    html = client.get(_de_la_obra(g), {"etapa": ficha_del_lote.SIN}).text

    assert "aún no tiene presupuestos publicados" not in html
    assert "no tiene presupuestos con lotes" in elemento(html, "[data-sin-presupuestos]")
    # Sin vivienda que leer, ninguna cifra.
    assert "data-resumen-del-cumplimiento" not in html
    # Control: sin filtro, su presupuesto sí sale.
    assert ">0 de 1<" in elemento(
        client.get(_de_la_obra(g)).text, f"[data-presupuesto={g.presupuesto.pk}]"
    )


def test_con_un_filtro_el_titulo_del_cumplimiento_dice_lo_filtrado(client, g):
    primera = ficha_del_lote.nueva_etapa(g.obra, "Primera etapa")
    manzana = ficha_del_lote.nueva_manzana(g.obra, "M1")
    client.force_login(g.compras)

    for url, sin_filtro in [
        (_de_la_obra(g), "Cumplimiento de vivienda"),
        (_del_presupuesto(g), "Cumplimiento del presupuesto"),
    ]:
        for consulta, titulo in [
            ({"etapa": primera.pk}, "Cumplimiento de la Primera etapa"),
            ({"manzana": manzana.pk}, "Cumplimiento de la manzana M1"),
            (
                {"etapa": primera.pk, "manzana": manzana.pk},
                "Cumplimiento de la Primera etapa, manzana M1",
            ),
            ({"etapa": ficha_del_lote.SIN}, "Cumplimiento de los lotes sin etapa"),
        ]:
            resumen = elemento(client.get(url, consulta).text, "[data-resumen-del-cumplimiento]")
            assert f">{titulo}<" in resumen, (url, consulta)
        # Control: sin filtro, dice lo de siempre.
        resumen = elemento(client.get(url).text, "[data-resumen-del-cumplimiento]")
        assert f">{sin_filtro}<" in resumen, url


def test_la_semana_en_curso_se_ofrece_y_las_que_no_se_congelan_no(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 75)  # en la del 26/10, que aún no se congela
    client.force_login(g.residente)

    ofrecidas = elemento(client.get(_de_la_obra(g)).text, "#semana")
    html = client.get(_de_la_obra(g, semana=DEL_19.isoformat())).text

    assert 'value="2026-10-12"' in ofrecidas and 'value="2026-10-19"' in ofrecidas
    assert 'value="2026-10-26"' not in ofrecidas
    assert "0 de 1 actividad cumplida" in html
    assert 'value="2026-10-19" selected' in html
    assert client.get(_de_la_obra(g, semana=semana(1).isoformat())).status_code == 404
    assert client.get(_de_la_obra(g, semana="2026-10-13")).status_code == 404  # no es inicio


def test_la_semana_en_curso_es_provisional_hasta_su_fin_y_la_terminada_ya_no(client, g):
    client.force_login(g.residente)

    en_curso = elemento(
        client.get(_de_la_obra(g, semana=DEL_19.isoformat())).text, "[data-estado-de-la-semana]"
    )
    terminada = elemento(
        client.get(_de_la_obra(g, semana=DEL_12.isoformat())).text, "[data-estado-de-la-semana]"
    )

    assert "provisional hasta el 25/10/2026" in en_curso
    assert "Del 12/10/2026 al 18/10/2026" in terminada
    assert "provisional" not in terminada and "definitiv" not in terminada


def test_el_presupuesto_muestra_cada_lote_con_cumplidas_y_programadas(client, g):
    client.force_login(g.compras)

    html = client.get(_del_presupuesto(g) + "?semana=2026-10-12").text

    assert "Entrega de Edificio 1" in html and "1 de 2" in html and "50 %" in html
    assert "Entrega de Edificio 2" in html and "0 de 1" in html
    assert "Entrega de Edificio 3" not in html  # nada programado esa semana


def test_el_lote_muestra_cada_actividad_con_su_paso_esperado_el_alcanzado_y_si_cumplio(client, g):
    client.force_login(g.compras)

    html = client.get(_del_lote(g, g.muros(1)) + "?semana=2026-10-12").text

    muros = elemento(html, f"[data-partida={g.muros(1).pk}]")
    cimentacion = elemento(html, f"[data-partida={g.cimentacion(1).pk}]")
    assert "Esperado 50 % · alcanzado 50 %" in muros and ">Cumplida</span>" in muros
    assert "Esperado 75 % · alcanzado 25 %" in cimentacion
    assert ">No cumplida</span>" in cimentacion


def test_la_hoja_sugiere_lo_no_cumplido_y_aceptarlo_lo_programa_en_la_semana_siguiente(client, g):
    cimentacion = g.cimentacion(1)
    client.force_login(g.residente)

    html = client.get(_hoja(cimentacion)).text
    respuesta = client.post(_sugerencia(cimentacion), {"sugerencia": "aceptar"}, follow=True)

    assert "No se cumplió en la semana del 12/10/2026" in html
    assert "Alcanzó 25 % al 18/10" in html
    assert 'value="aceptar"' in html
    assert respuesta.redirect_chain[-1][0] == _hoja(cimentacion)
    assert "Sugerencia aceptada: 1 actividad programada en la semana del 26/10/2026." in [
        str(m) for m in respuesta.context["messages"]
    ]
    assert programado(cimentacion) == {-1: 75, 1: 75}
    assert programado(g.muros(1)) == {-1: 50}  # se cumplió
    assert "No se cumplió" not in respuesta.text


def test_descartada_ya_no_sale_en_esa_hoja(client, g):
    client.force_login(g.residente)

    client.post(_sugerencia(g.muros(2)), {"sugerencia": "descartar"})

    assert "No se cumplió" not in client.get(_hoja(g.muros(2))).text
    assert "No se cumplió" in client.get(_hoja(g.cimentacion(1))).text
    assert programado(g.muros(2)) == {-1: 50}


def test_en_urbanizacion_la_sugerencia_es_del_presupuesto(client, time_machine):
    g = arboleda(nivel_de_lotificacion=None)

    edificio = vigente.partidas(g.presupuesto)[0]
    programada_antes(time_machine, g.residente, g.obra, edificio, DEL_12, 25, lote=None)
    client.force_login(g.residente)
    hoja = reverse("programa:presupuesto", args=[g.presupuesto.pk])

    assert "No se cumplió" in client.get(hoja).text
    client.post(reverse("programa:sugerencia", args=[g.presupuesto.pk]), {"sugerencia": "aceptar"})

    assert programado(edificio, lote=None) == {-1: 25, 1: 25}
    actividades = client.get(
        reverse("programa:cumplimiento_del_presupuesto", args=[g.presupuesto.pk])
    )
    assert "Esperado 25 % · alcanzado 0 %" in actividades.text


@pytest.mark.parametrize("clave", ["compras", "direccion"])
def test_quien_ve_el_programa_sin_capturarlo_ve_el_cumplimiento_y_no_acepta_sugerencias(
    client, g, clave
):
    usuario = getattr(g, clave)
    client.force_login(usuario)

    for url in _pantallas(g):
        assert client.get(url).status_code == 200, url
    hoja = client.get(_hoja(g.cimentacion(1))).text
    assert "No se cumplió" in hoja
    assert 'value="aceptar"' not in hoja and 'value="descartar"' not in hoja
    for que in ("aceptar", "descartar"):
        respuesta = client.post(_sugerencia(g.cimentacion(1)), {"sugerencia": que})
        assert respuesta.status_code == 403
    assert programado(g.cimentacion(1)) == {-1: 75}


@pytest.mark.parametrize("clave", ["almacenista", "contabilidad", None])
def test_quien_no_ve_el_programa_no_entra_al_cumplimiento(client, g, clave):
    usuario = _con_rol(clave, g.obra) if clave else crear_usuario("sin-rol")
    client.force_login(usuario)

    for url in _pantallas(g):
        assert client.get(url).status_code == 403, url
    assert client.post(_sugerencia(g.muros(2)), {"sugerencia": "aceptar"}).status_code == 403


def test_el_cumplimiento_no_muestra_importes_ni_a_quien_ve_costos(client, g):
    client.force_login(g.direccion)
    assert muestra_monto(
        client.get(
            reverse("presupuesto:renglon", args=[g.presupuesto.pk, g.cimentacion(1).renglon_id])
        ),
        D("13360.80"),
    )

    for url in [*_pantallas(g), _hoja(g.cimentacion(1))]:
        respuesta = client.get(url)
        assert respuesta.status_code == 200, url
        assert not muestra_monto(respuesta, D("13360.80")), url
        assert not muestra_monto(respuesta, D("17896.80")), url
        assert "$" not in respuesta.text, url


def test_sin_semanas_congeladas_con_actividades_lo_dice(client):
    g = arboleda()
    client.force_login(g.residente)

    html = client.get(_de_la_obra(g)).text

    assert "Aún no hay semanas congeladas con actividades programadas" in html


def test_sin_obra_en_la_ruta_el_menu_lleva_al_cumplimiento_de_la_obra_del_lote(client, g):
    """Quién ve la liga lo vigila la prueba genérica (`config/tests/test_la_navegacion_ofrece_lo_
    que_abre.py`); aquí, de qué obra es. Con dos obras y la otra en la sesión, sale del lote."""
    enlace = f'href="{reverse("programa:cumplimiento", args=[g.obra.pk])}"'
    otra = crear_obra("Otra obra")
    asignar(g.compras, "compras", otra)
    client.force_login(g.compras)
    client.get(reverse("obras:obra", args=[otra.pk]))
    assert enlace in elemento(client.get(_del_lote(g, g.muros(1))).text, "#menu")
