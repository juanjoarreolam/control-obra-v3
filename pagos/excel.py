"""El Excel del reporte de pagos: un libro de una hoja con lo mismo que la pantalla, renglón por
renglón, armado desde lo que devuelve `pagos.reporte` (nunca desde la plantilla HTML), para que
pantalla y Excel no se separen.

    del_reporte(reporte, *, empresa=None, obra=None) -> bytes   # con los filtros de la pantalla

Sin formato especial, como los de Reportes: arriba, lo de cada empresa en cada obra (lo pagado, lo
programado, lo vencido y lo por vencer al cierre, con su fecha en el encabezado, y lo retenido por
devolver), con su total; debajo, tras una
fila vacía, el detalle de lo programado; y al final los datos del reporte (el periodo, sus días y
los filtros). Los importes van como números a centavos y las fechas, como fechas; sin fórmulas. La
hoja es la común (`presupuesto.hoja_de_excel`): un `Decimal` es un importe.
"""

from pagos import filtro
from pagos.reporte import Reporte
from presupuesto.hoja_de_excel import Hoja

PROGRAMADO = (
    "Obra",
    "Empresa",
    "Documento",
    "Pedido o contrato",
    "Proveedor o contratista",
    "Programada",
    "Saldo al cierre",
)
TOTAL = "Total"
SIN_GRUPOS = "Nada pagado, programado, por pagar ni retenido en el periodo."
SIN_PROGRAMADO = "Nada programado para el periodo."
IMPORTES = "Con IVA; lo retenido, sin IVA, como se retuvo"


def del_reporte(reporte: Reporte, *, empresa=None, obra=None) -> bytes:
    hoja = Hoja("Reporte de pagos")
    hoja.fila(
        "Obra",
        "Empresa",
        "Pagado",
        "Programado",
        f"Vencido {reporte.al_cierre}",
        f"Por vencer {reporte.al_cierre}",
        "Retenido por devolver",
    )
    for grupo in reporte.grupos:
        hoja.fila(
            grupo.obra.nombre,
            nombre_de_la_empresa(grupo.empresa),
            grupo.pagado,
            grupo.programado,
            grupo.vencido,
            grupo.por_vencer,
            grupo.retenido,
        )
    if reporte.grupos:
        hoja.fila(
            TOTAL,
            None,
            reporte.pagado,
            reporte.programado,
            reporte.vencido,
            reporte.por_vencer,
            reporte.retenido,
        )
    else:
        hoja.fila(SIN_GRUPOS)

    hoja.vacia()
    hoja.fila(*PROGRAMADO)
    for renglon in reporte.de_lo_programado:
        hoja.fila(
            renglon.obra.nombre,
            nombre_de_la_empresa(renglon.empresa),
            renglon.nombre,
            renglon.folio_del_pedido_o_contrato,
            renglon.proveedor_o_contratista,
            renglon.programada,
            renglon.saldo,
        )
    if not reporte.de_lo_programado:
        hoja.fila(SIN_PROGRAMADO)

    hoja.vacia()
    hoja.fila("Reporte de pagos", reporte.titulo)
    hoja.fila("Del", reporte.periodo.inicio)
    hoja.fila("Al", reporte.cierre)
    hoja.fila("Empresa", "Todas" if empresa is None else nombre_de_la_empresa(empresa))
    hoja.fila("Obra", "Todas" if obra is None else obra.nombre)
    hoja.fila("Importes", IMPORTES)
    return hoja.bytes()


def nombre_de_la_empresa(empresa) -> str:
    """El de la empresa; «Sin empresa» en los contratos que aún no la tienen."""
    return filtro.SIN_EMPRESA.nombre if empresa in (None, filtro.SIN_EMPRESA) else empresa.nombre
