"""El alta de un contrato con contratista con cero o más retenciones al contratista (spec #3,
ticket #11): cada una con nombre (único en su contrato, sin distinguir mayúsculas), % de 0 a 100
y lo retenido a la fecha de alta. El borrador calcula cada una sobre el importe sin IVA y deja
sobrescribir cada una con motivo; la estimación por autorizar las muestra a dirección; la
carátula da, por retención, lo retenido. Vale igual para subcontratos y destajos.

Datos comunes del ticket: subcontrato con IVA 16 %, retenciones «Fondo de garantía» 5 % y «Vicios
ocultos» 2 %; importe del periodo $12,345.67, amortización $1,234.57 (subtotal $11,111.10, IVA
$1,777.78) y una deducción de $150.00. Fondo retiene $617.28, Vicios $246.91 y el líquido es
$11,874.69."""

import datetime
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from subcontratos import contratos, estimaciones
from subcontratos.models import ContratoConContratista, RetencionDelContrato
from subcontratos.tests.utiles import (
    FONDO,
    FONDO_Y_VICIOS,
    VICIOS,
    a_mediodia,
    autorizado,
    con_alcance,
    contratista,
    de_la_spec_3,
    empresa,
    en_lotes,
)
from tests.elementos import elemento, elementos, mensajes, texto
from tests.enviados import IDS_CON_NO_EXISTE, NO_SON_PK
from tests.envio import como_datos, lo_que_manda
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

MENOS = "\N{MINUS SIGN}"  # con el que la carátula pinta lo que se resta
LAS_DOS = list(FONDO_Y_VICIOS)


def _alta(obra, quien, *, tipo="subcontrato", iva="16", retenciones=(), **datos):
    return contratos.dar_de_alta(
        quien,
        obra,
        tipo=tipo,
        contratista=contratista(),
        empresa=empresa(),
        dias_de_credito=0,
        iva=D(iva),
        retenciones=list(retenciones),
        **datos,
    )


def _lista(elegido) -> list[tuple[str, D, D]]:
    return [(r.nombre, r.porcentaje, r.retenido_al_alta) for r in elegido.retenciones.all()]


def _por_retencion(fila) -> list[tuple[str, D]]:
    return [(r.retencion.nombre, r.aplicada) for r in fila.retenciones]


def _del_ticket(obra, control, residente, direccion, muros, archivos, time_machine, retenciones):
    """El subcontrato de los datos comunes (`de_la_spec_3`), dado de alta con `retenciones` y
    autorizado el 6 oct con el anticipo del 5, con «Muro PB» del Edificio 1 capturado a 100 % (el
    importe del periodo) y la deducción de $150.00."""
    a_mediodia(time_machine, 6)
    elegido = de_la_spec_3(obra, control, direccion, muros, retenciones, anticipo_del=5)
    capturar_con_foto(
        archivos, residente, obra, en_lotes(muros["Muro PB"], 1), 100, maistro=el_maistro(obra)
    )
    estimaciones.agregar_deduccion(
        elegido.creado_por, elegido, texto="Material surtido", monto=D("150")
    )
    return elegido


@pytest.fixture
def con_dos(obra, control, residente, direccion, muros, time_machine, archivos_en_memoria):
    return _del_ticket(
        obra, control, residente, direccion, muros, archivos_en_memoria, time_machine, LAS_DOS
    )


# Alta con dos retenciones y sin ninguna.


def test_el_alta_con_dos_retenciones_y_lo_retenido_a_la_fecha_de_alta(obra, control):
    elegido = _alta(
        obra,
        control,
        retenciones=[
            contratos.RetencionDelAlta(f"  {FONDO} ", D("5"), D("3000")),
            contratos.RetencionDelAlta(VICIOS, D("2")),
        ],
    )

    assert _lista(elegido) == [
        (FONDO, D("5.00"), D("3000.00")),
        (VICIOS, D("2.00"), D("0.00")),
    ]
    assert contratos.datos_de(elegido)["retenciones"] == [
        contratos.RetencionDelAlta(FONDO, D("5.00"), D("3000.00")),
        contratos.RetencionDelAlta(VICIOS, D("2.00"), D("0.00")),
    ]


def test_con_fondo_y_vicios_el_borrador_retiene_cada_una_y_el_liquido_resta_las_dos(con_dos):
    fila = estimaciones.borrador(con_dos).caratula.actual

    assert (fila.importe, fila.amortizacion.aplicada) == (D("12345.67"), D("1234.57"))
    assert (fila.subtotal, fila.iva, fila.deducciones) == (D("11111.10"), D("1777.78"), D("150"))
    assert _por_retencion(fila) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]
    assert fila.liquido == D("11874.69")


def test_sin_retenciones_no_hay_fila_de_retencion_y_el_liquido_no_resta_ninguna(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    sin = _del_ticket(
        obra, control, residente, direccion, muros, archivos_en_memoria, time_machine, []
    )

    assert _lista(sin) == []
    fila = estimaciones.borrador(sin).caratula.actual
    assert (fila.importe, fila.iva) == (D("12345.67"), D("1777.78"))
    assert (fila.retenciones, fila.retenido) == ((), D("0"))
    assert fila.liquido == D("12738.88")


# El nombre no se repite en el contrato, sin distinguir mayúsculas.


def test_dos_retenciones_que_solo_difieren_en_mayusculas_se_rechazan(obra, control):
    with pytest.raises(contratos.ContratoRechazado, match="«fondo de garantía»"):
        _alta(
            obra,
            control,
            retenciones=[
                contratos.RetencionDelAlta(FONDO, D("5")),
                contratos.RetencionDelAlta("fondo de garantía", D("2")),
            ],
        )

    assert not RetencionDelContrato.objects.exists()
    # Control: con nombres distintos, se acepta.
    assert _lista(_alta(obra, control, retenciones=LAS_DOS)) == [
        (FONDO, D("5.00"), D("0.00")),
        (VICIOS, D("2.00"), D("0.00")),
    ]


def test_una_retencion_sin_nombre_se_rechaza(obra, control):
    with pytest.raises(contratos.ContratoRechazado, match="nombre de cada retención"):
        _alta(obra, control, retenciones=[contratos.RetencionDelAlta("   ", D("5"))])


# El % va de 0 a 100.


@pytest.mark.parametrize("porcentaje", ["0", "100"])
def test_el_porcentaje_de_0_y_de_100_se_acepta(obra, control, porcentaje):
    elegido = _alta(obra, control, retenciones=[contratos.RetencionDelAlta(FONDO, D(porcentaje))])

    assert _lista(elegido) == [(FONDO, D(porcentaje), D("0.00"))]


def test_el_porcentaje_de_100_01_se_rechaza(obra, control):
    with pytest.raises(contratos.ContratoRechazado, match=f"El % de «{FONDO}» va de 0 a 100."):
        _alta(obra, control, retenciones=[contratos.RetencionDelAlta(FONDO, D("100.01"))])


def test_lo_retenido_a_la_fecha_de_alta_negativo_se_rechaza(obra, control):
    with pytest.raises(contratos.ContratoRechazado, match="cero o más"):
        _alta(obra, control, retenciones=[contratos.RetencionDelAlta(FONDO, D("5"), D("-0.01"))])


# En borrador, los datos cambian la lista entera.


def test_en_borrador_los_datos_cambian_la_lista_de_retenciones(obra, control):
    elegido = _alta(obra, control, retenciones=LAS_DOS)

    contratos.cambiar_datos(
        elegido.creado_por,
        elegido,
        retenciones=[
            contratos.RetencionDelAlta(VICIOS, D("3"), D("100")),
            contratos.RetencionDelAlta("Limpieza", D("1")),
        ],
    )
    assert _lista(elegido) == [(VICIOS, D("3.00"), D("100.00")), ("Limpieza", D("1.00"), D("0"))]
    # Sin `retenciones`, los demás datos no las tocan.
    contratos.cambiar_datos(elegido.creado_por, elegido, iva=D("8"))
    assert _lista(elegido) == [(VICIOS, D("3.00"), D("100.00")), ("Limpieza", D("1.00"), D("0"))]
    with pytest.raises(contratos.ContratoRechazado, match="«LIMPIEZA»"):
        contratos.cambiar_datos(
            elegido.creado_por,
            elegido,
            retenciones=[
                contratos.RetencionDelAlta("Limpieza", D("1")),
                contratos.RetencionDelAlta("LIMPIEZA", D("2")),
            ],
        )
    contratos.cambiar_datos(elegido.creado_por, elegido, retenciones=[])
    assert _lista(elegido) == []


# Cada retención se calcula sobre el importe sin IVA, solo con importe positivo.


def test_el_destajo_sin_iva_retiene_el_5_por_ciento_del_importe(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    a_mediodia(time_machine, 5)
    destajo = _alta(
        obra,
        control,
        tipo="destajo",
        iva="0",
        retenciones=[contratos.RetencionDelAlta(FONDO, D("5"))],
    )
    con_alcance(destajo, muros["Muro PB"], D("8000"), 1)
    autorizado(destajo, control, direccion)
    capturar_con_foto(
        archivos_en_memoria,
        residente,
        obra,
        en_lotes(muros["Muro PB"], 1),
        100,
        maistro=el_maistro(obra),
    )
    estimaciones.cambiar_periodo(
        destajo.creado_por,
        destajo,
        inicio=datetime.date(2026, 10, 5),
        fin=datetime.date(2026, 10, 5),
    )

    fila = estimaciones.borrador(destajo).caratula.actual
    assert (fila.importe, fila.iva) == (D("8000.00"), D("0.00"))
    assert _por_retencion(fila) == [(FONDO, D("400.00"))]
    assert fila.liquido == D("7600.00")


def test_con_importe_cero_ninguna_retencion_se_calcula(obra, control, direccion, muros):
    elegido = _alta(obra, control, retenciones=LAS_DOS)
    con_alcance(elegido, muros["Muro PB"], D("12345.67"), 1)
    autorizado(elegido, control, direccion)

    fila = estimaciones.borrador(elegido).caratula.actual
    assert fila.importe == D("0")
    assert [(r.retencion.nombre, r.calculada) for r in fila.retenciones] == [
        (FONDO, D("0")),
        (VICIOS, D("0")),
    ]
    assert fila.retenido == D("0")


def test_con_importe_negativo_ninguna_retencion_se_calcula(
    con_dos, obra, control, residente, direccion, muros, archivos_en_memoria, time_machine
):
    estimaciones.autorizar(direccion, estimaciones.enviar(control, con_dos))
    a_mediodia(time_machine, 8)
    capturar_con_foto(
        archivos_en_memoria,
        residente,
        obra,
        en_lotes(muros["Muro PB"], 1),
        50,
        maistro=el_maistro(obra),
        motivo="Se demolió",
    )

    fila = estimaciones.borrador(con_dos).caratula.actual
    # El 5 % y el 2 % de lo que bajó serían -$308.64 y -$123.46.
    assert fila.importe == D("-6172.83")
    assert [(r.retencion.nombre, r.calculada) for r in fila.retenciones] == [
        (FONDO, D("0.00")),
        (VICIOS, D("0.00")),
    ]
    assert fila.retenido == D("0.00")


# Cada retención se sobrescribe con motivo, con un monto de cero o más; la calculada se conserva.


def test_vicios_sobrescrita_en_cero_con_motivo_conserva_la_calculada(con_dos):
    vicios = con_dos.retenciones.get(nombre=VICIOS)

    estimaciones.sobrescribir_retencion(
        con_dos.creado_por, con_dos, vicios, monto=D("0"), motivo="Sin vicios"
    )

    fila = estimaciones.borrador(con_dos).caratula.actual
    assert [(r.retencion.nombre, r.calculada, r.aplicada) for r in fila.retenciones] == [
        (FONDO, D("617.28"), D("617.28")),
        (VICIOS, D("246.91"), D("0.00")),
    ]
    assert fila.liquido == D("12121.60")


def test_sobrescribir_una_retencion_sin_motivo_se_rechaza(con_dos):
    vicios = con_dos.retenciones.get(nombre=VICIOS)

    with pytest.raises(estimaciones.EstimacionRechazada, match="motivo"):
        estimaciones.sobrescribir_retencion(
            con_dos.creado_por, con_dos, vicios, monto=D("0"), motivo="  "
        )

    fila = estimaciones.borrador(con_dos).caratula.actual
    assert _por_retencion(fila) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]
    assert fila.liquido == D("11874.69")


# La carátula da, por retención, lo retenido: lo de la fecha de alta más lo de las autorizadas.


def _retenido_por_retencion(caratula) -> list[tuple[str, D]]:
    return [(s.retencion.nombre, s.retenido) for s in caratula.por_retencion]


def test_la_caratula_da_lo_retenido_de_cada_retencion_con_lo_de_la_fecha_de_alta(
    obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    con_fondo_de_antes = [
        contratos.RetencionDelAlta(FONDO, D("5"), D("3000")),
        contratos.RetencionDelAlta(VICIOS, D("2")),
    ]
    elegido = _del_ticket(
        obra,
        control,
        residente,
        direccion,
        muros,
        archivos_en_memoria,
        time_machine,
        con_fondo_de_antes,
    )
    autorizada = estimaciones.enviar(control, elegido)
    estimaciones.autorizar(direccion, autorizada)

    caratula = estimaciones.de(autorizada).caratula
    assert _retenido_por_retencion(caratula) == [(FONDO, D("3617.28")), (VICIOS, D("246.91"))]
    assert caratula.retenido == D("3864.19")


# Lo enviado no cambia aunque después cambie el % del contrato.


def test_la_enviada_sigue_en_617_28_aunque_un_cambio_autorizado_baje_fondo_a_3_por_ciento(
    con_dos, control, direccion
):
    enviada = estimaciones.enviar(control, con_dos)
    cambio = contratos.proponer_cambio(
        control,
        con_dos,
        "Convenio del fondo",
        contratos.Retencion(D("3"), con_dos.retenciones.get(nombre=FONDO)),
    )
    contratos.autorizar_cambio(direccion, cambio)

    fila = estimaciones.de(enviada).caratula.actual
    assert _por_retencion(fila) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]
    enviada.refresh_from_db()
    assert (fila.liquido, enviada.liquido) == (D("11874.69"), D("11874.69"))
    # Control: rechazada, vuelve a borrador y Fondo ya retiene el 3 %.
    estimaciones.rechazar(direccion, enviada, "Revisa el periodo")
    assert _por_retencion(estimaciones.borrador(con_dos).caratula.actual) == [
        (FONDO, D("370.37")),
        (VICIOS, D("246.91")),
    ]


# Pantallas: el alta, el contrato, sus datos en borrador, el borrador de la estimación y la
# estimación por autorizar.


def _url(nombre, *args):
    return reverse(f"subcontratos:{nombre}", args=args)


def _con_filas(datos: dict, *filas, iniciales: int = 0, total: int = 3) -> dict:
    """`datos` más las filas de retenciones como las manda el formulario: (nombre, %, retenido)
    de cada una y, hasta `total`, vacías con el 0 que trae el retenido."""
    datos = datos | {
        "retenciones-TOTAL_FORMS": str(total),
        "retenciones-INITIAL_FORMS": str(iniciales),
    }
    for i in range(total):
        nombre, porcentaje, retenido = filas[i] if i < len(filas) else ("", "", "0")
        datos |= {
            f"retenciones-{i}-nombre": nombre,
            f"retenciones-{i}-porcentaje": porcentaje,
            f"retenciones-{i}-retenido": retenido,
        }
    return datos


def _alta_en_pantalla(*filas) -> dict:
    return _con_filas(
        {
            "tipo": "subcontrato",
            "contratista": contratista().pk,
            "empresa": empresa().pk,
            "dias_de_credito": "0",
            "iva": "16",
            "ya_estimado": "0",
            "anticipo_por_amortizar": "0",
        },
        *filas,
    )


def test_el_alta_en_pantalla_da_de_alta_el_contrato_con_fondo_y_vicios(client, obra, control):
    client.force_login(control)

    alta = client.post(
        _url("contratos", obra.pk), _alta_en_pantalla((FONDO, "5", "3000"), (VICIOS, "2", "0"))
    )

    nuevo = ContratoConContratista.objects.get()
    assert alta.url == _url("contrato", nuevo.pk)
    assert _lista(nuevo) == [(FONDO, D("5.00"), D("3000.00")), (VICIOS, D("2.00"), D("0.00"))]
    html = client.get(_url("contrato", nuevo.pk)).text
    assert [texto(r) for r in elementos(html, "[data-retencion-del-contrato]")] == [
        "5 % sobre el importe sin IVA",
        "2 % sobre el importe sin IVA",
    ]
    assert texto(elemento(html, f'[data-saldo-retencion-acumulada="{FONDO}"]')) == "$3,000.00"
    assert texto(elemento(html, f'[data-saldo-retencion-acumulada="{VICIOS}"]')) == "$0.00"
    assert "data-sin-retenciones" not in html


def test_el_alta_en_pantalla_sin_retenciones_no_le_da_ninguna(client, obra, control):
    client.force_login(control)

    client.post(_url("contratos", obra.pk), _alta_en_pantalla())

    nuevo = ContratoConContratista.objects.get()
    assert _lista(nuevo) == []
    html = client.get(_url("contrato", nuevo.pk)).text
    assert texto(elemento(html, "[data-sin-retenciones]")) == "Ninguna"
    assert "data-retencion-del-contrato" not in html


def test_el_alta_en_pantalla_con_el_nombre_repetido_dice_por_que_y_no_da_de_alta(
    client, obra, control
):
    client.force_login(control)

    respuesta = client.post(
        _url("contratos", obra.pk),
        _alta_en_pantalla((FONDO, "5", "0"), ("fondo de garantía", "2", "0")),
    )

    assert respuesta.status_code == 200
    assert not ContratoConContratista.objects.exists()
    assert "ya lleva una retención «fondo de garantía»" in texto(elemento(respuesta.text, "#nuevo"))


def test_el_alta_en_pantalla_con_una_fila_sin_nombre_la_senala(client, obra, control):
    client.force_login(control)

    respuesta = client.post(_url("contratos", obra.pk), _alta_en_pantalla(("", "5", "0")))

    assert respuesta.status_code == 200
    assert not ContratoConContratista.objects.exists()
    (primera, *_) = elementos(respuesta.text, "[data-retencion-del-alta]")
    assert "Escribe su nombre." in texto(primera)


def test_el_alta_en_pantalla_rechaza_el_100_01_por_ciento(client, obra, control):
    client.force_login(control)

    respuesta = client.post(_url("contratos", obra.pk), _alta_en_pantalla((FONDO, "100.01", "0")))

    assert respuesta.status_code == 200
    assert not ContratoConContratista.objects.exists()
    # Control: con 100 % se da de alta.
    client.post(_url("contratos", obra.pk), _alta_en_pantalla((FONDO, "100", "0")))
    assert _lista(ContratoConContratista.objects.get()) == [(FONDO, D("100.00"), D("0.00"))]


def test_el_alta_en_pantalla_pide_otra_fila_de_retenciones_sin_guardar_ni_tope(
    client, obra, control
):
    client.force_login(control)
    tres = [(FONDO, "5", "3000"), (VICIOS, "2", "0"), ("Limpieza", "1", "0")]

    otra = client.post(
        _url("contratos", obra.pk), _alta_en_pantalla(*tres) | {"otra_retencion": ""}
    )

    assert otra.status_code == 200
    assert not ContratoConContratista.objects.exists()
    nuevo = elemento(otra.text, "#nuevo")
    filas = elementos(nuevo, "[data-retencion-del-alta]")
    assert len(filas) == 4  # las tres escritas y una vacía más
    assert f'value="{FONDO}"' in filas[0] and 'value="3000"' in filas[0]
    assert 'value="Limpieza"' in filas[2]
    assert "errorlist" not in nuevo  # lo escrito se revisa al dar de alta, no al pedir otra
    # La cuarta entra al dar de alta, con lo que la pantalla manda.
    datos = como_datos(lo_que_manda(otra.text, "#nuevo"))
    datos |= {"retenciones-3-nombre": ["Calidad"], "retenciones-3-porcentaje": ["0.5"]}
    alta = client.post(_url("contratos", obra.pk), datos)
    elegido = ContratoConContratista.objects.get()
    assert alta.url == _url("contrato", elegido.pk)
    assert _lista(elegido) == [
        (FONDO, D("5.00"), D("3000.00")),
        (VICIOS, D("2.00"), D("0.00")),
        ("Limpieza", D("1.00"), D("0.00")),
        ("Calidad", D("0.50"), D("0.00")),
    ]


def test_los_datos_del_borrador_traen_sus_retenciones_y_las_cambian(client, obra, control):
    elegido = _alta(
        obra,
        control,
        retenciones=[
            contratos.RetencionDelAlta(FONDO, D("5"), D("3000")),
            contratos.RetencionDelAlta(VICIOS, D("2")),
        ],
    )
    client.force_login(control)

    html = client.get(_url("datos", elegido.pk)).text
    filas = elementos(html, "[data-retencion-del-alta]")
    assert len(filas) == 3  # las dos y una vacía
    assert f'value="{FONDO}"' in filas[0] and 'value="3000.00"' in filas[0]
    assert f'value="{VICIOS}"' in filas[1]
    (nombre_vacio,) = re.findall(r'<input[^>]*name="retenciones-2-nombre"[^>]*>', filas[2])
    assert "value=" not in nombre_vacio

    datos = {
        "tipo": "subcontrato",
        "contratista": contratista().pk,
        "empresa": empresa().pk,
        "dias_de_credito": "0",
        "iva": "16",
        "ya_estimado": "0",
        "anticipo_por_amortizar": "0",
    }
    respuesta = client.post(
        _url("datos", elegido.pk),
        _con_filas(datos, (FONDO, "4", "3000"), ("", "", ""), ("Limpieza", "1", "0"), iniciales=2),
    )

    assert respuesta.status_code == 302
    assert _lista(elegido) == [(FONDO, D("4.00"), D("3000.00")), ("Limpieza", D("1.00"), D("0"))]


def _retenciones_del_periodo(html) -> list[tuple[str, str]]:
    """Cada retención de la carátula del periodo, en su orden: su nombre y lo que retiene."""
    periodo = elemento(html, "[data-caratula-del-periodo]")
    return [
        (unescape(re.search(r'data-retencion="([^"]*)"', dd)[1]), texto(dd))
        for dd in elementos(periodo, "[data-retencion]")
    ]


def test_el_borrador_pinta_cada_retencion_y_sobrescribe_la_elegida(client, control, con_dos):
    client.force_login(control)
    html = client.get(_url("borrador", con_dos.pk)).text
    assert _retenciones_del_periodo(html) == [
        (FONDO, f"{MENOS}$617.28"),
        (VICIOS, f"{MENOS}$246.91"),
    ]
    vicios = con_dos.retenciones.get(nombre=VICIOS)
    assert len(elementos(html, "[data-sobrescribir-retencion]")) == 2

    sin_motivo = client.post(
        _url("retencion_del_borrador", con_dos.pk),
        {"retencion": vicios.pk, "monto": "0", "motivo": ""},
        follow=True,
    )
    assert any("motivo" in m for m in mensajes(sin_motivo.text))
    assert _retenciones_del_periodo(sin_motivo.text) == [
        (FONDO, f"{MENOS}$617.28"),
        (VICIOS, f"{MENOS}$246.91"),
    ]

    client.post(
        _url("retencion_del_borrador", con_dos.pk),
        {"retencion": vicios.pk, "monto": "0", "motivo": "Sin vicios"},
    )
    fila = estimaciones.borrador(con_dos).caratula.actual
    assert [(r.retencion.nombre, r.calculada, r.aplicada) for r in fila.retenciones] == [
        (FONDO, D("617.28"), D("617.28")),
        (VICIOS, D("246.91"), D("0.00")),
    ]
    html = client.get(_url("borrador", con_dos.pk)).text
    assert _retenciones_del_periodo(html) == [
        (FONDO, f"{MENOS}$617.28"),
        (VICIOS, "$0.00 en lugar de $246.91 calculados: Sin vicios"),
    ]


@pytest.mark.parametrize("retencion", NO_SON_PK, ids=IDS_CON_NO_EXISTE)
def test_sobrescribir_una_retencion_que_no_es_un_pk_se_rechaza_como_una_de_otro_contrato(
    client, control, con_dos, retencion
):
    """«²» y un número de 4,301 cifras (más de los que `int` lee) no son un pk: lo mismo que una
    retención que no es del contrato, no un error 500."""
    client.force_login(control)
    url = _url("retencion_del_borrador", con_dos.pk)
    datos = {"monto": "0", "motivo": "Sin vicios"}

    respuesta = client.post(url, {"retencion": retencion, **datos}, follow=True)

    assert mensajes(respuesta.text) == ["Esa retención no es de este contrato."]
    assert _retenciones_del_periodo(respuesta.text) == [
        (FONDO, f"{MENOS}$617.28"),
        (VICIOS, f"{MENOS}$246.91"),
    ]
    # Control: la retención del contrato se sobrescribe.
    vicios = con_dos.retenciones.get(nombre=VICIOS)
    guardada = client.post(url, {"retencion": vicios.pk, **datos}, follow=True)
    assert mensajes(guardada.text) == [f"Se guardó «{VICIOS}»."]


def test_el_borrador_sin_retenciones_no_pinta_fila_de_retencion(
    client, obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    sin = _del_ticket(
        obra, control, residente, direccion, muros, archivos_en_memoria, time_machine, []
    )
    client.force_login(control)

    html = client.get(_url("borrador", sin.pk)).text

    periodo = elemento(html, "[data-caratula-del-periodo]")
    assert "data-retencion=" not in periodo
    assert "data-sobrescribir-retencion" not in html
    assert "Material surtido" in periodo  # control: la carátula sí trae la deducción
    assert "$12,738.88" in periodo


def test_direccion_ve_cada_retencion_de_la_estimacion_por_autorizar(
    client, control, direccion, con_dos
):
    enviada = estimaciones.enviar(control, con_dos)
    client.force_login(direccion)

    html = client.get(_url("estimacion", enviada.pk)).text

    assert _retenciones_del_periodo(html) == [
        (FONDO, f"{MENOS}$617.28"),
        (VICIOS, f"{MENOS}$246.91"),
    ]


def test_la_caratula_en_pantalla_da_lo_retenido_de_cada_retencion(
    client, obra, control, residente, direccion, muros, time_machine, archivos_en_memoria
):
    elegido = _del_ticket(
        obra,
        control,
        residente,
        direccion,
        muros,
        archivos_en_memoria,
        time_machine,
        [
            contratos.RetencionDelAlta(FONDO, D("5"), D("3000")),
            contratos.RetencionDelAlta(VICIOS, D("2")),
        ],
    )
    autorizada = estimaciones.enviar(control, elegido)
    estimaciones.autorizar(direccion, autorizada)
    client.force_login(direccion)

    html = client.get(_url("estimacion", autorizada.pk)).text

    assert [texto(r) for r in elementos(html, "[data-retenido-de-la-retencion]")] == [
        "$3,617.28",
        "$246.91",
    ]
    assert texto(elemento(html, f'[data-retenido-de-la-retencion="{FONDO}"]')) == "$3,617.28"
    assert texto(elemento(html, "[data-retencion-acumulada]")) == "$3,864.19"
