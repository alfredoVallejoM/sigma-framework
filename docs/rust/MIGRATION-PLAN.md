# Campaña de portabilidad del núcleo Sigma

**Estado inicial** · Plan de ingeniería en `engineering/rust-core`. El código de producción sigue en Python. Los identificadores de esta tabla son internos. Una tarea produce código, pruebas y evidencia en el mismo cambio. La columna de cierre describe exigencias futuras.

## Orden de trabajo y unidades de entrega

1. Leer [la revisión](REVIEW.md), [el inventario](CAPABILITY-MATRIX.md) y [los contratos](COMPATIBILITY-CONTRACT.md). Verificar `checks/validate.py` en la base. Resolver discrepancias por contrato y registrar la decisión antes de cambiar comportamientos observables.
2. Trabajar por filas de esta tabla. El grafo permite desarrollar arneses de interoperabilidad temprano. Cada fase requiere el cierre de la precedente para su aceptación formal. Las comprobaciones específicas se ejecutan desde el primer cambio que las hace posibles.
3. En cada entrega conservar el diff mínimo, revisar contra la fuente anclada y aplicar [el procedimiento de cierre](ACCEPTANCE.md). Un resultado de referencia sólo describe la referencia.
4. Mantener el Python original en el árbol durante la transición. Construir en paralelo el nuevo paquete instalable desde `bindings/python` en un entorno aislado. Depositar los resultados de ingeniería fuera de los espacios de trabajo del estudio.

## Diseño objetivo

`Cargo.toml` y `Cargo.lock` comunes. Tres crates principales. `crates/sigma-core/src` es la raíz de las rutas Rust abreviadas de las fases 1–3. Los módulos tienen un `mod.rs` o declaración equivalente en su padre. `sigma-core` usa Rust seguro y depende de bibliotecas de primitivas mantenidas. `sigma-cli` y `sigma-ffi` llaman a la misma API Rust. El ejecutable auxiliar de procesos se instala junto al consumidor, con versión y ruta comprobables. Si mmap requiere una llamada insegura, aislarla en un adaptador privado de plataforma, sin introducir dependencia del núcleo hacia la FFI ni permitir que un archivo mutable se convierta en una referencia de sólo lectura.

El grafo de tipos empieza en identificadores, errores y codecs. El registro alimenta Context. Primitivas y transcripts escriben sobre sumideros. La preparación consume una fuente reproducible. Tipos de binding preceden a parámetros y layouts. Las rondas reciben frames validados y un ejecutor. La salida consume los resultados tipados. El coordinador de verificación puede invocar el motor, mientras que los codecs del digest deben poder usarse sin I/O. El observador sólo recibe eventos. Ningún módulo central importa experimentos, CLI, Python o ABI.

Los nombres de archivo de estas tablas son destinos propuestos. Los orígenes, métodos y reexportaciones están ligados a cada fila por `evidence/inventory.jsonl`. Cada fila debe registrar los archivos finalmente construidos.

## RUST-0 · Congelación y alcance

| ID | Depende de | Trabajo y destino | Prueba de cierre |
|---|---|---|---|
| 0.1 | — | Fijar base Git, manifiesto de fuentes, `version.rs`, toolchains, objetivos, licencia y límites de alcance. Clasificar importaciones dinámicas, consumidores y cargas protegidas. | Regeneración del inventario sin diferencias. Comparar además firmas en ejecución y rutas de importación con la instalación Python limpia. |
| 0.2 | 0.1 | Separar los oráculos, KAT originales y casos de ingeniería. Reproducir `checks/baseline.py`, `windows.py` y `large_io.py`. Crear `conformance/fixtures` con entradas, recetas y salidas completas para el cliente diferencial. | Reproducción por segundo entorno. Los identificadores y valores de referencia proceden de la base, nunca del candidato. Todos los casos tienen clase y procedencia. |
| 0.3 | 0.1, 0.2 | Fijar el formato de resultados de `conformance/driver`, las plataformas y los umbrales del estudio de coste. Documentar la separación del plan científico en el registro de decisiones. | Una prueba del arnés detecta una respuesta incorrecta, una omitida, una repetida y una producida por el motor equivocado. Preservar el diagnóstico del primer desacuerdo. |

## RUST-1 · Contratos elementales

| ID | Depende de | Trabajo y destino | Prueba de cierre |
|---|---|---|---|
| 1.1 | 0.3 | Crear workspace, `lib.rs`, `error.rs`, `spec/{ids,context}.rs` y `suites/registry.rs`. Tipos cerrados para suites, algoritmos, tamaños, perfiles y versión. | Constructor por suite y validación de los 23 atributos. Rechazo de mezclas de descriptores y límites incorrectos. Probar los tres IDs y el ID de evidencia por separado. |
| 1.2 | 1.1 | `spec/{encoding,codec}.rs` con cursor acotado, tamaños comprobados antes de reservar, lectura total y escritura canónica. Conectar Context al codec. | Decodificar y recodificar exactamente. Probar anchos, ceros, fin de buffer, secuencias, orden y cantidades. Aplicar los mismos tests a la ruta de prefijos. |
| 1.3 | 1.2 | `spec/transcript.rs`, `crypto/primitives.rs`. Acumuladores por algoritmo, dominio tipado, lector XOF con cursor y sumidero por partes. | Entradas exactas, lecturas partidas, EOF, rechazo de exceso, escritura fallida invalidada, vectores de proveedor y de la base. Contrastar modo de contabilidad compatible. |
| 1.4 | 1.3 | Introducir `sources/mod.rs` con interfaz de replay y fuente de bytes, `rounds/control.rs` con cancelación y `instrumentation.rs` con observador inactivo. | Lecturas fragmentadas y vacías equivalentes. Fuente prestada liberada al terminar. Cancelación anticipada impide la primera lectura. |

## RUST-2 · Cálculo y evidencia

| ID | Depende de | Trabajo y destino | Prueba de cierre |
|---|---|---|---|
| 2.1 | 1.4 | `binding/{types,prepare,parameters}.rs`. Construir identidad persistente, sumidero opcional de segunda pasada y parámetros tipados. | Comparar cada componente serializado, identidad operativa, orden del cursor y límites. Una fuente distinta en la segunda pasada impide emitir el objeto preparado. |
| 2.2 | 2.1 | `binding/history.rs`, `layout/{types,schedule,history}.rs`, `rounds/framing.rs`. Planes inicial y de ronda diferenciados. | Comprobar posiciones, empates, colocación a trozos y materializada dentro de límites, longitudes y bytes de frames. Una tercera lectura diferente invalida INIT. |
| 2.3 | 2.2 | `rounds/{trajectory,evaluate}.rs` y ejecutor serial en `backends/branches.rs`. Compartir la transición con políticas de retención. | Comparar estados, historia, índices, ramas, fold cuando procede, validación explícita de traza y ventana. El modo ventana evita acumular trazas. Cubrir las 279 formas de ventana y los tres KAT. |
| 2.4 | 2.3 | `outputs/{digest,evidence,verify}.rs`. Distinguir creación, lectura, inspección, comparación preparada, verificación completa y evidencia explícita. | Reciprocidad Python/Rust del wire completo, 48 negativos y rechazo de incoherencias entre campos. Fuente centinela sin lecturas ante contexto distinto. |
| 2.5 | 2.4 | `conformance/driver` compara la trayectoria de bytes con la referencia independiente y la base productiva. Guardar evidencia de los objetos grandes por comparación streaming. | Cubrir C1 completo, comprobaciones intermedias, pruebas de codecs y límites. Bloquear cualquier divergencia sin resolución. |

## RUST-3 · Ejecución nativa

| ID | Depende de | Trabajo y destino | Prueba de cierre |
|---|---|---|---|
| 3.1 | 2.5 | `sources/{canonical,io,file,spool}.rs`, adaptador mmap y control cooperativo. Flujos con límites, temporales, consistencia y errores de archivo. | Matriz snapshot × mmap, archivo vacío, modificación controlada entre lecturas, lecturas parciales, umbrales y limpieza tras cancelación o error. |
| 3.2 | 3.1 | `sources/incremental.rs` con Hasher y Checkpoint. Separar copia de prefijo y consumo definitivo. | Prefijos vacíos, sucesivos y repetidos, escritura tras checkpoint, posiciones, rollover y operaciones inválidas. Probar cancelación de checkpoint y finalize por separado. |
| 3.3 | 2.5, 3.1 | `backends/{branches,thread,process,ipc}.rs` y `crates/sigma-cli/src/bin/sigma-worker.rs`. Backend personalizado con validación de resultados. | Serial, 2/4 hilos y 2/4 procesos con el mismo wire. Verificar número y vida de pools, fallos de worker, orden, errores, ausencia de hijos residuales y comprobación de extensiones. |
| 3.4 | 3.3 | `instrumentation.rs`. Separar captura compatible, contadores y métricas físicas. Propagar observación a trabajadores y fusionar por posición. | Captura desactivada sin retener datos. Aislamiento anidado y entre tareas, restauración tras error, lectura parcial XOF, equivalencia serial/paralela de la vista compatible. |
| 3.5 | 3.2, 3.4 | `api.rs` y `crates/sigma-cli/src/main.rs`. Exponer la superficie completa y operaciones de CLI. | C2 con sus 814 rutas, comprobaciones grandes adicionales y CLI desde un directorio limpio sin Python. Comparar códigos y resultados del ejecutable instalado. |

## RUST-4 · ABI C

| ID | Depende de | Trabajo y destino | Prueba de cierre |
|---|---|---|---|
| 4.1 | 3.5 | `crates/sigma-ffi/src/{lib,status,handle,buffer}.rs` y `include/sigma.h`. Revisar [el borrador](design/sigma.h) antes de congelarlo. Implementar biblioteca dinámica y estática. | Compilación, enlace y ejecución de clientes C11 y C++17, exportaciones, convenciones de llamada y versiones contra manifiesto. |
| 4.2 | 4.1 | `context.rs`, `source.rs`, `options.rs` y `cancel.rs`. Argumentos binarios, rutas nativas, lecturas, fuentes reproducibles, cancelación y ejecutor externo. | Validar opciones y longitudes antes de leer. Comprobar callbacks síncronos y sus errores, cierre del propietario y rechazo de combinaciones inválidas. |
| 4.3 | 4.2 | `eval.rs`, `verify.rs`, `observe.rs`. Resultados propietarios, inspección y copia repetible sin reevaluación. | Toda la matriz común desde C, copia exacta y corta, inspección, evidencia explícita, verificación y contadores. Sin inferir autenticación de la mera sintaxis. |
| 4.4 | 4.3 | `incremental.rs` y consumidores de prueba en `conformance/c`. Cerrar el ciclo de vida de todos los handles. | Finalización única aun con resultados de tamaño variable, repetición de copia, cancelación y liberación tras error. Revisar cada sitio unsafe y ejecutar análisis dinámico compatible con el objetivo. |

## RUST-5 · Integraciones

| ID | Depende de | Trabajo y destino | Prueba de cierre |
|---|---|---|---|
| 5.1 | 4.4 | `bindings/python/sigma`, rueda propia y bindings C tipados. Paridad de clases, firmas, excepciones, módulos y CLI. | Rueda instalada fuera del checkout, Python mínimo y versión de referencia. Todos los contratos públicos y pruebas equivalentes. Forzar ausencia de la biblioteca debe producir error inequívoco. |
| 5.2 | 5.1 | `bindings/python/compat` y adaptador de investigación privado. Resolver cada import observado y los puntos de instrumentación. | Importar consumidores, ejecutar sus pruebas de integración aplicables y comprobar llamadas al motor nativo. Separar las pruebas históricas vinculadas al código fuente. |
| 5.3 | 4.4 | `bindings/cpp` y `bindings/go`, ejemplos C y misma batería común. | Consumo cruzado de wire, comprobación de todos los grupos de operaciones y errores, liberación, cancelación y concurrencia. |
| 5.4 | 5.2, 5.3 | `packaging/native`. Construir y comprobar artefactos, instalación del worker y matriz de plataformas. | Instalación desde cero, ausencia de módulos de investigación en distribución normal, manifiestos de artefactos, compatibilidad de clientes y reversión ensayada. |

## RUST-6 · Aceptación y rendimiento

| ID | Depende de | Trabajo y destino | Prueba de cierre |
|---|---|---|---|
| 6.1 | 5.4 | `benchmarks/native`. Congelar entorno y comparaciones, verificar equivalencia y ejecutar piloto técnico. | La matriz del [protocolo](PERFORMANCE.md) cuadra por celda. La calibración queda sellada antes de observar la comparación final. |
| 6.2 | 6.1 | Perfilar por separado. Aplicar sólo cambios justificados, uno por comparación. | Cada cambio conserva las pruebas de las fases afectadas y muestra sus costes por ruta. Revertir regresiones injustificadas. |
| 6.3 | 6.2 | Comparación de candidatos finales y paquetes instalados. Repetir pruebas relevantes con compilación optimizada. | Datos crudos, intervalos, cobertura, consumos, casos inciertos y decisión por plataforma. Las cifras de desarrollo no sustituyen la ejecución final. |
| 6.4 | 6.3 | Revisión independiente del cambio integral y ensayo de vuelta atrás. | Dictámenes separados sobre funcionalidad, ABI, bindings, plataformas y coste. Cero defectos obligatorios abiertos y dictamen de entrega firmado por el revisor identificado. |

La entrega de este plan no publica versiones, no activa Actions, no modifica `main` y no sustituye paquetes instalados. Una decisión posterior de distribución elegirá los artefactos acreditados.
