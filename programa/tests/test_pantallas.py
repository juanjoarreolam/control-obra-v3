"""Pantallas del programa semanal (#214): la obra, la lista de lotes, la hoja del lote (5 semanas
por partida, la en curso en solo lectura, guardada toda junta) y la captura en masa por
posición. Hoy es el martes 20/10/2026 (`conftest`)."""

import datetime
import re
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from avance.tests.utiles import edificio_1_con_diez, el_maistro
from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import ficha_del_lote, partidas, vigente
from presupuesto.tests.utiles import (
    de_otro_archivo,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from programa.tests.utiles import de_un_contratista, programado, programar, semana
from subcontratos.tests.utiles import BLOCK
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _url_del_lote(partida):
    return reverse("programa:lote", args=[partida.presupuesto.pk, partida.lote_id])


def _campo(partida, n: int) -> str:
    return f"paso-{partida.pk}-{semana(n).isoformat()}"


def _mensajes(respuesta) -> list[str]:
    return [str(m) for m in respuesta.context["messages"]]


def _con_rol(clave, obra, username=None):
    usuario = crear_usuario(username or clave)
    asignar(usuario, clave, obra)
    return usuario


def test_la_hoja_tiene_la_semana_en_curso_en_solo_lectura_y_las_4_siguientes_por_pasos(client, g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).text

    assert "Esta semana (19/10): esperado — · real 0 %" in html
    assert f'name="{_campo(muros, 0)}"' not in html
    for n in range(1, 5):
        assert f'name="{_campo(muros, n)}"' in html
    assert f'name="{_campo(muros, 1)}" value="50" checked' in html
    assert f'name="{_campo(muros, 5)}"' not in html


def test_la_hoja_se_guarda_toda_junta(client, g):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    programar(g.residente, g.obra, cimentacion, 4, 25)
    client.force_login(g.residente)

    respuesta = client.post(
        _url_del_lote(muros),
        {
            _campo(muros, 1): "50",
            _campo(muros, 2): "75",
            _campo(muros, 3): "",
            _campo(cimentacion, 4): "",  # la quita
        },
        follow=True,
    )

    assert respuesta.redirect_chain[-1][0] == _url_del_lote(muros)
    assert _mensajes(respuesta) == ["Programa guardado: 2 actividades programadas y 1 quitada."]
    assert programado(muros) == {1: 50, 2: 75}
    assert programado(cimentacion) == {}


def test_lo_que_se_rechaza_no_guarda_nada_y_vuelve_con_lo_mandado(client, g):
    muros, cimentacion = g.muros(1), g.cimentacion(1)
    client.force_login(g.residente)

    respuesta = client.post(
        _url_del_lote(muros),
        {_campo(muros, 2): "50", _campo(muros, 3): "25", _campo(cimentacion, 1): "75"},
    )

    assert respuesta.status_code == 200
    assert "por debajo de los 50 %" in respuesta.text
    assert f'name="{_campo(muros, 3)}" value="25" checked' in respuesta.text
    assert programado(muros) == programado(cimentacion) == {}


def test_programar_en_la_semana_en_curso_se_rechaza_aunque_la_peticion_lo_mande(client, g):
    muros = g.muros(1)
    client.force_login(g.residente)

    respuesta = client.post(_url_del_lote(muros), {_campo(muros, 0): "50"})

    assert respuesta.status_code == 200
    assert "no se programa: solo las 4 siguientes a la en curso" in respuesta.text
    assert programado(muros) == {}


# La fila al 100 % (#796). Caso base: Muros del Edificio 1 programada a 50 % el 26/10 (semana 1)
# y a 100 % el 02/11 (semana 2), y después capturada al 100 % (con foto y maistro).


def _al_100(g, archivos_en_memoria, partida, *programa: tuple[int, int]):
    """Programa la partida en las semanas `(n, paso)` y después captura su avance al 100 %."""
    for n, paso in programa:
        programar(g.residente, g.obra, partida, n, paso)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [partida], 100, maistro=el_maistro(g.obra)
    )
    return partida


def _ofrece(fila: str, partida, n: int) -> list[str]:
    """Los pasos que ofrece la celda de la semana `n` de la fila, en orden: «—» es "", y el
    marcado lleva «*». Sin campo, []."""
    return [
        valor + ("*" if marcado else "")
        for valor, marcado in re.findall(
            rf'name="{_campo(partida, n)}" value="(\d*)"( checked)?', fila
        )
    ]


def _por_que(fila: str) -> str:
    return texto(elemento(fila, "[data-por-que]"))


def test_la_fila_al_100_ofrece_quitar_lo_programado_y_ningun_paso_nuevo(
    client, g, archivos_en_memoria
):
    muros = _al_100(g, archivos_en_memoria, g.muros(1), (1, 50), (2, 100))
    cimentacion = g.cimentacion(1)
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).text

    fila = elemento(html, f"#partida-{muros.pk}")
    assert _ofrece(fila, muros, 1) == ["", "50*"]  # sin 25, 75 ni 100
    assert _ofrece(fila, muros, 2) == ["", "100*"]
    assert _ofrece(fila, muros, 3) == _ofrece(fila, muros, 4) == []
    # Control: Cimentación del Edificio 1, en 0, ofrece todos los pasos en las cuatro editables.
    control = elemento(html, f"#partida-{cimentacion.pk}")
    for n in range(1, 5):
        assert _ofrece(control, cimentacion, n) == ["*", "25", "50", "75", "100"]


def test_una_partida_al_100_sin_nada_programado_no_se_edita(client, g, archivos_en_memoria):
    muros = _al_100(g, archivos_en_memoria, g.muros(1))
    cimentacion = g.cimentacion(1)
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).text

    fila = elemento(html, f"#partida-{muros.pk}")
    assert _por_que(fila) == "Ya está al 100 %: no se programa."
    assert 'name="paso-' not in fila
    assert f'name="{_campo(cimentacion, 1)}"' in elemento(html, f"#partida-{cimentacion.pk}")


def test_al_100_con_actividad_solo_en_la_semana_en_curso_no_hay_que_quitar(
    client, g, archivos_en_memoria, time_machine
):
    muros = g.muros(1)
    # El martes 13/10, la semana del 19/10 era editable.
    time_machine.move_to(datetime.datetime(2026, 10, 13, 15, tzinfo=datetime.UTC), tick=False)
    programar(g.residente, g.obra, muros, 0, 75)
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    _al_100(g, archivos_en_memoria, muros)
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).text

    fila = elemento(html, f"#partida-{muros.pk}")
    assert "Esta semana (19/10): esperado 75 % · real 100 %" in texto(fila)
    assert 'name="paso-' not in fila
    assert _por_que(fila) == "Ya está al 100 %: no se programa."


@pytest.mark.parametrize("n", [1, 2])
def test_al_100_con_actividad_en_una_semana_editable_dice_que_se_puede_quitar(
    client, g, archivos_en_memoria, n
):
    muros = _al_100(g, archivos_en_memoria, g.muros(1), (n, 75))
    client.force_login(g.residente)

    fila = elemento(client.get(_url_del_lote(muros)).text, f"#partida-{muros.pk}")

    assert _por_que(fila) == "Ya está al 100 %: no se programa. Lo programado se puede quitar."
    assert _ofrece(fila, muros, n) == ["", "75*"]


def test_al_100_quien_no_captura_el_programa_no_lee_que_se_puede_quitar(
    client, g, archivos_en_memoria
):
    """Dirección ve la hoja sin el «—»: la frase sería falsa para ella (revisión de #792, P8)."""
    muros = _al_100(g, archivos_en_memoria, g.muros(1), (1, 75))
    client.force_login(g.direccion)

    fila = elemento(client.get(_url_del_lote(muros)).text, f"#partida-{muros.pk}")

    assert _por_que(fila) == "Ya está al 100 %: no se programa."
    assert 'name="paso-' not in fila
    assert "75 %" in texto(fila)  # control: lo programado sí se ve


def test_por_debajo_del_100_la_fila_ofrece_los_pasos_que_superan_el_avance(
    client, g, archivos_en_memoria
):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    programar(g.residente, g.obra, muros, 2, 100)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 75, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)

    fila = elemento(client.get(_url_del_lote(muros)).text, f"#partida-{muros.pk}")

    assert _ofrece(fila, muros, 1) == ["", "50*", "100"]
    assert _ofrece(fila, muros, 3) == ["*", "100"]
    assert "data-por-que" not in fila


def test_al_100_y_pendiente_para_control_de_obra_la_fila_no_se_edita(
    client, g, archivos_en_memoria
):
    muros = _al_100(g, archivos_en_memoria, g.muros(1), (1, 50))
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).text

    fila = elemento(html, f"#partida-{muros.pk}")
    assert 'name="paso-' not in fila and "50 %" in fila
    assert _por_que(fila) == (
        "Pendiente para control de obra: su programa se conserva, pero no se edita ni cuenta."
    )
    assert "Lo programado se puede quitar." not in html


def test_al_100_en_un_lote_retirado_la_fila_no_se_edita(client, g, archivos_en_memoria):
    muros = _al_100(g, archivos_en_memoria, g.muros(3), (1, 50))
    lote = muros.lote
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())
    client.force_login(g.residente)

    html = client.get(reverse("programa:lote", args=[g.presupuesto.pk, lote.pk])).text

    fila = elemento(html, f"#partida-{muros.pk}")
    assert "50 %" in fila
    assert _por_que(fila) == "Lote retirado: su programa se conserva, pero no se edita ni cuenta."
    assert 'name="paso-' not in html
    assert "Lo programado se puede quitar." not in html


def test_al_100_quitar_desde_la_hoja_borra_la_actividad(client, g, archivos_en_memoria):
    muros = _al_100(g, archivos_en_memoria, g.muros(1), (1, 50), (2, 100))
    client.force_login(g.residente)

    respuesta = client.post(
        _url_del_lote(muros), {_campo(muros, 1): "", _campo(muros, 2): "100"}, follow=True
    )

    assert _mensajes(respuesta) == ["Programa guardado: 1 quitada."]
    assert programado(muros) == {2: 100}


def test_al_100_quitadas_las_dos_la_obra_dice_que_falta_su_programa(client, g, archivos_en_memoria):
    muros = _al_100(g, archivos_en_memoria, g.muros(1), (1, 50), (2, 100))
    client.force_login(g.residente)
    obra = reverse("programa:obra", args=[g.obra.pk])
    assert "data-falta-el-programa" not in client.get(obra).text  # al 100 %, aún cuentan

    client.post(_url_del_lote(muros), {_campo(muros, 1): "", _campo(muros, 2): ""})

    assert programado(muros) == {}
    assert texto(elemento(client.get(obra).text, "[data-falta-el-programa]")).startswith(
        "Falta el programa de las semanas del 26/10/2026 y del 02/11/2026"
    )


@pytest.mark.parametrize("n", [3, 2])
def test_al_100_un_paso_nuevo_se_sigue_rechazando(client, g, archivos_en_memoria, n):
    muros = _al_100(g, archivos_en_memoria, g.muros(1), (1, 50), (2, 100))
    client.force_login(g.residente)

    respuesta = client.post(_url_del_lote(muros), {_campo(muros, n): "75"})

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-rechazo]")) == (
        "«Muros · Entrega de Edificio 1» ya está al 100 %: no se programa."
    )
    assert programado(muros) == {1: 50, 2: 100}


# El pk y el paso que manda el navegador (tarjeta 10 de la revisión del 9 dic 2026): lo que no es
# un entero contesta lo mismo que lo que no es de la hoja, nunca un error 500.
NO_SE_LEEN = ["²", "abc", "1" * 4301]  # 4,301 cifras: más de las que `int` lee
IDS = ["superindice", "texto", "4301-cifras"]


@pytest.mark.parametrize("partida", [*NO_SE_LEEN, "999999999"], ids=[*IDS, "no-existe"])
def test_una_celda_de_una_partida_que_no_es_un_pk_se_rechaza_como_una_de_otra_hoja(
    client, g, partida
):
    muros = g.muros(1)
    client.force_login(g.residente)

    # Codificado como lo manda la hoja (sin `enctype`): el multipart del cliente de pruebas no
    # deja pasar un nombre de campo de 4,301 cifras.
    respuesta = client.post(
        _url_del_lote(muros),
        urlencode({_campo(muros, 1): "50", f"paso-{partida}-{semana(2)}": "75"}),
        content_type="application/x-www-form-urlencoded",
    )

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-rechazo]")) == "Esa partida no es de esta hoja."
    assert programado(muros) == {}
    # Control: sin la celda armada, la de la hoja se guarda.
    client.post(_url_del_lote(muros), {_campo(muros, 1): "50"})
    assert programado(muros) == {1: 50}


# «+50» y el 50 en dígitos arábigos orientales los leía `int` como 50; el paso lo lee
# `cuentas.enviados`, como el de la hoja devuelta con el error: solo dígitos ASCII.
@pytest.mark.parametrize(
    "paso", [*NO_SE_LEEN, "+50", "\u0665\u0660"], ids=[*IDS, "con-signo", "arabigo"]
)
def test_un_paso_que_no_es_un_entero_se_rechaza_y_vuelve_sin_marcar(client, g, paso):
    muros = g.muros(1)
    client.force_login(g.residente)

    respuesta = client.post(_url_del_lote(muros), {_campo(muros, 1): paso})

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-rechazo]")) == (
        "Elige el paso de cada semana: 25, 50, 75 o 100 %."
    )
    renglon = elemento(respuesta.text, f"#partida-{muros.pk}")
    assert f'name="{_campo(muros, 1)}" value="50"' in renglon
    assert not re.search(rf'name="{_campo(muros, 1)}" value="\d+" checked', renglon)
    assert programado(muros) == {}


def test_un_paso_con_espacios_alrededor_se_lee(client, g):
    """Control del de arriba: el lector común tolera espacios alrededor, como `int`."""
    muros = g.muros(1)
    client.force_login(g.residente)

    respuesta = client.post(_url_del_lote(muros), {_campo(muros, 1): " 50 "})

    assert respuesta.status_code == 302
    assert programado(muros) == {1: 50}


def test_solo_se_ofrecen_los_pasos_que_superan_el_avance(client, g, archivos_en_memoria):
    muros = g.muros(1)
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 50, maistro=el_maistro(g.obra)
    )
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).text

    assert f'name="{_campo(muros, 1)}" value="75"' in html
    assert f'name="{_campo(muros, 1)}" value="50"' not in html
    assert "real 50 %" in html


def test_una_partida_que_una_version_deja_pendiente_conserva_su_actividad_y_no_se_edita(client, g):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(g.residente)

    html = client.get(_url_del_lote(muros)).text
    respuesta = client.post(_url_del_lote(muros), {_campo(muros, 1): "75"})

    assert "Pendiente para control de obra: su programa se conserva" in html
    assert f'name="{_campo(muros, 1)}"' not in html
    assert "50 %" in html
    assert "pendiente para control de obra: no se programa" in respuesta.text
    assert programado(muros) == {1: 50}


def test_una_partida_retirada_se_ve_marcada_aparte(client, g):
    muros = g.muros(3)
    programar(g.residente, g.obra, muros, 2, 75)
    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»
    client.force_login(g.residente)

    html = client.get(reverse("programa:lote", args=[g.presupuesto.pk, muros.lote_id])).text

    _, _, ya_no = html.partition("Ya no son de este lote")
    assert "Muros" in ya_no and "75 %" in ya_no
    assert "Retirada: su programa se conserva, pero no se edita ni cuenta." in ya_no
    assert f'name="{_campo(muros, 2)}"' not in html


def test_en_urbanizacion_la_hoja_es_del_presupuesto(client):
    g = arboleda(nivel_de_lotificacion=None)
    edificio = vigente.partidas(g.presupuesto)[0]
    client.force_login(g.residente)
    url = reverse("programa:presupuesto", args=[g.presupuesto.pk])

    assert f'name="{_campo(edificio, 1)}"' in client.get(url).text
    respuesta = client.post(url, {_campo(edificio, 1): "25"})

    assert respuesta.status_code == 302
    assert programado(edificio, lote=None) == {1: 25}


def test_sin_lotes_no_hay_varios_lotes_que_programar_y_su_programa_sigue_siendo_su_hoja(client):
    g = arboleda(nivel_de_lotificacion=None)
    edificio = vigente.partidas(g.presupuesto)[0]
    client.force_login(g.residente)

    hoja = client.get(reverse("programa:presupuesto", args=[g.presupuesto.pk])).text
    en_masa = client.get(reverse("programa:en_masa", args=[g.presupuesto.pk]))

    assert en_masa.status_code == 404
    # Control: su hoja, que el residente captura.
    assert f'name="{_campo(edificio, 1)}"' in elemento(hoja, "#hoja-del-programa")
    assert "data-a-varios-lotes" not in hoja and "Programar en varios lotes" not in hoja


def test_con_lotes_y_sin_partidas_de_control_lo_dice_y_no_trae_formulario(client):
    g = arboleda(con_partidas=False)
    client.force_login(g.residente)

    html = client.get(reverse("programa:en_masa", args=[g.presupuesto.pk])).text

    assert texto(elemento(html, "[data-sin-partidas]")) == (
        f"{g.presupuesto.nombre} aún no tiene partidas de control: habla con control de obra."
    )
    assert "data-programar" not in html and 'name="lote"' not in html


def _las_dos_hojas(client, presupuesto, lote) -> tuple[str, str]:
    """La hoja del programa y la de avance del lote."""
    args = [presupuesto.pk, lote.pk]
    return (
        client.get(reverse("programa:lote", args=args)).text,
        client.get(reverse("avance:lote", args=args)).text,
    )


def test_sin_partidas_en_el_presupuesto_las_dos_hojas_del_lote_nombran_al_presupuesto(client):
    g = arboleda(con_partidas=False)
    (lote, *_) = vigente.lotes(g.presupuesto)
    client.force_login(g.residente)

    programa, avance = _las_dos_hojas(client, g.presupuesto, lote)

    assert lote.nombre == "Entrega de Edificio 1"
    aviso = "Arboleda sintético aún no tiene partidas de control: habla con control de obra."
    assert texto(elemento(programa, "[data-sin-partidas]")) == aviso
    assert texto(elemento(avance, "[data-sin-partidas]")) == aviso


def test_sin_lotes_ni_partidas_la_hoja_del_programa_nombra_al_presupuesto(client):
    g = arboleda(nivel_de_lotificacion=None, con_partidas=False)
    client.force_login(g.residente)

    html = client.get(reverse("programa:presupuesto", args=[g.presupuesto.pk])).text

    assert texto(elemento(html, "[data-sin-partidas]")) == (
        "Arboleda sintético aún no tiene partidas de control: habla con control de obra."
    )


def test_el_lote_sin_partidas_las_dos_hojas_lo_nombran_si_el_presupuesto_si_tiene(client, g):
    control = _con_rol("control-de-obra", g.obra)
    lote = g.muros(3).lote
    for partida in (g.cimentacion(3), g.muros(3)):
        partidas.quitar(control, partida)
    client.force_login(g.residente)

    programa, avance = _las_dos_hojas(client, g.presupuesto, lote)
    otra = client.get(_url_del_lote(g.muros(2))).text

    aviso = "Entrega de Edificio 3 aún no tiene partidas de control: habla con control de obra."
    assert texto(elemento(programa, "[data-sin-partidas]")) == aviso
    assert texto(elemento(avance, "[data-sin-partidas]")) == aviso
    # Control: la hoja de un lote con partidas no lo dice y pinta sus renglones.
    assert "data-sin-partidas" not in otra
    assert "Muros" in texto(elemento(otra, f"#partida-{g.muros(2).pk}"))
    assert "Cimentación" in texto(elemento(otra, f"#partida-{g.cimentacion(2).pk}"))


def test_un_lote_retirado_lo_dice_sin_el_aviso_de_las_partidas(client, g):
    lote = g.muros(3).lote
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del Edificio 3 se va
    client.force_login(g.residente)

    html = client.get(reverse("programa:lote", args=[g.presupuesto.pk, lote.pk])).text

    assert (
        "Este lote ya no está en la versión vigente: su programa se ve, pero ya no se edita ni "
        "cuenta." in texto(elemento(html, "#contenido"))
    )
    assert "data-sin-partidas" not in html
    assert "aún no tiene partidas de control" not in html


def test_la_lista_de_lotes_cuenta_las_actividades_y_filtra_por_etapa(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 25)
    programar(g.residente, g.obra, g.cimentacion(1), 2, 50)
    programar(g.residente, g.obra, g.muros(2), 1, 25)
    primera = ficha_del_lote.nueva_etapa(g.obra, "Primera")
    ficha_del_lote.cambiar(g.muros(1).lote, manzana=None, etapa=primera)
    client.force_login(g.residente)
    url = reverse("programa:presupuesto", args=[g.presupuesto.pk])

    todos = client.get(url).text
    filtrado = client.get(url, {"etapa": primera.pk}).text

    assert "2 actividades" in todos and "1 actividad<" in todos and "sin actividades" in todos
    assert "Entrega de Edificio 1" in filtrado and "Entrega de Edificio 2" not in filtrado


def test_la_obra_dice_que_semanas_faltan_por_programar(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 25)
    client.force_login(g.residente)

    html = client.get(reverse("programa:obra", args=[g.obra.pk])).text

    assert "Falta el programa de la semana del 02/11/2026" in html
    assert f'href="{reverse("programa:presupuesto", args=[g.presupuesto.pk])}"' in html
    assert "1 actividad<" in html


# Las listas cuentan solo las actividades que cuentan (#799, ADR 0013). Caso base: Muros del
# Edificio 1 a 50 % el 26/10 y Cimentación a 50 % el 02/11; Muros del Edificio 2 a 25, 50 y 75 %
# el 26/10, el 02/11 y el 09/11; un destajo autorizado con Muros del 1 y del 2 en su alcance.


def _caso_base(g):
    programar(g.residente, g.obra, g.muros(1), 1, 50)
    programar(g.residente, g.obra, g.cimentacion(1), 2, 50)
    for n, paso in ((1, 25), (2, 50), (3, 75)):
        programar(g.residente, g.obra, g.muros(2), n, paso)
    de_un_contratista(g, BLOCK, g.muros(1), g.muros(2))


def _en_la_obra(client, g, quien=None) -> str:
    """Lo que dice el renglón del presupuesto en la pantalla de la obra."""
    client.force_login(quien or g.residente)
    html = client.get(reverse("programa:obra", args=[g.obra.pk])).text
    return texto(elemento(html, f"[data-presupuesto={g.presupuesto.pk}]"))


def _lista_de_lotes(client, g, quien=None) -> str:
    client.force_login(quien or g.residente)
    return client.get(reverse("programa:presupuesto", args=[g.presupuesto.pk])).text


def _del_lote(html: str, lote) -> str:
    """Lo que dice el renglón del lote en la lista de lotes, sin su nombre ni su clasificación."""
    renglon = elemento(html, f"[data-lote={lote.pk}]")
    return texto(renglon).removeprefix(f"{lote.nombre} Sin manzana · Sin etapa ")


def _lotes(g) -> dict:
    return {1: g.muros(1).lote, 2: g.muros(2).lote, 3: g.muros(3).lote}


def test_lo_pendiente_no_cuenta_en_la_obra_ni_en_la_lista_de_lotes(client, g):
    _caso_base(g)
    lotes = _lotes(g)
    nombre = g.presupuesto.nombre_con_tipo
    # Control: hoy, todas cuentan.
    antes = _lista_de_lotes(client, g)
    assert _en_la_obra(client, g) == f"{nombre} 5 actividades"
    assert [_del_lote(antes, lotes[n]) for n in (1, 2, 3)] == [
        "2 actividades · 1 de contratistas",
        "3 actividades · 3 de contratistas",
        "sin actividades",
    ]

    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # Muros y Cimentación del 1

    despues = _lista_de_lotes(client, g)
    assert _en_la_obra(client, g) == f"{nombre} 3 actividades"
    assert [_del_lote(despues, lotes[n]) for n in (1, 2, 3)] == [
        "ninguna cuenta: retiradas o pendientes",
        "3 actividades · 3 de contratistas",
        "sin actividades",
    ]
    assert "de contratistas" not in elemento(despues, f"[data-lote={lotes[1].pk}]")
    # Dirección lee lo mismo que el residente.
    assert _en_la_obra(client, g, g.direccion) == f"{nombre} 3 actividades"
    de_direccion = _lista_de_lotes(client, g, g.direccion)
    assert [_del_lote(de_direccion, lotes[n]) for n in (1, 2, 3)] == [
        _del_lote(despues, lotes[n]) for n in (1, 2, 3)
    ]


def test_lo_movido_de_lote_no_cuenta(client, g):
    _caso_base(g)
    lotes = _lotes(g)

    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())

    html = _lista_de_lotes(client, g)
    assert _del_lote(html, lotes[1]) == "1 actividad"
    assert _del_lote(html, lotes[2]) == "3 actividades · 3 de contratistas"
    assert _en_la_obra(client, g) == f"{g.presupuesto.nombre_con_tipo} 4 actividades"


def test_lo_retirado_no_cuenta(client, g):
    _caso_base(g)
    programar(g.residente, g.obra, g.muros(3), 1, 25)
    lotes = _lotes(g)
    nombre = g.presupuesto.nombre_con_tipo
    assert _en_la_obra(client, g) == f"{nombre} 6 actividades"  # control: hoy cuenta

    publicar_sintetico(g.obra, modificado_en_opus())  # Edificio 3 pierde «Muros»

    html = _lista_de_lotes(client, g)
    assert _del_lote(html, lotes[3]) == "ninguna cuenta: retiradas o pendientes"
    assert _del_lote(html, lotes[1]) == "2 actividades · 1 de contratistas"
    assert _en_la_obra(client, g) == f"{nombre} 5 actividades"


def test_el_lote_retirado_conserva_su_total_aparte_y_la_obra_no_lo_suma(client, g):
    _caso_base(g)
    programar(g.residente, g.obra, g.muros(3), 1, 25)
    retirado = g.muros(3).lote

    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del Edificio 3 se va

    html = _lista_de_lotes(client, g)
    seccion = elemento(html, "[data-retirados]")
    assert "1 lote retirado con actividades" in texto(seccion)
    assert texto(elemento(seccion, f"[data-lote-retirado={retirado.pk}]")) == (
        "Entrega de Edificio 3 1 actividad · retirado"
    )
    nuevo = next(lote for lote in vigente.lotes(g.presupuesto) if lote.nombre.endswith(" 4"))
    assert texto(elemento(html, f"[data-lote={nuevo.pk}]")).endswith(" sin actividades")
    assert _en_la_obra(client, g) == f"{g.presupuesto.nombre_con_tipo} 5 actividades"


def test_el_presupuesto_con_solo_actividades_que_no_cuentan_dice_sin_actividades(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 50)
    programar(g.residente, g.obra, g.cimentacion(1), 2, 50)
    lotes = _lotes(g)

    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())  # las dos quedan pendientes

    client.force_login(g.residente)
    obra = client.get(reverse("programa:obra", args=[g.obra.pk])).text
    assert texto(elemento(obra, f"[data-presupuesto={g.presupuesto.pk}]")) == (
        f"{g.presupuesto.nombre_con_tipo} sin actividades"
    )
    assert texto(elemento(obra, "[data-falta-el-programa]")).startswith(
        "Falta el programa de las semanas del 26/10/2026 y del 02/11/2026"
    )
    html = _lista_de_lotes(client, g)
    assert _del_lote(html, lotes[1]) == "ninguna cuenta: retiradas o pendientes"
    assert _del_lote(html, lotes[3]) == "sin actividades"  # control: sin nada programado


def _presupuestos_del_programa(client, g) -> str:
    client.force_login(g.residente)
    html = client.get(reverse("programa:obra", args=[g.obra.pk])).text
    return elemento(html, "[data-presupuestos]")


def test_con_los_dos_tipos_la_obra_agrupa_sus_presupuestos_vivienda_primero(client, g):
    """La urbanización se llama «Accesos»: por nombre iría antes que «Arboleda sintético»."""
    accesos = publicar_sintetico(g.obra, de_otro_archivo("Accesos")).presupuesto
    programar(g.residente, g.obra, g.muros(1), 1, 25)

    lista = _presupuestos_del_programa(client, g)

    vivienda, urbanizacion = elementos(lista, "[data-grupo]")
    assert re.findall(r'data-grupo="([^"]*)"', lista) == ["Vivienda", "Urbanización"]
    assert ">Vivienda <" in elemento(vivienda, "[data-banda]")
    assert ">Urbanización <" in elemento(urbanizacion, "[data-banda]")
    de_vivienda = elemento(vivienda, f"[data-presupuesto={g.presupuesto.pk}]")
    assert f"{g.presupuesto.nombre} · Vivienda<" in de_vivienda and "1 actividad<" in de_vivienda
    de_accesos = elemento(urbanizacion, f"[data-presupuesto={accesos.pk}]")
    assert "Accesos · Urbanización<" in de_accesos and "sin actividades" in de_accesos
    assert "sin lotes" not in lista


def test_con_un_solo_tipo_la_obra_no_agrupa_sus_presupuestos(client):
    g = arboleda(nivel_de_lotificacion=None)
    accesos = publicar_sintetico(g.obra, de_otro_archivo("Accesos")).presupuesto

    lista = _presupuestos_del_programa(client, g)

    assert "data-grupo" not in lista and "data-banda" not in lista
    assert re.findall(r'data-presupuesto="(\d+)"', lista) == [
        str(accesos.pk),
        str(g.presupuesto.pk),
    ]
    assert "Accesos · Urbanización<" in elemento(lista, f"[data-presupuesto={accesos.pk}]")
    assert f"{g.presupuesto.nombre} · Urbanización<" in lista
    assert "sin lotes" not in lista


def test_en_masa_lo_que_se_rechaza_en_un_lote_se_avisa_y_no_detiene_a_los_demas(
    client, archivos_en_memoria
):
    obra = crear_obra()
    control = _con_rol("control-de-obra", obra, "control")
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=10)
    muro_pb = next(p for p in vigente.posiciones(presupuesto) if p.nombre == "Muro PB")
    terminado = muro_pb.partidas[3]
    capturar_con_foto(
        archivos_en_memoria, control, obra, [terminado], 100, maistro=el_maistro(obra)
    )
    client.force_login(control)
    url = reverse("programa:en_masa", args=[presupuesto.pk])

    formulario = elemento(client.get(url).text, "[data-lotes]")
    respuesta = client.post(
        url,
        {
            "lote": [lote.pk for lote in vigente.lotes(presupuesto)],
            "semana": semana(1).isoformat(),
            f"paso-{muro_pb.clave}": "100",
        },
        follow=True,
    )

    assert formulario.count('name="lote"') == 10
    assert " checked>" not in formulario
    assert [programado(p) for p in muro_pb.partidas].count({1: 100}) == 9
    assert programado(terminado) == {}
    assert _mensajes(respuesta) == [
        "Programa guardado para la semana del 26/10/2026: 9 actividades de 1 partida.",
        f"«Muro PB»: no se programó en 1 de 10 lotes. Ya está al 100 %: {terminado.lote.nombre}.",
    ]


def test_en_masa_la_semana_en_curso_no_se_ofrece_ni_se_acepta(client, g):
    control = _con_rol("control-de-obra", g.obra, "control-2")
    client.force_login(control)
    muros = vigente.posicion(g.muros(1))
    url = reverse("programa:en_masa", args=[g.presupuesto.pk])

    def programar_en_la(n: int):
        datos = {"lote": [g.muros(1).lote_id], "semana": semana(n).isoformat()}
        return client.post(url, {**datos, f"paso-{muros.clave}": "50"}, follow=True)

    semanas = elemento(client.get(url).text, "[data-semanas]")
    en_curso = programar_en_la(0)
    despues_de_la_ultima = programar_en_la(5)
    ultima = programar_en_la(4)

    assert re.findall(r'value="([^"]*)"', semanas) == [semana(n).isoformat() for n in (1, 2, 3, 4)]
    assert re.findall(r"<span>([^<]*)</span>", semanas) == ["26/10", "02/11", "09/11", "16/11"]
    for rechazada in (en_curso, despues_de_la_ultima):
        assert texto(elemento(rechazada.text, "[data-error]")) == (
            "Elige una de las 4 semanas siguientes a la en curso."
        )
    # Borde: la del 16/11 es la última que se acepta.
    assert "data-error" not in ultima.text
    assert programado(g.muros(1)) == {4: 50}


# ADR 0004: quien no ve el programa no entra; quien lo ve sin capturarlo, sin controles.


def _pantallas(g) -> list[str]:
    muros = g.muros(1)
    return [
        reverse("programa:obra", args=[g.obra.pk]),
        reverse("programa:presupuesto", args=[g.presupuesto.pk]),
        _url_del_lote(muros),
        reverse("programa:en_masa", args=[g.presupuesto.pk]),
    ]


@pytest.mark.parametrize("clave", ["almacenista", "contabilidad", None])
def test_quien_no_ve_el_programa_no_entra(client, g, clave):
    usuario = _con_rol(clave, g.obra) if clave else crear_usuario("sin-rol")
    client.force_login(usuario)

    for url in _pantallas(g):
        assert client.get(url).status_code == 403, url


@pytest.mark.parametrize("clave", ["compras", "direccion"])
def test_quien_ve_el_programa_sin_capturarlo_ve_la_hoja_sin_controles(client, g, clave):
    muros = g.muros(1)
    client.force_login(getattr(g, clave))
    _, presupuesto, lote, en_masa = _pantallas(g)

    html = client.get(lote).text

    assert "Muros" in html and "Esta semana" in html
    assert 'type="radio"' not in html and "Guardar el programa" not in html
    assert client.post(lote, {_campo(muros, 1): "50"}).status_code == 403
    lista = client.get(presupuesto).text
    assert "Programar en varios lotes" not in lista
    # Control: la misma lista, a la misma persona, sí le trae los lotes.
    assert muros.lote.nombre in elemento(lista, f"[data-lote={muros.lote_id}]")
    assert client.get(en_masa).status_code == 403
    envio = {
        "lote": [muros.lote_id],
        "semana": semana(1).isoformat(),
        f"paso-{vigente.posicion(muros).clave}": "50",
    }
    assert client.post(en_masa, envio).status_code == 403
    assert programado(muros) == {}


@pytest.mark.parametrize("clave", ["residente", "control-de-obra"])
def test_quien_captura_el_programa_entra_a_varios_lotes_y_guarda(client, g, clave):
    usuario = g.residente if clave == "residente" else _con_rol(clave, g.obra, "control-3")
    muros = g.muros(2)
    client.force_login(usuario)
    _, presupuesto, _, en_masa = _pantallas(g)

    entrada = elemento(client.get(presupuesto).text, "[data-a-varios-lotes]")
    respuesta = client.post(
        en_masa,
        {
            "lote": [muros.lote_id],
            "semana": semana(1).isoformat(),
            f"paso-{vigente.posicion(muros).clave}": "50",
        },
    )

    assert texto(entrada) == "Programar en varios lotes"
    assert f'href="{en_masa}"' in entrada
    assert client.get(en_masa).status_code == 200
    assert respuesta.status_code == 302
    assert programado(muros) == {1: 50}


def test_ninguna_pantalla_del_programa_muestra_importes_ni_a_quien_ve_costos(client, g):
    # «Cimentación» de cada edificio: 13,360.80 en Opus; cada edificio, 17,896.80. Dirección lo
    # ve todo, la bolsa incluida; con control de obra, también captura (y entra en masa).
    asignar(g.direccion, "control-de-obra", g.obra)
    programar(g.direccion, g.obra, g.cimentacion(1), 1, 50)
    client.force_login(g.direccion)
    assert muestra_monto(
        client.get(
            reverse("presupuesto:renglon", args=[g.presupuesto.pk, g.cimentacion(1).renglon_id])
        ),
        D("13360.80"),
    )

    for url in _pantallas(g):
        respuesta = client.get(url)
        assert respuesta.status_code == 200, url
        assert not muestra_monto(respuesta, D("13360.80")), url
        assert not muestra_monto(respuesta, D("17896.80")), url
        assert "$" not in respuesta.text, url


def test_la_hoja_agrupa_por_etiqueta_con_la_banda_comun_y_lo_de_todo_el_edificio_al_final(client):
    obra = crear_obra()
    control = _con_rol("control-de-obra", obra, "control")
    diez = edificio_1_con_diez(obra, control)  # Cimentación, de todo el edificio, va primero
    client.force_login(control)

    html = client.get(_url_del_lote(diez[0])).text

    grupos = elementos(elemento(html, "#hoja-del-programa"), "[data-grupo]")
    assert [re.search(r'data-grupo="([^"]*)"', g).group(1) for g in grupos] == [
        "PB",
        "N1",
        "N2",
        "Todo el edificio",
    ]
    banda = elemento(grupos[-1], "[data-banda]")
    assert "Todo el edificio" in banda
    assert elemento(banda, "[data-cuenta]").endswith(">3</span>")
    assert re.findall(r">(Cimentación|Muros|Pintura)<", grupos[-1]) == [
        "Cimentación",
        "Muros",
        "Pintura",
    ]


def test_en_masa_la_lista_agrupa_las_partidas_por_etiqueta_con_lo_de_todo_el_edificio_al_final(
    client,
):
    obra = crear_obra()
    control = _con_rol("control-de-obra", obra, "control")
    diez = edificio_1_con_diez(obra, control)  # Cimentación, de todo el edificio, va primero
    client.force_login(control)
    url = reverse("programa:en_masa", args=[diez[0].presupuesto.pk])

    lista = elemento(client.get(url).text, "[data-partidas]")

    grupos = elementos(lista, "[data-grupo]")
    assert [
        (texto(elemento(g, "[data-etiqueta]")), texto(elemento(g, "[data-cuenta]"))) for g in grupos
    ] == [("PB", "3"), ("N1", "2"), ("N2", "2"), ("Todo el edificio", "3")]
    assert [texto(n).split(" · ")[0] for n in elementos(grupos[-1], "[data-nombre]")] == [
        "Cimentación",
        "Muros",
        "Pintura",
    ]
    # Ninguna es concepto: cada una es su propio agrupador y va sola, sin encabezado.
    assert "data-agrupador" not in lista
    assert len(elementos(lista, "[data-bloque]")) == len(elementos(lista, "[data-partida]")) == 10
