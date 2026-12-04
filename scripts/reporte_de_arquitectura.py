"""Arma el HTML de una revisión de arquitectura (la skill improve-codebase-architecture).

Lee un JSON con las tarjetas, los hallazgos con su efecto real, lo descartado y la
recomendación; revisa que cuadre y escribe un HTML autocontenido (Tailwind y Mermaid por CDN)
en la carpeta temporal del sistema, nunca en el repo. El proceso y la forma del JSON están en
docs/agents/revision-de-arquitectura.md.

    python scripts/reporte_de_arquitectura.py datos.json [--salida ruta.html] [--abrir]

Los campos de texto aceptan HTML en línea (<code>, <b>, <i>); los diagramas de cada tarjeta
(`antes.html`, `despues.html`) aceptan cualquier HTML, incluido <pre class="mermaid">.
"""

import argparse
import json
import re
import sys
import tempfile
import webbrowser
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

# Las secciones, en el orden del reporte: (nombre, qué cubre, punto, chip, borde del panel).
SECCIONES = {
    "operacion": (
        "Operación",
        "Alguien no puede terminar su trabajo o tiene que rodear la app.",
        "bg-red-600",
        "bg-red-100 text-red-800",
        "border-red-500",
    ),
    "rendimiento": (
        "Rendimiento",
        "Las cifras salen bien, pero la pantalla hace esperar. El costo se dedujo del código; "
        "no está medido.",
        "bg-orange-500",
        "bg-orange-100 text-orange-900",
        "border-orange-500",
    ),
    "cifras": (
        "Cifras",
        "Números que dirección lee y salen distintos o inflados, sin trabar a nadie.",
        "bg-violet-600",
        "bg-violet-100 text-violet-800",
        "border-violet-500",
    ),
    "orden": (
        "Orden",
        "Las cifras son las mismas; cambia el orden en que se leen.",
        "bg-sky-600",
        "bg-sky-100 text-sky-800",
        "border-sky-500",
    ),
    "rotulos": (
        "Rótulos y avisos",
        "Las cifras salen bien; el texto confunde o falta un aviso.",
        "bg-teal-600",
        "bg-teal-100 text-teal-800",
        "border-teal-500",
    ),
    "guardas": (
        "Guardas",
        "El código no lo impide, aunque ninguna pantalla lo ofrece.",
        "bg-zinc-600",
        "bg-zinc-200 text-zinc-800",
        "border-zinc-500",
    ),
    "profundidad": (
        "Profundidad",
        "Sin efecto en la operación hoy: valen por locality y leverage para lo que viene.",
        "bg-indigo-800",
        "bg-indigo-100 text-indigo-800",
        "border-indigo-600",
    ),
    "descartados": (
        "Descartados",
        "Lo que la verificación refutó, para que otra revisión no lo vuelva a sugerir.",
        "bg-stone-400",
        "bg-stone-200 text-stone-700",
        "border-stone-400",
    ),
}
# Las que llevan hallazgos; profundidad y descartados no.
DE_EFECTO = ["operacion", "rendimiento", "cifras", "orden", "rotulos", "guardas"]

FRECUENCIAS = {
    "cotidiano": "bg-amber-200 text-amber-950",
    "ocasional": "bg-amber-50 text-amber-800 border border-amber-200",
    "raro": "bg-stone-100 text-stone-600 border border-stone-200",
    "solo forjando": "bg-white text-stone-500 border border-dashed border-stone-300",
}
VEREDICTOS = {
    "confirmado": "bg-red-50 text-red-700 border border-red-200",
    "plausible": "bg-yellow-50 text-yellow-800 border border-yellow-200",
}
VERSION_DE_OPUS = "bg-fuchsia-50 text-fuchsia-800 border border-fuchsia-200"
PIDE_DECISION = "bg-yellow-200 text-yellow-950"
SIN_MEDIR = "bg-slate-100 text-slate-600 border border-slate-200"

FUERZAS = {
    "Fuerte": "bg-emerald-100 text-emerald-800",
    "Vale explorar": "bg-amber-100 text-amber-800",
    "Especulativo": "bg-slate-200 text-slate-700",
}
TONOS_DE_ETIQUETA = {
    "bug": "bg-red-100 text-red-700",
    "historia": "bg-indigo-50 text-indigo-700",
    "adr": "bg-amber-50 text-amber-800 border border-amber-200",
    "neutro": "bg-slate-100 text-slate-600",
}
TONOS_DE_NOTA = {
    "bug": "bg-red-50 border-red-200",
    "adr": "bg-amber-50 border-amber-200",
    "rendimiento": "bg-orange-50 border-orange-200 text-orange-950",
    "freno": "bg-slate-50 border-slate-200 text-slate-700",
}
TONOS_DE_PASO = {
    "operacion": "text-red-300",
    "rendimiento": "text-orange-300",
    "decision": "text-yellow-300",
    "profundidad": "text-emerald-300",
}

CABEZA = """<!doctype html>
<html lang="es">
  <head>
    <meta charset="utf-8" />
    <title>{titulo}</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script type="module">
      import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";
      mermaid.initialize({{
        startOnLoad: true,
        theme: "neutral",
        securityLevel: "loose",
        flowchart: {{ htmlLabels: true, curve: "basis" }},
        themeVariables: {{ fontSize: "12px" }},
      }});
    </script>
    <style>
      html {{ scroll-behavior: smooth; }}
      section[id^="s-"], article, [id^="h-"] {{ scroll-margin-top: 4.5rem; }}
      .lbl {{ font-size: 10px; text-transform: uppercase; letter-spacing: .08em; }}
      .mod {{ border: 1.5px solid #334155; border-radius: 6px; background: #fff; padding: 6px 8px; font-size: 11px; line-height: 1.3; }}
      .mod-deep {{ background: linear-gradient(135deg, #0f172a, #1e293b); color: #f8fafc; border: 3px solid #0f172a; border-radius: 8px; padding: 10px 12px; }}
      .mod-leak {{ border-color: #dc2626; background: #fef2f2; color: #991b1b; }}
      .mod-warn {{ border-color: #d97706; background: #fffbeb; color: #92400e; }}
      .mod-ok {{ border-color: #059669; background: #ecfdf5; color: #065f46; }}
      .mod-ghost {{ border-style: dashed; color: #64748b; background: #f8fafc; }}
      .int {{ background: rgba(255,255,255,.07); border: 1px dashed rgba(255,255,255,.35); color: #cbd5e1; border-radius: 4px; padding: 2px 6px; font-size: 10px; }}
      .iface {{ border-bottom: 1px solid rgba(255,255,255,.25); padding-bottom: 6px; margin-bottom: 8px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 10.5px; color: #e2e8f0; }}
      .arrow {{ color: #64748b; font-size: 14px; line-height: 1; text-align: center; }}
      .arrow-leak {{ color: #dc2626; }}
      .seam {{ border-top: 2px dashed #64748b; }}
      .band {{ border-left: 4px solid #94a3b8; background: #fff; border-radius: 4px; padding: 8px 10px; }}
      .diagram {{ min-height: 320px; }}
      .strike {{ text-decoration: line-through; opacity: .5; }}
      .mermaid {{ display: flex; justify-content: center; }}
      figure .mermaid svg {{ max-width: 100%; height: auto; }}
    </style>
  </head>
"""  # noqa: E501

LEYENDA_DE_DIAGRAMAS = """
              <span class="flex items-center gap-2"><span class="mod inline-block w-8 h-4 p-0"></span>module</span>
              <span class="flex items-center gap-2"><span class="inline-block w-10 seam"></span>seam</span>
              <span class="flex items-center gap-2"><span class="inline-block w-8 h-0.5 bg-red-600"></span><span class="text-red-600">→</span>fuga / regla copiada</span>
              <span class="flex items-center gap-2"><span class="mod-deep inline-block w-8 h-4 p-0"></span>deep module</span>
              <span class="flex items-center gap-2"><span class="mod mod-ghost inline-block w-8 h-4 p-0"></span>detrás de la interface</span>
              <span>flecha = «pregunta a»</span>"""  # noqa: E501


# ------------------------------------------------------------------ revisión del JSON


class _Balance(HTMLParser):
    """Cuenta etiquetas abiertas y cerradas de un fragmento."""

    VACIAS = frozenset({"br", "img", "hr", "input", "meta", "link", "wbr"})

    def __init__(self):
        super().__init__()
        self.pila: list[str] = []
        self.errores: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VACIAS:
            self.pila.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VACIAS:
            return
        if self.pila and self.pila[-1] == tag:
            self.pila.pop()
        else:
            self.errores.append(f"</{tag}> sin abrir (abierta: {self.pila[-1:] or 'nada'})")


def _desbalance(fragmento: str) -> list[str]:
    balance = _Balance()
    balance.feed(fragmento)
    balance.close()
    return balance.errores + [f"<{t}> sin cerrar" for t in balance.pila]


def revisar(datos: dict) -> list[str]:
    """Todo lo que no cuadra en `datos`; lista vacía si se puede armar el reporte."""
    errores: list[str] = []

    def exigir(objeto, campos, donde):
        for campo in campos:
            if not objeto.get(campo):
                errores.append(f"{donde}: falta «{campo}»")

    exigir(datos, ["titulo", "resumen", "tarjetas", "recomendacion"], "raíz")
    tarjetas = datos.get("tarjetas", [])
    hallazgos = datos.get("hallazgos", [])
    ids_de_tarjeta = [t.get("id", "") for t in tarjetas]
    for repetido in {i for i in ids_de_tarjeta if ids_de_tarjeta.count(i) > 1}:
        errores.append(f"tarjeta {repetido}: id repetido")
    for h in hallazgos:
        donde = f"hallazgo {h.get('id', '?')}"
        exigir(h, ["id", "seccion", "tarjeta", "corto", "titulo", "linea", "quien", "cuando",
                   "ve", "salida", "donde", "frecuencia", "veredicto"], donde)  # fmt: skip
        if h.get("seccion") not in DE_EFECTO:
            errores.append(
                f"{donde}: la sección «{h.get('seccion')}» no es de efecto ({DE_EFECTO})"
            )
        if h.get("tarjeta") not in ids_de_tarjeta:
            errores.append(f"{donde}: la tarjeta «{h.get('tarjeta')}» no existe")
        if h.get("frecuencia") not in FRECUENCIAS:
            errores.append(f"{donde}: frecuencia «{h.get('frecuencia')}» ({list(FRECUENCIAS)})")
        if h.get("veredicto") not in VEREDICTOS:
            errores.append(f"{donde}: veredicto «{h.get('veredicto')}» ({list(VEREDICTOS)})")
    ids_de_hallazgo = [h.get("id") for h in hallazgos]
    for repetido in {i for i in ids_de_hallazgo if ids_de_hallazgo.count(i) > 1}:
        errores.append(f"hallazgo {repetido}: id repetido")

    for t in tarjetas:
        donde = f"tarjeta {t.get('id', '?')}"
        exigir(t, ["id", "numero", "titulo", "seccion", "fuerza", "archivos", "antes", "despues"],
               donde)  # fmt: skip
        if not str(t.get("id", "")).startswith("c-"):
            errores.append(f"{donde}: el id empieza con «c-»")
        if t.get("fuerza") not in FUERZAS:
            errores.append(f"{donde}: fuerza «{t.get('fuerza')}» ({list(FUERZAS)})")
        if t.get("seccion") not in SECCIONES or t.get("seccion") == "descartados":
            errores.append(f"{donde}: sección «{t.get('seccion')}»")
        suyas = {h["seccion"] for h in hallazgos if h.get("tarjeta") == t.get("id")}
        if suyas and t.get("seccion") not in suyas:
            errores.append(
                f"{donde}: va en «{t.get('seccion')}», que no es de sus hallazgos {suyas}"
            )
        if not suyas and (t.get("seccion") != "profundidad" or not t.get("sin_efecto")):
            errores.append(f"{donde}: sin hallazgos va en profundidad, con «sin_efecto»")
        if not (t.get("texto") or t.get("problema")):
            errores.append(f"{donde}: lleva «problema» (o «texto» si es corta)")
        for etiqueta in t.get("etiquetas", []):
            if etiqueta.get("tono") not in TONOS_DE_ETIQUETA:
                errores.append(f"{donde}: tono de etiqueta «{etiqueta.get('tono')}»")
        for nota in t.get("notas", []):
            if nota.get("tono") not in TONOS_DE_NOTA:
                errores.append(f"{donde}: tono de nota «{nota.get('tono')}»")

    for d in datos.get("descartados", []):
        exigir(d, ["afirmacion", "por_que", "tarjeta"], "descartado")
        if d.get("tarjeta") not in ids_de_tarjeta:
            errores.append(f"descartado «{d.get('afirmacion', '')[:40]}»: no existe su tarjeta")
    recomendacion = datos.get("recomendacion", {})
    exigir(recomendacion, ["titulo", "tarjeta", "cuerpo"], "recomendación")
    if recomendacion and recomendacion.get("tarjeta") not in ids_de_tarjeta:
        errores.append(f"recomendación: la tarjeta «{recomendacion.get('tarjeta')}» no existe")
    for paso in recomendacion.get("pasos", []):
        if paso.get("tono") not in TONOS_DE_PASO:
            errores.append(f"recomendación: tono de paso «{paso.get('tono')}»")

    for donde, fragmento in _fragmentos(datos):
        errores += [f"{donde}: {e}" for e in _desbalance(fragmento)]
    return errores


def _fragmentos(datos):
    """Cada texto con HTML del JSON, con dónde está."""
    for clave in ("titulo", "resumen", "contexto"):
        yield clave, str(datos.get(clave, ""))
    for t in datos.get("tarjetas", []):
        for clave in ("titulo", "problema", "solucion", "texto", "sin_efecto"):
            yield f"{t.get('id')}.{clave}", str(t.get(clave, ""))
        for lado in ("antes", "despues"):
            yield f"{t.get('id')}.{lado}", str((t.get(lado) or {}).get("html", ""))
        for i, nota in enumerate(t.get("notas", [])):
            yield f"{t.get('id')}.notas[{i}]", nota.get("html", "")
        for i, ganancia in enumerate(t.get("ganancias", [])):
            yield f"{t.get('id')}.ganancias[{i}]", ganancia
    for h in datos.get("hallazgos", []):
        for clave in ("titulo", "linea", "quien", "cuando", "ve", "salida", "donde"):
            yield f"{h.get('id')}.{clave}", str(h.get(clave, ""))
    recomendacion = datos.get("recomendacion", {})
    for clave in ("titulo", "cuerpo", "nota"):
        yield f"recomendación.{clave}", str(recomendacion.get(clave, ""))


# ------------------------------------------------------------------ piezas


def _chip(texto, clases):
    return f'<span class="px-2 py-0.5 rounded-full text-[11px] font-medium {clases}">{texto}</span>'


def _chip_de_seccion(clave):
    nombre, _, _, suave, _ = SECCIONES[clave]
    return (
        f'<a href="#s-{clave}" class="px-2 py-0.5 rounded-full text-[11px] font-semibold '
        f'{suave}">{nombre}</a>'
    )


def _marcas(h):
    partes = [_chip(h["frecuencia"], FRECUENCIAS[h["frecuencia"]])]
    if h.get("version_de_opus"):
        partes.append(_chip("versión nueva de Opus", VERSION_DE_OPUS))
    if h.get("pide_decision"):
        partes.append(_chip("pide decisión", PIDE_DECISION))
    partes.append(_chip(h["veredicto"], VEREDICTOS[h["veredicto"]]))
    if h.get("sin_medir"):
        partes.append(_chip("sin medir", SIN_MEDIR))
    return " ".join(partes)


def _panel_de_efecto(t, hallazgos, fecha):
    suyos = [h for h in hallazgos if h["tarjeta"] == t["id"]]
    if not suyos:
        return (
            '<div class="rounded-lg border-l-4 border-indigo-600 bg-indigo-50/40 ring-1 '
            'ring-indigo-100 p-4 text-sm">'
            f'<p class="lbl text-indigo-700 mb-1">Efecto real · verificado {fecha}</p>'
            f"<p><b>Sin efecto en la operación.</b> {t['sin_efecto']}</p></div>"
        )
    bloques = []
    for h in suyos:
        borde = SECCIONES[h["seccion"]][4]
        campos = (
            ("Quién", "quien"),
            ("Cuándo pasa", "cuando"),
            ("Qué ve", "ve"),
            ("Salida", "salida"),
        )
        bloques.append(
            f'<div class="rounded-lg border-l-4 {borde} bg-white ring-1 ring-stone-200 p-4 '
            'space-y-2"><div class="flex flex-wrap items-center gap-2">'
            f'<span class="lbl text-slate-500">Efecto real · verificado {fecha}</span> '
            f"{_chip_de_seccion(h['seccion'])} {_marcas(h)}</div>"
            f'<p class="font-medium text-[15px]">{h["titulo"]}</p>'
            '<dl class="grid md:grid-cols-4 gap-3 text-xs text-slate-700">'
            + "".join(
                f'<div><dt class="lbl text-slate-500 mb-0.5">{rotulo}</dt><dd>{h[clave]}</dd></div>'
                for rotulo, clave in campos
            )
            + "</dl>"
            f'<p class="font-mono text-[10.5px] text-slate-500">{h["donde"]}</p>'
            "</div>"
        )
    return "\n          ".join(bloques)


def _tarjeta(t, hallazgos, fecha):
    corta = t.get("corta", False)
    otras = []
    for h in hallazgos:
        if h["tarjeta"] == t["id"] and h["seccion"] not in (t["seccion"], *otras):
            otras.append(h["seccion"])
    fuerza = t["fuerza"] + (f" · {t['fuerza_nota']}" if t.get("fuerza_nota") else "")
    chips = [_chip_de_seccion(s) for s in (t["seccion"], *otras)]
    chips.append(
        f'<span class="px-2 py-0.5 rounded-full {FUERZAS[t["fuerza"]]} font-medium">{fuerza}</span>'
    )
    if t.get("dependencia"):
        chips.append(
            '<span class="px-2 py-0.5 rounded-full border border-slate-300 text-slate-600 '
            f'font-mono">{t["dependencia"]}</span>'
        )
    chips += [
        f'<span class="px-2 py-0.5 rounded-full {TONOS_DE_ETIQUETA[e["tono"]]}">{e["texto"]}</span>'
        for e in t.get("etiquetas", [])
    ]
    numero = f'<span class="text-stone-400 mr-2">{t["numero"]}</span>'
    if corta:
        partes = [
            f'<article id="{t["id"]}" class="rounded-2xl border border-stone-200 bg-white p-6 '
            'space-y-3">',
            f'<h2 class="font-serif text-lg leading-snug">{numero}{t["titulo"]}</h2>',
            f'<div class="flex flex-wrap gap-2 text-xs">{" ".join(chips)}</div>',
            f'<p class="font-mono text-xs text-slate-600">{" · ".join(t["archivos"])}</p>',
            _panel_de_efecto(t, hallazgos, fecha),
            '<div class="grid grid-cols-2 gap-3 text-[10.5px]">'
            + "".join(
                '<div class="rounded border border-slate-200 bg-stone-50 p-3">'
                f'<p class="lbl text-slate-500 mb-2">{t[lado].get("titulo", rotulo)}</p>'
                f"{t[lado]['html']}</div>"
                for lado, rotulo in (("antes", "Antes"), ("despues", "Después"))
            )
            + "</div>",
        ]
    else:
        archivos = "".join(f"<li>{a}</li>" for a in t["archivos"])
        partes = [
            f'<article id="{t["id"]}" class="rounded-2xl border border-stone-200 bg-white '
            'shadow-sm p-7 space-y-5">',
            f'<h2 class="font-serif text-2xl leading-snug">{numero}{t["titulo"]}</h2>',
            f'<div class="flex flex-wrap gap-2 text-xs">{" ".join(chips)}</div>',
            '<ul class="font-mono text-xs text-slate-600 flex flex-wrap gap-x-4 gap-y-1">'
            f"{archivos}</ul>",
            _panel_de_efecto(t, hallazgos, fecha),
            '<div class="grid md:grid-cols-2 gap-4">'
            + "".join(
                '<figure class="rounded-lg border border-slate-200 bg-stone-50 p-4 diagram '
                f'{t[lado].get("clases", "")}">'
                '<figcaption class="lbl text-slate-500 mb-3">'
                f"{t[lado].get('titulo', rotulo)}</figcaption>"
                f"{t[lado]['html']}</figure>"
                for lado, rotulo in (("antes", "Antes"), ("despues", "Después"))
            )
            + "</div>",
        ]
    if t.get("texto"):
        partes.append(f'<p class="text-sm">{t["texto"]}</p>')
    definiciones = []
    if t.get("problema"):
        definiciones.append(("Problema", t["problema"]))
    if t.get("solucion"):
        definiciones.append(("Solución", t["solucion"]))
    if t.get("ganancias"):
        lista = "".join(f"<li>{g}</li>" for g in t["ganancias"])
        definiciones.append(("Ganancias", f'<ul class="list-disc pl-4 space-y-0.5">{lista}</ul>'))
    if definiciones:
        partes.append(
            f'<dl class="grid md:grid-cols-{len(definiciones)} gap-5 text-sm">'
            + "".join(
                f'<div><dt class="lbl text-slate-500 mb-1">{rotulo}</dt><dd>{texto}</dd></div>'
                for rotulo, texto in definiciones
            )
            + "</dl>"
        )
    partes += [
        f'<div class="rounded-md border p-3 text-sm {TONOS_DE_NOTA[n["tono"]]}">{n["html"]}</div>'
        for n in t.get("notas", [])
    ]
    partes.append("</article>")
    return "\n          ".join(partes)


# ------------------------------------------------------------------ el reporte


def armar(datos: dict) -> str:
    """El HTML del reporte. `datos` ya pasó `revisar`."""
    tarjetas = datos["tarjetas"]
    hallazgos = datos.get("hallazgos", [])
    descartados = datos.get("descartados", [])
    fecha = datos.get("fecha_de_verificacion", "")
    numero = {t["id"]: t["numero"] for t in tarjetas}
    seccion_de = {t["id"]: t["seccion"] for t in tarjetas}

    def cuenta(clave):
        if clave == "descartados":
            return len(descartados)
        if clave == "profundidad":
            return len([t for t in tarjetas if t["seccion"] == "profundidad"])
        return len([h for h in hallazgos if h["seccion"] == clave])

    cifras = (
        f"{len(tarjetas)} tarjetas · {len(hallazgos)} hallazgos con efecto · "
        f"{cuenta('operacion')} traban a alguien · {len(descartados)} descartados"
    )
    marcas = " ".join(
        [
            '<div class="flex flex-wrap gap-2 items-center">'
            + " ".join(_chip(f, c) for f, c in FRECUENCIAS.items())
            + " <span>frecuencia, según el código</span></div>",
            '<div class="flex flex-wrap gap-2 items-center">'
            f"{_chip('versión nueva de Opus', VERSION_DE_OPUS)} "
            "<span>solo aparece al publicar una versión</span></div>",
            '<div class="flex flex-wrap gap-2 items-center">'
            f"{_chip('pide decisión', PIDE_DECISION)} "
            "<span>hay que decidir antes de tocar código</span></div>",
            '<div class="flex flex-wrap gap-2 items-center">'
            + " ".join(_chip(v, c) for v, c in VEREDICTOS.items())
            + f" {_chip('sin medir', SIN_MEDIR)} <span>veredicto de la verificación</span></div>",
        ]
    )
    recuadros = "".join(
        '<div class="rounded-lg border border-stone-200 bg-white p-3">'
        f'<p class="lbl text-slate-500 mb-1">{r["titulo"]}</p><p>{r["texto"]}</p></div>'
        for r in datos.get("encabezado", [])
    )
    encabezado = f"""
      <header class="space-y-5">
        <div>
          <p class="lbl text-slate-500">{datos.get("contexto", "")}</p>
          <h1 class="font-serif text-4xl mt-1">{datos["titulo"]}</h1>
          <p class="text-base text-slate-700 mt-2">{datos["resumen"]}</p>
          <p class="text-sm text-slate-600 mt-1">{cifras}. Las frecuencias se dedujeron del código; nada está medido.</p>
        </div>
        <div class="grid md:grid-cols-2 gap-4 text-xs text-slate-600">
          <div class="rounded-lg border border-stone-200 bg-white p-3 space-y-2">
            <p class="lbl text-slate-500">Marcas de cada hallazgo</p>
            {marcas}
          </div>
          <div class="rounded-lg border border-stone-200 bg-white p-3 space-y-2">
            <p class="lbl text-slate-500">Diagramas de las tarjetas</p>
            <div class="flex flex-wrap items-center gap-4">{LEYENDA_DE_DIAGRAMAS}
            </div>
            <p class="text-slate-500">Cada tarjeta va en la sección de su efecto principal y lleva las etiquetas de las demás.</p>
          </div>
        </div>
        {f'<div class="grid md:grid-cols-3 gap-3 text-xs">{recuadros}</div>' if recuadros else ""}
      </header>
"""  # noqa: E501

    nav = [
        '<nav class="sticky top-0 z-20 -mx-6 px-6 py-2 bg-stone-50/95 backdrop-blur border-b '
        'border-stone-200 flex flex-wrap gap-2 text-xs">',
        '<a href="#mapa" class="px-2 py-1 rounded hover:bg-stone-200">Mapa</a>',
    ]
    for clave, (nombre, _, punto, _, _) in SECCIONES.items():
        nav.append(
            f'<a href="#s-{clave}" class="px-2 py-1 rounded hover:bg-stone-200 flex items-center '
            f'gap-1.5"><span class="inline-block w-2 h-2 rounded-full {punto}"></span>{nombre} '
            f'<span class="text-slate-400">{cuenta(clave)}</span></a>'
        )
    nav.append(
        '<a href="#top-recommendation" class="px-2 py-1 rounded hover:bg-stone-200 '
        'font-semibold">Recomendación</a></nav>'
    )

    filas = []
    for clave in DE_EFECTO:
        nombre, _, punto, suave, _ = SECCIONES[clave]
        celdas = []
        for frecuencia in FRECUENCIAS:
            enlaces = []
            for h in hallazgos:
                if h["seccion"] != clave or h["frecuencia"] != frecuencia:
                    continue
                puntos = ""
                if h.get("version_de_opus"):
                    puntos += '<span class="inline-block w-1.5 h-1.5 rounded-full bg-fuchsia-600" title="versión nueva de Opus"></span>'  # noqa: E501
                if h.get("pide_decision"):
                    puntos += '<span class="inline-block w-1.5 h-1.5 rounded-full bg-yellow-500" title="pide decisión"></span>'  # noqa: E501
                enlaces.append(
                    f'<a href="#h-{h["id"]}" class="inline-flex items-center gap-1 px-2 py-1 '
                    f"rounded-md text-[11px] font-medium {suave} hover:ring-2 ring-offset-1 "
                    f'ring-slate-400">{puntos}{h["corto"]}</a>'
                )
            celdas.append(
                f'<td class="p-2 align-top border-l border-stone-200">{" ".join(enlaces)}</td>'
            )
        filas.append(
            '<tr class="border-t border-stone-200"><th scope="row" class="p-2 text-left align-top '
            f'w-40"><a href="#s-{clave}" class="flex items-center gap-2 text-sm font-semibold">'
            f'<span class="inline-block w-2.5 h-2.5 rounded-full {punto}"></span>{nombre}</a></th>'
            f"{''.join(celdas)}</tr>"
        )
    tabla = "".join(
        '<tr class="border-t border-stone-100 align-top">'
        f'<td class="py-2 pr-3"><a href="#h-{h["id"]}" class="font-medium hover:underline">'
        f"{h['titulo']}</a></td>"
        '<td class="py-2 pr-3 whitespace-nowrap"><span class="inline-flex items-center gap-1.5">'
        f'<span class="inline-block w-2 h-2 rounded-full {SECCIONES[h["seccion"]][2]}"></span>'
        f"{SECCIONES[h['seccion']][0]}</span></td>"
        f'<td class="py-2 pr-3 text-slate-600">{h["quien"]}</td>'
        f'<td class="py-2 pr-3"><div class="flex flex-wrap gap-1">{_marcas(h)}</div></td>'
        f'<td class="py-2 text-center"><a href="#{h["tarjeta"]}" class="text-indigo-700 '
        f'underline">{numero[h["tarjeta"]]}</a></td></tr>'
        for h in hallazgos
    )
    lecturas = "".join(
        f'<div class="rounded-lg border p-3 {TONOS_DE_NOTA.get(r.get("tono", "freno"))}">'
        f'<p class="lbl mb-1">{r["titulo"]}</p>{r["texto"]}</div>'
        for r in datos.get("lecturas", [])
    )
    columnas = "".join(
        f'<th class="lbl text-slate-500 p-2 text-left border-l border-stone-200">{f}</th>'
        for f in FRECUENCIAS
    )
    mapa = f"""
      <section id="mapa" class="rounded-2xl border border-stone-200 bg-white p-7 space-y-6">
        <div>
          <h2 class="font-serif text-2xl">Cómo afecta al proyecto</h2>
          <p class="text-sm text-slate-600 mt-1">Cada hallazgo con efecto, por sección y por frecuencia. El punto fucsia marca lo que solo aparece con una versión nueva de Opus; el amarillo, lo que pide una decisión.</p>
        </div>
        <div class="overflow-x-auto">
          <table class="w-full text-sm border border-stone-200 rounded-lg">
            <thead><tr class="bg-stone-50"><th></th>{columnas}</tr></thead>
            <tbody>{"".join(filas)}</tbody>
          </table>
        </div>
        {f'<div class="grid md:grid-cols-3 gap-3 text-sm">{lecturas}</div>' if lecturas else ""}
        <details class="text-sm">
          <summary class="cursor-pointer lbl text-slate-500">Todos los hallazgos en una tabla</summary>
          <div class="overflow-x-auto mt-3">
            <table class="w-full text-sm">
              <thead><tr class="lbl text-slate-500 text-left"><th class="pb-2">hallazgo</th><th class="pb-2">sección</th><th class="pb-2">quién</th><th class="pb-2">marcas</th><th class="pb-2">tarjeta</th></tr></thead>
              <tbody>{tabla}</tbody>
            </table>
          </div>
        </details>
      </section>
"""  # noqa: E501

    def cabecera(clave):
        nombre, que_cubre, punto, _, _ = SECCIONES[clave]
        return (
            '<div class="flex items-baseline gap-3 border-b-2 border-stone-300 pb-2">'
            f'<span class="inline-block w-3 h-3 rounded-full {punto}"></span>'
            f'<h2 class="font-serif text-3xl">{nombre}</h2>'
            f'<span class="text-slate-400 text-sm">{cuenta(clave)}</span></div>'
            f'<p class="text-sm text-slate-600">{que_cubre}</p>'
        )

    secciones = []
    for clave in [*DE_EFECTO, "profundidad"]:
        renglones = []
        for h in (h for h in hallazgos if h["seccion"] == clave):
            destino = f"tarjeta {numero[h['tarjeta']]}"
            if seccion_de[h["tarjeta"]] != clave:
                destino += f" · en {SECCIONES[seccion_de[h['tarjeta']]][0]}"
            renglones.append(
                f'<div id="h-{h["id"]}" class="rounded-lg bg-white ring-1 ring-stone-200 px-4 '
                'py-3 flex flex-wrap md:flex-nowrap gap-3 items-start">'
                f'<div class="flex-1 space-y-1"><p class="font-medium">{h["titulo"]}</p>'
                f'<p class="text-sm text-slate-600">{h["linea"]}</p>'
                f'<div class="flex flex-wrap gap-1.5">{_marcas(h)}</div></div>'
                f'<a href="#{h["tarjeta"]}" class="shrink-0 text-xs text-indigo-700 underline '
                f'whitespace-nowrap">{destino} →</a></div>'
            )
        cartas = [_tarjeta(t, hallazgos, fecha) for t in tarjetas if t["seccion"] == clave]
        if not renglones and not cartas:
            continue
        secciones.append(
            f'\n      <section id="s-{clave}" class="space-y-6">\n        {cabecera(clave)}\n'
            + (f'        <div class="space-y-2">{"".join(renglones)}</div>\n' if renglones else "")
            + "\n".join(f"        {c}" for c in cartas)
            + "\n      </section>"
        )

    filas_descartadas = "".join(
        '<tr class="border-t border-stone-100 align-top">'
        f'<td class="py-2 pr-3">{d["afirmacion"]}</td>'
        f'<td class="py-2 pr-3 text-slate-600">{d["por_que"]}</td>'
        f'<td class="py-2 text-center"><a href="#{d["tarjeta"]}" class="text-indigo-700 '
        f'underline">{numero[d["tarjeta"]]}</a></td></tr>'
        for d in descartados
    )
    sin_tarjeta = datos.get("revisado_sin_tarjeta", "")
    descartados_html = f"""
      <section id="s-descartados" class="rounded-2xl border border-stone-200 bg-white p-7 space-y-4">
        {cabecera("descartados")}
        <table class="w-full text-sm">
          <thead><tr class="lbl text-slate-500 text-left"><th class="pb-2">lo que se afirmó</th><th class="pb-2">por qué no</th><th class="pb-2">tarjeta</th></tr></thead>
          <tbody>{filas_descartadas}</tbody>
        </table>
        {f'<div class="text-xs text-slate-600 space-y-2 pt-2"><h3 class="lbl text-slate-500">Revisado y deep hoy, sin tarjeta</h3><p>{sin_tarjeta}</p></div>' if sin_tarjeta else ""}
      </section>
"""  # noqa: E501

    r = datos["recomendacion"]
    pasos = "".join(
        '<div class="rounded-lg bg-white/5 border border-white/15 p-4">'
        f'<p class="lbl {TONOS_DE_PASO[p["tono"]]} mb-1">{p["titulo"]}</p>{p["html"]}</div>'
        for p in r.get("pasos", [])
    )
    recomendacion = f"""
      <section id="top-recommendation" class="rounded-2xl text-white p-8 space-y-4" style="background:linear-gradient(135deg,#0f172a,#1e293b)">
        <p class="lbl text-emerald-300">Recomendación principal</p>
        <h2 class="font-serif text-3xl leading-snug"><a href="#{r["tarjeta"]}" class="underline decoration-emerald-400/60 underline-offset-4">{r["titulo"]}</a></h2>
        <p class="text-slate-200 max-w-3xl">{r["cuerpo"]}</p>
        {f'<div class="grid md:grid-cols-3 gap-4 text-sm">{pasos}</div>' if pasos else ""}
        {f'<p class="text-sm text-slate-400">{r["nota"]}</p>' if r.get("nota") else ""}
      </section>
"""  # noqa: E501

    return (
        CABEZA.format(titulo=re.sub(r"<[^>]+>", "", datos["titulo"]))
        + '  <body class="bg-stone-50 text-slate-900 font-sans">\n'
        + '    <main class="max-w-6xl mx-auto px-6 py-12 space-y-14">\n'
        + encabezado
        + "      "
        + "\n".join(nav)
        + mapa
        + "".join(secciones)
        + descartados_html
        + recomendacion
        + "    </main>\n  </body>\n</html>\n"
    )


def _enlaces_rotos(html: str) -> set[str]:
    return set(re.findall(r'href="#([^"]+)"', html)) - set(re.findall(r'id="([^"]+)"', html))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("datos", type=Path, help="el JSON del reporte")
    parser.add_argument("--salida", type=Path, help="por omisión, en la carpeta temporal")
    parser.add_argument("--abrir", action="store_true", help="lo abre en el navegador")
    args = parser.parse_args(argv)

    datos = json.loads(args.datos.read_text(encoding="utf-8"))
    errores = revisar(datos)
    if errores:
        print("El JSON no cuadra:", *errores, sep="\n- ", file=sys.stderr)
        return 1
    html = armar(datos)
    if rotos := _enlaces_rotos(html):
        print(f"Enlaces internos sin destino: {sorted(rotos)}", file=sys.stderr)
        return 1
    if errores := _desbalance(html):
        print("El HTML no cierra:", *errores[:10], sep="\n- ", file=sys.stderr)
        return 1
    salida = args.salida or Path(tempfile.gettempdir()) / (
        f"architecture-review-{datetime.now():%Y%m%d-%H%M}.html"
    )
    salida.write_text(html, encoding="utf-8")
    print(salida)
    if args.abrir:
        webbrowser.open(salida.resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
