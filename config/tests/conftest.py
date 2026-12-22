import pytest

from config.tests import barrido as del_barrido
from config.tests.mundo import armado

_NAVEGACION = "test_la_navegacion_ofrece_lo_que_abre.py"


@pytest.fixture(scope="module")
def barrido(django_db_setup, django_db_blocker):
    """El mundo con el cobro encendido y su recorrido (`config.tests.barrido`), una vez por
    archivo: cada actor del barrido vive en el suyo, para que se repartan entre las partes del CI
    y los procesos de xdist."""
    with armado(django_db_blocker, COBRO_AL_CLIENTE=True) as memoria:
        yield del_barrido.armar_y_recorrer(memoria)


def pytest_collection_modifyitems(items):
    """La prueba de la navegación arma su `mundo` una vez por estado del interruptor «Cobro al
    cliente» y parametriza sus casos con los de los dos estados; aquí se quitan, en silencio, las
    combinaciones que no van (#496). La regla es `corre`, en el archivo de la navegación."""
    items[:] = [item for item in items if _corre(item)]


def _corre(item) -> bool:
    callspec = getattr(item, "callspec", None)
    if item.path.name != _NAVEGACION or callspec is None:
        return True
    return item.module.corre(item.originalname, callspec.params)
