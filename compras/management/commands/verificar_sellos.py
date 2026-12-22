"""`manage.py verificar_sellos`: los comprobantes guardados cuyo sello no pasa, y los que no tienen
su XML en el bucket (`compras.sellos_guardados`, ADR 0037). Solo lee.

Se corre una vez en Render, en la consola del web, después de desplegar la verificación del sello;
en local, contra la base de Docker.
"""

from django.core.management.base import BaseCommand

from compras.sellos_guardados import renglones, revisar


class Command(BaseCommand):
    help = (
        "Lista los comprobantes guardados cuyo sello no coincide con su contenido, con su motivo, "
        "y aparte los que no tienen su XML en el bucket. No cambia nada."
    )

    def handle(self, *args, **opciones):
        for renglon in renglones(revisar()):
            self.stdout.write(renglon)
