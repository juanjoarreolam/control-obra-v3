"""Mide pantallas de la app contra la base del `.env`: cuánto tardan, cuántas consultas hacen,
cuánto de eso es la base, cuántas veces arman el árbol del presupuesto y leen todas sus
partidas vigentes (`tests/consultas.py`), qué consultas se repiten y cuántos KB pesa lo que
contesta, sin comprimir (spec #581, tickets #583 y #589; los KB, v3#198). Lo corre una persona,
contra una copia local de la base.

    uv run python scripts/medir_pantallas.py --usuario control \\
        --ruta /avance/presupuesto/3/lote/7/ --ruta /programa/presupuesto/3/lote/7/ \\
        --captura 7 --programa 7 --rama 3 --varios-lotes 3 [--corridas 5] [--sin-jit]

    --ruta R      un GET de esa ruta (se repite para medir varias)
    --captura L   registra avance desde la rejilla de la hoja de avance del lote L (pk): la
                  primera partida que se captura y no está al 100 %, en el «Hoy» el paso de
                  arriba de lo que lleva, con una foto y el maistro que la hoja propone
    --programa L  guarda la hoja del programa del lote L (pk): lo que manda el formulario, con
                  la última semana editable de la primera partida que se programa al paso más
                  alto
    --rama P      «Guardar partidas, etiquetas y nombres cortos» en la rama modelo del
                  presupuesto P (pk), con lo que manda su formulario
    --varios-lotes P
                  «Programar en los lotes marcados» de «Programar en varios lotes» del
                  presupuesto P (pk): cada posición que se programa (con alguna partida en su
                  lote), al paso más alto, en todos los lotes del presupuesto y en la última
                  semana editable. Un presupuesto que no existe o sin lotes no se mide
    --corridas N  cuántas corridas cuentan por medición (5); antes va una que no cuenta
    --sin-jit     con el JIT de Postgres apagado en la conexión del script

Entra con el cliente de pruebas de Django como `--usuario`. No deja nada escrito: todo va en una
transacción que se deshace, cada corrida en su propio punto de guardado, y el bucket de fotos es
el de memoria (`archivos.memoria.EnMemoria`). Se niega a correr contra una base que no sea
local. Imprime una tabla en Markdown para pegar en un issue; una ruta que no abre o un guardado
sin con qué sale como «sin datos: no se midió» y las demás se miden igual. Si lo que falló fue un
error (de la pantalla o de este script), la fila lo dice: «sin datos: no se midió (KeyError: …)».

El tiempo en la base se toma alrededor de cada consulta, con el mismo reloj que el de la
petición: el que anota Django viene redondeado al milisegundo, y cientos de consultas chicas
sumarían cero. Las consultas contadas incluyen los puntos de guardado de cada `atomic` de la
vista, porque todo corre dentro de la transacción del script.
"""

import argparse
import os
import re
import statistics
import sys
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # se importa al medir, ya con Django listo
    from tests.consultas import Consulta

RAIZ = Path(__file__).resolve().parent.parent
SIN_DATOS = "sin datos: no se midió"
LOCALES = {"127.0.0.1", "localhost", "::1", ""}
CORRIDAS = 5


@dataclass
class Fila:
    """Una medición: una pantalla (un GET) o un guardado (un POST, sin la pantalla a la que
    vuelve). Sin datos, solo `pantalla` y `sin_datos`."""

    pantalla: str
    corridas: int = 0
    mediana_ms: float = 0.0
    consultas: int = 0
    en_la_base_ms: float = 0.0
    arboles: int = 0
    lecturas: int = 0
    repetidas: list[tuple[str, int]] = field(default_factory=list)
    kb: float = 0.0  # lo que pesa la respuesta, sin comprimir
    sin_datos: str = ""


@dataclass(frozen=True)
class _Peticion:
    """Lo que se manda: un GET (`datos` None) o un POST, y la respuesta que dice que se hizo."""

    ruta: str
    datos: dict | None = None

    @property
    def esperada(self) -> int:
        return 200 if self.datos is None else 302


class SinConQue(Exception):
    """El guardado no encontró con qué (un lote sin partidas que se capturen, un presupuesto que
    no existe o sin lotes)."""


@dataclass(frozen=True)
class _Corrida:
    segundos: float
    en_la_base: float  # segundos
    consultas: list["Consulta"]  # el SQL de cada una y lo que trajo
    bytes: int  # los de la respuesta, sin comprimir


class _Reloj:
    """Suma lo que tarda cada consulta de la conexión (`connection.execute_wrapper`)."""

    def __init__(self):
        self.segundos = 0.0

    def __call__(self, execute, sql, params, many, context):
        inicio = time.perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            self.segundos += time.perf_counter() - inicio


def _por_un_error(error: Exception) -> str:
    """«sin datos» diciendo qué tronó: quien mide sabe que no fue falta de datos."""
    return f"{SIN_DATOS} ({type(error).__name__}: {error})"


def arrancar(lector: argparse.ArgumentParser, argv) -> tuple[argparse.Namespace, dict]:
    """Lo que `lector` lee de `argv` y la base de `settings.DATABASES`, con Django listo. Arranca
    también `scripts/sembrar_facturas_para_medir.py`."""
    # Windows escribe con la página de códigos local cuando la salida va a un tubo.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8")
    argumentos = lector.parse_args(argv)
    sys.path.insert(0, str(RAIZ))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    from django.conf import settings

    django.setup()
    return argumentos, settings.DATABASES["default"]


def main(argv=None) -> int:
    argumentos, base = arrancar(_lector(), argv)
    if motivo := no_es_local(base, "no mido nada"):
        print(motivo, file=sys.stderr)
        return 1
    from django.contrib.auth import get_user_model

    usuario = get_user_model().objects.get(username=argumentos.usuario)
    filas = medir(
        usuario,
        rutas=argumentos.ruta,
        capturas=argumentos.captura,
        programas=argumentos.programa,
        ramas=argumentos.rama,
        varios_lotes=argumentos.varios_lotes,
        corridas=argumentos.corridas,
        sin_jit=argumentos.sin_jit,
    )
    print(tabla(filas, sin_jit=argumentos.sin_jit, base=base["NAME"]))
    return 0


def _lector() -> argparse.ArgumentParser:
    lector = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    lector.add_argument("--usuario", required=True)
    lector.add_argument("--ruta", action="append", default=[])
    lector.add_argument("--captura", action="append", type=int, default=[])
    lector.add_argument("--programa", action="append", type=int, default=[])
    lector.add_argument("--rama", action="append", type=int, default=[])
    lector.add_argument("--varios-lotes", action="append", type=int, default=[])
    lector.add_argument("--corridas", type=int, default=CORRIDAS)
    lector.add_argument("--sin-jit", action="store_true")
    return lector


def no_es_local(base: dict, y_entonces: str) -> str:
    """Por qué no se corre contra esa base (la de `settings.DATABASES`) y qué no se hace
    (`y_entonces`); vacío si es local."""
    servidor = base.get("HOST") or ""
    if servidor in LOCALES:
        return ""
    return f"La base del .env no es local (POSTGRES_HOST={servidor}): {y_entonces}."


def medir(
    usuario,
    *,
    rutas=(),
    capturas=(),
    programas=(),
    ramas=(),
    varios_lotes=(),
    corridas: int = CORRIDAS,
    sin_jit: bool = False,
) -> list[Fila]:
    """Una fila por ruta y por guardado, en ese orden. Nada queda escrito."""
    from django.db import connection, transaction
    from django.test import Client

    import archivos
    from archivos.memoria import EnMemoria

    bucket = EnMemoria()
    anterior = archivos.usar(bucket)
    try:
        with transaction.atomic():
            if sin_jit:
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL jit = off")
            # A `localhost`, que está en el `ALLOWED_HOSTS` de omisión: `testserver`, el del
            # cliente de pruebas, solo lo admite pytest.
            cliente = Client(SERVER_NAME="localhost")
            cliente.force_login(usuario)
            pendientes: list[tuple[str, Callable[[], _Peticion]]] = [
                (ruta, lambda ruta=ruta: _Peticion(ruta)) for ruta in rutas
            ]
            pendientes += [
                (
                    f"Guardar una captura desde la hoja de avance del lote {pk}",
                    lambda pk=pk: _captura(cliente, bucket, pk),
                )
                for pk in capturas
            ]
            pendientes += [
                (f"Guardar la hoja del programa del lote {pk}", lambda pk=pk: _programa(pk))
                for pk in programas
            ]
            pendientes += [
                (
                    f"Guardar partidas en la rama modelo del presupuesto {pk}",
                    lambda pk=pk: _rama(cliente, pk),
                )
                for pk in ramas
            ]
            pendientes += [
                (
                    f"Programar en los lotes marcados del presupuesto {pk}",
                    lambda pk=pk: _varios_lotes(pk),
                )
                for pk in varios_lotes
            ]
            filas = [_medir_una(cliente, nombre, armar, corridas) for nombre, armar in pendientes]
            transaction.set_rollback(True)
    finally:
        archivos.usar(anterior)
    return filas


def _medir_una(cliente, nombre: str, armar: Callable[[], "_Peticion"], corridas: int) -> Fila:
    """La primera corrida no cuenta: si no responde lo esperado, no se mide."""
    from django.db import transaction

    from tests.consultas import contar

    try:
        with transaction.atomic():
            peticion = armar()
            transaction.set_rollback(True)
    except SinConQue:
        return Fila(nombre, sin_datos=SIN_DATOS)
    except Exception as error:  # un lote que truena no se mide; las demás, sí
        return Fila(nombre, sin_datos=_por_un_error(error))
    medidas = []
    for _ in range(corridas + 1):
        try:
            medida = _una_corrida(cliente, peticion)
        except Exception as error:  # una pantalla que truena no se mide; las demás, sí
            return Fila(nombre, sin_datos=_por_un_error(error))
        if medida is None:
            return Fila(nombre, sin_datos=SIN_DATOS)
        medidas.append(medida)
    contadas = medidas[1:]
    ultima = contadas[-1].consultas
    conteo = contar(ultima)
    return Fila(
        nombre,
        corridas=len(contadas),
        mediana_ms=statistics.median(m.segundos for m in contadas) * 1000,
        consultas=len(ultima),
        en_la_base_ms=statistics.median(m.en_la_base for m in contadas) * 1000,
        arboles=conteo.arboles,
        lecturas=conteo.lecturas,
        repetidas=_repetidas([consulta.sql for consulta in ultima]),
        kb=contadas[-1].bytes / 1024,
    )


def _una_corrida(cliente, peticion: "_Peticion") -> _Corrida | None:
    """Lo medido en una petición, o None si no respondió lo que se esperaba. En un punto de
    guardado que se deshace."""
    from django.db import connection, transaction

    from tests.consultas import anotar_consultas

    reloj = _Reloj()
    with transaction.atomic():
        # `anotar_consultas` va por fuera: el reloj toma solo lo que tarda la base.
        with anotar_consultas() as anotadas, connection.execute_wrapper(reloj):
            inicio = time.perf_counter()
            if peticion.datos is None:
                respuesta = cliente.get(peticion.ruta)
            else:
                respuesta = cliente.post(peticion.ruta, peticion.datos)
            tardo = time.perf_counter() - inicio
        transaction.set_rollback(True)
    if respuesta.status_code != peticion.esperada:
        return None
    return _Corrida(tardo, reloj.segundos, anotadas, len(respuesta.content))


def _captura(cliente, bucket, lote_pk: int) -> "_Peticion":
    from django.urls import reverse

    import archivos
    from avance import capturas, hoja, reglas
    from presupuesto.models import Lote

    lote = _lote(Lote, lote_pk)
    presupuesto = lote.renglon.presupuesto
    la_hoja = hoja.de(presupuesto, lote)
    fila = next((f for f in la_hoja.capturables if f.paso < max(reglas.ATAJOS)), None)
    if fila is None:
        raise SinConQue
    ruta = reverse("avance:lote", args=[presupuesto.pk, lote.pk])
    pagina = cliente.get(ruta)
    if pagina.status_code != 200:
        raise SinConQue
    foto = b"\xff\xd8\xff medir_pantallas"
    subida = archivos.subida(capturas.prefijo_de_fotos(presupuesto.obra), "image/jpeg", len(foto))
    bucket.subir(subida.url, foto, subida.cabeceras)
    # Lo que manda la rejilla (el paso que tenía cada renglón al abrirla, sus «Hoy» vacíos, el
    # maistro que propone), con el «Hoy» de esa partida en el paso de arriba y una foto.
    formulario = Formulario.de(pagina.content.decode(), "data-rejilla-de-avance")
    datos: dict[str, str | list[str]] = dict(formulario.valores)
    datos[f"porcentaje-{fila.partida.pk}"] = str(next(p for p in reglas.ATAJOS if p > fila.paso))
    datos["foto"] = [subida.ficha]
    if "maistro" in formulario.opciones and not datos.get("maistro"):
        datos["maistro"] = next((v for v in formulario.opciones["maistro"] if v), "")
    return _Peticion(ruta, datos)


def _programa(lote_pk: int) -> "_Peticion":
    from django.urls import reverse

    from presupuesto.models import Lote
    from programa import hoja

    lote = _lote(Lote, lote_pk)
    presupuesto = lote.renglon.presupuesto
    la_hoja = hoja.de(presupuesto, lote)
    # Lo que manda el formulario: el paso marcado de cada semana editable («» sin actividad).
    datos = {
        celda.campo: "" if celda.paso is None else str(celda.paso)
        for fila in la_hoja.filas
        for celda in fila.siguientes
        if celda.editable
    }
    for fila in la_hoja.editables:
        ultima = [c for c in fila.siguientes if c.editable][-1]
        if ultima.opciones and ultima.paso != max(ultima.opciones):
            datos[ultima.campo] = str(max(ultima.opciones))
            return _Peticion(reverse("programa:lote", args=[presupuesto.pk, lote.pk]), datos)
    raise SinConQue


def _rama(cliente, presupuesto_pk: int) -> "_Peticion":
    from django.urls import reverse

    ruta = reverse("presupuesto:partidas", args=[presupuesto_pk])
    pagina = cliente.get(ruta)
    if pagina.status_code != 200:
        raise SinConQue
    formulario = Formulario.de(pagina.content.decode(), "data-formulario-de-la-rama")
    datos: dict[str, list[str]] = {}
    for nombre, valor in formulario.campos:
        datos.setdefault(nombre, []).append(valor)
    if not any(n.startswith(("etiqueta-partida-", "nombre-partida-")) for n in datos):
        raise SinConQue
    return _Peticion(ruta, datos)


def _varios_lotes(presupuesto_pk: int) -> "_Peticion":
    from django.urls import reverse

    from presupuesto import vigente
    from presupuesto.models import Presupuesto
    from programa import reglas, semanas, varios_lotes

    presupuesto = Presupuesto.objects.select_related("obra").filter(pk=presupuesto_pk).first()
    if presupuesto is None or presupuesto.nivel_de_lotificacion is None:
        raise SinConQue  # sin lotes, «Programar en varios lotes» no abre
    lotes = vigente.lotes(presupuesto)
    # Las que la pantalla ofrece: las posiciones con alguna partida en su lote.
    posiciones = [p for p in vigente.posiciones(presupuesto) if p.en_sus_lotes]
    editables = semanas.editables(presupuesto.obra)
    if not (lotes and posiciones and editables):
        raise SinConQue
    datos: dict = {varios_lotes.campo(p): str(max(reglas.PASOS)) for p in posiciones}
    datos["lote"] = [str(lote.pk) for lote in lotes]
    datos["semana"] = editables[-1].inicio.isoformat()
    return _Peticion(reverse("programa:en_masa", args=[presupuesto.pk]), datos)


def _lote(modelo, pk: int):
    lote = modelo.objects.select_related("renglon__presupuesto__obra").filter(pk=pk).first()
    if lote is None:
        raise SinConQue
    return lote


class Formulario(HTMLParser):
    """Lo que manda el navegador con el formulario marcado con el atributo `marca`: cada campo
    con su valor (las casillas y los radios, solo los marcados; un `<select>`, la opción elegida
    o la primera), sin los botones. `opciones`: los valores de cada `<select>`."""

    def __init__(self, marca: str):
        super().__init__()
        self.marca = marca
        self.campos: list[tuple[str, str]] = []
        self.opciones: dict[str, list[str]] = {}
        self._dentro = False
        self._select: str | None = None
        self._elegida: str | None = None
        self._texto: tuple[str, list[str]] | None = None

    @classmethod
    def de(cls, html: str, marca: str) -> "Formulario":
        formulario = cls(marca)
        formulario.feed(html)
        formulario.close()
        return formulario

    @property
    def valores(self) -> dict[str, str]:
        return dict(self.campos)

    def handle_starttag(self, etiqueta, atributos):
        attrs = dict(atributos)
        if etiqueta == "form":
            self._dentro = self.marca in attrs
            return
        if not self._dentro or "disabled" in attrs:
            return
        nombre = attrs.get("name")
        if etiqueta == "input" and nombre:
            tipo = (attrs.get("type") or "text").lower()
            if tipo in {"submit", "button", "reset", "image", "file"}:
                return
            if tipo in {"checkbox", "radio"} and "checked" not in attrs:
                return
            self.campos.append((nombre, attrs.get("value") or ("on" if tipo == "checkbox" else "")))
        elif etiqueta == "select" and nombre:
            self._select, self._elegida = nombre, None
            self.opciones[nombre] = []
        elif etiqueta == "option" and self._select:
            valor = attrs.get("value") or ""
            self.opciones[self._select].append(valor)
            if "selected" in attrs:
                self._elegida = valor
        elif etiqueta == "textarea" and nombre:
            self._texto = (nombre, [])

    def handle_data(self, datos):
        if self._texto:
            self._texto[1].append(datos)

    def handle_endtag(self, etiqueta):
        if etiqueta == "form":
            self._dentro = False
        elif etiqueta == "select" and self._select:
            primera = next(iter(self.opciones[self._select]), "")
            elegida = primera if self._elegida is None else self._elegida
            self.campos.append((self._select, elegida))
            self._select = None
        elif etiqueta == "textarea" and self._texto:
            self.campos.append((self._texto[0], "".join(self._texto[1])))
            self._texto = None


def tabla(filas: list[Fila], *, sin_jit: bool = False, base: str = "") -> str:
    """Las filas en una tabla de Markdown, para pegar en un issue."""
    encabezado = (
        f"Base `{base}`, JIT {'apagado' if sin_jit else 'encendido'}. Tiempos en ms; "
        "las consultas, los árboles, las lecturas y los KB (sin comprimir), de la última "
        "corrida.\n\n"
        "| Pantalla | Corridas | Mediana | Consultas | En la base | Árboles | Lecturas "
        "de todas las partidas vigentes | Las que más se repiten | KB |\n"
        "|---|---:|---:|---:|---:|---:|---:|---|---:|\n"
    )
    renglones = []
    for fila in filas:
        if fila.sin_datos:
            vacias = " | " * 7
            renglones.append(f"| {_celda(fila.pantalla)} | {fila.sin_datos}{vacias} |")
            continue
        repetidas = "<br>".join(f"`{_celda(sql)}` ×{n}" for sql, n in fila.repetidas)
        renglones.append(
            f"| {_celda(fila.pantalla)} | {fila.corridas} | {fila.mediana_ms:.0f} "
            f"| {fila.consultas} | {fila.en_la_base_ms:.0f} | {fila.arboles} | {fila.lecturas} "
            f"| {repetidas} | {fila.kb:.1f} |"
        )
    return encabezado + "\n".join(renglones)


def _celda(texto: str) -> str:
    return texto.replace("|", "\\|").replace("`", "'")


_LITERAL = re.compile(r"'(?:[^']|'')*'|\b\d+(?:\.\d+)?\b")
_LISTA = re.compile(r"\((?:\?, )+\?\)")


def _repetidas(consultas: list[str], cuantas: int = 3) -> list[tuple[str, int]]:
    """Las `cuantas` consultas que más se repiten (iguales salvo sus valores), resumidas."""
    iguales = Counter(_LISTA.sub("(…)", _LITERAL.sub("?", sql)) for sql in consultas)
    return [(_resumen(sql), n) for sql, n in iguales.most_common(cuantas)]


def _resumen(sql: str) -> str:
    """La orden, su tabla y su condición, sin subconsultas: lo que dice qué consulta es."""
    from tests.consultas import superficie

    arriba = superficie(sql)
    orden = arriba.split(" ", 1)[0]
    tabla_ = re.search(r'(?:FROM|INTO|UPDATE) "(\w+)"', arriba)
    donde = arriba.partition(" WHERE ")[2]
    donde = re.split(r" ORDER BY | LIMIT | GROUP BY | RETURNING ", donde)[0]
    if len(donde) > 90:
        donde = donde[:89] + "…"
    partes = [orden, tabla_.group(1) if tabla_ else ""]
    if donde:
        partes += ["WHERE", donde]
    return " ".join(p for p in partes if p)


if __name__ == "__main__":
    sys.exit(main())
