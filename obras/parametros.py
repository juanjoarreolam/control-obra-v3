"""Los parámetros de control de la obra: su nombre, su fecha de corte y su umbral de autorización.

    dar_de_alta(quien, obra) -> None                # la guarda con lo que nace con ella
    registrar_al_dar_de_alta(nombre, despues)       # otra app anota lo suyo de la obra nueva
    cambiar(quien, obra, *, nombre, fecha_de_corte, umbral_de_autorizacion, mostrado=None) -> None
    registrar_al_renombrar(nombre, antes, despues)   # otra app sigue el nombre de la obra

Cada cambio queda en el historial con lo que decía antes; el umbral es un monto, así que sus cifras
van en el detalle del renglón y no en su frase: debajo de ella las ve solo quien ve costos en la
obra (`cuentas.historial.cifras_del_cambio`). Guardar sin cambiar nada no deja renglón. Lo que se
puede escribir lo revisa el formulario (`obras.forms.FormularioDeObra`: el umbral va de 0 en
adelante y la fecha de corte no se cambia si la obra ya la usa) y quién puede, la vista
(`ADMINISTRAR_OBRAS`). Toma la obra (ADR 0010), para que el renglón diga lo que de
verdad había; antes de ella, solo lo que tome quien sigue su nombre (`registrar_al_renombrar`: el
almacén, que va antes en el orden). Con la obra tomada vuelve a preguntar si ya usa su fecha de
corte: quien la empieza a usar (la carga y la captura de compras previas, el saldo inicial de
avance) también toma la obra. Si la usa, `ValidationError` en `fecha_de_corte` y nada cambia.

Con lo `mostrado` en la pantalla, guarda solo lo que cambió quien la envía, comparado con la obra ya
tomada (`cuentas.lo_mostrado`): `Cambiaron`, sin cambiar nada, si otro cambió lo mismo.

Si la cifra del umbral cambió, avisa a quienes tienen Dirección en la obra o en todas, sin cifras
ni enlace y nunca a quien lo cambió (`obras.asignaciones.con_direccion`), en la misma transacción:
si el aviso falla, nada cambia."""

import datetime
from collections.abc import Callable
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction

from cuentas import historial
from cuentas.historial import Dato
from cuentas.lo_mostrado import lo_que_queda
from obras import asignaciones, avisos, ficha
from obras.models import Obra

_al_dar_de_alta: dict[str, Callable[[object, Obra], None]] = {}
_al_renombrar: dict[str, tuple[Callable, Callable]] = {}


def registrar_al_dar_de_alta(nombre: str, despues: Callable[[object, Obra], None]) -> None:
    """Lo que otra app (de arriba: `obras` no la conoce) hace con la obra recién dada de alta y con
    quien la dio: `despues(quien, obra)`, en la transacción de `dar_de_alta`. Lo llama el almacén al
    arrancar, para dejar en el historial quién creó el que nació con ella."""
    _al_dar_de_alta[nombre] = despues


@transaction.atomic
def dar_de_alta(quien, obra: Obra) -> None:
    """Guarda la obra nueva, que llega sin guardar, con su almacén, o no queda ninguno de los dos:
    nace al guardarla, en una señal que Django manda cuando la transacción de `save()` ya cerró."""
    obra.save()
    for despues in _al_dar_de_alta.values():
        despues(quien, obra)


def registrar_al_renombrar[Tomado](
    nombre: str,
    antes: Callable[[Obra], Tomado],
    despues: Callable[[object, Tomado, str, str], None],
) -> None:
    """Lo que otra app (de arriba: `obras` no la conoce) guarda con el nombre de la obra y que
    `cambiar` lleva al nuevo, en su transacción. `antes(obra)` corre siempre y antes de tomar la
    obra: toma lo suyo, que en el orden de candados va primero, y lo devuelve. No puede leer el
    nombre de esa obra, que ya trae lo que se envió. `despues(quien, tomado, anterior, nuevo)` corre
    con la obra ya guardada, solo si el nombre cambió. Lo llama el almacén al arrancar, por el que
    surte a la obra."""
    _al_renombrar[nombre] = antes, despues


@transaction.atomic
def cambiar(
    quien,
    obra: Obra,
    *,
    nombre: str,
    fecha_de_corte: datetime.date,
    umbral_de_autorizacion: Decimal,
    mostrado: dict | None = None,
) -> None:
    tomado = {quien_sigue: toma(obra) for quien_sigue, (toma, _) in _al_renombrar.items()}
    tomada = Obra.objects.select_for_update(of=("self",)).get(pk=obra.pk)
    enviado = {
        "nombre": nombre,
        "fecha_de_corte": fecha_de_corte,
        "umbral_de_autorizacion": umbral_de_autorizacion,
    }
    queda = lo_que_queda(mostrado, enviado, {campo: getattr(tomada, campo) for campo in enviado})
    fecha_de_corte = queda["fecha_de_corte"]
    if fecha_de_corte != tomada.fecha_de_corte and (
        usos := ficha.usos_de_la_fecha_de_corte(tomada)
    ):
        raise ValidationError({"fecha_de_corte": ficha.no_se_cambia(usos)})
    antes = _datos(tomada)
    for campo, valor in queda.items():
        setattr(obra, campo, valor)
    despues = _datos(obra)
    obra.save(update_fields=list(despues))
    if obra.nombre != tomada.nombre:
        for quien_sigue, (_, sigue) in _al_renombrar.items():
            sigue(quien, tomado[quien_sigue], tomada.nombre, obra.nombre)
    historial.registrar_cambio(
        quien, f"Cambió la obra «{tomada}»", antes, despues, detalle={"obra": obra.pk}
    )
    if obra.umbral_de_autorizacion != tomada.umbral_de_autorizacion:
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
