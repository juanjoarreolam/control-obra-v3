# Casos por criterio

Al partir una spec, cada criterio de aceptación de cada ticket lleva debajo sus **casos**. La decisión es del 18 de noviembre de 2026.

## Qué es un caso

Un renglón con los datos de entrada y el resultado esperado, con los valores escritos tal cual:

```
- [ ] Si casan más de 50 insumos, la búsqueda lo dice.
  - 50 casan → sin aviso; 51 casan → con aviso.
  - 51 casan y ninguno se requisita → con aviso.
- [ ] El Excel de la obra solo lo baja quien tiene la bolsa.
  - Sin la bolsa → no lo baja; con la bolsa → sí lo baja.
```

- El resultado esperado se calcula a mano desde la spec: «$4 650.00», no «el total correcto».
- Se escribe con las palabras de la spec y del glosario: lo que alguien hace y lo que ve o queda guardado. La interfaz (funciones, URL, marcas `data-`) la decide el implementador.

## Qué casos escribir

Los que una implementación equivocada no pasaría. Por criterio:

- **Borde:** el valor exacto del límite y el de al lado. 50 y 51 insumos; una factura justo a $1.00 de lo que falta y otra a $1.01.
- **Negativa:** quien no tiene el permiso, la bolsa o el dato, con su control positivo: alguien que sí lo tiene.
- **Cruce:** si el criterio depende de dos reglas a la vez, el caso que las junta. El cobro encendido con un rol al que se le quita un permiso; dos facturas que sustituyen a la misma.

Los datos siguen «Pruebas» del `CLAUDE.md`.

Un criterio está listo cuando cada borde, negativa y cruce que tiene lleva su caso; uno que no tiene ninguno lleva un caso con datos concretos.

## Por qué casos y no pruebas

En las revisiones del 9 al 14 de noviembre de 2026, casi todas las mutaciones vivas eran casos que nadie eligió, no pruebas mal hechas: `>` por `>=` con pruebas de 60, 55, 5 y 1 insumos, nunca 50; ninguna factura justo a $1.00; nadie entrando sin la bolsa; ninguna pareja de facturas que sustituyera a la misma. Quien parte la spec tiene la spec a la vista para elegirlos, y con el resultado esperado en el ticket el valor viene de la spec y no del código que lo calcula.

El código de las pruebas se queda con el implementador. Escrito al partir la spec, fija una interfaz que todavía no existe, sale rojo por la razón equivocada (`ImportError`, `NoReverseMatch`) y nadie puede comprobar que se ponga verde; la skill `tdd` lo llama *horizontal slicing*.

Los informes de esas revisiones están en `%LOCALAPPDATA%\Temp` (`control-obra-notas\`, `rev-542\`, `spec-446\` y `spec-544\`): son la base contra la que se comparan las mutaciones vivas de «La medición» en `esfuerzo-por-ticket.md`.
