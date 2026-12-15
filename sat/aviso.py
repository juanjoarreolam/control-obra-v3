"""El estado para el aviso: lo único que cruza de la cuenta del script a la del administrador
(ADR 0025).

Un archivo JSON, en una carpeta que la cuenta del administrador lee y solo la del script escribe.
Trae la fecha de la última corrida y, por la clave de cada empresa y de la app, la de su última
descarga o subida, cuentas, fallas seguidas y mensajes. Las facturas que el script no envió porque
su empresa no está dada de alta en la app van como cuenta por reintentar en cada empresa, no como
mensaje de la app: así el cuadro nombra la empresa sin su RFC. Ningún RFC, UUID, importe ni nombre
de proveedor: las cuentas son de facturas, no de dinero, y de un mensaje del SAT o de la app se
tachan el RFC y el UUID que traiga. Lo que queda en resguardo (ADR 0033) no se menciona: ni cuenta
como por subir ni como falla.

Las fallas seguidas cuentan noches: dos corridas el mismo día con falla cuentan una.

«Recordar» corre en la sesión del administrador, desde su clon de trabajo y con `pythonw.exe`: si
algo no importa en ese clon, muere sin ventana ni traza. Por eso este módulo importa solo la
biblioteca estándar, y `sat.__main__` no importa nada más para «recordar»; el cuadro de Windows
también vive aquí (lo vigila `tests/test_recordar_sin_el_nucleo.py`).
"""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:  # solo para anotar: importarlos trae el resto del script
    from sat.configuracion import Configuracion
    from sat.descarga import Reporte
    from sat.subida import Entrega

NOCHES = 3  # las noches seguidas con falla, del SAT o de la app, que piden recordarlo
TITULO = "Revisa el script de facturas del SAT"

_RFC = re.compile(r"\b[A-ZÑ&]{3,4}\d{6}[A-Z\d]{3}\b", re.IGNORECASE)
# Sin borde de palabra al final: el id de un paquete es el de su solicitud más «_01», y «_» es
# carácter de palabra.
_UUID = re.compile(
    r"\b[\dA-F]{8}-[\dA-F]{4}-[\dA-F]{4}-[\dA-F]{4}-[\dA-F]{12}(?![\dA-F])", re.IGNORECASE
)


def escribir(
    configuracion: "Configuracion",
    corrida: datetime,
    reportes: "dict[str, Reporte]",
    entrega: "Entrega",
) -> None:
    """Deja el estado de la corrida que empezó en `corrida`, sobre el de la anterior."""
    from sat import en_disco  # aquí, y no arriba: «recordar» no lo usa

    ruta = configuracion.aviso
    anterior = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
    cuando = corrida.isoformat(timespec="minutes")
    previa = anterior.get("corrida")
    misma_noche = previa is not None and datetime.fromisoformat(previa).date() == corrida.date()
    empresas = {}
    for empresa in configuracion.empresas:
        clave = empresa.clave
        reporte = reportes[clave]
        antes = anterior.get("empresas", {}).get(clave, {})
        empresas[clave] = {
            "ultima_descarga": cuando if reporte.recogidas else antes.get("ultima_descarga"),
            "ultima_subida": cuando if entrega.entregadas[clave] else antes.get("ultima_subida"),
            "descargadas": reporte.nuevos,
            "entregadas": entrega.entregadas[clave],
            "por_subir": entrega.por_subir[clave],
            "por_reintentar": entrega.por_reintentar[clave],
            "fallas_seguidas": _seguidas(antes, bool(reporte.fallas), misma_noche),
            "efirma_inservible": reporte.efirma_inservible,
            "efirma_vence": (
                reporte.efirma_por_vencer.isoformat() if reporte.efirma_por_vencer else None
            ),
            "mensajes": [_sin_datos(falla) for falla in reporte.fallas],
        }
    antes = anterior.get("app", {})
    entregadas = sum(entrega.entregadas.values())
    estado = {
        "corrida": cuando,
        "empresas": empresas,
        "app": {
            "ultima_subida": cuando if entregadas else antes.get("ultima_subida"),
            "entregadas": entregadas,
            "por_subir": sum(entrega.por_subir.values()),
            # Las de ninguna empresa de la configuración: la suya se quitó de ella.
            "por_reintentar_sin_empresa": entrega.por_reintentar[None],
            # Lo que no se envió por una empresa sin alta también es falla de la noche (#480).
            "fallas_seguidas": _seguidas(
                antes, bool(entrega.fallas) or bool(entrega.por_reintentar), misma_noche
            ),
            "token_rechazado": entrega.token_rechazado,
            "mensajes": [_sin_datos(falla) for falla in entrega.fallas],
        },
    }
    # El aviso nunca lee un estado a medias.
    en_disco.escribir(ruta, json.dumps(estado, ensure_ascii=False, indent=2).encode())


class Cuadro(Protocol):
    """El cuadro de mensaje de Windows, en la sesión del administrador."""

    def mostrar(self, titulo: str, texto: str) -> None: ...


# Del cuadro de mensaje de Windows: con el ícono de advertencia, al frente de las demás ventanas.
_MB_ICONWARNING = 0x30
_MB_SETFOREGROUND = 0x10000
_MB_TOPMOST = 0x40000


class CuadroDeWindows:
    """El cuadro de mensaje de Windows, en la sesión de quien corre «recordar»; espera a que se
    cierre."""

    def mostrar(self, titulo: str, texto: str) -> None:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None, texto, titulo, _MB_ICONWARNING | _MB_SETFOREGROUND | _MB_TOPMOST
        )


def recordar(ruta: Path, cuadro: Cuadro) -> None:
    """Muestra un cuadro solo si hubo fallas en `NOCHES` noches seguidas (del SAT o de la app), la
    app rechazó el token, o una e.firma vence en 30 días o menos o ya no sirve; si no, nada.

    Un estado que no se lee (a medias, de otro formato, sin permiso) también lo muestra: callar
    sería no avisar nunca."""
    try:
        if not ruta.exists():  # el script todavía no corre
            return
        texto = _lo_que_avisa(json.loads(ruta.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        motivo = (
            f"le falta «{error.args[0]}»"
            if isinstance(error, KeyError)
            else f"{type(error).__name__}: {error}"
        )
        texto = (
            f"El estado para el aviso no se lee ({ruta}): {motivo}.\n\n"
            "Mientras no se lea, este cuadro no puede decir si el script falla. Si el clon del "
            "script y el tuyo no están en la misma versión de main, tráelos al día (README, "
            "«Script de facturas del SAT»)."
        )
    if texto:
        cuadro.mostrar(TITULO, texto)


def _lo_que_avisa(estado: dict) -> str | None:
    """El texto del cuadro, si el estado lo pide. KeyError, TypeError o AttributeError si no
    tiene el formato que escribe `escribir`."""
    renglones = []
    for clave, empresa in estado["empresas"].items():
        mensajes = " ".join(empresa["mensajes"])
        if empresa["efirma_inservible"]:
            renglones.append(f"{clave}: {mensajes}")
        elif empresa["fallas_seguidas"] >= NOCHES:
            renglones.append(
                f"{clave}: el SAT falló {empresa['fallas_seguidas']} noches seguidas. "
                f"Lo último: {mensajes}"
            )
        if empresa["efirma_vence"]:
            renglones.append(f"{clave}: la e.firma vence el {empresa['efirma_vence']}.")
    app = estado["app"]
    mensajes = " ".join(app["mensajes"])
    # Se arman en cada corrida, se digan o no: a un estado sin esas cuentas le falta una llave
    # desde la primera noche, como con cualquier otra.
    sin_alta = _sin_alta(estado["empresas"], app["por_reintentar_sin_empresa"])
    if app["token_rechazado"]:
        renglones.append(
            f"{mensajes[:1].upper()}{mensajes[1:]} Genera otro en «Subir facturas» y guárdalo en "
            "la cuenta del script."
        )
    elif app["fallas_seguidas"] >= NOCHES and mensajes:
        # Sin mensajes, lo único de la noche fue lo de por reintentar.
        renglones.append(
            f"La app falló {app['fallas_seguidas']} noches seguidas. Lo último: {mensajes}"
        )
    if app["fallas_seguidas"] >= NOCHES:
        renglones += sin_alta  # también con el token rechazado: son dos cosas que hacer
    if not renglones:
        return None
    corrida = datetime.fromisoformat(estado["corrida"])
    return f"Corrida del {corrida:%Y-%m-%d} a las {corrida:%H:%M}.\n\n" + "\n".join(renglones)


def _sin_alta(empresas: dict, sin_empresa: int) -> list[str]:
    """Un renglón por cada empresa con facturas por reintentar, que no se enviaron porque la app no
    la tiene dada de alta, y uno sin clave para las de ninguna empresa de la configuración."""
    renglones = []
    for clave, empresa in empresas.items():
        n = empresa["por_reintentar"]
        if n:
            renglones.append(
                f"{clave}: la app no recibió {_facturas(n)} {'suya' if n == 1 else 'suyas'} y "
                f"{_las(n)} dejó por reintentar. "
                f"{clave} no está dada de alta en la app, o su RFC ahí no coincide con el de la "
                "configuración del script: dala de alta en Administración › Empresas o corrige el "
                f"RFC, y {_entran(n)} en la corrida siguiente. "
                "Para confirmarlo, corre «Revisar la instalación» en la cuenta del script."
            )
    if sin_empresa:
        n = sin_empresa
        renglones.append(
            f"La app no recibió {_facturas(n)} de una empresa que ya no está en la configuración "
            f"del script y {_las(n)} dejó por reintentar. Si esa empresa sigue en el grupo, dala "
            f"de alta en Administración › Empresas y {_entran(n)} en la corrida siguiente."
        )
    return renglones


def _entran(n: int) -> str:
    return "entra sola" if n == 1 else "entran solas"


def _facturas(n: int) -> str:
    return f"{n} factura" if n == 1 else f"{n} facturas"


def _las(n: int) -> str:
    return "la" if n == 1 else "las"


def _seguidas(antes: dict, fallo: bool, misma_noche: bool) -> int:
    """Las noches seguidas con falla, hasta esta corrida."""
    if not fallo:
        return 0
    seguidas = antes.get("fallas_seguidas", 0)
    return seguidas if misma_noche and seguidas else seguidas + 1


def _sin_datos(mensaje: str) -> str:
    """El mensaje con el UUID y el RFC tachados; el UUID primero: su último tramo puede tener la
    forma de un RFC."""
    return _RFC.sub("[RFC]", _UUID.sub("[UUID]", mensaje))
