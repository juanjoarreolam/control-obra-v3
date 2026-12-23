"""Los sellos de los comprobantes ya guardados (ADR 0037): antes de verificar el sello al subir,
entraron sin verificarlo. Solo lee: lo corre `manage.py verificar_sellos` una vez, después de
desplegar la verificación, y lo que liste se resuelve sacándolo de la app o desligándolo, salvo las
facturas que algún pago nombra: esas no salen de la app (`sacar_comprobantes`), ni desligadas, y
van marcadas.

    revisar() -> Revision          # los que no pasan, con su motivo, los que no tienen su XML y
                                   # cuáles de esos nombra algún pago
    renglones(revision) -> [str]   # lo que dice el comando

Lee el XML de cada uno del bucket (`archivos.leer`) y lo verifica como al subirlo
(`cfdi.sello.verificar`). Un comprobante alterado ya guardado deja fuera al legítimo con su mismo
UUID, que sale repetido al subirlo: listado aquí, se saca y el legítimo se sube a mano; si algún
pago lo nombra, no se saca, y el legítimo no entra mientras siga guardado.
"""

from dataclasses import dataclass

import archivos
from cfdi import sello
from compras import cuadre
from compras.models import Comprobante

# La marca del renglón de una factura que algún pago nombra, y lo que el comando dice de ellas.
CON_PAGOS = "con pagos que la nombran"
CON_PAGOS_NO_SE_SACAN = (
    f"Las que dicen «{CON_PAGOS}» no salen de la app, ni desligadas; mientras sigan guardadas, el "
    "XML legítimo con su mismo UUID sale repetido al subirlo."
)


@dataclass(frozen=True)
class Revision:
    revisados: int
    no_pasan: list[tuple[Comprobante, str]]  # cada uno con su motivo
    sin_xml: list[Comprobante]
    con_pagos: frozenset[int]  # de esos, los pk de las facturas que algún pago nombra


def revisar() -> Revision:
    """Cada comprobante guardado, del más antiguo al más reciente: los que no pasan el sello y
    los que no tienen su XML en el bucket, y de esos, las que algún pago nombra.
    `archivos.AlmacenamientoNoDisponible` si el bucket falla: se vuelve a correr."""
    revisados, no_pasan, sin_xml = 0, [], []
    guardados = Comprobante.objects.select_related("pedido__empresa", "pedido__obra").order_by(
        "fecha_emision", "pk"
    )
    for comprobante in guardados.iterator(chunk_size=200):
        revisados += 1
        try:
            contenido = archivos.leer(comprobante.xml)
        except archivos.ArchivoInexistente:
            sin_xml.append(comprobante)
            continue
        try:
            sello.verificar(contenido)
        except sello.SelloInvalido as rechazo:
            no_pasan.append((comprobante, rechazo.motivo))
    listados = [c for c, _ in no_pasan] + sin_xml
    con_pagos = frozenset(cuadre.pagado_a_las_facturas(listados))
    return Revision(revisados, no_pasan, sin_xml, con_pagos)


def renglones(revision: Revision) -> list[str]:
    """Lo que dice el comando de `revision`: de cada comprobante, su UUID, su tipo y folio, su
    emisor, su situación, su pedido y, si algún pago la nombra, `CON_PAGOS`; de los que no pasan,
    también el motivo. Al final, si hay alguna con pagos, que esas no se sacan."""
    n = revision.revisados
    dicho = [f"Se revisó {n} comprobante." if n == 1 else f"Se revisaron {n} comprobantes."]
    if not revision.no_pasan and not revision.sin_xml:
        return [*dicho, "Todos pasan el sello y tienen su XML."]
    if revision.no_pasan:
        dicho.append(f"No pasan el sello ({len(revision.no_pasan)}):")
        dicho += [f"- {_de(c, revision)} · {motivo}" for c, motivo in revision.no_pasan]
    if revision.sin_xml:
        dicho.append(f"Sin su XML en el bucket ({len(revision.sin_xml)}):")
        dicho += [f"- {_de(c, revision)}" for c in revision.sin_xml]
    dicho.append("Lo de arriba se resuelve sacándolo de la app o desligándolo.")
    if revision.con_pagos:
        dicho.append(CON_PAGOS_NO_SE_SACAN)
    return dicho


def _de(comprobante: Comprobante, revision: Revision) -> str:
    pedido = comprobante.pedido
    partes = [
        comprobante.uuid,
        f"{comprobante.get_tipo_display().lower()} {comprobante.folio_mostrado}",
        comprobante.nombre_emisor,
        comprobante.get_situacion_display() or "sin situación",
        f"{pedido} de {pedido.obra}" if pedido else "sin pedido",
    ]
    if comprobante.pk in revision.con_pagos:
        partes.append(CON_PAGOS)
    return " · ".join(partes)
