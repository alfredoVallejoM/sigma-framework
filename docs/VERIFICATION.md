# Verificación de la biblioteca nativa

Entorno de las comprobaciones locales del 25 de diciembre de 2026. Linux x86_64, Rust 1.99.0, Cargo con el fichero de bloqueo de la rama y dependencias locales. El código procede de [la implementación en Rust existente](https://github.com/alfredoVallejoM/sigma-framework/tree/dc18e0e4fd17d2f84bf086203644e0a1fe714732/crates). La referencia funcional es [db8d384](https://github.com/alfredoVallejoM/sigma-framework/tree/db8d3848a1e0c43d69837d2d9385464c481193df). Los controles se ejecutaron localmente. No hay un dictamen independiente de publicación.

## Alcance de los cambios

- Se conservan `sigma-core`, `sigma-mmap` y `sigma-cli`. El producto se construye con Cargo. El término `binding` en la biblioteca designa el vínculo entre la entrada y la trayectoria de Sigma. Ese módulo forma parte del cálculo.
- La raíz de la biblioteca expone los once nombres del paquete. Se añaden evaluación y verificación sobre segmentos prestados, accesos específicos por familia, comprobación de cancelación para una fuente prestada, acceso a las observaciones activas, incorporación de registros en lotes, límites numéricos y metadatos de versión.
- El consumidor de un resultado puede mover el contexto, la cabecera y la ventana a un `Digest`. Se mueven también los resultados de rama y se serializan una vez por ronda las partes comunes de los marcos Deep. La lectura directa de bytes deja de crear una copia completa para convertir el mensaje en una fuente.
- La consola expone un analizador y un ejecutor reutilizables, más los comandos `sigmahash` y `sigma`. Hay un ejemplo de biblioteca, un lector ejecutable de los casos congelados y una comparación de memoria en Rust.

## Comprobaciones

Usa los comandos del [README](../README.md). Con las dependencias en caché se puede añadir `--offline` a los comandos de Cargo. El detalle por grupo está en [tests.json](tests.json).

| Control | Resultado |
|---|---|
| Pruebas en release | 122 superadas, 0 fallos, 0 omitidas |
| Pruebas en depuración | 119 superadas, 0 fallos y 3 reservadas a release |
| Formato y Clippy | Correctos, todos los objetivos y avisos tratados como errores en Clippy |
| Documentación de las API | Compilada con `RUSTDOCFLAGS="-D warnings"` |
| Consumidor externo | Proyecto Cargo independiente compilado con la dependencia local y ejemplo del README, ejecutado con entorno vacío y PATH sin herramientas |
| Uso por línea de comandos | Ambos ejecutables verificaron la evidencia del ejemplo con PATH sin herramientas |

Los resultados funcionales se solapan. Los recuentos de filas del corpus no se suman al número de pruebas de Cargo.

### Reproducción del corpus

El [lector nativo](../crates/sigma-cli/tests/reference.rs) comprueba la huella del manifiesto, los datos comprimidos y la identidad de los mensajes. El productor recibe entradas y opciones. La comparación se hace fuera del productor, contra datos congelados. Se contrastan todos los campos de salida disponibles por caso. El corpus principal tiene 1.108 identificadores únicos.

| Grupo | Cobertura y referencia |
|---|---|
| 3 vectores históricos | Una respuesta conocida por familia |
| 279 ventanas | Receta fijada y referencia independiente |
| 814 rutas | 102 casos de base con vías de acceso repetidas. La referencia fue `reference/sigma_reference.py::evaluate_suite` |
| 12 rutas grandes | Seis de 64 MiB y seis de 256 MiB contra los resultados almacenados de la implementación original |
| 12.288 registros de formatos, por separado | 820 aceptados y 11.468 rechazados. Comparación de la decisión completa, incluidos los datos canónicos cuando corresponden |
| Consola | Los mismos 384 casos de entrada directa de los tres primeros grupos, con cálculo, inspección y verificación. Hay controles adicionales de discrepancia, error, salida binaria, entrada hexadecimal y conservación del archivo previo |

Las 814 rutas se distribuyen en 102 ejecuciones por cada una de seis vías (bytes, archivo, lectores de 4 y 64 KiB, bloques de 4 KiB y de 1 MiB), otras 66 con bloques de 1 byte y 34 por cada una de cuatro configuraciones paralelas (2 y 4 hilos, 2 y 4 procesos).

Cada familia reproduce a 64 MiB la entrada en memoria y la incremental de 4 KiB con paso a disco. A 256 MiB usa archivo con instantánea y lector con almacenamiento temporal. Se comprueban contexto, digest, cabecera, parámetros y ventana completos. Esos casos prueban lectura y equivalencia, sin afirmar representatividad estadística de los tiempos.

## Incidencias observadas durante la integración

- La primera reproducción arrancó cuando faltaban datos comprimidos. Se completó la copia y se cotejaron los objetos originales antes de repetirla.
- Este Linux carecía del listado de hijos por hilo usado por una prueba. La prueba identifica procesos por padre y ejecutable en `/proc`, exige dos identificadores estables a lo largo de varias rondas y comprueba su desaparición.
- Se observó `ETXTBSY` al arrancar una copia temporal mientras otras pruebas lanzaban procesos. Se aisló la escritura de ejecutables temporales frente a otros arranques del mismo grupo de pruebas. Los procesos de cada evaluación siguen trabajando en paralelo. Se ejecutaron 20 repeticiones del grupo de cinco pruebas con cinco hilos de prueba. En un ensayo aparte un ejecutable anterior elegido manualmente fue rechazado por la identidad de compilación. Las repeticiones válidas usaron Cargo para seleccionar el binario correcto.
- Una primera aserción esperaba una sintaxis abreviada en la ayuda. Ahora valida la línea de uso real de cada nombre. Rustdoc también detectó un índice de argumento interpretado como enlace y se corrigió su marcado.

## Memoria en Linux

El [comparador](../crates/sigma-cli/examples/compare_memory.rs) usa [tres casos P1](../benchmarks/native/memory_cases.json) de 64 MiB extraídos del [archivo de referencia](https://github.com/alfredoVallejoM/sigma-framework/blob/dc18e0e4fd17d2f84bf086203644e0a1fe714732/docs/rust-implementation/evidence/native10-final-cost-raw-20261225-1.tar.gz). Verifica las huellas de entrada y de salida, reconstruye el mensaje por páginas y ejecuta los dos clientes en procesos independientes. Cada cliente mide `hash_bytes` en serie con dos calentamientos y una operación. Los dos deben reproducir todos los bytes de respuesta de la referencia A.

La base fue el cliente nativo de la revisión Rust de partida compilado con los tres crates del producto antes de modificar el código del núcleo. El candidato es el de esta rama. Ambos se compilaron en release. Para repetirlo, conserva una copia del ejecutable `native_cost` de la base y ejecuta lo siguiente desde la raíz de la rama nativa.

```sh
cargo build --locked --release -p sigma-core --example native_cost
cargo run --locked --release -p sigma-cli --example compare_memory -- /ruta/al/native_cost_anterior target/release/examples/native_cost
```

El indicador es el pico de memoria residente del proceso completo, obtenido mediante `getrusage` e incluidos los calentamientos. El comparador comprueba identidad binaria, sin imponer un umbral de memoria específico del equipo. Las observaciones de [memory.jsonl](memory.jsonl) son descriptivas. No permiten inferir una aceleración frente a Python, una reducción universal del consumo ni la eliminación de todas las regresiones.

| Familia | Rust anterior, MiB | Rust de esta rama, MiB | Diferencia, MiB |
|---|---:|---:|---:|
| Sigma-Wide | 129.54 | 65.52 | -64.02 |
| Sigma-Deep | 129.75 | 65.46 | -64.28 |
| Sigma-DeepVector | 129.73 | 65.53 | -64.20 |
