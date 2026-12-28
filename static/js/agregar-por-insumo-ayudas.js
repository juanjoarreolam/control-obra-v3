// «Agregar por insumo», paso 3 (compras/agregar_por_insumo_cantidades.html): las ayudas de la
// captura, en el formulario [data-captura-por-insumo]. Cada insumo es una sección [data-de-insumo]
// con sus celdas ([data-celda] input; la sugerencia de cada una, como se escribe en el campo, por
// unidad, en su data-sugerencia; la unidad en que va lo escrito, en [data-unidad-de-las-celdas]).
//
//   [data-llenar-lote]   «lo que falta» de un lote: llena las celdas del insumo en ese lote
//                        (tbody[data-si-lote]) con su sugerencia; la de 0 no la escribe
//   [data-llenar-insumo] «Lo que falta, en todos sus lotes»: llena todas las celdas del insumo
//   [data-a-cada-lote]   en «Todos los lotes» y «Cada partida», el campo de cada partida (su
//                        posición): escribe lo mismo en su celda de cada lote ([data-posicion]);
//                        con más de un lote y mientras todos lleven eso, debajo la cuenta de lo
//                        que suma ([data-por-lote]): «500 × 3 lotes = 1,500 kg»
//   [data-capturado]     en la lista, lo que el insumo lleva capturado ([data-suma])
//   [data-rebasa-la-obra]
//                        en el encabezado del insumo con compras previas sin partida, el aviso de
//                        rebasar el saldo de la obra: a la vista si lo escrito en todas sus celdas
//                        (en todos sus lotes, también los que no se ven) pasa del tope de la unidad
//                        del envío (su data-topes, por unidad, que escribe el servidor; el texto lo
//                        cambia con la unidad static/js/agregar-por-insumo-unidad.js). La suma es
//                        exacta a los decimales escritos: 0.39 + 1.1 + 0.1161 es 1.6061. No pide
//                        motivo
//   [data-motivo-de]     el motivo del insumo: a la vista solo si alguna de sus celdas rebasa su
//                        sugerencia, la que se señala con data-rebasa (la de «Agregar otra
//                        partida», sin sugerencia, rebasa con cualquier cantidad)
//   [data-resumen]       en el pie, lo que va de las celdas con una cantidad mayor que cero: los
//                        renglones nuevos y, aparte, las que se suman a lo que la requisición ya
//                        lleva (su fila, [data-se-suma], dice «ya lleva …»): «1 renglón nuevo · 1 se
//                        suma a lo que ya lleva», «2 se suman a lo que ya lleva», «Sin cambios»
//
// Las ligas que eligen el insumo (la lista), el lote (la tabla de lotes) y la vista («Por
// agrupador | Cada partida», [data-vistas]) cambian en la página en vez de volver a abrir el
// paso, para no perder lo escrito: la dirección y la del formulario toman lo elegido (ver=, en=,
// vista=), y con eso el servidor vuelve a pintar la pantalla si no agrega. Lo mismo la unidad de
// cada insumo (unidad-<pk>=), que cambia static/js/agregar-por-insumo-unidad.js.
//
// Al enviar, las celdas vacías no viajan: lo vacío no viaja (spec #622). Sin JavaScript viajan
// todas; la pantalla cuyo envío pasaría del tope de campos por envío
// (DATA_UPLOAD_MAX_NUMBER_FIELDS) lo avisa. Un envío detenido (mientras se convierte la unidad de
// un insumo) no las apaga.
//
// Mejora progresiva: sin JavaScript los botones y los campos de «a cada lote» no salen y cada
// celda se escribe a mano. La validación que manda es la del servidor.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formulario = document.querySelector("form[data-captura-por-insumo]");
  if (!formulario) {
    return;
  }
  var detalle = formulario.querySelector(".por-insumo");
  var vistas = document.querySelector("[data-vistas]");

  function todos(selector, dentro) {
    return Array.prototype.slice.call((dentro || formulario).querySelectorAll(selector));
  }

  // Lo escrito en un campo, leído como el servidor (static/js/cantidad-escrita.js); lo que no es
  // cifra y lo negativo cuentan como nada.
  function leido(texto) {
    var cantidad = window.cantidadEscrita(texto);
    return cantidad && cantidad.numero > 0 ? cantidad : null;
  }

  function numero(texto) {
    var cantidad = leido(texto);
    return cantidad ? cantidad.numero : 0;
  }

  // Lo escrito en un campo como entero y sus decimales («1.1»: 11 y 1), para sumar sin el error
  // de la coma flotante.
  function exacto(texto) {
    var cantidad = leido(texto);
    return cantidad
      ? { entero: cantidad.entero, decimales: cantidad.decimales }
      : { entero: BigInt(0), decimales: 0 };
  }

  function aLosDecimales(n, decimales) {
    return n.entero * BigInt(10) ** BigInt(decimales - n.decimales);
  }

  // ¿Pasa de `tope` («1.6061», como se escribe en el campo) la suma de `escritos`?
  function pasaDe(escritos, tope) {
    var numeros = escritos.map(exacto).concat([exacto(tope)]);
    var decimales = Math.max.apply(
      null,
      numeros.map(function (n) {
        return n.decimales;
      })
    );
    var limite = aLosDecimales(numeros.pop(), decimales);
    var suma = numeros.reduce(function (total, n) {
      return total + aLosDecimales(n, decimales);
    }, BigInt(0));
    return suma > limite;
  }

  // A 4 decimales a lo más, con separador de miles, como las cifras de la pantalla.
  function escribir(n) {
    return n.toLocaleString("en-US", { maximumFractionDigits: 4 });
  }

  function unidad(seccion) {
    var escondido = seccion.querySelector("[data-unidad-de-las-celdas]");
    return escondido ? escondido.value : "";
  }

  // La sugerencia de la celda en la unidad del insumo, como se escribe en el campo; null si no
  // sugiere nada (la de «Agregar otra partida»).
  function sugerencia(campo, seccion) {
    var en = JSON.parse(campo.dataset.sugerencia || "{}");
    var opcion = unidad(seccion);
    return Object.prototype.hasOwnProperty.call(en, opcion) ? en[opcion] : null;
  }

  function celdas(dentro) {
    return todos("[data-celda] input", dentro);
  }

  function marcar(elemento, atributo, valor, si) {
    if (si) {
      elemento.setAttribute(atributo, valor);
    } else {
      elemento.removeAttribute(atributo);
    }
  }

  // Suma en vivo

  function dicho(nuevos, seSuman) {
    var partes = [];
    if (nuevos) {
      partes.push(nuevos + (nuevos === 1 ? " renglón nuevo" : " renglones nuevos"));
    }
    if (seSuman) {
      partes.push(seSuman + (seSuman === 1 ? " se suma" : " se suman") + " a lo que ya lleva");
    }
    return partes.length ? partes.join(" · ") : "Sin cambios";
  }

  function deCadaLote(aCada) {
    return todos(
      '[data-celda][data-posicion="' + aCada.dataset.aCadaLote + '"] input',
      aCada.closest("[data-de-insumo]")
    );
  }

  function contarPorLote(aCada) {
    var q = numero(aCada.value);
    var suyas = deCadaLote(aCada);
    var igual = suyas.every(function (campo) {
      return numero(campo.value) === q;
    });
    var cuenta = aCada.closest("td").querySelector("[data-por-lote]");
    cuenta.querySelector("[data-cuenta-por-lote]").textContent =
      escribir(q) + " × " + suyas.length + " lotes = " + escribir(q * suyas.length);
    cuenta.parentNode.hidden = !(q > 0 && suyas.length > 1 && igual);
  }

  function sumar() {
    todos("[data-a-cada-lote]").forEach(contarPorLote);
    var nuevos = 0;
    var seSuman = 0;
    todos("[data-de-insumo]").forEach(function (seccion) {
      var total = 0;
      var rebasa = false;
      var escritos = [];
      celdas(seccion).forEach(function (campo) {
        escritos.push(campo.value);
        var q = numero(campo.value);
        var suya = sugerencia(campo, seccion);
        var pasa = q > 0 && (suya === null || q > Number(suya));
        campo.toggleAttribute("data-rebasa", pasa);
        rebasa = rebasa || pasa;
        total += q;
        if (q > 0 && campo.closest("[data-celda]").hasAttribute("data-se-suma")) {
          seSuman += 1;
        } else if (q > 0) {
          nuevos += 1;
        }
      });
      var motivo = seccion.querySelector("[data-motivo-de]");
      if (motivo) {
        motivo.hidden = !rebasa;
      }
      var deLaObra = seccion.querySelector("[data-rebasa-la-obra]");
      if (deLaObra) {
        var tope = JSON.parse(deLaObra.dataset.topes)[unidad(seccion)];
        deLaObra.hidden = tope === undefined || !pasaDe(escritos, tope);
      }
      var renglon = formulario.querySelector(
        '[data-insumos] [data-insumo="' + seccion.dataset.deInsumo + '"]'
      );
      var capturado = renglon && renglon.querySelector("[data-capturado]");
      if (capturado) {
        capturado.querySelector("[data-suma]").textContent = escribir(total);
        capturado.hidden = false;
      }
    });
    var resumen = formulario.querySelector("[data-resumen]");
    if (resumen) {
      resumen.textContent = dicho(nuevos, seSuman);
      resumen.closest(".envio__total").hidden = false;
    }
  }

  // Una sugerencia de 0 (en una unidad más grande que la de Opus, lo que falta no llega a 0.0001
  // de ella) no se escribe: la celda se queda como está, como el «Máx» con tope en cero
  // (static/js/capturas.js).
  function llenar(campos, seccion) {
    campos.forEach(function (campo) {
      var suya = sugerencia(campo, seccion);
      if (suya !== null && Number(suya) > 0) {
        // «61.2020» se escribe «61.202»; «4.0000», «4».
        campo.value = suya.indexOf(".") === -1 ? suya : suya.replace(/\.?0+$/, "");
      }
    });
    sumar();
  }

  // Qué se ve: la vista y, por insumo, su lote («todos» o su clave).

  var actual = vistas && vistas.querySelector('[aria-current="page"]');
  var vista = actual ? actual.dataset.vista : "partida";
  var lotes = {};
  todos("[data-de-insumo]").forEach(function (seccion) {
    var elegido = seccion.querySelector('[data-lotes] tr[data-lote][aria-current="true"]');
    lotes[seccion.dataset.deInsumo] = elegido ? elegido.dataset.lote : "todos";
  });

  function aplicar(seccion) {
    var lote = lotes[seccion.dataset.deInsumo];
    todos("tbody[data-si-lote]", seccion).forEach(function (tbody) {
      tbody.hidden = vista !== "partida" || tbody.dataset.siLote !== lote;
    });
    todos("tbody[data-agrupadores-de]", seccion).forEach(function (tbody) {
      tbody.hidden = vista !== "agrupador" || tbody.dataset.agrupadoresDe !== lote;
    });
    todos("[data-lotes] tr[data-lote]", seccion).forEach(function (renglon) {
      marcar(renglon, "aria-current", "true", !seccion.hidden && renglon.dataset.lote === lote);
    });
  }

  function elegirInsumo(pk) {
    lotes[pk] = "todos";
    todos("[data-de-insumo]").forEach(function (seccion) {
      seccion.hidden = seccion.dataset.deInsumo !== pk;
      aplicar(seccion);
    });
    todos("[data-insumos] [data-insumo]").forEach(function (liga) {
      marcar(liga, "aria-current", "true", liga.dataset.insumo === pk);
    });
  }

  // La dirección, y la del formulario, con `cambios`: {nombre: valor, o null para quitarlo}. Parte
  // de la del formulario, que pintó el servidor con todo lo de la pantalla: tras «Agregar otra
  // partida» (un envío) la barra sigue en la dirección de antes, y solo el formulario lleva las
  // partidas agregadas (otra=). «Otra unidad…» regresa a la nueva.
  function irA(cambios) {
    var direccion = new URL(formulario.action);
    Object.keys(cambios).forEach(function (nombre) {
      if (cambios[nombre] === null) {
        direccion.searchParams.delete(nombre);
      } else {
        direccion.searchParams.set(nombre, cambios[nombre]);
      }
    });
    window.history.replaceState(null, "", direccion.href);
    formulario.action = direccion.href;
    todos("[data-otra-unidad]").forEach(function (enlace) {
      var destino = new URL(enlace.href);
      destino.searchParams.set("siguiente", direccion.pathname + direccion.search);
      enlace.href = destino.href;
    });
  }

  // La unidad que elige static/js/agregar-por-insumo-unidad.js también va en la dirección: al
  // recargar, al volver con «Atrás» o de «Otra unidad…», la pantalla abre en ella. Ya con lo
  // convertido y la unidad del envío en la nueva, la suma, el motivo y el aviso del saldo de la
  // obra se revisan en ella (también si ninguna celda cambió: lo tecleado mientras convertía).
  formulario.addEventListener("unidad-elegida", function (evento) {
    var cambio = {};
    cambio[evento.detail.campo] = evento.detail.opcion;
    irA(cambio);
    sumar();
  });

  // La liga del clic, si es un clic simple: con una tecla, el navegador la abre como siempre.
  function liga(evento) {
    if (evento.defaultPrevented || evento.button !== 0) {
      return null;
    }
    if (evento.metaKey || evento.ctrlKey || evento.shiftKey || evento.altKey) {
      return null;
    }
    return evento.target.closest("a[href]");
  }

  if (vistas) {
    vistas.addEventListener("click", function (evento) {
      var elegida = liga(evento);
      if (!elegida || !elegida.dataset.vista) {
        return;
      }
      evento.preventDefault();
      vista = elegida.dataset.vista;
      todos("[data-vista]", vistas).forEach(function (otra) {
        marcar(otra, "aria-current", "page", otra === elegida);
      });
      todos("[data-de-insumo]").forEach(aplicar);
      irA({ vista: vista === "agrupador" ? "agrupador" : null });
    });
  }

  formulario.addEventListener("click", function (evento) {
    var elegida = liga(evento);
    if (elegida && elegida.matches("[data-insumos] [data-insumo]")) {
      evento.preventDefault();
      elegirInsumo(elegida.dataset.insumo);
      detalle.classList.add("por-insumo--en-el-detalle");
      irA({ ver: elegida.dataset.insumo, en: null });
      return;
    }
    var renglon = elegida && elegida.closest("[data-lotes] tr[data-lote]");
    if (renglon) {
      evento.preventDefault();
      var suya = renglon.closest("[data-de-insumo]");
      lotes[suya.dataset.deInsumo] = renglon.dataset.lote;
      aplicar(suya);
      irA({
        ver: suya.dataset.deInsumo,
        en: renglon.dataset.lote === "todos" ? null : renglon.dataset.lote,
      });
      return;
    }
    if (elegida && elegida.closest(".por-insumo__a-la-lista")) {
      evento.preventDefault();
      detalle.classList.remove("por-insumo--en-el-detalle");
      irA({ ver: null, en: null });
      return;
    }
    var boton = evento.target.closest("[data-llenar-lote]");
    if (boton) {
      var seccion = boton.closest("[data-de-insumo]");
      var lote = 'tbody[data-si-lote="' + boton.dataset.llenarLote + '"]';
      llenar(celdas(seccion.querySelector(lote)), seccion);
      return;
    }
    boton = evento.target.closest("[data-llenar-insumo]");
    if (boton) {
      var del = boton.closest("[data-de-insumo]");
      llenar(celdas(del), del);
    }
  });

  formulario.addEventListener("input", function (evento) {
    var aCada = evento.target.closest("[data-a-cada-lote]");
    if (aCada) {
      deCadaLote(aCada).forEach(function (campo) {
        campo.value = aCada.value;
      });
    }
    sumar();
  });

  // Si el envío se detuvo (mientras convierte la unidad: static/js/convertir-cantidades.js), las
  // celdas se quedan como están: se siguen escribiendo y van en el siguiente envío.
  formulario.addEventListener("submit", function (evento) {
    if (evento.defaultPrevented) {
      return;
    }
    celdas().forEach(function (campo) {
      if (campo.value.trim() === "") {
        campo.disabled = true;
      }
    });
  });

  // De regreso con «Atrás», las celdas vacías vuelven a poder escribirse.
  window.addEventListener("pageshow", function () {
    celdas().forEach(function (campo) {
      campo.disabled = false;
    });
  });

  todos("[data-llenar-lote], [data-llenar-insumo]").forEach(function (boton) {
    boton.hidden = false;
  });
  todos("[data-a-cada-lote]").forEach(function (campo) {
    campo.parentNode.hidden = false;
  });
  sumar();
})();
