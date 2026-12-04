"""La entrada por línea de comandos del script.

En la cuenta de Windows del script, la tarea de madrugada baja del SAT, sube a la app y deja el
estado para el aviso:

    uv run python -m sat descargar <ruta de la configuración>

En la misma cuenta, el asistente de instalación al terminar, o el administrador cuando quiera,
revisa sin descargar nada que la tarea tenga lo que necesita; termina con error si falta algo:

    uv run python -m sat revisar <ruta de la configuración>

En la sesión del administrador, la tarea de inicio de sesión lee ese estado y, si algo lo pide,
muestra un cuadro de mensaje:

    uv run python -m sat recordar <ruta del estado para el aviso>

Solo une el núcleo (`sat.corrida`, `sat.revision`, `sat.aviso`) con las implementaciones de
verdad (`sat.servicios`). Para «recordar» importa solo `sat.aviso`: su cuadro sale aunque lo demás
no importe en el clon del administrador (lo vigila `tests/test_recordar_sin_el_nucleo.py`).
"""

import argparse
import sys
from pathlib import Path

from sat import aviso


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m sat", description="El script que baja del SAT las facturas recibidas."
    )
    comandos = parser.add_subparsers(dest="comando", required=True)
    bajar = comandos.add_parser(
        "descargar",
        help="Baja del SAT las facturas recibidas por cada empresa, las sube a la app y deja el "
        "estado para el aviso.",
    )
    bajar.add_argument("configuracion", type=Path, help="El archivo TOML de la configuración.")
    revisar = comandos.add_parser(
        "revisar",
        help="Dice, sin descargar nada, qué empresas hay, hasta cuándo vale cada e.firma, si "
        "están guardadas las contraseñas y el token, y si la app responde; termina con error si "
        "falta algo.",
    )
    revisar.add_argument("configuracion", type=Path, help="El archivo TOML de la configuración.")
    recordar = comandos.add_parser(
        "recordar", help="Muestra un cuadro de mensaje si el estado para el aviso lo pide."
    )
    recordar.add_argument("estado", type=Path, help="El archivo del estado para el aviso.")
    opciones = parser.parse_args(argumentos)

    if opciones.comando == "recordar":
        aviso.recordar(opciones.estado, aviso.CuadroDeWindows())
        return 0

    from sat import configuracion, corrida, revision, servicios

    if opciones.comando == "revisar":
        revisada = revision.revisar(
            opciones.configuracion,
            credenciales=servicios.CredencialesDeWindows(),
            sat=servicios.SatDescargaMasiva(),
            abrir_app=servicios.AppPorHttp,
            reloj=servicios.RelojDeLaMaquina(),
        )
        print(revisada.texto(opciones.configuracion))
        return 0 if revisada.completa else 1
    leida = configuracion.leer(opciones.configuracion)
    corrida.correr(
        leida,
        sat=servicios.SatDescargaMasiva(),
        credenciales=servicios.CredencialesDeWindows(),
        app=servicios.AppPorHttp(leida.app),
        reloj=servicios.RelojDeLaMaquina(),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
