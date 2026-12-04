"""`manage.py avisar_sin_programa`: el aviso diario de obra sin programa (`programa.avisos`).

Lo corre cada mañana el cron de `render.yaml`; en local, contra la base de Docker.
"""

from django.core.management.base import BaseCommand

from programa.avisos import avisar_sin_programa


class Command(BaseCommand):
    help = (
        "Avisa a quienes capturan el programa, a control de obra y a dirección de cada obra a "
        "la que le falta el programa de la semana siguiente o de la de después."
    )

    def handle(self, *args, **opciones):
        emitidos = avisar_sin_programa()
        if not emitidos:
            self.stdout.write("Ninguna obra sin programa.")
            return
        for aviso in emitidos:
            self.stdout.write(f"{aviso.obra}: {aviso.texto}")
