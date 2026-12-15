"""«Revisar la instalación»: dice, sin descargar nada del SAT ni subir nada a la app, si la cuenta
del script tiene lo que la tarea de madrugada necesita. Lo corre el asistente de instalación al
terminar y, después, el administrador cuando quiera, en la cuenta del script:

    uv run python -m sat revisar <ruta de la configuración>

Dice qué empresas hay en la configuración y, de cada una, hasta cuándo vale su e.firma y si su
contraseña guardada la abre; si el token de la app está guardado, si la app, por https, responde y
lo acepta y, por los RFC de las empresas que la app le contesta, si cada una de la configuración
está dada de alta en la app. Lo que falte lo nombra, y entonces la revisión no está completa.

Recibe la e.firma, el SAT, la app y el reloj por interfaces, como la corrida: abrir la e.firma con
su contraseña no toca la red, y a la app solo le toca la entrada del script sin archivos.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from sat import configuracion
from sat.configuracion import Empresa
from sat.descarga import POR_VENCER, Credenciales, FallaDelSat, Reloj, Sat
from sat.subida import AppSinRespuesta, LoQueContesta, TokenRechazado


class AppQueSePrueba(Protocol):
    def tiene_token(self) -> bool:
        """Si el token de la app está guardado en el Administrador de credenciales."""

    def probar(self) -> LoQueContesta:
        """Toca la entrada del script sin subir nada, con el token si lo hay: lo que la app le
        contesta al script, del que la revisión lee solo los RFC de las empresas.
        `AppSinRespuesta` si la app no contesta; `TokenRechazado` si contesta, pero no acepta el
        token o no lo hay."""


@dataclass(frozen=True)
class Renglon:
    de: str  # de qué es: una empresa por su clave, el token o la app
    texto: str
    falta: bool = False


@dataclass(frozen=True)
class Revision:
    renglones: tuple[Renglon, ...]

    @property
    def completa(self) -> bool:
        return not any(renglon.falta for renglon in self.renglones)

    def texto(self, ruta: Path) -> str:
        """Para la pantalla: un renglón por lo revisado, marcado si falta, y en qué quedó. Las
        marcas van en ASCII: la salida puede ir a un archivo en Windows-1252."""
        renglones = [
            f"  {'[FALTA]' if r.falta else '[ok]   '} {r.de}: {r.texto}" for r in self.renglones
        ]
        final = (
            "Todo en orden: la tarea de madrugada tiene lo que necesita."
            if self.completa
            else "Falta algo: corrígelo y vuelve a correr la revisión."
        )
        return "\n".join(
            [f"Revisión de la instalación, con la configuración de {ruta}:", *renglones, final]
        )


def revisar(
    ruta: Path,
    *,
    credenciales: Credenciales,
    sat: Sat,
    abrir_app: Callable[[str], AppQueSePrueba],
    reloj: Reloj,
) -> Revision:
    """Lo que la tarea de madrugada necesita, en orden: la configuración en `ruta`, sus empresas,
    la e.firma de cada una, el token y la app. Si la configuración no se lee, no revisa más."""
    try:
        leida = configuracion.leer(ruta)
    except (OSError, ValueError, KeyError) as error:  # ValueError: TOML o UTF-8 inválidos
        return Revision((Renglon("Configuración", _no_se_lee(ruta, error), falta=True),))
    if leida.empresas:
        renglones = [Renglon("Empresas", f"{_lista([e.clave for e in leida.empresas])}.")]
    else:
        renglones = [Renglon("Empresas", "ninguna en la configuración.", falta=True)]
    for empresa in leida.empresas:
        renglones.append(_la_efirma(empresa, credenciales, sat, reloj.ahora()))
    renglones.extend(_la_app(abrir_app(leida.app), leida.app, leida.empresas))
    return Revision(tuple(renglones))


def _no_se_lee(ruta: Path, error: Exception) -> str:
    if isinstance(error, FileNotFoundError):
        return f"no está en {ruta}."
    if isinstance(error, OSError):
        return f"no se abre ({type(error).__name__})."
    if isinstance(error, KeyError):
        return f"le falta «{error.args[0]}»."
    return f"no es TOML válido: {error}."


def _la_efirma(empresa: Empresa, credenciales: Credenciales, sat: Sat, ahora: datetime) -> Renglon:
    """Hasta cuándo vale la e.firma de la empresa y si su contraseña guardada la abre; como en la
    corrida, la vencida ni se abre."""
    try:
        efirma = credenciales.efirma(empresa)
        if efirma.vence <= ahora:
            return Renglon(
                empresa.clave,
                f"la e.firma venció el {efirma.vence:%Y-%m-%d %H:%M}: renuévala.",
                falta=True,
            )
        sat.abrir(empresa.rfc, efirma)
    except FallaDelSat as falla:  # sin contraseña, sin .cer o .key, o la contraseña no lo abre
        return Renglon(empresa.clave, f"la e.firma no sirve: {falla}.", falta=True)
    dias = (efirma.vence.date() - ahora.date()).days
    if dias <= POR_VENCER:
        return Renglon(
            empresa.clave,
            f"la e.firma vence el {efirma.vence:%Y-%m-%d}, en {dias} "
            f"{'día' if dias == 1 else 'días'}: renuévala pronto. Su contraseña guardada la abre.",
        )
    return Renglon(
        empresa.clave,
        f"la e.firma vale hasta el {efirma.vence:%Y-%m-%d} y su contraseña guardada la abre.",
    )


_GENERA_OTRO = "en «Subir facturas» y guárdalo en esta cuenta."


def _la_app(
    app: AppQueSePrueba, direccion: str, empresas: tuple[Empresa, ...]
) -> tuple[Renglon, ...]:
    """Si el token está guardado, y si la app responde y lo acepta; si lo acepta, si cada empresa
    de la configuración es empresa de la app. Sin token, la app se toca igual, para saber si
    responde; sin https en su dirección, no se toca."""
    de = f"App ({direccion})"
    if app.tiene_token():
        token = Renglon("Token de la app", "guardado en el Administrador de credenciales.")
    else:
        token = Renglon(
            "Token de la app",
            f"no está guardado en el Administrador de credenciales: genéralo {_GENERA_OTRO}",
            falta=True,
        )
    if not configuracion.por_https(direccion):
        return token, Renglon(
            de, "la dirección debe empezar con https://: sin cifrar no se le manda el token.", True
        )
    try:
        en_la_app = app.probar().empresas
    except AppSinRespuesta as falla:
        return token, Renglon(de, f"no responde ({falla}).", falta=True)
    except TokenRechazado as rechazo:
        if token.falta:
            return token, Renglon(de, "responde.")
        return token, Renglon(
            de, f"responde, pero no acepta el token ({rechazo}): genera otro {_GENERA_OTRO}", True
        )
    acepta = Renglon(de, "responde y acepta el token.")
    if not empresas:  # ya falta: no hay qué comparar
        return token, acepta
    return token, acepta, _dadas_de_alta(empresas, en_la_app)


def _dadas_de_alta(empresas: tuple[Empresa, ...], en_la_app: frozenset[str]) -> Renglon:
    """Si el RFC de cada empresa de la configuración es el de una empresa de la app: si no, la
    app deja sus facturas por reintentar."""
    faltan = [e for e in empresas if e.rfc not in en_la_app]
    if not faltan:
        claves = _lista([e.clave for e in empresas])
        return Renglon(
            "Empresas en la app",
            f"{claves} {'está dada' if len(empresas) == 1 else 'están dadas'} de alta.",
        )
    nombradas = _lista([f"{e.clave} (RFC {e.rfc})" for e in faltan])
    una = len(faltan) == 1
    return Renglon(
        "Empresas en la app",
        f"{nombradas} {'no es empresa' if una else 'no son empresas'} de la app: "
        f"{'dala' if una else 'dalas'} de alta en Administración › Empresas; mientras, sus "
        "facturas quedan por reintentar.",
        falta=True,
    )


def _lista(nombres: list[str]) -> str:
    return nombres[0] if len(nombres) == 1 else f"{', '.join(nombres[:-1])} y {nombres[-1]}"
