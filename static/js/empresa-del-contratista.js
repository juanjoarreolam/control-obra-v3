// La empresa del alta de un contrato con contratista: al elegir el contratista, el campo pasa a la
// última empresa usada con él, en cualquier obra, o a «Elige la empresa» si no tiene ninguna
// (subcontratos.contratos.empresa_propuesta). Control de obra puede elegir otra después. Sin
// JavaScript el campo se queda con lo que muestra.
//
// <select name="empresa" data-empresas-propuestas='{"<pk del contratista>": <pk de la empresa>, …}'>
// en el mismo formulario que el <select name="contratista">.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  document.querySelectorAll("select[data-empresas-propuestas]").forEach(function (empresa) {
    var propuestas = JSON.parse(empresa.dataset.empresasPropuestas);
    var contratista = empresa.form && empresa.form.elements.namedItem("contratista");
    if (!contratista) {
      return;
    }
    contratista.addEventListener("change", function () {
      var propuesta = propuestas[contratista.value];
      empresa.value = propuesta === undefined ? "" : String(propuesta);
    });
  });
})();
