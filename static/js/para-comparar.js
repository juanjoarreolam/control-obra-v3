// Para comparar un texto sin mayúsculas ni acentos: «RÍO», «río» y «rio» son lo mismo. La página
// la carga antes que los scripts que la usan (los filtros de insumos por clave o descripción).
//
//   paraComparar(texto) -> el texto sin acentos, en minúsculas y sin espacios en las orillas
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  window.paraComparar = function (texto) {
    return texto
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .trim();
  };
})();
