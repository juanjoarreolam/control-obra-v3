// La hoja de impresión de la explosión de insumos (presupuesto/impresion_de_la_explosion.html):
// al abrirla se abre el diálogo de imprimir del navegador, que también la guarda como PDF. La hoja
// no lleva controles, así que sin JavaScript se imprime igual con Ctrl+P.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  window.addEventListener("load", function () {
    window.print();
  });
})();
