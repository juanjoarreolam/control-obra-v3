"""Pantallas de la requisición propuesta (#217): se genera desde el programa de suministros, se
edita y se envía en la pantalla de la requisición, y enviada la ve compras con su origen. Hoy es
el martes 20/10/2026 (`conftest`): la semana 1 es la del 26/10/2026. En la obra sintética la
explosión de «Muros» en cada lote lleva 4 bulto de cemento gris (MAT-CEM)."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from almacen.models import TipoDeDocumento
from avance.tests.utiles import el_maistro
from compras import requisiciones
from compras.models import EstadoDeRequisicion, RenglonDeRequisicion, Requisicion
from compras.tests.utiles import arboleda
from config import pendientes
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_usuario
from programa.tests.test_suministros import _congelada
from programa.tests.utiles import programar, semana
from tests.elementos import elemento, elementos, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _suministros(g) -> str:
    return reverse("programa:suministros", args=[g.obra.pk]) + f"?semana={semana(1).isoformat()}"


def _generar(client, g, **datos):
    datos = {"semana": semana(1).isoformat(), **datos}
    return client.post(reverse("programa:generar_propuesta", args=[g.obra.pk]), datos)


def _requisicion(propuesta) -> str:
    return reverse("compras:requisicion", args=[propuesta.pk])


def _en_su_lote(propuesta, renglon) -> str:
    """La propuesta abierta en el insumo y el lote del renglón, donde sale lo suyo."""
    return f"{_requisicion(propuesta)}?insumo={renglon.insumo_id}&lote={renglon.lote_id}"


def test_el_residente_genera_la_propuesta_desde_suministros_y_la_revisa(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    assert "Generar requisición propuesta" in client.get(_suministros(g)).text

    respuesta = _generar(client, g)

    propuesta = Requisicion.objects.get(estado=EstadoDeRequisicion.PROPUESTA)
    assert respuesta.url == _requisicion(propuesta)
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")
    html = client.get(_en_su_lote(propuesta, cemento)).text
    assert "Requisición propuesta" in elemento(html, "[data-titulo]")
    assert "Origen: programa, semana del 26/10/2026" in elemento(html, "[data-meta]")
    assert "La propuso el programa" in elemento(html, "[data-seguimiento]")
    assert "Propuesto: 4 bulto" in elemento(html, f"#renglon-{cemento.pk}")
    assert texto(elemento(html, "[data-editar-insumo]")) == "Editar cantidades"
    assert "Descartar propuesta" in elemento(html, "[data-descartar]")
    assert "Enviar a compras" in elemento(html, "[data-enviar]")
    assert "cambió" not in html
    suministros = client.get(_suministros(g)).text
    assert "Ver la requisición propuesta" in suministros and "Generarla de nuevo" in suministros


def test_generarla_de_nuevo_pide_confirmacion_y_descarta_la_anterior(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    anterior = Requisicion.objects.get()

    confirmacion = _generar(client, g)

    assert confirmacion.status_code == 200
    assert "Descartarla y generar otra" in confirmacion.text
    assert Requisicion.objects.get() == anterior
    respuesta = _generar(client, g, reemplazar="1")
    nueva = Requisicion.objects.get()
    assert nueva != anterior and respuesta.url == _requisicion(nueva)


def test_sin_nada_que_requisitar_lo_dice_y_no_genera(client, g):
    client.force_login(g.residente)

    respuesta = _generar(client, g, semana=semana(2).isoformat())

    assert not Requisicion.objects.exists()
    assert "no deja nada que requisitar" in client.get(respuesta.url).text


def test_una_semana_que_no_es_visible_no_se_genera(client, g):
    client.force_login(g.residente)

    assert _generar(client, g, semana=semana(5).isoformat()).status_code == 404
    assert _generar(client, g, semana="mañana").status_code == 404


def test_compras_ve_el_programa_pero_no_genera_ni_ve_la_propuesta_sin_enviar(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()
    client.force_login(g.compras)

    suministros = client.get(_suministros(g)).text
    cemento = elemento(suministros, f"[data-insumo={g.insumo('MAT-CEM').pk}]")
    assert "Cemento gris" in cemento  # sí ve el programa de suministros
    # Ya hay propuesta: quien genera vería «Ver la requisición propuesta» y «Generarla de nuevo».
    assert reverse("programa:generar_propuesta", args=[g.obra.pk]) not in suministros
    assert "Generarla de nuevo" not in suministros
    assert _requisicion(propuesta) not in suministros
    assert _generar(client, g, reemplazar="1").status_code == 403
    assert client.get(_requisicion(propuesta)).status_code == 403
    lista = client.get(reverse("compras:requisiciones", args=[g.obra.pk])).text
    assert "Aún no hay requisiciones enviadas" in lista
    assert "Requisición propuesta" not in lista and _requisicion(propuesta) not in lista
    assert pendientes.contar(g.compras) == 0  # nada por pedir hasta enviarla


def test_quien_no_tiene_rol_en_la_obra_no_genera(client, g):
    otro = crear_usuario("residente-de-otra")
    asignar(otro, "residente", arboleda(obra="Los Fresnos", sufijo="-f").obra)
    client.force_login(otro)

    assert _generar(client, g).status_code == 403


def test_si_el_programa_cambia_la_pantalla_lo_avisa_y_marca_los_renglones(client, g):
    uno, dos = g.muros(1), g.muros(2)
    programar(g.residente, g.obra, uno, 1, 50)
    programar(g.residente, g.obra, dos, 1, 50)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()

    programar(g.residente, g.obra, uno, 1, 100)

    html = client.get(_requisicion(propuesta)).text
    aviso = elemento(html, "[data-aviso-del-programa]")
    assert "El programa de esta semana cambió desde que se generó la propuesta" in aviso
    assert f'href="{_suministros(g)}"' in aviso
    # Los 3 insumos de Muros 1 piden otra cantidad; los de Muros 2, no.
    for clave in ("MAT-CEM", "MAT-ARE", "EQ-REV"):
        del_1 = propuesta.renglones.get(insumo__clave=clave, partida=uno)
        del_2 = propuesta.renglones.get(insumo__clave=clave, partida=dos)
        en_el_1 = elemento(client.get(_en_su_lote(propuesta, del_1)).text, "[data-partidas]")
        en_el_2 = elemento(client.get(_en_su_lote(propuesta, del_2)).text, "[data-partidas]")
        renglon = elemento(en_el_1, f"#renglon-{del_1.pk}")
        assert renglon.count("El programa cambió lo que pide este cargo.") == 1
        assert f'id="renglon-{del_2.pk}"' not in en_el_1 and f'id="renglon-{del_2.pk}"' in en_el_2
        assert "cambió" not in en_el_2


def test_quitar_lo_programado_al_100_marca_la_propuesta_ya_generada(client, g, archivos_en_memoria):
    muros = g.muros(1)
    programar(g.residente, g.obra, muros, 1, 50)
    programar(g.residente, g.obra, muros, 2, 100)
    client.force_login(g.residente)
    _generar(client, g, semana=semana(2).isoformat())
    propuesta = Requisicion.objects.get()
    assert {(r.insumo.clave, r.cantidad) for r in propuesta.renglones.filter(partida=muros)} == {
        ("MAT-CEM", D("2")),
        ("MAT-ARE", D("0.4")),
        ("EQ-REV", D("1")),
    }
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [muros], 100, maistro=el_maistro(g.obra)
    )
    # Control: el avance capturado después de generar no es un cambio del programa.
    assert "data-aviso-del-programa" not in client.get(_requisicion(propuesta)).text

    client.post(
        reverse("programa:lote", args=[g.presupuesto.pk, muros.lote_id]),
        {f"paso-{muros.pk}-{semana(2).isoformat()}": ""},
    )

    html = client.get(_requisicion(propuesta)).text
    assert texto(elemento(html, "[data-aviso-del-programa]")).startswith(
        "El programa de esta semana cambió desde que se generó la propuesta: los renglones "
        "marcados piden ahora otra cantidad."
    )
    for clave in ("MAT-CEM", "MAT-ARE", "EQ-REV"):
        renglon = propuesta.renglones.get(insumo__clave=clave, partida=muros)
        en_su_lote = client.get(_en_su_lote(propuesta, renglon)).text
        assert "El programa cambió lo que pide este cargo." in elemento(
            en_su_lote, f"#renglon-{renglon.pk}"
        )


def _con_la_regla_de_antes(propuesta, g, avance: int) -> None:
    """Reescribe lo que la propuesta guardó al generarse como lo guardaba antes de que el paso
    anterior fuera el mayor entre la semana anterior y el avance: Muros del Edificio 1 con el
    `avance` dado y su necesidad de 25 a 100 %."""
    uno = g.muros(1)
    necesidad = {"MAT-CEM": "3", "MAT-ARE": "0.6", "EQ-REV": "1.5"}
    propuesta.programa = {
        "necesidades": {f"{g.insumo(c).pk}:{uno.pk}": n for c, n in necesidad.items()},
        "avance": {f"{uno.pk}:{uno.lote_id}": avance},
    }
    propuesta.save(update_fields=["programa"])


@pytest.mark.parametrize("avance", [75, 0])
def test_una_propuesta_de_antes_avisa_si_su_avance_rebasaba_la_semana_anterior(client, g, avance):
    uno = g.muros(1)
    _congelada(g, uno, 0, 25)
    programar(g.residente, g.obra, uno, 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()
    _con_la_regla_de_antes(propuesta, g, avance)

    html = client.get(_requisicion(propuesta)).text

    assert "Requisición propuesta" in elemento(html, "[data-titulo]")
    marcados = 0
    for clave in ("MAT-CEM", "MAT-ARE", "EQ-REV"):
        renglon = propuesta.renglones.get(insumo__clave=clave)
        en_su_lote = elemento(client.get(_en_su_lote(propuesta, renglon)).text, "[data-partidas]")
        marcados += elemento(en_su_lote, f"#renglon-{renglon.pk}").count(
            "El programa cambió lo que pide este cargo."
        )
    if avance == 75:  # de 75 a 100 % pide ahora 1, 0.2 y 0.5: los 3 renglones
        aviso = texto(elemento(html, "[data-aviso-del-programa]"))
        assert (
            "El programa de esta semana cambió desde que se generó la propuesta: los renglones "
            "marcados piden ahora otra cantidad."
        ) in aviso
        assert marcados == 3
    else:  # de 25 a 100 %, lo mismo que guardó
        assert "data-aviso-del-programa" not in html and "cambió" not in html
        assert marcados == 0


def test_si_su_semana_ya_paso_no_ofrece_generarla_de_nuevo(client, g, time_machine):
    uno = g.muros(1)
    programar(g.residente, g.obra, uno, 1, 50)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()
    programar(g.residente, g.obra, uno, 1, 100)
    # Dos semanas después, la del 26/10 ya no es una de las visibles: no se puede generar.
    time_machine.move_to(datetime.datetime(2026, 11, 10, 15, tzinfo=datetime.UTC), tick=False)

    html = client.get(_requisicion(propuesta)).text

    aviso = elemento(html, "[data-aviso-del-programa]")
    assert "El programa de esta semana cambió desde que se generó la propuesta" in aviso
    assert "Generarla de nuevo" not in html and "?semana=" not in html
    assert "Su semana ya pasó: ya no se genera de nuevo." in aviso


def _editar(client, propuesta, renglon, cantidad: str, motivo: str = ""):
    """«Editar cantidades» del insumo del renglón, en su lote: escribe `cantidad` en su campo y
    guarda este insumo."""
    url = f"{_en_su_lote(propuesta, renglon)}&editar=1"
    campo = f"cantidad-{renglon.pk}"
    assert f'name="{campo}"' in elemento(client.get(url).text, f"#renglon-{renglon.pk}")
    return client.post(url, {campo: cantidad, "motivo": motivo}, follow=True)


def test_editar_la_cantidad_por_pantalla_pide_motivo_si_sube_y_rebasa(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")

    respuesta = _editar(client, propuesta, cemento, "5")

    assert "Rebasa el saldo por requisitar por 1 bulto: escribe el motivo." in texto(
        elemento(respuesta.text, "[data-motivo]")
    )
    cemento.refresh_from_db()
    assert cemento.cantidad == D("4")
    _editar(client, propuesta, cemento, "5", motivo="Merma")
    cemento.refresh_from_db()
    assert (cemento.cantidad, cemento.motivo_de_exceso) == (D("5"), "Merma")


def test_bajar_lo_propuesto_conserva_lo_que_propuso_el_programa_y_su_cargo(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")

    respuesta = _editar(client, propuesta, cemento, "3")

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    renglon = elemento(respuesta.text, f"#renglon-{cemento.pk}")
    assert "Propuesto: 4 bulto" in texto(elemento(renglon, "[data-propuesto]"))
    assert texto(elemento(renglon, "[data-cantidad]")) == "3 bulto"
    cemento.refresh_from_db()
    assert (cemento.partida, cemento.lote, cemento.cantidad_propuesta) == (
        g.muros(1),
        g.muros(1).lote,
        D("4"),
    )


def test_con_el_saldo_ya_enviado_por_otro_lo_que_no_pasa_de_lo_propuesto_no_pide_motivo(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()
    cemento = propuesta.renglones.get(insumo__clave="MAT-CEM")
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    enviada = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], g.insumo("MAT-CEM"), D("4"))
    requisiciones.enviar(otro, enviada)

    a_tres = _editar(client, propuesta, cemento, "3")

    assert mensajes(a_tres.text) == ["Cemento gris: 1 cantidad cambiada."]
    cemento.refresh_from_db()
    assert (cemento.cantidad, cemento.motivo_de_exceso) == (D("3"), "")

    a_cinco = _editar(client, propuesta, cemento, "5")

    assert "Rebasa el saldo por requisitar por 5 bulto: escribe el motivo." in texto(
        elemento(a_cinco.text, "[data-motivo]")
    )
    cemento.refresh_from_db()
    assert cemento.cantidad == D("3")


def test_enviada_la_ve_compras_con_su_origen_y_queda_por_pedir(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()

    client.post(reverse("compras:enviar", args=[propuesta.pk]))

    propuesta.refresh_from_db()
    assert propuesta.estado == EstadoDeRequisicion.ENVIADA and propuesta.pedida_por == g.residente
    client.force_login(g.compras)
    lista = client.get(reverse("compras:requisiciones", args=[g.obra.pk])).text
    assert "R-1" in lista and "origen: programa, semana del 26/10/2026" in lista
    html = client.get(_requisicion(propuesta)).text
    assert "Origen: programa, semana del 26/10/2026" in elemento(html, "[data-meta]")
    assert pendientes.contar(g.compras) == 1  # lo por pedir de la obra


def test_descartada_por_pantalla_no_queda_rastro(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get()

    respuesta = client.post(reverse("compras:descartar", args=[propuesta.pk]), follow=True)

    assert "Propuesta descartada." in respuesta.text
    assert not Requisicion.objects.exists() and not RenglonDeRequisicion.objects.exists()


def test_con_su_borrador_abierto_el_residente_ve_tambien_la_propuesta(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    client.post(reverse("compras:nueva", args=[g.obra.pk]))
    _generar(client, g)

    lista = client.get(reverse("compras:requisiciones", args=[g.obra.pk])).text

    assert "Seguir con mi borrador" in lista
    assert "Requisición propuesta · semana del 26/10/2026" in lista


def test_ni_la_confirmacion_ni_la_propuesta_muestran_importes_ni_a_quien_ve_costos(client, g):
    # «Cimentación» de cada edificio: 13,360.80 en Opus; cada edificio, 17,896.80.
    asignar(g.direccion, "residente", g.obra)  # ve costos y genera
    programar(g.residente, g.obra, g.cimentacion(1), 1, 100)
    client.force_login(g.direccion)
    _generar(client, g)
    propuesta = Requisicion.objects.get()

    for respuesta in (_generar(client, g), client.get(_requisicion(propuesta))):
        assert respuesta.status_code == 200
        assert not muestra_monto(respuesta, D("13360.80"))
        assert not muestra_monto(respuesta, D("17896.80"))
        assert "$" not in respuesta.text


def test_lo_propuesto_se_muestra_en_la_unidad_en_que_se_propuso(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 100)  # cemento: 4 bulto; arena: 0.8 m3
    cemento = g.insumo("MAT-CEM")
    saco = unidades.definir(g.compras, cemento, "saco", D("0.0672"))
    unidades.anotar(cemento, TipoDeDocumento.REQUISICION, saco)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get(estado=EstadoDeRequisicion.PROPUESTA)

    en_sacos = propuesta.renglones.get(insumo=cemento)
    en_m3 = propuesta.renglones.get(insumo__clave="MAT-ARE")

    def propuesto(renglon) -> str:
        html = client.get(_en_su_lote(propuesta, renglon)).text
        return elemento(elemento(html, f"#renglon-{renglon.pk}"), "[data-propuesto]")

    # 4 bulto son 59.523809… saco: a los 4 decimales de la captura.
    assert "Propuesto: 59.5238 saco" in propuesto(en_sacos)
    assert "Propuesto: 0.8 m3" in propuesto(en_m3)


def _en_otra_unidad(client, propuesta, renglon, cantidad: str, unidad):
    """«Editar cantidades» del insumo del renglón, en su lote: elige `unidad` en el selector del
    insumo, escribe `cantidad` en su campo (como sin JavaScript) y guarda este insumo."""
    url = f"{_en_su_lote(propuesta, renglon)}&editar=1"
    selector = elemento(client.get(url).text, f"[data-selector-de-unidad={renglon.insumo_id}]")
    assert f'value="{unidad.pk}"' in selector
    datos = {f"cantidad-{renglon.pk}": cantidad, "unidad": str(unidad.pk)}
    return client.post(url, datos, follow=True)


def _lo_del_renglon(client, propuesta, renglon) -> tuple[str, str]:
    """Su cantidad y lo propuesto, como los dice su renglón en su lote."""
    renglon = elemento(client.get(_en_su_lote(propuesta, renglon)).text, f"#renglon-{renglon.pk}")
    return texto(elemento(renglon, "[data-cantidad]")), texto(elemento(renglon, "[data-propuesto]"))


def test_pasar_lo_propuesto_a_otra_unidad_no_cambia_su_cargo_ni_lo_que_propuso_el_programa(
    client, g
):
    programar(g.residente, g.obra, g.muros(1), 1, 100)  # cemento: 4 bulto
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get(estado=EstadoDeRequisicion.PROPUESTA)
    renglon = propuesta.renglones.get(insumo=cemento)
    assert _lo_del_renglon(client, propuesta, renglon) == ("4 bulto", "Propuesto: 4 bulto")

    respuesta = _en_otra_unidad(client, propuesta, renglon, "200", kilo)

    assert mensajes(respuesta.text) == ["Cemento gris: 1 cantidad cambiada."]
    assert _lo_del_renglon(client, propuesta, renglon) == (
        "200 kilo = 4 bulto",
        "Propuesto: 200 kilo",
    )
    renglon.refresh_from_db()
    assert (renglon.partida, renglon.lote, renglon.cantidad_propuesta) == (
        g.muros(1),
        g.muros(1).lote,
        D("4"),
    )


def test_lo_propuesto_en_otra_unidad_se_lee_a_los_decimales_de_la_captura(client, g):
    programar(g.residente, g.obra, g.muros(1), 1, 75)  # cemento: 3 bulto
    cemento = g.insumo("MAT-CEM")
    caja = unidades.definir(g.compras, cemento, "caja", D("7"))
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get(estado=EstadoDeRequisicion.PROPUESTA)
    renglon = propuesta.renglones.get(insumo=cemento)

    # 3 bulto son 0.428571… caja.
    _en_otra_unidad(client, propuesta, renglon, "0.4286", caja)

    assert _lo_del_renglon(client, propuesta, renglon) == (
        "0.4286 caja = 3.0002 bulto",
        "Propuesto: 0.4286 caja",
    )


# Por insumo (#632): la lista dice lo propuesto de cada insumo y sus marcas.


def _del_insumo(html: str, insumo, marca: str) -> str | None:
    """El texto de `marca` en el insumo de la lista; None si no la lleva."""
    suyo = elemento(elemento(html, "[data-insumos]"), f'[data-insumo="{insumo.pk}"]')
    return texto(elemento(suyo, marca)) if marca.strip("[]") in suyo else None


def _de_muros_en_los_edificios_1_y_2(client, g, paso=100):
    programar(g.residente, g.obra, g.muros(1), 1, paso)
    programar(g.residente, g.obra, g.muros(2), 1, paso)
    client.force_login(g.residente)
    _generar(client, g)
    return Requisicion.objects.get(estado=EstadoDeRequisicion.PROPUESTA)


def test_la_lista_dice_lo_propuesto_de_cada_insumo_y_cada_renglon_lo_suyo(client, g):
    propuesta = _de_muros_en_los_edificios_1_y_2(client, g)
    cemento = g.insumo("MAT-CEM")
    html = client.get(_requisicion(propuesta)).text

    assert _del_insumo(html, cemento, "[data-total]") == "8 bulto"
    assert _del_insumo(html, cemento, "[data-propuesto]") == "Propuesto: 8"
    del_1 = propuesta.renglones.get(insumo=cemento, partida=g.muros(1))
    en_el_1 = client.get(_en_su_lote(propuesta, del_1)).text
    assert texto(elemento(elemento(en_el_1, f"#renglon-{del_1.pk}"), "[data-propuesto]")) == (
        "Propuesto: 4 bulto"
    )

    # Bajando el del Edificio 1, lo propuesto sigue.
    requisiciones.editar_cantidades(g.residente, propuesta, cemento, {del_1.pk: D("3")})
    html = client.get(_requisicion(propuesta)).text
    assert _del_insumo(html, cemento, "[data-total]") == "7 bulto"
    assert _del_insumo(html, cemento, "[data-propuesto]") == "Propuesto: 8"

    # Lo agregado a mano suma al total, no a lo propuesto, y su renglón no dice «Propuesto».
    (a_mano,) = requisiciones.agregar(propuesta, [g.cimentacion(1)], cemento, D("1"))
    html = client.get(_requisicion(propuesta)).text
    assert _del_insumo(html, cemento, "[data-total]") == "8 bulto"
    assert _del_insumo(html, cemento, "[data-propuesto]") == "Propuesto: 8"
    en_el_1 = client.get(_en_su_lote(propuesta, a_mano)).text
    assert "Propuesto" not in elemento(en_el_1, f"#renglon-{a_mano.pk}")
    # Control: el propuesto del mismo lote sí lo dice, aunque se bajó.
    assert "Propuesto: 4 bulto" in elemento(en_el_1, f"#renglon-{del_1.pk}")


def test_agregar_por_partida_donde_el_programa_propuso_suma_y_sigue_diciendo_lo_propuesto(
    client, g
):
    """ADR 0026: un solo renglón, que conserva lo propuesto y se sigue marcando si el programa
    cambia; donde el programa no propuso el insumo, lo agregado va aparte, sin «Propuesto»."""
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    client.force_login(g.residente)
    _generar(client, g)
    propuesta = Requisicion.objects.get(estado=EstadoDeRequisicion.PROPUESTA)
    cemento = g.insumo("MAT-CEM")
    propuesto = propuesta.renglones.get(insumo=cemento)
    agregar = reverse("compras:agregar", args=[propuesta.pk])

    for partida, motivo in ((g.muros(1), "Merma"), (g.cimentacion(1), "")):
        respuesta = client.post(
            f"{agregar}?p={partida.pk}&insumo={cemento.pk}",
            {
                f"cantidad-{cemento.pk}": "1",
                f"unidad-{cemento.pk}": "",
                f"motivo-{cemento.pk}": motivo,
            },
        )
        assert respuesta.status_code == 302

    aparte = propuesta.renglones.get(insumo=cemento, partida=g.cimentacion(1))
    assert set(propuesta.renglones.filter(insumo=cemento)) == {propuesto, aparte}
    html = client.get(_en_su_lote(propuesta, propuesto)).text
    sumado = texto(elemento(html, f"#renglon-{propuesto.pk}"))
    assert "5 bulto" in sumado and "Propuesto: 4 bulto" in sumado and "Motivo: Merma" in sumado
    assert "Propuesto" not in elemento(html, f"#renglon-{aparte.pk}")
    assert "cambió" not in html

    programar(g.residente, g.obra, g.muros(1), 1, 50)

    html = client.get(_en_su_lote(propuesta, propuesto)).text
    assert "El programa cambió lo que pide este cargo." in texto(
        elemento(html, f"#renglon-{propuesto.pk}")
    )
    assert "cambió" not in elemento(html, f"#renglon-{aparte.pk}")


def test_con_renglones_en_unidades_distintas_lo_propuesto_va_en_la_de_opus(client, g):
    propuesta = _de_muros_en_los_edificios_1_y_2(client, g)
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    del_1 = propuesta.renglones.get(insumo=cemento, partida=g.muros(1))
    # Los dos propuestos, en kilo: 150 (3 bulto) el del Edificio 1 y 200 (4 bulto) el del 2.
    requisiciones.editar_cantidades(
        g.residente, propuesta, cemento, {del_1.pk: D("150")}, unidad=kilo
    )
    # Y uno agregado a mano en la de Opus.
    requisiciones.agregar(propuesta, [g.cimentacion(1)], cemento, D("1.5"))

    html = client.get(_requisicion(propuesta)).text

    # En la unidad de cada uno sumaría 351.5 y lo propuesto, 400.
    assert _del_insumo(html, cemento, "[data-total]") == "8.5 bulto"
    assert _del_insumo(html, cemento, "[data-propuesto]") == "Propuesto: 8"


def test_con_todos_sus_renglones_en_otra_unidad_lo_propuesto_va_en_ella(client, g):
    propuesta = _de_muros_en_los_edificios_1_y_2(client, g)
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    del_1 = propuesta.renglones.get(insumo=cemento, partida=g.muros(1))
    # 150 kilo (3 bulto) el del Edificio 1; el del 2, convertido: 200 kilo.
    requisiciones.editar_cantidades(
        g.residente, propuesta, cemento, {del_1.pk: D("150")}, unidad=kilo
    )

    html = client.get(_requisicion(propuesta)).text

    # Lo propuesto, 4 bulto en cada uno, son 200 kilo en cada uno; en la de Opus serían 8.
    assert _del_insumo(html, cemento, "[data-total]") == "350 kilo"
    assert _del_insumo(html, cemento, "[data-propuesto]") == "Propuesto: 400"


def test_un_borrador_no_dice_propuesto_en_ningun_insumo(client, g):
    propuesta = _de_muros_en_los_edificios_1_y_2(client, g)
    borrador = requisiciones.crear(g.residente, g.obra)
    for clave in ("MAT-CEM", "MAT-ARE"):
        requisiciones.agregar(borrador, [g.muros(1)], g.insumo(clave), D("0.5"))

    html = client.get(_requisicion(borrador)).text

    assert "data-insumos" in html and "Propuesto" not in html
    # Control: la propuesta sí, en cada insumo.
    en_la_propuesta = client.get(_requisicion(propuesta)).text
    assert _del_insumo(en_la_propuesta, g.insumo("MAT-ARE"), "[data-propuesto]") == (
        "Propuesto: 1.6"
    )


def test_el_insumo_cuyo_programa_cambio_lleva_la_marca(client, g):
    propuesta = _de_muros_en_los_edificios_1_y_2(client, g)
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    html = client.get(_requisicion(propuesta)).text
    assert "data-programa-cambio" not in html
    assert _del_insumo(html, cemento, "[data-propuesto]") == "Propuesto: 8"  # control

    programar(g.residente, g.obra, g.muros(1), 1, 50)

    html = client.get(f"{_requisicion(propuesta)}?insumo={cemento.pk}").text
    for insumo in (cemento, arena):
        assert _del_insumo(html, insumo, "[data-programa-cambio]") == "el programa cambió"
    lotes = {
        texto(elemento(lote, "[data-nombre]")): "data-programa-cambio" in lote
        for lote in elementos(elemento(html, "[data-lotes]"), "[data-lote]")
    }
    assert lotes == {
        "Todos los lotes 2": False,
        "Entrega de Edificio 1": True,
        "Entrega de Edificio 2": False,
    }
    del_1 = propuesta.renglones.get(insumo=cemento, partida=g.muros(1))
    en_el_1 = client.get(_en_su_lote(propuesta, del_1)).text
    assert "El programa cambió lo que pide este cargo." in texto(
        elemento(en_el_1, f"#renglon-{del_1.pk}")
    )
    # El aviso de arriba de la pantalla sigue.
    assert "El programa de esta semana cambió desde que se generó la propuesta" in texto(
        elemento(html, "[data-aviso-del-programa]")
    )
