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

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from subcontratos import contratos, estimaciones
from subcontratos.models import EstadoDeEstimacion
from subcontratos.tests.utiles import autorizado, con_alcance, con_rol, contrato, en_lotes
from tests.elementos import elemento, elementos, mensajes, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

FONDO, VICIOS = "Fondo de garantía", "Vicios ocultos"
MENOS = "\N{MINUS SIGN}"
NO_SE_DEVUELVEN = "Las deducciones son descuentos que no se le devuelven al contratista"


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def _hoy(time_machine, dia: int):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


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


def _subcontrato(obra, control, direccion, muros, *edificios, anticipo=None):
    """Un subcontrato con IVA 16 %, «Muro PB» a $12,345.67 en los `edificios`, «Fondo de
    garantía» 5 % con $3,000.00 retenidos a la fecha de alta y «Vicios ocultos» 2 %, autorizado;
    con `anticipo`, uno del 7 oct, posterior al día de su alta (el 6)."""
    retenciones = [
        contratos.RetencionDelAlta(FONDO, D("5"), D("3000")),
        contratos.RetencionDelAlta(VICIOS, D("2")),
    ]
    elegido = contrato(obra, control, retenciones=retenciones)
    con_alcance(elegido, muros["Muro PB"], D("12345.67"), *edificios)
    if anticipo:
        contratos.editar(elegido, contratos.Anticipo(D(anticipo), datetime.date(2026, 10, 7)))
    return autorizado(elegido, control, direccion)


@pytest.fixture
def con_fondo(obra, control, direccion, muros, capturar, time_machine):
    """El subcontrato de los datos comunes, autorizado el 6 oct, con el Edificio 1 a 100 % y la
    deducción de $150.00: Fondo tiene $3,000.00 por devolver, lo de la fecha de alta."""
    _hoy(time_machine, 6)
    elegido = _subcontrato(obra, control, direccion, muros, 1, anticipo="1234.57")
    capturar(1, 100)
    estimaciones.agregar_deduccion(elegido, texto="Material surtido", monto=D("150"))
    return elegido


@pytest.fixture
def con_una_autorizada(obra, control, direccion, muros, capturar, time_machine):
    """Con los Edificios 1 y 2: la Estimación 1, autorizada, retiene del 1 $617.28 de Fondo y
    $246.91 de Vicios; el borrador de la 2 vuelve a retenerlos del 2. Fondo tiene $3,617.28 por
    devolver y Vicios $246.91."""
    _hoy(time_machine, 6)
    elegido = _subcontrato(obra, control, direccion, muros, 1, 2)
    capturar(1, 100)
    estimaciones.autorizar(direccion, estimaciones.enviar(control, elegido))
    _hoy(time_machine, 8)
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
    assert "no cuenta lo que este borrador le retiene" in texto(
        elemento(html, "[data-agregar-devolucion]")
    )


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
    _hoy(time_machine, 6)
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
