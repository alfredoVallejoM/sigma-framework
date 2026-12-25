# RUST-2.3 · Trayectoria serial y retención

El port conserva `sigma/rounds/{trajectory,evaluate}.py` y la ejecución serial
de `sigma/backends/branches.py` en la base `db8d3848`. Las primitivas siguen
delegadas al proveedor establecido. Hilos, procesos y su instrumentación se
implementan en RUST-3.3/3.4; esta entrega no los acredita.

`rounds::evaluate::evaluate(context, source, backend, cancellation, retain_trace)`
devuelve `Evaluation`, creado exclusivamente por el evaluador. Sus getters
inmutables exponen contexto, preparado, parámetros, cabecera, ventana y traza
opcional. `TrajectoryTrace` conserva INIT layout, layouts de ronda, historias,
estados y salidas de ramas para las suites Deep. Wide no retiene ramas.

## Conservación de la trayectoria

La preparación hace las dos reproducciones previstas; `InitFrame` realiza la
tercera, con identidad operacional y longitud verificadas. DeepVector distribuye
ese único flujo INIT a cuatro acumuladores, sin repetir la lectura por rama.
Un error de lectura, identidad, escritura o cancelación impide producir el
resultado. El evaluador también comprueba cancelación entre rondas, tras la
transición y antes de publicar.

Para cada ronda se construye el mismo binding efectivo a partir del binding
persistente y del compromiso histórico anterior. El layout recibe el índice y
la longitud del estado previo. El estado sucesor y la historia sucesora consumen
ambos ese par anterior, antes de reemplazarlo. Deep conserva el fold; DeepVector
concatena las cuatro ramas por posición. La ejecución serial llama exactamente
a las primitivas de cada tarea. Los resultados externos se ordenan y validan
por posición, cantidad, anchura y recálculo con comparación de tiempo constante.
La confianza en el serial nativo depende de su tipo concreto, nunca de su nombre.

Se ejecutan `t + k - 1` transiciones. El modo completo conserva `t + k` estados
e historias y una entrada por transición. La ventana recoge los estados cuyos
índices están entre `t` y `t + k - 1`, inclusivos. El modo sin traza sólo conserva
el estado e historia actuales durante el cálculo, y las `k` salidas finales;
no acumula layouts, historias previas ni conjuntos de ramas.

`Evaluation::validate_trace()` permite recomputar explícitamente las
transiciones retenidas y comprobar parámetros, longitudes, historia inicial,
layouts, ramas, cabecera y ventana. No vuelve a leer el mensaje: por tanto,
no acredita por sí sola la relación del estado INIT con un mensaje externo.
La evaluación normal no repite este trabajo, pues los constructores ya han
validado cada frontera. La conservación descrita supone que el proveedor y la
fuente satisfacen sus contratos; no constituye una prueba mecanizada ni una
evaluación de resistencia criptográfica.

## Expectativas y verificaciones

[generate_trajectory.py](../../crates/sigma-core/tests/fixtures/generate_trajectory.py)
extrae bytes completos de las expectativas ya congeladas de conformance, sin
ejecutar Python productivo, referencia ni candidato. Conserva los tres KAT y
las 279 recetas de ventana. [El recibo](../../crates/sigma-core/tests/fixtures/trajectory-provenance.json)
liga el catálogo fuente y cada expectativa comprimida al binario de prueba:
282 casos, 10 855 457 bytes, SHA-256
`0afd7e17476f6a1117fc1672b361890ef0d0f78b33c9b36c198dc5373969fe9b`.

Los tests comparan binding, parámetros, INIT layout, todos los estados,
historias, layouts, bindings efectivos, ramas, folds, cabecera, ventana y digest
íntegro. Repiten cada caso sin retención para comprobar la misma salida y la
ausencia de traza. Las regresiones adicionales cubren tercera reproducción
alterada, cancelación previa y desde un backend, rechazo Wide antes de I/O,
resultados externos defectuosos y alteraciones de una traza retenida.

La ejecución y la revisión independiente se registran en el recibo de cierre;
la presencia de los tests y fixtures no equivale por sí sola a una fase aceptada.
