"""El texto visible de cada pantalla de la guía, tal como lo ve cada usuario demo.

    uv run --with playwright python scripts/guia/textos.py programa,facturas [--limite 900]

Sirve para escribir los textos de la guía y revisar sus cifras sin abrir las imágenes: lee
`docs/guia/capturas/indice.json`, entra con el usuario de cada toma y imprime el texto del
`<main>`. Necesita la app corriendo con la base demo (`regenerar.py --servir`).
"""

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parents[2]
INDICE = RAIZ / "docs" / "guia" / "capturas" / "indice.json"
CONTRASENA = "demo-obra-2026"


def main() -> None:
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("flujos", help="flujos separados por coma, o «todos»")
    argumentos.add_argument("--limite", type=int, default=900, help="caracteres por pantalla")
    argumentos.add_argument("--url", default="http://127.0.0.1:8000")
    a = argumentos.parse_args()
    indice = json.loads(INDICE.read_text(encoding="utf-8"))
    flujos = {f for f in a.flujos.split(",") if f}
    with sync_playwright() as p:
        navegador = p.chromium.launch(channel="chromium", args=["--lang=es-MX"])
        contextos = {}
        for toma in indice:
            usuario = toma.get("usuario")
            if not usuario or ("todos" not in flujos and toma["flujo"] not in flujos):
                continue
            if "documento" in toma.get("dispositivos", []):
                continue  # un PDF: la URL descarga, no hay pantalla que leer
            if usuario not in contextos:
                contexto = navegador.new_context(
                    locale="es-MX", viewport={"width": 1440, "height": 900}
                )
                entrada = contexto.new_page()
                entrada.goto(f"{a.url}/entrar/")
                entrada.fill("#id_username", usuario)
                entrada.fill("#id_password", CONTRASENA)
                entrada.click("button[type=submit]")
                entrada.wait_for_load_state("networkidle")
                contextos[usuario] = contexto
            pagina = contextos[usuario].new_page()
            pagina.goto(a.url + toma["url"])
            pagina.wait_for_load_state("networkidle")
            for texto in toma.get("clics", []):
                objetivo = (
                    pagina.locator(texto[4:])
                    if texto.startswith("css=")
                    else pagina.get_by_text(texto)
                )
                objetivo.first.click()
            for selector, valor in toma.get("escribir", []):
                pagina.locator(selector).first.fill(valor)
            zona = pagina.locator("main")
            texto = zona.inner_text() if zona.count() else pagina.inner_text("body")
            texto = re.sub(r"\n\s*\n+", "\n", texto)
            print(f"=== {toma['flujo']}/{toma['clave']} ({usuario}) {toma['url']}")
            print(f"{texto[: a.limite]}\n")
            pagina.close()
        navegador.close()


if __name__ == "__main__":
    main()
