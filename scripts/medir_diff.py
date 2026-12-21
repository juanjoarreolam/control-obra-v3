"""Mide un diff y decide cuántos revisores pide, para el workflow de revisión.

    python -I scripts/medir_diff.py origin/main origin/<rama> --tickets 159,160 --salida <carpeta>

Imprime en una línea un JSON con lo que cambió entre la base y la punta (`git diff base...punta`,
tres puntos: contra el merge-base): por carpeta de primer nivel (la «unidad»: una app, `templates`,
`tests`…) las líneas tocadas por clase de archivo, la carga de revisión, los riesgos que se ven en
las rutas y el plan: qué revisores lanzar. Con `--salida`, deja en esa carpeta `porciones.json`: a
cada revisor, los archivos o los tickets que le tocan. Es lo único que el workflow
`.claude/workflows/revision-por-tamano.js` lee del diff: las cifras y el reparto salen de aquí, no
de un agente que los copie. Los umbrales están en las constantes de abajo y en
`docs/agents/revision-por-tamano.md`.

La carga es lo que el revisor tiene que leer con atención: las líneas de código de producción
(Python, plantillas, CSS y JS) más una cuarta parte de las de las pruebas, que se leen más rápido.
Las migraciones, la documentación y lo generado (archivos minificados, `uv.lock`) no cuentan.
"""

import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

PESO_DE_LAS_PRUEBAS = 0.25
CLASES = ("py", "front", "test", "mig", "doc", "otro")
# Rutas cuyo cambio mueve quién puede qué o la guarda contra el doble envío.
RUTAS_DE_PERMISOS = {"cuentas/permisos.py", "cuentas/acciones.py", "obras/asignaciones.py"}
RUTAS_DE_DOBLE_ENVIO = {"cuentas/doble_envio.py"}

# El reparto de revisores. Calibrados el 19 dic 2026 con la carga de 30 PRs fusionadas: de 200 a
# 700 los arreglos chicos, de 1000 a 1800 las specs medianas, de 2800 a 8500 las grandes.
CARGA_SIN_REVISOR = 40  # hasta aquí y sin riesgo, el diff es de configuración o de documentos
CARGA_DE_UN_REVISOR = (
    700  # hasta aquí, sin riesgo y con pocos tickets, uno solo revisa los dos ejes
)
TICKETS_DE_UN_REVISOR = 3
CARGA_POR_REVISOR_DE_STANDARDS = 2500
TICKETS_POR_REVISOR_DE_SPEC = 5
TOPE_POR_EJE = 3  # seis revisores a la vez es lo que aguanta la máquina (16 núcleos, 32 GB)


def clasificar(ruta):
    """La clase de un archivo por su ruta: py, front, test, mig, doc u otro."""
    if re.search(r"(^|/)migrations/", ruta):
        return "mig"
    if ruta.startswith("docs/") or ruta.endswith(".md"):
        return "doc"
    if (
        re.search(r"(^|/)tests?/", ruta)
        or re.search(r"(^|/)test_[^/]*\.py$", ruta)
        or ruta.endswith("conftest.py")
    ):
        return "test"
    if ruta.endswith((".min.js", ".min.css")):
        return "otro"
    if ruta.endswith((".html", ".css", ".js")) or ruta.startswith(("templates/", "static/")):
        return "front"
    if ruta.endswith(".py"):
        return "py"
    return "otro"


def unidad_de(ruta):
    """La carpeta de primer nivel de una ruta; «(raíz)» para un archivo suelto."""
    return ruta.split("/", 1)[0] if "/" in ruta else "(raíz)"


def leer_numstat(salida):
    """Las filas (ruta, agregadas, quitadas) de `git diff --numstat -z`.

    Cada una va como `a<TAB>d<TAB>ruta<NUL>`; la de un renombrado, como
    `a<TAB>d<TAB><NUL>origen<NUL>destino<NUL>`. Un binario trae «-» y cuenta cero líneas.
    """
    partes = salida.split("\0")
    filas = []
    i = 0
    while i < len(partes):
        if not partes[i]:
            i += 1
            continue
        agregadas, quitadas, ruta = partes[i].split("\t", 2)
        if ruta:
            i += 1
        else:
            ruta = partes[i + 2]
            i += 3
        filas.append(
            (
                ruta,
                0 if agregadas == "-" else int(agregadas),
                0 if quitadas == "-" else int(quitadas),
            )
        )
    return filas


def carga_de(lineas):
    """La carga de revisión de un conteo de líneas por clase."""
    return round(lineas["py"] + lineas["front"] + PESO_DE_LAS_PRUEBAS * lineas["test"])


def resumir(filas, migraciones_de_datos=()):
    """El resumen de las filas de numstat.

    `migraciones_de_datos` son las migraciones con RunPython o RunSQL.
    """
    unidades = {}
    for ruta, agregadas, quitadas in filas:
        unidad = unidades.setdefault(
            unidad_de(ruta), {"unidad": unidad_de(ruta), "archivos": 0, **dict.fromkeys(CLASES, 0)}
        )
        unidad["archivos"] += 1
        unidad[clasificar(ruta)] += agregadas + quitadas
    for unidad in unidades.values():
        unidad["carga"] = carga_de(unidad)
    totales = {clase: sum(u[clase] for u in unidades.values()) for clase in CLASES}
    rutas = {ruta for ruta, _, _ in filas}
    riesgos = []
    if rutas & RUTAS_DE_PERMISOS:
        riesgos.append("permisos")
    if rutas & RUTAS_DE_DOBLE_ENVIO:
        riesgos.append("doble_envio")
    if migraciones_de_datos:
        riesgos.append("migracion_de_datos")
    return {
        "archivos": len(filas),
        "totales": totales,
        "carga": carga_de(totales),
        "unidades": sorted(unidades.values(), key=lambda u: (-u["carga"], u["unidad"])),
        "riesgos": riesgos,
    }


def _carga_del_archivo(ruta, lineas):
    clase = clasificar(ruta)
    if clase in ("py", "front"):
        return lineas
    return PESO_DE_LAS_PRUEBAS * lineas if clase == "test" else 0


def _clave_de_cercania(ruta):
    """Ordena los archivos por app y por nombre, sin el `test_` de las pruebas.

    `compras/ligar.py`, `compras/tests/test_ligar.py` y `templates/compras/ligar.html` comparten app
    y nombre, y se parten en el mismo renglón. Solo junta a los que se llaman igual: el resto queda
    en orden alfabético dentro de su app, que es un corte parejo pero no por función.
    """
    partes = ruta.split("/")
    app = partes[1] if partes[0] in ("templates", "static") and len(partes) > 2 else partes[0]
    nombre = re.sub(r"^test_", "", re.sub(r"\.[^.]+$", "", partes[-1]))
    return (app, nombre, ruta)


def repartir_archivos(detalle, partes):
    """Parte los archivos en `partes` tramos de carga parecida.

    No separa a los que se llaman igual: un módulo, su prueba y su plantilla con el mismo nombre van
    en el mismo tramo, y un archivo va en un solo tramo. Los que no pesan (migraciones, documentos,
    lo generado) van en el primero: el revisor de Standards los lee todos. Si hay menos funciones
    que `partes`, salen menos tramos.
    """
    funciones = {}
    livianos = []
    for d in sorted(detalle, key=lambda d: _clave_de_cercania(d["ruta"])):
        peso = _carga_del_archivo(d["ruta"], d["lineas"])
        if peso == 0:
            livianos.append(d["ruta"])
            continue
        app, nombre, _ = _clave_de_cercania(d["ruta"])
        funcion = funciones.setdefault((app, nombre), {"peso": 0.0, "rutas": []})
        funcion["peso"] += peso
        funcion["rutas"].append(d["ruta"])
    total = sum(f["peso"] for f in funciones.values()) or 1.0
    tramos = [[] for _ in range(partes)]
    acumulado = 0.0
    for funcion in funciones.values():
        # Cada función va al tramo donde cae la mitad de su peso: ninguno queda vacío mientras
        # haya funciones de sobra.
        tramo = min(int((acumulado + funcion["peso"] / 2) / total * partes), partes - 1)
        tramos[tramo].extend(funcion["rutas"])
        acumulado += funcion["peso"]
    tramos = [t for t in tramos if t]
    if not tramos:
        return [sorted(livianos)] if livianos else []
    tramos[0].extend(livianos)
    return [sorted(t) for t in tramos]


def repartir_tickets(tickets, partes):
    """Parte los tickets, en su orden, en `partes` grupos seguidos."""
    por_grupo = math.ceil(len(tickets) / partes)
    return [list(tickets[i : i + por_grupo]) for i in range(0, len(tickets), por_grupo)]


def _id(eje, numero, de):
    return eje if de == 1 else f"{eje}{numero}"


def planear(resumen, detalle, tickets=(), esfuerzo_alto=False):
    """Qué revisores lanzar: cuántos, de qué eje y con qué parte del diff o de los tickets.

    Sin riesgo y con poca carga, nadie o uno solo (los dos ejes juntos); con riesgo, nunca menos de
    uno por eje; y a partir de ahí un revisor más por cada tramo de carga (Standards) o de tickets
    (Spec), hasta `TOPE_POR_EJE` por eje. Sin tickets no hay eje Spec. `esfuerzo_alto` (algún ticket
    con `esfuerzo:opus-xhigh` o más) cuenta como riesgo solo si el diff pasa de `CARGA_SIN_REVISOR`.
    """
    carga = resumen["carga"]
    tickets = list(tickets)
    riesgos = list(resumen["riesgos"])
    if esfuerzo_alto and carga > CARGA_SIN_REVISOR:
        # Una etiqueta de esfuerzo no vuelve revisable un diff sin código: solo suma si hay qué leer
        riesgos.append("esfuerzo_alto")
    plan = {"carga": carga, "riesgos": riesgos, "tickets": len(tickets)}
    if carga <= CARGA_SIN_REVISOR and not riesgos:
        return {**plan, "revisores": [], "motivo": f"carga {carga}: no hay código que revisar"}
    if carga <= CARGA_DE_UN_REVISOR and not riesgos and len(tickets) <= TICKETS_DE_UN_REVISOR:
        eje = "ambos" if tickets else "standards"
        revisor = {"id": eje, "eje": eje, "archivos": None, "tickets": tickets}
        return {**plan, "revisores": [revisor], "motivo": f"carga {carga}, sin riesgo: uno solo"}
    de_standards = min(max(math.ceil(carga / CARGA_POR_REVISOR_DE_STANDARDS), 1), TOPE_POR_EJE)
    de_spec = (
        min(max(math.ceil(len(tickets) / TICKETS_POR_REVISOR_DE_SPEC), 1), TOPE_POR_EJE)
        if tickets
        else 0
    )
    revisores = []
    tramos = repartir_archivos(detalle, de_standards) if de_standards > 1 else [None]
    de_standards = len(tramos)
    for numero, archivos in enumerate(tramos, 1):
        revisores.append(
            {"id": _id("standards", numero, de_standards), "eje": "standards", "archivos": archivos}
        )
    grupos = repartir_tickets(tickets, de_spec) if de_spec else []
    de_spec = len(grupos)
    for numero, grupo in enumerate(grupos, 1):
        revisores.append(
            {"id": _id("spec", numero, de_spec), "eje": "spec", "archivos": None, "tickets": grupo}
        )
    motivo = (
        f"carga {carga}: {de_standards} de Standards; {len(tickets)} tickets: {de_spec} de Spec"
    )
    if riesgos:
        motivo += f"; riesgo ({', '.join(riesgos)}): nunca menos de uno por eje"
    return {**plan, "revisores": revisores, "motivo": motivo}


def _git(raiz, *args):
    return subprocess.run(
        ["git", "-C", raiz, *args], capture_output=True, text=True, encoding="utf-8", check=False
    )


def medir(base, punta, raiz="."):
    """Mide `base...punta` en el repo de `raiz`; falla si una referencia no existe.

    Devuelve el resumen y, en `detalle`, las líneas tocadas por archivo.
    """
    for referencia in (base, punta):
        if _git(raiz, "rev-parse", "--verify", "--quiet", f"{referencia}^{{commit}}").returncode:
            raise SystemExit(f"No existe la referencia {referencia}")
    diff = _git(raiz, "diff", "--numstat", "-z", f"{base}...{punta}")
    if diff.returncode:
        raise SystemExit(diff.stderr.strip() or "git diff falló")
    filas = leer_numstat(diff.stdout)
    de_datos = []
    for ruta, _, _ in filas:
        if clasificar(ruta) != "mig":
            continue
        contenido = _git(raiz, "show", f"{punta}:{ruta}")
        if contenido.returncode == 0 and re.search(r"RunPython|RunSQL", contenido.stdout):
            de_datos.append(ruta)
    resumen = resumir(filas, de_datos)
    resumen["base"] = base
    resumen["punta"] = punta
    resumen["merge_base"] = _git(raiz, "merge-base", base, punta).stdout.strip()
    resumen["base_sha"] = _git(raiz, "rev-parse", f"{base}^{{commit}}").stdout.strip()
    resumen["punta_sha"] = _git(raiz, "rev-parse", f"{punta}^{{commit}}").stdout.strip()
    resumen["migraciones_de_datos"] = de_datos
    resumen["detalle"] = [
        {"ruta": ruta, "lineas": agregadas + quitadas} for ruta, agregadas, quitadas in filas
    ]
    return resumen


def _para_imprimir(plan):
    """El plan sin las listas de archivos: eso queda en `porciones.json`."""
    revisores = []
    for r in plan["revisores"]:
        corto = {k: v for k, v in r.items() if k != "archivos"}
        corto["archivos"] = None if r["archivos"] is None else len(r["archivos"])
        revisores.append(corto)
    return {**plan, "revisores": revisores}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "base", help="la rama o el commit contra el que se compara, p. ej. origin/main"
    )
    parser.add_argument("punta", help="la rama o el commit que se revisa")
    parser.add_argument("--raiz", default=".", help="el repo (por omisión, el directorio actual)")
    parser.add_argument(
        "--tickets", default="", help="los números de los tickets, separados por comas"
    )
    parser.add_argument(
        "--esfuerzo-alto", action="store_true", help="algún ticket lleva esfuerzo:opus-xhigh o más"
    )
    parser.add_argument("--salida", help="la carpeta donde dejar porciones.json")
    args = parser.parse_args(argv)
    tickets = [int(t.strip().lstrip("#")) for t in args.tickets.split(",") if t.strip()]
    medicion = medir(args.base, args.punta, args.raiz)
    detalle = medicion.pop("detalle")
    plan = planear(medicion, detalle, tickets, args.esfuerzo_alto)
    if args.salida:
        carpeta = Path(args.salida)
        carpeta.mkdir(parents=True, exist_ok=True)
        porciones = {"base": args.base, "punta": args.punta, "revisores": plan["revisores"]}
        (carpeta / "porciones.json").write_text(
            json.dumps(porciones, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    sys.stdout.reconfigure(encoding="utf-8")
    salida = {**medicion, "plan": _para_imprimir(plan)}
    print(json.dumps(salida, ensure_ascii=False, separators=(",", ":")))


if __name__ == "__main__":
    main()
