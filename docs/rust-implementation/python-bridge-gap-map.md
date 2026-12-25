# Cobertura del puente Python antes de RUST-5.1

Revisión de diseño, sin implementación ni aceptación de fase. Los 43 símbolos de `docs/rust/design/sigma.h` cubren el uso normal de la biblioteca; no cubren todos los helpers de los 38 módulos Python. Esto es deliberado en `CAPABILITY-MATRIX.md`: el puente privado versionado de `bindings/python/compat` completa los submódulos sin ampliar indiscriminadamente el ABI público. El inventario exacto, las firmas congeladas y los imports directos observados están ligados por hash en `python-bridge-gap-map.json`.

La referencia de API es `docs/rust-implementation/evidence/freeze.json`, que conserva 648 entradas de firmas de los 38 módulos instalados. Ese número incluye métodos generados, privados y reexportaciones; no son 648 operaciones nativas independientes. No se ha ejecutado ningún consumidor experimental en esta revisión: sólo se leyeron sus imports por AST.

## Qué ya permite el ABI público

Los once exports de `sigma` y `sigma.api` pueden recubrirse con constructores de contexto, `hash_bytes`, fuentes + `evaluate`, Hasher, inspección y verificación. `evaluate` con TRACE entrega los campos de una evaluación completa. `result_copy` proyecta digest, contexto, cabecera, ventana, parámetros, binding, planes, historia, estados y ramas de un resultado existente. Los flags distinguen datos disponibles y la procedencia evaluada permanece en el propietario Rust. Las consultas y las copias no vuelven a calcular el resultado.

Esto no equivale a ofrecer esos mismos tipos o cálculos de manera independiente. Por ejemplo, `result_copy(PARAMETERS)` no permite derivar parámetros de un binding arbitrario; `source_replay` permite que Rust consuma una fuente Python, pero no permite iterar desde Python una fuente Rust; `task_get/task_submit` sirven dentro del callback prestado, no ejecutan un lote genérico construido por el usuario.

## Mapa por módulo

La columna de hueco enumera operaciones fuera de los 43 símbolos. Los módulos que sólo reexportan conservan sus nombres y delegan al módulo propietario.

| Módulo Python | Cobertura pública C o representación local | Hueco que debe dirigir ejecución a Rust |
|---|---|---|
| `sigma` | Once exports centrales y metadatos de paquete | Reconstrucción de clases compatibles, igualdades, tipos y errores; no requiere cálculo adicional por sí mismo. |
| `sigma.api` | evaluate/hash/verify/Hasher mediante ABI normal | Validación Python de tipos y argumentos por nombre; `verify_structure` devuelve sus dos indicadores explícitos. |
| `sigma.backends` | Selección nativa/custom en options | Reexportar clases y constante serial; ejecución directa delega a `branches`. |
| `sigma.backends.branches` | options + callback prestado | Construir tareas/resultados y ejecutar serial/thread/process o un backend externo directamente, incluidos lote vacío y posiciones arbitrarias; `execute_deep_tasks` canónico y validado. |
| `sigma.binding` | Algunos objetos como campos de un resultado | Reexportar las operaciones y tipos de los cuatro módulos siguientes. |
| `sigma.binding.history` | HISTORY/BINDING sólo de un resultado | Constructores/codecs de HistoryCommitment y RoundBinding; `history_seed` y `history_step` independientes. |
| `sigma.binding.parameters` | PARAMETERS sólo de un resultado | `derive_trajectory_parameters`; `sample_uniform` con ByteReader Python y cursor exacto. |
| `sigma.binding.prepare` | Preparación implícita dentro de evaluate | `prepare_anchor`, `prepare_binding`, `prepare_input`, `derive_length_signature`; segunda pasada con MessageSink opcional; PreparedBinding con identidad operativa. |
| `sigma.binding.types` | Campos de resultado existentes | Constructores, validadores, codecs y proyección de Anchor, CardinalityDescriptor, JointSignature, LengthSignature, PersistentBinding, PublicTrajectoryHeader, TrajectoryParameters y TrajectoryWindow. |
| `sigma.cli` | Binario nativo separado | `build_parser` y `main` compatibles con argparse y el entry point Python; ejecutar la ruta nativa, sin instalar dos comandos que se sobrescriban. |
| `sigma.crypto` | Ninguna primitiva independiente | Reexportar HashAccumulator, ShakeReader y el hash de primitiva. |
| `sigma.crypto.primitives` | `hash_bytes` público calcula Sigma completo | `domain_tag` activo, hash de primitiva, HashAccumulator update/digest y ShakeReader.read con estado y vista de contadores compatible. |
| `sigma.instrumentation` | COUNTS/CAPTURE por operación completa | Scopes anidados que abarcan varias llamadas de bajo nivel; PrimitiveCounters.merge, active/record/extend helpers y fases tipadas para consumidores existentes. |
| `sigma.layout` | INIT_PLAN/PLAN de una evaluación | Reexportar construcción, codecs, derivación, longitudes y colocación independiente. |
| `sigma.layout.history` | PLAN de una evaluación | HistoryLayoutPlacement/Plan, `derive_history_layout`, `history_placed_length`, iteración y materialización limitada de round binding. |
| `sigma.layout.schedule` | INIT_PLAN de una evaluación | `derive_layout`, `placed_binding_length`, `iter_placed_binding`, `place_binding` con base externa. |
| `sigma.layout.types` | Plan serializado ya calculado | Constructores/codecs/proyección de LayoutPlacement y LayoutPlan. |
| `sigma.outputs` | inspect y campos de digest/evidencia | Reexportar tipos compatibles de digest y evidencia explícita. |
| `sigma.outputs.digest` | inspect, verify, verify_prepared y campos | Construcción independiente de Digest/ExplicitAuditEvidence; `digest_from_evaluation` para objetos compatibles construidos/reemplazados; StructureVerification es representación local. |
| `sigma.rounds` | Sin declaraciones propias en el módulo congelado | Conservar el namespace y sus submódulos. |
| `sigma.rounds.control` | Token y cancelación de operaciones | CancellableSource, `check_cancellation` y `checked_source` para replay independiente; no confundir solicitar cancelación con consultar su estado. |
| `sigma.rounds.evaluate` | evaluate con TRACE opcional | Alias Evaluation y dispatch Python compatible; llamadas de suite validan el perfil antes de consumir fuente. |
| `sigma.rounds.framing` | Ningún frame independiente | Constructores, encoded_length, to_bytes y write_to de InitFrame, RoundFrame, VectorRoundFrame, DeepBranchFrame y DeepFoldFrame; StateFrame como unión de tipos. |
| `sigma.rounds.trajectory` | Evaluación completa/ventana con flags | Tipos Wide/Deep/DeepVector/WindowEvaluation y fábricas por suite; construcción/proyección compatible de campos. Cuatro hooks privados observados se reservan al puente de investigación de 5.2. |
| `sigma.sources` | Constructores de fuente para consumo C | Reexportar clases; lectura/estado/close/snapshot de esas clases no se obtiene del ABI público. |
| `sigma.sources.canonical` | source_bytes/file/reader/replay | `byte_length`, `iter_chunks`, `closed`, `rolled_to_disk`, contexto de cierre; IncrementalSpoolSource update/finalize/snapshot y temp_dir; identidad y errores de cambios. |
| `sigma.sources.incremental` | hasher_* y resultado de checkpoint | Propietarios Python, close idempotente, contexto/campos de Checkpoint y semántica de excepción. No añade un algoritmo. |
| `sigma.sources.io` | source_file/reader + evaluate | Fábricas `digest_file`, `evaluate_file`, `evaluate_reader` con defaults y retención compatibles; rutas de bajo nivel comparten la misma política nativa. |
| `sigma.spec` | Context y Suite | Reexportar tipos. |
| `sigma.spec.codec` | inspect sólo acepta Digest/Explicit | `encode/decode_record`, `validate_record_prefix`, `encode/decode_bytes_sequence` genéricos con sus límites propios. |
| `sigma.spec.context` | context_new/parse/copy | Constructor de los 23 atributos y proyección de campos; ContextFieldId es metadata. No aplicar sólo el constructor por suite a dataclasses.replace. |
| `sigma.spec.encoding` | Sin helpers genéricos | Enteros, TLV, campo TLV, secuencia u16 y domain_tag histórico SIGMADST; DecodeError se mapea en Python. |
| `sigma.spec.ids` | Sólo algunos IDs pasan por argumentos C | Enums/constantes completas como presentación local, valores explícitos verificados contra metadatos nativos. No usar ordinales. |
| `sigma.spec.transcript` | Sin escritor o sink genérico | `encode_transcript` y TranscriptWriter con write_bytes/write_field/finish y fallo irreversible tras emisión parcial; sink Python síncrono. |
| `sigma.suites` | ID de suite | Descriptores WIDE/DEEP/DEEP_VECTOR y get_suite, con tipos de dataclass compatibles. |
| `sigma.suites.registry` | ID de suite/evidencia | Metadatos de SuiteDescriptor/EvidenceEnvelopeDescriptor, getters y validación de constructores; no se puede deducir todo de context_new. |
| `sigma.validation` | Categorías de estado C | ValidationError con doble herencia ValueError/TypeError y `require_int`; comprobación Python antes de convertir int/bool, sin motor criptográfico Python. |
| `sigma.version` | version y ABI | Constantes de versiones wire y familias activas/soportadas/transicionales; paquete y binario deben declarar identidades distintas cuando corresponda. |

## Conjunto mínimo de extensiones

No hace falta modificar el header sellado ni convertir cada método Python en símbolo público C. Mantener el ABI normal y añadir una superficie privada separada `sigma_py_v1_*`, empaquetada y versionada junto al binding. El diseño mínimo completo tiene estas familias de operaciones; pueden compartir un transporte de peticiones tipadas y respuestas propietarias consultables, pero los discriminadores y estados deben ser cerrados y validados en Rust.

1. **Valores y funciones sin estado.** Codecs genéricos, constructores/validadores/proyección de tipos, metadatos de registro, derivaciones de parámetros/longitud/historia/layout, longitudes, hash de primitiva y domain tags. Recibir objetos serializados y argumentos con ancho comprobado; devolver bytes/campos congelados. Usar los mismos constructores y funciones del core. Los límites genéricos de TrajectoryParameters/Window siguen separados de los límites de Header/Digest.
2. **Propietarios con estado y copia de respuesta.** HashAccumulator, ShakeReader, TranscriptWriter, spool/iterador de fuente y acumulador explícito de observaciones necesitan new/update o read/finish/copy/free con una máquina de estados. Un hash Sigma o un digest devuelto no puede sustituir estos cursores. Las respuestas de read/digest/checkpoint se calculan una sola vez y después se consultan/copian.
3. **Adaptadores síncronos de entrada y salida.** Reutilizar source_replay/cancel para fuentes cuando sea suficiente; añadir el sink de segunda pasada y los callbacks de ByteReader, base_chunks y sink de transcript/frame. Mantener errores extranjeros retenidos por el binding, las llamadas sin mutex interno y las comprobaciones exactas de longitud/identidad. Las APIs de iteradores requieren backpressure o pull acotado: no materializar toda fuente o frame para simular iteración.
4. **Backend directo.** Un endpoint privado que reciba lote/tareas y configuración permite ejecutar serial/thread/process y validar externos. Mantener la diferencia entre execute directo y execute_deep_tasks, cierre por llamada y cuota agregada CAPTURE. El callback público actual sigue sirviendo para evaluaciones completas.
5. **Observación explícita de compatibilidad.** Una handle por contexto Python, pasada a cada llamada privada y reinstalada sólo mientras Rust ejecuta esa llamada, permite anidación/merge/capture y record/extend sin dejar un scope TLS vivo entre entradas FFI ni introducir un registro global. La captura conserva presupuesto comprobado. Una opción privada de callback de fase Enter/Exit cubre al consumidor de rendimiento; ausencia de callback conserva el coste normal actual.

Las clases inmutables, enums, protocolos, igualdad/hash/repr, dataclasses.replace, tipos de excepción y validación inicial de tipos viven en la fachada Python. Eso no autoriza a reimplementar allí cálculo canónico. La serialización/validación nativa conserva autoridad sobre los datos que entran al motor. Un objeto Python construido o reemplazado puede existir sin acreditar relación con un mensaje; no se le concede procedencia de evaluación por el mero hecho de proyectarlo.

En el core ya existen los cálculos normales necesarios. Los ajustes mínimos de visibilidad/adaptación interna pendientes son: entradas comprobadas para valores y evaluaciones externas; emisión streaming accesible al adaptador; adapters de ByteReader/TranscriptSink y propiedad de iteradores; observación explícita por llamada. Para evaluaciones construidas por el usuario, separar la vista de campos/validación de traza de un resultado evaluado por Rust: importar campos no debe fabricar el testigo que exige el ABI público verify_prepared.

## Hooks observados para RUST-5.2

Los imports estáticos registrados contienen `_initial_state`, `_history_deep_tasks`, `_history_wide_transition` y `_history_deep_transition`. El core tiene `initial_state` y `transition` privados; el puente privado necesitará adaptadores funcionales que devuelvan la forma original sin duplicar la transición canónica. El inventario JSON liga cada import a su consumidor. No se propone ejecutar controles de investigación, campañas, mediciones de dureza ni añadir suites. Los scripts de fuzz importan codecs y tipos, que quedan cubiertos por las familias anteriores.

## Pruebas que faltan para cerrar la cobertura

- Instalar la rueda nativa fuera del checkout y comparar los 38 módulos, exports, firmas, propiedades, clases, defaults, herencias y parámetros por nombre con freeze.json. Una prueba que importe el paquete antiguo no cuenta.
- Demostrar cada familia ausente con casos originales de ingeniería: cursor SHAKE fragmentado/cero/límite, sink fallido tras bytes parciales, dos pasadas de prepare y tercera de INIT, codecs genéricos, estado del spool y ejecución directa de backend.
- Probar observadores anidados y simultáneos a través de varias llamadas, conservación de excepciones extranjeras, cuota antes de asignar y restauración en error.
- Probar construcciones y dataclasses.replace que conservan estructura pero invalidan la traza, sin atribuirles procedencia evaluada; conservar los rechazos y el momento de consumo de la fuente.
- Para cada import observado, comprobar identidad del artefacto nativo y que la llamada llega a Rust. Declarar por separado 5.1 público y 5.2 privado; no cerrar una fase sólo porque pasan los once exports centrales.

No se han añadido símbolos ni código de ejecución con este mapa. La propuesta requiere revisión antes de fijar la ABI privada.
