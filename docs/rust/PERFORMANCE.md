# Rendimiento de la migración

## Preguntas y comparación

Determinar cuánto cambia el tiempo extremo a extremo con la distribución nativa, cuánto cuesta cada frontera y qué parte depende de la entrada, los recursos, la suite y el backend. La cifra 3,57× del texto inicial correspondía a suposiciones ilustrativas. No se usa como referencia, pronóstico ni condición de cierre.

Usar los mismos bytes, contexto, flags, semántica y resultado. Distinguir cuatro clientes principales en el mismo host, perfil de compilación y topología.

| Cliente | Qué incluye | Comparación |
|---|---|---|
| A · Python congelado | Distribución original, proveedor real y API de usuario | Control |
| B · Rust directo | API segura del crate, construcción y serialización exigidas | A/B da el cambio de implementación completo |
| C · C directo | ABI, gestión del resultado, copia y liberación | C/B caracteriza el coste conjunto de frontera y cliente C |
| D · Python nativo | Binding instalado, tipos Python y conversión a bytes | A/D responde al usuario Python. D/C caracteriza el coste adicional del cliente |

Reportar además D/B. Estas razones no aíslan causalmente el intérprete si cambian proveedor, compilación, copias, validaciones o distribución. Realizar una segunda comparación de diagnóstico con proveedor y forma de salida igualados cuando sea posible. C++ y Go entran en la matriz funcional. Sus costes sólo se anuncian si se midieron. Medir aparte el arranque en frío de CLI y la importación del módulo.

## Matriz de ingeniería

Basada en [plan.json](../../experiments/plan.json), [contrato P](../paper-performance-adaptivity-protocol.md) y [performance.py](../../experiments/performance.py). La columna de cantidad cuenta bloques por cliente para las tres suites Sigma, sin los controles externos del artículo. Las celdas compartidas se computan una vez.

| Trabajo | Cobertura por cliente | Bloques |
|---|---|---:|
| P1 | 3 suites × 128 B, 8 KiB, 1 MiB y 64 MiB × 20 | 240 |
| P5 | 3 × 256 KiB, 16 MiB y 256 MiB × 5. Una lectura exterior con spool, RAM de 1 MiB. | 45 |
| P6 | 3 × 256 KiB y 16 MiB × trozos de 4 KiB y 1 MiB × 5. Hasher incremental. | 60 |
| P7 | 3 × 8 KiB y 1 MiB × estructura y verificación completa × 20 | 240 |
| P8 | Deep y DeepVector × 128 B y 1 MiB × serial, 2/4 hilos y 2/4 procesos × 20 | 400 |
| Archivo público | 3 × 256 KiB, 16 MiB y 256 MiB × 5. hash_file con snapshot y sin mmap. | 45 |
| Total | 1030 bloques por cliente. Cuatro clientes y los mismos identificadores de entrada. | 4120 |

Comprobar el resultado esperado fuera de la región cronometrada. P1 incluye producción de wire canónico para todos. P7 estructura recibe el wire y verifica sintaxis. P7 completa distingue el coste de preparar un Digest parseado del coste de verificar desde wire. Para una comparación común desde wire incluir la misma lectura y parseo en los cuatro clientes. Informar por separado la ruta Python histórica con objeto ya construido. P8 incluye creación diferida y cierre del pool en cada hash y usa su propio serial pareado. Conservar evidencia coincidente de P1 para P7 y P8. P5 y la ruta pública de archivo comparten entrada y estado de caché, con sus respectivas garantías y mediciones.

### Cobertura de casos reales y extremos

- Las cargas de confirmación de ingeniería usan los parámetros derivados, sin forzarlos. Registrar t, k, r, bytes de ventana, bytes de wire y suite para cada par. Las 279 formas legales del CSV son casos de corrección y diagnóstico, no una distribución natural de tiempos.
- Añadir como diagnóstico separado una ejecución completa del consumidor de conformidad sobre los 102 vectores y sus rutas, midiendo la parte consumida por la aplicación Python original y por el binding. Congelar el corpus antes de cronometrar para que generar la referencia no oculte el tiempo del motor. Añadir una sesión que genere checkpoints, continúe y finalice sobre 64 MiB. Conservar tamaños y número de checkpoints en el manifiesto.
- P2, P3 y P4 se conservan como obligaciones de compatibilidad de sus consumidores y controles del estudio. No entran en el cociente principal del port. Mantener el emparejamiento con P1, las reglas de instrumentación y la separación de resultados experimentales. El plan original no cambia.
- El cronómetro de coste ordinario no activa traza, perfilador ni captura. Separar las 240 pasadas de instrumentación P1 por cliente de la matriz de tiempos. Si una interfaz no dispone de un contador, registrarlo como ausente. No inferir cero.

## Diseño reproducible

1. Congelar commits, hash de binarios y librerías, flags de compilación, proveedor y versión de primitivas, sistema, CPU, cuotas, número de procesos, afinidad, almacenamiento, caché y temperatura disponible. Comparar binarios optimizados. Registrar aparte resultados en depuración. No mezclar arquitecturas en la misma estimación.
2. Prefijar antes del piloto las celdas, el plan de orden y la semilla. Generar entradas de ingeniería deterministas con un dominio propio. Compartir mensaje y contexto por identificador de bloque y tamaño, reutilizándolos en P7/P8. Separar entradas de piloto y confirmación. Las observaciones del estudio anterior no son controles de esta comparación.
3. Ejecutar un piloto independiente por celda y cliente. Dos calentamientos fuera del cronómetro. Congelar el número de iteraciones para aproximar 100 ms por lote, redondeo hacia arriba y límites 1…8192. P5, P6 y archivo público usan una operación por bloque. Registrar duración del piloto y coste previsto. Ante inviabilidad, documentar una revisión previa a la adquisición.
4. Cada bloque pareado se ejecuta en procesos limpios, secuencialmente y en orden aleatorio balanceado entre clientes. Mantener el host sin tareas competidoras. Excluir preparación de datos común pero incluir copias, liberación y creación de workers que exige la ruta. Verificar bytes exactos y código final. Ningún fallo o timeout se transforma en muestra rápida ni se repite de forma selectiva.
5. Conservar tiempo real, CPU propia e hijos, ns/op, MiB/s de entrada, memoria máxima declarando método y unidades, RSS agregada muestreada, número de asignaciones y copias si se pueden medir sin contaminar tiempos, bytes de fuente, bytes internos, número de replays, spool lógico y máximo agregado de temporales. Un directorio temporal en tmpfs no representa un disco persistente. No afirmar caché fría tras calentamientos.
6. Registrar datos crudos por `run_id, block_id, case_id, order, client, backend_requested, backend_used, suite, input_sha256, context_hex, t, k, size, operation, flags, lot, elapsed_ns, own_cpu_ns, child_cpu_ns, rss_bytes, spool_bytes, wire_sha256, verdict, status, reason, artifact_id`. Campos no aplicables a null. Conservar las recetas que permiten comparar los bytes completos.

## Incertidumbre y decisión

Unidad estadística independiente por bloque, con las mediciones de los cuatro clientes emparejadas. Las iteraciones internas sólo estabilizan el cronómetro. Para cada celda publicar n planificado, n válido, razones individuales, mediana, cuartiles, tiempos absolutos, costes y condiciones. La estimación primaria es la media geométrica de las razones A/D de ns/op por bloque. Publicar A/B, C/B y D/C como diagnósticos.

Propuesta inicial de decisión, revisable antes de congelar el piloto. Familia primaria de seis celdas P1 de 1 y 64 MiB en las tres suites. Remuestrear bloques emparejados dentro de cada celda, 50 000 réplicas con semilla fijada. Calcular intervalos percentiles bilaterales con corrección de Bonferroni de nivel familiar 95 %, documentando que son aproximados. Usar límites unilaterales sólo si se predeclaran. Un intervalo íntegro por encima de 1 respalda una mejora de esa celda. El calificativo de mejora sustancial se reserva, como propuesta de ingeniería, para un límite inferior superior a 1,25 en la celda. Un límite superior inferior a 0,95 señala regresión material. Otros resultados se informan con su incertidumbre. No declarar mejora general si sólo mejora una parte de la matriz. Con cinco repeticiones informar valores individuales y rangos descriptivos. No extraer conclusiones sobre colas extremas de muestras cortas.

La corrección y la entrega por defecto tienen decisiones independientes. Cualquier divergencia invalida la comparación. Una regresión material o una celda primaria incompleta requiere revisión antes de cambiar el motor predeterminado. No imponer una cifra de aceleración para declarar el port funcional. Un resultado sin ganancia es un resultado válido de la medición.

## Trabajo de optimización condicionado por evidencia

| Hipótesis derivada del código | Instrumento y cambio candidato | Condición de conservación |
|---|---|---|
| En `DeepBranchFrame.to_bytes` se vuelve a codificar un frame común para cada posición | Contar materializaciones y bytes. Probar una representación inmutable compartida por ronda. | Misma secuencia exacta de bytes por posición, vida acotada a la ronda. |
| Los constructores de frames vuelven a comprobar layout y firma | Separar coste de validación externa y objetos internos con procedencia comprobada. | Mantener todos los rechazos externos y la auditoría explícita. |
| La lectura SHAKE en Python vuelve a emitir prefijos | Contrastar consumo físico con cursor nativo y vista de compatibilidad. | Igual secuencia entregada, límites y métricas identificadas. |
| Las copias del snapshot, spool y mapa dominan ciertas entradas | Trazar bytes y tiempos por pasada, medir modos por separado. | Conservar garantías de coherencia, limpieza y cancelación. |
| Los cruces Python y el pool dominan tareas pequeñas | Medir llamadas, tamaño por llamada, inicio y cierre de pool. | Una operación completa por llamada normal. Cualquier política diferente se identifica por separado. |

No optimizar eliminando validaciones, cambiando parámetros, reduciendo muestras, omitiendo componentes de salida o cambiando silenciosamente la fuente o el backend.
