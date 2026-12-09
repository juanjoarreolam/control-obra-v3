"""Lo que registra la rejilla de la hoja de avance (#24, spec #20): un solo envío con lo escrito
en «Hoy» de cada renglón, en cantidad contra su medida o en %, y el % que tenía al abrir. Vacío
quiere decir sin cambio; solo se registran los renglones cuyo % cambia, con las reglas de
siempre (motivo si baja, de una a cinco fotos si sube, maistro si cambia algo propio). El
renglón que cambió mientras se capturaba se rechaza solo, y el aviso cuenta cuántas subieron,
bajaron y siguieron igual.

Los datos son A, B, C y D (`avance.tests.utiles.CUATRO`) en el lote «Edificio A»: A, 51.80 M3;
B, 498.80 M2, de un contratista; C, agrupador sin medida; D, 5 PZA."""

import re
from decimal import Decimal as D
from urllib.parse import urlencode

import pytest

from avance import capturas, reglas, saldo_inicial
from avance.models import CapturaDeAvance
from avance.tests.rejilla import (
    abrir,
    enviar,
    formulario,
    hoy,
    llevaba,
    rechazo,
    registrar,
    renglon,
    url,
)
from avance.tests.utiles import (
    CUATRO,
    OPUS_A,
    OPUS_C,
    OPUS_D,
    alcance_falso,
    cuatro,
    de_la_rejilla,
    medir,
    opus_de_la_rejilla,
    renglon_de_la_rejilla,
    ya_en,
)
from cuentas.acciones import Accion
from obras.models import Maistro
from obras.tests.utiles import (
    asignar,
    con_rol,
    crear_administrador,
    crear_maistro,
    crear_obra,
    crear_usuario,
)
from presupuesto.tests.utiles import publicar_sintetico
from tests.elementos import elemento, mensajes, texto
from tests.fotos_de_avance import foto_de_avance

pytestmark = pytest.mark.django_db

MOTIVO = "Se demolió un tramo"
SUBIR_PIDE_FOTO = "Subir el avance pide al menos una foto (hasta 5) de cómo quedó."
NADA_ESCRITO = "No escribiste ningún avance: no se registró nada."


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def h(obra, control):
    """A, B, C y D; B, en el alcance de un contratista."""
    datos = cuatro(obra, control)
    with alcance_falso() as falso:
        falso.dar(datos.b)
        yield datos


@pytest.fixture
def foto(h, archivos_en_memoria):
    return foto_de_avance(archivos_en_memoria, h.obra)


def _paso(partida) -> int:
    return capturas.pasos([partida])[(partida.pk, partida.lote_id)]


def _ultima(partida) -> CapturaDeAvance:
    return CapturaDeAvance.objects.filter(partida=partida).latest("id")


def _html(respuesta) -> str:
    return respuesta.content.decode()


def _tenia(html: str, partida) -> str:
    """El % que el renglón de la hoja manda como visto al abrirla (`tenia-<pk>`)."""
    return formulario(html)[f"tenia-{partida.pk}"]


def _sube(client, h, valores: dict, foto, **opciones):
    """Lo que hace el residente para subir: con una foto y su maistro."""
    return registrar(
        client, h.residente, h, valores, fotos=[foto], maistro=h.maistro.pk, **opciones
    )


# Cantidad o %, cada renglón con lo suyo


def test_la_que_no_tiene_medida_se_lee_en_porcentaje(client, h, foto):
    respuesta = _sube(client, h, {h.c: "60"}, foto)

    assert respuesta.status_code == 302
    assert _paso(h.c) == 60
    assert _ultima(h.c).medida_cantidad is None


def test_una_cantidad_armada_para_la_que_no_tiene_medida_rechaza_el_envio(client, h, foto):
    antes = CapturaDeAvance.objects.count()

    respuesta = _sube(client, h, {h.a: "25.90", h.c: ("cantidad", "3")}, foto)

    assert respuesta.status_code == 200
    assert rechazo(_html(respuesta)) == (
        f"«{h.c.nombre}» no tiene medida del avance: su avance se captura en %, no en cantidad."
    )
    assert CapturaDeAvance.objects.count() == antes


def test_sin_lotes_la_cantidad_se_registra_sin_lote(client, archivos_en_memoria):
    obra = crear_obra("Urbanización")
    u = de_la_rejilla(
        obra,
        crear_usuario("control"),
        [
            (
                "",
                "CALLES",
                [("GUARNICION", "ML", "12", "2400", "0"), ("REGISTRO", "PZA", "5", "1000", "0")],
            )
        ],
        (renglon_de_la_rejilla(1, 1), renglon_de_la_rejilla(1, 2)),
        con_lotes=False,
    )
    _, registro = u.partidas
    ya_en(u, registro, 40)

    respuesta = registrar(
        client,
        u.residente,
        u,
        {registro: "3"},
        fotos=[foto_de_avance(archivos_en_memoria, obra)],
        maistro=u.maistro.pk,
    )

    assert respuesta.status_code == 302
    captura = _ultima(registro)
    assert (captura.paso, captura.lote_id, captura.medida_cantidad) == (60, None, D("3"))


@pytest.mark.parametrize(("total", "escrito"), [("7.125", "7.125"), ("1234.5", "1,234.5")])
def test_escribir_el_total_como_se_pinta_lo_deja_al_100(client, h, foto, total, escrito):
    medir(h.presupuesto, OPUS_A, total, "M3")

    respuesta = _sube(client, h, {h.a: escrito}, foto)

    assert respuesta.status_code == 302
    captura = _ultima(h.a)
    assert (captura.paso, captura.medida_cantidad, captura.medida_total) == (
        100,
        D(total),
        D(total),
    )


# «Hoy» vacío


@pytest.mark.parametrize("vacio", ["", "   "], ids=["vacio", "espacios"])
def test_con_todo_hoy_vacio_no_se_registra_nada(client, h, vacio):
    ya_en(h, h.a, 33)
    ya_en(h, h.b, 75)
    antes = CapturaDeAvance.objects.count()

    respuesta = registrar(client, h.residente, h, {h.a: vacio, h.b: vacio}, follow=True)

    assert CapturaDeAvance.objects.count() == antes
    assert (_paso(h.a), _paso(h.b)) == (33, 75)
    assert mensajes(_html(respuesta)) == [NADA_ESCRITO]


def test_escribir_lo_que_llevaba_sigue_igual_y_una_milesima_menos_baja(client, h):
    ya_en(h, h.a, 33)
    antes = CapturaDeAvance.objects.count()

    igual = registrar(client, h.residente, h, {h.a: "17.094"}, follow=True)

    assert mensajes(_html(igual)) == ["1 siguió igual: no se registró nada."]
    assert CapturaDeAvance.objects.count() == antes
    baja = registrar(client, h.residente, h, {h.a: "17.09"})
    assert baja.status_code == 200
    assert rechazo(_html(baja)) == f"Para bajar «{h.a.en(h.lote)}» de 33 a 32 % escribe el motivo."
    assert _paso(h.a) == 33


def test_hoy_en_cero_no_es_vacio_baja_a_cero_y_pide_motivo(client, h):
    medir(h.presupuesto, OPUS_A, "40", "M2")
    ya_en(h, h.a, 46, ("18.5", "40", "M2"))

    respuesta = registrar(client, h.residente, h, {h.a: "0"})

    assert rechazo(_html(respuesta)) == (
        f"Para bajar «{h.a.en(h.lote)}» de 46 a 0 % escribe el motivo."
    )
    assert _paso(h.a) == 46


def test_con_el_total_cambiado_vacio_no_registra_y_18_de_36_sube_al_50(client, h, foto):
    medir(h.presupuesto, OPUS_A, "36", "M2")
    ya_en(h, h.a, 46, ("18.5", "40", "M2"))

    vacio = registrar(client, h.residente, h, {h.a: ""}, follow=True)
    sin_foto = registrar(client, h.residente, h, {h.a: "18"}, maistro=h.maistro.pk)

    assert mensajes(_html(vacio)) == [NADA_ESCRITO]
    assert rechazo(_html(sin_foto)) == SUBIR_PIDE_FOTO
    assert _paso(h.a) == 46
    assert _sube(client, h, {h.a: "18"}, foto).status_code == 302
    assert _paso(h.a) == 50


# Valores mezclados


@pytest.fixture
def mezclado(h):
    """A al 0 %, B al 75 % (374.1 de 498.8 M2), C al 40 % y D al 0 %."""
    ya_en(h, h.b, 75, ("374.1", "498.8", "M2"))
    ya_en(h, h.c, 40)
    return h


def test_el_envio_mezclado_registra_solo_las_que_cambian_cada_una_con_lo_suyo(
    client, mezclado, foto
):
    h = mezclado
    antes = CapturaDeAvance.objects.latest("id").pk

    respuesta = registrar(
        client,
        h.residente,
        h,
        {h.a: "25.90", h.b: "300", h.c: "40", h.d: ""},
        fotos=[foto],
        motivo=MOTIVO,
        maistro=h.maistro.pk,
        follow=True,
    )

    nuevas = {c.partida_id: c for c in CapturaDeAvance.objects.filter(pk__gt=antes)}
    assert set(nuevas) == {h.a.pk, h.b.pk}  # ni C ni D
    a, b = nuevas[h.a.pk], nuevas[h.b.pk]
    assert (a.paso, a.medida_cantidad, a.medida_total, a.medida_unidad) == (
        50,
        D("25.9"),
        D("51.8"),
        "M3",
    )
    assert (b.paso, b.medida_cantidad, b.medida_total, b.medida_unidad) == (
        60,
        D("300"),
        D("498.8"),
        "M2",
    )
    (la_foto,) = [f.clave for f in a.fotos.all()]
    assert [f.clave for f in b.fotos.all()] == [la_foto]  # la misma foto en las dos
    assert (a.motivo, b.motivo) == ("", MOTIVO)
    assert (a.maistro, a.de_contratista) == (h.maistro, False)
    assert (b.maistro, b.de_contratista) == (None, True)
    assert mensajes(_html(respuesta)) == ["Avance registrado: 1 subió, 1 bajó y 1 siguió igual."]


def test_la_ayuda_de_las_fotos_dice_que_quedan_tambien_en_la_que_baja(client, h):
    """Como arriba, la foto del envío queda en A, que sube, y en B, que baja."""
    html = abrir(client, h.residente, h)

    assert texto(elemento(html, "[data-estado-fotos]")) == (
        "Quedan en cada partida que se registra, suba o baje. Tómalas con la cámara o elígelas"
        " de la galería."
    )


def test_b_al_cero_con_40_en_cantidad_va_al_8_con_su_cantidad(client, h, foto):
    respuesta = registrar(client, h.residente, h, {h.b: "40"}, fotos=[foto])

    assert respuesta.status_code == 302
    captura = _ultima(h.b)
    assert (captura.paso, captura.medida_cantidad, captura.medida_total) == (8, D("40"), D("498.8"))


def test_b_al_cero_con_40_en_porcentaje_va_al_40_sin_cantidad_y_llevaba_la_deriva(client, h, foto):
    respuesta = registrar(client, h.residente, h, {h.b: ("porcentaje", "40")}, fotos=[foto])

    assert respuesta.status_code == 302
    assert (_ultima(h.b).paso, _ultima(h.b).medida_cantidad) == (40, None)
    assert llevaba(abrir(client, h.residente, h), h.b) == ("199.52", "40 %", True)


@pytest.mark.parametrize(("escrito", "paso"), [("3", 60), ("4.99", 99), ("5", 100)])
def test_d_al_40_sube_contra_sus_5_piezas(client, h, foto, escrito, paso):
    ya_en(h, h.d, 40)

    assert _sube(client, h, {h.d: escrito}, foto).status_code == 302

    assert _paso(h.d) == paso


@pytest.mark.parametrize(
    ("medida", "desde", "escrito", "paso"),
    [
        (("100", "M2"), 75, "99.9", 99),
        (("1", "M3"), 0, "0.29", 29),
        (("120", "M2"), 90, "119.99", 99),
        (("120", "M2"), 90, "130", 100),
    ],
    ids=["99.9_de_100", "0.29_de_1", "119.99_de_120", "130_de_120"],
)
def test_la_cantidad_da_el_porcentaje_hacia_abajo_salvo_al_completar(
    client, h, foto, medida, desde, escrito, paso
):
    medir(h.presupuesto, OPUS_D, *medida)
    ya_en(h, h.d, desde)

    assert _sube(client, h, {h.d: escrito}, foto).status_code == 302

    captura = _ultima(h.d)
    assert (captura.paso, captura.medida_cantidad, captura.medida_total) == (
        paso,
        D(escrito),
        D(medida[0]),
    )


def test_ya_al_100_mas_cantidad_no_crea_nada_y_sigue_igual(client, h):
    medir(h.presupuesto, OPUS_D, "120", "M2")
    ya_en(h, h.d, 100, ("130", "120", "M2"))
    antes = CapturaDeAvance.objects.count()

    respuesta = registrar(client, h.residente, h, {h.d: "140"}, follow=True)

    assert CapturaDeAvance.objects.count() == antes
    assert mensajes(_html(respuesta)) == ["1 siguió igual: no se registró nada."]


@pytest.mark.parametrize(
    ("cual", "en", "escrito"),
    [
        ("b", "cantidad", "-3"),
        ("b", "cantidad", "18.1234567"),
        ("b", "cantidad", "abc"),
        ("b", "cantidad", "1,5"),
        ("c", "porcentaje", "101"),
        ("c", "porcentaje", "40.5"),
    ],
)
def test_un_valor_invalido_rechaza_el_envio_entero_con_su_porque(
    client, h, foto, cual, en, escrito
):
    partida = getattr(h, cual)
    with pytest.raises(reglas.ValorInvalido) as porque:
        reglas.valor_escrito(**{en: escrito})
    antes = CapturaDeAvance.objects.count()

    respuesta = _sube(client, h, {h.a: "25.90", partida: escrito}, foto)

    assert respuesta.status_code == 200
    assert rechazo(_html(respuesta)) == f"«{partida.nombre}»: {porque.value}"
    assert CapturaDeAvance.objects.count() == antes  # ni la A, que era válida


def test_la_cantidad_y_el_porcentaje_en_el_mismo_renglon_rechazan_el_envio_entero(client, h, foto):
    """El renglón con medida tiene dos campos, el de la cantidad y, con el interruptor, el del %;
    si llegan los dos escritos no se adivina cuál manda."""
    antes = CapturaDeAvance.objects.count()
    los_dos = {f"porcentaje-{h.a.pk}": "40"}

    respuesta = _sube(client, h, {h.a: "25.90", h.d: "3"}, foto, **los_dos)

    assert respuesta.status_code == 200
    assert rechazo(_html(respuesta)) == f"«{h.a.nombre}»: Escribe la cantidad o el %, no los dos."
    assert CapturaDeAvance.objects.count() == antes  # ni la D, que era válida
    # Control: con solo la cantidad en A, el mismo envío se registra.
    assert _sube(client, h, {h.a: "25.90", h.d: "3"}, foto).status_code == 302
    assert (_paso(h.a), _paso(h.d)) == (50, 60)


@pytest.mark.parametrize(
    ("cual", "escrito", "paso", "cantidad"),
    [
        ("c", "100", 100, None),
        ("b", "18.123456", 3, D("18.123456")),
        ("b", "40.5", 8, D("40.5")),
        ("b", "1,234.5", 100, D("1234.5")),
    ],
)
def test_los_valores_validos_en_el_borde_se_registran(
    client, h, foto, cual, escrito, paso, cantidad
):
    partida = getattr(h, cual)

    assert _sube(client, h, {partida: escrito}, foto).status_code == 302

    assert (_ultima(partida).paso, _ultima(partida).medida_cantidad) == (paso, cantidad)


def test_tras_un_rechazo_la_hoja_vuelve_con_todo_lo_escrito(client, h, foto):
    respuesta = registrar(
        client,
        h.residente,
        h,
        {h.a: "25.90", h.c: "abc"},
        fotos=[foto],
        motivo=MOTIVO,
        comentario="Lado norte",
        maistro=h.maistro.pk,
    )

    html = _html(respuesta)
    assert 'value="25.90"' in hoy(html, h.a)
    assert 'value="abc"' in hoy(html, h.c)
    assert texto(elemento(html, "#motivo")) == MOTIVO
    assert texto(elemento(html, "#comentario")) == "Lado norte"
    assert f'name="foto" value="{foto}"' in html
    assert re.search(rf'<option value="{h.maistro.pk}" selected', html)


def test_tras_un_rechazo_cada_renglon_sigue_mandando_el_porcentaje_que_se_vio_al_abrir(
    client, h, foto
):
    ya_en(h, h.a, 25)
    ya_en(h, h.d, 40)
    abierta = abrir(client, h.residente, h)
    ya_en(h, h.a, 75)  # otra persona, mientras capturo
    mando = {h.a: ("porcentaje", "40"), h.d: ("porcentaje", "60")}

    sin_foto = _html(enviar(client, h, mando, abierta=abierta, maistro=h.maistro.pk))

    assert rechazo(sin_foto) == SUBIR_PIDE_FOTO
    # La hoja vuelve con el % de hoy en «Llevaba», pero cada renglón manda el que se vio al abrir.
    assert llevaba(sin_foto, h.a)[1] == "75 %"
    assert (_tenia(sin_foto, h.a), _tenia(sin_foto, h.d)) == ("25", "40")
    # Reenviada como volvió, ya con la foto y un motivo: lo que otra persona capturó en A no se
    # pisa con una baja a 40 %, y D sí se registra.
    reenvio = enviar(
        client, h, {}, abierta=sin_foto, fotos=[foto], motivo=MOTIVO, maistro=h.maistro.pk
    )
    assert (_paso(h.a), _paso(h.d)) == (75, 60)
    assert "data-cambio" in renglon(_html(reenvio), h.a)


# Lo que cambió mientras se capturaba


def test_la_que_cambio_mientras_capturabas_se_rechaza_sola_y_b_se_registra(client, h, foto):
    ya_en(h, h.a, 25)
    abierta = abrir(client, h.residente, h)
    ya_en(h, h.a, 75)  # otra persona

    respuesta = enviar(
        client,
        h,
        {h.a: ("porcentaje", "40"), h.b: ("porcentaje", "50")},
        abierta=abierta,
        fotos=[foto],
        maistro=h.maistro.pk,
    )

    assert respuesta.status_code == 200
    assert (_paso(h.a), _paso(h.b)) == (75, 50)  # sin baja a 40 % y sin pedir motivo
    html = _html(respuesta)
    cambio = texto(elemento(renglon(html, h.a), "[data-cambio]"))
    assert cambio == "Cambió mientras capturabas: vuelve a revisarlo."
    assert llevaba(html, h.a)[1] == "75 %"
    assert "data-cambio" not in renglon(html, h.b)
    assert mensajes(html)[0] == "Avance registrado: 1 subió; ninguna bajó ni siguió igual."


def test_tras_lo_que_cambio_la_hoja_vuelve_con_lo_registrado_limpio_y_lo_rechazado_al_dia(
    client, h, foto
):
    ya_en(h, h.a, 25)
    abierta = abrir(client, h.residente, h)
    ya_en(h, h.a, 75)  # otra persona
    mando = {h.a: ("porcentaje", "40"), h.b: ("porcentaje", "50")}

    respuesta = enviar(client, h, mando, abierta=abierta, fotos=[foto], maistro=h.maistro.pk)

    html = _html(respuesta)
    assert (_paso(h.a), _paso(h.b)) == (75, 50)
    # B, recién registrada: su «Hoy» vuelve vacío, y lleva y manda como visto su 50 % de ahora.
    assert f'name="cantidad-{h.b.pk}" value=""' in hoy(html, h.b)
    assert llevaba(html, h.b) == ("249.4", "50 %", True)
    assert _tenia(html, h.b) == "50"
    # A, la que cambió: conserva lo que escribí y ya manda como visto el 75 % de hoy.
    assert f'name="porcentaje-{h.a.pk}" value="40"' in hoy(html, h.a)
    assert _tenia(html, h.a) == "75"
    # Reenviada como volvió, con el motivo de la baja: A se registra y B no se vuelve a capturar.
    reenvio = enviar(client, h, {}, abierta=html, motivo=MOTIVO, maistro=h.maistro.pk)
    assert reenvio.status_code == 302
    assert (_paso(h.a), _paso(h.b)) == (40, 50)
    assert CapturaDeAvance.objects.filter(partida=h.b).count() == 1


def test_lo_rechazado_por_cambiar_no_pide_foto_ni_maistro(client, h):
    ya_en(h, h.a, 25)
    ya_en(h, h.b, 75)
    abierta = abrir(client, h.residente, h)
    ya_en(h, h.a, 50)

    respuesta = enviar(
        client,
        h,
        {h.a: ("porcentaje", "60"), h.b: ("porcentaje", "60")},
        abierta=abierta,
        motivo=MOTIVO,
        maistro="",
    )

    assert respuesta.status_code == 200
    assert (_paso(h.a), _paso(h.b)) == (50, 60)
    assert "data-cambio" in renglon(_html(respuesta), h.a)


def test_si_mi_hoy_de_la_que_cambio_va_vacio_no_hay_rechazo(client, h, foto):
    ya_en(h, h.a, 25)
    abierta = abrir(client, h.residente, h)
    ya_en(h, h.a, 75)

    respuesta = enviar(
        client, h, {h.b: ("porcentaje", "50")}, abierta=abierta, fotos=[foto], follow=True
    )

    assert (_paso(h.a), _paso(h.b)) == (75, 50)
    assert "data-cambio" not in _html(respuesta)


def test_si_la_que_mande_sigue_como_la_vi_se_registra(client, h, foto):
    ya_en(h, h.a, 25)
    abierta = abrir(client, h.residente, h)

    respuesta = enviar(
        client,
        h,
        {h.a: ("porcentaje", "40")},
        abierta=abierta,
        fotos=[foto],
        maistro=h.maistro.pk,
    )

    assert respuesta.status_code == 302
    assert _paso(h.a) == 40


@pytest.mark.parametrize("visto", ["²", "abc"], ids=["superindice", "texto"])
def test_un_tenia_armado_que_no_es_un_entero_se_lee_como_sin_el_que_tenia(client, h, foto, visto):
    """«²» es un dígito para `isdigit` pero `int` no lo lee: un envío armado a mano con él no
    truena (500); el renglón se lee como el que no manda el % que tenía al abrir, igual que
    «abc», y se registra."""
    ya_en(h, h.a, 25)

    respuesta = _sube(client, h, {h.a: ("porcentaje", "40")}, foto, **{f"tenia-{h.a.pk}": visto})

    assert respuesta.status_code == 302
    assert _paso(h.a) == 40


NO_EXISTE = "999999999"
MUY_LARGO = "1" * 4301  # más cifras de las que `int` lee


def _sube_como_la_hoja(client, h, foto, **armados):
    """Sube A al 40 % con su foto y su maistro, más los campos `armados` a mano, codificado como
    lo manda la hoja (su formulario no lleva `enctype`): el multipart del cliente de pruebas no
    deja pasar un nombre de campo de 4,301 cifras."""
    post = formulario(abrir(client, h.residente, h))
    del post[next(n for n in post if re.fullmatch(rf"(cantidad|porcentaje)-{h.a.pk}", n))]
    post |= {f"porcentaje-{h.a.pk}": "40", "foto": [foto], "maistro": h.maistro.pk, **armados}
    return client.post(
        url(h), urlencode(post, doseq=True), content_type="application/x-www-form-urlencoded"
    )


@pytest.mark.parametrize("pk", [MUY_LARGO, "٣", NO_EXISTE], ids=["4301-cifras", "arabigo", "otro"])
def test_un_tenia_de_un_pk_que_no_se_lee_se_ignora_como_el_de_otra_partida(client, h, foto, pk):
    """El pk de `tenia-<pk>` que no se lee (antes, error 500 con 4,301 cifras) es como el de una
    partida que no es de la hoja: no cuenta, y lo escrito se registra."""
    ya_en(h, h.a, 25)

    respuesta = _sube_como_la_hoja(client, h, foto, **{f"tenia-{pk}": "25"})

    assert respuesta.status_code == 302
    assert _paso(h.a) == 40


@pytest.mark.parametrize("pk", [MUY_LARGO, "٣", NO_EXISTE], ids=["4301-cifras", "arabigo", "otro"])
def test_un_hoy_de_un_pk_que_no_se_lee_se_rechaza_como_el_de_otra_partida(client, h, foto, pk):
    antes = CapturaDeAvance.objects.count()

    respuesta = _sube_como_la_hoja(client, h, foto, **{f"porcentaje-{pk}": "50"})

    assert respuesta.status_code == 200
    assert rechazo(_html(respuesta)) == (
        "Una de las partidas que mandaste no está en esta hoja: vuelve a abrirla."
    )
    assert CapturaDeAvance.objects.count() == antes


@pytest.mark.parametrize(
    "maistro",
    ["²", "abc", MUY_LARGO, NO_EXISTE],
    ids=["superindice", "texto", "4301-cifras", "no-existe"],
)
def test_un_maistro_que_no_es_un_pk_pide_elegirlo_como_uno_que_no_existe(client, h, foto, maistro):
    antes = CapturaDeAvance.objects.count()

    respuesta = registrar(
        client, h.residente, h, {h.a: "25.90", h.b: "40"}, fotos=[foto], maistro=maistro
    )

    assert rechazo(_html(respuesta)) == "Elige el maistro mayor que hizo el trabajo."
    assert CapturaDeAvance.objects.count() == antes
    # Control: con su maistro activo, registra.
    assert _sube(client, h, {h.a: "25.90", h.b: "40"}, foto).status_code == 302


def test_si_todas_las_que_mande_cambiaron_no_se_registra_nada_y_cada_una_lo_dice(client, h, foto):
    ya_en(h, h.a, 25)
    ya_en(h, h.d, 40)
    abierta = abrir(client, h.residente, h)
    ya_en(h, h.a, 75)
    ya_en(h, h.d, 80)
    antes = CapturaDeAvance.objects.count()

    respuesta = enviar(
        client,
        h,
        {h.a: ("porcentaje", "40"), h.d: ("porcentaje", "60")},
        abierta=abierta,
        fotos=[foto],
        maistro=h.maistro.pk,
    )

    assert CapturaDeAvance.objects.count() == antes
    html = _html(respuesta)
    assert "data-cambio" in renglon(html, h.a) and "data-cambio" in renglon(html, h.d)
    assert mensajes(html) == [
        "2 partidas cambiaron mientras capturabas: no se registraron. Vuelve a revisarlas."
    ]


# Sin JavaScript (sin fotos)


def test_sin_js_se_registra_una_baja_con_su_motivo(client, h):
    ya_en(h, h.b, 75, ("374.1", "498.8", "M2"))

    respuesta = registrar(client, h.residente, h, {h.b: "300"}, motivo=MOTIVO)

    assert respuesta.status_code == 302
    assert (_ultima(h.b).paso, _ultima(h.b).motivo) == (60, MOTIVO)


def test_sin_js_una_subida_se_rechaza_pidiendo_foto(client, h):
    antes = CapturaDeAvance.objects.count()

    respuesta = registrar(client, h.residente, h, {h.a: "25.90"}, maistro=h.maistro.pk)

    assert rechazo(_html(respuesta)) == SUBIR_PIDE_FOTO
    assert CapturaDeAvance.objects.count() == antes


def test_sin_js_la_baja_y_la_subida_sin_fotos_se_rechazan_enteras(client, h):
    ya_en(h, h.b, 75, ("374.1", "498.8", "M2"))

    respuesta = registrar(
        client, h.residente, h, {h.a: "25.90", h.b: "300"}, motivo=MOTIVO, maistro=h.maistro.pk
    )

    html = _html(respuesta)
    assert rechazo(html) == SUBIR_PIDE_FOTO
    assert _paso(h.b) == 75
    assert 'value="25.90"' in hoy(html, h.a) and 'value="300"' in hoy(html, h.b)


def test_la_baja_sin_motivo_nombra_la_partida_y_con_motivo_se_registra(client, h):
    ya_en(h, h.b, 75, ("374.1", "498.8", "M2"))

    sin_motivo = registrar(client, h.residente, h, {h.b: "300"})

    assert rechazo(_html(sin_motivo)) == (
        f"Para bajar «{h.b.en(h.lote)}» de 75 a 60 % escribe el motivo."
    )
    assert _paso(h.b) == 75
    assert registrar(client, h.residente, h, {h.b: "300"}, motivo=MOTIVO).status_code == 302
    assert _paso(h.b) == 60


@pytest.mark.parametrize(("cuantas", "paso"), [(6, 0), (5, 50)])
def test_una_subida_lleva_de_una_a_cinco_fotos(client, h, archivos_en_memoria, cuantas, paso):
    fotos = [foto_de_avance(archivos_en_memoria, h.obra) for _ in range(cuantas)]

    respuesta = registrar(client, h.residente, h, {h.a: "25.90"}, fotos=fotos, maistro=h.maistro.pk)

    assert _paso(h.a) == paso
    if cuantas > 5:
        assert rechazo(_html(respuesta)) == "Una captura lleva a lo más 5 fotos."


# El aviso


def test_el_aviso_de_tres_que_suben_dice_que_ninguna_bajo_ni_siguio_igual(client, h, foto):
    ya_en(h, h.d, 40)

    respuesta = _sube(client, h, {h.a: "25.90", h.d: "3", h.b: "40"}, foto, follow=True)

    avisos = mensajes(_html(respuesta))
    assert avisos == ["Avance registrado: 3 subieron; ninguna bajó ni siguió igual."]
    assert not any(re.search(r"\d+ partidas al", aviso) for aviso in avisos)


def test_el_aviso_de_una_va_en_singular_y_el_de_dos_en_plural(client, h, foto, archivos_en_memoria):
    ya_en(h, h.d, 40)

    una = _sube(client, h, {h.a: "25.90"}, foto, follow=True)
    otra = foto_de_avance(archivos_en_memoria, h.obra)
    dos = _sube(client, h, {h.a: "51.8", h.d: "3"}, otra, follow=True)

    assert mensajes(_html(una)) == ["Avance registrado: 1 subió; ninguna bajó ni siguió igual."]
    assert mensajes(_html(dos)) == ["Avance registrado: 2 subieron; ninguna bajó ni siguió igual."]


def test_solo_c_con_su_mismo_porcentaje_no_crea_nada_y_lo_dice(client, h):
    ya_en(h, h.c, 40)
    antes = CapturaDeAvance.objects.count()

    respuesta = registrar(client, h.residente, h, {h.c: "40"}, follow=True)

    assert CapturaDeAvance.objects.count() == antes
    assert mensajes(_html(respuesta)) == ["1 siguió igual: no se registró nada."]


# El maistro mayor


def test_el_selector_propone_el_ultimo_maistro_del_lote_si_sigue_activo(client, h):
    crear_maistro(h.obra, nombre="Maistro B")
    ya_en(h, h.a, 25, maistro=h.maistro)

    activo = elemento(abrir(client, h.residente, h), "#maistro")
    Maistro.objects.filter(pk=h.maistro.pk).update(activo=False)
    inactivo = elemento(abrir(client, h.residente, h), "#maistro")

    assert re.search(rf'<option value="{h.maistro.pk}" selected', activo)
    assert " selected" not in inactivo
    assert "Maistro B" in inactivo  # control: el selector sigue ahí


def test_si_todo_lo_capturable_es_de_contratista_no_sale_el_selector(client, obra, control):
    datos = cuatro(obra, control)
    with alcance_falso() as falso:
        falso.dar(datos.a, datos.b, datos.c, datos.d)

        html = abrir(client, datos.residente, datos)

    assert 'name="maistro"' not in html
    assert "Registrar avance" in html  # control: sí se captura


def test_solo_b_sin_maistro_se_registra_como_de_contratista(client, h, foto):
    respuesta = registrar(client, h.residente, h, {h.b: "40"}, fotos=[foto], maistro="")

    assert respuesta.status_code == 302
    assert (_ultima(h.b).maistro, _ultima(h.b).de_contratista) == (None, True)


def test_a_sin_maistro_se_rechaza_y_con_maistro_lo_lleva_y_b_no(client, h, foto):
    antes = CapturaDeAvance.objects.count()

    sin = registrar(client, h.residente, h, {h.a: "25.90", h.b: "40"}, fotos=[foto], maistro="")

    assert rechazo(_html(sin)) == "Elige el maistro mayor que hizo el trabajo."
    assert CapturaDeAvance.objects.count() == antes
    assert _sube(client, h, {h.a: "25.90", h.b: "40"}, foto).status_code == 302
    assert (_ultima(h.a).maistro, _ultima(h.a).de_contratista) == (h.maistro, False)
    assert (_ultima(h.b).maistro, _ultima(h.b).de_contratista) == (None, True)


@pytest.mark.parametrize("hoy_de_a", ["", "12.95"], ids=["vacia", "su_mismo_25"])
def test_la_baja_de_b_sin_maistro_se_registra_si_lo_propio_no_cambia(client, h, hoy_de_a):
    ya_en(h, h.a, 25)
    ya_en(h, h.b, 75, ("374.1", "498.8", "M2"))

    respuesta = registrar(
        client, h.residente, h, {h.a: hoy_de_a, h.b: "300"}, motivo=MOTIVO, maistro=""
    )

    assert respuesta.status_code == 302
    assert (_paso(h.a), _paso(h.b)) == (25, 60)


# Permisos y solo lectura


def test_sin_capturar_avance_un_envio_armado_da_403_y_el_residente_si_registra(
    client, obra, h, foto
):
    ya_en(h, h.a, 33)
    consulta = con_rol(
        crear_administrador(), crear_usuario("consulta"), obra, Accion.VER_PRESUPUESTOS
    )
    client.force_login(consulta)

    respuesta = client.post(url(h), {f"porcentaje-{h.a.pk}": "50", f"tenia-{h.a.pk}": "33"})

    assert respuesta.status_code == 403
    assert _paso(h.a) == 33
    respuesta = _sube(client, h, {h.a: ("porcentaje", "50")}, foto)
    assert respuesta.status_code == 302
    assert _paso(h.a) == 50


def test_con_el_saldo_abierto_la_rejilla_es_de_solo_lectura_y_un_envio_se_rechaza(
    client, h, control
):
    saldo_inicial.abrir(control, h.obra)

    html = abrir(client, h.residente, h)
    respuesta = client.post(url(h), {f"porcentaje-{h.c.pk}": "50", "motivo": MOTIVO})

    aviso = (
        "Control de obra está capturando el saldo inicial de avance de la obra: nadie captura "
        "avance hasta que lo cierre."
    )
    assert aviso in texto(html)
    assert "data-hoy" not in html and "Registrar avance" not in html
    assert rechazo(_html(respuesta)) == aviso
    assert _paso(h.c) == 0


def test_la_retirada_va_en_solo_lectura_con_lo_que_llevaba_y_un_valor_armado_se_rechaza(client, h):
    ya_en(h, h.d, 46, ("18.5", "40", "M2"))
    publicar_sintetico(h.obra, opus_de_la_rejilla(CUATRO[:3]))  # D ya no está
    antes = CapturaDeAvance.objects.count()

    html = abrir(client, h.residente, h)
    respuesta = enviar(client, h, {}, abierta=html, **{f"porcentaje-{h.d.pk}": "60"})

    otras = elemento(html, "[data-otras]")
    assert f'id="partida-{h.d.pk}"' in otras
    assert llevaba(otras, h.d) == ("18.5", "46 %", False)
    assert "data-hoy" not in renglon(otras, h.d)
    assert f'name="cantidad-{h.a.pk}"' in hoy(html, h.a)  # control: la vigente sí
    porque = rechazo(_html(respuesta))
    assert porque.startswith(f"«{h.d.nombre}") and "ya no está en el presupuesto vigente" in porque
    assert CapturaDeAvance.objects.count() == antes


def test_la_pendiente_va_sin_hoy_con_su_porque_junto_a_una_que_se_captura(client, h):
    # D pasa adentro de C: las dos quedan pendientes para control de obra.
    publicar_sintetico(
        h.obra, opus_de_la_rejilla(CUATRO, movidos={OPUS_D: renglon_de_la_rejilla(3)})
    )
    assert renglon_de_la_rejilla(3) == OPUS_C

    html = abrir(client, h.residente, h)

    assert "data-hoy" not in renglon(html, h.d) or "<input" not in elemento(
        renglon(html, h.d), "[data-hoy]"
    )
    assert "Pendiente para control de obra" in texto(renglon(html, h.d))
    assert f'name="cantidad-{h.a.pk}"' in hoy(html, h.a)  # control
