"""La purga al desplegar el ADR 0033 (spec #110, ticket #120): la migración de datos
`compras.0038_purga_de_lo_que_no_cumple_la_regla` valida a los proveedores con facturas ligadas y
borra de la base y del bucket todo comprobante que no cumple la regla de `compras.proveedores`.

Se carga la función de la migración y se corre con sus modelos, no con los de hoy, sobre «la noche
del despliegue». Las empresas, la obra, los proveedores, los pedidos y las ligas se arman con los
servicios; los comprobantes, directo en la base, como los dejó la app de antes (la subida de hoy ya
no deja entrar los de un par no permitido), cada uno con 2 conceptos, un traslado en cada concepto
y su XML en el bucket en memoria.

- Empresas: Constructora Alfa (CAL100101AB1) e Inmobiliaria Beta (IBE100202CD2). Obra: Torre
  Norte. Nadie está validado al empezar.
- Cementos del Valle (CVA010101AB1), con un pedido emitido de Alfa: c1 y c1b, facturas a Alfa
  ligadas a ese pedido; c2, factura a Alfa por ligar; c3, factura a Alfa «no es de pedido»; c4,
  egreso a Alfa que relaciona a c1; c5, factura a Beta por ligar (Beta nunca le emitió pedido);
  c13, egreso a Beta que relaciona a c1.
- Aceros del Norte (ANO020202CD2), con un pedido emitido de Alfa ya cerrado y uno de Beta
  cancelado después de emitirse, sin ligadas: c6, factura a Alfa por ligar; c7, complemento de pago
  a Beta con un documento pagado que apunta a c1; c12, egreso a Alfa que relaciona a c2.
- Papelería Centro (PCE030303EF3), con solo un pedido por autorizar de Alfa: c8, factura a Alfa.
- Ladrillera del Sur (LSU040404GH4), con un pedido emitido de Beta: c15, factura a Beta ligada a
  él; c16, factura a Alfa por ligar (Alfa nunca le emitió pedido).
- Una gasolinera que no es proveedor (GAS850101AB3), a Alfa: c9, factura por ligar; c10, egreso que
  relaciona a c1; c11, factura que sustituye a c1 (relación 04); c14, egreso que relaciona a c1 y a
  c1b.
- Usuarios, por número: compras (no es administrador), Beto (administrador inactivo), Ana y Carlos
  (administradores activos).

Los egresos relacionan con la relación 01. Son 17 comprobantes, 34 conceptos, 7 relacionados y 1
documento pagado.
"""

import datetime
import functools
import importlib
import logging
from dataclasses import dataclass
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.core.management.base import CommandError
from django.db import transaction
from django.db.migrations.loader import MigrationLoader

import archivos
from compras import bolsa, cotizaciones, empresas, facturas, pedidos, proveedores
from compras.cotizaciones import Precio
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    ConceptoDelComprobante,
    DocumentoPagado,
    EstadoDePedido,
    ImpuestoDelConcepto,
    Pedido,
    Proveedor,
    SituacionDeLaFactura,
    TipoDeComprobante,
)
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, recibido_entero
from cuentas.models import Cambio, Usuario
from obras.models import Obra
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from tests.a_la_hora import a_las
from tests.migraciones import como_antes

pytestmark = pytest.mark.django_db

MIGRACION = "0038_purga_de_lo_que_no_cumple_la_regla"
migracion = importlib.import_module(f"compras.migrations.{MIGRACION}")

ALFA, BETA = "CAL100101AB1", "IBE100202CD2"
CEMENTOS, ACEROS = "CVA010101AB1", "ANO020202CD2"
PAPELERIA, LADRILLERA = "PCE030303EF3", "LSU040404GH4"
GASOLINERA = "GAS850101AB3"
EMISORES = {
    CEMENTOS: "Cementos del Valle",
    ACEROS: "Aceros del Norte",
    PAPELERIA: "Papelería Centro",
    LADRILLERA: "Ladrillera del Sur",
    GASOLINERA: "Gasolinera Centro",
}

FACTURA, EGRESO = TipoDeComprobante.FACTURA, TipoDeComprobante.EGRESO
PAGO = TipoDeComprobante.COMPLEMENTO_DE_PAGO
POR_LIGAR, LIGADA = SituacionDeLaFactura.POR_LIGAR, SituacionDeLaFactura.LIGADA
NO_ES_DE_PEDIDO = SituacionDeLaFactura.NO_ES_DE_PEDIDO
EMITIDO, CERRADO, CANCELADO = (
    EstadoDePedido.EMITIDO,
    EstadoDePedido.CERRADO,
    EstadoDePedido.CANCELADO,
)
POR_AUTORIZAR = EstadoDePedido.POR_AUTORIZAR

FOTO = b"\xff\xd8\xff remision de Aceros del Norte"


def _en_la_app(dia: datetime.date, hora: int, minuto: int = 0) -> datetime.datetime:
    return datetime.datetime.combine(
        dia, datetime.time(hora, minuto), tzinfo=ZoneInfo(settings.TIME_ZONE)
    )


EL_DESPLIEGUE = datetime.date(2026, 12, 20)
AL_DESPLEGAR = _en_la_app(EL_DESPLIEGUE, 3)


@dataclass(frozen=True)
class Cfdi:
    """Un comprobante de la noche: su tipo, el RFC de su empresa y el de su emisor, lo que
    relaciona (tipo de relación y comprobante) y, si es complemento de pago, la factura que paga."""

    tipo: str
    empresa: str
    emisor: str
    relaciona: tuple[tuple[str, str], ...] = ()
    paga: str = ""


def _egreso(empresa: str, emisor: str, *relacionados: str) -> Cfdi:
    return Cfdi(EGRESO, empresa, emisor, tuple(("01", r) for r in relacionados))


# En el orden en que se arman, y cada ligada se liga al armarse: antes de la sustituta de c1 (c11),
# que ya no la dejaría ligarse.
LA_NOCHE = {
    "c1": Cfdi(FACTURA, ALFA, CEMENTOS),
    "c1b": Cfdi(FACTURA, ALFA, CEMENTOS),
    "c15": Cfdi(FACTURA, BETA, LADRILLERA),
    "c2": Cfdi(FACTURA, ALFA, CEMENTOS),
    "c3": Cfdi(FACTURA, ALFA, CEMENTOS),
    "c4": _egreso(ALFA, CEMENTOS, "c1"),
    "c5": Cfdi(FACTURA, BETA, CEMENTOS),
    "c6": Cfdi(FACTURA, ALFA, ACEROS),
    "c7": Cfdi(PAGO, BETA, ACEROS, paga="c1"),
    "c8": Cfdi(FACTURA, ALFA, PAPELERIA),
    "c9": Cfdi(FACTURA, ALFA, GASOLINERA),
    "c10": _egreso(ALFA, GASOLINERA, "c1"),
    "c11": Cfdi(FACTURA, ALFA, GASOLINERA, (("04", "c1"),)),
    "c12": _egreso(ALFA, ACEROS, "c2"),
    "c13": _egreso(BETA, CEMENTOS, "c1"),
    "c14": _egreso(ALFA, GASOLINERA, "c1", "c1b"),
    "c16": Cfdi(FACTURA, ALFA, LADRILLERA),
}
LIGADAS = ("c1", "c1b", "c15")
SE_QUEDAN = {"c1", "c1b", "c2", "c3", "c4", "c15"}
SE_BORRAN = {"c5", "c6", "c7", "c8", "c9", "c10", "c11", "c12", "c13", "c14", "c16"}


def _uuid(nombre: str) -> str:
    """El UUID del comprobante `nombre`, se haya armado o no: «c1b» es …-000000000C1B."""
    return f"00000000-0000-4000-8000-{nombre.upper():0>12}"


@dataclass
class Noche:
    compras: object
    beto: object
    ana: object
    carlos: object
    residente: object
    torre: Obra
    alfa: object
    beta: object
    cementos: Proveedor
    aceros: Proveedor
    papeleria: Proveedor
    ladrillera: Proveedor
    pedidos: dict[str, Pedido]
    cfdis: dict[str, Comprobante]
    xml: dict[str, bytes]
    bucket: object

    def empresa(self, rfc: str):
        return {ALFA: self.alfa, BETA: self.beta}[rfc]

    def agregar(self, nombre: str, cfdi: Cfdi) -> Comprobante:
        """Arma `cfdi` directo en la base, como lo dejó la app de antes, con su XML en el bucket."""
        contenido = f'<cfdi:Comprobante Folio="{nombre}" Rfc="{cfdi.emisor}"/>'.encode()
        comprobante = Comprobante.objects.create(
            uuid=_uuid(nombre),
            tipo=cfdi.tipo,
            empresa=self.empresa(cfdi.empresa),
            rfc_emisor=cfdi.emisor,
            nombre_emisor=EMISORES.get(cfdi.emisor, "Emisor sin RFC"),
            folio=nombre,
            fecha_emision=_en_la_app(datetime.date(2026, 12, 1), 12),
            fecha_timbrado=_en_la_app(datetime.date(2026, 12, 1), 12, 5),
            moneda="MXN",
            subtotal=D("1000"),
            descuento=D(0),
            total=D("1160"),
            trasladados=D("160"),
            retenidos=D(0),
            sello="ABCD1234",
            xml=archivos.guardar(facturas.PREFIJO, contenido, "application/xml"),
            subido_por=self.compras,
            situacion=POR_LIGAR if cfdi.tipo == FACTURA else "",
        )
        for i in (1, 2):
            concepto = ConceptoDelComprobante.objects.create(
                comprobante=comprobante,
                clave_prod_serv="30111601",
                cantidad=D(1),
                clave_unidad="H87",
                descripcion=f"Concepto {i} de {nombre}",
                valor_unitario=D(500),
                importe=D(500),
                descuento=D(0),
                objeto_imp="02",
            )
            ImpuestoDelConcepto.objects.create(
                concepto=concepto,
                es_retencion=False,
                base=D(500),
                impuesto="002",
                tipo_factor="Tasa",
                tasa_o_cuota=D("0.16"),
                importe=D(80),
            )
        for tipo_relacion, otro in cfdi.relaciona:
            CfdiRelacionado.objects.create(
                comprobante=comprobante, tipo_relacion=tipo_relacion, uuid=_uuid(otro)
            )
        if cfdi.paga:
            DocumentoPagado.objects.create(
                comprobante=comprobante,
                uuid_factura=_uuid(cfdi.paga),
                parcialidad=1,
                importe_pagado=D("1160"),
                saldo_insoluto=D(0),
            )
        self.cfdis[nombre], self.xml[nombre] = comprobante, contenido
        return comprobante

    def pedido(self, empresa, proveedor, *, por_autorizar: bool = False) -> Pedido:
        """Una pieza de un artículo de la bolsa de Torre Norte, cotizada solo por `proveedor` y
        pedida a nombre de `empresa`, con los servicios: a 1,000 (1,160.00 con IVA) se emite al
        crearlo; a 60,000 (69,600.00) rebasa el umbral de 50,000 de la obra y queda por
        autorizar."""
        articulo = bolsa.pedir(self.residente, self.torre, f"Pedido a {proveedor}", "pieza", D(1))
        precio = D("60000") if por_autorizar else D("1000")
        cotizaciones.capturar(self.compras, self.torre, proveedor, [Precio(articulo, precio)])
        pedido = pedidos.crear(
            self.compras,
            self.torre,
            proveedor,
            empresa,
            pedidos.propuesta(self.torre, proveedor),
            motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
        )
        assert pedido.estado == (POR_AUTORIZAR if por_autorizar else EMITIDO)
        return pedido

    def ligar(self, nombre: str, pedido: Pedido) -> None:
        facturas.ligar(self.compras, self.cfdis[nombre], pedido)


def _armar(bucket, *, sin=(), ladrillera_por_autorizar: bool = False) -> Noche:
    """La noche del despliegue, sin los comprobantes de `sin`; con `ladrillera_por_autorizar`, el
    pedido de Beta a Ladrillera del Sur queda por autorizar en lugar de emitido."""
    compras = crear_usuario("compras")
    beto = crear_usuario("beto", es_administrador=True, is_active=False)
    ana, carlos = crear_administrador("ana"), crear_administrador("carlos")
    torre = crear_obra("Torre Norte")
    residente = crear_usuario("residente")
    asignar(residente, "residente", torre)
    asignar(compras, "compras", torre)  # liga en Torre Norte
    alfa = empresas.dar_de_alta(ana, "Constructora Alfa", clave="ALFA", rfc=ALFA)
    beta = empresas.dar_de_alta(ana, "Inmobiliaria Beta", clave="BETA", rfc=BETA)
    alta = functools.partial(proveedores.dar_de_alta, compras)
    n = Noche(
        compras,
        beto,
        ana,
        carlos,
        residente,
        torre,
        alfa,
        beta,
        alta(EMISORES[CEMENTOS], rfc=CEMENTOS),
        alta(EMISORES[ACEROS], rfc=ACEROS),
        alta(EMISORES[PAPELERIA], rfc=PAPELERIA),
        alta(EMISORES[LADRILLERA], rfc=LADRILLERA),
        pedidos={},
        cfdis={},
        xml={},
        bucket=bucket,
    )
    n.pedidos["cementos-alfa"] = n.pedido(alfa, n.cementos)
    cerrado = n.pedidos["aceros-alfa"] = n.pedido(alfa, n.aceros)
    recibido_entero(residente, cerrado, bucket, FOTO)
    n.pedidos["papeleria-alfa"] = n.pedido(alfa, n.papeleria, por_autorizar=True)
    n.pedidos["ladrillera-beta"] = n.pedido(
        beta, n.ladrillera, por_autorizar=ladrillera_por_autorizar
    )
    cancelado = n.pedidos["aceros-beta"] = n.pedido(beta, n.aceros)
    pedidos.cancelar(compras, cancelado, "Ya no se ocupa")
    for pedido in n.pedidos.values():
        pedido.refresh_from_db()
    assert (cerrado.estado, cancelado.estado) == (CERRADO, CANCELADO)
    assert cancelado.emitido_en is not None

    assert compras.pk < beto.pk < ana.pk < carlos.pk < residente.pk
    for nombre, cfdi in LA_NOCHE.items():
        if nombre in sin:
            continue
        n.agregar(nombre, cfdi)
        if nombre in LIGADAS:
            n.ligar(nombre, n.pedidos["ladrillera-beta" if nombre == "c15" else "cementos-alfa"])
        if nombre == "c3":
            facturas.marcar(compras, n.cfdis[nombre])
    return n


@pytest.fixture
def noche(archivos_en_memoria):
    return _armar(archivos_en_memoria)


@functools.cache
def _modelos_de_la_migracion():
    """Los modelos como los ve la migración al correr: los de las apps justo antes de ella, sin
    los métodos ni las propiedades de los de hoy ni los campos que llegaron después."""
    return MigrationLoader(None).project_state(("compras", MIGRACION), at_end=False).apps


@pytest.fixture
def purgar(django_capture_on_commit_callbacks, capsys):
    """Corre la migración y devuelve los renglones de su salida. Lo que deja para cuando se
    confirme la transacción (borrar del bucket) corre al terminar, como al desplegar."""

    def correr() -> list[str]:
        capsys.readouterr()  # lo escrito antes no es de la migración
        with django_capture_on_commit_callbacks(execute=True):
            migracion.purgar(_modelos_de_la_migracion(), None)
        return [renglon for renglon in capsys.readouterr().out.splitlines() if renglon.strip()]

    return correr


def _salida(validados: int, borrados: int, movidos: int) -> list[str]:
    return [
        f"Proveedores validados al desplegar el ADR 0033: {validados}",
        f"Comprobantes borrados: {borrados}",
        f"De los borrados, egresos y sustitutas que relacionaban una factura ligada: {movidos}",
    ]


def _validacion(proveedor: Proveedor) -> tuple:
    proveedor.refresh_from_db()
    return proveedor.validado_en, proveedor.validado_por


def _automatica(proveedor: str, rfc: str) -> str:
    """El renglón del historial de la validación de la migración (en la forma del de validar)."""
    return (
        f"Validó al proveedor «{proveedor}» (RFC {rfc}) de forma automática al desplegar el ADR "
        "0033, por tener facturas ligadas."
    )


DE_CEMENTOS = _automatica("Cementos del Valle", CEMENTOS)
DE_LADRILLERA = _automatica("Ladrillera del Sur", LADRILLERA)


def _ultimo_cambio() -> int:
    return Cambio.objects.order_by("-pk").values_list("pk", flat=True).first() or 0


def _renglones_desde(ultimo: int) -> list[tuple[str, str]]:
    """Los renglones del historial que llegaron después de `ultimo`: quién y qué."""
    return [
        (cambio.quien.username, cambio.descripcion)
        for cambio in Cambio.objects.filter(pk__gt=ultimo).order_by("pk")
    ]


def _quedan(n: Noche) -> set[str]:
    """Los comprobantes de la noche que siguen en la base."""
    en_la_base = set(Comprobante.objects.values_list("pk", flat=True))
    return {nombre for nombre, comprobante in n.cfdis.items() if comprobante.pk in en_la_base}


def _xml_en_el_bucket(n: Noche) -> dict[str, bytes]:
    """Los XML de comprobantes que hay en el bucket (sin la foto de la remisión), por clave."""
    return {
        clave: datos
        for clave, datos in n.bucket.objetos.items()
        if clave.startswith(facturas.PREFIJO)
    }


def _activos(n: Noche, *administradores) -> None:
    """Deja activos solo a esos de Beto, Ana y Carlos (forzado en la base: la app no deja quitar al
    último administrador activo)."""
    for administrador in (n.beto, n.ana, n.carlos):
        Usuario.objects.filter(pk=administrador.pk).update(
            is_active=administrador in administradores
        )


# 1. Valida a los proveedores que sostienen el cuadre.


def test_valida_una_vez_a_cada_proveedor_con_facturas_ligadas_sin_quien(
    noche, purgar, time_machine
):
    a_las(time_machine, EL_DESPLIEGUE, 3)

    salida = purgar()

    # Cementos del Valle tiene 2 ligadas (c1 y c1b) y Ladrillera del Sur, 1 (c15).
    assert _validacion(noche.cementos) == (AL_DESPLEGAR, None)
    assert _validacion(noche.ladrillera) == (AL_DESPLEGAR, None)
    assert _validacion(noche.aceros) == (None, None)
    assert _validacion(noche.papeleria) == (None, None)
    # 2, no 3: una validación por proveedor, no por ligada.
    assert salida[0] == "Proveedores validados al desplegar el ADR 0033: 2"


def test_deja_un_renglon_por_proveedor_a_nombre_del_administrador_activo_de_menor_numero(
    noche, purgar
):
    ultimo = _ultimo_cambio()

    purgar()

    # Beto está inactivo, Carlos tiene mayor número y compras no es administrador.
    assert _renglones_desde(ultimo) == [("ana", DE_CEMENTOS), ("ana", DE_LADRILLERA)]


@pytest.mark.parametrize(
    ("activos", "quien"),
    [(("beto", "ana", "carlos"), "beto"), (("carlos",), "carlos")],
    ids=["con-beto-reactivado", "con-ana-desactivada"],
)
def test_el_renglon_es_del_administrador_activo_de_menor_numero(noche, purgar, activos, quien):
    _activos(noche, *(getattr(noche, nombre) for nombre in activos))
    ultimo = _ultimo_cambio()

    purgar()

    assert _renglones_desde(ultimo) == [(quien, DE_CEMENTOS), (quien, DE_LADRILLERA)]


def test_al_ya_validado_no_lo_toca_ni_lo_cuenta(noche, purgar, time_machine):
    a_las(time_machine, datetime.date(2026, 12, 10), 10)
    proveedores.validar(noche.ana, noche.cementos)
    ultimo = _ultimo_cambio()
    a_las(time_machine, EL_DESPLIEGUE, 3)

    salida = purgar()

    assert _validacion(noche.cementos) == (_en_la_app(datetime.date(2026, 12, 10), 10), noche.ana)
    assert _validacion(noche.ladrillera) == (AL_DESPLEGAR, None)
    assert _renglones_desde(ultimo) == [("ana", DE_LADRILLERA)]
    assert salida[0] == "Proveedores validados al desplegar el ADR 0033: 1"
    assert set(noche.cfdis) - _quedan(noche) == SE_BORRAN


def test_con_ligadas_a_dos_empresas_lo_valida_una_vez(noche, purgar):
    noche.ligar("c16", noche.pedido(noche.alfa, noche.ladrillera))
    ultimo = _ultimo_cambio()

    salida = purgar()

    assert _renglones_desde(ultimo) == [("ana", DE_CEMENTOS), ("ana", DE_LADRILLERA)]
    assert salida == _salida(2, 10, 4)
    assert _quedan(noche) == SE_QUEDAN | {"c16"}


# 1. Sin administrador activo, se detiene.

SIN_ADMINISTRADOR = (
    "No hay un administrador activo al que ponerle la validación automática del ADR 0033: "
    "reactiva a uno y vuelve a desplegar."
)


def test_sin_administrador_activo_se_detiene_sin_cambiar_nada(noche, purgar, capsys):
    _activos(noche)  # Beto, Ana y Carlos, inactivos
    ultimo = _ultimo_cambio()

    with pytest.raises(CommandError) as detenida:
        purgar()

    assert str(detenida.value) == SIN_ADMINISTRADOR
    assert Comprobante.objects.count() == 17
    assert len(_xml_en_el_bucket(noche)) == 17
    assert CfdiRelacionado.objects.count() == 7
    assert not Proveedor.objects.exclude(validado_en=None).exists()
    assert _renglones_desde(ultimo) == []
    salida = capsys.readouterr().out
    assert not [texto for texto in _salida(0, 0, 0) if texto.split(":")[0] in salida]


def test_sin_a_quien_validar_no_hace_falta_un_administrador_activo(archivos_en_memoria, purgar):
    n = _armar(archivos_en_memoria, sin=LIGADAS)
    _activos(n)
    ultimo = _ultimo_cambio()

    salida = purgar()

    assert salida == _salida(0, 14, 0)  # ningún par queda permitido
    assert _quedan(n) == set()
    assert not Proveedor.objects.exclude(validado_en=None).exists()
    assert _renglones_desde(ultimo) == []


# 3. Borra lo que no cumple la regla, y solo eso.


def _como_esta(n: Noche, nombre: str) -> tuple:
    """La situación del comprobante `nombre` y el pedido al que está ligado."""
    comprobante = Comprobante.objects.get(pk=n.cfdis[nombre].pk)
    return comprobante.situacion, comprobante.pedido_id


def _relacionados() -> list[tuple[str, str, str]]:
    """Cada CFDI relacionado que queda: de qué comprobante, con qué relación y a cuál."""
    return sorted(
        CfdiRelacionado.objects.values_list("comprobante__folio", "tipo_relacion", "uuid")
    )


def test_borra_los_comprobantes_de_un_par_no_permitido_y_solo_esos(noche, purgar):
    purgar()

    assert _quedan(noche) == SE_QUEDAN
    assert set(noche.cfdis) - _quedan(noche) == SE_BORRAN  # ninguna ligada se borra
    del_pedido_de_cementos = noche.pedidos["cementos-alfa"].pk
    assert {nombre: _como_esta(noche, nombre) for nombre in sorted(SE_QUEDAN)} == {
        "c1": (LIGADA, del_pedido_de_cementos),
        "c15": (LIGADA, noche.pedidos["ladrillera-beta"].pk),
        "c1b": (LIGADA, del_pedido_de_cementos),
        "c2": (POR_LIGAR, None),
        "c3": (NO_ES_DE_PEDIDO, None),
        "c4": ("", None),
    }


def test_sus_conceptos_impuestos_relacionados_y_documentos_pagados_se_van_con_ellos(noche, purgar):
    assert ConceptoDelComprobante.objects.count() == 34  # control: lo que había
    assert CfdiRelacionado.objects.count() == 7
    assert DocumentoPagado.objects.count() == 1

    purgar()

    assert ConceptoDelComprobante.objects.count() == 12
    assert ImpuestoDelConcepto.objects.count() == 12
    assert _relacionados() == [("c4", "01", _uuid("c1"))]
    assert DocumentoPagado.objects.count() == 0  # el de c7 se fue con su complemento


def test_borra_del_bucket_los_xml_de_los_borrados(noche, purgar):
    assert len(_xml_en_el_bucket(noche)) == 17  # control: los 17 estaban

    purgar()

    assert _xml_en_el_bucket(noche) == {
        noche.cfdis[nombre].xml: noche.xml[nombre] for nombre in SE_QUEDAN
    }


class _SeDeshace(Exception):
    """Lo que tumba la transacción de la migración después de la purga."""


def test_si_la_transaccion_de_la_migracion_se_deshace_no_borra_nada_del_bucket(
    noche, purgar, django_capture_on_commit_callbacks
):
    with (
        django_capture_on_commit_callbacks(execute=True) as al_confirmar,
        pytest.raises(_SeDeshace),
        transaction.atomic(),
    ):
        migracion.purgar(_modelos_de_la_migracion(), None)
        assert _quedan(noche) == SE_QUEDAN  # control: ya había borrado las filas
        raise _SeDeshace

    # Las filas vuelven con todo y sus XML: el bucket no tiene respaldo.
    assert al_confirmar == []
    assert _quedan(noche) == set(LA_NOCHE)
    assert _xml_en_el_bucket(noche) == {
        noche.cfdis[nombre].xml: noche.xml[nombre] for nombre in LA_NOCHE
    }
    # Control: confirmada, sí los borra.
    purgar()
    assert set(_xml_en_el_bucket(noche)) == {noche.cfdis[nombre].xml for nombre in SE_QUEDAN}


def test_los_bordes_del_par(noche, purgar):
    purgar()

    quedan = _quedan(noche)
    assert "c2" in quedan  # por ligar, pero su par (Alfa con Cementos) es permitido
    assert "c5" not in quedan  # Cementos quedó validado, pero Beta nunca le emitió pedido
    assert "c16" not in quedan  # Ladrillera quedó validado, pero Alfa nunca le emitió pedido
    assert "c6" not in quedan  # Aceros tiene un pedido emitido y cerrado de Alfa, sin validar
    assert "c8" not in quedan  # el pedido por autorizar de Papelería Centro no cuenta


def test_con_aceros_validado_a_mano_sus_pedidos_cerrado_y_cancelado_cuentan(
    noche, purgar, time_machine
):
    a_las(time_machine, datetime.date(2026, 12, 12), 17)
    proveedores.validar(noche.carlos, noche.aceros)
    a_las(time_machine, EL_DESPLIEGUE, 3)

    salida = purgar()

    assert _quedan(noche) == SE_QUEDAN | {"c6", "c7", "c12"}
    assert salida == _salida(2, 8, 4)  # Cementos y Ladrillera; Aceros no tiene ligadas
    assert ConceptoDelComprobante.objects.count() == 18
    assert _relacionados() == [("c12", "01", _uuid("c2")), ("c4", "01", _uuid("c1"))]
    assert DocumentoPagado.objects.count() == 1
    assert len(_xml_en_el_bucket(noche)) == 9
    assert _validacion(noche.aceros) == (
        _en_la_app(datetime.date(2026, 12, 12), 17),
        noche.carlos,
    )


# 2. Cuenta los egresos y las sustitutas borrados que relacionan una factura ligada.

MOVIDOS = "De los borrados, egresos y sustitutas que relacionaban una factura ligada: {}"


def test_cuenta_los_egresos_y_las_sustitutas_borrados_que_relacionan_una_ligada(noche, purgar):
    salida = purgar()

    # c10 (egreso de la gasolinera a c1), c11 (sustituta de c1), c13 (egreso de Cementos a Beta, a
    # c1) y c14 (egreso a c1 y a c1b: una vez, no dos).
    assert salida[2] == MOVIDOS.format(4)


def test_no_cuentan_los_que_no_son_egreso_ni_sustituta_ni_relacionan_una_ligada(
    archivos_en_memoria, purgar
):
    n = _armar(archivos_en_memoria, sin=("c10", "c11", "c13", "c14"))

    salida = purgar()

    # Se borran c12 (egreso a c2, que está por ligar), c7 (complemento de pago que paga a c1) y los
    # que no relacionan nada (c5, c6, c8, c9 y c16); c4 relaciona a c1, pero se queda.
    assert set(n.cfdis) - _quedan(n) == {"c5", "c6", "c7", "c8", "c9", "c12", "c16"}
    assert "c4" in _quedan(n)
    assert salida[2] == MOVIDOS.format(0)


def test_una_factura_que_relaciona_a_una_ligada_sin_sustituirla_no_cuenta(noche, purgar):
    noche.agregar("c17", Cfdi(FACTURA, ALFA, GASOLINERA, (("07", "c1"),)))

    salida = purgar()

    assert "c17" not in _quedan(noche)
    assert salida[1:] == ["Comprobantes borrados: 12", MOVIDOS.format(4)]


def test_un_egreso_que_relaciona_un_uuid_que_no_esta_en_la_app_no_cuenta(noche, purgar):
    noche.agregar("c18", _egreso(ALFA, GASOLINERA, "desconocido"))
    assert not Comprobante.objects.filter(uuid=_uuid("desconocido")).exists()

    salida = purgar()

    assert "c18" not in _quedan(noche)
    assert salida[1:] == ["Comprobantes borrados: 12", MOVIDOS.format(4)]


# 4. Escribe en su salida las tres cifras.


def test_escribe_cuantos_valido_cuantos_borro_y_cuantos_movian_un_cuadre(noche, purgar):
    assert purgar() == _salida(2, 11, 4)


def test_sin_comprobantes_escribe_ceros_aunque_no_haya_administrador_activo(purgar):
    crear_usuario("beto", es_administrador=True, is_active=False)

    assert purgar() == _salida(0, 0, 0)


def _lo_que_hay(n: Noche) -> tuple:
    return (
        sorted(Comprobante.objects.values_list("uuid", "situacion", "pedido")),
        sorted(Proveedor.objects.values_list("nombre", "validado_en", "validado_por")),
        ConceptoDelComprobante.objects.count(),
        ImpuestoDelConcepto.objects.count(),
        _relacionados(),
        DocumentoPagado.objects.count(),
        _xml_en_el_bucket(n),
    )


def test_una_segunda_corrida_no_cambia_nada(noche, purgar):
    purgar()
    lo_que_dejo, ultimo = _lo_que_hay(noche), _ultimo_cambio()

    assert purgar() == _salida(0, 0, 0)

    assert _lo_que_hay(noche) == lo_que_dejo
    assert _renglones_desde(ultimo) == []


# 3. Si el bucket falla, las filas se borran igual.


def _avisos(caplog) -> list[str]:
    return [
        registro.getMessage()
        for registro in caplog.records
        if registro.name == "archivos" and registro.levelno == logging.WARNING
    ]


def test_con_el_bucket_caido_borra_las_filas_y_deja_un_aviso_por_cada_xml(noche, purgar, caplog):
    noche.bucket.caido = True

    salida = purgar()

    assert salida[1] == "Comprobantes borrados: 11"
    assert _quedan(noche) == SE_QUEDAN
    assert len(_xml_en_el_bucket(noche)) == 17  # 11 de ellos, huérfanos
    assert sorted(_avisos(caplog)) == sorted(
        f"No se pudo borrar del bucket: {noche.cfdis[nombre].xml}" for nombre in SE_BORRAN
    )


def test_con_el_bucket_bien_no_hay_avisos_y_un_xml_que_ya_no_estaba_no_truena(
    noche, purgar, caplog
):
    del noche.bucket.objetos[noche.cfdis["c9"].xml]  # c9 se borra

    purgar()

    assert _quedan(noche) == SE_QUEDAN
    assert set(_xml_en_el_bucket(noche)) == {noche.cfdis[nombre].xml for nombre in SE_QUEDAN}
    assert _avisos(caplog) == []


# 3. Lo que deja es lo que permite la regla.


def _pares_de(nombres) -> set[tuple[str, str]]:
    return {
        (comprobante.empresa.rfc, comprobante.rfc_emisor)
        for comprobante in Comprobante.objects.filter(folio__in=nombres).select_related("empresa")
    }


def test_los_pares_que_quedan_son_los_que_permite_la_regla(noche, purgar):
    purgar()

    assert _pares_de(_quedan(noche)) == {(ALFA, CEMENTOS), (BETA, LADRILLERA)}
    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS), (BETA, LADRILLERA)]


def test_nada_de_lo_que_queda_esta_fuera_de_la_regla_ni_se_borro_nada_que_la_cumple(noche, purgar):
    par = {
        nombre: (noche.empresa(cfdi.empresa).rfc, cfdi.emisor) for nombre, cfdi in LA_NOCHE.items()
    }

    purgar()

    quedan = _quedan(noche)
    assert [nombre for nombre in sorted(quedan) if not proveedores.permite(*par[nombre])] == []
    borrados = set(par) - quedan
    assert [nombre for nombre in sorted(borrados) if proveedores.permite(*par[nombre])] == []
    assert quedan == {"c1", "c1b", "c2", "c3", "c4", "c15"}


def test_a_un_comprobante_sin_rfc_de_emisor_no_lo_salva_un_validado_con_el_rfc_vacio(noche, purgar):
    # Forzado en la base, como en `test_un_validado_con_el_rfc_vacio_no_da_par` para la regla: la
    # app no valida a un proveedor sin RFC ni guarda un comprobante sin el de su emisor.
    proveedores.validar(noche.ana, noche.aceros)  # con pedidos emitidos de Alfa y de Beta
    Proveedor.objects.filter(pk=noche.aceros.pk).update(rfc="")
    noche.agregar("c19", Cfdi(FACTURA, ALFA, ""))
    assert proveedores.permite(ALFA, "") is False

    salida = purgar()

    assert "c19" not in _quedan(noche)
    assert _quedan(noche) == SE_QUEDAN  # control: lo demás, como siempre
    assert salida == _salida(2, 12, 4)
    assert _pares_de(_quedan(noche)) == set(proveedores.pares_permitidos())


def test_con_papeleria_validada_a_mano_su_pedido_por_autorizar_tampoco_cuenta(noche, purgar):
    proveedores.validar(noche.ana, noche.papeleria)

    purgar()

    assert "c8" not in _quedan(noche)
    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS), (BETA, LADRILLERA)]
    assert _pares_de(_quedan(noche)) == set(proveedores.pares_permitidos())


def test_con_un_pedido_de_beta_a_cementos_su_par_tambien_se_queda(noche, purgar, time_machine):
    a_las(time_machine, datetime.date(2026, 12, 18), 10)
    noche.pedido(noche.beta, noche.cementos)
    a_las(time_machine, EL_DESPLIEGUE, 3)

    salida = purgar()

    tres = [(ALFA, CEMENTOS), (BETA, CEMENTOS), (BETA, LADRILLERA)]
    assert proveedores.pares_permitidos() == tres
    assert _quedan(noche) == SE_QUEDAN | {"c5", "c13"}
    assert _pares_de(_quedan(noche)) == set(tres)
    assert salida == _salida(2, 9, 3)  # c10, c11 y c14


def test_con_el_pedido_de_beta_a_ladrillera_por_autorizar_ladrillera_no_se_valida(
    archivos_en_memoria, purgar
):
    n = _armar(archivos_en_memoria, sin=("c15",), ladrillera_por_autorizar=True)

    salida = purgar()

    assert _validacion(n.ladrillera) == (None, None)
    assert salida == _salida(1, 11, 4)  # solo Cementos del Valle
    assert _quedan(n) == SE_QUEDAN - {"c15"}
    assert _pares_de(_quedan(n)) == {(ALFA, CEMENTOS)}
    assert proveedores.pares_permitidos() == [(ALFA, CEMENTOS)]


# La reversa no hace nada.


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_migrar_hacia_atras_no_hace_nada(archivos_en_memoria):
    n = _armar(archivos_en_memoria)
    migracion.purgar(_modelos_de_la_migracion(), None)

    with como_antes(("compras", "0037_validacion_del_proveedor")):
        assert _quedan(n) == SE_QUEDAN  # lo borrado solo vuelve de los respaldos
        assert Proveedor.objects.exclude(validado_en=None).count() == 2

    assert _quedan(n) == SE_QUEDAN  # y al volver a migrar, ya no hay qué borrar
