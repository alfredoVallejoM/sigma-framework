# F3: método prospectivo y reproducibilidad

Este documento describe los adaptadores de `experiments/final_suite.py` y el
diseño efectivo de [final-suite-config.json](final-suite-config.json), bajo la
autoridad de [FINAL-EXPERIMENT-CAMPAIGN.md](FINAL-EXPERIMENT-CAMPAIGN.md) y
[final-campaign.json](final-campaign.json). El diseño, los límites y la
calibración wall-budget quedan fijados en esta versión antes de consumir datos
finales. La evidencia medida de este documento pertenece exclusivamente a dos
pilotos independientes; no autoriza la adquisición final, que sigue pendiente
de fuente final, wheel, tag, copias verificadas y preflight.

## Alcance e identidades

Se utilizan los seis presets v2.2, las tres suites R12, las tres R12.5 y cinco
estándares. `EXPLICIT_AUDIT_V3` es evidencia de verificación; no añade una suite
hash. Se reutilizan las APIs publicadas, el consumidor independiente de v3,
`exp01_canonicality._independent_result`, los helpers de memoria de EXP10 y los
recibos/RunKeys/ledgers de `r15_data`. No se cambian las semánticas ni los datos
R15 originales.

| Fase | Unidad nominal | Registros previstos |
| --- | --- | ---: |
| C1 | Una entrada suite/tamaño/semilla, con variantes de ejecución internas | 1.056 |
| C2 | Una corrupción dirigida por suite/clase/semilla | 384 |
| D1 | Un par mensaje/mensaje con un bit invertido por construcción | 78.336 |
| B1 | Hash de bytes ya preparados | 1.700 |
| B2 | Hash completo desde archivo caliente | 340 |
| B3 | Stream y finalización | 360 |
| B4 | Verificación total | 240 |
| B5 | Verificación de estructura v3 | 120 |
| B6 | Backend serial, threads o procesos aplicable | 460 |
| B7 | Memoria/spool en proceso nuevo | 108 |
| B8 | Coste condicionado por profundidad/ventana | 5.184 |
| CONTROL | Comparación de coste adicional, fuera de B1–B8 | 576 |
| Total | Registros terminales previstos | 88.864 |

B1–B8 suman 8.512 observaciones nominales. Warmups, variantes de C1, pasadas
instrumentadas y calibraciones no aumentan el tamaño muestral. Un `not-applicable`
es un resultado terminal con razón explícita; no se sustituye por cero ni por una
medición de otro API.

El namespace final es `sigma-final-20261212-v1`. Pruebas y piloto emplean un
namespace separado terminado en `-pilot-v1`. `message_id` depende de namespace,
corpus, tamaño y réplica, y excluye la suite. El child seed procede de
`common.derived_random`; el JSON fija su fórmula, el corpus y el bit MSB-first
invertido. Los contextos se derivan de namespace/corpus y conservan la identidad
de la suite. D1 comparte exactamente mensaje y bit invertido entre las 17
construcciones. Sus datos no reutilizan seeds de R15.

El orden conserva fases y agrupa bloques por fase, tamaño, corpus, réplica y
factores comparables. Los bloques y los miembros de cada bloque se aleatorizan
con etiquetas de seed distintas y fijas. Los backends/chunks comparables se
intercalan dentro del bloque. En B8 se separan parámetros v2 forzados y estratos
v3 derivados: se conserva `planned_message_id` y el `message_id` realmente
seleccionado; no se presupone emparejamiento entre suites v3 seleccionadas.

## Contrato de ejecución e integridad

La interfaz Python del runner es:

| Función | Resultado/uso |
| --- | --- |
| `load_config(path)` / `validate_config(config)` | Validación de tipos, límites, namespace, alcance y coherencia de counts/planned |
| `config_digest(config)` | SHA-256 del JSON canónico, independiente del espaciado del fichero |
| `iter_cases(config, phases=None)` | Casos con `run_key`, `phase`, `case_id`, `replicate_id`, `factors`, `message_id` |
| `ordered_cases(config, cases)` | Orden determinista por bloques emparejados |
| `execute_case(case, config, workspace, scratch)` | Adaptador de un caso; no crea por sí mismo el aislamiento de proceso |
| `prepare_manifest(config, artifact, lock)` | Manifiesto para revisión; siempre crea `acquisition_approved=false` |
| `validate_manifest(config, manifest, pilot=False)` | Comprueba config, runner, lock, entorno y autorización; final exige wheel instalada exacta |
| `run_suite(workspace, config, manifest, phases=None, pilot_cases=None)` | Aísla casos, conserva estados terminales, escribe recibos y audita |
| `verify_case_record(...)` / `audit_suite(...)` | Identidad, bindings, hashes, recibos, logs, RunKeys, cobertura y ledger |

El registro `sigma-final-record-v1` contiene `namespace`, `run_key`, `phase`,
`attack_id`, `cell_id`, `replicate_id`, `case_factors`, `planned_message_id`,
`message_id`, `status`, `raw_metrics` y bindings SHA-256 de config, entorno,
manifiesto, wheel y lock, más `source_commit`. Se utilizan escrituras atómicas y
recibos de `r15_data`; el ledger liga exactamente los registros observados. Los
logs de cada worker se enlazan mediante ruta y hash. Los terminales son
`success`, `not-applicable`, `timeout`, `error` y `cancelled`; todo terminal
distinto de éxito lleva una razón. Error/cancelación detienen la ruta y requieren
revisión antes de reanudar; no se borran ni se saltan como éxito.

Antes de reanudar o aceptar un registro, se valida la cabecera completa,
incluyendo `attack_id`, `cell_id` y `replicate_id` con tipos exactos; un booleano
no sustituye a un entero. El recibo debe tener schema, RunKey y ruta esperados y
el SHA de los mismos bytes que se parsean. Un registro de éxito requiere también
las métricas mínimas de su fase: proyección D1 de 32 bytes con conteo/ratio
consistentes, comprobaciones de conformidad/rechazo C1/C2 y tiempos/tamaños
necesarios del benchmark. Reescribir un recibo no convierte un payload
incompleto en evidencia válida.

`integrity_passed` expresa cobertura e integridad de la adquisición, no una
hipótesis científica favorable. `all_applicable_cases_successful` también exige
ausencia de error, timeout y cancelación. Las N/A y la cobertura deben acompañar
las inferencias. El auditor rechaza registros inesperados, recibos huérfanos,
identidades distintas, symlinks científicos y bytes alterados.

El preflight exige Python 3.13 y las versiones instaladas del lock, además del
hash del lock. Para adquisición final comprueba los bytes instalados de
`sigma`, `experiments` y `reference` contra la wheel declarada y que el runner se
importe de esa instalación. Requiere manifiesto revisado y las 36 calibraciones
wall-budget positivas congeladas. `environment.json` liga config y manifiesto;
no se reanuda sobre el entorno documental de otra ejecución. El JSON rechaza
booleanos en campos numéricos, números no finitos, límites fuera de capacidad y
matrices/totales incoherentes. Los valores calibrables pueden cambiarse de forma
prospectiva antes del freeze; no se autoriza una reducción por esta validación.

Para adquirir o reanudar, `resume_invariants` debe coincidir con una captura
actual de host (identificador de máquina hasheado), CPU/ISA/microcode, OS,
Python/OpenSSL, afinidad, storage, código y lock. No compara frecuencia,
temperatura ni carga, que son estados dinámicos. Una copia a otra ruta/disco o
máquina puede auditarse conservando la procedencia original; no puede añadir
mediciones utilizando el entorno antiguo. No se crean segmentos de adquisición
para ocultar ese cambio.

## C1, C2 y D1

C1 compara bytes de memoria, archivo, fragmentaciones, lector irregular,
parseo canónico y consumidor independiente. Los checkpoints existentes se
comprueban contra el digest de su prefijo exacto y no se equiparan al digest del
mensaje final. TreeWide v2 sólo expone el total de `hash_chunks`, con checkpoint
N/A. Las sondas de recursos prueban propagación de error de I/O y, donde existe,
cancelación y límite de spool. Las comparaciones de backend respetan afinidad y
el techo de workers. Una divergencia produce error conservado. En C2 un dominio
v3 alterado puede rechazarse ya al construir el envelope; se registra esa etapa,
sin inventar una llamada posterior de verificación. Structure-only comprueba
sintaxis, no autenticidad.

El endpoint primario D1 es `normalized_hamming`, derivado de
`projection_changed_bits / 256` sobre los primeros 32 bytes del primer estado
publicado; los estándares usan sus primeros 32 bytes. Se conserva
`projection_difference_hex` (32 bytes), no el envelope. Todos los pares válidos
contribuyen aunque difieran t/k. Los secundarios conservan:

- `target_round_left/right`, `state_count_left/right` y `output_bytes_left/right`;
- `native_by_position` con bits, número cambiado y fracción por posición común;
- `native_position_same_index`, verdadero sólo si t **y** k coinciden;
- trazas reales comunes en `matched_trace`, cobertura explícita en
  `matched_trace_coverage` y `first_trace_divergence` cuando observable;
- `anchor_changed` y `branch_distances` cuando el API expone la información.

No se rellenan estados ausentes, se trata cada bit como réplica independiente ni
se interpreta D1 como SAC exhaustivo o como número de bits de seguridad.

## Tiempos, CPU, I/O y recursos

Todos los tiempos brutos están en nanosegundos y los tamaños en bytes.
`wall_time_ns` usa `perf_counter_ns`. B1/B8 preparan contexto y bytes antes del
timer y serializan/comprueban el resultado después. B2 incluye lectura y, en
v3, el snapshot de archivo del API; los estándares leen por chunks, sin cargar
todo el archivo. Su warmup da una caracterización de archivo caliente; no se
afirma cold-cache. B3 conserva `update_time_ns`, `finalize_time_ns` y
`eof_time_ns=null` con razón, porque no hay EOF separado en el API. TreeWide
conserva total y razones para fases no observables. `checkpoint_time_ns` procede
de otra pasada y se identifica como digest provisional de prefijo.

Para B1–B8, `worker_cpu_time_ns` usa `process_time_ns`, incluyendo threads del
worker. `child_cpu_time_ns` es el delta de `getrusage(RUSAGE_CHILDREN)` de hijos
terminados/recolectados; los backends cierran sus pools antes de retornar.
`cpu_time_ns` suma ambos y `cpu_time_scope` declara ese alcance. No es tiempo
wall, ni una base para inferir speedup de un contador parcial. Se conservan
`input_bytes`, `output_bytes` nativos, `envelope_bytes`, `target_round`,
`state_count`, warmups y checksum de salida. Para entrada vacía, throughput es
`null`; representa latencia.

`input_memory_preparation_time_ns` e `input_file_preparation_time_ns` están fuera
del timer de hash. La persistencia del registro, el recibo y el ledger también
está fuera. `case_wall_time_ns` es el coste completo observado por el controlador
desde el lanzamiento/comunicación del proceso, e incluye preparación y otras
pasadas. No se usa como latencia de hash.

El directorio de datos queda fuera de Git. Se registra su ruta, `st_dev`,
major:minor, dispositivo sysfs, flag `rotational` si está disponible y tamaño de
bloque del filesystem. El manifiesto de entorno conserva máquina, OS, Python,
dependencias, afinidad, RAM y control térmico/frecuencia. `openssl.version` registra
`ssl.OPENSSL_VERSION`; `cpu_isa.architecture` usa `platform.machine()` y
`cpu_isa.flags` la primera línea flags/features de `/proc/cpuinfo`, o `null`
cuando no se obtiene. Sus campos `method` explicitan esos mecanismos. Son ISA
anunciadas y versión del módulo SSL, no prueba de las instrucciones o del backend
que usa cada llamada particular de hashlib.
Los snapshots `host_before/after` pertenecen al caso completo y se capturan fuera
de los timers. Debe preservarse la identidad del host/storage al comparar;
copiar después los datos no convierte la medición en una medición del disco de
destino.

### B7: memoria y spool

B7 ejecuta cada caso en un proceso nuevo. La preparación del archivo ocurre
antes del timer y antes de iniciar `tracemalloc`. Las métricas son:

| Campo | Unidad, instrumento y alcance |
| --- | --- |
| `rss_peak_bytes` | Bytes, `resource.ru_maxrss` del worker; incluye preparación e imports, no suma picos de hijos |
| `rss_method` | Declara el método y alcance anterior |
| `rss_aggregate_peak_bytes` | Máximo de muestras de RSS del worker y descendientes vivos recursivos mediante `/proc`; puede ser `null` |
| `rss_aggregate_samples` | Número de muestras de la observación completa |
| `rss_aggregate_method` | Indica máximo muestreado, no pico exacto; intervalo declarado en config |
| `python_peak_bytes` | Pico de asignaciones Python observadas por `tracemalloc` durante la operación B7, no RSS ni memoria nativa total |
| `python_memory_method` | Identifica instrumentación y proceso aislado |
| `spool_peak_bytes` | Longitud lógica monótona del spool de IncrementalSigmaV3 si pasó a disco; cero si quedó en memoria o no utiliza spool |
| `spool_method` | Identifica longitud lógica y excluye el archivo de entrada; no representa bloques asignados ni un pico global de todo el filesystem |

`tracemalloc` añade coste a B7; `timing_interpretation` lo marca como tiempo
descriptivo instrumentado, sin compararlo con B1 no instrumentado. Un cero de
spool no demuestra ausencia de otros buffers. No se suman máximos de momentos
distintos para simular un pico conjunto.

El límite de input/spool es como máximo 1 GiB y el techo de workers cuatro. El
worker usa `RLIMIT_AS` como límite de espacio de direcciones; adicionalmente el
controlador observa RSS agregado y termina el grupo de procesos si supera el
techo configurado. Son controles distintos y de resolución distinta. Timeout,
salida anómala y cancelación conservan log, estado y coste consumido disponible.
Los temporales se limpian después de guardar el log; no son un dataset paralelo.
Tras los pilotos independientes se conservan los límites de 1.800 s por caso,
4 GiB de espacio de direcciones/RSS agregado y cuatro workers como máximo. La
decisión y su evidencia se fijan en el JSON antes de la adquisición final.

### Contadores de primitivas

La pasada instrumentada es separada de los tiempos y acotada a inputs en memoria
de hasta 1 MiB. Se conservan mapas `primitive_calls`, `primitive_bytes` y
`primitive_output_bytes`, más `primitive_count_method`,
`primitive_count_operation` cuando procede e `instrumentation_outside_timing`.
Los bytes incluyen los framing/domains reales observados.

- v2 utiliza el hook existente `capture_oracle_inputs`; puede retener los bytes
  de entradas y está sometido a los límites del caso.
- v3 envuelve localmente el registry de `sigma.crypto.primitives` en la pasada
  separada. Cuenta cada `digest()` realmente ejecutado, incluidas expansiones
  de caché SHAKE, sus bytes de entrada y salida. No modifica core ni el timer.
- Un estándar registra una invocación con su entrada y salida reales.
- v3 con backend `process-*` no expone hook entre procesos. Se omiten los mapas
  parciales del padre y se conserva `primitive_count_reason` explícito.
- Inputs mayores o casos exclusivamente de archivo no adquieren estos
  contadores bajo la regla declarada y conservan razón. Ausencia no significa
  cero ni se reemplaza por presupuestos prorrateados de otro experimento.

## CONTROL: comparaciones de coste adicionales

Se comparan seis suites v3, tres tamaños y 16 réplicas por condición: 288 pares
por condición y 576 como máximo. La regla prospectiva alterna control concatenado
en réplicas pares y SHA-512 iterado en impares: ocho de cada tipo por celda y
condición. La concatenación aplica SHA-512, SHA3-512, BLAKE2b-512 y SHAKE256-512
sobre el mismo mensaje; la iteración usa el framing explícito del JSON,
incluyendo contador, longitud, mensaje y estado previo. No se declara Sigma a
ninguno de esos controles.

`primitive-calls` aproxima el número de invocaciones mediante
`ceil(calls_sigma / calls_por_iteración)` y registra `call_difference`.
`wall-budget` utiliza un número de iteraciones fijo calibrado previamente con
medianas independientes de tres repeticiones por suite/tamaño/control. El
presupuesto wall es una aproximación de esa calibración, no una igualdad exacta
en cada observación. Los bytes se registran; no se afirman iguales al igualar
invocaciones o presupuesto wall.

En CONTROL, `wall_time_ns` y `cpu_time_ns` corresponden al hash Sigma serial;
`control_wall_time_ns` y `control_cpu_time_ns` al control serial. CPU tiene
alcance de proceso y no intervienen pools hijos. Se conservan `input_bytes`,
`output_bytes`, `control_output_bytes`, `control_iterations`,
`control_primitive_calls`, `control_primitive_bytes`, `call_difference` y los
contadores reales de Sigma de la pasada separada. Los contextos y bytes se
preparan fuera del timer y la serialización ocurre después. Igualar trabajo
aproximado no iguala garantías de seguridad.

## Estimadores declarados antes de adquisición

El JSON fija nivel 95 %, 10.000 réplicas bootstrap, etiquetas de seeds,
familias de contrastes y seis pares de posiciones de bits. La unidad de
remuestreo es `message_id`: pareada para diferencias/ratios entre construcciones,
sin aumentar N por bits, estados, warmups ni variantes internas.

Las medias y sus intervalos son resultados principales. Para D1 se conserva
como referencia explícita el modelo ideal binomial de 256 ensayos equiprobables,
sin asumir que describe la dependencia real. La prueba secundaria de diferencia
de medias usa sign-flip Monte Carlo pareado de 10.000 con
`p=(extremos+1)/10001`; supone intercambiabilidad de las etiquetas de construcción
dentro de cada par bajo la hipótesis nula. No prueba causalidad ni igualdad de
seguridad. Se ajusta Holm por familia declarada: tres contrastes de feedback
histórico y 60 Sigma/estándar por corpus/tamaño.

La dependencia de cada uno de los seis pares de bits utiliza Fisher exact
bilateral sobre la tabla 2×2 formada a nivel mensaje, con Holm por
suite/corpus/tamaño. Las tasas de eventos usan Clopper–Pearson 95 % a nivel
mensaje. El bootstrap de medias, diferencias y ratios conserva el emparejamiento
y las etiquetas predeclaradas. Para celdas de cinco repeticiones, p95 es sólo
descriptivo. B8 permanece condicionado al estrato seleccionado, con coste de
selección aparte y sin estimación poblacional derivada de esas selecciones.

La caché de selección B8 tiene schema propio, namespace, suite, tamaño, SHA de
config y SHA exacto del runner. Se validan todos los estratos, límite y punto de
parada, índices enteros no negativos, rango y unicidad global. El
`selection_sha256` liga su contenido lógico, excluyendo `selection_time_ns`;
también queda en cada registro y en `selection_bindings` del resumen auditado.
El auditor carga esa caché sin ejecutar una selección nueva y exige el candidato
exacto de la combinación estrato/réplica. La identidad del mensaje no puede
autocertificarse cambiando sólo `selection_candidate` en el registro. Si el
estrato no contiene el índice requerido, la N/A debe corresponder a esa falta
de cobertura real. El commit/wheel de fuente se conservan en el binding del
registro y el SHA del runner liga la lógica del selector.

Errores, N/A, timeout y cancelación se presentan con cobertura; no se transforman
automáticamente en censura válida o evidencia de seguridad. Las conclusiones
requieren primero cobertura e integridad, y preservan resultados nulos/adversos.

## Pilotos independientes y decisión de límites

Ambos pilotos se ejecutaron con fuente
`36e4dafbadf93e8b0197cff35c4321e83a501841` y SHA-256 del runner
`3d9aecccff5a1d3b733c30c47b129c84a32ac52b693a77a7295c8b765960e904`.
Usaron namespaces/master seeds independientes del namespace final, Python 3.13,
el lock declarado, `OPENBLAS_NUM_THREADS=1` y `OMP_NUM_THREADS=1`. La ventana se
reservó después de STAT, sin una ejecución STAT simultánea; no se presupone que
el sistema operativo careciera de otra actividad. Se conservan snapshots de
host, logs, recibos y ledgers fuera de Git.

El smoke `sigma-final-20261212-pilot-v1`, en
`/tmp/sigma-framework-final-pilot-v1`, terminó con 121/121 registros de éxito e
integridad verificada. Incluye las 36 calibraciones suite/tamaño/control. El
fichero `control-calibration.json`, SHA-256
`7ae75d7128d048559ff5ed802504455fdcf589aebd1ce0e847119692a4778360`,
se incorporó íntegramente a `cost_controls.wall_iterations`; el estado es
`FROZEN_AFTER_NONCONFIRMATORY_PILOT`. Su ledger es
`8e8be018a83b92e7bd1036646f573dd76d74c50c6503724ea622965163f5450a`.
La calibración usa las medianas de tres repeticiones por combinación para fijar
iteraciones aproximadas, sin garantizar igualdad de wall-time posterior.

El estrés `sigma-final-20261212-stress-pilot-v1`, en
`/tmp/sigma-framework-final-stress-pilot-v1`, terminó con 7/7 registros de éxito
e integridad verificada, entre 13:59:27 y 14:03:16 UTC del 12 de diciembre de
2026. Estos son tiempos de la operación medida, excluyendo preparación y
warmups; cada fila contiene **una sola observación**:

| Caso | Entrada | Wall s | CPU total s | RSS agregado muestreado MiB |
| --- | ---: | ---: | ---: | ---: |
| B2 SHA512 | 64 MiB | 0,104 | 0,104 | 30,1 |
| B2 REFERENCE_IAP_HISTORY_V3, t=5/k=4 | 64 MiB | 2,778 | 2,770 | 33,2 |
| B2 DEEP_HISTORY_V3, t=31/k=4 | 1 GiB | 51,694 | 45,984 | 33,2 |
| B7 DEEP_VECTOR_HISTORY_V3, t=5/k=4, instrumentado | 1 GiB | 50,497 | 43,675 | 33,1 |
| B6 DEEP_VECTOR_HISTORY_V3, process-4, t=31/k=2 | 64 MiB | 3,228 | 3,574 | 443,3 |
| B8 REFERENCE_IAP_HISTORY_V3, t=30/k=4 | 1 MiB | 0,067 | 0,067 | 30,8 |
| B2 simultaneous-v2-2, t=17/k=3 | 1 GiB | 14,966 | 14,899 | 28,5 |

El caso completo más largo consumió 110,905 s, incluyendo preparación y warmup.
El máximo RSS agregado observado fue 464.822.272 bytes. B7 registró
4.124.607 bytes de pico Python y 1 GiB de spool lógico. El observador operacional
de disco, separado del worker y muestreado cada 0,5 s, inspeccionó archivos de
scratch y descriptores de descendientes, incluidos temporales borrados,
deduplicados por dispositivo/inode: observó 2 GiB lógicos como máximo por
input+snapshot/spool, con 2.147.491.840 bytes asignados muestreados. Ningún input
individual excedió 1 GiB. La observación de disco añade una pequeña actividad
externa declarada y no convierte el máximo muestreado en pico exacto.

La selección B8 real inspeccionó 170 candidatos en 5,153 s y cubrió los nueve
estratos con 16 entradas distintas por estrato; ese coste se conserva aparte de
los 0,067 s del hash elegido. El digest lógico de esa selección es
`80a0ef1c22325f83033ce4a2527444d91e837fa4acfb668880a284b4435e18ea`.

El informe `stress-assessment.json` tiene SHA-256
`c7f36fe26726a4ebcbc3322b8f6565b033938586b0509de4d923f9631837aefa`;
el inventario `stress-artifact-hashes.json`,
`1dede2e6276e26e9591fbf47c8e0915fc2cf2c0cfbb297da64bb1e5f4123333e`;
y el ledger de estrés,
`7981ad7c818b3ee0ad7cfe85626e0430498273c52eca805cb3cc82c27bfe82d4`.
Los hashes y bindings adicionales se conservan en `pilot_evidence` del diseño.

Se mantienen 1.800 s, 4 GiB y cuatro workers con la matriz íntegra de 88.864
registros. No se observó un coste impracticable que justifique recortarla. Una
observación por caso no establece un peor caso, intervalo de confianza ni p95;
el tiempo B7 instrumentado conserva su alcance específico. Los registros de
piloto no se incorporan a estimadores confirmatorios ni se utilizan para escoger
endpoints por el signo de sus resultados.

## Freeze y ejecución reproducible

Antes de adquisición final deben revisarse y fijarse fuente/commit, adaptadores,
config canónico, corpus, seeds, análisis, wheel y lock, y verificarse las copias
de evidencia y el preflight. Los límites y las calibraciones indicados arriba
quedan fijados prospectivamente; la fuente final y su wheel/tag siguen a cargo
del coordinador. Las pruebas unitarias utilizan datos sintéticos. `smoke` utiliza
el namespace de piloto y produce config, manifiesto, registros y calibraciones
separados; su diseño actual contiene 121 casos, 36 de calibración. Ninguno es
una observación confirmatoria.

Comandos de preparación desde el checkout revisado, con datos fuera de Git:

```bash
python -m experiments.final_suite plan --config docs/final-experiments/final-suite-config.json
python -m experiments.final_suite smoke --config docs/final-experiments/final-suite-config.json --workspace /ruta/fuera-de-git/piloto --lock constraints/r14-v3-py313.txt
```

Después de commit/build/instalación y revisión del manifiesto, la adquisición se
ejecuta con el Python del entorno congelado, aislamiento de importación y rutas
absolutas para config/manifiesto/datos:

```bash
python -I -m experiments.final_suite run --config /ruta/config-congelada.json --manifest /ruta/manifiesto-revisado.json --workspace /ruta/datos-finales
python -I -m experiments.final_suite audit --config /ruta/config-congelada.json --manifest /ruta/manifiesto-revisado.json --workspace /ruta/datos-finales
```

El análisis posterior consume registros y bindings verificados. Los comandos no
constituyen autorización de ejecución. Si el piloto demuestra coste
impracticable, cualquier reducción requiere razón y diseño prospectivo explícito
antes de consumir seeds finales; no se recortan celdas por conveniencia o por el
signo de resultados.
