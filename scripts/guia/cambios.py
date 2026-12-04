"""Qué cambió en la app desde la última vez que se actualizó la guía.

    python scripts/guia/cambios.py

Lee el commit de `ULTIMA_ACTUALIZACION` (se actualiza al publicar la guía) y resume, por app, lo
que tocó pantallas (plantillas, rutas, vistas, modelos), más lo que cambió en el glosario y los
ADR. Es el punto de partida: lo que no aparezca aquí no necesita captura nueva.
"""

import subprocess
from collections import defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
MARCA = Path(__file__).with_name("ULTIMA_ACTUALIZACION")
DE_INTERES = ("templates/", "urls.py", "views", "pantallas", "models.py", "static/css", "static/js")


def git(*argumentos: str) -> str:
    return subprocess.run(
        ["git", *argumentos], cwd=RAIZ, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def main() -> None:
    commit, *resto = MARCA.read_text(encoding="utf-8").split(maxsplit=1)
    print(f"Última actualización: {commit} {resto[0].strip() if resto else ''}\n")
    print("Commits desde entonces:")
    print(git("log", "--oneline", f"{commit}..HEAD") or "  (ninguno)")
    archivos = [a for a in git("diff", "--name-status", commit, "HEAD").splitlines() if a]
    por_app: dict[str, list[str]] = defaultdict(list)
    docs = []
    for linea in archivos:
        estado, ruta = linea.split("\t", 1)[0], linea.split("\t")[-1]
        partes = ruta.split("/")
        if partes[0] in ("docs", "CONTEXT.md") or ruta == "CONTEXT.md":
            if ruta.startswith("docs/adr") or ruta == "CONTEXT.md":
                docs.append(f"{estado} {ruta}")
            continue
        if "/tests/" in ruta:
            continue
        if len(partes) > 1 and any(marca in ruta for marca in DE_INTERES):
            por_app[partes[0]].append(f"{estado} {'/'.join(partes[1:])}")
    sucio = git("status", "--short", "--", "*/templates/*", "*/urls.py", "static").splitlines()
    print("\nApps con cambios que tocan pantallas:")
    for app, lista in sorted(por_app.items()):
        nuevas = sum(1 for x in lista if x.startswith("A") and "templates/" in x)
        print(f"- {app}: {len(lista)} archivos, {nuevas} plantillas nuevas")
        for item in lista[:60]:
            print(f"    {item}")
    if sucio:
        print("\nSin commit (trabajo en curso):")
        print("\n".join(f"    {s}" for s in sucio))
    if docs:
        print("\nGlosario y ADR:")
        print("\n".join(f"    {d}" for d in docs))


if __name__ == "__main__":
    main()
