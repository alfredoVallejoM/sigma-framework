# Contrato de conservación de Sigma

Este documento vincula la [especificación](../../specification/SIGMA.md) al código de `db8d3848a1e0c43d69837d2d9385464c481193df`. El texto de la especificación aún se identifica como borrador. Cualquier diferencia entre los bytes congelados, la implementación, la referencia independiente y el texto se reproduce y registra antes de decidir. No se resuelve por votación entre implementaciones ni regenerando resultados desde el port.

## Qué se compara

Para una suite registrada, contexto completo y secuencia canónica de bytes, exigir igualdad exacta del resultado serializado y de los objetos observables que correspondan a cada ruta. Equivalencia incluye aceptar los casos válidos, conservar los rechazos, el momento de consumo de una fuente y la propiedad de recursos. Se permiten diferencias en organización interna, direcciones, planificación efectiva, tiempos y mensajes no contractuales. Los diagnósticos comprobados por tests conservan sus categorías y fragmentos relevantes. Comparar por separado los contadores físicos y la vista de compatibilidad Python.

| Suite | ID | Perfil de ronda | Estado | Historia, valor | Transición |
|---|---|---|---|---|---|
| Sigma-Wide | 0x0321 | 0x0301 | 64 B | 64 B | Escalar |
| Sigma-Deep | 0x0323 | 0x0302 | 64 B | 64 B | Cuatro resultados y fold |
| Sigma-DeepVector | 0x0324 | 0x0303 | 256 B | 64 B | Cuatro resultados concatenados en orden |

Los tamaños de estado e historia describen valores internos. El digest público contiene registros, cabecera y ventana de longitud variable. Su ABI no admite un tamaño universal de 64 ni de 256 bytes. `0x0302` como identificador de evidencia pertenece a su propio espacio de IDs.

## C1 · Codificación exacta

- `spec/ids.py` y `suites/registry.py` gobiernan los identificadores. Mantener el valor explícito de cada enumeración, sin depender del ordinal, del tamaño de una enum C ni del orden de inserción de un mapa.
- Registro pequeño de magic de 8 bytes, versión 3 en u16 y longitud de cuerpo u32. Campos tag u16 positivo, longitud u32. Enteros sin signo big-endian. Comprobar coincidencia exacta de tamaños y conjunto de campos, orden estricto y entrada agotada. Verificar los discriminadores fijos antes de copiar o descodificar cuerpos anidados. Cuerpo y campo de hasta 2^20 bytes. La longitud total incluye los 14 bytes adicionales.
- Separar secuencia de enteros u16 con cuenta u16 de la secuencia de bytes con cuenta u16 y longitudes u32, entre 1 y 64 ítems no vacíos de hasta 65 536 bytes. Respetar límites específicos del tipo al construirlo. Las listas de algoritmos activas son las cuatro entradas ordenadas del registro.
- Transcript `SIGMA3TR` con versión y dominio de dos bytes cada uno, seguido por campos con longitudes u64. Separador activo `SIGMA3DS` más dominio u16 de `crypto/primitives.py`. La utilidad histórica homónima de `spec/encoding.py` usa `SIGMADST`. Clasificarla por ruta de importación y evitar que el código activo la seleccione accidentalmente.
- Ante longitud imposible, orden incorrecto o aritmética que exceda el tipo de destino, devolver error antes de reservar. Sumar cabeceras, cuerpo, colocación y rangos mediante operaciones comprobadas. No convertir una longitud u64 en tamaño de memoria sin verificar el límite local. Un fallo tras emitir parcialmente un campo invalida el escritor. Antes de emitir bytes se mantiene la semántica de validación de argumentos.
- `SIGMACT3` contiene 23 campos. Respetar el orden de `Context.to_bytes`, distinto del orden de argumentos del constructor. Componentes libres salt, challenge y application_context de 0 a 4096 bytes cada uno, incluyendo NUL. El resto coincide exactamente con los descriptores. `branch_count=4` también en Wide por las cuatro primitivas de ancla. El bloque registrado es 1 MiB aunque la entrada se fragmente de otra manera.

### Capas de validación

El valor aislado `TrajectoryParameters` admite target_round de 0 a 1 000 000 y state_count de 1 a 64. La cabecera pública restringe a 2…32 y 2…4 respectivamente. Un estado genérico de la ventana admite hasta 4096 bytes, todos los estados tienen anchura uniforme y el Digest exige la anchura de la suite. No endurecer el parser genérico trasladando prematuramente las restricciones del consumidor. En Python deben rechazarse bool y coerciones allí donde se exigen enteros. Conservar la compatibilidad dual de `ValidationError` con ValueError y TypeError.

## C2 · Dependencias y objetos de evaluación

| Frontera | Entrada y resultado | Invariante y observación |
|---|---|---|
| Registro y primitivas | Contexto validado, algoritmo, dominio y fragmentos | SHA-512, SHA3-512, BLAKE2b-512 y SHAKE256 con salida de 64 B en el orden registrado. Proveedor establecido, sin implementar primitivas propias. Comparar entrada por dominio, orden, longitud y bytes. |
| Preparación | Contexto y fuente reproducible → ancla, descriptor de cardinalidad, firma de longitud, firma conjunta e identidad de fuente | `prepare_anchor` reproduce una vez. `prepare_input` hace dos reproducciones en total, con el observador opcional sólo en la segunda. Validar conteos e identidad. El SHA-256 operativo de las lecturas no forma parte del wire. |
| Parámetros | Contexto y binding persistente → t, k | Lectura contigua del mismo cursor en el orden original. Conservar consumo en singleton, rechazo y límites del lector de 1 MiB. Ensayar lecturas fragmentadas, nula, límite y exceso con lector de prueba. |
| INIT | Fuente, binding, plan y contexto → estado inicial e historia inicial | Tercera reproducción de la misma entrada con comprobación final de identidad. Comparar el frame completo en streaming. En DeepVector el mismo flujo alimenta las cuatro ramas. |
| Colocación | Cuatro campos en INIT y cinco en ronda | Slots en la base original, incluidos extremos y empates por ID. Conservar el plan y el flujo colocado. Tratar separadamente los límites de materialización de base y del frame INIT codificado. |
| Ronda | Estado anterior, compromiso histórico anterior, posición y binding → sucesores | Ambos sucesores consumen el mismo par anterior. El índice del compromiso corresponde al de la ronda. En DeepVector todas las ramas reciben el vector completo y el nuevo valor conserva las cuatro salidas. En Deep se conserva el fold. |
| Retención | r = t + k − 1 transiciones | Traza completa de r+1 estados e historias, r planes y r grupos de ramas donde proceda. Ventana de exactamente k estados, desde t hasta r, ambos incluidos. El modo ventana conserva el preparado y la cabecera exigidos, sin acumular la traza completa. |
| Evidencia | Contexto, cabecera y ventana → `SIGMA3DG` | Orden, perfil, dominio, suite, longitud, firma, parámetros y anchuras validados. `SIGMA3EA` encapsula digest y binding explícito con discriminadores propios. |

### Argumento de conservación que acompañará al código

El revisor comprobará el caso inicial mediante coincidencia de las secuencias de bytes enviadas a los proveedores. En la inducción supone igualdad de contexto, binding, índice, historia y estado. Debe justificar igualdad de layout y framing, correspondencia de resultados por posición y conservación simultánea de los dos sucesores. La proyección de la ventana se justifica por sus índices y la codificación canónica por su orden y longitudes. Cerrar por separado la equivalencia del replay y de cada backend. Documentar hipótesis sobre proveedor, cumplimiento del contrato de fuente y ausencia de errores de recursos. Los ejemplos no sustituyen esa revisión y el argumento escrito no equivale a una prueba mecanizada.

### Validación en los límites

Distinguir objetos decodificados, construidos internamente y validados por el motor. Campos privados y constructores comprobados. Un plan interno puede evitar una recomprobación si queda ligado al contexto, longitud, binding, índice e historia que lo originaron. Un objeto recibido del exterior, incluso de un binding, necesita validación completa. No aceptar una bandera de confianza del usuario. Mantener la validación explícita de trazas y su capacidad de detectar inconsistencias. Validar una traza sin el mensaje original no acredita la relación con dicho mensaje.

## C3 · Semántica de verificación

| Operación | Resultado esperado | Prueba decisiva |
|---|---|---|
| parse y `verify_structure` | Ante digest canónico, objeto válido con `structure_valid=True` y `message_binding_verified=False`. Wire mal formado produce error. | Una evidencia bien formada con contenido discordante puede superar la inspección y fallar en verificación completa. |
| `verify_prepared` | Compara los bytes completos de una evaluación ya obtenida con la evidencia. | No abrir ninguna fuente. Identificar claramente su procedencia y alcance. |
| `verify` y `verify_full` | Contexto esperado obligatorio. Si difiere, False antes de comenzar a leer. Si coincide, recalcular desde la fuente y comparar el digest completo con una rutina equivalente a compare_digest. | Variar suite y cada campo de contexto, mensaje y estado. Distinguir discrepancia de evidencia y fallo de I/O. |
| `verify_explicit_full` | Validar coherencia con cabecera, parámetros derivados, binding publicado y digest completo. | Probar cruce de envolturas, binding incompatible y discrepancia de contexto. |

El núcleo no debe deducir el contexto esperado a partir del documento que verifica. Una cancelación, error de lectura o fallo de backend no se convierte en un dictamen de mensaje inválido.

## C4 · Fuentes, almacenamiento y cancelación

1. `BytesSource` toma bytes inmutables. Una fuente canónica declara longitud u64 y admite repeticiones. Rechazar trozos vacíos intermedios, mayores que lo solicitado o de tipo incorrecto. Validar longitud exacta al terminar. Distinguir EOF normal del chunk vacío inválido. El código que presta la fuente sigue siendo su propietario.
2. `StableFileSource` compara metadatos de ruta y descriptor antes y después, tamaño real y huella de contenido entre pasadas. En Windows conservar la comprobación de contenido por ruta adicional. Documentar qué puede detectar el sistema de archivos. Asegurar la coherencia de las lecturas observadas, sin prometer una instantánea atómica frente a toda modificación concurrente.
3. `hash_file` usa `snapshot=True, use_mmap=False` por defecto. Guardar la primera lectura estable y comprobar la segunda. La ruta mmap crea su propia copia privada incluso con snapshot desactivado. En archivos vacíos no crear un mapa de longitud cero. Unificar copias sólo si se conserva la garantía de ambas rutas y se acredita en pruebas de cambios y recursos. Ninguna referencia segura a un mapa debe sobrevivir a su propietario ni admitir escritura externa.
4. `hash_reader` consume al lector una vez y conserva un spool reproducible. Tamaño de lectura 1…2^24, predeterminado 1 MiB. RAM mínima 1 byte, predeterminada 1 MiB. Spool total por defecto 1 GiB, límite 0 admite sólo entrada vacía. Con RAM superior a un límite positivo, el lector recorta la RAM al límite y el incremental rechaza la configuración. Separar RAM del spool, espacio temporal, buffers, trazas y copias. Probar debajo, en y encima de cada umbral. El lector prestado permanece abierto.
5. Cada operación posee sus temporales. Creación privada y exclusiva, limpieza tras retorno, error o cancelación. Si falla una escritura parcial se debe recuperar exactamente el prefijo o pasar a estado fallido. No emitir un digest de una entrada truncada. Registrar el máximo agregado durante checkpoints y snapshots simultáneos. Un límite del spool individual no es un límite global del proceso.
6. Cancelación cooperativa y monotónica en límites de lectura, escritura y ronda. Comprobar antes y después de llamadas de usuario donde sea posible. No prometer preempción de una llamada bloqueante. Definir publicación del resultado como punto de terminación. Una cancelación ya observada impide publicarlo. Documentar cualquier diferencia de precedencia con Python bajo carrera.

## C5 · Máquina de estados incremental

| Estado y operación | Transición válida | Si falla |
|---|---|---|
| Nuevo | Activo, offset cero y sin rollover | Liberar recursos adquiridos |
| Activo, update | Añadir todos los bytes, actualizar offset y rollover | El exceso de cuota se detecta antes de escribir y conserva el prefijo. Error parcial sin recuperación deja sólo cierre. |
| Activo, checkpoint | Copia reproducible, digest del prefijo, offset y provisional verdadero. Vuelve activo. | Cancelación o fallo de la evaluación del snapshot conserva el original. Liberar siempre la copia. |
| Activo, finalize | Consumir exactamente una vez, pasar a terminado y cerrar la fuente | La finalización iniciada consume el objeto incluso si se cancela. Sin reintento implícito. |
| Terminado | Sólo cierre y liberación | Repetir finalize, update, checkpoint, offset o rollover produce error de estado |
| Cierre | Idempotente en la interfaz de alto nivel | Cualquier uso posterior salvo cierre da error. La propiedad C termina en la liberación única. |

## C6 · Backends y observadores

- Wide rechaza cualquier selección explícita de backend Deep, incluido serial. Deep y DeepVector usan serial por defecto sin pool. Cero trabajadores en un backend paralelo solicita la selección automática limitada a 64. Validar enteros de 1 a 64 si se fijan explícitamente.
- Pool diferido por evaluación, reutilizado dentro de las rondas y cerrado antes de retornar. Sin compartirlo entre hashes, checkpoints ni finalización. Ejecutar un backend directamente tiene duración de una llamada. La ruta de procesos usa workers nuevos, sin depender de un intérprete ni de heredar el estado del llamador.
- Protocolo privado del worker con versión, longitud acotada, identificador de solicitud, índice, posición, algoritmo, dominio y frame. Respuesta asociada a la solicitud con posición, resultado y observaciones solicitadas. Comprobar terminación, longitud y pertenencia antes de aceptar. Resolver fallos de arranque, EOF y ejecución cerrando canales, esperando hijos y reportando error. Evitar bloqueo por canales llenos drenando respuestas durante el envío.
- Recibir exactamente las posiciones encargadas, una vez cada una, ordenar y verificar anchura de 64 B antes de consumir. Mantener la comprobación del valor por recálculo para todo backend externo, incluidas subclases. La declaración de un nombre igual al de un backend nativo no cambia su tratamiento.
- Conservar dos observadores independientes por operación, captura de entradas y contadores. El modo por defecto no guarda entradas. Captura explícita sólo con consentimiento del consumidor y presupuesto comprobado. No volcar mensajes en logs. Los contadores se agrupan por algoritmo y dominio. Orden de fusión determinista por posición. Anidación, excepciones y ejecuciones simultáneas deben restaurar el scope anterior.
- La vista de compatibilidad reproduce las observaciones Python de lectores XOF y llamadas observables. El proveedor nativo puede realizar otras llamadas físicas. Las mediciones físicas reportarán la actividad real y su unidad sin atribuirles el modelo Python. En caso de cambio de algoritmo interno de ejecución conservar una ruta de observación compatible y comprobar expresamente los eventos de ambas. Ningún medidor modifica los bytes devueltos.
