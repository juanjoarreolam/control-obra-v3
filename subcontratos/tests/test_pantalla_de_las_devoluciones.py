"""Las devoluciones de retención en las pantallas de la estimación de subcontrato (spec #3,
ticket #12), por `client`: el borrador las agrega con lo que cada retención tiene por devolver a la
vista y las quita; la carátula del periodo las suma sin IVA; la estimación por autorizar se las
muestra a dirección y su carátula da por retención lo retenido, lo devuelto y lo por devolver. La
retención sobrescrita en negativo se rechaza con el aviso de usar una devolución, y las deducciones
dicen que son descuentos que no se devuelven.

Datos comunes de la spec: subcontrato con IVA 16 %, retenciones «Fondo de garantía» 5 % y «Vicios
ocultos» 2 %; importe del periodo $12,345.67, amortización $1,234.57 (subtotal $11,111.10, IVA
$1,777.78) y una deducción de $150.00. Fondo retiene $617.28, Vicios $246.91 y el líquido es
$11,874.69."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from subcontratos import estimaciones
from subcontratos.caratula import SE_LE_DEVOLVIO_DE_MAS
from subcontratos.models import DevolucionDeRetencion, EstadoDeEstimacion
from subcontratos.tests.utiles import (
    FONDO,
    FONDO_DE_ANTES_Y_VICIOS,
    VICIOS,
    a_mediodia,
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    de_la_spec_3,
    en_lotes,
)
from tests.elementos import elemento, elementos, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

MENOS = "\N{MINUS SIGN}"
NO_SE_DEVUELVEN = "Las deducciones son descuentos que no se le devuelven al contratista"


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


@pytest.fixture
def capturar(obra, residente, muros, archivos_en_memoria):
    """«Muro PB» del `edificio` al `paso`, con foto."""

    def a(edificio: int, paso: int):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros["Muro PB"], edificio),
            paso,
            maistro=el_maistro(obra),
        )

    return a


@pytest.fixture
def con_fondo(obra, control, direccion, muros, capturar, time_machine):
    """El subcontrato de los datos comunes, autorizado el 6 oct, con el Edificio 1 a 100 % y la
    deducción de $150.00: Fondo tiene $3,000.00 por devolver, lo de la fecha de alta."""
    a_mediodia(time_machine, 6)
    # El anticipo, del 7 oct: posterior al día de su alta, cuenta aunque el contrato ya iba.
    elegido = de_la_spec_3(obra, control, direccion, muros, FONDO_DE_ANTES_Y_VICIOS, anticipo_del=7)
    capturar(1, 100)
    estimaciones.agregar_deduccion(elegido, texto="Material surtido", monto=D("150"))
    return elegido


@pytest.fixture
def con_una_autorizada(obra, control, direccion, muros, capturar, time_machine):
    """Con los Edificios 1 y 2: la Estimación 1, autorizada, retiene del 1 $617.28 de Fondo y
    $246.91 de Vicios; el borrador de la 2 vuelve a retenerlos del 2. Fondo tiene $3,617.28 por
    devolver y Vicios $246.91."""
    a_mediodia(time_machine, 6)
    elegido = de_la_spec_3(obra, control, direccion, muros, FONDO_DE_ANTES_Y_VICIOS, 1, 2)
    capturar(1, 100)
    estimaciones.autorizar(direccion, estimaciones.enviar(control, elegido))
    a_mediodia(time_machine, 8)
    capturar(2, 100)
    return elegido


def _borrador(client, quien, elegido) -> str:
    client.force_login(quien)
    respuesta = client.get(_url("borrador", elegido.pk))
    assert respuesta.status_code == 200
    return respuesta.text


def test_junto_a_cada_retencion_se_ve_lo_que_tiene_por_devolver(
    client, control, con_una_autorizada
):
    html = _borrador(client, control, con_una_autorizada)

    opciones = [texto(o) for o in elementos(html, "[data-retencion-por-devolver]")]
    assert opciones == [f"{FONDO} · $3,617.28 por devolver", f"{VICIOS} · $246.91 por devolver"]
    # La retención que el borrador sí lleva, a la vista en su carátula: no cuenta para el tope.
    assert "$617.28" in elemento(html, "[data-caratula-del-periodo]")
    # Los saldos del contrato en la carátula sí la cuentan ($3,617.28 + $617.28): la devolución
    # dice por qué su cifra es otra.
    por_devolver = elemento(html, f'[data-por-devolver-de-la-retencion="{FONDO}"]')
    assert texto(por_devolver) == "$4,234.56"
    formulario = elemento(html, "[data-agregar-devolucion]")
    assert "no cuenta lo que este borrador le retiene" in texto(formulario)
    # Sin nada devuelto de más, junto al selector no hay nota.
    assert "data-devuelto-de-mas" not in formulario


def test_control_agrega_la_devolucion_que_suma_al_liquido_sin_iva_y_la_quita(
    client, control, con_fondo
):
    fondo = con_fondo.retenciones.get(nombre=FONDO)
    client.force_login(control)

    agregada = client.post(
        _url("devoluciones_del_borrador", con_fondo.pk),
        {"retencion": fondo.pk, "monto": "1000"},
        follow=True,
    )

    assert "Devolución agregada." in mensajes(agregada.text)
    html = agregada.text
    (renglon,) = elementos(html, "[data-devolucion]")
    assert texto(renglon).startswith(f"{FONDO} $1,000.00")
    periodo = texto(elemento(html, "[data-caratula-del-periodo]"))
    assert f"Devolución de {FONDO} (sin IVA) $1,000.00" in periodo
    assert "IVA (16 %) $1,777.78" in periodo
    assert "Líquido a pagar $12,874.69" in periodo

    quitar = re.search(r'action="([^"]+/quitar/)"', renglon)[1]
    quitada = client.post(quitar, follow=True)

    assert "Devolución quitada." in mensajes(quitada.text)
    assert not elementos(quitada.text, "[data-devolucion]")
    periodo = texto(elemento(quitada.text, "[data-caratula-del-periodo]"))
    assert "Devolución de" not in periodo
    assert "Líquido a pagar $11,874.69" in periodo  # control: la carátula sí está


@pytest.mark.parametrize("monto", ["0", "-10"])
def test_la_pantalla_no_agrega_una_devolucion_de_cero_o_menos(client, control, con_fondo, monto):
    fondo = con_fondo.retenciones.get(nombre=FONDO)
    client.force_login(control)
    url = _url("devoluciones_del_borrador", con_fondo.pk)

    respuesta = client.post(url, {"retencion": fondo.pk, "monto": monto}, follow=True)

    assert "Elige la retención y escribe un monto mayor que cero." in mensajes(respuesta.text)
    assert not elementos(respuesta.text, "[data-devolucion]")
    # Control: de un centavo sí la agrega.
    de_un_centavo = client.post(url, {"retencion": fondo.pk, "monto": "0.01"}, follow=True)
    (renglon,) = elementos(de_un_centavo.text, "[data-devolucion]")
    assert texto(renglon).startswith(f"{FONDO} $0.01")


def test_quien_ve_sin_editar_no_agrega_ni_quita_devoluciones(
    client, obra, control, direccion, con_fondo
):
    fondo = con_fondo.retenciones.get(nombre=FONDO)
    devolucion = estimaciones.agregar_devolucion(con_fondo, fondo, monto=D("1000"))
    solo_ve = con_rol(obra, direccion, "Supervisor", "subcontratos.ver", "costos.ver")
    client.force_login(solo_ve)
    # Control: sí ve las estimaciones del contrato.
    assert client.get(_url("estimaciones", con_fondo.pk)).status_code == 200

    quitar = client.post(_url("quitar_devolucion", devolucion.pk))
    agregar = client.post(
        _url("devoluciones_del_borrador", con_fondo.pk), {"retencion": fondo.pk, "monto": "10"}
    )

    assert (quitar.status_code, agregar.status_code) == (403, 403)
    assert [d.monto for d in estimaciones.borrador(con_fondo).devoluciones] == [D("1000.00")]
    # Control: quien edita sí la quita.
    client.force_login(control)
    assert client.post(_url("quitar_devolucion", devolucion.pk)).status_code == 302
    assert estimaciones.borrador(con_fondo).devoluciones == ()


def test_direccion_ve_la_devolucion_al_autorizar_y_la_caratula_da_lo_devuelto_y_lo_por_devolver(
    client, control, direccion, con_fondo
):
    fondo = con_fondo.retenciones.get(nombre=FONDO)
    estimaciones.agregar_devolucion(con_fondo, fondo, monto=D("1000"))
    enviada = estimaciones.enviar(control, con_fondo)
    client.force_login(direccion)

    por_autorizar = client.get(_url("estimacion", enviada.pk)).text

    assert "Autorizar estimación" in elemento(por_autorizar, "[data-autorizacion]")
    periodo = texto(elemento(por_autorizar, "[data-caratula-del-periodo]"))
    assert f"{FONDO} (sobre el importe sin IVA) {MENOS}$617.28" in periodo
    assert f"Devolución de {FONDO} (sin IVA) $1,000.00" in periodo
    assert "Líquido a pagar $12,874.69" in periodo

    client.post(_url("autorizar_estimacion", enviada.pk))
    autorizada = client.get(_url("estimacion", enviada.pk)).text

    def saldos(nombre: str) -> tuple[str, ...]:
        return tuple(
            texto(elemento(autorizada, f'[data-{que}-de-la-retencion="{nombre}"]'))
            for que in ("retenido", "devuelto", "por-devolver")
        )

    assert saldos(FONDO) == ("$3,617.28", "$1,000.00", "$2,617.28")
    assert saldos(VICIOS) == ("$246.91", "$0.00", "$246.91")


@pytest.fixture
def con_retencion(obra, control, direccion, muros, capturar, time_machine):
    """Un subcontrato de «Muro PB» a $12,345.67 en el Edificio 1 con su «Retención» de 5 % (la
    que el borrador sobrescribe), autorizado y con el edificio a 100 %."""
    a_mediodia(time_machine, 6)
    elegido = autorizado(
        con_alcance(contrato(obra, control), muros["Muro PB"], D("12345.67"), 1),
        control,
        direccion,
    )
    capturar(1, 100)
    return elegido


def test_la_retencion_en_negativo_se_rechaza_y_dice_que_se_use_una_devolucion(
    client, control, con_retencion
):
    url = _url("retencion_del_borrador", con_retencion.pk)
    suya = con_retencion.retenciones.get().pk
    sobrescribir = elemento(_borrador(client, control, con_retencion), "[data-sobrescribir]")
    assert url in sobrescribir  # control: la pantalla sí ofrece sobrescribirla
    assert "libera" not in sobrescribir.lower() and "negativ" not in sobrescribir.lower()

    negativa = client.post(
        url, {"retencion": suya, "monto": "-100", "motivo": "Se libera el fondo"}, follow=True
    )

    assert estimaciones.RETENCION_DE_CERO_O_MAS in mensajes(negativa.text)
    assert not con_retencion.estimaciones.filter(retenciones__isnull=False).exists()
    en_cero = client.post(
        url, {"retencion": suya, "monto": "0", "motivo": "Sin fondo"}, follow=True
    )
    assert mensajes(en_cero.text) == ["Se guardó «Retención»."]
    periodo = texto(elemento(en_cero.text, "[data-caratula-del-periodo]"))
    assert "Retención (sobre el importe sin IVA) $0.00 en lugar de $617.28 calculados" in periodo


@pytest.mark.parametrize(
    ("monto", "motivo", "dice"),
    [
        ("abc", "Lo pactado", "Monto: Introduzca un número."),
        (
            "100",
            "x" * 501,
            "Motivo: Asegúrese de que este valor tenga como máximo 500 caracteres (tiene 501).",
        ),
    ],
    ids=["monto-que-no-es-numero", "motivo-de-501"],
)
def test_sobrescribir_una_retencion_con_otro_error_lo_dice_y_no_pide_una_devolucion(
    client, control, con_fondo, monto, motivo, dice
):
    url = _url("retencion_del_borrador", con_fondo.pk)
    fondo = con_fondo.retenciones.get(nombre=FONDO).pk
    client.force_login(control)

    rechazada = client.post(
        url, {"retencion": fondo, "monto": monto, "motivo": motivo}, follow=True
    )

    assert mensajes(rechazada.text) == [dice]
    assert not con_fondo.estimaciones.filter(retenciones__isnull=False).exists()
    # Control: con monto y motivo válidos se guarda, y el mensaje la nombra.
    guardada = client.post(url, {"retencion": fondo, "monto": "100", "motivo": "Lo pactado"})
    assert mensajes(client.get(guardada.url).text) == [f"Se guardó «{FONDO}»."]


def test_el_borrador_y_la_estimacion_dicen_que_las_deducciones_no_se_devuelven(
    client, control, direccion, con_fondo
):
    borrador = _borrador(client, control, con_fondo)
    assert NO_SE_DEVUELVEN in texto(elemento(borrador, "[data-deducciones-no-se-devuelven]"))
    assert "Material surtido" in elemento(borrador, "[data-deducciones]")

    enviada = estimaciones.enviar(control, con_fondo)
    client.force_login(direccion)
    pantalla = client.get(_url("estimacion", enviada.pk)).text

    assert NO_SE_DEVUELVEN in texto(elemento(pantalla, "[data-deducciones-no-se-devuelven]"))
    assert "Deducción: Material surtido" in texto(elemento(pantalla, "[data-caratula-del-periodo]"))


def test_la_estimacion_sin_deducciones_tambien_dice_que_no_se_devuelven(
    client, direccion, con_una_autorizada
):
    autorizada = con_una_autorizada.estimaciones.get(estado=EstadoDeEstimacion.AUTORIZADA)
    assert estimaciones.de(autorizada).deducciones == []
    client.force_login(direccion)

    pantalla = client.get(_url("estimacion", autorizada.pk)).text

    assert NO_SE_DEVUELVEN in texto(elemento(pantalla, "[data-deducciones-no-se-devuelven]"))


# Lo devuelto de más: lo por devolver dice $0.00, en la carátula, en el selector de la devolución
# y en el tope, y lo dicen la carátula, junto a su $0.00, y una nota junto al selector; cada
# pantalla le pregunta al saldo que ella lee.


def _devuelto_en_la_1(elegido, monto: str):
    """La Estimación 1, autorizada, con una devolución de `monto` de Fondo puesta directo en la
    base: la app no deja devolver más de lo retenido, pero así deja la migración `0012` a un
    contrato que liberó retención."""
    autorizada = elegido.estimaciones.get(estado=EstadoDeEstimacion.AUTORIZADA)
    DevolucionDeRetencion.objects.create(
        estimacion=autorizada, retencion=elegido.retenciones.get(nombre=FONDO), monto=D(monto)
    )
    return autorizada


def _saldos(html: str, nombre: str) -> tuple[str, ...]:
    """Lo retenido, lo devuelto y lo por devolver de la retención en la carátula, como se leen."""
    return tuple(
        texto(elemento(html, f'[data-{que}-de-la-retencion="{nombre}"]'))
        for que in ("retenido", "devuelto", "por-devolver")
    )


def _por_devolver(html: str, nombre: str) -> str:
    return elemento(html, f'[data-por-devolver-de-la-retencion="{nombre}"]')


def _opciones(html: str) -> list[str]:
    return [texto(o) for o in elementos(html, "[data-retencion-por-devolver]")]


def _notas_del_selector(html: str) -> list[str]:
    """Las notas de las retenciones devueltas de más en el formulario de agregar devolución,
    fuera del selector: se leen sin abrirlo."""
    formulario = elemento(html, "[data-agregar-devolucion]")
    return [texto(nota) for nota in elementos(formulario, "[data-devuelto-de-mas]")]


def test_la_caratula_de_la_autorizada_dice_cero_por_devolver_y_avisa_lo_devuelto_de_mas(
    client, direccion, con_una_autorizada
):
    autorizada = _devuelto_en_la_1(con_una_autorizada, "4000")
    client.force_login(direccion)

    html = client.get(_url("estimacion", autorizada.pk)).text

    assert _saldos(html, FONDO) == ("$3,617.28", "$4,000.00", f"$0.00 {SE_LE_DEVOLVIO_DE_MAS}")
    assert (
        texto(elemento(_por_devolver(html, FONDO), "[data-devuelto-de-mas]"))
        == SE_LE_DEVOLVIO_DE_MAS
    )
    # Control: Vicios ocultos no se devolvió de más y no avisa.
    assert _saldos(html, VICIOS) == ("$246.91", "$0.00", "$246.91")
    assert "data-devuelto-de-mas" not in _por_devolver(html, VICIOS)


def test_la_caratula_devuelta_justo_lo_retenido_dice_cero_sin_aviso(
    client, direccion, con_una_autorizada
):
    autorizada = _devuelto_en_la_1(con_una_autorizada, "3617.28")
    client.force_login(direccion)

    html = client.get(_url("estimacion", autorizada.pk)).text

    # La cifra en cero sí está: el aviso no falta porque la carátula saliera vacía.
    assert _saldos(html, FONDO) == ("$3,617.28", "$3,617.28", "$0.00")
    assert "data-devuelto-de-mas" not in html


def test_el_borrador_cuenta_lo_que_retiene_en_su_caratula_y_su_selector_si_avisa(
    client, control, con_una_autorizada
):
    _devuelto_en_la_1(con_una_autorizada, "4000")

    html = _borrador(client, control, con_una_autorizada)

    # 3,000.00 + 617.28 de la 1 + 617.28 del borrador, menos 4,000.00: sin aviso.
    assert _saldos(html, FONDO) == ("$4,234.56", "$4,000.00", "$234.56")
    # El selector no cuenta lo que retiene el borrador: 3,617.28 - 4,000.00 es de más. La opción
    # dice solo la cifra, que cabe en el selector cerrado; la nota va junto a él, una sola, la de
    # Fondo: Vicios ocultos no se devolvió de más.
    assert _opciones(html) == [
        f"{FONDO} · $0.00 por devolver",
        f"{VICIOS} · $246.91 por devolver",
    ]
    assert _notas_del_selector(html) == [f"{FONDO} · {SE_LE_DEVOLVIO_DE_MAS}"]


def test_la_caratula_del_borrador_devuelta_de_mas_dice_cero_y_avisa(
    client, control, con_una_autorizada
):
    _devuelto_en_la_1(con_una_autorizada, "4380.03")

    html = _borrador(client, control, con_una_autorizada)

    assert _saldos(html, FONDO) == ("$4,234.56", "$4,380.03", f"$0.00 {SE_LE_DEVOLVIO_DE_MAS}")
    assert (
        texto(elemento(_por_devolver(html, FONDO), "[data-devuelto-de-mas]"))
        == SE_LE_DEVOLVIO_DE_MAS
    )
    # Control: Vicios ocultos, en la misma carátula, no avisa.
    assert "data-devuelto-de-mas" not in _por_devolver(html, VICIOS)
    assert texto(_por_devolver(html, VICIOS)) == "$493.82"


def test_el_selector_devuelto_justo_lo_retenido_dice_cero_sin_aviso(
    client, control, con_una_autorizada
):
    _devuelto_en_la_1(con_una_autorizada, "3617.28")

    html = _borrador(client, control, con_una_autorizada)

    # La cifra en cero sí está: la nota no falta porque el selector saliera vacío.
    assert _opciones(html) == [
        f"{FONDO} · $0.00 por devolver",
        f"{VICIOS} · $246.91 por devolver",
    ]
    assert _notas_del_selector(html) == []


def test_el_borrador_rechaza_la_devolucion_de_la_devuelta_de_mas_con_cero_por_devolver(
    client, control, con_una_autorizada
):
    _devuelto_en_la_1(con_una_autorizada, "4000")
    fondo, vicios = (con_una_autorizada.retenciones.get(nombre=n) for n in (FONDO, VICIOS))
    client.force_login(control)
    url = _url("devoluciones_del_borrador", con_una_autorizada.pk)

    rechazada = client.post(url, {"retencion": fondo.pk, "monto": "0.01"}, follow=True)

    assert mensajes(rechazada.text) == [
        f"{FONDO} tiene $0.00 por devolver: la devolución no lo rebasa."
    ]
    assert not elementos(rechazada.text, "[data-devolucion]")
    # Control: el tope es por retención; Vicios ocultos sí se devuelve, y su renglón lleva la
    # marca que arriba no estaba.
    agregada = client.post(url, {"retencion": vicios.pk, "monto": "246.91"}, follow=True)
    assert mensajes(agregada.text) == ["Devolución agregada."]
    (renglon,) = elementos(agregada.text, "[data-devolucion]")
    assert texto(renglon).startswith(f"{VICIOS} $246.91")
