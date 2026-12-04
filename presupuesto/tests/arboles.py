"""Árboles chicos en memoria para probar las reglas del árbol sin base de datos.

    arbol('''
        1 Obra
          2 Presupuesto
            20 Entrega de Edificio 1
              21 Muros
                - 22 Muro
    ''')

Cada línea es un renglón: su ID (el del `Renglon` y el de Opus) y su nombre; con «- » delante,
un concepto. La primera línea es la raíz (`Nivel` -1) y cada dos espacios de sangría bajan un
nivel, como en Opus (nivel = el del padre + 1). Los conceptos con el mismo nombre son el mismo
concepto de Opus (el mismo recurso). Los montos van en cero.
"""

from decimal import Decimal

from presupuesto.models import TipoDeRenglon
from presupuesto.versiones import Arbol, Nodo

SINTETICO = """
    1 Arboleda sintético
      2 Presupuesto
        3 Vivienda vertical
          20 Entrega de Edificio 1
            23 Cimentación
              - 24 Firme
            21 Muros
              - 22 Muro
          10 Entrega de Edificio 2
            13 Cimentación
              - 14 Firme
            11 Muros
              - 12 Muro
          30 Entrega de Edificio 3
            33 Cimentación
              - 34 Firme
            31 Muros
              - 32 Muro
"""
"""El árbol del respaldo sintético (`opus_sintetico`): los edificios en el nivel 2."""


def arbol(esquema: str) -> Arbol:
    lineas = [linea for linea in esquema.splitlines() if linea.strip()]
    margen = len(lineas[0]) - len(lineas[0].lstrip())
    nodos: list[Nodo] = []
    abiertos: list[Nodo] = []  # la cadena de ancestros del renglón actual
    recursos: dict[str, int] = {}  # el recurso de Opus de cada nombre de concepto
    for numero, linea in enumerate(lineas):
        sangria = len(linea) - len(linea.lstrip()) - margen
        if sangria % 2 or sangria // 2 > len(abiertos) or (numero and sangria == 0):
            raise ValueError(f"Sangría inválida en «{linea.strip()}».")
        del abiertos[sangria // 2 :]
        texto = linea.strip()
        concepto = texto.startswith("- ")
        renglon_id, _, nombre = texto.removeprefix("- ").partition(" ")
        padre = abiertos[-1] if abiertos else None
        if padre is not None and padre.es_concepto:
            raise ValueError(f"«{nombre}» cuelga de un concepto.")
        tipo = (
            TipoDeRenglon.RAIZ
            if padre is None
            else TipoDeRenglon.CONCEPTO
            if concepto
            else TipoDeRenglon.AGRUPADOR
        )
        nodo = Nodo(
            renglon_id=int(renglon_id),
            opus_id=int(renglon_id),
            padre_id=None if padre is None else padre.renglon_id,
            tipo=tipo,
            nivel=len(abiertos) - 1,
            indice=len([n for n in nodos if padre and n.padre_id == padre.renglon_id]) + 1,
            clave="",
            descripcion=nombre,
            unidad="",
            cantidad=Decimal(0),
            precio_unitario=Decimal(0),
            total=Decimal(0),
            nuevo=False,
            recurso_id=recursos.setdefault(nombre, len(recursos) + 1) if concepto else None,
        )
        nodos.append(nodo)
        abiertos.append(nodo)
    return Arbol(nodos)
