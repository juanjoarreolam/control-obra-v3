"""`manage.py importar_opus <respaldo>`: genera el archivo de un presupuesto desde un respaldo.

Corre en el equipo del administrador (ADR 0004): restaura el respaldo en el SQL Server de Docker,
arma el presupuesto y escribe el archivo que se sube a la app (formato en
`presupuesto/opus/archivo.py`). No toca la base de la app.
"""

from collections import Counter
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from presupuesto import notas
from presupuesto.opus import sqlserver
from presupuesto.opus.archivo import PresupuestoOpus, Recurso, VariosSalariosBase, escribir
from presupuesto.opus.armado import RespaldoInconsistente, armar, renglones_en_blanco

_EXTENSION = ".presupuesto.json.gz"


class Command(BaseCommand):
    help = (
        "Restaura un respaldo de Opus (.bak o .zip con un .bak) en el SQL Server de Docker y "
        "genera el archivo del presupuesto que se publica en la app."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument("respaldo", type=Path, help="El .bak de Opus o un .zip que lo traiga.")
        parser.add_argument(
            "--salida",
            type=Path,
            help=f"Dónde escribir el archivo (por omisión, junto al respaldo con {_EXTENSION}).",
        )

    def handle(self, *args, respaldo, salida, **opciones):
        respaldo = Path(respaldo)
        if not respaldo.is_file():
            raise CommandError(f"No existe el respaldo {respaldo}.")
        salida = Path(salida) if salida else respaldo.with_name(respaldo.stem + _EXTENSION)
        try:
            conexion = sqlserver.ConexionSqlServer.desde_entorno()
            tablas = sqlserver.leer_respaldo(respaldo, conexion)
            presupuesto = armar(tablas)
        except (RespaldoInconsistente, sqlserver.ErrorDeSqlServer) as error:
            raise CommandError(str(error)) from error
        datos = escribir(presupuesto)
        salida.write_bytes(datos)
        self._resumir(presupuesto)
        self._avisar_sin_salario(presupuesto.sin_salario_base())
        self._avisar_varios_salarios(presupuesto.con_varios_salarios_base())
        self._avisar_en_blanco(renglones_en_blanco(tablas))
        self.stdout.write(f"Archivo: {salida} ({len(datos) / 1024:,.0f} KB)")

    def _resumir(self, presupuesto: PresupuestoOpus) -> None:
        origen = presupuesto.origen
        renglones = presupuesto.renglones
        agrupadores = Counter(r.nivel for r in renglones if r.tipo == "agrupador")
        conceptos = presupuesto.importe_conceptos()
        explosion = sum((i.importe for i in presupuesto.explosion(presupuesto.raiz.id)), Decimal(0))
        diferencia = 100 * (explosion - conceptos) / conceptos if conceptos else Decimal(0)
        por_nivel = " · ".join(f"{nivel}: {n:,}" for nivel, n in sorted(agrupadores.items()))
        self.stdout.write(f"Respaldo: {origen.respaldo} (Opus {origen.version_opus})")
        self.stdout.write(f"Archivo de Opus: fork {origen.recovery_fork_id}")
        self.stdout.write(f"Renglones: {len(renglones):,}")
        self.stdout.write(f"Agrupadores por nivel: {por_nivel}")
        self.stdout.write(f"Conceptos: {sum(r.tipo == 'concepto' for r in renglones):,}")
        self.stdout.write(f"Recursos alcanzables: {len(presupuesto.recursos):,}")
        self.stdout.write(f"Importe de los conceptos: {conceptos:,.2f}")
        self.stdout.write(f"Explosión de insumos: {explosion:,.2f} ({diferencia:+.6f} %)")

    def _avisar_sin_salario(self, categorias: list[Recurso]) -> None:
        """La mano de obra que Opus trae sin salario base: se avisa y el archivo se escribe igual
        (spec #515), para que el administrador la capture en Opus antes de publicar."""
        if not categorias:
            return
        nombres = "; ".join(f"{c.clave} {c.descripcion}" for c in categorias)
        sus = "su salario" if len(categorias) == 1 else "sus salarios"
        self.stdout.write(
            f"Mano de obra sin salario base en Opus: {len(categorias):,} ({nombres}). El respaldo "
            "no se rechaza: su importe a salario base saldrá «no disponible» y toda la obra se "
            f"comparará a salario real en Pagado contra ganado. Captura {sus} en Opus y genera "
            "el archivo otra vez."
        )

    def _avisar_varios_salarios(self, categorias: list[VariosSalariosBase]) -> None:
        """La mano de obra con copias de otro salario base para la misma clave: se avisa y el
        archivo se escribe igual (spec #725); publicar guarda el de la primera copia."""
        if categorias:
            self.stdout.write(notas.varios_salarios_del_importador(categorias))

    def _avisar_en_blanco(self, por_agrupador: dict[str, int]) -> None:
        """Los renglones que quedaron en blanco en Opus no entran al archivo: cuántos son y bajo
        qué agrupadores, para quien los quiera borrar allá."""
        if not por_agrupador:
            return
        if len(por_agrupador) == 1:
            donde = next(iter(por_agrupador))
        else:
            donde = "; ".join(f"{cuantos:,} en {ruta}" for ruta, cuantos in por_agrupador.items())
        total = sum(por_agrupador.values())
        self.stdout.write(f"Renglones en blanco que no entraron: {total:,} ({donde})")
