"""El alcance de un contrato con contratista cuando una versión de Opus dejó una partida de la
posición vigente y sin lote, arriba del nivel de lotificación.

En «Elige la posición» (spec #546, #550), la celda «Lotes» cuenta las que la posición sí tiene en
un lote, la posición sin ninguna en un lote dice «Fuera de los lotes», y lo sin etiqueta se rotula
por el presupuesto, no por su primera posición. En el detalle del contrato con contratista (spec
#600, punto 2), si el renglón pliega sus lotes y qué rótulo lleva lo sin etiqueta se decide por el
presupuesto y los lotes del alcance guardado, no por el lote de la partida que identifica la
posición."""

import re
from decimal import Decimal as D

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from compras.tests.utiles import arboleda
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    publicar_sintetico,
    unica_cimentacion_fuera_de_los_lotes,
)
from subcontratos import contratos
from subcontratos.tests.utiles import autorizado, con_alcance, contrato, en_lotes
from tests.elementos import elemento, elementos
from tests.elementos import texto as _texto

pytestmark = pytest.mark.django_db

FUERA = "Fuera de los lotes"


def _control():
    return get_user_model().objects.get(username="control")


def _posicion(g, nombre: str):
    return next(p for p in vigente.posiciones(g.presupuesto) if p.nombre == nombre)


def _pagina(client, elegido) -> str:
    client.force_login(_control())
    respuesta = client.get(reverse("subcontratos:alcance", args=[elegido.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _lotes(html: str, clave: int) -> str:
    return _texto(elemento(elemento(html, f'[data-posicion="{clave}"]'), "[data-lotes]"))


def _bandas(html: str) -> list[str]:
    """Las etiquetas de las bandas de la tabla, sin su cuenta."""
    return [
        _texto(re.sub(r"<span[^>]*data-cuenta.*?</span>", "", elemento(g, "[data-banda]")))
        for g in elementos(html, "[data-grupo]")
    ]


def test_con_una_replica_fuera_cuenta_los_dos_lotes_que_le_quedan(client):
    g = arboleda()
    cimentacion, muros = _posicion(g, "Cimentación"), _posicion(g, "Muros")
    elegido = contrato(g.obra, _control())
    publicar_sintetico(g.obra, arriba_de_los_lotes(13))

    html = _pagina(client, elegido)

    assert _lotes(html, cimentacion.clave) == "2 lotes"
    assert _lotes(html, muros.clave) == "3 lotes"


def test_con_la_de_la_rama_modelo_fuera_cuenta_sus_replicas_y_rotula_todo_el_edificio(client):
    g = arboleda()
    cimentacion, muros = _posicion(g, "Cimentación"), _posicion(g, "Muros")
    elegido = contrato(g.obra, _control())
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))

    html = _pagina(client, elegido)

    assert _lotes(html, cimentacion.clave) == "2 lotes"
    assert _lotes(html, muros.clave) == "3 lotes"
    assert _bandas(html) == ["Todo el edificio"]


def test_en_el_contrato_cuenta_los_lotes_del_alcance_guardado(client):
    g = arboleda()
    cimentacion, muros = _posicion(g, "Cimentación"), _posicion(g, "Muros")
    elegido = contrato(g.obra, _control())
    con_alcance(elegido, cimentacion, D("250"), 2, 3)
    con_alcance(elegido, muros, D("90"), 1)
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))

    html = _pagina(client, elegido)

    assert _lotes(html, cimentacion.clave) == "en el contrato · 2 lotes"
    assert _lotes(html, muros.clave) == "en el contrato · 1 lote"


def test_la_posicion_sin_ninguna_en_un_lote_dice_fuera_de_los_lotes(client):
    g = arboleda()
    cimentacion, muros = _posicion(g, "Cimentación"), _posicion(g, "Muros")
    elegido = contrato(g.obra, _control())
    unica_cimentacion_fuera_de_los_lotes(g.obra, _control())
    assert vigente.posiciones(g.presupuesto)[0].nombre == "Cimentación"

    html = _pagina(client, elegido)

    assert _lotes(html, cimentacion.clave) == FUERA
    assert _lotes(html, muros.clave) == "3 lotes"
    assert _bandas(html) == ["Todo el edificio"]


def test_la_posicion_sin_ninguna_en_un_lote_ya_en_el_contrato_no_cuenta_lotes(client):
    """Su alcance guardado trae la partida que quedó fuera: no es un lote que contar."""
    g = arboleda()
    cimentacion, muros = _posicion(g, "Cimentación"), _posicion(g, "Muros")
    elegido = contrato(g.obra, _control())
    con_alcance(elegido, cimentacion, D("250"), 1)
    con_alcance(elegido, muros, D("90"), 1, 2)
    unica_cimentacion_fuera_de_los_lotes(g.obra, _control())

    html = _pagina(client, elegido)

    assert _lotes(html, cimentacion.clave) == "en el contrato"
    # Control: la que sigue en sus lotes cuenta los de su alcance.
    assert _lotes(html, muros.clave) == "en el contrato · 2 lotes"


def test_en_urbanizacion_la_banda_dice_sin_area_y_la_celda_va_vacia(client):
    g = arboleda(nivel_de_lotificacion=None)
    sin_etiqueta = vigente.posiciones(g.presupuesto)[0]
    partidas.etiquetar(_control(), g.presupuesto, {sin_etiqueta.partidas[0]: ""})
    posiciones = vigente.posiciones(g.presupuesto)
    elegido = contrato(g.obra, _control())
    con_alcance_sin_lotes = posiciones[1]
    contratos.editar(
        elegido.creado_por,
        elegido,
        contratos.Entra(con_alcance_sin_lotes.clave, con_alcance_sin_lotes.partidas, D("40")),
    )

    html = _pagina(client, elegido)

    assert "Sin área" in _bandas(html)
    assert _lotes(html, posiciones[0].clave) == ""
    # Control: la que está en el contrato sí dice algo en su celda.
    assert _lotes(html, con_alcance_sin_lotes.clave) == "en el contrato"
    assert FUERA not in html


# El detalle del contrato con contratista (#600, punto 2).


def _detalle(client, elegido) -> str:
    client.force_login(_control())
    respuesta = client.get(reverse("subcontratos:contrato", args=[elegido.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _renglon(html: str, nombre: str) -> str:
    """El renglón del alcance de esa posición en el detalle."""
    (renglon,) = [
        r
        for r in elementos(html, "[data-renglon]")
        if _texto(elemento(r, "[data-posicion]")) == nombre
    ]
    return renglon


def _plegado(renglon: str) -> list[str]:
    """Lo que dicen los plegados de lotes del renglón; vacío si los lista sueltos."""
    return [_texto(s) for s in elementos(renglon, "[data-cuenta-de-lotes]")]


def _lotes_del_renglon(renglon: str) -> list[str]:
    return [_texto(li) for li in elementos(renglon, "[data-lote-del-alcance]")]


def _montos(html: str) -> tuple[str, list[str]]:
    """El monto del contrato y el subtotal de cada grupo, como los pinta el detalle."""
    total = _texto(elemento(elemento(html, "[data-total-del-alcance]"), "[data-etiqueta=Monto]"))
    return total, [
        _texto(elemento(g, "[data-subtotal-monto]")) for g in elementos(html, "[data-grupo]")
    ]


def test_el_detalle_pliega_los_lotes_de_la_posicion_con_la_de_la_rama_modelo_fuera(client):
    g = arboleda()
    cimentacion = _posicion(g, "Cimentación")
    elegido = contrato(g.obra, _control())
    con_alcance(elegido, cimentacion, D("250"), 1, 2, 3)
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))

    html = _detalle(client, elegido)

    renglon = _renglon(html, "Cimentación")
    assert _plegado(renglon) == ["3 lotes"]
    assert len(_lotes_del_renglon(renglon)) == 3
    assert _bandas(html) == [f"{g.presupuesto.nombre} › Todo el edificio"]


def test_el_detalle_pliega_cada_posicion_con_su_propia_cuenta(client):
    g = arboleda()
    cimentacion, muros = _posicion(g, "Cimentación"), _posicion(g, "Muros")
    elegido = contrato(g.obra, _control())
    con_alcance(elegido, cimentacion, D("250"), 1, 2, 3)
    con_alcance(elegido, muros, D("90"), 1, 2)
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))

    html = _detalle(client, elegido)

    assert _plegado(_renglon(html, "Cimentación")) == ["3 lotes"]
    assert _plegado(_renglon(html, "Muros")) == ["2 lotes"]


def test_el_detalle_de_un_presupuesto_sin_lotes_lista_suelto_bajo_sin_area(client):
    g = arboleda(nivel_de_lotificacion=None)
    sin_etiqueta = vigente.posiciones(g.presupuesto)[0]
    partidas.etiquetar(_control(), g.presupuesto, {sin_etiqueta.partidas[0]: ""})
    sin_etiqueta = vigente.posiciones(g.presupuesto)[0]
    elegido = contrato(g.obra, _control())
    contratos.editar(
        elegido.creado_por,
        elegido,
        contratos.Entra(sin_etiqueta.clave, sin_etiqueta.partidas, D("40")),
    )

    html = _detalle(client, elegido)

    renglon = _renglon(html, sin_etiqueta.nombre)
    assert _plegado(renglon) == []
    # Control: el renglón sí lista su partida, suelta.
    assert len(_lotes_del_renglon(renglon)) == 1
    assert _bandas(html) == [f"{g.presupuesto.nombre} › Sin área"]


def test_sin_ningun_lote_en_el_contrato_lo_sin_etiqueta_sigue_bajo_todo_el_edificio(client):
    """Del alcance de «Cimentación», la única posición del contrato con contratista, sale su único
    lote: al renglón ya no le queda ninguna partida × lote, y lo sin etiqueta sigue bajo «Todo el
    edificio» porque su presupuesto tiene lotes."""
    g = arboleda()
    cimentacion = _posicion(g, "Cimentación")
    elegido = con_alcance(contrato(g.obra, _control()), cimentacion, D("250"), 1)
    autorizado(elegido, _control(), g.direccion)
    sale = contratos.Sale(en_lotes(cimentacion, 1))
    contratos.autorizar_cambio(
        g.direccion, contratos.proponer_cambio(_control(), elegido, "Sale el edificio 1", sale)
    )

    html = _detalle(client, elegido)

    renglon = _renglon(html, "Cimentación")
    assert _lotes_del_renglon(renglon) == []
    assert "Salieron 1" in _texto(renglon)  # control: el renglón sigue, con lo que salió
    assert _bandas(html) == [f"{g.presupuesto.nombre} › Todo el edificio"]


def test_publicar_la_version_no_cambia_el_monto_ni_el_subtotal(client):
    g = arboleda()
    cimentacion, muros = _posicion(g, "Cimentación"), _posicion(g, "Muros")
    elegido = contrato(g.obra, _control())
    con_alcance(elegido, cimentacion, D("250.30"), 1, 2, 3)
    con_alcance(elegido, muros, D("90.70"), 1, 2)
    antes = _montos(_detalle(client, elegido))
    assert antes == ("$932.30", ["$932.30"])  # 3 × 250.30 + 2 × 90.70

    publicar_sintetico(g.obra, arriba_de_los_lotes(23))

    assert _montos(_detalle(client, elegido)) == antes


def test_en_su_lote_viejo_la_que_quedo_fuera_dice_lo_mismo_que_la_que_ya_es_de_otro_lote(client):
    """Las reglas de avance ya distinguen la que quedó fuera de los lotes de la que ya es de otro
    lote (#853); el alcance dice de las dos lo que decía: «en otro lote», y el envío la rechaza con
    la misma frase."""
    g = arboleda()
    cimentacion = _posicion(g, "Cimentación")
    elegido = con_alcance(contrato(g.obra, _control()), cimentacion, D("250"), 1, 2)
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))

    renglon = _renglon(_detalle(client, elegido), "Cimentación")
    with pytest.raises(contratos.ContratoRechazado) as rechazo:
        contratos.enviar(_control(), elegido)

    del_1, del_2 = elementos(renglon, "[data-lote-del-alcance]")
    frase = "«Cimentación · Entrega de Edificio 1» ya es de otro lote: no entra al alcance en este."
    assert "Entrega de Edificio 1" in _texto(del_1)
    assert _texto(elemento(del_1, "[data-lote-no-entra]")) == "en otro lote"
    assert _texto(elemento(del_1, "[data-por-que-no-entra]")) == frase
    assert str(rechazo.value) == frase
    # Control: la réplica del Edificio 2, en su lote, entra y no lleva rótulo.
    assert "Entrega de Edificio 2" in _texto(del_2)
    assert "data-lote-no-entra" not in del_2


def test_en_la_pantalla_del_renglon_su_lote_viejo_dice_en_otro_lote(client):
    """«Elige los lotes» también pliega la que quedó fuera de los lotes en «en otro lote», como
    el detalle y el envío: los demás lectores de las reglas dicen lo que decían (revisión de
    #853, V1 y P2)."""
    g = arboleda()
    cimentacion = _posicion(g, "Cimentación")
    elegido = con_alcance(contrato(g.obra, _control()), cimentacion, D("250"), 1, 2)
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))
    client.force_login(_control())

    respuesta = client.get(reverse("subcontratos:renglon", args=[elegido.pk, cimentacion.clave]))

    assert respuesta.status_code == 200
    opciones = [_texto(o) for o in elementos(respuesta.text, "[data-opcion]")]
    (del_1,) = [o for o in opciones if "Entrega de Edificio 1" in o]
    assert del_1 == "Entrega de Edificio 1 en otro lote: no entra"
    assert "fuera de los lotes: no entra" not in respuesta.text
    # Control: la réplica del Edificio 2, en su lote, entra: su casilla no dice que no.
    (del_2,) = [o for o in opciones if "Entrega de Edificio 2" in o]
    assert "no entra" not in del_2
