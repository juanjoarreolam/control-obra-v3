"""Las viviendas del prototipo y las de la ficha del lote (ticket #203)."""

import pytest
from django.urls import reverse

from cuentas.acciones import Accion
from cuentas.roles import crear_rol
from cuentas.tests.montos import muestra_monto
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto import vigente, viviendas
from presupuesto.tests.utiles import (
    NIVELES_DE_CUATRO,
    con_edificios,
    de_otro_archivo,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
)
from tests.elementos import elemento, mensajes

pytestmark = pytest.mark.django_db

NORTE_Y_SUR = {f"en-{nivel}": "Norte, Sur" for nivel in NIVELES_DE_CUATRO}
MURO = "113.40"  # el importe de cada muro del prototipo, en su renglón del árbol


@pytest.fixture
def arboleda():
    return crear_obra()


@pytest.fixture
def control(arboleda):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", arboleda)
    return usuario


def como(client, clave, *obras):
    usuario = crear_usuario(clave)
    for obra in obras:
        asignar(usuario, clave, obra)
    client.force_login(usuario)
    return client


def _prototipo(presupuesto):
    return reverse("presupuesto:viviendas", args=[presupuesto.pk])


def _ficha(lote):
    return reverse("presupuesto:lote", args=[lote.pk])


def _la_de(lote, etiqueta, orientacion):
    (vivienda,) = [
        v
        for nivel in viviendas.del_lote(lote).niveles
        for v in nivel.viviendas
        if (v.etiqueta, v.orientacion) == (etiqueta, orientacion)
    ]
    return vivienda


def test_control_de_obra_captura_dos_por_nivel_y_cada_uno_de_los_5_lotes_muestra_8_de_las_40(
    client, arboleda, control
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=5)
    client.force_login(control)

    guardado = client.post(_prototipo(presupuesto), NORTE_Y_SUR, follow=True)
    filas = guardado.context["filas"]
    primero = filas[0].lote

    assert mensajes(guardado.text) == [
        f"Viviendas de {presupuesto} guardadas: 8 viviendas por lote en 5 lotes."
    ]
    assert [fila.cuantas for fila in filas] == [8] * 5
    assert guardado.context["total"] == 40
    del_prototipo = elemento(guardado.text, "[data-cuantas-viviendas]")
    assert ">40 viviendas en 5 lotes vigentes<" in del_prototipo
    # Las del lote, no las 40 del presupuesto: la cuenta de su ficha, completa.
    assert ">8 viviendas<" in elemento(client.get(_ficha(primero)).text, "[data-cuantas-viviendas]")
    assert 'value="Norte, Sur"' in guardado.text


def test_dos_viviendas_norte_en_el_mismo_nivel_se_rechazan_y_no_se_guarda_nada(
    client, arboleda, control
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    client.force_login(control)

    rechazado = client.post(_prototipo(presupuesto), {**NORTE_Y_SUR, "en-N2": "Norte, Norte"})

    assert "Dos viviendas «Norte» en N2" in rechazado.text
    assert 'value="Norte, Norte"' in rechazado.text  # vuelve lo capturado para corregirlo
    assert vigente.cuantas_viviendas(vigente.lotes(presupuesto)) == 0


def test_un_nivel_con_mas_de_50_viviendas_se_rechaza_con_su_mensaje_y_vuelve_lo_capturado(
    client, arboleda, control
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    client.force_login(control)
    cincuenta = ", ".join(f"Vista {n}" for n in range(1, 51))

    rechazado = client.post(
        _prototipo(presupuesto), {**NORTE_Y_SUR, "en-N2": f"{cincuenta}, Vista 51"}
    )

    assert mensajes(rechazado.text) == ["N2 trae más de 50 viviendas: un nivel lleva a lo más 50."]
    assert f'value="{cincuenta}, Vista 51"' in elemento(rechazado.text, "#en-N2")
    assert vigente.cuantas_viviendas(vigente.lotes(presupuesto)) == 0
    # Control: con 50 se guarda; 56 por lote son las 50 de N2 y dos en cada uno de los otros tres.
    guardado = client.post(
        _prototipo(presupuesto), {**NORTE_Y_SUR, "en-N2": cincuenta}, follow=True
    )
    assert mensajes(guardado.text) == [
        f"Viviendas de {presupuesto} guardadas: 56 viviendas por lote en 2 lotes."
    ]


def test_quitar_la_sur_de_n3_en_uno_de_10_lotes_lo_deja_en_7_y_el_prototipo_da_12_a_los_otros_9(
    client, arboleda, control
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=10)
    lotes = vigente.lotes(presupuesto)
    excepcion, otro = lotes[5], lotes[6]
    client.force_login(control)
    client.post(_prototipo(presupuesto), NORTE_Y_SUR)

    quitada = client.post(
        _ficha(excepcion), {"quitar_vivienda": _la_de(excepcion, "N3", "Sur").pk}, follow=True
    )
    tres = {f"en-{nivel}": "Norte, Sur, Oriente" for nivel in NIVELES_DE_CUATRO}
    cambiado = client.post(_prototipo(presupuesto), tres, follow=True)
    por_lote = {fila.lote: fila.cuantas for fila in cambiado.context["filas"]}

    de_la_ficha = elemento(quitada.text, "[data-cuantas-viviendas]")
    assert ">7 viviendas " in de_la_ficha
    assert "con excepción" in de_la_ficha
    sin_replicar = (
        f"No se replicaron en 1 lote con excepciones: {excepcion.nombre}. "
        "Ajústalos en su ficha o vuélvelos al prototipo."
    )
    assert mensajes(cambiado.text) == [
        f"Viviendas de {presupuesto} guardadas: 12 viviendas por lote en 9 lotes.",
        sin_replicar,
    ]
    assert por_lote[excepcion] == 7
    assert por_lote[otro] == 12
    assert len(por_lote) == 10
    assert sum(por_lote.values()) == 12 * 9 + 7


def test_en_la_ficha_se_agrega_se_cambia_de_orientacion_y_se_vuelve_al_prototipo(
    client, arboleda, control
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    uno, _ = vigente.lotes(presupuesto)
    client.force_login(control)
    client.post(_prototipo(presupuesto), NORTE_Y_SUR)

    client.post(_ficha(uno), {"agregar_vivienda": "N1", "orientacion": "Oriente"})
    sur = _la_de(uno, "PB", "Sur")
    client.post(_ficha(uno), {"orientar_vivienda": sur.pk, "orientacion": "Poniente"})
    repetida = client.post(
        _ficha(uno), {"agregar_vivienda": "N1", "orientacion": "norte"}, follow=True
    )
    ajustada = [(v.etiqueta, v.orientacion) for v in vigente.viviendas([uno])[uno.pk]]
    vuelta = client.post(_ficha(uno), {"volver_al_prototipo": "1"}, follow=True)

    assert ajustada[:5] == [
        ("PB", "Norte"),
        ("PB", "Poniente"),
        ("N1", "Norte"),
        ("N1", "Sur"),
        ("N1", "Oriente"),
    ]
    assert "Ya hay una vivienda «norte» en N1" in repetida.text
    assert ">8 viviendas<" in elemento(vuelta.text, "[data-cuantas-viviendas]")
    assert "con excepción" not in vuelta.text


def test_sin_niveles_la_ficha_pide_la_orientacion_del_lote_y_cuenta_una_vivienda_por_lote(
    client, arboleda, control
):
    presupuesto = publicar_sintetico(arboleda, nivel_de_lotificacion=2).presupuesto
    uno, *_ = vigente.lotes(presupuesto)
    client.force_login(control)

    ficha = client.get(_ficha(uno))
    client.post(_ficha(uno), {"orientacion_del_lote": "Oriente"})
    prototipo = client.get(_prototipo(presupuesto))

    assert 'name="orientacion_del_lote"' in ficha.text
    assert 'name="en-' not in prototipo.text
    assert (prototipo.context["filas"][0].lote, prototipo.context["filas"][0].cuantas) == (uno, 1)
    assert prototipo.context["total"] == 3
    assert "Oriente" in prototipo.text
    # El campo con la orientación guardada: la lista de sugerencias también trae «Oriente».
    campo = elemento(client.get(_ficha(uno)).text, "#orientacion_del_lote")
    assert 'value="Oriente"' in campo


def test_un_lote_retirado_no_recibe_viviendas_ni_se_ajusta(client, arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=3)
    *_, tres = vigente.lotes(presupuesto)
    client.force_login(control)
    client.post(_prototipo(presupuesto), NORTE_Y_SUR)
    publicar_sintetico(arboleda, con_edificios(2))

    ficha = client.get(_ficha(tres))
    agregar = client.post(
        _ficha(tres), {"agregar_vivienda": "PB", "orientacion": "Oriente"}, follow=True
    )
    prototipo = client.get(_prototipo(presupuesto))

    assert "no recibe viviendas" in ficha.text
    assert 'name="agregar_vivienda"' not in ficha.text
    assert "está retirado" in agregar.text
    assert tres not in [fila.lote for fila in prototipo.context["filas"]]
    assert prototipo.context["total"] == 16


@pytest.mark.parametrize(
    "clave", ["residente", "compras", "almacenista", "direccion", "contabilidad"]
)
def test_quien_no_tiene_el_permiso_de_la_ficha_ve_las_viviendas_y_no_las_cambia(
    client, arboleda, control, clave
):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    uno, _ = vigente.lotes(presupuesto)
    viviendas.guardar_prototipo(control, presupuesto, {"PB": ["Norte", "Sur"]})
    como(client, clave, arboleda)
    norte, sur = _la_de(uno, "PB", "Norte"), _la_de(uno, "PB", "Sur")

    prototipo = client.get(_prototipo(presupuesto))
    ficha = client.get(_ficha(uno))
    posts = [
        client.post(_prototipo(presupuesto), NORTE_Y_SUR),
        client.post(_ficha(uno), {"quitar_vivienda": sur.pk}),
        client.post(_ficha(uno), {"volver_al_prototipo": "1"}),
    ]

    assert "Norte, Sur" in prototipo.text
    assert 'name="en-PB"' not in prototipo.text
    for vivienda, orientacion in ((norte, "Norte"), (sur, "Sur")):
        fila = elemento(ficha.text, f"[data-vivienda={vivienda.pk}]")
        assert ">PB</td>" in fila and f">{orientacion}</td>" in fila
    assert 'name="quitar_vivienda"' not in ficha.text
    assert [p.status_code for p in posts] == [403, 403, 403]
    assert vigente.cuantas_viviendas([uno]) == 2


def test_quien_tenga_la_accion_en_un_rol_propio_captura_las_viviendas(client, arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    admin = crear_administrador("otro-admin")
    rol = crear_rol(admin, nombre="Topografía", permisos=[Accion.EDITAR_LOTES])
    topografo = crear_usuario("topografo")
    asignar_rol(admin, topografo, rol, arboleda)
    client.force_login(topografo)

    client.post(_prototipo(presupuesto), NORTE_Y_SUR)

    assert vigente.cuantas_viviendas(vigente.lotes(presupuesto)) == 16


def test_quien_no_tiene_rol_en_la_obra_no_ve_sus_viviendas(client, arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    como(client, "control-de-obra", crear_obra("Real del Valle"))

    assert client.get(_prototipo(presupuesto)).status_code == 403
    assert client.post(_prototipo(presupuesto), NORTE_Y_SUR).status_code == 403
    assert vigente.cuantas_viviendas(vigente.lotes(presupuesto)) == 0


def test_las_viviendas_se_abren_desde_el_presupuesto_y_uno_sin_lotes_no_las_tiene(
    client, arboleda, control
):
    con_lotes = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    sin_lotes = publicar_sintetico(arboleda, de_otro_archivo()).presupuesto
    client.force_login(control)

    pantalla = client.get(reverse("presupuesto:presupuesto", args=[con_lotes.pk]))
    otra = client.get(reverse("presupuesto:presupuesto", args=[sin_lotes.pk]))

    assert sin_lotes.nivel_de_lotificacion is None
    assert f'href="{_prototipo(con_lotes)}"' in pantalla.text
    assert _prototipo(sin_lotes) not in otra.text
    assert client.get(_prototipo(sin_lotes)).status_code == 404


def test_ni_las_viviendas_del_prototipo_ni_la_ficha_muestran_montos(client, arboleda, control):
    presupuesto = prototipo_de_cuatro_niveles(arboleda, control, edificios=2)
    uno, _ = vigente.lotes(presupuesto)
    viviendas.guardar_prototipo(control, presupuesto, {"PB": ["Norte", "Sur"]})
    como(client, "compras", arboleda)  # ve costos
    (muro, *_) = [p for p in vigente.partidas(presupuesto) if p.lote_id == uno.pk]
    arbol = reverse("presupuesto:renglon", args=[presupuesto.pk, muro.renglon_id])

    assert muestra_monto(client.get(arbol), MURO)
    assert not muestra_monto(client.get(_prototipo(presupuesto)), MURO)
    assert not muestra_monto(client.get(_ficha(uno)), MURO)
