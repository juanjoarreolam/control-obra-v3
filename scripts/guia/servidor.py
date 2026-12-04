"""El servidor de las capturas, con el reloj en el día de la guía (`HOY`).

    uv run python scripts/guia/servidor.py 127.0.0.1:8000     # lo levanta regenerar.py

La semana en curso del programa, los suministros (que no aceptan una semana pasada), los semáforos
y los «hace 3 días» salen del día en que corre el servidor. Con el reloj real, a las dos semanas
el programa de la demo ya quedó atrás y sus pantallas salen vacías; con `HOY` fijo, cada
actualización ve la misma obra. Las fotos se siguen firmando con la hora real (el envoltorio de
`sembrar_demo`, que se importa antes de viajar) y la sesión dura años, para que el navegador, que
vive en la fecha real, no la dé por vencida.
"""

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sembrar_demo  # django.setup() y el almacenamiento a la hora real: antes de viajar
import time_machine
from django.conf import settings
from django.core.management import call_command

# Un miércoles de la semana del 2 de noviembre: la última que la demo dejó programada.
HOY = datetime.datetime(2026, 11, 4, 10, 0, tzinfo=sembrar_demo.ZONA)


def main() -> None:
    settings.SESSION_COOKIE_AGE = 10 * 365 * 24 * 3600
    with time_machine.travel(HOY, tick=True):
        call_command("runserver", sys.argv[1], use_reloader=False)


if __name__ == "__main__":
    main()
