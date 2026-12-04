// El uso del CFDI del pedido y de la solicitud de cotización: al elegir otra empresa, el campo
// pasa al uso habitual de la elegida, o a «Sin uso del CFDI» si no tiene (o si no se eligió
// ninguna). Compras puede elegir otro después. Sin JavaScript el campo se queda con lo que
// muestra, y eso es lo que se guarda o se imprime.
//
// <select name="uso_del_cfdi" data-usos-habituales='{"<pk de la empresa>": "G01", …}'> en el
// mismo formulario que el <select name="empresa">.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  document.querySelectorAll("select[data-usos-habituales]").forEach(function (uso) {
    var habituales = JSON.parse(uso.dataset.usosHabituales);
    var empresa = uso.form && uso.form.elements.namedItem("empresa");
    if (!empresa) {
      return;
    }
    empresa.addEventListener("change", function () {
      uso.value = habituales[empresa.value] || "";
    });
  });
})();
