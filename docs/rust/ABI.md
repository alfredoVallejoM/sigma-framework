# ABI propuesta y contratos de llamada

La autoridad de diseño de firmas es [design/sigma.h](design/sigma.h). Es un encabezado candidato sin símbolos implementados. El artefacto de distribución futuro será `include/sigma.h`, verificado automáticamente contra los símbolos realmente exportados. Mantener el nombre del crate Rust separado del nombre de enlace `sigma`. Construir `cdylib` y `staticlib`, con macros de visibilidad y fichero de exportaciones cuando el enlazador lo requiera.

## Descubrimiento y compatibilidad

- Usar enlace C y cdecl donde corresponda. `sigma_v1_abi()` devuelve `(major << 16) + minor`, inicialmente 1.0. El cliente valida major y minor mínimo antes de usar funciones opcionales. `version` devuelve por copia la versión de paquete en UTF-8 sin NUL. El formato del wire mantiene versión 3.
- `capabilities` anuncia mmap, procesos, hilos, captura y backend externo mediante bits independientes. Un bit ausente y una petición explícita dan `UNSUPPORTED`. Una opción inválida siempre da error. Sin cambio silencioso a serial. El informe de plataforma declara las funciones opcionales ausentes.
- Añadir símbolos en una versión menor mantiene todos los contratos previos. Cambiar aridad, convención, anchura, códigos, semántica, ownership o duración requiere un major distinto. Mantener clientes compilados en la primera versión para enlazarlos sin recompilar con las posteriores. Probar también el rechazo de una versión insuficiente. No congelar el ABI de memoria de Rust.
- Tipos opacos por clase. `uint16_t` para IDs del protocolo, `uint32_t` para opciones, `uint64_t` para longitudes lógicas y offsets, `size_t` para memoria direccionable. Estados de retorno `int32_t`. Indicadores de salida 0/1 en `uint8_t`. Las enumeraciones del header sólo son constantes.

## Propiedad y concurrencia

| Objeto | Quién lo crea y cuándo libera | Préstamos permitidos |
|---|---|---|
| context | new o parse entrega un propietario. context_free lo consume. | Inmutable compartible. El constructor copia los componentes. |
| options | options_new crea valores por defecto. options_free libera. | Modificar exclusivamente fuera de operaciones. El Hasher toma una copia lógica, sin depender de que options siga vivo. |
| source | Cada constructor devuelve una fuente propia. source_free siempre a cargo del cliente. | Uso exclusivo. Bytes y ruta se copian. Lector y replay toman callbacks y user prestados. |
| result | Cada operación que produce resultado transfiere un propietario. result_free exactamente una vez. | Inmutable compartible, independiente de fuente, contexto, Hasher y opciones. |
| hasher | hasher_new copia contexto y opciones. Tras finalize también se llama a hasher_free. | Uso exclusivo. update consume o copia los bytes antes de volver. Liberar durante el estado activo equivale a cerrar y descartar. |
| cancel | cancel_new crea una señal monotónica. cancel_free tras terminar todos los usuarios. | Se permite cancel_request concurrente con lectura de la señal. Para otra operación sin cancelar, crear otro token. |
| tasks | Lo crea el coordinador dentro de una llamada a run. | Prestado sólo en esa llamada y en ese hilo. El callback copia las entradas si las distribuye, espera las respuestas y las entrega antes de volver. |

Cada free acepta NULL. Reutilizar un puntero ya liberado, liberar mediante otro runtime o mezclar instancias de bibliotecas está fuera del contrato. Las capas de alto nivel anulan el puntero al cerrar. Ningún objeto se destruye en paralelo con una llamada en curso. Los propietarios de user y de los callbacks garantizan su vigencia hasta liberar la última fuente u opción y todo hasher que heredó el callback. Si se comparte una opción personalizada entre operaciones, el usuario sincroniza su propio estado.

## Reglas comunes de memoria y error

1. Todo puntero a salida es válido, escribible, alineado y exclusivo. Inicializar los handles de salida a NULL y resultados escalares a cero antes de cualquier operación falible una vez validados los punteros. Una salida de handle exige una variable libre de propietario anterior. Las funciones devuelven un resultado completo o ninguno.
2. Para bytes vacíos se permite `(NULL,0)`. La implementación trata cero como slice vacío antes de construir referencias. Las entradas no vacías exigen memoria inicializada en una sola asignación, estable y sin escritura durante la llamada. Prohibir solapamiento con salidas. Comprobar rango, límite de isize y sumas. Es responsabilidad del llamador suministrar punteros válidos. La biblioteca no puede certificar direcciones arbitrarias.
3. En copias, `needed` es obligatorio. Con salida NULL y capacidad cero consultar tamaño y devolver OK. Con capacidad insuficiente devolver BUFFER, indicar la longitud completa y dejar intacto el buffer. Para un buffer válido y suficiente copiar exactamente esa longitud. No añadir terminadores. En fallos distintos de BUFFER no hay datos y needed queda en cero. En task_get la consulta correcta entrega también posición, algoritmo y dominio. Las copias sucesivas operan sobre el mismo resultado. Nunca vuelven a ejecutar hash, checkpoint o finalize.
4. Cada llamada devuelve su estado. No usar un último error global. Sólo `OK` permite interpretar `match`. `OK + 0` expresa discrepancia al verificar. `inspect` sólo crea una vista estructural. Un objeto creado por inspect carece de procedencia evaluada y no sirve para verify_prepared ni validate_trace.
5. Cada función Rust expuesta usa `extern "C"`. Errores ordinarios mediante Result. Para una compilación con unwind, contener pánicos recuperables en el límite y descartar el estado mutable afectado, dejándolo utilizable sólo para liberar. Documentar la política de abort y falta de memoria. Una excepción extranjera no atraviesa Rust. Cada adaptador la captura antes de volver por C. No se garantiza recuperación de abort, acceso inválido ni agotamiento fatal.
6. Las liberaciones no ejecutan callbacks de usuario y deben carecer de rutas de pánico. Para operaciones falibles con recursos preexistentes, validar primero y publicar cambios observables al final. Capturar un error del callback en su adaptador para reenviarlo al lenguaje de origen.

| Código | Cuándo se usa | Traducción por defecto en Python |
|---|---|---|
| OK | Operación completada | Valor o None según método |
| ARGUMENT, RANGE | Tipo previamente comprobado por el binding, configuración o índice inválidos | TypeError, ValueError o ValidationError según la API original |
| DECODE | Codificación inválida | DecodeError |
| LIMIT | Presupuesto de fuente o captura excedido | SourceLimitError para fuente, error de límite explícito para observador |
| IO, CHANGED | Fallo de I/O o cambio durante replay | OSError o SourceChangedError según origen |
| STATE | Objeto consumido, cerrado o incompatible | RuntimeError o SourceClosedError |
| CANCELLED | Cancelación observada | EvaluationCancelled |
| BACKEND | Ejecutor fallido o respuesta inválida | DeepBranchExecutionError |
| BUFFER | Capacidad insuficiente | Redimensionar sólo en la copia, una vez |
| UNSUPPORTED | Plataforma o capacidad no disponible | Excepción explícita de capacidad |
| CALLBACK | Fallo que el adaptador ha retenido | Relanzar la excepción original cuando corresponda |
| INTERNAL | Fallo interno contenido | RuntimeError con procedencia identificable |

## Entradas, opciones y callbacks

- `hash_bytes` recibe datos prestados sólo durante la invocación. `source_bytes` es una alternativa propietaria para usos repetibles. `source_file` copia ruta y opciones, abre perezosamente tras la comprobación de contexto. Codificar rutas POSIX como bytes nativos y Windows en unidades UTF-16LE con tamaño en bytes par. Rechazar ruta vacía y NUL interno. El adaptador pasa SNAPSHOT por defecto. Cero solicita explícitamente archivo estable sin snapshot exterior.
- `source_reader` es de un único consumo con spool gestionado en Rust. Una discrepancia previa al inicio del consumo permite reutilizarlo. `source_replay` declara longitud exacta, llama reset antes de cada pasada y comprueba la longitud al terminar. read devuelve OK y número entre 1 y capacity, o cero al EOF. Un error descarta lo leído en esa invocación. No se conservan dst ni written. Prohibida la reentrada sobre el mismo objeto. Liberar la fuente no cierra un lector prestado.
- `options=NULL` aplica la política original. `token=NULL` desactiva cancelación externa. Backend DEFAULT sin trabajadores elige la ruta propia de la suite. SERIAL requiere cero trabajadores. Las opciones de ejecución por hilos y procesos aceptan 0 automático o 1…64. Las selecciones de backend y custom se reemplazan mutuamente. El set fallido conserva la configuración anterior. RAM, spool y tamaño se validan con arreglo al tipo concreto de fuente en el momento de uso.
- Los callbacks se ejecutan sin bloqueos internos en el hilo de llamada. `options_custom` invoca run con un lote. Para cada índice leer task_get, luego entregar una respuesta de 64 bytes por posición mediante task_submit. Exigir completitud, unicidad y validación del valor por el núcleo. Una respuesta errónea invalida el lote aunque el usuario ignore el estado. No aceptar excepciones, longjmp ni panics a través de C.
- `options_observe` acepta máscara TRACE, COUNTS, CAPTURE y AUDIT en combinaciones válidas. Bits desconocidos se rechazan. CAPTURE necesita límite de bytes positivo, suma comprobada por invocación y error sin truncamiento. La ruta ordinaria no conserva mensajes ni entradas a primitivas. Activar AUDIT solicita expresamente la envoltura adicional. Activar TRACE solicita los estados, planes e historia. Los flags se aplican también a checkpoints y finalización si se solicitaron expresamente.
- `hasher_checkpoint` produce offset, provisional=1 y resultado autónomo. `hasher_finalize` consume el estado una vez tras validar el contrato de llamada. Sólo copiar el resultado puede repetirse. Véase [C5](COMPATIBILITY-CONTRACT.md).

## Campos y procedencia

`result_info` proporciona suite, t, k, longitud lógica y flags disponibles. Para cada campo escalar los dos índices son cero. El parámetro branch es cero salvo en BRANCH. Un campo ausente devuelve STATE, un índice inválido RANGE y un selector desconocido ARGUMENT.

| Selector de result_copy | Disponible | Convención |
|---|---|---|
| WIRE, CONTEXT, HEADER, WINDOW, PARAMETERS | Evaluación o inspección exitosa | Bytes canónicos de cada objeto. WIRE siempre es el Digest interior. |
| AUDIT_WIRE | AUDIT o inspección explícita | Envelope completo, separado de WIRE |
| BINDING | TRACE, AUDIT o inspección explícita | Binding persistente serializado |
| SOURCE_ID | Evaluación con TRACE | Huella operativa, excluida del digest |
| INIT_PLAN | TRACE | Plan inicial canónico |
| HISTORY, STATE_BYTES | TRACE | Índice absoluto de 0 a r. Historia serializada o bytes de estado. |
| PLAN, BRANCH | TRACE | Ronda de 0 a r−1. Rama 0…3 sólo en Deep/DeepVector. |
| ORACLE_INPUT | CAPTURE | Índice de 0 a capture_len−1, algoritmo consultable por el mismo índice. |

COUNTS habilita counts_len y counts_get con índices desde cero y orden por algoritmo y dominio. Su semántica v1 es la de observación compatible. Las métricas físicas pertenecen al arnés de ingeniería. inspect exige elegir DIGEST o EXPLICIT, sin autodetección. verify_prepared acepta sólo el wire del digest ordinario. La validación de trazas requiere TRACE. Para verificar un prefijo se proporciona expresamente el mensaje de ese prefijo.

## Cliente de contrato

[design/client.c](design/client.c) fija un uso real de la API propuesta en las tres suites. Contiene consultas de longitud, comprobación de que una copia corta deja el destino intacto, distinción entre inspección y verificación, coincidencia y discrepancia de mensaje, checkpoint provisional, finalización única y copia tras destruir el Hasher. Antes de RUST-4 sólo se comprueba la sintaxis y los tipos de llamada. Al completar la fase, enlazarlo por separado con los artefactos estático y dinámico, ejecutarlo y comprobar retorno cero. El cliente no sustituye los vectores externos.

## Pruebas que congelan la interfaz

- Consumidores de C y C++ compilados con advertencias como errores. Enlace estático y dinámico, comprobación de todos los símbolos y ejecución sin intérprete. Conservar binario cliente, header, plataforma, compilador y biblioteca de la primera entrega aprobada.
- Probar nulos admitidos y rechazados, NUL binario, consulta, capacidad exacta/insuficiente con centinelas, tamaños que exceden el límite direccionable antes de crear vistas, opciones incompatibles, flags desconocidos, fallo de callback tras lectura válida y liberación tras cada error. Evitar pruebas que requieran comportamiento indefinido del cliente.
- Comprobar intercalado de dos operaciones con contextos distintos, cancelación de una, ausencia de mezcla de observaciones y cierre de todos los recursos. Para el adaptador introducir fallos controlados en puntos de asignación, arranque de proceso y conversión. Registrar cobertura y limitaciones de las herramientas.
- Revisar cada conversión de punteros con justificación de longitud, aliasing y vida. Normas consultadas en [slice::from_raw_parts](https://doc.rust-lang.org/std/slice/fn.from_raw_parts.html), [catch_unwind](https://doc.rust-lang.org/std/panic/fn.catch_unwind.html) y [seguridad del mapeo de archivos](https://docs.rs/memmap2/latest/memmap2/struct.MmapOptions.html).
