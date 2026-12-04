// El filtro de la lista de insumos de la requisición, sin enviar o enviada
// (compras/requisicion.html, por insumo), y del pedido nuevo (compras/nuevo_pedido.html): deja a la vista los insumos cuya clave o descripción
// llevan lo escrito, sin distinguir mayúsculas ni acentos (static/js/para-comparar.js, como el paso
// 1 de «Agregar por insumo»). El elegido (aria-current) no se esconde. Si
// ninguno casa, la lista lo dice. Sin JavaScript el campo no sale y la lista va completa.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var lista = document.querySelector("[data-insumos]");
  var filtro = lista && lista.querySelector("[data-filtro]");
  if (!filtro) {
    return;
  }
  var ninguno = lista.querySelector("[data-ninguno-casa]");
  var renglones = Array.prototype.slice.call(lista.querySelectorAll("[data-renglon-de-insumo]"));

  // Sin mayúsculas ni acentos: «RÍO» y «rio» casan con «Arena de río».
  var normal = window.paraComparar;

  function texto(renglon, marca) {
    var parte = renglon.querySelector(marca);
    return parte ? normal(parte.textContent) : "";
  }

  // En la requisición no va dentro de ningún formulario; en el pedido nuevo sí, y Enter no lo
  // envía.
  filtro.hidden = false;
  filtro.addEventListener("keydown", function (evento) {
    if (evento.key === "Enter") {
      evento.preventDefault();
    }
  });
  filtro.addEventListener("input", function () {
    var escrito = filtro.value.trim();
    var buscado = normal(escrito);
    var casan = 0;
    renglones.forEach(function (renglon) {
      var casa =
        texto(renglon, "[data-clave]").indexOf(buscado) !== -1 ||
        texto(renglon, "[data-nombre]").indexOf(buscado) !== -1;
      if (casa) casan += 1;
      renglon.hidden = !casa && !renglon.querySelector("[aria-current]");
    });
    ninguno.hidden = casan > 0;
    ninguno.textContent = casan > 0 ? "" : "Ningún insumo casa con «" + escrito + "».";
  });
})();
