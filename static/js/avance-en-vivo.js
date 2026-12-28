// El % en vivo de una captura de avance en cantidad (ADR 0031), en el control del valor de la
// partida en un lote y del saldo inicial (avance/templates/avance/_valor_de_avance.html): al escribir
// la cantidad acumulada hecha, junto a su total se lee el % al que la convierte el servidor. Con la
// regla de `avance.reglas.porcentaje_de`: 100 solo si la cantidad llega al total; si no,
// cantidad × 100 ÷ total truncado. En aritmética entera escalada (BigInt, en millonésimas, los
// decimales que se guardan), no en punto flotante: 0.29 de 1 es 29 %, no 28. Si hay duda, manda el
// servidor: lo que no se lee (texto, negativa, más de 18 cifras enteras, más de seis decimales)
// deja el % en blanco.
//
// La cantidad y el % no van juntos (`reglas.valor_elegido`): escribir la cantidad desmarca el % y
// borra «Otra»; elegir un % o escribir en «Otra» borra la cantidad. Escribir en «Otra» la marca,
// también en la partida sin medida, que solo lleva el %.
//
// La rejilla de la hoja de avance (static/js/rejilla-de-avance.js) lee con las mismas reglas:
//
//   avanceEscrito.cantidad(escrita, total) -> null si no se lee (texto, negativa, más de 18
//                                            cifras enteras o de seis decimales); si no,
//                                            {porcentaje, excede}: el % al que la convierte el
//                                            servidor y si pasa del total
//   avanceEscrito.porcentaje(escrito) -> el % entero de 0 a 100 escrito, o null si no es uno
//                                       (`reglas.porcentaje_escrito`: «40.0» sí, «40.5» no)
//   avanceEscrito.porQue(escrito, en) -> por qué no se lee, en "cantidad" o en "porcentaje":
//                                       "numero" (no es un número), "negativa", "cifras" (más de
//                                       18 enteras: no cabe), "decimales" (más de seis), "entero"
//                                       (un % con decimales) o "fuera" (de 0 a 100); null si se
//                                       lee. En el orden del servidor (`reglas.cantidad_escrita`)
//   avanceEscrito.cantidadDe(porcentaje, total) -> la menor cantidad, con seis decimales a lo
//                                       más, que el servidor convierte justo a ese % («25» de
//                                       51.80 es «12.95»), escrita como la app («1,250.5»)
//   avanceEscrito.vista(escrita) -> la cantidad escrita como la escribe la app, con coma de miles
//                                   y sin ceros de relleno («1250.50» es «1,250.5»); null si no
//                                   se lee
//
// Lee la cantidad con `cantidadEscrita` (static/js/cantidad-escrita.js, que la página carga antes):
// la misma regla de la coma de miles que el servidor. Archivo estático y sin nada en línea: lo
// exige la CSP (config/settings.py).
(function () {
  "use strict";

  var DECIMALES = 6;
  var CIFRAS_ENTERAS = 18; // `reglas._CIFRAS_ENTERAS_DE_LA_CANTIDAD`
  var DIEZ = BigInt(10);
  var CERO = BigInt(0);
  var CIEN = BigInt(100);

  // La cifra en millonésimas, o null si trae más decimales de los que se guardan.
  function enMillonesimas(cifra) {
    var entero = cifra.entero;
    var decimales = cifra.decimales;
    while (decimales > DECIMALES && entero % DIEZ === CERO) {
      entero = entero / DIEZ;
      decimales -= 1;
    }
    if (decimales > DECIMALES) {
      return null;
    }
    return entero * DIEZ ** BigInt(DECIMALES - decimales);
  }

  // Si la cifra no cabe: lleva más de CIFRAS_ENTERAS cifras enteras.
  function noCabe(cifra) {
    var tope = DIEZ ** BigInt(CIFRAS_ENTERAS + cifra.decimales);
    return cifra.entero >= tope || -cifra.entero >= tope;
  }

  // El % entero de la cantidad escrita contra el total y si lo pasa, o null si no se lee.
  function cantidad(escrita, total) {
    var hecha = window.cantidadEscrita(escrita);
    var de = window.cantidadEscrita(total);
    if (!hecha || !de) {
      return null;
    }
    var millonesimas = enMillonesimas(hecha);
    var medida = enMillonesimas(de);
    if (
      noCabe(hecha) ||
      millonesimas === null ||
      medida === null ||
      millonesimas < CERO ||
      medida <= CERO
    ) {
      return null;
    }
    if (millonesimas >= medida) {
      return { porcentaje: 100, excede: millonesimas > medida };
    }
    return { porcentaje: Number((millonesimas * CIEN) / medida), excede: false };
  }

  function porcentaje(escrita, total) {
    var leida = cantidad(escrita, total);
    return leida === null ? null : leida.porcentaje;
  }

  // El % entero de 0 a 100 escrito («40», «40.0»), o null si no es uno.
  function porcentajeEscrito(escrito) {
    var cifra = window.cantidadEscrita(escrito);
    if (!cifra) {
      return null;
    }
    var unidad = DIEZ ** BigInt(cifra.decimales);
    if (cifra.entero % unidad !== CERO) {
      return null;
    }
    var entero = cifra.entero / unidad;
    return entero >= CERO && entero <= CIEN ? Number(entero) : null;
  }

  function porQue(escrito, en) {
    var cifra = window.cantidadEscrita(escrito);
    if (!cifra) {
      return "numero";
    }
    if (en === "porcentaje") {
      if (cifra.entero % DIEZ ** BigInt(cifra.decimales) !== CERO) {
        return "entero";
      }
      return porcentajeEscrito(escrito) === null ? "fuera" : null;
    }
    if (cifra.entero < CERO) {
      return "negativa";
    }
    if (noCabe(cifra)) {
      return "cifras";
    }
    return enMillonesimas(cifra) === null ? "decimales" : null;
  }

  // Millonésimas escritas como la app: coma de miles y sin ceros de relleno.
  function comoLaApp(millonesimas) {
    var texto = millonesimas.toString().padStart(DECIMALES + 1, "0");
    var entero = texto.slice(0, -DECIMALES).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    var decimales = texto.slice(-DECIMALES).replace(/0+$/, "");
    return decimales ? entero + "." + decimales : entero;
  }

  function cantidadDe(porcentajeEntero, total) {
    var de = window.cantidadEscrita(total);
    var medida = de && enMillonesimas(de);
    if (!medida) {
      return null;
    }
    var producto = BigInt(porcentajeEntero) * medida;
    return comoLaApp((producto + CIEN - BigInt(1)) / CIEN); // hacia arriba: nunca se queda corta
  }

  function vista(escrita) {
    var cifra = window.cantidadEscrita(escrita);
    if (!cifra || noCabe(cifra)) {
      return null;
    }
    var millonesimas = enMillonesimas(cifra);
    return millonesimas === null || millonesimas < CERO ? null : comoLaApp(millonesimas);
  }

  window.avanceEscrito = {
    cantidad: cantidad,
    porcentaje: porcentajeEscrito,
    porQue: porQue,
    cantidadDe: cantidadDe,
    vista: vista,
  };

  function pintar(campo) {
    var control = campo.closest("[data-valor]");
    var enVivo = control && control.querySelector("[data-en-vivo]");
    if (!enVivo) {
      return;
    }
    var calculado = campo.value.trim() ? porcentaje(campo.value, campo.dataset.total) : null;
    enVivo.textContent = calculado === null ? "" : calculado + " %";
  }

  document.querySelectorAll("[data-valor]").forEach(function (control) {
    var campo = control.querySelector("input[data-total]");
    var opciones = control.querySelectorAll("input[type=radio]");
    var otra = control.querySelector("input[type=text]:not([data-total])");
    var laDeOtra = control.querySelector("[data-otra] input[type=radio]");
    // Escribir en «Otra» la marca. Borrarlo regresa a lo que estaba marcado, o a lo que traía la
    // página: «Otra» marcada y vacía no es ningún %, y no dejaría guardar.
    var antes = null;
    if (otra && laDeOtra) {
      otra.addEventListener("input", function () {
        if (otra.value.trim()) {
          if (!laDeOtra.checked) {
            antes = control.querySelector("input[type=radio]:checked");
          }
          laDeOtra.checked = true;
          return;
        }
        var regresa = antes || control.querySelector("input[type=radio][checked]");
        laDeOtra.checked = false;
        if (regresa) {
          regresa.checked = true;
        }
      });
    }
    if (!campo) {
      return;
    }
    campo.addEventListener("input", function () {
      if (campo.value.trim()) {
        opciones.forEach(function (opcion) {
          opcion.checked = false;
        });
        if (otra) {
          otra.value = "";
        }
      }
      pintar(campo);
    });
    function sinCantidad() {
      campo.value = "";
      pintar(campo);
    }
    opciones.forEach(function (opcion) {
      opcion.addEventListener("change", sinCantidad);
    });
    if (otra) {
      otra.addEventListener("input", sinCantidad);
    }
    pintar(campo);
  });
})();
