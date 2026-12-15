"""La corrida de madrugada, en la cuenta de Windows del script: baja del SAT las facturas
recibidas (`sat.descarga`), sube a la app lo que la regla le deja subir y aún no le ha contestado
(`sat.subida`; lo demás queda en resguardo) y deja el estado para el aviso (`sat.aviso`). Lo de
las dos primeras queda en una sola sección del registro de corridas.

Si la descarga entera no corre (su estado no se lee, algo que no se esperaba), la subida corre
igual, y al revés; lo que no corrió queda en el estado como falla de cada empresa o de la app, y
`recordar` lo avisa como cualquier otra."""

from sat import aviso
from sat.configuracion import Configuracion
from sat.descarga import Credenciales, Registro, Reloj, Reporte, Sat, descargar
from sat.subida import App, Entrega, subir


def correr(
    configuracion: Configuracion, *, sat: Sat, credenciales: Credenciales, app: App, reloj: Reloj
) -> None:
    inicio = reloj.ahora()
    registro = Registro(configuracion.carpeta / "registro.txt", reloj)
    try:
        try:
            reportes = descargar(
                configuracion, sat=sat, credenciales=credenciales, reloj=reloj, registro=registro
            )
        except Exception as error:  # la subida corre igual
            reportes = {}
            for empresa in configuracion.empresas:
                reportes[empresa.clave] = Reporte(fallas=[_no_corrio("la descarga", error)])
                registro.anotar(empresa, _no_corrio("la descarga", error))
        try:
            entrega = subir(configuracion, app=app, registro=registro)
        except Exception as error:  # el estado se escribe igual
            entrega = Entrega(fallas=[_no_corrio("la subida", error)])
            registro.anotar_de("app", _no_corrio("la subida", error))
    finally:
        registro.cerrar()
    aviso.escribir(configuracion, inicio, reportes, entrega)


def _no_corrio(que: str, error: Exception) -> str:
    return f"{que} no corrió ({type(error).__name__}: {error})."
