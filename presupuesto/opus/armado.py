"""Armado del presupuesto a partir de las tablas leídas de un respaldo de Opus."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from presupuesto.opus.archivo import (
    LineaDeExplosion,
    Origen,
    PresupuestoOpus,
    Recurso,
    Renglon,
    es_porcentaje,
)

# Equipo con costo horario: su matriz (operador, consumos) no se explota; es un insumo hoja.
_EQUIPO_CON_COSTO_HORARIO = 5
# La explosión de todo el presupuesto debe cuadrar con Σ Total de los conceptos a ±0.01 %. No cuadra
# al centavo porque Opus redondea a 2 decimales cada línea de matriz anidada.
TOLERANCIA_EXPLOSION = Decimal("0.0001")


class RespaldoInconsistente(Exception):
    """El respaldo no tiene la forma que el importador espera; no se genera archivo."""


_TIPOS_RENGLON = {1: "agrupador", 2: "concepto", 3: "raiz"}


@dataclass(frozen=True)
class TablasOpus:
    """Lo que el importador lee de un respaldo restaurado, con los nombres de columna de Opus.

    - `respaldo`: `RESTORE HEADERONLY` (`FamilyGUID`, `RecoveryForkID`, `BindingID`,
      `DatabaseName`, `DatabaseCreationDate`, `BackupFinishDate`) más `Archivo` y `Sha256` del .bak.
    - `proyecto`: `ProyectoPropuesta` ⋈ `HojaDePresupuesto` (`RenglonRaizId`, `ImporteTotal`) ⋈
      `DataBaseConfig.Version`.
    - `renglones`: todo `RenglonDePresupuesto`.
    - `recursos`: todo `Recurso`, con `NaturalezaDeRecurso.Alias` como `Naturaleza`.
    - `componentes`: todo `RecursoComponente` (las líneas de las matrices).
    - `mano_de_obra`: de `ManoDeObra`, `RecursoId`, `SalarioBase` y `FactorDeSalarioReal` de cada
      categoría y cuadrilla (las cuadrillas traen FSR 1).
    """

    respaldo: dict
    proyecto: dict
    renglones: list[dict]
    recursos: list[dict]
    componentes: list[dict]
    mano_de_obra: list[dict]


def armar(tablas: TablasOpus) -> PresupuestoOpus:
    recursos = {f["RecursoId"]: f for f in tablas.recursos}
    salarios = {f["RecursoId"]: f for f in tablas.mano_de_obra}
    renglones, _ = _recorrer(tablas, recursos)
    explosion = _Explosion(recursos, tablas.componentes)
    conceptos = {r.recurso_id for r in renglones if r.tipo == "concepto"}
    explosion_por_unidad = {rid: explosion.por_unidad(rid) for rid in sorted(conceptos)}
    presupuesto = PresupuestoOpus(
        origen=_origen(tablas.respaldo, tablas.proyecto),
        renglones=tuple(renglones),
        recursos={
            rid: _recurso(recursos[rid], salarios.get(rid, {}))
            for rid in explosion.alcanzables(conceptos)
        },
        explosion_por_unidad=explosion_por_unidad,
    )
    _validar_totales(presupuesto, tablas.proyecto["ImporteTotal"])
    return presupuesto


def renglones_en_blanco(tablas: TablasOpus) -> dict[str, int]:
    """Cuántos renglones en blanco trae el respaldo bajo cada agrupador, por la ruta del
    agrupador (`_ruta`) y en el orden del árbol: los que `armar` deja fuera del presupuesto."""
    return _recorrer(tablas, {f["RecursoId"]: f for f in tablas.recursos})[1]


def _recorrer(
    tablas: TablasOpus, recursos: dict[int, dict]
) -> tuple[list[Renglon], dict[str, int]]:
    """Los renglones del presupuesto en preorden (cada padre antes de sus hijos, los hermanos por
    su `Indice`) y, aparte, cuántos renglones en blanco quedaron fuera bajo cada agrupador.

    Un renglón en blanco es un renglón de concepto sin recurso al que nadie le capturó nada
    (`_lo_capturado`): no entra al presupuesto y sus hermanos conservan su `Indice` (#527). Al
    que sí le capturaron algo no se le adivina el concepto: el respaldo se rechaza diciendo dónde
    está cada uno, como se ve en Opus.
    """
    por_padre: dict[int | None, list[dict]] = {}
    for fila in tablas.renglones:
        por_padre.setdefault(fila["RenglonPadreId"], []).append(fila)

    def hijos(renglon_id: int) -> list[dict]:
        return sorted(por_padre.get(renglon_id, []), key=lambda f: f["Indice"])

    raiz = next(
        f
        for f in tablas.renglones
        if f["RenglonDePresupuestoId"] == tablas.proyecto["RenglonRaizId"]
    )
    armados: dict[int, Renglon] = {}
    en_blanco: dict[str, int] = {}
    rechazos: list[str] = []
    pendientes = [raiz]
    while pendientes:
        fila = pendientes.pop()
        if _es_concepto_sin_recurso(fila):
            ruta = _ruta(armados, fila["RenglonPadreId"])
            capturado = _lo_capturado(fila)
            if capturado:
                lugar = _lugar(fila, hijos(fila["RenglonPadreId"]), armados)
                rechazos.append(
                    f"{ruta}: el renglón {lugar} no tiene concepto pero trae {capturado}."
                )
            else:
                en_blanco[ruta] = en_blanco.get(ruta, 0) + 1
            continue
        armados[fila["RenglonDePresupuestoId"]] = _renglon(
            fila, recursos.get(fila["RecursoConceptoId"], {})
        )
        pendientes.extend(reversed(hijos(fila["RenglonDePresupuestoId"])))
    if len(rechazos) == 1:
        raise RespaldoInconsistente(f"{rechazos[0]} Complétalo o bórralo en Opus.")
    if rechazos:
        raise RespaldoInconsistente("\n".join([*rechazos, "Complétalos o bórralos en Opus."]))
    sueltos = len(tablas.renglones) - len(armados) - sum(en_blanco.values())
    if sueltos:
        raise RespaldoInconsistente(f"{sueltos} renglones no cuelgan de la raíz del presupuesto.")
    return list(armados.values()), en_blanco


def _es_concepto_sin_recurso(fila: dict) -> bool:
    es_concepto = _TIPOS_RENGLON[fila["TipoRenglonPresupuesto"]] == "concepto"
    return es_concepto and fila["RecursoConceptoId"] is None


def _lo_capturado(fila: dict) -> str:
    """Lo que alguien le escribió a un renglón de concepto sin recurso, como lo dice el rechazo;
    vacío si quedó en blanco. Solo espacios no es texto, y cero o nulo no es número."""
    descripcion, clave, unidad = (
        (fila[columna] or "").strip()
        for columna in ("Descripcion", "ClaveDeRenglon", "UnidadMedida")
    )
    partes = [
        descripcion and f"«{descripcion}»",
        clave and f"clave {clave}",
        unidad and f"unidad {unidad}",
        *(
            fila[columna] and f"{nombre} {fila[columna].normalize():,f}"
            for columna, nombre in (
                ("Cantidad", "cantidad"),
                ("PrecioUnitario", "precio unitario"),
                ("Total", "total"),
            )
        ),
    ]
    return ", ".join(parte for parte in partes if parte)


def _lugar(fila: dict, hermanos: list[dict], armados: dict[int, Renglon]) -> str:
    """Dónde está el renglón entre sus hermanos, contando los que están en blanco, y cuál lleva
    antes: «2 (después de C-FIRME)». El anterior en blanco no tiene con qué nombrarse."""
    lugar = next(i for i, hermano in enumerate(hermanos) if hermano is fila)
    if not lugar:
        return "1"
    anterior = armados.get(hermanos[lugar - 1]["RenglonDePresupuestoId"])
    nombre = anterior and (anterior.clave or anterior.descripcion)
    return f"{lugar + 1} (después de {nombre or 'otro renglón en blanco'})"


def _ruta(armados: dict[int, Renglon], renglon_id: int | None) -> str:
    """Los agrupadores desde el Nivel 1 de Opus hasta el renglón dado, cada uno con su clave y
    su descripción: «LOTE 4 MANZANA 73 › 2 CIMENTACION.». Más arriba del Nivel 1, solo él."""
    ruta: list[str] = []
    renglon = armados.get(renglon_id)
    while renglon is not None and (renglon.nivel >= 1 or not ruta):
        nombre = " ".join(parte for parte in (renglon.clave, renglon.descripcion) if parte)
        ruta.append(nombre or "(sin nombre)")
        renglon = armados.get(renglon.padre_id)
    return " › ".join(reversed(ruta))


def _validar_totales(presupuesto: PresupuestoOpus, importe_total: Decimal) -> None:
    conceptos = presupuesto.importe_conceptos()
    if conceptos != importe_total:
        raise RespaldoInconsistente(
            f"Σ Total de los conceptos ({conceptos}) no suma el importe total de la hoja "
            f"({importe_total})."
        )
    explotado = sum((i.importe for i in presupuesto.explosion(presupuesto.raiz.id)), Decimal(0))
    if abs(explotado - conceptos) > conceptos * TOLERANCIA_EXPLOSION:
        raise RespaldoInconsistente(
            f"La explosión no cuadra: suma {explotado:.2f} contra {conceptos:.2f} de los conceptos "
            f"(tolerancia ±{TOLERANCIA_EXPLOSION:%})."
        )


class _Explosion:
    """Explosión de insumos por unidad de cada recurso, recursiva por sus matrices.

    Baja por `RecursoComponente` mientras el componente tenga líneas de matriz y no sea equipo con
    costo horario. El importe de cada insumo hoja es el `Total` de su línea por el producto de las
    cantidades de las matrices de arriba; en unidades en porcentaje (`(%)mo`) no hay cantidad.
    """

    def __init__(self, recursos: dict[int, dict], componentes: list[dict]):
        self._recursos = recursos
        self._lineas: dict[int, list[dict]] = {}
        for linea in componentes:
            self._lineas.setdefault(linea["MatrizDeRecursosId"], []).append(linea)
        self._hechas: dict[int, tuple[LineaDeExplosion, ...]] = {}

    def por_unidad(
        self, recurso_id: int, camino: tuple[int, ...] = ()
    ) -> tuple[LineaDeExplosion, ...]:
        if recurso_id in self._hechas:
            return self._hechas[recurso_id]
        if recurso_id in camino:
            claves = " → ".join(self._recursos[r]["Clave"] for r in (*camino, recurso_id))
            raise RespaldoInconsistente(f"Hay un ciclo en las matrices: {claves}.")
        acumulado: dict[int, list] = {}
        for linea in self._lineas.get(recurso_id, []):
            componente = linea["RecursoId"]
            if self._es_hoja(componente):
                partes = [(componente, linea["Cantidad"], linea["Total"])]
            else:
                partes = [
                    (
                        sub.recurso_id,
                        _por(linea["Cantidad"], sub.cantidad),
                        linea["Cantidad"] * sub.importe,
                    )
                    for sub in self.por_unidad(componente, (*camino, recurso_id))
                ]
            for insumo, cantidad, importe in partes:
                suma = acumulado.setdefault(insumo, [Decimal(0), Decimal(0)])
                suma[0] = None if self._en_porcentaje(insumo) else suma[0] + cantidad
                suma[1] += importe
        resultado = tuple(
            LineaDeExplosion(insumo, cantidad, importe)
            for insumo, (cantidad, importe) in sorted(acumulado.items())
        )
        self._hechas[recurso_id] = resultado
        return resultado

    def alcanzables(self, conceptos: set[int]) -> list[int]:
        """Los conceptos y todo lo que cuelga de sus matrices (aunque la explosión no lo baje)."""
        vistos = set(conceptos)
        pendientes = list(conceptos)
        while pendientes:
            for linea in self._lineas.get(pendientes.pop(), []):
                if linea["RecursoId"] not in vistos:
                    vistos.add(linea["RecursoId"])
                    pendientes.append(linea["RecursoId"])
        return sorted(vistos)

    def _es_hoja(self, recurso_id: int) -> bool:
        tipo = self._recursos[recurso_id]["TipoRecurso"]
        return tipo == _EQUIPO_CON_COSTO_HORARIO or not self._lineas.get(recurso_id)

    def _en_porcentaje(self, recurso_id: int) -> bool:
        return es_porcentaje(self._recursos[recurso_id]["UnidadMedida"] or "")


def _por(factor: Decimal, cantidad: Decimal | None) -> Decimal | None:
    return None if cantidad is None else factor * cantidad


def _origen(respaldo: dict, proyecto: dict) -> Origen:
    return Origen(
        respaldo=respaldo["Archivo"],
        sha256=respaldo["Sha256"],
        family_guid=_guid(respaldo["FamilyGUID"]),
        recovery_fork_id=_guid(respaldo["RecoveryForkID"]),
        binding_id=_guid(respaldo["BindingID"]),
        nombre_base=respaldo["DatabaseName"],
        fecha_creacion_base=_fecha(respaldo["DatabaseCreationDate"]),
        fecha_respaldo=_fecha(respaldo["BackupFinishDate"]),
        proyecto_id=proyecto["ProyectoPropuestaId"],
        proyecto=proyecto["Nombre"] or "",
        hoja_id=proyecto["HojaDePresupuestoId"],
        version_opus=proyecto["Version"],
    )


def _guid(valor) -> str:
    return str(valor if isinstance(valor, uuid.UUID) else uuid.UUID(str(valor)))


def _fecha(valor) -> str:
    return valor.isoformat() if isinstance(valor, datetime) else str(valor)


def _recurso(fila: dict, salario: dict) -> Recurso:
    """`salario` es su fila de `ManoDeObra`; los recursos que no son mano de obra no la tienen."""
    return Recurso(
        id=fila["RecursoId"],
        clave=fila["Clave"],
        descripcion=fila["Descripcion"] or "",
        unidad=fila["UnidadMedida"] or "",
        tipo=fila["TipoRecurso"],
        naturaleza=fila["Naturaleza"],
        costo=fila["CostoUnitario"],
        salario_base=salario.get("SalarioBase"),
        fsr=salario.get("FactorDeSalarioReal"),
    )


def _renglon(fila: dict, recurso: dict) -> Renglon:
    """En los conceptos, Opus deja vacía la clave (y a veces la unidad): vienen del recurso."""
    return Renglon(
        id=fila["RenglonDePresupuestoId"],
        padre_id=fila["RenglonPadreId"],
        indice=fila["Indice"],
        nivel=fila["Nivel"],
        tipo=_TIPOS_RENGLON[fila["TipoRenglonPresupuesto"]],
        clave=recurso.get("Clave") or fila["ClaveDeRenglon"],
        descripcion=fila["Descripcion"] or recurso.get("Descripcion") or "",
        unidad=recurso.get("UnidadMedida") or fila["UnidadMedida"],
        recurso_id=fila["RecursoConceptoId"],
        cantidad=fila["Cantidad"],
        precio_unitario=fila["PrecioUnitario"],
        total=fila["Total"],
    )
