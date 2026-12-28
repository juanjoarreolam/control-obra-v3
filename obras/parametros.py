"""Los parámetros de control de la obra: su nombre, su fecha de corte y su umbral de autorización.

    cambiar(quien, obra, *, nombre, fecha_de_corte, umbral_de_autorizacion) -> None

Cada cambio queda en el historial con lo que decía antes; el umbral es un monto, así que sus cifras
van en el detalle del renglón y no en su frase: debajo de ella las ve solo quien ve costos en la
obra (`cuentas.historial.cifras_del_cambio`). Guardar sin cambiar nada no deja renglón. Lo que se
puede escribir lo revisa el formulario (`obras.forms.FormularioDeObra`: el umbral va de 0 en
adelante y la fecha de corte no se cambia si la obra ya la usa) y quién puede, la vista
(`ADMINISTRAR_OBRAS`). Toma la obra como único candado de la operación (ADR 0010), para que el
renglón diga lo que de verdad había, y con ella tomada vuelve a preguntar si ya usa su fecha de
corte: quien la empieza a usar (la carga y la captura de compras previas, el saldo inicial de
avance) también toma la obra. Si la usa, `ValidationError` en `fecha_de_corte` y nada cambia.

Si la cifra del umbral cambió, avisa a quienes tienen Dirección en la obra o en todas, sin cifras
ni enlace y nunca a quien lo cambió (`obras.asignaciones.con_direccion`), en la misma transacción:
si el aviso falla, nada cambia."""

import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from cuentas import historial
from cuentas.historial import Dato
from obras import asignaciones, avisos, ficha
from obras.models import Obra


@transaction.atomic
def cambiar(
    quien,
    obra: Obra,
    *,
    nombre: str,
    fecha_de_corte: datetime.date,
    umbral_de_autorizacion: Decimal,
) -> None:
    tomada = Obra.objects.select_for_update(of=("self",)).get(pk=obra.pk)
    if fecha_de_corte != tomada.fecha_de_corte and (
        usos := ficha.usos_de_la_fecha_de_corte(tomada)
    ):
        raise ValidationError({"fecha_de_corte": ficha.no_se_cambia(usos)})
    antes = _datos(tomada)
    obra.nombre = nombre
    obra.fecha_de_corte = fecha_de_corte
    obra.umbral_de_autorizacion = umbral_de_autorizacion
    despues = _datos(obra)
    obra.save(update_fields=list(despues))
    historial.registrar_cambio(
        quien, f"Cambió la obra «{tomada}»", antes, despues, detalle={"obra": obra.pk}
    )
    if umbral_de_autorizacion != tomada.umbral_de_autorizacion:
        avisos.avisar(
            obra,
            f"{quien} cambió el umbral de autorización de «{obra}».",
            a=asignaciones.con_direccion([obra]),
            de=quien,
        )


def _datos(obra: Obra) -> dict[str, Dato]:
    return {
        "nombre": Dato("nombre", obra.nombre),
        "fecha_de_corte": Dato("fecha de corte", obra.fecha_de_corte),
        "umbral_de_autorizacion": Dato(
            "umbral de autorización", obra.umbral_de_autorizacion, es_monto=True
        ),
    }
