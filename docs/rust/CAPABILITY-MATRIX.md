# Matriz de conservación y bindings

El fichero [inventory.jsonl](evidence/inventory.jsonl) da la ruta exacta, SHA-256 de contenido, declaraciones, exports explícitos, imports estáticos de sigma y responsables por tarea. Cada módulo `sigma/` tiene un destino principal. Los métodos delegados, reexportaciones y divisiones entre módulos se completan con esta matriz. `ticket` marca el primer responsable, no limita las fases que repiten una prueba. La lista de firmas sintácticas omite tipos de retorno implícitos, métodos generados por decoradores y dependencias dinámicas. Por eso se exige además una comparación de API instalada y comportamiento.

## Superficie pública

El crate se consume directamente desde Rust. La columna C usa sufijos de `sigma_v1_` del [header](design/sigma.h). Python, C++ y Go recubren ese mismo contrato. El consumidor Python debe seguir importando `sigma`.

| Export Python | Rust previsto | ABI | Resultado mínimo comprobable |
|---|---|---|---|
| Suite | Suite | suite numérica en context_new y result_info | Tres nombres y valores exactos. Rechazo de IDs desconocidos. |
| Context | Context::for_suite, from_bytes, to_bytes | context_new, context_parse, context_copy | Constructor, igualdad, campos libres binarios y wire íntegro. |
| Digest | Digest::from_bytes, to_bytes | inspect, result_info, result_copy | Contexto, cabecera, ventana e igualdad tras reconstrucción. |
| Hasher | Hasher::new, update, checkpoint, finalize, close | hasher_new, hasher_update, hasher_info, hasher_checkpoint, hasher_finalize, hasher_free | Offset, rollover, cierre explícito/automático y estados inválidos. |
| Checkpoint | Checkpoint | hasher_checkpoint, result_copy | Prefijo, digest y provisional verdadero. |
| evaluate | evaluate con retención completa | evaluate con TRACE, result_copy, validate_trace | Acceso a los campos de WideEvaluation, DeepEvaluation o DeepVectorEvaluation. |
| hash_bytes | hash_bytes | hash_bytes | Entrada prestada en la ruta directa, salida canónica propietaria. |
| hash_file | hash_file | source_file y evaluate | Rutas nativas y las cuatro combinaciones de snapshot y mmap. |
| hash_reader | hash_reader | source_reader y evaluate | Una lectura exterior con límites, temporales propios y lector aún abierto. |
| verify | verify | verify | Contexto explícito, discrepancia antes de leer, recalcular y distinguir error. |
| verify_structure | verify_structure | inspect | Sólo coherencia estructural. Preservar los dos indicadores públicos. |

`sigma.api` y `sigma.__init__` tienen los mismos once exports. Conservar además versión y autor. No copiar sin más el número de versión de la distribución antigua al nuevo binario. Mantener el nombre del módulo y separar las instalaciones para no cargar accidentalmente dos distribuciones que instalan las mismas rutas.

## Contratos de submódulos

| Fuentes en sigma | Destino complementario y obligación | Pruebas que fijan el comportamiento |
|---|---|---|
| spec, suites, validation, version | Codecs y registro comunes. Módulos Python compatibles para constructores, excepciones, IDs y accesos documentados. | test_spec_encoding, test_numeric_validation, test_versioning, test_codec_closure, test_sigma_codecs |
| crypto, spec/transcript | Acumuladores, lector, escritura progresiva, observadores y fallo irreversible al emitir parcialmente. | test_primitives_transcript, test_transcript_boundaries, test_instrumentation |
| binding | Preparación parcial y completa, tipos, historia, parámetros, segundo sumidero e identidad. | test_types, test_sources_binding, test_parameters, test_history_feedback |
| layout y rounds/framing | Disposición inicial y de ronda, iteradores y materialización limitada. Frames, fold, índices y equivalencia de longitudes. | test_layout, test_framing, test_history_negative, test_sigma_vectors |
| rounds/evaluate y trajectory | Fábricas de evaluaciones, despacho, ventana sin traza y validación explícita de traza. | test_trajectory, test_window_evaluation, test_trace_validation, test_sigma_reference |
| outputs/digest | Digest, estructura y evidencia explícita con comparación preparada, verificación pública y explícita. | test_digest, test_sigma_verify_bindings, test_sigma_api |
| sources y rounds/control | Bytes, archivos, mapas privados, lector, spool, incremental, token y estados. | test_file_snapshot, test_io, test_resource_policy, test_sigma_api |
| backends y observabilidad | Backends, tareas independientes, clases de resultado, ejecución externa verificada y observadores anidados. | test_backends, test_instrumentation, test_performance_ledger |
| api, cli, exports y empaquetado | API compatible, binario nativo, punto de entrada Python y reglas de distribución propias. | test_sigma_cli, test_release_artifacts, test_library_gate, test_engineering_sources |

Los nombres de tests son stems. Los 52 archivos están asignados en el inventario, incluidos los que sólo protegen artículos, manifiestos, estadísticas o herramientas. Los tests del artículo se mantienen en el entorno original. Para tests que inspeccionan una implementación concreta, ejecutar su versión original contra la base y demostrar el mismo efecto con una prueba nativa que cite su ruta y función. Registrar la sustitución. Un test que sólo importa el paquete congelado no acredita al candidato.

## Siete consumidores experimentales con importación directa

| Archivo bajo experiments | Acoplamiento que debe resolverse | Evidencia de integración |
|---|---|---|
| seeds.py | Context y Suite desde submódulos | Mismos bytes de contexto, sin importar la distribución antigua. |
| runner.py | Suite, identidad de fuentes y entorno ligados al estudio | Mantener el runner de estudio intacto. Usar un espacio de ingeniería independiente y comparar la expansión de trabajos sin adquisición. |
| conformity.py | API pública, clases tipadas, codecs, traza completa, frames y fuentes | Repetir los contratos pertinentes con la implementación seleccionada. Verificar los tipos que comprueba isinstance. |
| construction.py | Importa cuatro helpers privados de trajectory, además de preparación, layout, framing y tareas | Interfaz privada de compatibilidad para los consumidores existentes. La continuación canónica debe coincidir con el hash completo. Ningún control de investigación se convierte en digest oficial. |
| dependency.py | Importa _history_deep_transition y objetos de evaluación | Mantener nombres y forma de resultados en el entorno de investigación. Comprobar compatibilidad funcional de imports y tipos. |
| adaptivity.py | Tipos y serialización de preparados, compromisos y layouts | Comparar lectura y escritura de fixtures, identidad de fuente y consistencia de los objetos transportados. |
| performance.py | Instrumentación, clases de backend, spool, P1 y continuaciones. El perfilador depende de nombres de funciones Python. | Medición nativa explícita de fases. Si faltan eventos, declarar dato no disponible. Verificar que la prueba instalada ejecuta Rust. |

Además hay importaciones directas en `scripts/fuzz_codecs.py` y `scripts/fuzz_atheris.py`. `scripts/validate_project.py` contiene un cliente embebido en un string para probar la rueda. Revisar también referencias por cadena, monkeypatch, imports relativos, punto de entrada de `pyproject.toml`, manifiestos y comprobaciones de contenido de paquetes. El inventario por AST no los descubre todos.

## Adaptación por lenguaje

### Python

- Distribución construida desde `bindings/python/pyproject.toml`. Situar `sigma/{__init__,api,_native,_errors,_owners,cli}.py` y subpaquetes existentes bajo `bindings/python`. Cargar la biblioteca empaquetada por ruta controlada. Declarar firmas y tipos C completos. Propuesta inicial de transporte mediante `ctypes.CDLL`. Confirmar liberación del GIL en el intérprete objetivo mediante concurrencia observable y reentrada controlada en callbacks.
- Convertir a tipos compatibles e inmutables donde corresponde. Conservar `dataclasses.replace`, igualdad, hashing de las clases que lo permiten, excepciones y parámetros sólo por nombre. Validar bytes frente a bytearray, Suite frente a int y bool frente a int antes de convertir. Mantener vivas referencias a buffers y callbacks hasta el retorno. Capturar excepciones de callbacks y conservar la causa al mapearlas. No enviar un callback Python a los procesos nativos.
- Una llamada gruesa para el cálculo habitual y después las copias necesarias. El lector sólo cruza por bloque. Un objeto `CanonicalSource` personalizado requiere replay con reset, validación de fragmentos y longitud exacta. La ruta de backend Python personalizado recibe el lote y conserva la verificación por el núcleo. El token compartido requiere que otro hilo pueda cancelarlo sin esperar al cierre de la operación.
- El API público C cubre el uso normal. Para los submódulos de bajo nivel definir en `bindings/python/compat` un puente privado versionado junto a la rueda de investigación. Usar símbolos privados separados para codecs auxiliares, proyección de tipos, preparación, validadores y hooks internos existentes. El adaptador devuelve tipos compatibles, dirige la ejecución canónica a las mismas funciones Rust y no depende del Python productivo antiguo. Los controles del estudio se conservan en su entorno. No añadirlos al catálogo público de suites.
- Antes de cerrar 5.2, por cada import registrado ejecutar el consumidor y verificar que no queda ninguna sustitución sin probar. En cada entorno registrar `sigma.__file__`, versión, backend solicitado/real, biblioteca cargada y huella del artefacto. Probar sin biblioteca, con versión incompatible y con el directorio fuente presente pero fuera de sys.path. Un fallo tiene que ser visible.

### C, C++ y Go

- `conformance/c/client.c` sirve como consumidor independiente y prueba de enlace. Probar C11 sin depender de un compilador C++.
- `bindings/cpp/include/sigma.hpp`, C++17, propietarios RAII con deleter correcto, movibles, copia explícita donde se admita. Cerrar una sola vez. Las funciones de retorno capturan excepciones antes del límite C. Pruebas de destrucción en error y de objetos movidos.
- `bindings/go/{go.mod,sigma.go,callbacks.go,sigma_test.go}`. cgo con adaptador C. Copiar al devolver memoria propiedad de la biblioteca. Para callbacks persistentes usar identificadores gestionados, sin retener punteros Go en C tras el préstamo permitido. `Close` explícito, cierre concurrente coordinado y prueba con detector de carreras en plataformas compatibles. Traducir cancelación del contexto del consumidor al token nativo y esperar fin de uso antes de liberar.
- Los tres clientes deben exponer las familias del contrato común y declarar sus capacidades. Java, .NET y Julia pueden integrarse por ABI. Su soporte queda sin acreditar hasta disponer de clientes probados.

### CLI y artefactos

`sigmahash hash FILE --suite wide|deep|deep-vector` admite los tres campos hex opcionales vacíos por defecto, emite hexadecimal o crea binario con `-o/--output` en modo exclusivo. Comprobar que no sobrescribe archivo de entrada, salida existente o destino de enlace. `inspect` exige digest válido binario o hex, limita la lectura a `2 × (2^20 + 14)` bytes y conserva el JSON con suite, ID, salt, challenge, application_context, state_bits, state_count y los dos indicadores de verificación. `verify FILE EVIDENCE` exige suite y los tres campos explícitos aunque sean vacíos. Comparar el JSON y salidas 0 por éxito, 1 por discrepancia y 2 por uso o error de datos. Diferenciar stdout y stderr.

Construir paquetes limpios por plataforma con sólo librería, worker, interfaz, licencias y recursos necesarios. Separar herramientas de investigación y fuentes congeladas. La validación antigua del wheel/sdist está diseñada para Python. Mantenerla y añadir una lista explícita de contenido nativo por plataforma. Evitar que el binario CLI y el entry point de Python se instalen mutuamente encima. Probar instalación de consumo, desinstalación y vuelta a la distribución anterior en entornos aislados.

Referencias de implementación para la revisión de bindings · [ctypes](https://docs.python.org/3/library/ctypes.html) y [reglas de cgo](https://pkg.go.dev/cmd/cgo#hdr-Passing_pointers).
