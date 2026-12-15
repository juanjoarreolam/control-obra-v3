"""«Revisar la instalación»: lo que la cuenta del script tiene para la tarea de madrugada, sin
descargar nada del SAT ni subir nada a la app.

Con un SAT simulado, una app simulada, unas credenciales de prueba y carpetas temporales
(`sat/tests/dobles.py`): ninguna prueba toca el SAT, la app ni credenciales reales.
"""

from datetime import datetime

import pytest

from sat import servicios
from sat.__main__ import main
from sat.revision import Renglon, revisar
from sat.tests.dobles import AppSimulada, CredencialesDePrueba, RelojSimulado, SatSimulado

CIMA = "CIM150311QX2"
OBRA = "OBR180922LM7"


@pytest.fixture
def reloj():
    return RelojSimulado(datetime(2026, 11, 9, 19, 42))


@pytest.fixture
def sat(reloj):
    return SatSimulado(reloj)


@pytest.fixture
def app():
    return AppSimulada()


@pytest.fixture
def credenciales():
    credenciales = CredencialesDePrueba(
        {"CIMA": "clave-de-cima-7Hq2", "OBRA": "clave-de-obra-9Zt8"}
    )
    credenciales.vencen = {
        "CIMA": datetime(2030, 5, 12, 12, 0),
        "OBRA": datetime(2028, 1, 30, 23, 30),
    }
    return credenciales


@pytest.fixture
def configuracion(tmp_path):
    """El archivo de la configuración, como lo deja el asistente en la cuenta del script."""
    ruta = tmp_path / "configuracion.toml"
    ruta.write_text(
        f"""
carpeta = "trabajo"
app = "https://obra.example.com"
aviso = '{tmp_path / "aviso" / "estado.json"}'

[[empresas]]
clave = "CIMA"
rfc = "{CIMA}"
cer = "efirmas/CIMA.cer"
key = "efirmas/CIMA.key"
arranque = 2026-10-01

[[empresas]]
clave = "OBRA"
rfc = "{OBRA}"
cer = "efirmas/OBRA.cer"
key = "efirmas/OBRA.key"
arranque = 2026-10-20
""",
        encoding="utf-8",
    )
    return ruta


@pytest.fixture
def revisada(configuracion, credenciales, sat, app, reloj):
    """La revisión de la configuración; anota con qué dirección se abrió la app."""
    direcciones = []

    def abrir_app(direccion):
        direcciones.append(direccion)
        return app

    def revisar_ya(ruta=None):
        return revisar(
            ruta or configuracion,
            credenciales=credenciales,
            sat=sat,
            abrir_app=abrir_app,
            reloj=reloj,
        )

    revisar_ya.direcciones = direcciones
    return revisar_ya


def test_dice_que_empresas_hay_hasta_cuando_vale_cada_efirma_y_que_la_app_acepta_el_token(
    revisada, sat, app, tmp_path
):
    revision = revisada()

    assert revision.renglones == (
        Renglon("Empresas", "CIMA y OBRA."),
        Renglon("CIMA", "la e.firma vale hasta el 2030-05-12 y su contraseña guardada la abre."),
        Renglon("OBRA", "la e.firma vale hasta el 2028-01-30 y su contraseña guardada la abre."),
        Renglon("Token de la app", "guardado en el Administrador de credenciales."),
        Renglon("App (https://obra.example.com)", "responde y acepta el token."),
        Renglon("Empresas en la app", "CIMA y OBRA están dadas de alta."),
    )
    assert revision.completa
    # Abrió cada e.firma con su contraseña y tocó la app una vez (control de lo que sigue)...
    assert set(sat.efirmas) == {CIMA, OBRA}
    assert sat.efirmas[CIMA].contrasena == "clave-de-cima-7Hq2"
    assert app.pruebas == 1
    assert revisada.direcciones == ["https://obra.example.com"]
    # ...pero no pidió nada al SAT, no subió nada a la app ni dejó archivos.
    assert sat.llamadas == []
    assert app.envios == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["configuracion.toml"]


def test_de_lo_que_contesta_la_app_dice_solo_las_empresas_sin_pares_ni_uuids(
    revisada, app, configuracion
):
    """La pregunta también trae los pares que el script puede subir y los UUID que la app guarda
    (ADR 0033): la revisión dice lo mismo que antes de ellos."""
    proveedores = ["ROGM750312K45", "AMA0907223T8", "CVA101215AB3"]
    app.pares = {(CIMA, proveedores[0]), (CIMA, proveedores[1]), (OBRA, proveedores[2])}
    uuid = "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    app.guardadas = {uuid}

    revision = revisada()

    assert revision.renglones[-1] == Renglon(
        "Empresas en la app", "CIMA y OBRA están dadas de alta."
    )
    assert revision.completa
    texto = revision.texto(configuracion)
    for dato in (*proveedores, uuid):
        assert dato.lower() not in texto.lower(), dato
    assert app.pruebas == 1  # la misma pregunta, una vez (control)


def test_nombra_la_efirma_sin_contrasena_guardada_y_la_que_su_contrasena_no_abre(
    revisada, credenciales, sat
):
    del credenciales.contrasenas["CIMA"]
    credenciales.contrasenas["OBRA"] = "clave-de-obra-9Zt9"  # mal tecleada al guardarla
    sat.contrasenas[OBRA] = "clave-de-obra-9Zt8"

    revision = revisada()

    assert revision.renglones == (
        Renglon("Empresas", "CIMA y OBRA."),
        Renglon(
            "CIMA",
            "la e.firma no sirve: falta su contraseña en el Administrador de credenciales.",
            falta=True,
        ),
        Renglon("OBRA", "la e.firma no sirve: la contraseña no abre el .key.", falta=True),
        # Lo demás se revisa igual.
        Renglon("Token de la app", "guardado en el Administrador de credenciales."),
        Renglon("App (https://obra.example.com)", "responde y acepta el token."),
        Renglon("Empresas en la app", "CIMA y OBRA están dadas de alta."),
    )
    assert not revision.completa


def test_la_efirma_vencida_falta_y_la_que_vence_en_30_dias_o_menos_se_avisa(
    revisada, credenciales, sat
):
    credenciales.vencen["CIMA"] = datetime(2026, 11, 9, 8, 15)  # hoy, unas horas antes
    credenciales.vencen["OBRA"] = datetime(2026, 12, 9, 10, 0)

    revision = revisada()

    assert revision.renglones[1:3] == (
        Renglon("CIMA", "la e.firma venció el 2026-11-09 08:15: renuévala.", falta=True),
        Renglon(
            "OBRA",
            "la e.firma vence el 2026-12-09, en 30 días: renuévala pronto. Su contraseña "
            "guardada la abre.",
        ),
    )
    # La vencida ni se abre (como en la corrida).
    assert set(sat.efirmas) == {OBRA}


def test_la_que_vence_en_31_dias_no_se_avisa_y_sola_no_deja_incompleta_la_revision(
    revisada, credenciales
):
    credenciales.vencen["CIMA"] = datetime(2026, 12, 10, 0, 5)
    credenciales.vencen["OBRA"] = datetime(2026, 12, 9, 10, 0)

    revision = revisada()

    assert revision.renglones[1].texto == (
        "la e.firma vale hasta el 2026-12-10 y su contraseña guardada la abre."
    )
    assert revision.renglones[2].texto.startswith("la e.firma vence el 2026-12-09, en 30 días")
    assert revision.completa


def test_nombra_por_su_rfc_cada_empresa_de_la_configuracion_que_no_esta_en_la_app(revisada, app):
    app.empresas = {OBRA, "COD150311QX2"}  # CIMA no está, aunque la app tenga otras

    revision = revisada()

    assert revision.renglones[-1] == Renglon(
        "Empresas en la app",
        f"CIMA (RFC {CIMA}) no es empresa de la app: dala de alta en Administración › Empresas; "
        "mientras, sus facturas quedan por reintentar.",
        falta=True,
    )
    assert not revision.completa
    # Con ninguna de las dos, las nombra a ambas.
    app.empresas = {"COD150311QX2"}
    assert revisada().renglones[-1].texto == (
        f"CIMA (RFC {CIMA}) y OBRA (RFC {OBRA}) no son empresas de la app: dalas de alta en "
        "Administración › Empresas; mientras, sus facturas quedan por reintentar."
    )


def test_una_sola_empresa_con_su_rfc_en_minusculas_y_con_espacios_esta_dada_de_alta(
    revisada, app, configuracion
):
    texto = configuracion.read_text(encoding="utf-8")
    sola = texto[: texto.index("[[empresas]]", texto.index("[[empresas]]") + 1)]
    configuracion.write_text(sola.replace(f'rfc = "{CIMA}"', 'rfc = " cim150311 qx2"'), "utf-8")
    app.empresas = {CIMA}

    revision = revisada()

    assert revision.renglones[-1] == Renglon("Empresas en la app", "CIMA está dada de alta.")
    assert revision.completa


def test_sin_token_guardado_lo_nombra_y_aun_asi_dice_si_la_app_responde(revisada, app):
    app.token_guardado = False

    revision = revisada()

    assert revision.renglones[-2:] == (
        Renglon(
            "Token de la app",
            "no está guardado en el Administrador de credenciales: genéralo en «Subir facturas» "
            "y guárdalo en esta cuenta.",
            falta=True,
        ),
        Renglon("App (https://obra.example.com)", "responde."),
    )
    assert app.pruebas == 1
    assert not revision.completa


@pytest.mark.parametrize(
    ("falla", "renglon"),
    [
        (
            "rechaza_el_token_en_la_pregunta",
            Renglon(
                "App (https://obra.example.com)",
                "responde, pero no acepta el token (contestó 401): genera otro en «Subir "
                "facturas» y guárdalo en esta cuenta.",
                falta=True,
            ),
        ),
        (
            "pregunta_sin_respuesta",
            Renglon(
                "App (https://obra.example.com)",
                "no responde (sin conexión: ConnectionError).",
                falta=True,
            ),
        ),
    ],
    ids=["token rechazado", "sin respuesta"],
)
def test_nombra_la_app_que_no_acepta_el_token_o_no_responde(revisada, app, falla, renglon):
    setattr(app, falla, 1)

    revision = revisada()

    assert revision.renglones[-2:] == (
        Renglon("Token de la app", "guardado en el Administrador de credenciales."),
        renglon,
    )
    assert not revision.completa
    assert app.envios == []


def test_una_direccion_de_la_app_sin_https_falta_y_no_se_toca(revisada, app, configuracion):
    configuracion.write_text(
        configuracion.read_text(encoding="utf-8").replace(
            'app = "https://obra.example.com"', 'app = "http://obra.example.com"'
        ),
        encoding="utf-8",
    )

    revision = revisada()

    assert revision.renglones[-1] == Renglon(
        "App (http://obra.example.com)",
        "la dirección debe empezar con https://: sin cifrar no se le manda el token.",
        falta=True,
    )
    assert not revision.completa
    assert app.pruebas == 0
    # Control: lo demás se revisa igual.
    assert revision.renglones[-2] == Renglon(
        "Token de la app", "guardado en el Administrador de credenciales."
    )


@pytest.mark.parametrize(
    ("contenido", "texto"),
    [
        (None, "no está en {ruta}."),
        (
            'carpeta = "trabajo"\napp = https://obra.example.com\n',
            "no es TOML válido: Invalid value (at line 2, column 7).",
        ),
        ('carpeta = "trabajo"\naviso = "estado.json"\nempresas = []\n', "le falta «app»."),
    ],
    ids=["no existe", "no es TOML", "sin app"],
)
def test_una_configuracion_que_no_se_lee_lo_nombra_y_no_revisa_mas(
    revisada, app, tmp_path, contenido, texto
):
    ruta = tmp_path / "otra.toml"
    if contenido is not None:
        ruta.write_text(contenido, encoding="utf-8")

    revision = revisada(ruta)

    assert revision.renglones == (Renglon("Configuración", texto.format(ruta=ruta), falta=True),)
    assert not revision.completa
    assert app.pruebas == 0


def test_una_configuracion_sin_empresas_lo_nombra_y_revisa_la_app(revisada, app, tmp_path):
    ruta = tmp_path / "sin-empresas.toml"
    ruta.write_text(
        'carpeta = "trabajo"\napp = "https://obra.example.com"\naviso = "estado.json"\n'
        "empresas = []\n",
        encoding="utf-8",
    )

    revision = revisada(ruta)

    # Sin empresas que comparar con las de la app.
    assert revision.renglones == (
        Renglon("Empresas", "ninguna en la configuración.", falta=True),
        Renglon("Token de la app", "guardado en el Administrador de credenciales."),
        Renglon("App (https://obra.example.com)", "responde y acepta el token."),
    )
    assert not revision.completa


def test_python_m_sat_revisar_escribe_la_revision_y_termina_con_error_si_falta_algo(
    configuracion, credenciales, sat, app, reloj, monkeypatch, capsys
):
    """La entrada por línea de comandos, con los servicios de verdad cambiados por los dobles."""
    monkeypatch.setattr(servicios, "CredencialesDeWindows", lambda: credenciales)
    monkeypatch.setattr(servicios, "SatDescargaMasiva", lambda: sat)
    monkeypatch.setattr(servicios, "AppPorHttp", lambda direccion: app)
    monkeypatch.setattr(servicios, "RelojDeLaMaquina", lambda: reloj)

    assert main(["revisar", str(configuracion)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"Revisión de la instalación, con la configuración de {configuracion}:",
        "  [ok]    Empresas: CIMA y OBRA.",
        "  [ok]    CIMA: la e.firma vale hasta el 2030-05-12 y su contraseña guardada la abre.",
        "  [ok]    OBRA: la e.firma vale hasta el 2028-01-30 y su contraseña guardada la abre.",
        "  [ok]    Token de la app: guardado en el Administrador de credenciales.",
        "  [ok]    App (https://obra.example.com): responde y acepta el token.",
        "  [ok]    Empresas en la app: CIMA y OBRA están dadas de alta.",
        "Todo en orden: la tarea de madrugada tiene lo que necesita.",
    ]

    app.empresas.discard(OBRA)
    assert main(["revisar", str(configuracion)]) == 1
    assert capsys.readouterr().out.splitlines()[-2:] == [
        f"  [FALTA] Empresas en la app: OBRA (RFC {OBRA}) no es empresa de la app: dala de alta en "
        "Administración › Empresas; mientras, sus facturas quedan por reintentar.",
        "Falta algo: corrígelo y vuelve a correr la revisión.",
    ]
    app.empresas.add(OBRA)

    del credenciales.contrasenas["OBRA"]
    assert main(["revisar", str(configuracion)]) == 1
    salida = capsys.readouterr().out.splitlines()
    assert salida[3] == (
        "  [FALTA] OBRA: la e.firma no sirve: falta su contraseña en el Administrador de "
        "credenciales."
    )
    assert salida[-1] == "Falta algo: corrígelo y vuelve a correr la revisión."
    # Nada de lo que revisó tocó el SAT ni subió algo a la app.
    assert sat.llamadas == []
    assert app.envios == []
