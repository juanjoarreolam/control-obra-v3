// El encabezado de la versión base en Publicar presupuesto (presupuesto/revisar.html, ticket #741):
// «Versión base de «…»» dice lo que dice el campo del nombre, sin espacios a los lados, que es el
// nombre con que se publicaría. Con el campo vacío dice el nombre del proyecto en Opus, que la
// plantilla le da en data-nombre-de-la-version. Lo cambia al escribir y cuando
// recargar-al-elegir.js pone lo conservado, que avisa con `input`. Sin el campo (versión nueva de
// un presupuesto, o la revisión con un error que esconde el formulario), no cambia nada.
//
// Es mejora progresiva: sin JavaScript, el encabezado dice lo que pintó el servidor.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var nombre = document.querySelector("[data-publicar] input[name=nombre]");
  var encabezado = document.querySelector("[data-nombre-de-la-version]");
  if (!nombre || !encabezado) {
    return;
  }

  function escribir() {
    encabezado.textContent =
      nombre.value.trim() || encabezado.getAttribute("data-nombre-de-la-version");
  }

  nombre.addEventListener("input", escribir);
  // Al volver con «Atrás», el navegador puede devolver al campo lo que se escribió.
  window.addEventListener("pageshow", escribir);
})();
