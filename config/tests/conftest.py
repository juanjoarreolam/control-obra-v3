_NAVEGACION = "test_la_navegacion_ofrece_lo_que_abre.py"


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
