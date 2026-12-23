"""Guía local del sello: `uv run python -m cfdi <carpeta>` lee cada XML de la carpeta y dice, por
archivo, «pasa» o por qué no entraría a la app (`cfdi.lector` y luego `cfdi.sello`). No copia,
no sube ni cambia nada, y no usa la red: sirve para probar la verificación con facturas reales
sin que salgan del equipo. Sale con 1 si alguno no pasa.
"""

import sys
from pathlib import Path

from cfdi import lector, sello


def main(argv: list[str] | None = None) -> int:
    argumentos = sys.argv[1:] if argv is None else argv
    if len(argumentos) != 1 or not Path(argumentos[0]).is_dir():
        print("Uso: python -m cfdi <carpeta con los XML>", file=sys.stderr)
        return 2
    carpeta = Path(argumentos[0])
    todos_pasan = True
    for xml in sorted(p for p in carpeta.iterdir() if p.suffix.lower() == ".xml"):
        motivo = _por_que_no_pasa(xml.read_bytes())
        todos_pasan = todos_pasan and not motivo
        print(f"{xml.name}: {motivo or 'pasa'}")
    return 0 if todos_pasan else 1


def _por_que_no_pasa(contenido: bytes) -> str:
    """Por qué el XML no entraría a la app; "" si pasa."""
    try:
        lector.leer(contenido)
        sello.verificar(contenido)
    except lector.CfdiRechazado as rechazo:
        return str(rechazo)
    except sello.SelloInvalido as rechazo:
        return rechazo.motivo
    return ""


if __name__ == "__main__":
    sys.exit(main())
