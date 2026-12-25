# Aceptación, auditoría y reversión

## Estado de partida

Esta rama contiene especificación y comprobaciones de referencia. Los resultados bajo `evidence/` pertenecen a la base Python y a los controles de planificación. Todas las filas de [la campaña](MIGRATION-PLAN.md) empiezan abiertas. Una tarea se considera implementada cuando se entrega el código y se considera aceptada cuando el revisor independiente verifica los contratos y la evidencia del mismo candidato. No hay aprobación implícita por ausencia de incidencias.

## Matriz de exigencias

| Grupo | Cobertura y oráculo | Condición de aceptación del candidato |
|---|---|---|
| A · Fuente | Commit base, inventario, dependencias, licencias, versión y objetivo | Toda ruta y todo consumidor con destino, política y prueba. Verificar checkout, artefactos y entorno. |
| B · Bytes | Tres casos de `conformance-v3-r12-5.json.gz.b64` más 102 recetas deterministas en 17 tamaños, dos entradas y tres suites | Igualdad de wire completo, campos y etapas en todas. Para intermedios voluminosos comparar por fragmentos, conservar longitud, huella y receta. |
| C · Parámetros | 279 filas legales, tres suites por 31 valores de t y tres de k | Ejecutar cada entrada desde su receta sin forzar t/k. Comprobar valor derivado, trace, ventana, digest, validación y equivalencia entre interfaces. |
| D · Rutas | Por cada uno de los 102 casos, bytes, archivo con snapshot, reader 4096/65536, incremental 4096/1048576. Añadir incremental de un byte para los 11 tamaños menores y cuatro backends en índice cero de las dos Deep. | 612 + 66 + 136 = 814 por implementación con esas capacidades. El caso bytes de check_route usa evaluate. Añadir comprobación directa de hash_bytes y digest sin traza. Registrar los casos por ID, no sólo el total. |
| E · Rechazos | Por suite, 12 estructurales y 4 de verificación completa. Matriz de seis codecs × ocho clases × 256 pruebas. | 36 rechazos de sintaxis, 12 discrepancias completas y 12 288 veredictos de codecs conformes. Para cambios de valor se permite un valor canónico diferente. Comparar aceptación individual y reserialización exacta. |
| F · Recursos | Pruebas de límites y de [C4–C6](COMPATIBILITY-CONTRACT.md), archivos de 64 y 256 MiB, lectores, procesos y fallos de I/O | Igualdad de resultados válidos, errores tipados, ningún digest parcial y liberación de recursos. Medir lecturas y espacio agregado. |
| G · Frontera | [Contrato de ABI](ABI.md), tipos de Python y clientes C, C++ y Go | Verificar todas las familias exportadas, matrices de lectura cruzada, ciclo de vida, callbacks y versiones con artefactos reales. |
| H · Distribución | CLI y paquete instalado en entorno limpio, binario estático y dinámico, worker nativo | Sin dependencia del checkout o Python en núcleo, C, CLI y worker. Sin fallback en binding. Lista positiva de contenidos comprobada. |
| I · Coste | [Estudio de ingeniería](PERFORMANCE.md) y archivos crudos del candidato final | Dictamen separado por carga, cliente y plataforma. Sin mezclar piloto, estudio histórico ni resultados de compilaciones diferentes. |

### Qué ejecuta cada interfaz

- Rust y el binding Python repiten B–F completos. C repite B–D para las rutas públicas, los 48 negativos y F, con comprobación directa de estados disponibles por la ABI. Los seis parsers internos de E se acreditan en el núcleo y en la capa de compatibilidad que los expone.
- C++ y Go verifican como mínimo los tres KAT y las 279 formas, las 102 entradas, los 48 negativos, todas las familias públicas del header y una combinación por suite de cada fuente, control de recursos y backend aplicable. Toda operación que declare una ruta de ejecución propia añade la matriz completa de esa ruta. Registrar exactamente qué casos se reutilizan.
- En la matriz de intercambio cada productor acreditado escribe contexto y digest, y cada lector los decodifica, recodifica y verifica con mensaje y contexto correctos y erróneos. Añadir evidencia explícita a las interfaces que la exponen. Evitar el falso positivo de una prueba de ida y vuelta que comparte el mismo defecto en ambos extremos.
- En los clientes públicos la retención completa debe exponer todos los elementos prometidos. En el núcleo revisar también frames y comprobaciones que no salen por la ABI. No exigir al oráculo independiente que actúe como parser, sistema de archivos o planificador.

### Cobertura de casos límite

| Dimensión | Casos mínimos adicionales |
|---|---|
| Contextos y campos | Componentes libres de 0, 1, 4095, 4096 y 4097 bytes, NUL, bytes no UTF-8 y mezclas incompatibles. Comprobar constructor, decoder y reserialización. |
| Longitudes | Cero, umbral−1, umbral y umbral+1 de registros, secuencias, bloques, memoria y spool. Usar fuentes simuladas para u64 extremo sin reservar el tamaño anunciado. |
| Intermedios | Base vacía, slots coincidentes y finales, distintas particiones de una misma entrada, límite de materialización, historia inicial y última, último índice de ventana, anchuras escalares y vectoriales. |
| Estado | Cierre doble en wrappers, cambio entre replays, error al escribir parcialmente, exceso de cuota, cancelación previa, entre bloques, en checkpoint y durante finalize. |
| Concurrencia | Orden arbitrario de entrega, conjunto incompleto, duplicado, anchura o valor incorrectos. Subclase externa, fallo de arranque y cierre del worker. Ejecuciones con observadores independientes. |
| Interfaz | Lector que no se debe invocar si el contexto difiere, callbacks interrumpidos, buffer insuficiente, copia después de liberar la fuente, rutas no ASCII, salida CLI preexistente. |

Mantener pruebas generativas reproducibles con semillas y contraejemplo mínimo, además de las regresiones nominales. Cubrir cada categoría de error y transición de estado requerida. La cobertura de líneas complementa la revisión de contratos. No usar el recuento de tests del artículo como criterio de cobertura Rust.

## Ejecución por entrega

En la base seguir los comandos del [índice](README.md). En el futuro workspace ejecutar como mínimo los comandos siguientes, registrando por separado el perfil y las features efectivas. Son comandos previstos y requieren los crates de la campaña.

```sh
cargo fmt --all -- --check
cargo check --workspace --locked --all-targets
cargo clippy --workspace --locked --all-targets -- -D warnings
cargo test --workspace --locked
cargo test --workspace --locked --release
cargo build --workspace --locked --release
```

Añadir pruebas de cada combinación admitida de proveedor, capacidades y features. Comprobar la frontera en C y C++ con análisis dinámico compatible, revisar los sitios unsafe individualmente y usar Miri para las partes Rust que soporte. Registrar exclusiones concretas. Verificar que pruebas de integración consumen la biblioteca compilada para ese target, no otra encontrada por el cargador. Ejecutar `go test` y las pruebas de Python desde un entorno aislado con instalación real fuera del checkout. El runner nativo conservará una lista esperada de IDs para detectar omisiones, duplicados, deshabilitaciones y respuestas con motor inesperado.

### Objetivos de distribución propuestos

| Plataforma | Exigencias para declararla compatible |
|---|---|
| Linux x86_64 | Primera validación completa con todos los clientes, artefactos y pruebas de coste. Registrar libc, compilador y arquitectura real. |
| Linux aarch64 | Mismos requisitos funcionales y de ABI en máquina nativa. Declarar por separado coste y proveedor. |
| macOS arm64 | Cliente dinámico y estático, carga del worker, rutas y mapa privado en el sistema de destino. |
| Windows x86_64 | Convención de llamada, import library, rutas nativas, coherencia por contenido y cierre de archivos y procesos. |

Para todas las plataformas anunciadas exigir los grupos pertinentes A–H, identificación del toolchain y pruebas de CPython 3.10, la versión de referencia 3.13 y cada versión distribuida. La disponibilidad de un binario compilado de forma cruzada sólo acredita construcción. Si falta un host, marcar esa plataforma PENDIENTE y no incluirla entre las acreditadas. Cada afirmación de rendimiento exige su propio grupo I.

## Evidencia inmutable de cada cierre

Mantener por ejecución un directorio identificado por commit y run_id. Registrar manifiesto del plan y casos, commit de la base y candidato, estado de cambios locales, configuración, dependencias y hash de binarios, host, comandos, código de retorno, logs, resultados crudos, digest del conjunto y dictamen. No incorporar datos privados de mensajes. Un resultado por clave `run_id/ticket/target/client/case_id`, con estado, resultado esperado/obtenido, receta e identidad de artefacto. Una referencia a evidencia externa debe incluir ruta accesible y huella verificable.

1. El implementador lee la campaña completa y el contrato de las dependencias, ejecuta las pruebas previstas y registra cualquier desviación. Cada ticket relaciona el origen, archivo y símbolo de destino, prueba, comando y evidencia.
2. Un segundo revisor sin participación en la implementación abre el diff del commit exacto, comprueba los contratos contra las fuentes y reproduce las verificaciones críticas. Puede ser un agente independiente. Registrar identidad y alcance real. La autorrevisión no sustituye esta aprobación.
3. Registrar eventos en un acta de sólo adición con `seq, previous_sha256, event_id, ticket, candidate, author, role, action, defect_id, severity, evidence, reason`. Identidad de evento única, hash del evento previo sobre JSON UTF-8 canónico de claves ordenadas sin espacios y sin salto final. Primer enlace de 64 ceros. Validar historia contra la revisión previa de Git. La cadena por sí sola no acredita autoría.
4. Cada defecto comienza OPEN. FIXED exige vínculo al cambio y a una regresión. Sólo la comprobación independiente admite VERIFIED. Una reaparición se registra como REOPENED, conservando el historial. No borrar, renumerar ni cerrar automáticamente por un nuevo commit. Si cambia un contrato, reabrir la evidencia afectada y sus dependientes.
5. Cada dictamen por fase identifica la base revisada, el diff, los defectos y sus verificaciones, además de todos los grupos aplicables. Un resultado no ejecutado, incompleto, omitido o sin evidencia verificable queda PENDIENTE. Una discrepancia o defecto obligatorio abierto deja la fase BLOQUEADA. Una excepción de plataforma acota el soporte anunciado, sin convertirse en prueba superada.
6. Sólo una fase con todos los tickets, pruebas, dependencias y revisión satisfactoria queda ACEPTADA. No arrastrar una revisión a otro binario sin justificar la equivalencia del material revisado. Conservar actas independientes de corrección, distribución y rendimiento.

## Reversión

Conservar la distribución Python y sus dependencias ancladas antes de cualquier cambio de predeterminado. Probar en entorno desechable la lectura bidireccional de evidencias, desinstalación del candidato, reinstalación de la base y nueva lectura de evidencia válida emitida por el candidato. Ante discrepancia, retirar el candidato del canal de uso, preservar reproducciones y determinar los artefactos afectados. Los handles, workers, snapshots y estados de ejecución no se migran entre versiones. No sobrescribir evidencias para hacerlas pasar. El cambio de rama principal o la publicación de paquetes se tramita por separado.
