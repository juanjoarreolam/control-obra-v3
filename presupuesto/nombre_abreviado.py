"""El nombre abreviado de una partida de control, el que pinta la hoja de avance (spec #20): el
agrupador como subtítulo y lo propio, en tipo oración si es texto de Opus en mayúsculas. Lo arma el
presupuesto con las partes del nombre que ya da (`PartidaDeControl.partes_del_nombre`); avance
solo lo pinta.

    de(partida) -> NombreAbreviado(subtitulo, nombre, completo)
    en_tipo_oracion(texto) -> str       # «FIRME DE CONCRETO» → «Firme de concreto»

Lo propio pasa a tipo oración solo si es texto de Opus (la partida no tiene nombre corto) y va
todo en mayúsculas: «Malla electrosoldada 6-6/6-6» se queda como está. Las siglas y las
especificaciones se conservan: una palabra con cifras o signos («KG/CM2», «M-02», «N2», «3/4"»),
sin vocales («CPVC») o de hasta tres letras que no es una palabra gramatical ni una palabra común
de Opus («TMA», pero no «EN», «DE», «RED» ni «GAS»). Una unida con «/» o «-» es sigla si lo es
alguna de sus partes («HIT-RE», por «HIT»; no «SUB-BASE» ni «CIMBRADO/DESCIMBRADO»). El nombre
corto que puso control de obra va tal cual, aunque vaya en mayúsculas («MALLA»), y el agrupador
del subtítulo también."""

import re
from dataclasses import dataclass

# Las palabras gramaticales cortas que en mayúsculas no son siglas: «EN», «DE», «CON»…
_GRAMATICALES = frozenset(
    {
        *("a", "al", "con", "de", "del", "e", "el", "en", "la", "las", "lo", "los", "mas", "más"),
        *("ni", "no", "o", "por", "que", "se", "sin", "su", "sus", "u", "un", "una", "uno", "y"),
        "ya",
    }
)
# Las palabras comunes de hasta tres letras que en Opus van en mayúsculas y no son siglas: «RED DE
# GAS», «CAL HIDRATADA», «SUB-BASE». La lista se amplía cuando una descripción real lo pida.
_COMUNES = frozenset(
    {"ala", "cal", "dos", "eje", "gas", "luz", "ojo", "par", "pie", "red", "sub", "tee", "uso"}
)
_UNIDAS = re.compile(r"[/-]")
_VOCALES = frozenset("aeiouáéíóúü")
_PUNTUACION = "()[]{},.;:¿?¡!'\"«»"
_ESPACIOS = re.compile(r"(\s+)")


@dataclass(frozen=True)
class NombreAbreviado:
    """El nombre de una partida como lo pinta la hoja: `subtitulo`, su agrupador (vacío si su
    nombre no lo lleva); `nombre`, lo propio, abreviado; y `completo`, el de siempre
    (`PartidaDeControl.nombre`), que queda a la mano."""

    subtitulo: str
    nombre: str
    completo: str


def de(partida) -> NombreAbreviado:
    """El de la partida, con lo que trae para nombrarla (`vigente.para_nombrar`)."""
    agrupador, propio = partida.partes_del_nombre
    if not partida.nombre_corto:
        propio = en_tipo_oracion(propio)
    return NombreAbreviado(agrupador, propio, partida.nombre)


def en_tipo_oracion(texto: str) -> str:
    """El texto en tipo oración si va todo en mayúsculas, con sus siglas y especificaciones como
    vienen; si no va en mayúsculas (o no trae letras), tal cual."""
    if not any(c.isalpha() for c in texto) or texto != texto.upper():
        return texto
    partes = _ESPACIOS.split(texto)
    primera = True
    for i, parte in enumerate(partes):
        if not parte or parte.isspace():
            continue
        if not _es_sigla(parte.strip(_PUNTUACION)):
            parte = parte.lower()
            if primera:
                parte = _con_mayuscula_inicial(parte)
            partes[i] = parte
        primera = False
    return "".join(partes)


def _es_sigla(palabra: str) -> bool:
    """¿Se conserva en mayúsculas? Unida con «/» o «-», si alguna de sus partes lo es. Si no, si
    trae algo que no es letra (cifras, «=», un acento suelto), si no trae vocales, o si tiene
    hasta tres letras y no es una palabra gramatical ni una común (`_COMUNES`)."""
    if not palabra:
        return False
    if len(partes := _UNIDAS.split(palabra)) > 1:
        return any(_es_sigla(parte) for parte in partes)
    if not palabra.isalpha():
        return True
    minusculas = palabra.lower()
    if not _VOCALES.intersection(minusculas):
        return True
    return len(palabra) <= 3 and minusculas not in _GRAMATICALES | _COMUNES


def _con_mayuscula_inicial(palabra: str) -> str:
    for i, letra in enumerate(palabra):
        if letra.isalpha():
            return palabra[:i] + letra.upper() + palabra[i + 1 :]
    return palabra
