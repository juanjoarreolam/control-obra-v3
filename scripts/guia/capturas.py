"""Toma las capturas de la guía visual: cada pantalla de cada flujo, en escritorio y en celular.

    uv run --with playwright python scripts/guia/capturas.py [--url http://127.0.0.1:8000]
                                                             [--solo compras,almacen]

Corre contra la base sembrada por `scripts/guia/sembrar_demo.py` (la lee para saber los pk de
cada pantalla) y la app levantada con `runserver`. Entra con cada usuario demo y guarda las
capturas en `docs/guia/capturas/<flujo>/` más `docs/guia/capturas/indice.json`, que describe
cada una (título, rol, nota) para armar la presentación. Volver a correrlo las reemplaza todas.

La primera vez: `uv run --with playwright playwright install chromium`.
"""

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
# Playwright usa un event loop: el ORM solo se lee antes de abrir el navegador, pero Django
# revisa el contexto async de todos modos.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

import django  # noqa: E402

django.setup()

from playwright.sync_api import TimeoutError as PlaywrightTimeout  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from almacen.models import Ajuste, Conteo, Salida, Traspaso  # noqa: E402
from compras import bandeja, pedidos  # noqa: E402
from compras.models import (  # noqa: E402
    Comprobante,
    Cotizacion,
    Empresa,
    Pedido,
    Proveedor,
    Recepcion,
    Requisicion,
)
from obras.models import Obra  # noqa: E402
from presupuesto import vigente  # noqa: E402
from presupuesto.models import ArchivoSubido, Insumo, Presupuesto, Renglon  # noqa: E402
from subcontratos.models import ContratoConContratista, EstimacionDeSubcontrato  # noqa: E402

CONTRASENA = "demo-obra-2026"
# Los reportes de costo, al mismo día en cada corrida: sin él, salen al día de la captura.
CORTE_DE_REPORTES = "2026-10-25"
SALIDA = RAIZ / "docs" / "guia" / "capturas"

ESCRITORIO = {"viewport": {"width": 1440, "height": 900}, "device_scale_factor": 2}
CELULAR = {
    "viewport": {"width": 390, "height": 844},
    "device_scale_factor": 3,
    "is_mobile": True,
    "has_touch": True,
    "user_agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
        "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
    ),
}


@dataclass
class Toma:
    flujo: str
    clave: str
    titulo: str
    usuario: str  # None: sin entrar
    url: str
    nota: str = ""
    dispositivos: tuple = ("escritorio", "celular")
    completa: bool = False  # en escritorio, la página entera y no solo lo que cabe
    enfocar: str = ""  # selector al que se baja antes de la captura
    # Textos en los que se hace clic, en orden, antes de la captura; con «css=», un selector.
    clics: tuple = ()
    escribir: tuple = ()  # (selector, texto) que se escriben en orden, después de los clics
    archivos: dict = field(default_factory=dict)


def tomas() -> list[Toma]:
    fresnos = Obra.objects.get(nombre="Residencial Los Fresnos")
    o = fresnos.pk
    presupuesto = Presupuesto.objects.get(obra=fresnos)
    partidas = {str(p): p for p in vigente.partidas(presupuesto)}
    lote_1 = next(lote for lote in vigente.lotes(presupuesto) if lote.nombre == "Lote 01")
    cimentacion = partidas["Cimentación · Lote 01"]
    muros = partidas["Muros · Lote 01"]
    borrador = Requisicion.objects.get(obra=fresnos, numero__isnull=True, semana__isnull=True)
    propuesta = Requisicion.objects.get(obra=fresnos, estado="propuesta")
    r2 = Requisicion.objects.get(obra=fresnos, numero=2)
    por_autorizar = Pedido.objects.get(obra=fresnos, estado="por_autorizar")
    # Por proveedor, no por folio: los cortes que siembran después (la bolsa) suman pedidos.
    emitido = Pedido.objects.get(
        obra=fresnos, estado="emitido", proveedor__nombre="Material Eléctrico del Centro"
    )
    autorizado = Pedido.objects.filter(obra=fresnos, autorizado_por__isnull=False).first()
    recepcion = Recepcion.objects.filter(pedido=emitido).first()
    pintura = Insumo.objects.get(obra=fresnos, clave="MAT-PIN")
    cotizacion = Cotizacion.objects.filter(obra=fresnos, proveedor__nombre__startswith="Pinturas")
    ajuste = Ajuste.objects.filter(estado="por_autorizar").first()
    conteo = Conteo.objects.filter(estado="por_autorizar").first()
    traspaso = Traspaso.objects.first()
    fuera = Salida.objects.filter(fuera_de_explosion=True).first()
    destajo = ContratoConContratista.objects.get(obra=fresnos, numero=1)
    subcontrato = ContratoConContratista.objects.get(obra=fresnos, numero=2)
    est_sub_3 = EstimacionDeSubcontrato.objects.get(contrato=destajo, numero=3)
    varilla = Insumo.objects.get(obra=fresnos, clave="MAT-VAR")
    cemento = Insumo.objects.get(obra=fresnos, clave="MAT-CEM")
    losa_2 = partidas["Losa de azotea · Lote 02"]
    # La partida de varios conceptos de la rama modelo (ADR 0020); en Villas del Mezquital, los
    # dos pisos de «Acabados» del Lote 01 siguen sin partida, por juntar.
    piso = partidas["Acabados › Piso cerámico · Lote 01"]
    mezquital = Presupuesto.objects.get(obra__nombre="Villas del Mezquital")
    pisos_m = list(
        Renglon.objects.filter(
            presupuesto=mezquital,
            padre__descripcion="Acabados",
            padre__padre__descripcion="Lote 01",
            opus_id__in=[1062, 1063],
        ).order_by("opus_id")
    )
    version_2 = ArchivoSubido.objects.get(obra=fresnos, nombre="los-fresnos-v2.presupuesto.json.gz")
    # Las facturas de los proveedores (`sembrar_facturas.py`), por serie y folio.
    cima = Empresa.objects.get(clave="CIMA")

    def cfdi(serie, folio):
        return Comprobante.objects.get(serie=serie, folio=folio)

    ll_21377, mec_4410, mec_4398 = cfdi("LL-", "21377"), cfdi("MEC-", "4410"), cfdi("MEC-", "4398")
    acn_8790 = cfdi("ACN-", "8790")
    con_dos_diferencias = cfdi("ACN-", "8812").pedido  # CIMA-2
    con_egreso = cfdi("LL-", "20931").pedido  # CIMA-1
    con_sustituta = cfdi("ACN-", "8851").pedido  # CIMA-5
    sin_registrar = {e.nombre: e.rfc for e in bandeja.sin_registrar()}
    cementos = Proveedor.objects.get(nombre="Aceros y Cementos del Norte")
    bandeja_de_cima = f"/compras/facturas/?empresa={cima.pk}"

    t = []

    def toma(*args, **kwargs):
        t.append(Toma(*args, **kwargs))

    # 0. Acceso
    toma(
        "acceso",
        "entrar",
        "Entrar con usuario y contraseña",
        None,
        "/entrar/",
        "Sin correo: el administrador da de alta a cada usuario y le restablece la contraseña.",
    )

    # 1. Presupuesto y partidas de control
    toma(
        "presupuesto",
        "presupuestos",
        "Presupuestos publicados desde Opus",
        "administrador",
        "/presupuestos/",
        dispositivos=("escritorio",),
    )
    toma(
        "presupuesto",
        "presupuesto",
        "El presupuesto, tal como llegó de Opus",
        "control",
        f"/presupuestos/{presupuesto.pk}/",
        dispositivos=("escritorio",),
    )
    toma(
        "presupuesto",
        "partidas",
        "Partidas de control: donde se carga todo",
        "control",
        f"/presupuestos/{presupuesto.pk}/partidas/",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "presupuesto",
        "varios-conceptos",
        "Una partida de varios conceptos, debajo de su agrupador",
        "control",
        f"/presupuestos/{presupuesto.pk}/partidas/",
        dispositivos=("escritorio",),
        clics=("3 conceptos",),
        enfocar=f"#rama-agrupador-{piso.agrupador_id}",
    )
    toma(
        "presupuesto",
        "juntar",
        "Juntar varios conceptos en una sola partida",
        "control",
        f"/presupuestos/{mezquital.pk}/partidas/",
        dispositivos=("escritorio",),
        clics=(
            "3 conceptos",
            *(f"css=input[name=renglon][value='{r.pk}']" for r in pisos_m),
            "Juntar",
        ),
        escribir=((f"#nombre-juntar-rama-agrupador-{pisos_m[0].padre_id}", "Piso cerámico"),),
    )
    toma(
        "presupuesto",
        "explosion",
        "Explosión de insumos de una partida",
        "control",
        f"/presupuestos/{presupuesto.pk}/renglon/{cimentacion.renglon_id}/explosion/",
        dispositivos=("escritorio",),
    )
    toma(
        "presupuesto",
        "lotes",
        "Lotes de la obra",
        "control",
        f"/presupuestos/obra/{o}/lotes/",
        dispositivos=("escritorio",),
    )
    toma(
        "presupuesto",
        "revisar",
        "Antes de publicar una versión: qué cambia",
        "administrador",
        f"/presupuestos/publicar/{version_2.pk}/",
        dispositivos=("escritorio",),
        completa=True,
    )

    # 2. Requisición en sitio
    toma("requisicion", "pendientes", "El residente abre la app: sus pendientes", "residente", "/")
    toma("requisicion", "obra", "La obra, desde el celular", "residente", f"/obras/{o}/")
    toma(
        "requisicion",
        "borrador",
        "Captura de una requisición contra la partida y el lote",
        "residente",
        f"/compras/requisiciones/{borrador.pk}/",
        completa=True,
    )
    toma(
        "requisicion",
        "agregar-partida",
        "Agregar por partida, paso 1: ¿para qué partida?",
        "residente",
        f"/compras/requisiciones/{borrador.pk}/",
        clics=("Agregar por partida",),
        dispositivos=("celular",),
    )
    toma(
        "requisicion",
        "agregar-lotes",
        "Paso 2: ¿para qué lotes?",
        "residente",
        f"/compras/requisiciones/{borrador.pk}/",
        clics=("Agregar por partida", "Muros"),
        dispositivos=("celular",),
    )
    toma(
        "requisicion",
        "otra-unidad",
        "Si falta la unidad: «Otra unidad…» sin salir de la requisición",
        "residente",
        f"/compras/requisiciones/{borrador.pk}/agregar/?p={losa_2.pk}&insumo={varilla.pk}",
        "Busca en el catálogo mientras escribe; la pieza de varilla ya la dio de alta otra obra.",
        clics=("Otra unidad…",),
        escribir=(("[data-ventana-nombre]", "pz"),),
    )
    toma(
        "requisicion",
        "requisiciones",
        "Sus requisiciones y en qué van",
        "residente",
        f"/compras/obra/{o}/requisiciones/",
    )
    toma(
        "requisicion",
        "enviada",
        "Una requisición enviada: rebases con motivo y rechazos",
        "residente",
        f"/compras/requisiciones/{r2.pk}/",
        completa=True,
        enfocar="text=Instalación eléctrica",
    )
    toma(
        "requisicion",
        "bolsa",
        "Bolsa de la obra: herramienta y consumibles sin ver montos",
        "residente",
        f"/compras/obra/{o}/bolsa/",
        completa=True,
        enfocar="text=Lo pedido",
    )

    # 3. Compras: cotizar, comparar y pedir
    toma(
        "compras",
        "requisiciones",
        "Compras abre una requisición: rechaza lo que no va a pedir",
        "compras",
        f"/compras/requisiciones/{r2.pk}/",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "compras",
        "cotizaciones",
        "Lo por pedir y sus cotizaciones",
        "compras",
        f"/compras/obra/{o}/cotizaciones/",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "compras",
        "comparativo",
        "Comparativo: precio contra Opus y elección de proveedor",
        "compras",
        f"/compras/insumos/{pintura.pk}/comparativo/",
        dispositivos=("escritorio",),
    )
    if cotizacion.exists():
        toma(
            "compras",
            "cotizacion",
            "Una cotización con sus condiciones",
            "compras",
            f"/compras/cotizaciones/{cotizacion.first().pk}/",
            dispositivos=("escritorio",),
        )
    toma(
        "compras",
        "pedidos",
        "Pedidos de la obra",
        "compras",
        f"/compras/obra/{o}/pedidos/",
        dispositivos=("escritorio",),
    )
    toma(
        "compras",
        "pedido",
        "Un pedido emitido, con su folio y PDF",
        "compras",
        f"/compras/pedidos/{emitido.pk}/",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "compras",
        "proveedores",
        "Catálogo de proveedores",
        "compras",
        "/compras/proveedores/",
        dispositivos=("escritorio",),
    )

    # 4. Autorizaciones de dirección
    toma(
        "direccion", "pendientes", "Dirección: todo lo que espera su visto bueno", "direccion", "/"
    )
    toma(
        "direccion",
        "pedido",
        "Pedido sobre el umbral, por autorizar",
        "direccion",
        f"/compras/pedidos/{por_autorizar.pk}/",
        completa=True,
    )
    if autorizado:
        toma(
            "direccion",
            "autorizado",
            "Pedido autorizado: queda quién y cuándo",
            "direccion",
            f"/compras/pedidos/{autorizado.pk}/",
            dispositivos=("escritorio",),
            completa=True,
        )
    toma(
        "direccion",
        "ajuste",
        "Ajuste de inventario por autorizar",
        "direccion",
        f"/almacen/obra/{o}/ajustes/" + (f"#ajuste-{ajuste.pk}" if ajuste else ""),
    )
    if conteo:
        toma(
            "direccion",
            "conteo",
            "Conteo físico con diferencias",
            "direccion",
            f"/almacen/conteos/{conteo.pk}/",
        )
    toma(
        "direccion",
        "obras",
        "Todas las obras",
        "direccion",
        "/obras/",
        dispositivos=("escritorio",),
    )

    # 5. Almacén en sitio
    toma("almacen", "pendientes", "El almacenista: lo que tiene que recibir", "almacen", "/")
    toma(
        "almacen",
        "recibir",
        "Recibir un pedido con foto de la remisión",
        "almacen",
        f"/compras/pedidos/{emitido.pk}/recibir/",
        completa=True,
    )
    if recepcion:
        toma(
            "almacen",
            "recepcion",
            "Recepción registrada con su foto",
            "almacen",
            f"/compras/recepciones/{recepcion.pk}/",
            completa=True,
        )
    toma(
        "almacen",
        "existencias",
        "Existencias en unidad de Opus y de compra",
        "almacen",
        f"/almacen/obra/{o}/existencias/",
    )
    toma(
        "almacen",
        "salida",
        "Salida de material a una partida y lote",
        "almacen",
        f"/almacen/obra/{o}/salidas/nueva/",
    )
    toma(
        "almacen",
        "salida-partida",
        "Salida, paso 2: a qué partida y lote se carga",
        "almacen",
        f"/almacen/obra/{o}/salidas/nueva/",
        clics=("Cemento gris CPC 30R",),
        dispositivos=("celular",),
    )
    toma("almacen", "salidas", "Salidas registradas", "almacen", f"/almacen/obra/{o}/salidas/")
    if fuera:
        toma(
            "almacen",
            "fuera-de-explosion",
            "Una salida que rebasa la explosión",
            "almacen",
            f"/almacen/salidas/{fuera.pk}/",
        )
    if traspaso:
        toma(
            "almacen",
            "traspaso",
            "Traspaso a otra obra, en tránsito",
            "almacen",
            f"/almacen/traspasos/{traspaso.pk}/",
        )
    toma(
        "almacen",
        "recepciones",
        "Recepciones de la obra",
        "almacen",
        f"/compras/obra/{o}/recepciones/",
        dispositivos=("escritorio",),
    )

    # 6. Pagos
    toma(
        "pagos",
        "pagos",
        "Contabilidad: saldo por pagar de cada pedido",
        "contabilidad",
        f"/compras/obra/{o}/pagos/",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "pagos",
        "pagos-del-pedido",
        "Pagos de un pedido, con referencia y factura",
        "contabilidad",
        f"/compras/pedidos/{autorizado.pk}/pagos/",
        dispositivos=("escritorio",),
        completa=True,
    )

    # 7. Avance
    toma("avance", "obra", "Avance de la obra", "residente", f"/avance/obra/{o}/")
    toma(
        "avance",
        "hoja",
        "Lotes del presupuesto con su avance",
        "control",
        f"/avance/presupuesto/{presupuesto.pk}/",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "avance",
        "lote",
        "Un lote: el paso de cada partida",
        "residente",
        f"/avance/presupuesto/{presupuesto.pk}/lote/{lote_1.pk}/",
        completa=True,
    )
    toma(
        "avance",
        "partida",
        "Captura de avance con foto e historial",
        "residente",
        f"/avance/partida/{muros.pk}/",
        completa=True,
    )
    toma(
        "avance",
        "historial",
        "Historial de la partida con sus fotos",
        "residente",
        f"/avance/partida/{muros.pk}/",
        enfocar="text=Historial",
        dispositivos=("celular",),
    )

    # 8. Avisos y administración
    toma(
        "admin",
        "avisos",
        "Avisos dentro de la app (sustituyen al correo)",
        "compras",
        "/obras/avisos/",
    )
    toma(
        "admin", "usuarios", "Usuarios", "administrador", "/usuarios/", dispositivos=("escritorio",)
    )
    toma(
        "admin",
        "roles",
        "Roles y lo que permite cada uno",
        "administrador",
        "/roles/",
        dispositivos=("escritorio",),
    )
    toma(
        "admin",
        "asignaciones",
        "Roles por usuario",
        "administrador",
        "/obras/roles/",
        dispositivos=("escritorio",),
    )
    toma(
        "admin",
        "historial",
        "Historial de cambios y autorizaciones",
        "administrador",
        "/historial/",
        dispositivos=("escritorio",),
    )

    # 9. Programa semanal
    toma(
        "programa",
        "obra",
        "El programa de la obra: presupuestos y semanas que faltan",
        "residente",
        f"/programa/obra/{o}/",
    )
    toma(
        "programa",
        "lotes",
        "Lotes del programa, con sus actividades y filtros",
        "residente",
        f"/programa/presupuesto/{presupuesto.pk}/",
    )
    toma(
        "programa",
        "hoja",
        "Hoja del lote: cinco semanas por partida",
        "residente",
        f"/programa/presupuesto/{presupuesto.pk}/lote/{lote_1.pk}/",
        completa=True,
    )
    toma(
        "programa",
        "en-masa",
        "Captura en masa: una partida en varios lotes a la vez",
        "control",
        f"/programa/presupuesto/{presupuesto.pk}/en-masa/"
        f"?posicion={vigente.clave_de_posicion(muros)}",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "programa",
        "cumplimiento",
        "Cumplimiento semanal de la obra",
        "direccion",
        f"/programa/obra/{o}/cumplimiento/?semana=2026-10-12",
    )
    toma(
        "programa",
        "cumplimiento-lote",
        "Cumplimiento de un lote: lo esperado y lo alcanzado",
        "residente",
        f"/programa/presupuesto/{presupuesto.pk}/lote/{lote_1.pk}/cumplimiento/?semana=2026-10-12",
    )
    toma(
        "programa",
        "suministros",
        "Suministros de la semana: lo que pide el programa",
        "residente",
        f"/programa/obra/{o}/suministros/?semana=2026-11-02",
        completa=True,
    )
    toma(
        "programa",
        "propuesta",
        "La requisición propuesta por el programa",
        "residente",
        f"/compras/requisiciones/{propuesta.pk}/",
        completa=True,
    )

    # 10. Contratos con contratistas
    toma(
        "contratistas",
        "contratos",
        "Contratos con contratistas de la obra",
        "residente",
        f"/subcontratos/obra/{o}/",
    )
    toma(
        "contratistas",
        "contrato",
        "Un destajo: alcance, anticipos, saldos y cambios",
        "control",
        f"/subcontratos/{destajo.pk}/",
        dispositivos=("escritorio",),
        completa=True,
        clics=("6 lotes",),
    )
    toma(
        "contratistas",
        "alcance",
        "El alcance: posiciones y lotes con su precio",
        "control",
        f"/subcontratos/{destajo.pk}/alcance/",
        dispositivos=("escritorio",),
    )
    toma(
        "contratistas",
        "por-autorizar",
        "Dirección autoriza un contrato y sus cambios",
        "direccion",
        f"/subcontratos/{subcontrato.pk}/",
        completa=True,
    )
    toma(
        "contratistas",
        "cambio",
        "Un cambio al contrato por autorizar",
        "direccion",
        f"/subcontratos/{destajo.pk}/",
        enfocar="text=Cambios",
        dispositivos=("escritorio",),
    )
    toma(
        "contratistas",
        "estimaciones",
        "Estimaciones del contrato",
        "residente",
        f"/subcontratos/{destajo.pk}/estimaciones/",
        dispositivos=("escritorio",),
    )
    toma(
        "contratistas",
        "estimacion",
        "Una estimación del destajo: avance capturado, amortización y retención",
        "direccion",
        f"/subcontratos/estimacion/{est_sub_3.pk}/",
        completa=True,
    )
    toma(
        "contratistas",
        "pagos",
        "Pagos del contrato: anticipo y estimaciones",
        "contabilidad",
        f"/subcontratos/{destajo.pk}/pagos/",
        dispositivos=("escritorio",),
    )

    # 11. Mano de obra propia
    toma(
        "nomina",
        "maistros",
        "Maistros mayores de la mano de obra propia",
        "recursoshumanos",
        "/nomina/maistros/",
        dispositivos=("escritorio",),
    )
    toma(
        "nomina",
        "semanal",
        "Nómina semanal: un monto por maistro",
        "recursoshumanos",
        f"/nomina/obra/{o}/semanal/?semana=2026-10-12",
    )
    toma(
        "nomina",
        "previa",
        "Nómina previa: lo pagado antes de la app",
        "recursoshumanos",
        f"/nomina/obra/{o}/previa/",
        dispositivos=("escritorio",),
    )
    toma(
        "nomina",
        "comparacion",
        "Lo pagado contra el valor ganado de mano de obra",
        "direccion",
        f"/nomina/obra/{o}/comparacion/",
        completa=True,
    )

    # 13. Ficha de la obra y catálogo de contratistas
    toma(
        "admin",
        "ficha",
        "Ficha de la obra: domicilio y semana de trabajo",
        "control",
        f"/obras/{o}/ficha/",
        dispositivos=("escritorio",),
    )
    toma(
        "admin",
        "contratistas",
        "Catálogo de contratistas: sin usuario en la app",
        "administrador",
        "/contratistas/",
        dispositivos=("escritorio",),
    )

    # 15b. Unidades de compra compartidas por clave (ADR 0019)
    toma(
        "compras",
        "unidades",
        "Las unidades de compra de una clave: las comparten todas las obras",
        "compras",
        f"/compras/insumos/{varilla.pk}/unidades/",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "admin",
        "pendientes-de-unidades",
        "El administrador: unidades y nombres nuevos, y correcciones de factor",
        "administrador",
        "/",
        dispositivos=("escritorio",),
    )
    toma(
        "admin",
        "correccion-de-factor",
        "Una corrección de factor por autorizar",
        "administrador",
        f"/compras/insumos/{cemento.pk}/unidades/",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "admin",
        "catalogo-de-unidades",
        "Catálogo de unidades: un solo nombre para todas las obras",
        "administrador",
        "/almacen/catalogo-de-unidades/",
        dispositivos=("escritorio",),
        completa=True,
    )

    # 14. Reportes de costo
    toma(
        "reportes",
        "obra",
        "Costo de la obra: por tipo de insumo, almacén, contratistas y nómina",
        "direccion",
        f"/reportes/obra/{o}/costo/?al={CORTE_DE_REPORTES}",
        completa=True,
    )
    toma(
        "reportes",
        "partidas",
        "Costo por partida de control contra lo ganado",
        "direccion",
        f"/reportes/obra/{o}/costo/partidas/?al={CORTE_DE_REPORTES}",
        dispositivos=("escritorio",),
    )
    toma(
        "reportes",
        "lote",
        "Costo de un lote",
        "direccion",
        f"/reportes/obra/{o}/costo/partidas/?lote={lote_1.pk}&al={CORTE_DE_REPORTES}",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "reportes",
        "semanas",
        "Costo por semana de la obra, con lo de antes de la app",
        "direccion",
        f"/reportes/obra/{o}/costo/semanas/?al={CORTE_DE_REPORTES}",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "reportes",
        "bolsa",
        "Reporte de la bolsa: su total, lo recibido por semana y cada artículo",
        "direccion",
        f"/reportes/obra/{o}/bolsa/?al={CORTE_DE_REPORTES}",
        completa=True,
    )
    toma(
        "reportes",
        "bolsa-a-otra-fecha",
        "La bolsa al 18/10: lo recibido es de esa fecha; lo comprometido, de hoy",
        "direccion",
        f"/reportes/obra/{o}/bolsa/?al=2026-10-18",
        dispositivos=("escritorio",),
        enfocar="#por-articulo",
    )

    # 15. Facturas de proveedores (spec #446, ADR 0025) y el RFC (#447). Ninguna toma pulsa
    # «Revisar estatus», «Subir» ni el token: el runserver consultaría al SAT de verdad o
    # cambiaría la base.
    toma(
        "facturas",
        "bandeja",
        "Bandeja de facturas: una por ligar y los pedidos a los que se liga",
        "compras",
        f"{bandeja_de_cima}&factura={ll_21377.pk}",
        "El proveedor se reconoce por el RFC del emisor. CIMA-4 queda igual a lo que le falta "
        "facturar; a CIMA-1 se le rebasaría.",
        completa=True,
        enfocar="#detalle",
    )
    toma(
        "facturas",
        "parcial",
        "Una factura parcial",
        "compras",
        f"{bandeja_de_cima}&factura={mec_4410.pk}",
        "Llegaron 6 de los 10 rollos: la factura cubre lo recibido y al pedido le faltarían "
        "$4,477.60 por facturar.",
        dispositivos=("escritorio",),
        enfocar="#detalle",
    )
    toma(
        "facturas",
        "cancelada",
        "Cancelada en el SAT y sustituida: ya no se liga",
        "compras",
        f"{bandeja_de_cima}&factura={mec_4398.pk}",
        dispositivos=("escritorio",),
        enfocar="#detalle",
    )
    toma(
        "facturas",
        "ligadas",
        "Ligadas: una sustituida, y su sustituta ligada sola",
        "compras",
        f"{bandeja_de_cima}&pestana=ligadas&factura={acn_8790.pk}",
        "La ACN-8851 sustituye a la ACN-8790 y se ligó sola al mismo pedido al subirla; la "
        "sustituida sigue a la vista, pero ya no cuenta.",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "facturas",
        "no-son-de-pedido",
        "«No es de pedido»: una compra de mostrador",
        "compras",
        f"{bandeja_de_cima}&pestana=no_son_de_pedido",
        dispositivos=("escritorio",),
    )
    toma(
        "facturas",
        "egresos-y-pagos",
        "Egresos y complementos de pago",
        "compras",
        f"{bandeja_de_cima}&pestana=egresos_y_pagos",
        "La nota de crédito resta del pedido CIMA-1; el complemento de pago no entra al cuadre.",
        dispositivos=("escritorio",),
    )
    toma(
        "facturas",
        "administrador",
        "El administrador sube y registra emisores; compras liga",
        "administrador",
        f"{bandeja_de_cima}&factura={ll_21377.pk}",
        "Sus facturas se guardan aunque el emisor no sea proveedor: aparecen al registrarlo.",
        completa=True,
        enfocar="[data-sin-registrar]",
    )
    toma(
        "facturas",
        "subir",
        "Subir facturas y el token del script de descarga",
        "administrador",
        "/compras/facturas/subir/",
        "El script baja las facturas del SAT y las sube solo cada noche; la subida a mano queda "
        "para lo que no llegue.",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "facturas",
        "registrar-emisor",
        "Registrar un emisor como proveedor",
        "administrador",
        f"/compras/facturas/emisores/{sin_registrar['ROBERTO CARLOS IBARRA NEVAREZ']}/registrar/",
        dispositivos=("escritorio",),
    )
    toma(
        "facturas",
        "ponerle-el-rfc",
        "Si ya es proveedor sin RFC, se le pone el del emisor",
        "administrador",
        f"/compras/facturas/emisores/{sin_registrar['BLOCKERA DEL VALLE DEL ARBOLEDA']}/registrar/",
        "No da de alta otro proveedor: ofrece ponerle el RFC al que ya existe con ese nombre.",
        dispositivos=("escritorio",),
        # «Dar de alta» con el nombre de un proveedor sin RFC no guarda nada: solo ofrece.
        clics=("css=[data-alta] button[type=submit]",),
    )
    toma(
        "facturas",
        "cuadre",
        "El cuadre del pedido: facturado de más",
        "compras",
        f"/compras/pedidos/{con_dos_diferencias.pk}/",
        "La varilla se facturó a $24,100 la tonelada y no a $23,900: $510.40 sobre el pedido y "
        "sobre lo recibido.",
        enfocar="[data-cuadre]",
    )
    toma(
        "facturas",
        "cuadre-sustituida",
        "Una factura sustituida, con su cancelación en proceso",
        "compras",
        f"/compras/pedidos/{con_sustituta.pk}/",
        dispositivos=("escritorio",),
        enfocar="[data-cuadre]",
    )
    toma(
        "facturas",
        "cuadre-en-pagos",
        "Contabilidad: pagado de más contra lo facturado",
        "contabilidad",
        f"/compras/pedidos/{con_egreso.pk}/pagos/",
        "Se pagó el importe con IVA sin descontar la retención de ISR ni la nota de crédito: "
        "$441.07 de más.",
        dispositivos=("escritorio",),
        completa=True,
    )
    toma(
        "facturas",
        "pagos-con-diferencia",
        "La cuenta de la obra filtrada por el cuadre",
        "contabilidad",
        f"/compras/obra/{o}/pagos/?cuadre=con_diferencia",
        dispositivos=("escritorio",),
    )
    toma(
        "facturas",
        "sin-importes",
        "Quien no ve costos: las facturas del pedido, sin importes",
        "almacen",
        f"/compras/pedidos/{con_sustituta.pk}/",
        dispositivos=("celular",),
        enfocar="[data-facturas-del-pedido]",
    )
    toma(
        "facturas",
        "rfc-del-proveedor",
        "El RFC del proveedor: con él, sus facturas llegan a la bandeja",
        "compras",
        f"/compras/proveedores/{cementos.pk}/",
        dispositivos=("escritorio",),
    )
    return t


def _pdf_a_png(pdf: Path, destino: Path, resolucion: int = 110) -> None:
    """La primera hoja del PDF como imagen: con PyMuPDF si está, y si no con `pdftoppm`."""
    try:
        import fitz
    except ImportError:
        subprocess.run(
            ["pdftoppm", "-png", "-r", str(resolucion), "-singlefile", str(pdf), str(destino)],
            check=True,
        )
        return
    with fitz.open(pdf) as documento:
        documento[0].get_pixmap(dpi=resolucion).save(destino.with_suffix(".png"))


def _pdf_del_pedido(orden: int) -> dict:
    """La primera hoja del PDF de un pedido emitido, como imagen (necesita `pdftoppm`)."""
    pedido = (
        Pedido.objects.filter(proveedor__nombre="Aceros y Cementos del Norte", numero__isnull=False)
        .order_by("numero")
        .last()
    )
    carpeta = SALIDA / "compras"
    carpeta.mkdir(parents=True, exist_ok=True)
    pdf = carpeta / "pedido.pdf"
    pdf.write_bytes(pedidos.pdf(pedido))
    _pdf_a_png(pdf, carpeta / "pedido-pdf-documento")
    return {
        **asdict(
            Toma(
                "compras",
                "pedido-pdf",
                "El PDF del pedido que se manda al proveedor",
                "compras",
                f"/compras/pedidos/{pedido.pk}/pdf/",
                dispositivos=("documento",),
            )
        ),
        "archivos": {"documento": "compras/pedido-pdf-documento.png"},
        "orden": orden,
    }


def entrar(contexto, base, usuario):
    pagina = contexto.new_page()
    pagina.goto(f"{base}/entrar/")
    pagina.fill("#id_username", usuario)
    pagina.fill("#id_password", CONTRASENA)
    pagina.click("button[type=submit]")
    pagina.wait_for_load_state("networkidle")
    if "/entrar/" in pagina.url:
        raise SystemExit(f"No pude entrar como {usuario}: ¿sembraste la demo?")
    pagina.close()


def capturar(base: str, solo: set[str], parcial: str = ""):
    """Con `parcial`, el índice va a `indice-<parcial>.json` y no toca el general: así varios
    procesos toman flujos distintos a la vez y `regenerar.py` junta los índices al final."""
    lista = [t for t in tomas() if not solo or t.flujo in solo]
    indice_path = SALIDA / (f"indice-{parcial}.json" if parcial else "indice.json")
    indice = (
        json.loads(indice_path.read_text(encoding="utf-8"))
        if solo and not parcial and indice_path.exists()
        else []
    )
    indice = [i for i in indice if i["flujo"] not in solo]
    with sync_playwright() as p:
        # El Chromium completo (no el «headless shell») respeta el idioma: así los controles
        # nativos, como el de elegir la foto, salen en español como en un teléfono real.
        navegador = p.chromium.launch(
            channel="chromium", args=["--lang=es-MX"], env={**os.environ, "LANGUAGE": "es"}
        )
        contextos = {}

        def contexto(usuario, dispositivo):
            llave = (usuario, dispositivo)
            if llave not in contextos:
                opciones = ESCRITORIO if dispositivo == "escritorio" else CELULAR
                ctx = navegador.new_context(
                    locale="es-MX", timezone_id="America/Mexico_City", **opciones
                )
                if usuario:
                    entrar(ctx, base, usuario)
                contextos[llave] = ctx
            return contextos[llave]

        for n, toma in enumerate(lista):
            carpeta = SALIDA / toma.flujo
            carpeta.mkdir(parents=True, exist_ok=True)
            for dispositivo in toma.dispositivos:
                pagina = contexto(toma.usuario, dispositivo).new_page()
                respuesta = pagina.goto(f"{base}{toma.url}")
                pagina.wait_for_load_state("networkidle")
                estado = respuesta.status if respuesta else 0
                if estado >= 400:
                    print(f"  ! {toma.flujo}/{toma.clave} ({dispositivo}): HTTP {estado}")
                for texto in toma.clics:
                    objetivo = (
                        pagina.locator(texto[4:])
                        if texto.startswith("css=")
                        else pagina.get_by_text(texto)
                    )
                    objetivo.first.click()
                    pagina.wait_for_load_state("networkidle")
                    pagina.wait_for_timeout(300)
                for selector, texto in toma.escribir:
                    # Las búsquedas al escribir (el catálogo de unidades) esperan 200 ms.
                    pagina.locator(selector).first.fill(texto)
                    pagina.wait_for_load_state("networkidle")
                    pagina.wait_for_timeout(800)
                # En la página entera de escritorio no se baja: la captura saldría ya desplazada.
                if toma.enfocar and not (toma.completa and dispositivo == "escritorio"):
                    destino = pagina.locator(toma.enfocar).first
                    # scrollIntoView baja también las tablas que se desplazan por dentro; luego se
                    # deja aire para el encabezado pegado arriba.
                    destino.evaluate(
                        "e => { e.scrollIntoView({block: 'start'}); window.scrollBy(0, -140); }"
                    )
                    pagina.wait_for_timeout(200)
                if toma.completa and dispositivo == "escritorio":
                    # Las barras pegadas al borde de abajo taparían la página entera.
                    pagina.evaluate(
                        "() => document.querySelectorAll('*').forEach(e => {"
                        " const c = getComputedStyle(e);"
                        " if (c.position === 'sticky' && c.bottom !== 'auto')"
                        " e.style.position = 'static'; })"
                    )
                    # Una tabla larga se desplaza dentro de su caja (80 % de la ventana): en la
                    # página entera se extiende, como al imprimir.
                    pagina.evaluate(
                        "() => document.querySelectorAll('.tabla')"
                        ".forEach(e => { e.style.maxHeight = 'none'; })"
                    )
                    # Las imágenes diferidas (croquis, fotos) no cargan si nadie baja a
                    # ellas: se piden ya y se espera a que lleguen. `complete` sola no basta: vale
                    # true antes de que arranque la carga.
                    pagina.evaluate(
                        "() => document.querySelectorAll('img[loading=lazy]')"
                        ".forEach(i => { i.loading = 'eager'; })"
                    )
                    try:
                        pagina.wait_for_function(
                            "() => [...document.images]"
                            ".every(i => !i.currentSrc || (i.complete && i.naturalWidth))",
                            timeout=15_000,
                        )
                    except PlaywrightTimeout:
                        print(f"  ! {toma.flujo}/{toma.clave}: una imagen no cargó")
                    # Fuera de la ventana, Chromium no pinta lo que no ha decodificado.
                    pagina.evaluate(
                        "() => Promise.all([...document.images]"
                        ".map(i => i.decode().catch(() => 0)))"
                    )
                pagina.mouse.move(0, 0)  # que el puntero no deje nada resaltado
                pagina.wait_for_timeout(150)
                archivo = carpeta / f"{toma.clave}-{dispositivo}.png"
                pagina.screenshot(
                    path=archivo,
                    full_page=toma.completa and dispositivo == "escritorio",
                )
                toma.archivos[dispositivo] = str(archivo.relative_to(SALIDA))
                pagina.close()
            indice.append({**asdict(toma), "orden": n})
            print(f"{toma.flujo}/{toma.clave}: {', '.join(toma.dispositivos)}")
        navegador.close()
    if not solo or "compras" in solo:
        indice.append(_pdf_del_pedido(len(lista)))
    indice_path.write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{sum(len(i['archivos']) for i in indice)} capturas en {SALIDA}")


if __name__ == "__main__":
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("--url", default="http://127.0.0.1:8000")
    argumentos.add_argument("--solo", default="", help="flujos separados por coma")
    argumentos.add_argument(
        "--parcial", default="", help="nombre del índice parcial, para tomar flujos en paralelo"
    )
    argumentos.add_argument(
        "--listar", action="store_true", help="imprime «flujo n_tomas» y no toma nada"
    )
    a = argumentos.parse_args()
    if a.listar:
        cuenta: dict[str, int] = {}
        for toma in tomas():
            cuenta[toma.flujo] = cuenta.get(toma.flujo, 0) + len(toma.dispositivos)
        print(json.dumps(cuenta))
    else:
        capturar(a.url.rstrip("/"), {f for f in a.solo.split(",") if f}, a.parcial)
