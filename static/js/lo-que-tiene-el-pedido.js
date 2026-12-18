// «Lo que tiene el pedido» en «Pedidos por facturar» (ticket #154 de la spec #150;
// compras/templates/compras/_lo_que_tiene_el_pedido.html). El servidor lo pinta plegado. Desde
// 64rem este script lo abre y no lo deja plegar: va junto a las facturas por ligar, pegajoso (el CSS
// de static/css/app.css, que sin este script también muestra su contenido). Por debajo, en el
// celular, va plegado arriba de ellas y se despliega al tocarlo, también sin JavaScript. No calcula
// nada: lo que dice lo pinta el servidor.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var plegable = document.querySelector("[data-lo-que-tiene]");
  if (!plegable) {
    return;
  }
  var rotulo = plegable.querySelector("summary");
  var escritorio = window.matchMedia("(min-width: 64rem)");

  // En el escritorio, abierto y su rótulo fuera del tabulador: no es un control.
  function acomodar() {
    plegable.open = escritorio.matches;
    if (escritorio.matches) {
      rotulo.setAttribute("tabindex", "-1");
    } else {
      rotulo.removeAttribute("tabindex");
    }
  }

  rotulo.addEventListener("click", function (evento) {
    if (escritorio.matches) {
      evento.preventDefault();
    }
  });
  escritorio.addEventListener("change", acomodar);
  acomodar();
})();
