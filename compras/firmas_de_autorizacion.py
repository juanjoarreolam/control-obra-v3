"""La firma de autorización de cada obra (spec #28): la imagen con que la obra respalda sus
pedidos, sea cual sea la empresa a cuyo nombre se emiten, con el cargo de quien firma
(obligatorio) y su nombre (opcional: puede ir solo el cargo). Hay a lo más una por obra.

    prefijo(obra) -> str                     # para `archivos.subida(..., formato=FIRMAS)`
    guardar(quien, obra, *, cargo, nombre="", ficha="", mostrado=None)
    quitar(quien, obra)
    de(obra) -> FirmaDeAutorizacion | None   # la que tiene; None si no tiene
    de_las_obras() -> [(Obra, FirmaDeAutorizacion | None)]   # todas, por nombre
    bloquear(obra) -> FirmaDeAutorizacion | None             # su candado, releída

Solo el administrador la sube, la cambia o la quita (la vista pide `ADMINISTRAR_OBRAS`); cada
cambio queda en el historial. La imagen se sube directo al bucket (`archivos`, con la ficha de
su prefijo: la de una obra no sirve para otra ni para un logo) y, al guardarla, el servidor la
abre: rechaza lo que no sea un PNG o un JPEG legible y guarda una copia reducida a la caja de la
firma (`compras.imagenes`), que es la que imprime el PDF. Guardarla sin imagen nueva conserva la
que tenía; una firma nueva la necesita.

La imagen, el nombre y el cargo son de la misma persona: si cualquiera de los tres cambió después de
lo `mostrado` en la pantalla, quien cambia alguno no guarda ninguno (`cuentas.lo_mostrado`,
`Cambiaron`).

Cada pedido la toma al emitirse (`pedidos`) y la conserva: cambiarla o quitarla no toca los ya
emitidos. Su fila la bloquea solo este module (`bloquear`, ADR 0010): la emisión la toma después
de la empresa, y guardarla o quitarla la toma como único candado antes de leer la que tiene, así
que una emisión y un cambio de firma no se cruzan, ni dos cambios. La obra no se bloquea.
Quitarla deja la fila vacía. La primera alta crea la fila; si dos llegan a la vez, la restricción
única deja una sola: la segunda espera a la primera y entra como cambio.
"""

from django.db import transaction

import archivos
from compras import imagenes
from compras.models import CAMPOS_DE_LA_FIRMA, FirmaDeAutorizacion
from cuentas import historial
from cuentas.lo_mostrado import lo_que_queda
from obras.models import Obra


class FirmaRechazada(Exception):
    """El mensaje es para el administrador."""


def prefijo(obra: Obra) -> str:
    """La ficha de la subida solo sirve para la firma de esta obra."""
    return f"obras/obra-{obra.pk}/firma-de-autorizacion/"


@transaction.atomic
def guardar(
    quien,
    obra: Obra,
    *,
    cargo: str,
    nombre: str = "",
    ficha: str = "",
    mostrado: dict | None = None,
) -> None:
    """Pone o cambia la firma de la obra. Sin `ficha` conserva la imagen que tenía. `mostrado`: el
    `cargo`, el `nombre` y la `imagen` (su clave) que mostraba la pantalla."""
    cargo, nombre = " ".join((cargo or "").split()), " ".join((nombre or "").split())
    if not cargo:
        raise FirmaRechazada("Escribe el cargo de quien firma.")
    imagen = ""
    if ficha:
        imagen = imagenes.guardar_reducida(
            ficha, prefijo(obra), archivos.FIRMAS, imagenes.CAJA_DE_LA_FIRMA, rechazo=FirmaRechazada
        )
    actual = bloquear(obra)
    if actual is None:
        # Si otra alta de la misma obra se adelanta, esta espera a que termine y no inserta.
        FirmaDeAutorizacion.objects.bulk_create(
            [FirmaDeAutorizacion(obra=obra)], ignore_conflicts=True
        )
        actual = bloquear(obra)
    ahora = {
        "cargo": actual.cargo_de_la_firma,
        "nombre": actual.nombre_de_la_firma,
        "imagen": actual.firma,
    }
    # La clave que mostraba la pantalla solo se compara: la que se guarda es la que hay o la nueva.
    mostrado = {**ahora, **(mostrado or {})}
    enviado = {"cargo": cargo, "nombre": nombre, "imagen": imagen or mostrado["imagen"]}
    queda = lo_que_queda(mostrado, enviado, ahora, juntos=True)
    if not queda["imagen"]:
        raise FirmaRechazada("Sube la imagen de la firma.")
    if queda == ahora:
        return
    if not actual.firma:
        que = "Puso la firma de autorización"
    else:
        que = "Cambió la firma de autorización" + (" con otra imagen" if imagen else "")
    actual.firma = queda["imagen"]
    actual.cargo_de_la_firma = cargo = queda["cargo"]
    actual.nombre_de_la_firma = nombre = queda["nombre"]
    actual.save(update_fields=CAMPOS_DE_LA_FIRMA)
    quien_firma = f"{cargo}, {nombre}" if nombre else cargo
    historial.registrar(quien, f"{que} de la obra «{obra}»: {quien_firma}.")


@transaction.atomic
def quitar(quien, obra: Obra) -> None:
    """Deja a la obra sin firma; si no la tiene, no hace nada."""
    actual = bloquear(obra)
    if actual is None or not actual.firma:
        return
    actual.firma = actual.cargo_de_la_firma = actual.nombre_de_la_firma = ""
    actual.save(update_fields=CAMPOS_DE_LA_FIRMA)
    historial.registrar(quien, f"Quitó la firma de autorización de la obra «{obra}».")


def de(obra: Obra) -> FirmaDeAutorizacion | None:
    return FirmaDeAutorizacion.objects.filter(obra=obra).exclude(firma="").first()


def de_las_obras() -> list[tuple[Obra, FirmaDeAutorizacion | None]]:
    """Todas las obras, por nombre, cada una con su firma (None: sin firma)."""
    suyas = {f.obra_id: f for f in FirmaDeAutorizacion.objects.exclude(firma="")}
    return [(obra, suyas.get(obra.pk)) for obra in Obra.objects.order_by("nombre", "pk")]


def bloquear(obra: Obra | int) -> FirmaDeAutorizacion | None:
    """Toma el candado de la fila de la firma de la obra (`obra` o su pk), solo esa fila, dentro
    de la transacción de quien la opera, y la devuelve releída; None si la obra no tiene fila."""
    return FirmaDeAutorizacion.objects.select_for_update(of=("self",)).filter(obra=obra).first()
