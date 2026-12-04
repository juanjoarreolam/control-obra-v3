"""Regenera la guía visual completa: base demo, capturas en paralelo, guía y fragmento del artifact.

    uv run python scripts/guia/regenerar.py                    # todo, desde cero
    uv run python scripts/guia/regenerar.py --sin-sembrar      # reutiliza la base ya sembrada
    uv run python scripts/guia/regenerar.py --solo programa,facturas --sin-sembrar
    uv run python scripts/guia/regenerar.py --paralelo 6       # más navegadores a la vez
    uv run python scripts/guia/regenerar.py --solo-base        # solo la base demo, sin capturas
    uv run python scripts/guia/regenerar.py --servir           # servidor con la base, para revisar

Lo que hace, en orden, y lo que tarda más o menos:

1. Recrea la base `co_guia_demo` (Docker), migra y siembra (`sembrar_demo.py`, ~1 min).
2. Levanta el servidor con DEBUG=1 (sirve los estáticos) y el reloj en el día de la guía
   (`servidor.py`), y espera a que responda.
3. Toma las capturas repartidas en varios procesos, cada uno con su índice parcial (~5 min en
   uno solo, mucho menos repartido), y junta los índices.
4. Arma la guía (`armar_guia.py`); si el HTML pasa del límite del artifact, baja la calidad JPEG
   y la rearma.
5. Escribe el fragmento del artifact en `docs/guia/artifact/Guia_Control_de_Obra.html`, listo
   para publicarlo con la herramienta Artifact sobre el mismo enlace.

Solo escribe en `docs/guia/` (ignorada por git) y en la base `co_guia_demo`. Necesita Docker con
la base y el S3 local arriba (README principal, «Fotos»).
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
GUIA = RAIZ / "docs" / "guia"
CAPTURAS = GUIA / "capturas"
CONTENEDOR_DB = "control-obra-v2-db"
LIMITE_DEL_ARTIFACT = 15_300_000  # bytes; el tope de la herramienta es 16 MB con su envoltura
TITULO = "Guía Control de Obra"

# Credenciales del S3 local de Docker (README principal): nunca las de R2.
S3_LOCAL = {
    "R2_ENDPOINT_URL": "http://127.0.0.1:8333",
    "R2_ACCESS_KEY_ID": "control-obra-local",
    "R2_SECRET_ACCESS_KEY": "control-obra-local-secreto",
    "R2_BUCKET": "control-obra",
}


def entorno(base_de_datos: str) -> dict:
    return {
        **os.environ,
        **S3_LOCAL,
        "POSTGRES_DB": base_de_datos,
        "DEBUG": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    }


def paso(texto: str) -> float:
    print(f"\n== {texto}", flush=True)
    return time.monotonic()


def terminado(inicio: float) -> None:
    print(f"   listo en {time.monotonic() - inicio:.0f} s", flush=True)


def correr(comando: list[str], env: dict, **opciones) -> subprocess.CompletedProcess:
    return subprocess.run(comando, cwd=RAIZ, env=env, check=True, **opciones)


def uv(*argumentos: str) -> list[str]:
    return [shutil.which("uv") or "uv", "run", *argumentos]


def sembrar(base_de_datos: str, env: dict) -> None:
    inicio = paso(f"Base {base_de_datos}: recrear, migrar y sembrar")
    docker = ["docker", "exec", CONTENEDOR_DB]
    subprocess.run(
        [*docker, "dropdb", "-U", "control_obra", "--if-exists", base_de_datos], check=True
    )
    subprocess.run([*docker, "createdb", "-U", "control_obra", base_de_datos], check=True)
    correr(uv("python", "manage.py", "migrate", "-v", "0"), env)
    correr(uv("python", "scripts/guia/sembrar_demo.py"), env)
    terminado(inicio)


def esperar_servidor(puerto: int, segundos: int = 90) -> None:
    url = f"http://127.0.0.1:{puerto}/static/css/app.css"
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        try:
            if urllib.request.urlopen(url, timeout=3).status == 200:
                return
        except OSError:
            time.sleep(1)
    raise SystemExit("El servidor no respondió: revisa que el puerto esté libre.")


def detener(proceso: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proceso.pid)], capture_output=True)
    else:
        proceso.terminate()


def repartir(flujos: dict[str, int], grupos: int) -> list[list[str]]:
    """Reparte los flujos entre `grupos` procesos para que cada uno tome casi lo mismo."""
    cubetas: list[tuple[int, list[str]]] = [(0, []) for _ in range(max(grupos, 1))]
    for flujo, peso in sorted(flujos.items(), key=lambda par: -par[1]):
        i = min(range(len(cubetas)), key=lambda k: cubetas[k][0])
        cubetas[i] = (cubetas[i][0] + peso, [*cubetas[i][1], flujo])
    return [lista for _, lista in cubetas if lista]


def capturar(env: dict, puerto: int, paralelo: int, solo: set[str]) -> None:
    inicio = paso(f"Capturas en {paralelo} procesos")
    base = [*uv("--with", "playwright", "--with", "pymupdf", "python"), "scripts/guia/capturas.py"]
    listado = correr([*base, "--listar"], env, capture_output=True, text=True).stdout
    flujos = json.loads(listado.strip().splitlines()[-1])
    if solo:
        flujos = {f: n for f, n in flujos.items() if f in solo}
    if not solo and CAPTURAS.exists():
        shutil.rmtree(CAPTURAS)
    CAPTURAS.mkdir(parents=True, exist_ok=True)

    grupos = repartir(flujos, paralelo)
    procesos = []
    for n, lista in enumerate(grupos):
        registro = (CAPTURAS / f"registro-g{n}.txt").open("w", encoding="utf-8")
        procesos.append(
            (
                n,
                lista,
                registro,
                subprocess.Popen(
                    [
                        *base,
                        "--url",
                        f"http://127.0.0.1:{puerto}",
                        "--solo",
                        ",".join(lista),
                        "--parcial",
                        f"g{n}",
                    ],
                    cwd=RAIZ,
                    env=env,
                    stdout=registro,
                    stderr=subprocess.STDOUT,
                ),
            )
        )
    fallas = []
    for n, lista, registro, proceso in procesos:
        codigo = proceso.wait()
        registro.close()
        print(f"   grupo {n} ({', '.join(lista)}): {'bien' if codigo == 0 else 'FALLÓ'}")
        if codigo:
            fallas.append(n)
    if fallas:
        for n in fallas:
            print((CAPTURAS / f"registro-g{n}.txt").read_text(encoding="utf-8")[-1500:])
        raise SystemExit("Fallaron las capturas: revisa los registros de arriba.")
    errores = [
        linea
        for archivo in CAPTURAS.glob("registro-g*.txt")
        for linea in archivo.read_text(encoding="utf-8").splitlines()
        if linea.strip().startswith("!")
    ]
    for linea in errores:
        print("  ", linea.strip())
    if errores:
        print(f"   ATENCIÓN: {len(errores)} pantallas respondieron con error HTTP.")
    unir_indices(solo)
    terminado(inicio)


def unir_indices(solo: set[str]) -> None:
    general = CAPTURAS / "indice.json"
    indice = []
    if solo and general.exists():
        indice = [
            i for i in json.loads(general.read_text(encoding="utf-8")) if i["flujo"] not in solo
        ]
    for parcial in sorted(CAPTURAS.glob("indice-g*.json")):
        indice += json.loads(parcial.read_text(encoding="utf-8"))
        parcial.unlink()
    general.write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"   {sum(len(i['archivos']) for i in indice)} capturas en el índice")


def armar() -> Path:
    inicio = paso("Guía interactiva")
    html = GUIA / "Guia_Control_de_Obra.html"
    calidad = int(os.environ.get("GUIA_CALIDAD_JPEG", "70"))
    while True:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "GUIA_CALIDAD_JPEG": str(calidad)}
        correr(uv("python", "scripts/guia/armar_guia.py"), env)
        fragmento = escribir_fragmento(html)
        peso = fragmento.stat().st_size
        print(f"   calidad JPEG {calidad}: fragmento de {peso / 1e6:.1f} MB")
        if peso <= LIMITE_DEL_ARTIFACT or calidad <= 52:
            break
        calidad -= 6
    if peso > LIMITE_DEL_ARTIFACT:
        print("   ATENCIÓN: sigue pasando del límite del artifact; quita capturas de celular.")
    terminado(inicio)
    return fragmento


def escribir_fragmento(html: Path) -> Path:
    """El HTML de la guía como lo espera el artifact: título, meta y el contenido sin
    `<html>`, `<head>` ni `<body>`, porque la herramienta los pone."""
    s = html.read_text(encoding="utf-8")
    estilo = s[s.index("<style>") : s.index("</style>") + len("</style>")]
    cuerpo = s[s.index("<body>") + 6 : s.index("</body>")]
    destino = GUIA / "artifact" / html.name
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(
        f'<title>{TITULO}</title>\n<meta name="claude:viewport-fit-sides" content="cover">\n'
        f"{estilo}\n{cuerpo}\n",
        encoding="utf-8",
        newline="\n",
    )
    return destino


def main() -> None:
    argumentos = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    argumentos.add_argument("--base", default="co_guia_demo", help="debe terminar en «demo»")
    argumentos.add_argument("--puerto", type=int, default=8000)
    argumentos.add_argument("--paralelo", type=int, default=4, help="procesos de capturas")
    argumentos.add_argument("--solo", default="", help="flujos a recapturar, separados por coma")
    argumentos.add_argument(
        "--servir",
        action="store_true",
        help="solo levanta el servidor con la base demo y espera (para textos.py y revisiones)",
    )
    argumentos.add_argument(
        "--solo-base", action="store_true", help="solo recrea y siembra la base (~1 min)"
    )
    argumentos.add_argument("--sin-sembrar", action="store_true")
    argumentos.add_argument(
        "--sin-capturas",
        action="store_true",
        help="no toma capturas; con --sin-sembrar, solo rearma la guía",
    )
    a = argumentos.parse_args()
    if not a.base.endswith("demo"):
        sys.exit("La base de la guía tiene que terminar en «demo»: no toco otra.")
    env = entorno(a.base)
    solo = {f for f in a.solo.split(",") if f}

    if a.servir:
        servidor = subprocess.Popen(
            uv("python", "scripts/guia/servidor.py", f"127.0.0.1:{a.puerto}"),
            cwd=RAIZ,
            env=env,
        )
        try:
            esperar_servidor(a.puerto)
            print(
                f"Servidor en http://127.0.0.1:{a.puerto} con la base {a.base}. Ctrl+C para parar."
            )
            servidor.wait()
        finally:
            detener(servidor)
        return
    if not a.sin_sembrar:
        sembrar(a.base, env)
    if a.solo_base:
        return
    if not a.sin_capturas:
        servidor = subprocess.Popen(
            uv("python", "scripts/guia/servidor.py", f"127.0.0.1:{a.puerto}"),
            cwd=RAIZ,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            esperar_servidor(a.puerto)
            capturar(env, a.puerto, a.paralelo, solo)
        finally:
            detener(servidor)
    fragmento = armar()
    print(f"\nListo. Fragmento para publicar: {fragmento}")


if __name__ == "__main__":
    main()
