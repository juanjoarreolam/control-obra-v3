"""Un cambio al contrato agrega una retención al contratista, le cambia el % a una o quita una que
nunca retuvo (spec #3, ticket #13). Antes de autorizarlo dice lo que hará con cada retención, y
surte efecto al autorizarlo dirección, como los demás cambios. Una retención que ya retuvo no se
quita: se le baja el % a cero.

Datos comunes de la spec: subcontrato con IVA 16 %, retenciones «Fondo de garantía» 5 % y «Vicios
ocultos» 2 %; importe del periodo $12,345.67, amortización $1,234.57 (subtotal $11,111.10, IVA
$1,777.78) y una deducción de $150.00. Fondo retiene $617.28, Vicios $246.91 y el líquido es
$11,874.69."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from subcontratos import contratos, estimaciones
from subcontratos.models import CambioAlContrato, RetencionDelContrato
from subcontratos.tests.utiles import autorizado, con_alcance, contrato, en_lotes
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

FONDO, VICIOS = "Fondo de garantía", "Vicios ocultos"


@pytest.fixture
def subcontrato(obra, control, residente, direccion, muros, time_machine, archivos_en_memoria):
    """El subcontrato de los datos comunes, autorizado el 6 oct, con las `retenciones` que se le
    pidan ((nombre, %, retenido a la fecha de alta)), «Muro PB» del Edificio 1 a $12,345.67
    capturado a 100 % (el importe del periodo), un anticipo de $1,234.57 (su amortización) y la
    deducción de $150.00. Las retenciones se le ponen directo en la lista: el alta con varias es de
    otro ticket."""

    def hacer(*retenciones):
        time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)
        elegido = contrato(obra, control, retencion=D("0"))
        for nombre, porcentaje, al_alta in retenciones:
            RetencionDelContrato.objects.create(
                contrato=elegido, nombre=nombre, porcentaje=porcentaje, retenido_al_alta=al_alta
            )
        con_alcance(elegido, muros["Muro PB"], D("12345.67"), 1)
        contratos.editar(elegido, contratos.Anticipo(D("1234.57"), datetime.date(2026, 10, 5)))
        autorizado(elegido, control, direccion)
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros["Muro PB"], 1),
            100,
            maistro=el_maistro(obra),
        )
        estimaciones.agregar_deduccion(elegido, texto="Material surtido", monto=D("150"))
        return elegido

    return hacer


def _del_borrador(elegido) -> list[tuple[str, D]]:
    """Lo que retiene cada retención en el borrador de la estimación del contrato."""
    fila = estimaciones.borrador(elegido).caratula.actual
    return [(r.retencion.nombre, r.aplicada) for r in fila.retenciones]


def _lineas(client, quien, cambio) -> list[str]:
    """Lo que el cambio dice que hará, una línea por modificación, en la pantalla del contrato."""
    client.force_login(quien)
    pantalla = client.get(reverse("subcontratos:contrato", args=[cambio.contrato_id])).text
    del_cambio = elemento(pantalla, f"#cambio-{cambio.pk}")
    return [texto(m) for m in elementos(del_cambio, "[data-modificacion]")]


def _de_la(enviada) -> list[tuple[str, D]]:
    """Lo que retuvo cada retención en una estimación enviada, como lo congeló."""
    fila = estimaciones.de(enviada).caratula.actual
    return [(r.retencion.nombre, r.aplicada) for r in fila.retenciones]


def _retenciones(elegido) -> list[tuple[str, D, D]]:
    return [(r.nombre, r.porcentaje, r.retenido_al_alta) for r in elegido.retenciones.all()]


# Un cambio agrega una retención.


def test_un_cambio_agrega_una_retencion_y_autorizado_el_borrador_la_retiene(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))

    cambio = contratos.proponer_cambio(
        control, elegido, "Se pacta vicios ocultos", contratos.RetencionNueva(VICIOS, D("2"))
    )

    assert _lineas(client, direccion, cambio) == ["Vicios ocultos: retención nueva de 2 %"]
    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]
    contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [
        (FONDO, D("5.00"), D("0.00")),
        (VICIOS, D("2.00"), D("0.00")),
    ]
    assert _del_borrador(elegido) == [(FONDO, D("617.28")), (VICIOS, D("246.91"))]
    assert estimaciones.borrador(elegido).caratula.actual.liquido == D("11874.69")


def test_el_nombre_va_sin_espacios_de_mas_y_no_vacio(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))

    with pytest.raises(contratos.ContratoRechazado, match="Escribe el nombre"):
        contratos.proponer_cambio(control, elegido, "Sin nombre", contratos.RetencionNueva(" ", 2))
    cambio = contratos.proponer_cambio(
        control, elegido, "Se pacta vicios", contratos.RetencionNueva(f"  {VICIOS} ", D("2"))
    )
    assert [r.nombre for r in contratos.plan_del_cambio(cambio).retenciones] == [VICIOS]


# Un cambio mueve el % de una.


def test_un_cambio_mueve_el_porcentaje_de_una_y_dice_de_cual_a_cual(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))

    cambio = contratos.proponer_cambio(
        control, elegido, "Convenio del fondo", contratos.Retencion(D("3"), FONDO)
    )

    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 5 % a 3 %"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _del_borrador(elegido) == [(FONDO, D("370.37")), (VICIOS, D("246.91"))]
    # Autorizado, sigue diciendo de cuál a cuál pasó.
    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 5 % a 3 %"]


def test_el_cambio_dice_el_porcentaje_de_hoy_aunque_otro_lo_haya_movido_despues(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio = contratos.proponer_cambio(
        control, elegido, "Convenio del fondo", contratos.Retencion(D("3"), FONDO)
    )
    otro = contratos.proponer_cambio(control, elegido, "Sube", contratos.Retencion(D("4"), FONDO))
    contratos.autorizar_cambio(direccion, otro)

    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 4 % a 3 %"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: de 4 % a 3 %"]
    assert _del_borrador(elegido) == [(FONDO, D("370.37"))]


def test_si_otro_cambio_ya_lo_dejo_en_ese_porcentaje_lo_dice(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio, otro = (
        contratos.proponer_cambio(control, elegido, "Convenio", contratos.Retencion(D("3"), FONDO))
        for _ in range(2)
    )
    contratos.autorizar_cambio(direccion, otro)

    assert _lineas(client, direccion, cambio) == ["Fondo de garantía: ya está en 3 %"]
    # Control: el autorizado dice de cuál a cuál pasó.
    assert _lineas(client, direccion, otro) == ["Fondo de garantía: de 5 % a 3 %"]


# El nombre nuevo no repite uno del contrato, sin distinguir mayúsculas.


def test_el_nombre_nuevo_no_repite_uno_del_contrato_sin_distinguir_mayusculas(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))

    with pytest.raises(contratos.ContratoRechazado, match="ya lleva una retención"):
        contratos.proponer_cambio(
            control, elegido, "Otro fondo", contratos.RetencionNueva("fondo de garantía", D("2"))
        )
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()
    # Control: otro nombre sí.
    contratos.proponer_cambio(
        control, elegido, "Se pacta vicios", contratos.RetencionNueva(VICIOS, D("2"))
    )
    assert CambioAlContrato.objects.filter(contrato=elegido).count() == 1


def test_al_autorizar_se_revisa_otra_vez_que_el_nombre_no_se_repita(
    subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))
    primero, segundo = (
        contratos.proponer_cambio(
            control, elegido, "Se pacta vicios", contratos.RetencionNueva(nombre, D("2"))
        )
        for nombre in (VICIOS, "VICIOS OCULTOS")
    )
    contratos.autorizar_cambio(direccion, primero)

    with pytest.raises(contratos.ContratoRechazado, match="ya lleva una retención"):
        contratos.autorizar_cambio(direccion, segundo)
    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00")), (VICIOS, D("2.00"), D("0.00"))]


# Solo se quita una retención que nunca retuvo; si no, se le baja el % a cero.


def test_sin_acumulado_y_sin_estimaciones_enviadas_se_quita(
    client, subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "2", "0"))
    vicios = elegido.retenciones.get(nombre=VICIOS)
    # Lo que el borrador le sobrescribió se va con ella.
    estimaciones.sobrescribir_retencion(elegido, vicios, monto=D("100"), motivo="Revisión")

    cambio = contratos.proponer_cambio(
        control, elegido, "Sin vicios ocultos", contratos.SinRetencion(vicios)
    )

    assert _lineas(client, direccion, cambio) == ["Vicios ocultos: se quita"]
    contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00"))]
    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]
    assert _lineas(client, direccion, cambio) == ["Vicios ocultos: se quita"]


def test_con_acumulado_a_la_fecha_de_alta_no_se_quita_y_dice_que_se_le_baje_a_cero(
    subcontrato, control
):
    elegido = subcontrato((FONDO, "5", "3000"))

    with pytest.raises(contratos.ContratoRechazado, match="Bájale el % a cero"):
        contratos.proponer_cambio(
            control,
            elegido,
            "Sin fondo",
            contratos.SinRetencion(elegido.retenciones.get(nombre=FONDO)),
        )
    assert not CambioAlContrato.objects.filter(contrato=elegido).exists()


def test_con_lo_retenido_en_una_estimacion_por_autorizar_no_se_quita(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))
    enviada = estimaciones.enviar(control, elegido)
    assert _de_la(enviada) == [(FONDO, D("617.28"))]

    with pytest.raises(contratos.ContratoRechazado, match="ya retuvo"):
        contratos.proponer_cambio(
            control,
            elegido,
            "Sin fondo",
            contratos.SinRetencion(elegido.retenciones.get(nombre=FONDO)),
        )


def test_bajar_a_cero_la_que_tiene_acumulado_se_acepta(subcontrato, control, direccion):
    elegido = subcontrato((FONDO, "5", "3000"))

    cambio = contratos.proponer_cambio(
        control, elegido, "Ya no retiene", contratos.Retencion(D("0"), FONDO)
    )
    contratos.autorizar_cambio(direccion, cambio)

    assert _retenciones(elegido) == [(FONDO, D("0.00"), D("3000.00"))]
    assert _del_borrador(elegido) == [(FONDO, D("0.00"))]


def test_la_que_retuvo_mientras_el_cambio_esperaba_ya_no_se_quita_al_autorizar(
    subcontrato, control, direccion
):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Sin fondo",
        contratos.SinRetencion(elegido.retenciones.get(nombre=FONDO)),
    )
    estimaciones.enviar(control, elegido)

    with pytest.raises(contratos.ContratoRechazado, match="ya retuvo"):
        contratos.autorizar_cambio(direccion, cambio)
    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00"))]


def test_la_que_solo_retuvo_cero_en_las_enviadas_se_quita(subcontrato, control, direccion):
    elegido = subcontrato((FONDO, "5", "0"), (VICIOS, "0", "0"))
    enviada = estimaciones.enviar(control, elegido)
    estimaciones.autorizar(direccion, enviada)
    assert _de_la(enviada) == [(FONDO, D("617.28")), (VICIOS, D("0.00"))]

    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Sin vicios",
        contratos.SinRetencion(elegido.retenciones.get(nombre=VICIOS)),
    )
    contratos.autorizar_cambio(direccion, cambio)

    assert _retenciones(elegido) == [(FONDO, D("5.00"), D("0.00"))]
    assert _de_la(enviada) == [(FONDO, D("617.28"))]
    enviada.refresh_from_db()
    assert enviada.liquido == D("12121.60")  # Vicios retenía 0 %: lo congelado no cambia


def test_no_se_quita_la_retencion_de_otro_contrato(obra, subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))
    otro = contrato(obra, control, retencion=D("5"))

    with pytest.raises(contratos.ContratoRechazado, match="no es de este contrato"):
        contratos.proponer_cambio(
            control, elegido, "Por error", contratos.SinRetencion(contratos.la_retencion(otro))
        )


# El cambio surte efecto al autorizarlo dirección, como los demás.


def test_por_autorizar_el_borrador_sigue_en_5(subcontrato, control):
    elegido = subcontrato((FONDO, "5", "0"))

    contratos.proponer_cambio(control, elegido, "Convenio", contratos.Retencion(D("3"), FONDO))

    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]


def test_autorizado_por_direccion_el_borrador_pasa_a_3(subcontrato, control, direccion):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio = contratos.proponer_cambio(
        control, elegido, "Convenio", contratos.Retencion(D("3"), FONDO)
    )

    contratos.autorizar_cambio(direccion, cambio)

    assert _del_borrador(elegido) == [(FONDO, D("370.37"))]


def test_quien_lo_propuso_sin_ser_direccion_no_lo_autoriza(subcontrato, gerente, direccion):
    elegido = subcontrato((FONDO, "5", "0"))
    cambio = contratos.proponer_cambio(
        gerente, elegido, "Convenio", contratos.Retencion(D("3"), FONDO)
    )

    with pytest.raises(contratos.ContratoRechazado, match="No puedes autorizar"):
        contratos.autorizar_cambio(gerente, cambio)
    assert _del_borrador(elegido) == [(FONDO, D("617.28"))]
    # Control: dirección sí.
    contratos.autorizar_cambio(direccion, cambio)
    assert _del_borrador(elegido) == [(FONDO, D("370.37"))]
