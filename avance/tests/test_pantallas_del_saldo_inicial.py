"""Pantallas del saldo inicial de avance (#195): control de obra lo abre desde el avance de la
obra, lo captura lote por lote con dos atajos y lo cierra una vez; el residente lo consulta y,
mientras está abierto, no captura avance."""

import datetime
import re
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.urls import reverse

from avance import saldo_inicial, views_saldo
from avance.models import CapturaDeAvance, PasoDelSaldoInicial
from avance.tests.rejilla import en_porcentaje, se_captura
from avance.tests.utiles import edificio_1_con_diez, el_maistro
from compras.tests.utiles import arboleda
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.publicacion import subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.test_revision_de_la_rama_sin_lote import (
    DE_LA_RAMA,
    ES_LA_DE_LA_RAMA,
    SALDO_DE_UNA,
)
from presupuesto.tests.utiles import (
    administrador_que_publica,
    archivo_sintetico,
    arriba_de_los_lotes,
    de_los_cuatro_presupuestos,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    muros_dentro_de_la_cimentacion,
    partida_de_opus,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.elementos import elemento, mensajes, texto
from tests.enviados import IDS_CON_NO_EXISTE, NO_SON_PK
from tests.fotos_de_avance import capturar_con_foto, foto_de_avance

pytestmark = pytest.mark.django_db

# Lo que contesta un «copiar» que la pantalla no ofrece.
CADUCO = "El formulario caducó: vuelve a abrirlo."


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def control(g):
    usuario = crear_usuario("control-del-saldo")
    asignar(usuario, "control-de-obra", g.obra)
    return usuario


@pytest.fixture
def abierto(g, control):
    return saldo_inicial.abrir(control, g.obra)


def _url_del_lote(g, edificio: int) -> str:
    return reverse("avance:saldo_del_lote", args=[g.presupuesto.pk, g.muros(edificio).lote_id])


def _pasos(*filas) -> dict:
    return {f"paso-{partida.pk}": paso for partida, paso in filas}


def _paso_marcado(html: str, partida) -> int:
    (paso,) = re.findall(rf'name="paso-{partida.pk}" value="(\d+)" checked', html)
    return int(paso)


def test_control_de_obra_lo_abre_desde_el_avance_de_la_obra(client, g, control):
    client.force_login(control)
    obra = client.get(reverse("avance:obra", args=[g.obra.pk])).content.decode()
    assert reverse("avance:abrir_saldo", args=[g.obra.pk]) in obra

    respuesta = client.post(reverse("avance:abrir_saldo", args=[g.obra.pk]))

    assert respuesta.status_code == 302
    assert respuesta["Location"] == reverse("avance:saldo", args=[g.obra.pk])
    assert saldo_inicial.abierto(g.obra)


def test_no_se_abre_si_ya_hay_capturas_y_la_pantalla_ya_no_lo_ofrece(
    client, g, control, archivos_en_memoria
):
    capturar_con_foto(
        archivos_en_memoria, g.residente, g.obra, [g.muros(1)], 25, maistro=el_maistro(g.obra)
    )
    client.force_login(control)

    obra = client.get(reverse("avance:obra", args=[g.obra.pk])).content.decode()
    respuesta = client.post(reverse("avance:abrir_saldo", args=[g.obra.pk]), follow=True)

    assert reverse("avance:abrir_saldo", args=[g.obra.pk]) not in obra
    assert "ya tiene capturas de avance" in respuesta.content.decode()
    assert saldo_inicial.de(g.obra) is None


def test_el_residente_no_lo_abre(client, g):
    client.force_login(g.residente)

    obra = client.get(reverse("avance:obra", args=[g.obra.pk])).content.decode()

    assert reverse("avance:abrir_saldo", args=[g.obra.pk]) not in obra
    assert client.post(reverse("avance:abrir_saldo", args=[g.obra.pk])).status_code == 403


def test_con_el_saldo_abierto_la_hoja_lo_dice_y_no_captura(client, g, abierto, archivos_en_memoria):
    client.force_login(g.residente)
    url = reverse("avance:lote", args=[g.presupuesto.pk, g.muros(1).lote_id])

    html = client.get(url).content.decode()
    partida = client.get(reverse("avance:partida", args=[g.muros(1).pk])).content.decode()
    # Con el maistro y la foto, el saldo abierto es la única razón para rechazarla.
    mandar = client.post(
        url,
        en_porcentaje(
            [g.muros(1)],
            50,
            foto=[foto_de_avance(archivos_en_memoria, g.obra)],
            maistro=el_maistro(g.obra).pk,
        ),
    )

    assert "saldo inicial de avance" in html
    assert not se_captura(html) and 'name="paso"' not in html
    assert "saldo inicial de avance" in partida and 'name="paso"' not in partida
    error = elemento(mandar.content.decode(), "[data-rechazo]")
    assert "nadie captura avance hasta que lo cierre" in error
    assert not CapturaDeAvance.objects.exists()


def test_el_lote_muestra_sus_partidas_en_el_orden_del_presupuesto_en_0(client, g, abierto, control):
    client.force_login(control)

    html = client.get(_url_del_lote(g, 1)).content.decode()

    assert html.find("Cimentación") < html.find("Muros")
    assert _paso_marcado(html, g.cimentacion(1)) == 0
    assert _paso_marcado(html, g.muros(1)) == 0


def test_se_guarda_y_se_retoma(client, g, abierto, control):
    client.force_login(control)

    client.post(
        _url_del_lote(g, 1), {**_pasos((g.cimentacion(1), 100), (g.muros(1), 50)), "guardar": "1"}
    )
    html = client.get(_url_del_lote(g, 1)).content.decode()

    assert (_paso_marcado(html, g.cimentacion(1)), _paso_marcado(html, g.muros(1))) == (100, 50)


def test_todo_al_100_hasta_esta_partida_no_cambia_las_siguientes(client):
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    diez = edificio_1_con_diez(obra, control)  # Cimentación, Muros, Muro PB, Losa PB, …
    saldo_inicial.abrir(control, obra)
    client.force_login(control)
    url = reverse("avance:saldo_del_lote", args=[diez[0].presupuesto.pk, diez[0].lote_id])
    enviados = {p: 0 for p in diez} | {diez[3]: 50, diez[9]: 25}

    client.post(url, {**_pasos(*enviados.items()), "hasta": str(diez[2].pk)})

    filas = saldo_inicial.filas(diez[0].presupuesto, diez[0].lote)
    assert [f.paso for f in filas] == [100, 100, 100, 50, 0, 0, 0, 0, 0, 25]


def _con_trazo_al_principio_del_edificio_1() -> bytes:
    """El sintético con un agrupador «Trazo» (renglón 100, con un concepto de muro, 200) solo en
    el Edificio 1 y antes de su «Cimentación» y sus «Muros»: ese lote tiene una partida más que
    los otros, al principio."""
    renglones = opus_sintetico.renglones()
    por_id = {r["RenglonDePresupuestoId"]: r for r in renglones}
    muros, muro = por_id[21], por_id[22]  # «Muros» del Edificio 1 y su concepto
    for renglon in renglones:
        if renglon["RenglonDePresupuestoId"] in (21, 23):  # Muros y Cimentación, un lugar abajo
            renglon["Indice"] += 1
    importe = D("113.40")
    renglones += [
        {**muros, "RenglonDePresupuestoId": 100, "Indice": 1, "Descripcion": "Trazo"},
        {**muro, "RenglonDePresupuestoId": 200, "RenglonPadreId": 100, "Cantidad": D("1")},
    ]
    renglones[-2]["Total"] = renglones[-1]["Total"] = importe
    proyecto = opus_sintetico.tablas().proyecto
    return archivo_sintetico(
        renglones=renglones,
        proyecto={**proyecto, "ImporteTotal": proyecto["ImporteTotal"] + importe},
    )


def test_copiar_del_lote_anterior_casa_las_partidas_por_su_posicion(client):
    # Copiar por el orden de los renglones le daría a la Cimentación del Edificio 2 el paso del
    # Trazo del 1, y a sus Muros el de la Cimentación.
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    contenido = _con_trazo_al_principio_del_edificio_1()
    presupuesto = publicar_sintetico(obra, contenido, nivel_de_lotificacion=2).presupuesto
    elegidos = [renglon_de_opus(presupuesto, opus_id) for opus_id in (21, 23, 100)]
    partidas.elegir(control, presupuesto, elegidos)
    saldo_inicial.abrir(control, obra)
    uno, dos, _ = vigente.lotes(presupuesto)
    trazo, cimentacion_1, muros_1 = (f.partida for f in saldo_inicial.filas(presupuesto, uno))
    assert [p.nombre for p in (trazo, cimentacion_1, muros_1)] == ["Trazo", "Cimentación", "Muros"]
    saldo_inicial.guardar(presupuesto, uno, {trazo: 25, cimentacion_1: 100, muros_1: 75})
    cimentacion_2, muros_2 = (f.partida for f in saldo_inicial.filas(presupuesto, dos))
    client.force_login(control)

    client.post(
        reverse("avance:saldo_del_lote", args=[presupuesto.pk, dos.pk]),
        {**_pasos((cimentacion_2, 0), (muros_2, 50)), "copiar": "1"},
    )

    filas = saldo_inicial.filas(presupuesto, dos)
    assert [(f.partida.nombre, f.paso) for f in filas] == [("Cimentación", 100), ("Muros", 75)]


def test_el_primer_lote_no_tiene_de_donde_copiar(client, g, abierto, control):
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 0})
    client.force_login(control)

    primero = client.get(_url_del_lote(g, 1)).content.decode()
    segundo = client.get(_url_del_lote(g, 2)).content.decode()

    assert 'name="copiar"' not in primero
    formulario = elemento(segundo, "[data-saldo-del-lote]")
    assert 'name="copiar"' in formulario and "Entrega de Edificio 1" in formulario


def test_si_el_lote_anterior_no_tiene_nada_guardado_no_se_ofrece_copiar_ni_escribe_nada(
    client, g, abierto, control
):
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50})
    client.force_login(control)

    html = client.get(_url_del_lote(g, 2)).content.decode()
    forzado = client.post(
        _url_del_lote(g, 2),
        {**_pasos((g.cimentacion(2), "25"), (g.muros(2), "75")), "copiar": "1"},
    )

    formulario = elemento(html, "[data-saldo-del-lote]")
    assert 'name="copiar"' not in formulario and "lote anterior" not in formulario
    # Control: los otros botones sí salen.
    assert 'name="guardar"' in formulario and 'name="siguiente"' in formulario
    assert texto(elemento(forzado.content.decode(), "[data-rechazo]")) == CADUCO
    assert _guardados(g, 2) == [0, 50]
    # El del Edificio 3 sí se ofrece: el 2 tiene algo guardado.
    tercero = client.get(_url_del_lote(g, 3)).content.decode()
    assert 'name="copiar"' in elemento(tercero, "[data-saldo-del-lote]")


def test_un_copiar_forzado_en_el_primer_lote_no_escribe_nada(client, g, abierto, control):
    client.force_login(control)
    envio = _pasos((g.muros(1), "75"))

    forzado = client.post(_url_del_lote(g, 1), {**envio, "copiar": "1"})

    assert texto(elemento(forzado.content.decode(), "[data-rechazo]")) == CADUCO
    assert _guardados(g, 1) == [0, 0]

    # Control: lo mismo sin «copiar» sí se guarda.
    client.post(_url_del_lote(g, 1), envio)

    assert _guardados(g, 1) == [0, 75]


def test_copiar_deja_como_estaba_la_que_el_lote_anterior_no_tiene_guardada(
    client, g, abierto, control
):
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.cimentacion(1): 100})
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50})
    client.force_login(control)
    envio = {**_pasos((g.cimentacion(2), "0"), (g.muros(2), "50")), "copiar": "1"}

    client.post(_url_del_lote(g, 2), envio)

    assert _guardados(g, 2) == [100, 50]

    # Control: con Muros en 0 % guardado en el Edificio 1, ese 0 sí se copia.
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.muros(1): 0})
    client.post(_url_del_lote(g, 2), envio)

    assert _guardados(g, 2) == [100, 0]


def test_la_obra_muestra_que_lotes_faltan(client, g, abierto, control):
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.cimentacion(2): 0, g.muros(2): 0})
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()

    assert "Faltan 2 de 3 lotes" in html
    assert texto(elemento(html, f"#saldo-{g.presupuesto.pk}")) == (
        f"{g.presupuesto.nombre} · Vivienda 3"
    )
    for edificio, estado in ((1, "falta"), (2, "guardado"), (3, "falta")):
        renglon = elemento(html, f"[data-lote={g.muros(edificio).lote_id}]")
        assert f'href="{_url_del_lote(g, edificio)}">Entrega de Edificio {edificio}<' in renglon
        assert f">{estado}</span>" in renglon


def _con_la_cimentacion_guardada():
    """Los tres lotes con su única partida, «Cimentación», guardada: 100 %, 50 % y 0 %. Devuelve
    control de obra, el presupuesto y los lotes; «Muros» (renglón 21 de Opus) queda por elegir."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 23)])
    saldo_inicial.abrir(control, obra)
    lotes = list(vigente.lotes(presupuesto))
    for lote, paso in zip(lotes, (100, 50, 0), strict=True):
        (cimentacion,) = saldo_inicial.filas(presupuesto, lote)
        saldo_inicial.guardar(presupuesto, lote, {cimentacion.partida: paso})
    return control, presupuesto, lotes


def _estados(client, presupuesto, lotes) -> tuple[bool, list[str]]:
    """¿Dice la pantalla del saldo que todas se guardaron?, y el estado de cada lote."""
    html = client.get(reverse("avance:saldo", args=[presupuesto.obra_id])).content.decode()
    renglones = [elemento(html, f"[data-lote={lote.pk}]") for lote in lotes]
    return "Todas se guardaron al menos una vez." in elemento(html, "#contenido"), [
        texto(elemento(renglon, "[data-estado-del-saldo]")) for renglon in renglones
    ]


def test_un_lote_guardado_vuelve_a_faltar_si_se_le_agrega_una_partida(client):
    control, presupuesto, lotes = _con_la_cimentacion_guardada()
    client.force_login(control)
    antes = _estados(client, presupuesto, lotes)

    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])  # en los tres
    # Control: el Edificio 2 se vuelve a guardar completo, con sus «Muros» en 0 %.
    _, muros = saldo_inicial.filas(presupuesto, lotes[1])
    saldo_inicial.guardar(presupuesto, lotes[1], {muros.partida: 0})
    despues = _estados(client, presupuesto, lotes)
    html = client.get(reverse("avance:saldo", args=[presupuesto.obra_id])).content.decode()

    assert antes == (True, ["guardado"] * 3)
    assert despues == (False, ["falta", "guardado", "falta"])
    assert "Faltan 2 de 3 lotes por guardar: al cerrar, lo que no se guardó queda en 0." in texto(
        elemento(html, "#contenido")
    )


def _cierre(html: str) -> tuple[str, list[str]]:
    """Con lotes por guardar, el botón que abre la ventana del cierre y lo que ella manda: su
    pregunta y sus botones."""
    abre = elemento(elemento(html, "[data-cierre]"), "[data-abrir-el-cierre]")
    assert 'type="button"' in abre and 'popovertarget="cerrar-saldo"' in abre
    ventana = elemento(html, "#cerrar-saldo")
    assert " popover " in ventana
    return texto(elemento(ventana, "[data-quedan-en-0]")), [
        texto(boton) for boton in re.findall(r"<button.*?</button>", ventana, re.S)
    ]


def test_con_lotes_por_guardar_el_cierre_los_nombra_y_se_confirma(client, g, abierto, control):
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.cimentacion(2): 0, g.muros(2): 0})
    client.force_login(control)
    url = reverse("avance:saldo", args=[g.obra.pk])

    con_dos = client.get(url).content.decode()
    saldo_inicial.guardar(g.presupuesto, g.muros(3).lote, {g.cimentacion(3): 100, g.muros(3): 0})
    con_uno = client.get(url).content.decode()
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.cimentacion(1): 50, g.muros(1): 0})
    con_todo = client.get(url).content.decode()

    assert _cierre(con_dos) == (
        "Quedan en 0 y ya no se podrán guardar aquí: Entrega de Edificio 1 y Entrega de "
        "Edificio 3. El saldo inicial se cierra una sola vez.",
        ["Cerrar con 2 lotes en 0", "Volver"],
    )
    assert _cierre(con_uno) == (
        "Queda en 0 y ya no se podrá guardar aquí: Entrega de Edificio 1. El saldo inicial se "
        "cierra una sola vez.",
        ["Cerrar con 1 lote en 0", "Volver"],
    )
    # Control: con todo guardado, el botón cierra sin preguntar.
    cierre = elemento(con_todo, "[data-cierre]")
    assert "popover" not in cierre
    assert re.search(r'<button type="submit"[^>]*>Cerrar el saldo inicial</button>', cierre)


def test_el_cierre_con_muchos_lotes_en_0_nombra_los_primeros():
    def ubicacion(presupuesto, lote=None):
        lote = lote and SimpleNamespace(nombre=lote)
        return saldo_inicial.Ubicacion(SimpleNamespace(nombre=presupuesto), lote, 2, False)

    def ubicaciones(cuantas):
        return [ubicacion("Vivienda", f"Lote {n:02}") for n in range(1, cuantas + 1)]

    accesos = ubicacion("Accesos")

    assert views_saldo.lo_que_queda_en_0(ubicaciones(6)) == (
        "Lote 01, Lote 02, Lote 03, Lote 04, Lote 05 y Lote 06"
    )
    assert views_saldo.lo_que_queda_en_0([*ubicaciones(16), accesos]) == (
        "Lote 01, Lote 02, Lote 03, Lote 04, Lote 05 y 12 más"
    )
    assert views_saldo.lo_que_queda_en_0([accesos]) == "Accesos"


def test_cerrado_dice_cuantos_lotes_quedaron_en_0(client, g, abierto, control):
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.cimentacion(2): 0, g.muros(2): 25})
    client.force_login(control)
    lotes = [g.muros(n).lote for n in (1, 2, 3)]

    html = client.post(
        reverse("avance:cerrar_saldo", args=[g.obra.pk]), follow=True
    ).content.decode()

    assert texto(elemento(html, "[data-cuantos-faltan]")) == "2 de 3 lotes quedaron en 0."
    assert _estados(client, g.presupuesto, lotes) == (
        False,
        ["quedó en 0", "guardado", "quedó en 0"],
    )
    assert "Faltan" not in elemento(html, "#contenido")


def test_de_un_lote_guardado_en_parte_solo_queda_en_0_lo_que_falta(client):
    control, presupuesto, lotes = _con_la_cimentacion_guardada()
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])  # en los tres
    for lote in lotes[1:]:
        _, muros = saldo_inicial.filas(presupuesto, lote)
        saldo_inicial.guardar(presupuesto, lote, {muros.partida: 0})
    client.force_login(control)

    abierto = client.get(reverse("avance:saldo", args=[presupuesto.obra_id])).content.decode()
    cerrado = client.post(
        reverse("avance:cerrar_saldo", args=[presupuesto.obra_id]), follow=True
    ).content.decode()

    assert _cierre(abierto)[0].startswith(
        f"Queda en 0 y ya no se podrá guardar aquí: lo que falta de {lotes[0].nombre}."
    )
    assert texto(elemento(cerrado, "[data-cuantos-faltan]")) == (
        "1 de 3 lotes quedó en 0, completo o en parte."
    )
    assert _estados(client, presupuesto, lotes) == (
        False,
        ["lo que faltó quedó en 0", "guardado", "guardado"],
    )


def _con_todo_guardado(g) -> list:
    """Los tres lotes de Arboleda con todas sus partidas guardadas al 50 %."""
    lotes = list(vigente.lotes(g.presupuesto))
    for lote in lotes:
        suyas = {f.partida: 50 for f in saldo_inicial.filas(g.presupuesto, lote)}
        saldo_inicial.guardar(g.presupuesto, lote, suyas)
    return lotes


def test_un_lote_guardado_vuelve_a_faltar_si_una_version_le_trae_la_partida_de_otro(
    client, g, abierto, control
):
    """Los «Muros» del Edificio 1, sin réplicas, pasan al 2: su paso se guardó en el 1, así que en
    el 2 falta guardarlo."""
    for opus_id in (11, 31):
        partidas.quitar(control, partida_de_opus(opus_id))
    lotes = _con_todo_guardado(g)
    client.force_login(control)
    antes = _estados(client, g.presupuesto, lotes)

    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())

    muros = partida_de_opus(21)
    assert muros.lote == lotes[1]
    assert vigente.pendientes([muros]) == set()
    assert antes == (True, ["guardado"] * 3)
    assert _estados(client, g.presupuesto, lotes) == (False, ["guardado", "falta", "guardado"])
    # Control: guardada en el 2, ya no falta.
    saldo_inicial.guardar(g.presupuesto, lotes[1], {muros: 50})
    assert _estados(client, g.presupuesto, lotes) == (True, ["guardado"] * 3)


def test_a_un_lote_no_le_falta_la_que_esta_pendiente_para_control_de_obra(
    client, g, abierto, control
):
    """Los «Muros» del Edificio 1, la rama modelo, con réplicas, pasan al 2: ahí quedan pendientes y
    sin guardar. No entran en el saldo mientras sigan así: a ese lote, con las demás guardadas, no
    le falta ninguna."""
    lotes = _con_todo_guardado(g)
    client.force_login(control)

    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())

    muros = partida_de_opus(21)
    assert muros.lote == lotes[1]
    assert vigente.pendientes(vigente.partidas(g.presupuesto)) == {muros.pk}
    assert _estados(client, g.presupuesto, lotes) == (True, ["guardado"] * 3)
    # Control: el renglón del Edificio 2, y solo el suyo, la cuenta como pendiente.
    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).text
    pendientes = [
        "1 pendiente" in texto(elemento(html, f"[data-lote={lote.pk}]")) for lote in lotes
    ]
    assert pendientes == [False, True, False]


def test_con_el_saldo_cerrado_falta_lo_que_no_se_guardo_y_no_lo_que_se_elige_despues(client):
    control, presupuesto, lotes = _con_la_cimentacion_guardada()
    PasoDelSaldoInicial.objects.filter(lote=lotes[2]).delete()  # el Edificio 3, sin guardar
    saldo_inicial.cerrar(control, presupuesto.obra)
    client.force_login(control)

    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, 21)])

    assert _estados(client, presupuesto, lotes) == (
        False,
        ["guardado", "guardado", "quedó en 0"],
    )


def test_con_el_saldo_cerrado_la_guardada_que_una_version_mueve_de_lote_no_quedo_en_0(
    client, g, abierto, control
):
    """Los «Muros» del Edificio 1, sin réplicas, se guardaron y el saldo se cerró; después pasan al
    2. Ahí no faltaron: se guardaron en el lote donde estaban."""
    for opus_id in (11, 31):
        partidas.quitar(control, partida_de_opus(opus_id))
    lotes = _con_todo_guardado(g)
    PasoDelSaldoInicial.objects.filter(lote=lotes[2]).delete()  # el Edificio 3, sin guardar
    saldo_inicial.cerrar(control, g.obra)
    client.force_login(control)

    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())

    muros = partida_de_opus(21)
    assert muros.lote == lotes[1]
    assert vigente.pendientes([muros]) == set()
    # Control: el Edificio 3, que nunca se guardó, sí quedó en 0.
    assert _estados(client, g.presupuesto, lotes) == (
        False,
        ["guardado", "guardado", "quedó en 0"],
    )


def test_guardar_y_seguir_lleva_al_siguiente_lote(client, g, abierto, control):
    client.force_login(control)

    respuesta = client.post(
        _url_del_lote(g, 1), {**_pasos((g.cimentacion(1), 25), (g.muros(1), 50)), "siguiente": "1"}
    )

    assert respuesta["Location"] == _url_del_lote(g, 2)
    assert [f.paso for f in saldo_inicial.filas(g.presupuesto, g.muros(1).lote)] == [25, 50]


def test_cerrar_crea_las_capturas_con_la_fecha_de_corte(client, g, abierto, control, time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.cimentacion(1): 100, g.muros(1): 100})
    client.force_login(control)

    respuesta = client.post(reverse("avance:cerrar_saldo", args=[g.obra.pk]), follow=True)

    html = respuesta.content.decode()
    assert "Saldo inicial cerrado: 2 capturas al 01/10/2026" in html
    assert set(CapturaDeAvance.objects.values_list("fecha", "saldo_inicial", "paso")) == {
        (datetime.date(2026, 10, 1), True, 100)
    }
    assert 'name="paso-' not in client.get(_url_del_lote(g, 1)).content.decode()
    historial = client.get(reverse("avance:partida", args=[g.muros(1).pk])).content.decode()
    assert "01/10/2026 · saldo inicial" in historial


def test_con_partidas_pendientes_la_pantalla_pide_resolverlas_antes_de_cerrar(
    client, g, abierto, control
):
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()
    respuesta = client.post(reverse("avance:cerrar_saldo", args=[g.obra.pk]), follow=True)

    assert "2 partidas de control pendientes" in html
    assert f">{g.presupuesto.nombre} · Vivienda</a>" in elemento(html, "[data-pendientes]")
    assert reverse("presupuesto:partidas", args=[g.presupuesto.pk]) in html
    assert reverse("avance:cerrar_saldo", args=[g.obra.pk]) not in html
    assert any("pendiente" in str(m) for m in respuesta.context["messages"])
    assert saldo_inicial.abierto(g.obra)


def test_al_cerrar_avisa_cuantas_guardadas_se_omitieron(client, g, abierto, control):
    saldo_inicial.guardar(g.presupuesto, g.muros(3).lote, {g.muros(3): 50})
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # el lote del Edificio 3 se va
    client.force_login(control)

    respuesta = client.post(reverse("avance:cerrar_saldo", args=[g.obra.pk]), follow=True)

    mensajes = [str(m) for m in respuesta.context["messages"]]
    assert any("Saldo inicial cerrado: 0 capturas" in m for m in mensajes)
    assert any("1 partida guardada se omitió" in m for m in mensajes), mensajes


def test_con_una_replica_fuera_de_los_lotes_no_se_cierra_hasta_que_vuelve_a_su_lote(
    client, g, abierto, control
):
    """La réplica que una versión deja fuera de los lotes queda pendiente (#486), y con una
    pendiente el saldo no se cierra. Antes se cerraba y la nombraba como omitida (#472)."""
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.cimentacion(1): 25})
    saldo_inicial.guardar(g.presupuesto, g.muros(2).lote, {g.muros(2): 50})
    saldo_inicial.guardar(g.presupuesto, g.muros(3).lote, {g.muros(3): 75})
    # Muros del Edificio 2, una réplica, sube arriba de los lotes; el lote del 3 se va y su Muros
    # pasa al 4.
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4(arriba=11))
    client.force_login(control)
    url = reverse("avance:cerrar_saldo", args=[g.obra.pk])

    rechazo = mensajes(client.post(url, follow=True).content.decode())
    publicar_sintetico(g.obra, muros_del_3_en_el_edificio_4())  # Muros del 2 vuelve a su lote
    cerrado = mensajes(client.post(url, follow=True).content.decode())

    assert rechazo == [
        "«Muros»: pendiente para control de obra tras una versión nueva del presupuesto. El saldo "
        "inicial no se cierra mientras siga así: Por revisar, en las partidas de control, "
        "dice cómo se resuelve."
    ]
    # Control: de vuelta en su lote, su guardada entra con la Cimentación del 1; la del lote que
    # se fue sigue con su aviso.
    assert "Saldo inicial cerrado: 2 capturas al 01/10/2026." in cerrado
    assert (
        "1 partida guardada se omitió: una versión nueva del presupuesto la retiró o la movió de "
        "lote. Su avance se captura donde está hoy." in cerrado
    )


@pytest.mark.parametrize(
    "agrupador",
    [
        pytest.param(11, id="replica-de-muros-del-edificio-2"),
        pytest.param(23, id="cimentacion-de-la-rama-modelo"),
    ],
)
def test_la_unica_pendiente_fuera_de_los_lotes_avisa_y_no_ofrece_cerrar(
    client, g, abierto, control, agrupador
):
    """La pantalla pregunta por las pendientes igual que el cierre (#551): también la que una
    versión dejó fuera de los lotes, que no cae en ningún renglón."""
    publicar_sintetico(g.obra, arriba_de_los_lotes(agrupador))
    client.force_login(control)
    url = reverse("avance:saldo", args=[g.obra.pk])
    cerrar = reverse("avance:cerrar_saldo", args=[g.obra.pk])

    fuera = client.get(url).content.decode()
    publicar_sintetico(g.obra, archivo_sintetico())  # vuelve a su lote
    de_vuelta = client.get(url).content.decode()
    cerrado = mensajes(client.post(cerrar, follow=True).content.decode())

    pendientes = elemento(fuera, "[data-pendientes]")
    assert "1 partida de control pendiente" in pendientes
    assert f">{g.presupuesto.nombre} · Vivienda</a> · 1 pendiente<" in pendientes
    assert reverse("presupuesto:partidas", args=[g.presupuesto.pk]) in pendientes
    cierre = elemento(fuera, "[data-cierre]")
    assert "Cerrar el saldo inicial" not in cierre
    assert cerrar not in fuera
    # Control: de vuelta en su lote, sin aviso, con el botón, y el cierre se hace.
    assert "data-pendientes" not in de_vuelta
    cierre = elemento(de_vuelta, "[data-cierre]")
    assert "Cerrar el saldo inicial" in cierre and cerrar in cierre
    assert any(m.startswith("Saldo inicial cerrado: ") for m in cerrado), cerrado


def test_las_pendientes_dentro_y_fuera_de_los_lotes_se_cuentan_todas(client, g, abierto, control):
    edificio_1, edificio_2 = g.muros(1).lote_id, g.muros(2).lote_id
    # Muros del Edificio 1 dentro de su Cimentación (dos pendientes en su lote) y la Cimentación
    # del Edificio 2, una réplica, arriba de los lotes.
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion(arriba=13))
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()

    pendientes = elemento(html, "[data-pendientes]")
    assert "3 partidas de control pendientes" in pendientes
    assert f">{g.presupuesto.nombre} · Vivienda</a> · 3 pendientes<" in pendientes
    # La columna de cada lote sigue contando las suyas: la de fuera no cae en ninguno.
    assert "2 pendientes" in elemento(html, f"[data-lote={edificio_1}]")
    assert "pendiente" not in elemento(html, f"[data-lote={edificio_2}]")
    assert reverse("avance:cerrar_saldo", args=[g.obra.pk]) not in html


def test_con_el_saldo_cerrado_una_pendiente_ya_no_avisa_que_no_se_puede_cerrar(
    client, g, abierto, control
):
    saldo_inicial.cerrar(control, g.obra)
    publicar_sintetico(g.obra, arriba_de_los_lotes(13))
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()

    assert "data-pendientes" not in html
    assert "no se puede cerrar" not in html
    # Control: la pantalla es la del saldo cerrado, y la obra sí tiene una pendiente.
    assert "Se cerró el" in elemento(html, "#contenido")
    [del_presupuesto] = saldo_inicial.pendientes_de_la_obra(g.obra)
    assert del_presupuesto.presupuesto == g.presupuesto
    assert [str(p) for p in del_presupuesto.partidas] == ["Cimentación"]


def test_la_pantalla_pregunta_una_sola_vez_por_las_pendientes_de_cada_presupuesto(
    client, g, abierto, control, monkeypatch
):
    """Preguntarlo lee las partidas vigentes del presupuesto (`vigente.estado_de_las_partidas`):
    los renglones y el aviso salen de una pregunta."""
    publicar_sintetico(g.obra, arriba_de_los_lotes(13))
    preguntados = []
    de_verdad = vigente.estado_de_las_partidas

    def estado_de_las_partidas(presupuesto, *resto, **opciones):
        preguntados.append(presupuesto)
        return de_verdad(presupuesto, *resto, **opciones)

    monkeypatch.setattr(vigente, "estado_de_las_partidas", estado_de_las_partidas)
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()

    assert "1 partida de control pendiente" in elemento(html, "[data-pendientes]")
    assert preguntados == [g.presupuesto]


def test_el_residente_lo_consulta_sin_capturarlo(client, g, abierto):
    client.force_login(g.residente)

    saldo = client.get(reverse("avance:saldo", args=[g.obra.pk]))
    lote = client.get(_url_del_lote(g, 1))

    assert saldo.status_code == lote.status_code == 200
    assert reverse("avance:cerrar_saldo", args=[g.obra.pk]) not in saldo.content.decode()
    assert 'name="paso-' not in lote.content.decode()
    assert client.post(_url_del_lote(g, 1), _pasos((g.muros(1), 50))).status_code == 403
    assert client.post(reverse("avance:cerrar_saldo", args=[g.obra.pk])).status_code == 403


def test_en_urbanizacion_se_captura_por_presupuesto(client):
    g = arboleda(nivel_de_lotificacion=None)
    control = crear_usuario("control-de-urbanizacion")
    asignar(control, "control-de-obra", g.obra)
    saldo_inicial.abrir(control, g.obra)
    (edificio, *_) = saldo_inicial.filas(g.presupuesto)
    url = reverse("avance:saldo_del_presupuesto", args=[g.presupuesto.pk])
    client.force_login(control)

    resumen = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()
    client.post(url, {f"paso-{edificio.partida.pk}": 75, "guardar": "1"})

    assert url in resumen
    assert saldo_inicial.filas(g.presupuesto)[0].paso == 75


def test_las_pantallas_del_saldo_no_muestran_importes_ni_a_quien_ve_costos(client, g, abierto):
    client.force_login(g.direccion)

    for url in (reverse("avance:saldo", args=[g.obra.pk]), _url_del_lote(g, 1)):
        respuesta = client.get(url)
        assert respuesta.status_code == 200
        assert not muestra_monto(respuesta, D("13360.80"))  # «Cimentación» en Opus
        assert not muestra_monto(respuesta, D("17896.80"))  # cada edificio


def test_el_saldo_de_urbanizacion_no_muestra_importes_ni_a_quien_ve_costos(client):
    g = arboleda(nivel_de_lotificacion=None)  # cada edificio es una partida de 17,896.80
    control = crear_usuario("control-de-urbanizacion")
    asignar(control, "control-de-obra", g.obra)
    saldo_inicial.abrir(control, g.obra)
    client.force_login(g.direccion)

    respuesta = client.get(reverse("avance:saldo_del_presupuesto", args=[g.presupuesto.pk]))

    assert respuesta.status_code == 200
    assert not muestra_monto(respuesta, D("17896.80"))
    assert "$" not in respuesta.content.decode()


def test_sin_permisos_en_la_obra_no_se_ve(client, g, abierto):
    client.force_login(crear_usuario("de-otra-obra"))

    assert client.get(reverse("avance:saldo", args=[g.obra.pk])).status_code == 403
    assert client.get(_url_del_lote(g, 1)).status_code == 403


def test_la_captura_de_un_lote_esta_dentro_de_su_obra_en_la_navegacion(client, g, abierto, control):
    asignar(control, "control-de-obra", crear_obra("Otra obra"))  # con dos, la obra sale de la ruta
    client.force_login(control)

    html = client.get(_url_del_lote(g, 1)).content.decode()

    assert f'href="{reverse("avance:obra", args=[g.obra.pk])}"' in html


def test_antes_de_la_fecha_de_corte_la_pantalla_avisa_en_lugar_del_cierre(
    client, g, control, time_machine
):
    # 30 sep a las 23:30 en la obra: el día anterior al corte (1 oct). Se abre y se guarda igual.
    time_machine.move_to(datetime.datetime(2026, 10, 1, 5, 30, tzinfo=datetime.UTC), tick=False)
    client.force_login(control)
    client.post(reverse("avance:abrir_saldo", args=[g.obra.pk]))
    client.post(_url_del_lote(g, 1), _pasos((g.cimentacion(1), 100), (g.muros(1), 50)))
    aviso = "Se cierra a partir del 01/10/2026, la fecha de corte de la obra."
    cerrar = reverse("avance:cerrar_saldo", args=[g.obra.pk])

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()
    respuesta = client.post(cerrar, follow=True)

    assert _paso_marcado(client.get(_url_del_lote(g, 1)).content.decode(), g.muros(1)) == 50
    cierre = elemento(html, "[data-cierre]")
    assert aviso in cierre
    assert cerrar not in html
    assert aviso in [str(m) for m in respuesta.context["messages"]]
    assert saldo_inicial.abierto(g.obra)
    assert not CapturaDeAvance.objects.exists()

    time_machine.move_to(datetime.datetime(2026, 10, 1, 6, 30, tzinfo=datetime.UTC), tick=False)
    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()
    cierre = elemento(html, "[data-cierre]")
    assert cerrar in cierre and "Cerrar el saldo inicial" in cierre
    assert aviso not in html


def test_con_pendientes_y_antes_del_corte_la_pantalla_dice_desde_cuando_se_cierra(
    client, g, control, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 1, 5, 30, tzinfo=datetime.UTC), tick=False)
    saldo_inicial.abrir(control, g.obra)
    publicar_sintetico(g.obra, muros_dentro_de_la_cimentacion())
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()

    pendientes = elemento(html, "[data-pendientes]")
    assert "2 partidas de control pendientes" in pendientes
    assert reverse("presupuesto:partidas", args=[g.presupuesto.pk]) in pendientes
    cierre = elemento(html, "[data-cierre]")
    assert "Se cierra a partir del 01/10/2026, la fecha de corte de la obra." in cierre
    assert reverse("avance:cerrar_saldo", args=[g.obra.pk]) not in html


def test_las_secciones_van_en_el_orden_comun_de_los_presupuestos(client):
    # Dados de alta «Prototipo 10, Banquetas, Accesos, Prototipo 2»: ni el alta ni el alfabético
    # dan el orden común.
    obra = crear_obra("Los Fresnos")
    control = crear_usuario("control-de-los-fresnos")
    asignar(control, "control-de-obra", obra)
    publicados = de_los_cuatro_presupuestos(obra, control=control)
    saldo_inicial.abrir(control, obra)
    client.force_login(control)

    contenido = elemento(client.get(reverse("avance:saldo", args=[obra.pk])).text, "#contenido")

    por_pk = {p.pk: nombre for nombre, p in publicados.items()}
    secciones = [por_pk[int(pk)] for pk in re.findall(r'<h2 id="saldo-(\d+)"', contenido)]
    assert secciones == ["Prototipo 2", "Prototipo 10", "Accesos", "Banquetas"]
    # El control: dentro de «Prototipo 2», sus lotes siguen en el orden del árbol.
    prototipo_2 = publicados["Prototipo 2"]
    seccion = elemento(contenido, f"[data-saldo-del-presupuesto={prototipo_2.pk}]")
    lotes = vigente.lotes(prototipo_2)
    assert [int(pk) for pk in re.findall(r'data-lote="(\d+)"', seccion)] == [
        lote.pk for lote in lotes
    ]
    assert [lote.nombre for lote in lotes] == [f"Entrega de Edificio {n}" for n in (1, 2, 3)]


AVISO_DE_UNA = (
    "1 partida de control pendiente para control de obra tras una versión nueva del presupuesto: "
    "no entra en el saldo y no se puede cerrar hasta resolverla. Por revisar, en las partidas de "
    "control, dice cómo se resuelve:"
)
AVISO_DE_DOS = (
    "2 partidas de control pendientes para control de obra tras una versión nueva del presupuesto: "
    "no entran en el saldo y no se puede cerrar hasta resolverlas. Por revisar, en las partidas de "
    "control, dice cómo se resuelve cada una:"
)


def test_el_aviso_manda_a_pendientes_a_ver_como_se_resuelve(client, g, abierto, control):
    """La «Cimentación» del Edificio 1, la de la rama modelo, sube arriba de los lotes (#729)."""
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()

    aviso = elemento(html, "[data-pendientes]")
    assert texto(aviso) == f"{AVISO_DE_UNA} Arboleda sintético · Vivienda · 1 pendiente"
    assert f'href="{reverse("presupuesto:partidas", args=[g.presupuesto.pk])}"' in aviso
    assert "Cerrar el saldo inicial" not in elemento(html, "[data-cierre]")
    assert reverse("avance:cerrar_saldo", args=[g.obra.pk]) not in html


def test_el_aviso_de_dos_pendientes_dice_como_se_resuelve_cada_una(client, g, abierto, control):
    publicar_sintetico(g.obra, arriba_de_los_lotes(23, 11))
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()

    aviso = elemento(html, "[data-pendientes]")
    assert texto(aviso) == f"{AVISO_DE_DOS} Arboleda sintético · Vivienda · 2 pendientes"


def test_si_una_version_deja_una_pendiente_antes_de_cerrar_el_rechazo_manda_a_pendientes(
    client, g, abierto, control
):
    client.force_login(control)
    url = reverse("avance:saldo", args=[g.obra.pk])
    # Control de obra abrió la pantalla sin pendientes, con el botón.
    sin_pendientes = client.get(url).content.decode()
    assert "Cerrar el saldo inicial" in elemento(sin_pendientes, "[data-cierre]")
    assert "data-pendientes" not in sin_pendientes
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))

    respuesta = client.post(reverse("avance:cerrar_saldo", args=[g.obra.pk]), follow=True)

    assert mensajes(respuesta.content.decode()) == [
        "«Cimentación»: pendiente para control de obra tras una versión nueva del presupuesto. El "
        "saldo inicial no se cierra mientras siga así: Por revisar, en las partidas de control, "
        "dice cómo se resuelve."
    ]
    assert saldo_inicial.abierto(g.obra)


def test_con_el_saldo_cerrado_la_pendiente_no_trae_el_aviso(client, g, abierto, control):
    saldo_inicial.cerrar(control, g.obra)
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))
    client.force_login(control)

    html = client.get(reverse("avance:saldo", args=[g.obra.pk])).content.decode()

    assert "data-pendientes" not in html
    # Control: la pantalla es la del saldo cerrado, y la partida sí quedó pendiente.
    cerrado = texto(elemento(html, "[data-saldo-cerrado]"))
    assert cerrado.startswith("Se cerró el")
    assert "el avance de cada partida quedó como captura al" in cerrado  # no «sus pasos»
    cimentacion = partida_de_opus(23)
    assert cimentacion.lote is None
    assert vigente.pendientes([cimentacion]) == {cimentacion.pk}


# La revisión antes de publicar, con el saldo inicial de verdad (#730): las pruebas de presupuesto
# no pueden importar el avance.


def _revision(client, g, contenido) -> str:
    """El HTML de revisar `contenido` como versión nueva del presupuesto, sin publicarlo."""
    administrador = administrador_que_publica()
    archivo = subir(administrador, g.obra, "version.json.gz", contenido)
    client.force_login(administrador)
    return client.get(reverse("presupuesto:revisar", args=[archivo.pk])).text


def _parrafo(parte: str) -> str:
    [parrafo] = re.findall(r"<p[^>]*>.*?</p>", parte, re.S)
    return texto(parrafo)


def test_con_el_saldo_abierto_la_revision_avisa_que_no_se_podra_cerrar(client, g, abierto):
    """La «Cimentación» del Edificio 1, la de la rama modelo, sube arriba de los lotes."""
    revision = _revision(client, g, arriba_de_los_lotes(23))

    parte = elemento(revision, DE_LA_RAMA)
    assert _parrafo(parte) == f"{ES_LA_DE_LA_RAMA} {SALDO_DE_UNA}"


def test_con_el_saldo_cerrado_la_revision_no_lo_dice(client, g, abierto, control):
    saldo_inicial.cerrar(control, g.obra)

    revision = _revision(client, g, arriba_de_los_lotes(23))

    assert _parrafo(elemento(revision, DE_LA_RAMA)) == ES_LA_DE_LA_RAMA
    assert "saldo inicial" not in texto(revision)


def test_sin_saldo_inicial_la_revision_no_lo_dice(client, g):
    revision = _revision(client, g, arriba_de_los_lotes(23))

    assert _parrafo(elemento(revision, DE_LA_RAMA)) == ES_LA_DE_LA_RAMA
    assert "saldo inicial" not in texto(revision)


# % libre en el saldo inicial (#22, spec #20): cada partida con los atajos y «Otra»; copiar, «todo
# al 100 hasta esta partida» y el cierre conservan el % libre. En L1 (el Edificio 1), A es su
# Cimentación y B sus Muros.


def _otra(partida, escrito) -> dict:
    return {f"paso-{partida.pk}": "otra", f"otro-{partida.pk}": escrito}


def _guardados(g, edificio: int) -> list[int]:
    return [f.paso for f in saldo_inicial.filas(g.presupuesto, g.muros(edificio).lote)]


def test_guardar_a_con_otra_en_33_y_b_con_el_atajo_100(client, g, abierto, control):
    a, b = g.cimentacion(1), g.muros(1)
    client.force_login(control)

    client.post(_url_del_lote(g, 1), {**_otra(a, "33"), **_pasos((b, "100")), "guardar": "1"})

    assert _guardados(g, 1) == [33, 100]
    html = client.get(_url_del_lote(g, 1)).content.decode()
    assert texto(elemento(elemento(html, f"#partida-{a.pk}"), "[data-paso]")) == "33 %"
    assert texto(elemento(elemento(html, f"#partida-{b.pk}"), "[data-paso]")) == "100 %"


def test_lo_escrito_en_otra_se_guarda_aunque_no_se_marque(client, g, abierto, control):
    a, b = g.cimentacion(1), g.muros(1)
    client.force_login(control)

    client.post(_url_del_lote(g, 1), {f"otro-{a.pk}": "45", **_pasos((b, "75")), "guardar": "1"})

    assert _guardados(g, 1) == [45, 75]


def test_al_volver_a_abrir_a_sale_en_otra_con_33_y_b_en_el_atajo_100(client, g, abierto, control):
    a, b = g.cimentacion(1), g.muros(1)
    saldo_inicial.guardar(g.presupuesto, a.lote, {a: 33, b: 100})
    client.force_login(control)

    html = client.get(_url_del_lote(g, 1)).content.decode()

    renglon_a, renglon_b = elemento(html, f"#partida-{a.pk}"), elemento(html, f"#partida-{b.pk}")
    assert re.findall(rf'name="paso-{a.pk}" value="(\w+)" checked', renglon_a) == ["otra"]
    assert re.search(rf'name="otro-{a.pk}" value="33"', renglon_a)
    assert re.findall(rf'name="paso-{b.pk}" value="(\w+)" checked', renglon_b) == ["100"]
    assert re.search(rf'name="otro-{b.pk}" value=""', renglon_b)


@pytest.mark.parametrize("escrito", ["101", "-1", "33.5", "abc", "", "1e3", "1e1000000"])
def test_otra_con_lo_que_no_es_un_porcentaje_no_guarda_nada(client, g, abierto, control, escrito):
    a, b = g.cimentacion(1), g.muros(1)
    saldo_inicial.guardar(g.presupuesto, a.lote, {a: 25, b: 50})
    client.force_login(control)

    respuesta = client.post(
        _url_del_lote(g, 1), {**_otra(a, escrito), **_pasos((b, "75")), "guardar": "1"}
    )

    html = respuesta.content.decode()
    assert texto(elemento(html, "[data-rechazo]")) == "El avance es un % entero de 0 a 100."
    assert _guardados(g, 1) == [25, 50]
    # Vuelve con lo que se mandó, para corregirlo sin escribir todo otra vez.
    renglon_a = elemento(html, f"#partida-{a.pk}")
    assert re.search(rf'name="paso-{a.pk}" value="otra" checked', renglon_a)
    assert re.search(rf'name="otro-{a.pk}" value="{re.escape(escrito)}"', renglon_a)


@pytest.mark.parametrize("escrito", ["0", "100"])
def test_otra_en_los_bordes_se_guarda_tal_cual(client, g, abierto, control, escrito):
    a, b = g.cimentacion(1), g.muros(1)
    saldo_inicial.guardar(g.presupuesto, a.lote, {a: 50})
    client.force_login(control)

    client.post(_url_del_lote(g, 1), {**_otra(a, escrito), **_pasos((b, "25")), "guardar": "1"})

    assert _guardados(g, 1) == [int(escrito), 25]


def test_copiar_del_lote_anterior_copia_el_33_y_el_67(client, g, abierto, control):
    saldo_inicial.guardar(g.presupuesto, g.muros(1).lote, {g.cimentacion(1): 33, g.muros(1): 67})
    client.force_login(control)

    client.post(
        _url_del_lote(g, 2),
        {**_pasos((g.cimentacion(2), "0"), (g.muros(2), "0")), "copiar": "1"},
    )

    assert _guardados(g, 2) == [33, 67]


@pytest.fixture
def tres(client):
    """Cimentación (A), Muros (B) y Muro PB (C), las tres primeras del Edificio 1 con diez, con el
    saldo abierto y control de obra en la pantalla."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    diez = edificio_1_con_diez(obra, control)
    saldo_inicial.abrir(control, obra)
    client.force_login(control)
    return obra, control, diez


def test_todo_al_100_hasta_b_sube_a_y_b_y_deja_c_en_40(client, tres):
    _, _, diez = tres
    a, b, c = diez[:3]
    url = reverse("avance:saldo_del_lote", args=[a.presupuesto.pk, a.lote_id])

    client.post(
        url,
        {**_otra(a, "33"), **_otra(b, "67"), **_otra(c, "40"), "hasta": str(b.pk)},
    )

    filas = saldo_inicial.filas(a.presupuesto, a.lote)
    assert [f.paso for f in filas[:3]] == [100, 100, 40]


@pytest.mark.parametrize("hasta", NO_SON_PK, ids=IDS_CON_NO_EXISTE)
def test_todo_al_100_hasta_una_partida_que_no_es_del_lote_lo_rechaza_sin_guardar(
    client, tres, hasta
):
    """«²» y un número de 4,301 cifras no son un pk: lo mismo que un `hasta` de otro lote (antes,
    error 500)."""
    _, _, diez = tres
    a, b, c = diez[:3]
    url = reverse("avance:saldo_del_lote", args=[a.presupuesto.pk, a.lote_id])
    enviado = {**_otra(a, "33"), **_otra(b, "67"), **_otra(c, "40")}

    respuesta = client.post(url, {**enviado, "hasta": hasta})

    assert texto(elemento(respuesta.text, "[data-rechazo]")) == "Esa partida no es de este lote."
    assert [f.paso for f in saldo_inicial.filas(a.presupuesto, a.lote)[:3]] == [0, 0, 0]
    # Control: con la partida del lote, registra hasta ella.
    client.post(url, {**enviado, "hasta": str(b.pk)})
    assert [f.paso for f in saldo_inicial.filas(a.presupuesto, a.lote)[:3]] == [100, 100, 40]


@pytest.mark.parametrize("hasta", ["", " ", " \t "], ids=["vacio", "un-espacio", "espacios"])
def test_un_hasta_vacio_o_de_solo_espacios_se_ignora(client, tres, hasta):
    """Sin partida en `hasta` no hay atajo: se guarda lo escrito en cada una. Ningún navegador
    manda un `hasta` de espacios; si llega, es como no mandarlo."""
    _, _, diez = tres
    a, b, c = diez[:3]
    url = reverse("avance:saldo_del_lote", args=[a.presupuesto.pk, a.lote_id])

    respuesta = client.post(
        url, {**_otra(a, "33"), **_otra(b, "67"), **_otra(c, "40"), "hasta": hasta}
    )

    assert respuesta.status_code == 302
    assert [f.paso for f in saldo_inicial.filas(a.presupuesto, a.lote)[:3]] == [33, 67, 40]


def test_el_cierre_vuelve_capturas_el_33_y_el_100_y_nada_del_0(client, tres, time_machine):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    obra, _, diez = tres
    a, b, c = diez[:3]
    saldo_inicial.guardar(a.presupuesto, a.lote, {a: 33, b: 100, c: 0})

    client.post(reverse("avance:cerrar_saldo", args=[obra.pk]))

    assert sorted(
        CapturaDeAvance.objects.values_list("partida", "paso", "fecha", "saldo_inicial")
    ) == sorted(
        [
            (a.pk, 33, datetime.date(2026, 10, 1), True),
            (b.pk, 100, datetime.date(2026, 10, 1), True),
        ]
    )


def test_el_residente_sin_editar_lotes_ve_el_33_sin_atajos_ni_otra_y_control_si(
    client, g, abierto, control
):
    a = g.cimentacion(1)
    saldo_inicial.guardar(g.presupuesto, a.lote, {a: 33})
    client.force_login(g.residente)

    html = client.get(_url_del_lote(g, 1)).content.decode()

    renglon = elemento(html, f"#partida-{a.pk}")
    assert texto(elemento(renglon, "[data-paso]")) == "33 %"
    assert f'name="paso-{a.pk}"' not in html and f'name="otro-{a.pk}"' not in html
    client.force_login(control)
    de_control = elemento(client.get(_url_del_lote(g, 1)).content.decode(), f"#partida-{a.pk}")
    assert f'name="paso-{a.pk}" value="25"' in de_control
    assert f'name="paso-{a.pk}" value="otra"' in de_control


def test_sin_editar_lotes_otra_armada_a_mano_da_403_y_no_guarda(client, g, abierto):
    a = g.cimentacion(1)
    saldo_inicial.guardar(g.presupuesto, a.lote, {a: 33})
    client.force_login(g.residente)

    respuesta = client.post(_url_del_lote(g, 1), {**_otra(a, "50"), "guardar": "1"})

    assert respuesta.status_code == 403
    assert _guardados(g, 1) == [33, 0]
