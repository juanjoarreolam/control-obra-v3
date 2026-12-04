"""El aviso a control de obra al publicar una versión (spec #808, decisiones T28-D1 y T28-D3).

    al_publicar(version, de) -> Aviso | None   # lo emite la publicación, ya guardada y vigente

Lo que una versión deja pendiente para control de obra no entra en Pendientes (ADR 0011, enmienda
del 2026-11-26): al publicarla, quien puede elegir las partidas de control en la obra
(`presupuestos.editar`, que de serie solo tiene control de obra; el aviso sigue a la acción, ADR
0002) recibe, en `obras.avisos`, cuántas partidas de control dejó pendientes y cuántos conceptos
sin partida: «La versión 5 de Vivienda dejó 3 partidas de control pendientes y 2 conceptos sin
partida.». La versión base no cuenta: «Se publicó Urbanización: elige sus partidas de control.».
Quien publicó no lo recibe. Lleva liga a «Por revisar», en Partidas de control de ese presupuesto,
solo a quien la abre (`acceso.PARTIDAS`); los demás lo reciben sin ella.

Cuenta las partidas vigentes pendientes con la regla de pendientes (`vigente.pendientes`), cada
una una vez: las de cada causa, también la de la rama modelo que solo resuelve otra versión, y las
dos de cada pareja de una dentro de otra, la de adentro y la que la contiene (la que «Por revisar»
nombra en «Dentro de»). La que tiene causa y además está en una pareja cuenta una vez: sumar las
secciones de «Por revisar» daría de más. Y los conceptos sin partida, los que «Por revisar» cuenta.
No cuenta las retiradas, que no esperan una acción, ni las posiciones sin partida en la rama modelo,
que se siguen capturando.

El asunto es de cada presupuesto: la versión siguiente primero retira, para todos, el aviso de ese
presupuesto que nadie ha leído (`obras.avisos.retirar`) y después avisa, si deja algo. Así lo
reemplaza o lo retira también para quien publica, a quien `avisar` saca antes de reemplazar: sin el
retiro, un control de obra que publica conservaría sin leer las cuentas de la versión anterior. Lo
leído se queda, y el de otro presupuesto de la obra no se toca. Resolver en Partidas de control no
lo retira: tocar esas órdenes rompería su lectura única al guardar (#702, #706).
"""

from django.urls import reverse

from cuentas.acciones import Accion
from obras import avisos
from obras.models import Aviso
from presupuesto import partidas, vigente
from presupuesto.acceso import PARTIDAS
from presupuesto.models import Presupuesto, Version


def al_publicar(version: Version, de) -> Aviso | None:
    """Retira el aviso sin leer del presupuesto de `version`, ya vigente, y avisa lo que ella deja
    a quienes eligen sus partidas de control, menos a `de`, quien la publicó. Devuelve el aviso
    con liga (`obras.avisos.avisar`); None si no deja nada o no hay a quién avisar."""
    presupuesto = version.presupuesto
    asunto = _asunto(presupuesto)
    avisos.retirar(presupuesto.obra, asunto)
    if not (texto := _texto(version)):
        return None
    return avisos.avisar(
        presupuesto.obra,
        texto,
        a_quienes_puedan=[Accion.EDITAR_PRESUPUESTOS],
        de=de,
        enlace=reverse("presupuesto:partidas", args=[presupuesto.pk]) + "#pendientes",
        asunto=asunto,
        abre=PARTIDAS.abre,
    )


def _asunto(presupuesto: Presupuesto) -> str:
    return f"partidas de control del presupuesto {presupuesto.pk}"


def _texto(version: Version) -> str:
    """Lo que dice el aviso de la versión; "" si no deja partidas pendientes ni conceptos sin
    partida."""
    presupuesto = version.presupuesto
    if version.es_base:
        return f"Se publicó {presupuesto.nombre}: elige sus partidas de control."
    la_rama = vigente.rama_modelo(presupuesto)
    estado = vigente.estado_de_las_partidas(presupuesto, la_rama)
    cuentas = [
        _cuantos(
            len(estado.pendientes(la_rama.vigentes)),
            "partida de control pendiente",
            "partidas de control pendientes",
        ),
        _cuantos(
            len(partidas.conceptos_sin_partida(presupuesto)),
            "concepto sin partida",
            "conceptos sin partida",
        ),
    ]
    if not (dejo := [c for c in cuentas if c]):
        return ""
    return f"La versión {version.numero} de {presupuesto.nombre} dejó {' y '.join(dejo)}."


def _cuantos(n: int, uno: str, varios: str) -> str:
    """«1 concepto sin partida», «2 conceptos sin partida»; "" si son 0."""
    if not n:
        return ""
    return f"{n} {uno if n == 1 else varios}"
