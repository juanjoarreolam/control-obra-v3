"""Lo que comparten las pruebas de «Por pagar a contratistas» (spec #909); los fixtures (el reloj,
el administrador, las obras, el director y lo de la semana) van en `conftest.py`.

- Los datos, hechos directo en la base, con sus montos congelados tal cual, sin pasar por el
  alcance ni el avance (nunca datos reales): `contrato`, una estimación `autorizada`,
  `por_autorizar` o en `borrador`, `pagar` y `deducir`. Hoy, en estas pruebas, es el jueves 3 de
  diciembre de 2026 (`HOY`): la semana en curso va del lunes 30 de noviembre al domingo 6 de
  diciembre; `momento` es un momento de 2026 en la hora de Ciudad de México.
- Lo que se lee: el texto del PDF renglón por renglón (`lineas_del_pdf`, `renglon`) y el menú de
  la casa de una obra (`menu`).
"""

import datetime
import io
from decimal import Decimal as D

import pypdf
from django.urls import reverse
from django.utils import timezone

from cuentas.models import Contratista
from subcontratos.contratos import RETENCION
from subcontratos.models import (
    ContratoConContratista,
    DeduccionDeLaEstimacion,
    EstadoDeContrato,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    PagoDelContrato,
    RetencionDeLaEstimacion,
    RetencionDelContrato,
)
from tests.elementos import elemento

# El jueves 3 de diciembre de 2026 a las 10:15 en Ciudad de México.
HOY = datetime.datetime(2026, 12, 3, 16, 15, tzinfo=datetime.UTC)


def momento(dia: int, mes: int, hora: int = 0, minuto: int = 0) -> datetime.datetime:
    """Un momento de 2026 en la hora de Ciudad de México."""
    return timezone.make_aware(datetime.datetime(2026, mes, dia, hora, minuto))


def contrato(obra, de: str, quien, *, tipo: str = "destajo") -> ContratoConContratista:
    """Un contrato autorizado del contratista `de` (se crea si no existe) en la obra, con el
    siguiente número de la obra y su «Retención» de 5 %."""
    numero = ContratoConContratista.objects.filter(obra=obra).count() + 1
    elegido = ContratoConContratista.objects.create(
        obra=obra,
        numero=numero,
        tipo=tipo,
        contratista=Contratista.objects.get_or_create(nombre=de)[0],
        estado=EstadoDeContrato.AUTORIZADO,
        iva=D("16"),
        creado_por=quien,
        autorizado_por=quien,
        autorizado_en=momento(1, 11),
    )
    RetencionDelContrato.objects.create(contrato=elegido, nombre=RETENCION, porcentaje=D("5"))
    return elegido


def autorizada(
    elegido,
    quien,
    numero: int,
    *,
    liquido,
    autorizada_en: datetime.datetime | None = None,
    importe=None,
    amortizacion="0",
    retencion="100",
    iva="200",
    inicio=datetime.date(2026, 11, 23),
    fin=datetime.date(2026, 11, 29),
) -> EstimacionDeSubcontrato:
    """La estimación `numero` del contrato, autorizada (por omisión el lunes 30 de noviembre a
    las 9:00) con sus montos congelados: sin `importe`, el que da el `liquido` con esa
    amortización, retención e IVA."""
    if autorizada_en is None:
        autorizada_en = momento(30, 11, 9)
    return _enviada(
        elegido,
        quien,
        numero,
        liquido=liquido,
        importe=importe,
        amortizacion=amortizacion,
        retencion=retencion,
        iva=iva,
        inicio=inicio,
        fin=fin,
        enviada_en=autorizada_en - datetime.timedelta(hours=1),
        estado=EstadoDeEstimacion.AUTORIZADA,
        autorizada_por=quien,
        autorizada_en=autorizada_en,
    )


def por_autorizar(elegido, quien, numero: int, *, liquido) -> EstimacionDeSubcontrato:
    """La estimación `numero` del contrato con sus montos congelados, enviada el lunes 30 de
    noviembre a las 8:00 y sin autorizar."""
    return _enviada(
        elegido,
        quien,
        numero,
        liquido=liquido,
        importe=None,
        amortizacion="0",
        retencion="100",
        iva="200",
        inicio=datetime.date(2026, 11, 23),
        fin=datetime.date(2026, 11, 29),
        enviada_en=momento(30, 11, 8),
        estado=EstadoDeEstimacion.POR_AUTORIZAR,
    )


def borrador(elegido, numero: int) -> EstimacionDeSubcontrato:
    """La estimación `numero` del contrato en borrador: sin nada congelado."""
    return EstimacionDeSubcontrato.objects.create(contrato=elegido, numero=numero)


def _enviada(
    elegido,
    quien,
    numero,
    *,
    liquido,
    importe,
    amortizacion,
    retencion,
    iva,
    inicio,
    fin,
    enviada_en,
    estado,
    **autorizacion,
) -> EstimacionDeSubcontrato:
    liquido, amortizacion, retencion, iva = D(liquido), D(amortizacion), D(retencion), D(iva)
    if importe is None:
        importe = liquido + amortizacion + retencion - iva
    enviada = EstimacionDeSubcontrato.objects.create(
        contrato=elegido,
        numero=numero,
        estado=estado,
        inicio=inicio,
        fin=fin,
        importe=D(importe),
        por_descontar=D("0"),
        amortizacion_calculada=amortizacion,
        tasa_de_iva=D("16"),
        iva=iva,
        liquido=liquido,
        monto_del_contrato=D("500000"),
        por_amortizar_inicial=D("0"),
        enviada_por=quien,
        enviada_en=enviada_en,
        **autorizacion,
    )
    RetencionDeLaEstimacion.objects.create(
        estimacion=enviada, retencion=elegido.retenciones.get(nombre=RETENCION), calculada=retencion
    )
    return enviada


def pagar(elegida: EstimacionDeSubcontrato, quien, *montos: str) -> None:
    """Un pago de la estimación por cada monto, con fecha del 1 de diciembre."""
    for i, monto in enumerate(montos, start=1):
        PagoDelContrato.objects.create(
            contrato=elegida.contrato,
            estimacion=elegida,
            fecha=datetime.date(2026, 12, 1),
            monto=D(monto),
            referencia=f"SPEI {i}",
            registrado_por=quien,
        )


def deducir(elegida: EstimacionDeSubcontrato, *montos: str) -> None:
    """Una deducción de la estimación por cada monto; su líquido congelado no cambia."""
    for i, monto in enumerate(montos, start=1):
        DeduccionDeLaEstimacion.objects.create(
            estimacion=elegida, texto=f"Material surtido {i}", monto=D(monto)
        )


def lineas_del_pdf(pdf: bytes) -> list[str]:
    """El texto del PDF, renglón por renglón como se ve (las celdas de un renglón de tabla quedan
    en una línea, separadas por un espacio)."""
    return [
        " ".join(linea.split())
        for pagina in pypdf.PdfReader(io.BytesIO(pdf)).pages
        for linea in pagina.extract_text(extraction_mode="layout").splitlines()
        if linea.strip()
    ]


def renglon(lineas: list[str], empieza: str) -> int:
    """El índice del único renglón que empieza con `empieza`."""
    [indice] = [i for i, linea in enumerate(lineas) if linea.startswith(empieza)]
    return indice


def menu(client, usuario, obra) -> str:
    """El menú (`#menu`) de la casa de la obra, como lo ve `usuario`, que deja con la sesión
    abierta."""
    client.force_login(usuario)
    return elemento(client.get(reverse("obras:obra", args=[obra.pk])).text, "#menu")
