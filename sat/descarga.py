"""Baja del SAT las facturas recibidas por cada empresa, con el servicio de descarga masiva.

Por empresa, una sola solicitud de recibidos vigentes en XML por corrida, desde el fin de la última
ventana descargada menos 5 días (la primera, desde el arranque de la configuración) hasta las 00:00
del día de la corrida. La ventana de una empresa avanza cuando su solicitud se recoge, aunque el
SAT no tenga facturas en ella («sin información»).

Cuando el SAT falla, la corrida no se detiene; cada empresa por su lado:

- si el SAT no contesta, cada llamada se reintenta al minuto, a los 5 y a los 15; si ni así, la
  empresa se deja hasta la corrida siguiente, con su ventana donde estaba. La solicitud que no
  regresa a tiempo no se reintenta: el SAT pudo registrarla, y repetirla gasta del límite de
  solicitudes idénticas; la noche cuenta como falla y la siguiente pide otra ventana. La descarga
  de un paquete que no termina en su tope, que es propio (`sat.servicios`), tampoco: el SAT pudo
  contarla, y deja bajar cada paquete 2 veces; la empresa se deja hasta la corrida siguiente, con
  su solicitud pendiente. Los paquetes que ya guardó de una solicitud pendiente no se vuelven a
  bajar, y el registro anota cuánto tardó cada uno;
- una solicitud rechazada, vencida o con el paquete perdido se vuelve a pedir una vez, con el
  inicio un segundo después; si también se pierde, se reporta. Si la ventana nueva de esa noche
  ya la cubre, no se vuelve a pedir: así la empresa pide una sola esa noche;
- con la e.firma vencida, revocada o con la contraseña mala no se reintenta y se reporta; la que
  vence en 30 días o menos también se reporta, y se usa.

En la carpeta de la configuración deja:

- `solicitudes.json`: por clave de empresa, hasta dónde descargó y las solicitudes pendientes,
  cada una con los paquetes que ya guardó;
- `registro.txt`: lo que cada corrida pidió, recogió y guardó por empresa, sin contraseñas (y,
  en la misma sección, lo que la subida envió a la app: `sat.subida`);
- `archivo/<UUID>.xml`: cada XML una sola vez, con el UUID de su timbre por nombre.
"""

import io
import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Protocol

from cfdi.lector import CfdiRechazado, leer
from sat import en_disco
from sat.configuracion import Configuracion, Empresa

TRASLAPE = timedelta(days=5)  # cubre las facturas fechadas antes de timbrarse
CADA = timedelta(minutes=5)  # entre una verificación y la siguiente
HASTA = timedelta(minutes=30)  # lo que una corrida espera al SAT
# Si el SAT no contesta, lo que se espera antes de cada reintento: al minuto, a los 5 y a los 15.
REINTENTOS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
POR_VENCER = 30  # días: una e.firma que vence en estos o menos se reporta


class FallaDelSat(Exception):
    """El SAT no aceptó lo que se le pidió; el mensaje lo dice. Sola, se reporta tal cual y la
    empresa se deja hasta la corrida siguiente; sus subclases se atienden aparte."""


class SatSinRespuesta(FallaDelSat):
    """Una falla de conexión o un error del servicio: puede pasar con solo volver a intentar."""


class SatNoContestoATiempo(SatSinRespuesta):
    """La llamada no regresó en el tope, de `segundos`: al SAT pudo llegarle, y quizá la atendió.
    Una solicitud o una descarga así no se reintenta esa noche (`_Corrida._al_sat`)."""

    def __init__(self, segundos: float):
        self.segundos = segundos
        super().__init__(f"no contestó en {segundos} segundos")


class SolicitudPerdida(FallaDelSat):
    """El SAT rechazó o dio por vencida una solicitud, o perdió su paquete: ya no se recoge."""


class EfirmaInservible(FallaDelSat):
    """La e.firma vencida, revocada, ilegible o con la contraseña mala: reintentar no la arregla."""


@dataclass(frozen=True)
class Efirma:
    cer: bytes
    key: bytes
    contrasena: str = field(repr=False)
    vence: datetime  # la del certificado, en la hora local de la máquina, como el reloj


@dataclass
class Reporte:
    """Lo que una corrida reporta de una empresa."""

    fallas: list[str] = field(default_factory=list)  # lo que no salió, en el orden en que pasó
    efirma_inservible: bool = False
    efirma_por_vencer: date | None = None  # el día que vence, si es en 30 días o menos
    recogidas: int = 0  # las solicitudes que recogió: con cada una, la ventana avanzó
    nuevos: int = 0  # los XML que guardó en el archivo y no estaban


@dataclass(frozen=True)
class Verificacion:
    terminada: bool
    paquetes: tuple[str, ...] = ()


class SesionDelSat(Protocol):
    """El servicio de descarga masiva, abierto con la e.firma de una empresa."""

    def solicitar_recibidos(self, inicio: datetime, fin: datetime) -> str:
        """Pide los CFDI recibidos vigentes, en XML, de la ventana; devuelve el id de la
        solicitud."""

    def verificar(self, id_solicitud: str) -> Verificacion: ...

    def descargar(self, id_paquete: str) -> bytes:
        """El ZIP del paquete."""


class Sat(Protocol):
    def abrir(self, rfc: str, efirma: Efirma) -> SesionDelSat: ...


class Credenciales(Protocol):
    def efirma(self, empresa: Empresa) -> Efirma: ...


class Reloj(Protocol):
    def ahora(self) -> datetime:
        """La hora local de la máquina, sin zona: la del centro del país, como la pide el SAT."""

    def esperar(self, tiempo: timedelta) -> None: ...


def descargar(
    configuracion: Configuracion,
    *,
    sat: Sat,
    credenciales: Credenciales,
    reloj: Reloj,
    registro: "Registro | None" = None,
) -> dict[str, Reporte]:
    """Por empresa, recoge las solicitudes pendientes y pide la ventana nueva; luego verifica
    cada 5 minutos hasta por 30. Lo que no esté listo queda pendiente para la corrida siguiente.
    Lo que pide, recoge y guarda queda en el registro de corridas: en `registro`, si la corrida
    hace algo más después y lo cierra ella, o en uno que abre y cierra. Una empresa que falla se
    deja hasta la corrida siguiente y las demás siguen.

    Devuelve lo que la corrida reporta de cada empresa, por su clave: sus fallas, si su e.firma
    ya no sirve o está por vencer, y cuánto recogió."""
    propio = registro is None
    if registro is None:
        registro = Registro(configuracion.carpeta / "registro.txt", reloj)
    corrida = _Corrida(configuracion.carpeta, reloj, registro)
    try:
        hoy = reloj.ahora().replace(hour=0, minute=0, second=0, microsecond=0)
        sesiones: dict[Empresa, SesionDelSat] = {}
        for empresa in configuracion.empresas:
            sesion = corrida.empezar(empresa, sat, credenciales, hasta=hoy)
            if sesion is not None:
                sesiones[empresa] = sesion
        limite = reloj.ahora() + HASTA
        while reloj.ahora() < limite and corrida.hay_pendientes(tuple(sesiones)):
            reloj.esperar(CADA)
            for empresa, sesion in list(sesiones.items()):
                if not corrida.seguir(empresa, sesion):
                    del sesiones[empresa]
        for empresa in configuracion.empresas:
            corrida.dejar_pendientes(empresa)
    finally:
        if propio:
            registro.cerrar()
    return corrida.reportes


class _Corrida:
    def __init__(self, carpeta: Path, reloj: Reloj, registro: "Registro"):
        self.estado = _Estado(carpeta / "solicitudes.json")
        self.archivo = carpeta / "archivo"
        self.registro = registro
        self.reloj = reloj
        self.reportes: dict[str, Reporte] = {}

    def empezar(
        self, empresa: Empresa, sat: Sat, credenciales: Credenciales, *, hasta: datetime
    ) -> SesionDelSat | None:
        """Abre el SAT con la e.firma de la empresa, recoge lo pendiente y pide la ventana nueva.
        Si falla, lo reporta y devuelve None: la empresa se deja hasta la corrida siguiente."""
        self.reportes[empresa.clave] = Reporte()
        try:
            efirma = credenciales.efirma(empresa)
            self._revisar_vencimiento(empresa, efirma)
            sesion = sat.abrir(empresa.rfc, efirma)
            perdidas = self._recoger(empresa, sesion)
            self.pedir(empresa, sesion, hasta=hasta)
            self._volver_a_pedir(empresa, sesion, perdidas)
        except Exception as falla:  # una empresa que falla no detiene a las demás
            self._fallo(empresa, falla)
            return None
        return sesion

    def seguir(self, empresa: Empresa, sesion: SesionDelSat) -> bool:
        """Recoge lo que ya esté listo. Si falla, lo reporta y devuelve False."""
        try:
            self._volver_a_pedir(empresa, sesion, self._recoger(empresa, sesion))
        except Exception as falla:  # una empresa que falla no detiene a las demás
            self._fallo(empresa, falla)
            return False
        return True

    def _revisar_vencimiento(self, empresa: Empresa, efirma: Efirma) -> None:
        """Una e.firma vencida ni se usa; una que vence en 30 días o menos se reporta."""
        ahora = self.reloj.ahora()
        if efirma.vence <= ahora:
            raise EfirmaInservible(f"venció el {efirma.vence:%Y-%m-%d %H:%M}")
        dias = (efirma.vence.date() - ahora.date()).days
        if dias <= POR_VENCER:
            self.reportes[empresa.clave].efirma_por_vencer = efirma.vence.date()
            self.registro.anotar(
                empresa,
                f"la e.firma vence el {efirma.vence:%Y-%m-%d}, en {_cuantos(dias, 'día', 'días')}.",
            )

    def _fallo(self, empresa: Empresa, falla: Exception) -> None:
        """Reporta la falla de la empresa: una del SAT con su texto; otra cosa (un paquete dañado,
        una respuesta que no se esperaba) con su tipo, y lo pendiente se queda pendiente."""
        if isinstance(falla, SatSinRespuesta):  # ya con sus reintentos
            texto = (
                f"el SAT no contestó ni tras {len(REINTENTOS)} reintentos ({falla}); "
                "la ventana no avanza."
            )
        elif isinstance(falla, EfirmaInservible):
            self.reportes[empresa.clave].efirma_inservible = True
            texto = f"la e.firma no sirve ({falla}); no se reintenta."
        elif isinstance(falla, FallaDelSat):
            texto = str(falla)
        else:
            texto = (
                f"falló algo que no se esperaba ({type(falla).__name__}: {falla}); se reintenta "
                "en la corrida siguiente."
            )
        self._reportar(empresa, texto)

    def _reportar(self, empresa: Empresa, falla: str) -> None:
        self.reportes[empresa.clave].fallas.append(falla)
        self.registro.anotar(empresa, falla)

    def _al_sat[T](
        self,
        empresa: Empresa,
        llamada: Callable[..., T],
        *argumentos,
        cortada: Callable[[SatNoContestoATiempo], str] | None = None,
    ) -> T:
        """Llama al SAT; si no contesta, reintenta al minuto, a los 5 y a los 15. Con `cortada`,
        la llamada que no regresa en su tope no se reintenta, en ningún intento: es la falla de
        la noche, con el texto que `cortada` da. Así van la solicitud (`_solicitud_cortada`) y la
        descarga de un paquete (`_descarga_cortada`), que al SAT pudieron llegarle. Sin conexión
        o con un error del servicio, la llamada no llegó, y se reintenta."""
        esperas = iter(REINTENTOS)
        while True:
            try:
                return llamada(*argumentos)
            except SatSinRespuesta as falla:
                if cortada is not None and isinstance(falla, SatNoContestoATiempo):
                    raise FallaDelSat(cortada(falla)) from falla
                espera = next(esperas, None)
                if espera is None:  # ya con sus 3 reintentos
                    raise
                minutos = _cuantos(int(espera.total_seconds()) // 60, "minuto", "minutos")
                self.registro.anotar(
                    empresa, f"el SAT no contestó ({falla}); reintenta en {minutos}."
                )
                self.reloj.esperar(espera)

    def _recoger(
        self, empresa: Empresa, sesion: SesionDelSat
    ) -> list[tuple["_Solicitud", SolicitudPerdida]]:
        """Descarga los paquetes de las solicitudes pendientes de la empresa que ya terminaron.
        Devuelve las que se perdieron, con lo que contestó el SAT, todavía pendientes: qué hacer
        con ellas se decide ya pedida la ventana nueva (`_volver_a_pedir`)."""
        perdidas = []
        for solicitud in self.estado.pendientes(empresa.clave):
            try:
                self._recoger_una(empresa, sesion, solicitud)
            except SolicitudPerdida as motivo:
                perdidas.append((solicitud, motivo))
        return perdidas

    def _recoger_una(self, empresa: Empresa, sesion: SesionDelSat, solicitud: "_Solicitud") -> None:
        verificacion = self._al_sat(empresa, sesion.verificar, solicitud.id)
        if not verificacion.terminada:
            return

        def bajar(paquete: str) -> tuple[bytes, int]:
            """El ZIP del paquete y cuántos segundos tardó, con el reloj de la corrida: sin las
            esperas de los reintentos."""
            antes = self.reloj.ahora()
            zip_ = sesion.descargar(paquete)
            return zip_, int((self.reloj.ahora() - antes).total_seconds())

        reporte = self.reportes[empresa.clave]
        nuevos = repetidos = 0
        for paquete in verificacion.paquetes:
            if paquete in solicitud.guardados:  # no gasta otra de sus 2 descargas
                continue
            zip_, segundos = self._al_sat(
                empresa, bajar, paquete, cortada=partial(_descarga_cortada, paquete)
            )
            self.registro.anotar(
                empresa,
                f"bajó el paquete {paquete} en {_cuantos(segundos, 'segundo', 'segundos')}.",
            )
            n, r = self._archivar(empresa, zip_)
            self.estado.paquete_guardado(empresa.clave, solicitud, paquete)
            nuevos, repetidos = nuevos + n, repetidos + r
            reporte.nuevos += n
        self.estado.recogida(empresa.clave, solicitud)
        reporte.recogidas += 1
        if not verificacion.paquetes:  # el SAT no tiene facturas en la ventana: vale igual
            self.registro.anotar(
                empresa, f"recogió la solicitud {solicitud.id}: sin información en la ventana."
            )
            return
        paquetes = _cuantos(len(verificacion.paquetes), "paquete", "paquetes")
        # Los XML que cuenta son los de los paquetes de esta corrida: dice cuántos ya tenía.
        antes = sum(paquete in solicitud.guardados for paquete in verificacion.paquetes)
        if antes:
            guardado = "guardado" if antes == 1 else "guardados"
            paquetes += f" ({antes} ya {guardado} en una corrida anterior)"
        texto = (
            f"recogió la solicitud {solicitud.id}, con {paquetes}: "
            f"guardó {_cuantos(nuevos, 'XML nuevo', 'XML nuevos')}"
        )
        if repetidos:
            ya = "ya estaba" if repetidos == 1 else "ya estaban"
            texto += f"; {repetidos} {ya} en el archivo"
        self.registro.anotar(empresa, f"{texto}.")

    def _volver_a_pedir(
        self,
        empresa: Empresa,
        sesion: SesionDelSat,
        perdidas: list[tuple["_Solicitud", SolicitudPerdida]],
    ) -> None:
        """Deja de esperar cada solicitud perdida. Si otra pendiente cubre su ventana (la nueva,
        recién pedida), no la vuelve a pedir: el SAT limita las solicitudes. Si no, pide otra vez
        su ventana, con el inicio un segundo después (el SAT limita las que llevan los mismos
        parámetros), una sola vez: si la que se volvió a pedir también se pierde, lo reporta y la
        ventana se queda donde estaba."""
        for perdida, motivo in perdidas:
            self.estado.descartada(empresa.clave, perdida)
            self._volver_a_pedir_una(empresa, sesion, perdida, motivo)

    def _volver_a_pedir_una(
        self,
        empresa: Empresa,
        sesion: SesionDelSat,
        perdida: "_Solicitud",
        motivo: SolicitudPerdida,
    ) -> None:
        cubre = next(
            (
                s
                for s in self.estado.pendientes(empresa.clave)
                if s.inicio <= perdida.inicio and perdida.fin <= s.fin
            ),
            None,
        )
        if cubre is not None:
            self.registro.anotar(
                empresa,
                f"la solicitud {perdida.id} se perdió ({motivo}); no se vuelve a pedir: la cubre "
                f"la solicitud {cubre.id}.",
            )
            return
        if perdida.repetida:
            self._reportar(
                empresa,
                f"la solicitud {perdida.id} se perdió otra vez ({motivo}); la ventana no avanza.",
            )
            return
        inicio = perdida.inicio + timedelta(seconds=1)
        otra = self._solicitar(empresa, sesion, inicio, perdida.fin, repetida=True)
        self.registro.anotar(
            empresa,
            f"la solicitud {perdida.id} se perdió ({motivo}); la pidió otra vez del "
            f"{inicio:%Y-%m-%d %H:%M:%S} al {perdida.fin:%Y-%m-%d %H:%M} (solicitud {otra.id}).",
        )

    def _archivar(self, empresa: Empresa, paquete: bytes) -> tuple[int, int]:
        """Guarda cada XML del paquete con el UUID de su timbre por nombre, si no estaba ya:
        cuántos nuevos y cuántos repetidos. Uno que el lector no lee se guarda con el nombre que
        trae en el paquete (el SAT los nombra por su UUID) y se anota."""
        nuevos = repetidos = 0
        with zipfile.ZipFile(io.BytesIO(paquete)) as zip_:
            for nombre in zip_.namelist():
                xml = zip_.read(nombre)
                try:
                    uuid = leer(xml).uuid
                except CfdiRechazado as rechazo:
                    uuid = Path(nombre).stem.upper()
                    self.registro.anotar(
                        empresa,
                        f"{nombre} no se lee como CFDI 4.0 ({rechazo}); se guardó con ese nombre.",
                    )
                destino = self.archivo / f"{uuid}.xml"
                if destino.exists():
                    repetidos += 1
                    continue
                en_disco.escribir(destino, xml)  # uno a medias nunca queda con su UUID por nombre
                nuevos += 1
        return nuevos, repetidos

    def pedir(self, empresa: Empresa, sesion: SesionDelSat, *, hasta: datetime) -> None:
        """Pide la ventana nueva: desde el fin de lo descargado menos el traslape (la primera vez,
        desde el arranque) hasta `hasta`. No la pide si la misma sigue pendiente: el SAT limita
        las solicitudes con los mismos parámetros."""
        descargada = self.estado.descargada_hasta(empresa.clave)
        if descargada is None:
            inicio = datetime.combine(empresa.arranque, datetime.min.time())
        else:
            inicio = descargada - TRASLAPE
        if inicio >= hasta:
            self.registro.anotar(
                empresa, f"nada que pedir todavía: la primera ventana empieza el {inicio:%Y-%m-%d}."
            )
            return
        pendientes = self.estado.pendientes(empresa.clave)
        if any((s.inicio, s.fin) == (inicio, hasta) for s in pendientes):
            return
        solicitud = self._solicitar(empresa, sesion, inicio, hasta)
        self.registro.anotar(
            empresa,
            f"pidió del {inicio:%Y-%m-%d %H:%M} al {hasta:%Y-%m-%d %H:%M} "
            f"(solicitud {solicitud.id}).",
        )

    def _solicitar(
        self,
        empresa: Empresa,
        sesion: SesionDelSat,
        inicio: datetime,
        fin: datetime,
        *,
        repetida: bool = False,
    ) -> "_Solicitud":
        id_ = self._al_sat(
            empresa, sesion.solicitar_recibidos, inicio, fin, cortada=_solicitud_cortada
        )
        solicitud = _Solicitud(id_, inicio, fin, repetida)
        self.estado.pedida(empresa.clave, solicitud)
        return solicitud

    def hay_pendientes(self, empresas: tuple[Empresa, ...]) -> bool:
        return any(self.estado.pendientes(empresa.clave) for empresa in empresas)

    def dejar_pendientes(self, empresa: Empresa) -> None:
        for solicitud in self.estado.pendientes(empresa.clave):
            self.registro.anotar(
                empresa,
                f"la solicitud {solicitud.id} sigue en proceso; la recoge la corrida siguiente.",
            )


class Registro:
    """El registro de corridas, en texto: una sección por corrida, un renglón por lo que pasa,
    con la hora y de quién es: la clave de la empresa o, lo de la subida, «app». Se escribe al
    momento, por si la corrida se corta."""

    def __init__(self, ruta: Path, reloj: Reloj):
        self._ruta = ruta
        self._reloj = reloj
        ahora = reloj.ahora()
        self._escribir(f"Corrida del {ahora:%Y-%m-%d} a las {ahora:%H:%M}")

    def anotar(self, empresa: Empresa, texto: str) -> None:
        self.anotar_de(empresa.clave, texto)

    def anotar_de(self, quien: str, texto: str) -> None:
        self._escribir(f"{self._reloj.ahora():%H:%M} {quien}: {texto}")

    def cerrar(self) -> None:
        self._escribir("")

    def _escribir(self, renglon: str) -> None:
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        with self._ruta.open("a", encoding="utf-8", newline="\n") as registro:
            registro.write(renglon + "\n")


def _solicitud_cortada(falla: SatNoContestoATiempo) -> str:
    """La solicitud que no regresó a tiempo: el SAT pudo registrarla, y pedirla otra vez con los
    mismos parámetros gasta del límite de solicitudes idénticas, que es de por vida. La noche
    siguiente pide otra ventana."""
    return (
        f"el SAT no contestó la solicitud a tiempo ({falla}); no se reintenta esta noche: pudo "
        "registrarla, y pedirla otra vez igual gasta del límite de solicitudes idénticas. La "
        "ventana no avanza."
    )


def _descarga_cortada(paquete: str, falla: SatNoContestoATiempo) -> str:
    """La descarga del paquete que no terminó en su tope: el SAT pudo contarla, y deja bajar
    cada paquete 2 veces. La noche siguiente lo intenta otra vez."""
    return (
        f"la descarga del paquete {paquete} no terminó en {falla.segundos} segundos, que es el "
        "tope del script y no una falla del SAT; no se reintenta esta noche: el SAT deja bajar "
        "cada paquete 2 veces. La ventana no avanza; la corrida siguiente lo intenta otra vez."
    )


def _cuantos(n: int, uno: str, varios: str) -> str:
    return f"{n} {uno if n == 1 else varios}"


@dataclass(frozen=True)
class _Solicitud:
    id: str
    inicio: datetime
    fin: datetime
    repetida: bool = False  # se pidió otra vez porque la primera se perdió
    guardados: tuple[str, ...] = ()  # sus paquetes que ya están en el archivo


class _Estado:
    """Lo que el script recuerda entre corridas, por empresa: hasta dónde ya descargó y las
    solicitudes que aún no recoge, con los paquetes que ya guardó de cada una. Se guarda en cuanto
    cambia."""

    def __init__(self, ruta: Path):
        self._ruta = ruta
        self._datos = en_disco.leer_json(ruta)

    def descargada_hasta(self, clave: str) -> datetime | None:
        hasta = self._de(clave).get("descargada_hasta")
        return datetime.fromisoformat(hasta) if hasta else None

    def pendientes(self, clave: str) -> list[_Solicitud]:
        return [
            _Solicitud(
                s["id"],
                datetime.fromisoformat(s["inicio"]),
                datetime.fromisoformat(s["fin"]),
                s["repetida"],
                tuple(s["guardados"]),
            )
            for s in self._de(clave).get("pendientes", [])
        ]

    def pedida(self, clave: str, solicitud: _Solicitud) -> None:
        self._de(clave).setdefault("pendientes", []).append(
            {
                "id": solicitud.id,
                "inicio": solicitud.inicio.isoformat(),
                "fin": solicitud.fin.isoformat(),
                "repetida": solicitud.repetida,
                "guardados": list(solicitud.guardados),
            }
        )
        self._guardar()

    def paquete_guardado(self, clave: str, solicitud: _Solicitud, paquete: str) -> None:
        """Anota que el paquete de esa solicitud ya está en el archivo: no se vuelve a bajar."""
        for pendiente in self._de(clave)["pendientes"]:
            if pendiente["id"] == solicitud.id:
                pendiente["guardados"].append(paquete)
        self._guardar()

    def recogida(self, clave: str, solicitud: _Solicitud) -> None:
        """La ventana avanza hasta el fin de la solicitud, si va más allá de lo descargado."""
        datos = self._de(clave)
        datos["pendientes"] = [s for s in datos["pendientes"] if s["id"] != solicitud.id]
        hasta = self.descargada_hasta(clave)
        if hasta is None or solicitud.fin > hasta:
            datos["descargada_hasta"] = solicitud.fin.isoformat()
        self._guardar()

    def descartada(self, clave: str, solicitud: _Solicitud) -> None:
        """Deja de esperar la solicitud sin avanzar la ventana."""
        datos = self._de(clave)
        datos["pendientes"] = [s for s in datos["pendientes"] if s["id"] != solicitud.id]
        self._guardar()

    def _de(self, clave: str) -> dict:
        return self._datos.setdefault(clave, {})

    def _guardar(self) -> None:
        en_disco.escribir(self._ruta, json.dumps(self._datos, indent=2).encode())
