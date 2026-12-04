"""La configuración del script: la carpeta donde trabaja, la dirección de la app, dónde deja el
estado para el aviso y, por empresa, su clave, su RFC, los archivos de su e.firma y la fecha de
arranque.

Vive en un archivo TOML en el perfil de la cuenta del script; una ruta relativa se toma desde la
carpeta de ese archivo:

    carpeta = "trabajo"
    app = "https://obra.example.com"
    aviso = "C:/ProgramData/control-obra-sat/estado.json"

    [[empresas]]
    clave = "CIMA"
    rfc = "CIM150311QX2"
    cer = "efirmas/CIMA.cer"
    key = "efirmas/CIMA.key"
    arranque = 2026-10-01
"""

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path


@dataclass(frozen=True)
class Empresa:
    clave: str  # con la que se nombra en el registro y en el estado
    rfc: str  # en mayúsculas y sin espacios
    cer: Path
    key: Path
    arranque: date  # el inicio de la primera ventana


@dataclass(frozen=True)
class Configuracion:
    # El estado de las solicitudes, el registro de corridas, el archivo de XML y lo que la app ya
    # contestó.
    carpeta: Path
    app: str  # su dirección, con https (`por_https`)
    # El estado para el aviso: en una carpeta que la cuenta del administrador lee y solo la del
    # script escribe.
    aviso: Path
    empresas: tuple[Empresa, ...]


def por_https(direccion: str) -> bool:
    """¿La dirección de la app va por HTTPS? Por otra vía el token viajaría sin cifrar: el script
    no se lo manda, y «revisar la instalación» lo nombra como falta."""
    return direccion.lower().startswith("https://")


def _limpio(rfc: str) -> str:
    """En mayúsculas y sin espacios, como lo guarda la app (`compras.rfc.limpio`): así se compara
    con sus empresas y así se busca en el SAT."""
    return "".join(rfc.split()).upper()


def leer(ruta: Path) -> Configuracion:
    datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    base = ruta.parent
    return Configuracion(
        carpeta=base / datos["carpeta"],
        app=datos["app"],
        aviso=base / datos["aviso"],
        empresas=tuple(
            Empresa(
                clave=empresa["clave"],
                rfc=_limpio(empresa["rfc"]),
                cer=base / empresa["cer"],
                key=base / empresa["key"],
                arranque=empresa["arranque"],
            )
            for empresa in datos["empresas"]
        ),
    )
