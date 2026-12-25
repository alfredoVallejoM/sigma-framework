# Protocolo de medición y decisión

Versión propuesta para la campaña de recuperación. Especificación previa al piloto, pendiente de revisar y sellar con el entorno real. Los umbrales de ingeniería nuevos se declaran como propuestas. Sólo se puede cambiarlos con justificación previa a observar la confirmación y un nuevo identificador de protocolo. No se reetiqueta ninguna medición anterior.

## 1. Alcance y clientes

Se conserva la matriz de [74 celdas históricas](baseline.csv), las tres suites y la semántica del [cliente de coste](../../benchmarks/native/protocol.md). A se reinstala desde la referencia original. B0, C0 y D0 son Rust, ABI C y paquete Python nativo originales. B1, C1 y D1 son los tres clientes equivalentes del candidato.

Usar dos máquinas físicas Linux x86_64 GNU distintas. H1 representa el entorno original i5-6600 o una nueva referencia explícitamente identificada si no está disponible. H2 debe tener otra microarquitectura. Documentar memoria, almacenamiento, caché, frecuencia, afinidad, cuotas, temperatura y procesos competidores. No mezclar resultados entre equipos ni imputar los de una máquina a otra. CPython 3.13 se usa para la confirmación principal, misma compilación para A/D0/D1 por equipo. Verificar también los intérpretes soportados y los consumidores indicados en RP4. La segunda arquitectura de CPU dentro de x86_64 no constituye una segunda plataforma del producto.

| Trabajo | Diseño por máquina | Celdas | Bloques |
|---|---|---:|---:|
| P1 | 3 suites × 128 B, 8 KiB, 1 MiB y 64 MiB | 12 | 504 |
| P5 | 3 × 256 KiB, 16 MiB y 256 MiB en lector | 9 | 378 |
| P6 | 3 × 256 KiB y 16 MiB × segmentos de 4 KiB y 1 MiB | 12 | 504 |
| P7 | 3 × 8 KiB y 1 MiB × estructura y verificación completa | 12 | 504 |
| P8 | Deep y DeepVector × 128 B y 1 MiB × serial, 2/4 hilos y 2/4 procesos | 20 | 840 |
| Archivo | 3 × 256 KiB, 16 MiB y 256 MiB, copia privada, mmap desactivado | 9 | 378 |
| Total | 42 bloques por celda, siete clientes | 74 | 3.108 |

Son 21.756 observaciones cronometradas por máquina y **43.512 en total**, además de pilotos, calentamientos e instrumentación. El diseño ejecuta 6.216 bloques entre las dos máquinas. Una observación por cliente puede contener un lote de varias operaciones. La unidad de inferencia es el bloque emparejado.

La proyección puramente orientativa con los costes históricos, suponiendo que el candidato cueste lo mismo que su predecesor y agregando dos calentamientos por cliente, es de unas 27 horas por máquina sólo para operaciones y calentamientos. Faltan preparación, procesos, referencia, validaciones y cargas adicionales. Calcular el presupuesto real con el piloto. La ejecución cara se reserva al candidato integrado que ya haya superado los diagnósticos y la revisión funcional.

## 2. Diseño en tres escalones

### Desarrollo y piloto

- En desarrollo usar dominios de datos identificados y disjuntos, ocho pares exploratorios por contraste pertinente. Antes de aceptar una modificación, repetir control y reversión. No convertir estas observaciones en confirmación.
- El piloto final ejecuta una matriz completa por host, al menos un bloque por celda. Validar previamente los controles de perturbación, coste de arranque y tamaños de lote. Fijar lotes por host, celda y cliente mediante la receta original de aproximadamente 100 ms por lote con límites 1–8.192. P5, P6 y archivo tienen lote 1. Dos calentamientos fuera del cronómetro. Congelar el plan antes del primer dato confirmatorio.
- La cifra 42 equilibra siete posiciones en tres sesiones y permite un límite para la mediana sin asumir normalidad. No garantiza potencia para detectar mejoras marginales. El piloto debe incluir una simulación de potencia sobre la dispersión de desarrollo, como mínimo para efecto nulo, pérdida del 5 % y ganancia del 10 %. Si no basta, rediseñar y volver a sellar antes de confirmar. Nunca añadir repeticiones tras mirar el resultado.

### Confirmación

Usar [sigma_perf_guard.py](../../tools/sigma_perf_guard.py) para generar el orden. Cada máquina realiza tres sesiones separadas de 14 bloques por celda. En cada sesión, dos ciclos de rotaciones en sentidos opuestos equilibran las posiciones. Las celdas se intercalan. Sellar el orden generado y su huella en cada host. Usar el generador de mensajes existente con el dominio y caso del plan. P1/P7/P8 comparten entrada y evidencia cuando coinciden suite, tamaño y repetición. P5/P6/archivo comparten entrada cuando corresponda. Los dominios de piloto y desarrollo deben ser diferentes del de confirmación.

El controlador debe ejecutar cada cliente en un proceso limpio, de forma secuencial dentro del host. El cronómetro incluye el trabajo necesario para cada operación pública, serialización, copias, liberación, capturas, cierres y creación diferida de workers. Excluir preparación compartida, construcción de los datos de referencia y escritura de informes. Finalizar cualquier materialización aplazada exigida por el contrato. En P7 medir además el consumo completo, para impedir que desplazar coste al primer acceso pase desapercibido. La comprobación de resultado ocurre fuera del cronómetro. Recoger el resultado de cada elemento o un control equivalente verificable que detecte respuestas intermedias incorrectas sin añadir un sesgo entre clientes.

No generar tiempos ordinarios con perfilado activo. No mezclar instrucciones de compilación con mediciones. Separar carga en frío de proceso, caché de página caliente y archivo nuevo. No afirmar caché fría sin comprobarla. Mantener el host sin tareas competidoras. Si hay una interrupción, conservar el registro y marcar inválida la adquisición afectada. Antes de repetir, documentar la incidencia y el nuevo identificador. No completar huecos copiando ni sustituyendo sólo las observaciones desfavorables.

### Lectura de resultados

Para cada bloque usar `tiempo por operación = elapsed_ns / lot`. La razón de interés es `tiempo_control / tiempo_candidato`. Un valor mayor que 1 favorece al candidato. Cada celda y máquina debe superar los seis contrastes A/B1, A/C1, A/D1, B0/B1, C0/C1 y D0/D1. Informar también C1/B1, D1/B1 y D1/C1 como diagnósticos. Un B1 más rápido no compensa un D1 más lento.

1. **Control simultáneo de mediana.** 74 celdas × 6 contrastes × 2 máquinas = 888. En cada contraste ordenar las 42 razones emparejadas. El límite inferior unilateral es la novena menor, pues la suma de las probabilidades binomiales de 0 a 8 con n=42 y p=0,5 no supera 0,05/888 y la suma hasta 9 la supera. Es un límite conservador con Bonferroni para medianas bajo bloques independientes con mediana común. La dependencia entre contrastes que comparten controles es admisible. Examinar autocorrelación, deriva, orden, temperatura y efecto de sesión. Si falla la independencia de los bloques o hay regímenes incompatibles, suspender la inferencia y rediseñar antes de una nueva adquisición.
2. **Umbral de no inferioridad propuesto.** Exigir límite de mediana y media geométrica puntual ≥ 0,95 en todos los contrastes. Esto tolera hasta un 5,26 % adicional en tiempo bajo ese umbral de razón. Una fila inferior o incierta impide declarar cerrada la campaña. Una fila en el margen puede acreditar no inferioridad dentro del margen, nunca una aceleración. Para declarar eliminada una pérdida puntual, exigir además media geométrica ≥ 1 en la fila afectada. Publicar las diferencias absolutas y los casos con pérdidas residuales aunque sean pequeñas.
3. **Mantener el análisis primario.** Para A/D1 en P1 de 1 y 64 MiB por suite y host, media geométrica y remuestreo por bloque emparejado. Doce intervalos bilaterales percentiles, 100.000 réplicas cada uno, colas 0,025/12 y 1−0,025/12. Usar `random.Random("sigma-perf-primary-v1/" + host + "/" + cell_id)`, `randrange(42)` con reemplazo e interpolación lineal en (n−1)p. Exigir límite inferior ≥ 0,95. Para una mejora demostrada, exigir límite inferior > 1, y > 1,25 para la calificación de sustancial en esa celda. El bootstrap es aproximado y su familia es independiente como decisión estadística de la familia de medianas. No atribuir una cobertura conjunta del 95 % a ambas familias.
4. **Revisión por sesiones y recursos.** Publicar las tres medias geométricas por sesión y el peor resultado por ruta. Si una sesión pierde más del 10 % en tiempo, investigar la dispersión antes de decidir. No anunciar p99 con 42 bloques. Publicar valores individuales, rango, mediana, cuartiles, tamaños de lote y medidas por sesión.
5. **Decisión.** Un fallo funcional, de custodia, de recursos, un intervalo insuficiente o un contraste bloqueado impide la promoción. El objetivo estricto de corregir todas las pérdidas exige además eliminar las pérdidas puntuales detectadas contra A en B1, C1 y D1. El control bloquea toda media geométrica inferior a 1 frente a A, incluso en rutas nuevas, y exige revisar cualquier nueva degradación. Conservar todas las filas, incluido el caso de una ventaja previa que haya disminuido. Registrar por separado si la no inferioridad fue demostrada, si persisten pérdidas puntuales y si existe evidencia de superioridad.

## 3. Pruebas que se añaden a la matriz

Son obligaciones de producto, con salidas y consumos identificados. Los resultados se publican separadamente. No se agregan a las 74 celdas como si fueran intercambiables.

| Carga | Ejecución por host y cliente pertinente | Qué se verifica |
|---|---|---|
| Consumidor existente | Ejecutar sin editar las fuentes de los diez consumidores de 5.2 en su alcance funcional. Completar los 102 vectores de conformidad en A/D0/D1 sobre los dos intérpretes soportados, con entorno instalado aislado | Módulos y motor reales, entradas de dominio, resultados persistidos y errores. Registrar qué flujo concreto quedó sin ejecutar y mantenerlo abierto |
| Lote mixto | Diez lotes emparejados de 300 peticiones por suite y versión del cliente Python, orden prefijado. En cada lote 150 mensajes de 128 B, 90 de 8 KiB, 30 de 1 MiB, 15 verificaciones estructurales y 15 verificaciones completas de entradas de 1 MiB. Repetir con consumo completo de campos | Latencia total, CPU, RSS, temporales, importación aparte, trabajo diferido y paridad. Es una mezcla sintética de estrés. Sólo una traza real autorizada permite llamarla producción |
| Gran volumen y límites | 1 GiB de entrada por lector y archivo, por suite y ruta soportada, tres casos independientes en Linux con presupuesto explícito. Repetir límites de 1 MiB de memoria y del spool con −1, 0 y +1 byte respecto del límite. Fijar el límite de éxito antes de generar cada caso | Misma salida y estado de error. Una lectura exterior para lector, techo de memoria y spool según contrato, propiedad y eliminación al fallar. Los tres casos grandes sirven para resistencia, sin inferir colas |
| Incremental | Mensajes de 64 MiB, segmentos de 4 KiB, 1 MiB y secuencia irregular prefijada, checkpoints al alcanzar 1, 16 y 48 MiB. Dividir el segmento en las fronteras. Comparar cada prefijo y la finalización con una evaluación completa | Checkpoints provisionales, offsets, posibilidad de continuar, estado tras cancelación y liberación al cerrar. Separar el coste de cada checkpoint |
| Vida larga | Por host, una hora con un solo proceso por motor y la misma mezcla determinista cíclica, registrando ciclos completos, muestras cada minuto y cinco ventanas finales de cinco minutos. Repetir con cierre de sesión al terminar cada lote | Contadores de propietarios, descriptores y procesos vivos al volver al reposo. Cero temporales y recursos de sesión sin dueño tras el cierre. Investigar tendencia ascendente en las cinco ventanas, sin confundir reserva del asignador con fuga comprobada |
| Integridad y retorno | Vectores legales grandes, respuestas de error existentes, fuentes que cambian, cancelación, callbacks, backend externo, hilo y proceso. Cliente real C/C++/Go, carreras Go, sanitizadores de cliente y prueba de retorno de instalación | Salidas exactas o rechazo esperado. ABI y propiedad estables, operación siguiente válida, cero bloqueo. Declarar por separado coberturas Rust y de cliente |

Presupuesto propuesto de recursos para revisión manual. Medir RSS del proceso y árbol de procesos por separado, incluir pico temporal y bytes de entrada distintos de almacenamiento interno. Registrar pico de reposo y pico por sesión. Frente al mismo cliente nativo anterior, revisar y bloquear hasta resolver cualquier aumento de memoria superior al mayor de 8 MiB o 10 %, o de CPU por operación mayor del 10 % en serie, en las medianas de cada celda. Una violación de un máximo contractual, corrupción, aborto o recurso no liberado bloquea siempre. Cuando H1 o H2 no dispongan de espacio para una carga no reducirla a escondidas. Registrar la causa y reprogramarla completa.

## 4. Contrato del comprobador implementado

El planificador genera una línea JSON por bloque con `host, session, repeat, cell_id, case_id, domain, order, backend, operation, chunk_size, size, suite`. El exportador que se completa en RP4.1 debe conservar esos campos y añadir las tres huellas `input_sha256, context_sha256, reference_wire_sha256` y `results`. Esta última contiene siete objetos en el orden de ejecución con las tres huellas repetidas y los siguientes campos.

| Campo | Significado |
|---|---|
| `client, artifact_sha256` | Cliente e identidad SHA-256 del manifiesto canónico de todos sus artefactos, incluido el código instalado |
| `operation, backend_used` | Operación y backend efectivo corroborados por el ejecutor |
| `attempts, warmups, lot, elapsed_ns` | Un intento, dos calentamientos, lote fijo y nanosegundos enteros positivos |
| `status, exit_code, verdict` | PASS, 0 y verdadero después de comprobar el resultado, incluso en P7 |
| `wire_sha256` | Huella de salida cotejada con referencia. En los dos veredictos de P7 es null y la evidencia de entrada conserva su identidad |

El comprobador de tiempos rechaza expedientes incompletos, deriva interna de identidades o lotes, falta de emparejamiento, veredictos fallidos y resultados fuera del margen. El código de salida 2 expresa HOLD y el 0 indica que este control parcial pasó. Un formato inválido produce error. Deben revisarse externamente la autenticidad contra los manifiestos sellados, lotes contra piloto, bytes del consumidor, orden físico, causas de fallos, resultados intermedios, independencia de sesiones, recursos y recálculo independiente de intervalos y pérdidas puntuales. Ningún JSON autodeclarado basta para certificar. El control siempre devuelve `authorizes_default=false`.

## 5. Revisión final reproducible

Guardar fuera del árbol de producto una carpeta por ejecución con `environment.json`, `builds.json`, órdenes programadas, lotes, casos, salidas crudas, estado de servicio, artefactos por huella, acompañamiento de recursos, comparaciones de bytes, perfiles, tabla de cuartiles y razones, informe primario y acta de revisión. Un manifiesto enumera los ficheros, tamaño, SHA-256 y excepciones de custodia. El revisor recrea resultados desde los originales y registra toda discrepancia. Las operaciones de desarrollo o confirmación de ingeniería no autorizan la publicación de resultados del estudio científico.
