"""La configuración del script, de su archivo TOML."""

from datetime import date

from sat.configuracion import Configuracion, Empresa, leer


def test_lee_la_carpeta_la_app_el_aviso_y_cada_empresa_con_rutas_relativas_al_archivo(tmp_path):
    otra = tmp_path / "respaldo" / "OBRA.key"
    ruta = tmp_path / "perfil" / "configuracion.toml"
    ruta.parent.mkdir()
    ruta.write_text(
        f"""
carpeta = "trabajo"
app = "https://obra.example.com"
aviso = '{tmp_path / "aviso" / "estado.json"}'

[[empresas]]
clave = "CIMA"
rfc = "CIM150311QX2"
cer = "efirmas/CIMA.cer"
key = "efirmas/CIMA.key"
arranque = 2026-10-01

[[empresas]]
clave = "OBRA"
rfc = "OBR180922LM7"
cer = "efirmas/OBRA.cer"
key = '{otra}'
arranque = 2026-10-20
""",
        encoding="utf-8",
    )

    perfil = tmp_path / "perfil"
    assert leer(ruta) == Configuracion(
        carpeta=perfil / "trabajo",
        app="https://obra.example.com",
        aviso=tmp_path / "aviso" / "estado.json",
        empresas=(
            Empresa(
                "CIMA",
                "CIM150311QX2",
                perfil / "efirmas" / "CIMA.cer",
                perfil / "efirmas" / "CIMA.key",
                date(2026, 10, 1),
            ),
            Empresa(
                "OBRA", "OBR180922LM7", perfil / "efirmas" / "OBRA.cer", otra, date(2026, 10, 20)
            ),
        ),
    )


def test_el_rfc_de_cada_empresa_queda_en_mayusculas_y_sin_espacios(tmp_path):
    """Como lo guarda la app: así se compara con sus empresas y así se busca en el SAT."""
    ruta = tmp_path / "configuracion.toml"
    ruta.write_text(
        """
carpeta = "trabajo"
app = "https://obra.example.com"
aviso = "estado.json"

[[empresas]]
clave = "CIMA"
rfc = " cim 150311 qx2 "
cer = "CIMA.cer"
key = "CIMA.key"
arranque = 2026-10-01

[[empresas]]
clave = "OBRA"
rfc = "OBR180922LM7"
cer = "OBRA.cer"
key = "OBRA.key"
arranque = 2026-10-20
""",
        encoding="utf-8",
    )

    assert [e.rfc for e in leer(ruta).empresas] == ["CIM150311QX2", "OBR180922LM7"]
