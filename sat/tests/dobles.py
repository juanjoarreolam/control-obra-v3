"""Dobles del script: un SAT simulado, una app simulada, un reloj simulado, unas credenciales de
prueba y un cuadro de mensaje simulado.

El SAT simulado guarda las facturas que los proveedores emiten a cada empresa y contesta como el
servicio de descarga masiva: una solicitud por ventana, lista después de su demora, con paquetes
ZIP de a lo más `por_paquete` XML. Los XML son inventados, con la forma mínima del CFDI 4.0 que
lee `cfdi.lector`. Falla como el de verdad cuando se le pide: no contesta (`sin_respuesta`), falla
en una operación o en un paquete dados (`fallan`), pierde una solicitud o un paquete (`perdidas`),
rechaza todo a un RFC (`rechaza`), entrega un paquete dañado (`danados`) o no abre una e.firma con
otra contraseña que la suya (`contrasenas`). Bajar un paquete adelanta el reloj lo que tarde
(`tardan`).
"""

import io
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from cfdi.lector import CfdiRechazado, leer
from cfdi.sello import AUTORIDAD_DESCONOCIDA, CODIGO_DE_AUTORIDAD_DESCONOCIDA
from sat.configuracion import limpio
from sat.descarga import (
    Efirma,
    EfirmaInservible,
    SatSinRespuesta,
    SolicitudPerdida,
    Verificacion,
)
from sat.subida import AppSinRespuesta, Contestada, LoQueContesta, TokenRechazado

EMISOR = "ROGM750312K45"  # el de los CFDI inventados, si no se pide otro: MARIA ROSALES GOMEZ
# El motivo con que la app de verdad deja por reintentar lo que no cumple la regla
# (`compras.facturas.NO_CUMPLE_LA_REGLA`).
NO_CUMPLE_LA_REGLA = (
    "Su emisor no es un proveedor validado al que esa empresa le emitió algún pedido."
)


class RelojSimulado:
    """La hora de la máquina; esperar solo la adelanta y anota cuánto."""

    def __init__(self, ahora: datetime):
        self._ahora = ahora
        self.esperas: list[timedelta] = []

    def ahora(self) -> datetime:
        return self._ahora

    def esperar(self, tiempo: timedelta) -> None:
        self.esperas.append(tiempo)
        self._ahora += tiempo

    def pasar(self, tiempo: timedelta) -> None:
        """Adelanta la hora sin que el script espere: lo que tarda una llamada."""
        self._ahora += tiempo

    def ir_a(self, cuando: datetime) -> None:
        self._ahora = cuando
        self.esperas.clear()


class CredencialesDePrueba:
    """La e.firma de cada empresa, por su clave, con su contraseña; vence cuando diga `vencen`
    o, si no lo dice, en años. La de una clave sin contraseña no sirve, como en el Administrador
    de credenciales."""

    def __init__(self, contrasenas: dict[str, str]):
        self.contrasenas = contrasenas
        self.vencen: dict[str, datetime] = {}

    def efirma(self, empresa) -> Efirma:
        if empresa.clave not in self.contrasenas:
            raise EfirmaInservible("falta su contraseña en el Administrador de credenciales")
        return Efirma(
            cer=f"cer de {empresa.clave}".encode(),
            key=f"key de {empresa.clave}".encode(),
            contrasena=self.contrasenas[empresa.clave],
            vence=self.vencen.get(empresa.clave, datetime(2029, 6, 30, 13, 45)),
        )


@dataclass
class _Solicitud:
    id: str
    rfc: str
    inicio: datetime
    fin: datetime
    lista_en: datetime
    paquetes: list[str] = field(default_factory=list)


class SatSimulado:
    def __init__(self, reloj: RelojSimulado, demora=timedelta(minutes=10), por_paquete=2):
        self.reloj = reloj
        self.demora = demora
        self.demoras: dict[str, timedelta] = {}  # la de un RFC, si no es la de todos
        self.por_paquete = por_paquete
        self.facturas: list[tuple[str, datetime, str]] = []  # RFC receptor, fecha, UUID
        self.contenidos: dict[str, bytes] = {}  # el XML de una factura, si no es el inventado
        self.solicitudes: list[_Solicitud] = []
        self.efirmas: dict[str, Efirma] = {}  # con la que se abrió cada RFC
        self.zip: dict[str, bytes] = {}  # el ZIP de cada paquete
        self.descargados: list[str] = []
        self.llamadas: list[tuple[str, str]] = []  # RFC y operación, también las que fallan
        self.sin_respuesta: dict[str, int] = {}  # por RFC, cuántas llamadas seguidas no contesta
        # Por operación («solicitar», «verificar», «descargar») o por paquete, lo que lanzan sus
        # llamadas siguientes, una cada una; acabadas, contesta.
        self.fallan: dict[str, list[Exception]] = {}
        self.tardan: dict[str, timedelta] = {}  # lo que tarda en bajar cada paquete, si se dice
        # La solicitud que el SAT rechaza o da por vencida, o el paquete que pierde, con lo que
        # contesta al verificarla o al descargarlo.
        self.perdidas: dict[str, str] = {}
        # Por RFC, lo que contesta a cualquier llamada: una falla del SAT o algo que no se espera.
        self.rechaza: dict[str, Exception] = {}
        self.danados: set[str] = set()  # los paquetes que llegan dañados: no son un ZIP
        self.contrasenas: dict[str, str] = {}  # por RFC, la que abre su e.firma, si se dice

    def emitir(
        self, rfc_receptor: str, fecha: datetime, uuid: str, xml: bytes | None = None
    ) -> None:
        """Un proveedor timbra una factura a la empresa de ese RFC; con `xml`, ese es su
        contenido."""
        self.facturas.append((rfc_receptor, fecha, uuid))
        if xml is not None:
            self.contenidos[uuid] = xml

    def xml(self, uuid: str) -> bytes:
        """El XML de una factura emitida, como viene en los paquetes."""
        rfc = next(rfc for rfc, _, otro in self.facturas if otro == uuid)
        return self.contenidos.get(uuid) or cfdi(uuid, rfc)

    def en_el_paquete(self, id_paquete: str) -> list[str]:
        """Los nombres de los XML de un paquete."""
        with zipfile.ZipFile(io.BytesIO(self.zip[id_paquete])) as paquete:
            return paquete.namelist()

    def pedidas(self, rfc: str) -> list[tuple[datetime, datetime]]:
        """Las ventanas que pidió esa empresa, en orden."""
        return [(s.inicio, s.fin) for s in self.solicitudes if s.rfc == rfc]

    def abrir(self, rfc: str, efirma: Efirma) -> "_Sesion":
        if efirma.contrasena != self.contrasenas.get(rfc, efirma.contrasena):
            raise EfirmaInservible("la contraseña no abre el .key")
        self.efirmas[rfc] = efirma
        return _Sesion(self, rfc)


class _Sesion:
    def __init__(self, sat: SatSimulado, rfc: str):
        self.sat = sat
        self.rfc = rfc

    def _llamada(self, operacion: str, paquete: str | None = None) -> None:
        sat = self.sat
        sat.llamadas.append((self.rfc, operacion))
        if self.rfc in sat.rechaza:
            raise sat.rechaza[self.rfc]
        if sat.sin_respuesta.get(self.rfc, 0) > 0:
            sat.sin_respuesta[self.rfc] -= 1
            raise SatSinRespuesta("sin conexión")
        for cual in (operacion, paquete):
            if sat.fallan.get(cual):
                raise sat.fallan[cual].pop(0)

    def solicitar_recibidos(self, inicio: datetime, fin: datetime) -> str:
        self._llamada("solicitar")
        sat = self.sat
        demora = sat.demoras.get(self.rfc, sat.demora)
        solicitud = _Solicitud(
            f"S{len(sat.solicitudes) + 1}", self.rfc, inicio, fin, sat.reloj.ahora() + demora
        )
        sat.solicitudes.append(solicitud)
        return solicitud.id

    def verificar(self, id_solicitud: str) -> Verificacion:
        self._llamada("verificar")
        sat = self.sat
        if id_solicitud in sat.perdidas:
            raise SolicitudPerdida(sat.perdidas[id_solicitud])
        solicitud = next(s for s in sat.solicitudes if s.id == id_solicitud)
        if sat.reloj.ahora() < solicitud.lista_en:
            return Verificacion(terminada=False)
        if not solicitud.paquetes:
            uuids = [
                uuid
                for rfc, fecha, uuid in sat.facturas
                if rfc == self.rfc and solicitud.inicio <= fecha <= solicitud.fin
            ]
            for n, inicio in enumerate(range(0, len(uuids), sat.por_paquete), start=1):
                paquete = f"{solicitud.id}_{n:02}"
                sat.zip[paquete] = _zip(
                    {uuid: sat.xml(uuid) for uuid in uuids[inicio : inicio + sat.por_paquete]}
                )
                solicitud.paquetes.append(paquete)
        return Verificacion(terminada=True, paquetes=tuple(solicitud.paquetes))

    def descargar(self, id_paquete: str) -> bytes:
        self._llamada("descargar", id_paquete)
        self.sat.reloj.pasar(self.sat.tardan.get(id_paquete, timedelta()))
        if id_paquete in self.sat.perdidas:
            raise SolicitudPerdida(self.sat.perdidas[id_paquete])
        self.sat.descargados.append(id_paquete)
        if id_paquete in self.sat.danados:
            return self.sat.zip[id_paquete][:40]  # cortado: ya no se abre como ZIP
        return self.sat.zip[id_paquete]


class AppSimulada:
    """La entrada del script de la app. A la pregunta (`probar`, un envío sin archivos) contesta
    sus `empresas`, sus `pares` permitidos (los de sus empresas) y los UUID que guarda
    (`guardadas`). A cada XML de un envío lo contesta como la de verdad: rechazada la que el lector
    no lee (o la de `rechazadas`, por nombre, con su motivo), repetida la de un UUID que ya tiene,
    por reintentar la de un receptor que no es de sus empresas o la de un par que no está en sus
    pares, con su motivo, por reintentar la de `sin_autoridad`, por nombre, con el código de la
    autoridad del SAT que la app no conoce y el motivo de `dice_de_la_autoridad`, y nueva la
    demás. Compara los RFC en mayúsculas y sin espacios. Como la de verdad, no acepta un envío de
    más de 20.

    La pregunta falla cuando se le pide: no responde (`pregunta_sin_respuesta`: cuántas seguidas),
    rechaza el token (`rechaza_el_token_en_la_pregunta`) o no hay token guardado
    (`token_guardado`). Los envíos fallan aparte: no responde (`sin_respuesta`: cuántos envíos
    seguidos), falla en un envío dado (`fallan`), rechaza el token (`rechaza_el_token`) o no
    contesta el resultado de algunos archivos (`omite`, por nombre). Si la lista cambia entre la
    pregunta y el envío, los envíos aplican `pares_al_enviar`."""

    def __init__(self):
        self.envios: list[list[str]] = []  # los nombres de cada envío, también de los que fallan
        self.pruebas = 0  # las veces que se tocó la entrada sin archivos
        self.guardadas: set[str] = set()  # los UUID que ya tiene, en mayúsculas
        self.empresas = {"CIM150311QX2", "OBR180922LM7"}  # los RFC de las suyas: CIMA y OBRA
        # (RFC de la empresa, RFC del proveedor) de lo que llega: el emisor de los inventados.
        self.pares = {("CIM150311QX2", EMISOR), ("OBR180922LM7", EMISOR)}
        self.pares_al_enviar: set[tuple[str, str]] | None = None
        self.rechazadas: dict[str, str] = {}
        self.sin_autoridad: set[str] = set()  # las que firmó una autoridad que no conoce
        self.dice_de_la_autoridad = AUTORIDAD_DESCONOCIDA  # el motivo con que las contesta
        self.pregunta_sin_respuesta = 0
        self.rechaza_el_token_en_la_pregunta = False
        self.token_guardado = True
        self.sin_respuesta = 0
        # Lo que lanza un envío dado, por su número entre todos los de la prueba (el primero, 1).
        self.fallan: dict[int, Exception] = {}
        self.rechaza_el_token = False
        self.omite: set[str] = set()

    def tiene_token(self) -> bool:
        return self.token_guardado

    def probar(self) -> LoQueContesta:
        self.pruebas += 1
        if self.pregunta_sin_respuesta > 0:
            self.pregunta_sin_respuesta -= 1
            raise AppSinRespuesta("sin conexión: ConnectionError")
        if not self.token_guardado:
            raise TokenRechazado("falta en el Administrador de credenciales")
        if self.rechaza_el_token_en_la_pregunta:
            raise TokenRechazado("contestó 401")
        return LoQueContesta(
            empresas=frozenset(self.empresas),
            pares=frozenset(par for par in self.pares if par[0] in self.empresas),
            uuids=frozenset(self.guardadas),
        )

    def subir(self, archivos: list[tuple[str, bytes]]) -> list[Contestada]:
        self.envios.append([nombre for nombre, _ in archivos])
        if len(self.envios) in self.fallan:
            raise self.fallan[len(self.envios)]
        if self.rechaza_el_token:
            raise TokenRechazado("contestó 401")
        if self.sin_respuesta > 0:
            self.sin_respuesta -= 1
            raise AppSinRespuesta("sin conexión: ConnectionError")
        if len(archivos) > 20:
            raise AppSinRespuesta(f"contestó 400: el envío trae {len(archivos)} comprobantes")
        return [
            self._contestar(nombre, xml) for nombre, xml in archivos if nombre not in self.omite
        ]

    def _contestar(self, nombre: str, xml: bytes) -> Contestada:
        try:
            leido = leer(xml)
        except CfdiRechazado as rechazo:
            return Contestada(nombre, "rechazada", str(rechazo))
        if nombre in self.rechazadas:
            return Contestada(nombre, "rechazada", self.rechazadas[nombre])
        if nombre in self.sin_autoridad:
            return Contestada(
                nombre,
                "por_reintentar",
                self.dice_de_la_autoridad,
                CODIGO_DE_AUTORIDAD_DESCONOCIDA,
            )
        uuid = leido.uuid
        if uuid in self.guardadas:
            return Contestada(nombre, "repetida")
        receptor, emisor = limpio(leido.rfc_receptor), limpio(leido.rfc_emisor)
        if receptor not in self.empresas:
            return Contestada(
                nombre,
                "por_reintentar",
                f"El receptor no es una empresa del grupo (RFC {receptor}).",
            )
        pares = self.pares if self.pares_al_enviar is None else self.pares_al_enviar
        if (receptor, emisor) not in pares:
            return Contestada(nombre, "por_reintentar", NO_CUMPLE_LA_REGLA)
        self.guardadas.add(uuid)
        return Contestada(nombre, "nueva")


class CuadroSimulado:
    """El cuadro de mensaje de Windows: anota el título y el texto de cada uno que muestra."""

    def __init__(self):
        self.mostrados: list[tuple[str, str]] = []

    def mostrar(self, titulo: str, texto: str) -> None:
        self.mostrados.append((titulo, texto))


def _zip(xml_por_uuid: dict[str, bytes]) -> bytes:
    """Un paquete como los del SAT: cada XML con su UUID en minúsculas por nombre."""
    contenido = io.BytesIO()
    with zipfile.ZipFile(contenido, "w") as paquete:
        for uuid, xml in xml_por_uuid.items():
            paquete.writestr(f"{uuid.lower()}.xml", xml)
    return contenido.getvalue()


def cfdi(
    uuid: str,
    rfc_receptor: str,
    rfc_emisor: str = EMISOR,
    nombre_emisor: str = "MARIA ROSALES GOMEZ",
) -> bytes:
    """Un CFDI 4.0 inventado, timbrado, con lo mínimo que pide el lector; el UUID en minúsculas,
    como lo escriben muchos PAC. Por omisión, de `EMISOR`."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<cfdi:Comprobante xmlns:cfdi="http://www.sat.gob.mx/cfd/4"
    xmlns:tfd="http://www.sat.gob.mx/TimbreFiscalDigital" Version="4.0" Fecha="2026-11-03T10:00:00"
    SubTotal="100.00" Moneda="MXN" Total="116.00" TipoDeComprobante="I" Sello="AbCdEfGh12345678">
  <cfdi:Emisor Rfc="{rfc_emisor}" Nombre="{nombre_emisor}" RegimenFiscal="626"/>
  <cfdi:Receptor Rfc="{rfc_receptor}" Nombre="EMPRESA DEL GRUPO"/>
  <cfdi:Impuestos TotalImpuestosTrasladados="16.00"/>
  <cfdi:Complemento>
    <tfd:TimbreFiscalDigital Version="1.1" UUID="{uuid.lower()}"
        FechaTimbrado="2026-11-03T10:05:00"/>
  </cfdi:Complemento>
</cfdi:Comprobante>
""".encode()
