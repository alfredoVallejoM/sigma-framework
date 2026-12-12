# Acta F5 de revisión interna — en curso

**Estado: `IN_PROGRESS`. Corte inicial: 2026-12-12 19:33:43 UTC. Adenda D1: 2026-12-12 20:09:25 UTC.**

**Ampliación de reproducción determinista de 12 muestras Sigma: 2026-12-12 20:42:53 UTC. Última ampliación editorial F5-02: 2026-12-12 21:34:20 UTC.**

Los apartados anteriores a la adenda conservan el alcance y los pendientes del corte inicial. La versión previa custodiada tiene SHA256 `6962ea197ea1420dc438f17f6ae1fbe7e54bc66d155c0fdefac77ff1475a0e26`; se preserva además una copia exacta en `/tmp/sigma-f5-independent-d1-review-v1/final-internal-review-before-D1.md`. La adenda amplía las muestras a un snapshot D1 cerrado, sin cambiar las conclusiones ni presentar el estado inicial como una observación actual de las campañas.

Esta acta inicia la revisión exigida por [SIGMA-FINAL §8](FINAL-EXPERIMENT-CAMPAIGN.md). La realiza el agente interno `revision_cierre`, separado de los autores del runner y del análisis revisados. Es una revisión interna automatizada sobre el mismo host y fuentes disponibles, no revisión criptográfica externa ni certificación humana independiente. La base documental inicial fue `db4bd15c699e31ad6979edae048883c1acfab2d4`, rama `r15-local-closure`.

Se han comprobado muestras reales de las 17 familias históricas internas, ocho registros parciales STAT y las 11 fases cerradas del complemento. Se han contrastado tres estimadores descriptivos con cálculos independientes y regenerado la presentación preliminar. **No se emite veredicto de cierre interno ni PASS global de R15.** La revisión de la inferencia combinada final sigue pendiente. R16 queda abierto como revisión externa y no se convierte en dependencia interna.

## Alcance e identidades comprobadas

La revisión usa los originales recuperados, no los datasets de intentos anteriores bajo `/tmp/sigma-framework-r15-local-data/datasets/{wave1,wave2,wave3a,amendment}`. No cambia fuentes, configuración, seeds, entornos, tags, raws, receipts ni resultados. No ejecuta adquisición, bootstrap completo, workflows o auditorías completas ya cerradas; no lee raws/receipts D1 ni interviene en campañas activas.

| Objeto | Identidad y alcance |
|---|---|
| F1 histórico | Cuatro datasets `/var/tmp/sigma-framework-final-recovery/audited/{wave1,wave2,wave3a,amendment}`; 143.552 registros auditados según el informe F1. La presente revisión muestrea registros y enlaces de ledger; no repite los 143.552 checks de raw. |
| Configuración R15 | Bundle original `/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/runs/35558201523/10620158696-r15-internal-unlock-bundle/configs`; 22 archivos listados verificados contra `config-manifest.json`, SHA256 `a8b1b4c9d3a2218e284605a2be02165a2ae36d2a0a8f0aed3223a3b41d6d59e3`. El desarrollo independiente de las cantidades de las 18 familias obligatorias suma 145.088; se excluyen PARAM-04/05/06. |
| F3 adquisición | Tag pelado `sigma-final-experiment-freeze-20261212-v1` → `52c3a745184c00affccc24243ef740c261eb7d09`; wheel SHA256 `25a2a472e073290097e22ca7126292daa6bafa75a96b212eda9689b4f74037d4`. |
| F3 muestra estable | `/tmp/f3-pre-differential-data-20261212T185314Z`, snapshot anterior a D1. Su summary conserva 10.528 observados, 78.336 faltantes y `integrity_passed=false`; ledger `d1ebea8034bdbda68d1011877954074094ce91ef4b72028d962311a1514940d9`. El faltante describe ese snapshot, no el avance posterior del proceso vivo. |
| F4 análisis | Tag pelado `sigma-final-analysis-amendment-20261212-v1` → `c5434ae0a4c61d5597ed8f8ffce69d0e856a3872`; archivo congelado `/tmp/sigma-framework-final-data/analysis-freeze-v1/source/experiments/final_analysis.py`, SHA256 `98373a7c9892630b23a4726ee26ca5384d374adffb6d4d405b0be2c13afe7e39`. |
| STAT | Tag pelado `sigma-final-stat-tooling-20261212-v2` → `41e7585cab2b1a9a96052f21985ab2ed16ba004c`; wheel SHA256 `0a4be02d805b8b9ee9c99b5f23590c86230f450e03bdc8368d12df4f15b68138`. La identidad histórica inaccesible `16f363…` no se atribuye a estos datos. |

Se comprobó además igualdad de bytes entre cuatro helpers de la fuente de análisis congelada y el entorno de adquisición instalado: `r15_estimators.py`, `r15_final_closure.py`, `common.py` y `final_suite.py`. No se reinstaló el wheel. La fuente del runner instalado tiene SHA256 `3d9aecccff5a1d3b733c30c47b129c84a32ac52b693a77a7295c8b765960e904`.

## Muestras históricas: identidad, seeds y manifests

Para cada fila se leyó el raw y su receipt correspondiente. Se reconstruyeron el RunKey canónico y la seed R14.1 con framing de cuatro bytes por campo; se verificaron hash interno del registro, SHA256 de sus bytes, path/RunKey del receipt, pertenencia a celda/replicación, claims y presupuesto congelado. Se contrastaron manifest y wheel del bundle original de **cada** ola, además del enlace concreto de ledger con su predecesor y su raíz declarada. Hash interno y hash de bytes se trataron como identificadores distintos.

Los paths de las muestras siguen `AUDITED/<ola>/raw/<familia>/<celda>/<replicación de ocho dígitos>.json`, con receipts bajo el mismo path relativo en `receipts/`; `AUDITED=/var/tmp/sigma-framework-final-recovery/audited`. El [reporte de muestras](/tmp/sigma-f5-independent-review/sample-check-report.json) conserva cada path, seed, SHA256 completo, manifest, wheel y posición de ledger.

| Ola | Familia / celda | Réplica | Observación de cobertura |
|---|---|---:|---|
| wave1 | HIST-01 / hist-01-018 | 0 | Cruce condicionado, separado del natural |
| wave1 | PARAM-01 / param-01-000 | 0 | Configuración original |
| wave1 | PARAM-03 / param-03-000 | 0 | Configuración original |
| wave2 | BRANCH-05 / branch-05-000 | 0 | Incluye la familia del antiguo fallo de comparación de RunKey |
| wave2 | BRANCH-06 / branch-06-000 | 0 | Configuración original |
| wave2 | HIST-01 / hist-01-000 | 0 | Cruce natural |
| wave2 | HIST-02 / hist-02-000 | 0 | Configuración original |
| wave2 | HIST-03 / hist-03-000 | 0 | Configuración original |
| wave2 | HIST-05 / hist-05-000 | 0 | Configuración original |
| wave2 | HIST-06 / hist-06-000 | 0 | Configuración original |
| wave2 | LAYOUT-04 / layout-04-000 | 0 | Configuración original |
| wave3a | RED-02 / red-02-000 | 0 | Incluye la familia del antiguo fallo de comparación de RunKey |
| wave3a | RED-03 / red-03-000 | 0 | Configuración original |
| wave3a | RED-05 / red-05-000 | 0 | Configuración original |
| wave3a | TMTO-01 / tmto-01-000 | 0 | Configuración original |
| wave3a | TMTO-02 / tmto-02-000 | 0 | Configuración original |
| amendment | PARAM-02 / param-02-000 | 0 | Fuente/wheel propios de Amendment |
| amendment | RED-04 / red-04-000 | 0 | Fuente/wheel propios de Amendment |

Las 18 muestras pasaron estos checks. Esto no sustituye el gate F1 ni certifica una nueva auditoría global. El informe F1 consultado tiene SHA256 `98d13ddcb88e61424faf0689fe5f76a59e5231217ea18d52aefb5b5e25aac914`; el informe F0 tiene SHA256 `1b93f4663a1ec5b6df48d5800a348db5e0bc15099ffefa37b76ba586e3ac4981`.

## Muestras F3 cerradas y evidencia STAT parcial

En el snapshot F3 se seleccionó una celda por fase cerrada y el primer raw disponible de esa celda. Se verificaron los 11 registros con `verify_case_record` del wheel de adquisición original, bajo Python `-I`, contra configuración, manifest y entorno del snapshot. La selección se cotejó con `iter_cases`; se recalculó independientemente el ID de celda desde los factores. Para B1 se reconstruyó además el pequeño input determinista y su SHA256; no se repitió el benchmark. B8 pasó el verificador de selección efectiva y sus caches. No se usó `audit_suite`, que escribiría una auditoría nueva.

| Fase | Celda | Réplica |
|---|---|---:|
| B1 | 01b0d3a7e9fe8f2eaadb6d6a | 0 |
| B2 | 0c57540fb68761f0d28f662a | 0 |
| B3 | 006f71d77b0c8cefd0353560 | 0 |
| B4 | 09fca812553a283c78fa3a6a | 0 |
| B5 | 0470c72f0e9e607958408527 | 0 |
| B6 | 0007be1b49f7a2bcde2773c1 | 0 |
| B7 | 04498cc859493962fc6b72cb | 0 |
| B8 | 004c09d0d7ca0bc513f26bf3 | 0 |
| C1 | 014a52d07428b3bf06f20aa7 | 0 |
| C2 | 07714cf6fcc897333e9ea344 | 0 |
| CONTROL | 02f17e31d8593768d34f4915 | 1 |

El manifest F3 del snapshot tiene SHA256 de archivo `3eb1c3622bca5969bbbbd660410c0c0861e9a64c722dbc4b63180d7d435a8461`; el hash canónico de configuración es `ed8c0158950d3ec4be6b731d77439dbb65f9aa70592cdd18f27acd0ec0a07cb9`. La revisión del snapshot y su summary consultados tienen SHA256 `e53bd5fb909ed80c9021e2c3da7b31661d2e2151a4c3f2eb7ab0819e6a9db81b` y `7b5f1edce885dfd894c9563f8614cee5e44a3dd2930e811aeea0a79edb66d9d7`, respectivamente.

STAT se revisó exclusivamente desde los snapshots cerrados descritos por `confirmatory-v2/{first,second}-record-verification.json`, no desde logs activos. Se recalcularon los SHA256 de 40 archivos retenidos: ocho raws, ocho receipts y 24 sidecars/logs. Se verificaron seeds del registro R14.1 y, por separado, seeds del generador de stream; ambas derivaciones usan namespaces distintos. Los sidecars conservan 64 hashes de chunks de 1 MiB y el hash completo de 64 MiB, ligados al raw. Se comprobaron los comandos, la prueba de terminación NIST y sus reportes, el consumo PractRand y los recuentos directos de líneas adversas. No se regeneraron ni retuvieron los streams temporales.

También se leyeron los bytes reales del manifest, wheel y dos binarios fijados en `/tmp/sigma-final-stat-data/final-tooling-v2`. Coincidieron con el registro y sus manifiestos: `execution-manifest.json` SHA256 `6e44041673de2565168fb6ce4187780eaa23fd7227387245af757b24a0c8de2d`; `dist/sigma_framework-3.0.0a1-py3-none-any.whl` SHA256 `0a4be02d805b8b9ee9c99b5f23590c86230f450e03bdc8368d12df4f15b68138`; NIST `tools/nist/sts-2.1.2/sts-2.1.2/assess` SHA256 `1ab295758feefe3ea1fb065cd629d1c1162182476e44cbb24f49b197fb76d857`; PractRand `tools/practrand/RNG_test` SHA256 `0f0c815be47d5c96408814b0a0a66c4d844d4d65a03614cc1012a5b68202e851`.

| Construcción/corpus | Celda, réplicas | NIST flagged lines recontadas | PractRand suspicious | PractRand FAIL / consumo |
|---|---|---|---|---|
| SHA512/counter | stat-01-000, 0–3 | 0, 1, 1, 0 | 0, 0, 0, 0 | 0 en las cuatro; 64 MiB en cada una |
| SHA512/ff-tail | stat-01-001, 0–3 | 1, 1, 1, 3 | 0, 1, 0, 0 | 0 en las cuatro; 64 MiB en cada una |

`adjusted_anomaly_rate` permanece `null`. Estos ocho registros no permiten un veredicto por celda ni global; no sustituyen el dataset STAT de 1.536 RunKeys auditados. Se contrastó que la enmienda histórica pre-data `aa298340f72f9610b6c2021dc3ac61c4f7cd3a89` conserva exactamente el JSON actual de alcance, SHA256 `ec3a30b8bf06b2d55a3c7f215814a2b1997266bb5e247307bdf37facfe2272eb`: NIST STS 2.1.2 y PractRand pre0.95 son obligatorias localmente; TestU01 es continuación descriptiva y **no se ejecutó**.

## Estimadores contrastados independientemente

El archivo numérico preliminar `/tmp/sigma-framework-final-data/analysis-internal-preliminary-v1/r15-analysis.json` tiene 4.717.585 bytes y SHA256 `e0b20e783e535cc75fd32003bbaed7ad4237bfd2c5415f304e3c9281eeef08b0`. Declara explícitamente 143.552/145.088 RunKeys, cuatro datasets, cero registros STAT y ausencia de F3. Se leyeron tres celdas históricas completas de 512 réplicas, sin ejecutar bootstrap. Cálculos con biblioteca estándar, independientes de los estimadores de producción, dieron:

| Celda | Cálculo independiente y coincidencia con el JSON |
|---|---|
| HIST-01 / hist-01-000 | Media de tasas por réplica `0.015946647257506233`; 170 réplicas con algún next-state match; 14.594 exposiciones y ninguna réplica sin exposición. Se usa el denominador de cada batch; no se trata cada cruce como réplica independiente. |
| PARAM-03 / param-03-000 | Media de ratios dentro de réplica `0.16039395278784133`. El estimador pareado de costes totales es distinto: `90249 / 642608 = 0.1404417623185519`. Ambos coinciden con sus campos separados. |
| RED-03 / red-03-000 | 510 éxitos y dos censuras; Kaplan–Meier calculado por tabla de eventos da Q50 `59`, RMST `105.470703125` a `tau=1024`. Coincide con la media de tiempos truncados en este caso de censura administrativa y con el JSON. |

Se revisaron las rutas `_r15_load`, `_r15_crossing`, `_r15_survival`, los resúmenes PARAM-02/03, `claim_ledger` y el enlace de análisis. El hash que determina los labels numéricos usa raíces/contenido de datasets y hashes de configuraciones; no incorpora el nombre de la copia física. El loader verifica identidad, seed/hash mediante el lector compartido, receipts y ledger antes de estimar. Los statuses `success`, `no-success` y `censored` siguen separados; errores/timeouts quedan excluidos de los estimadores científicos.

La lectura de `_d1_values` y `differential_analysis` comprobó estáticamente la proyección bruta de 256 bits, validación de distancia, unicidad de `message_id`, contraste por intersección de IDs y familias Holm declaradas. La unidad sigue siendo el par de mensajes; bits/ramas no aumentan el tamaño muestral. No se verificaron estos cálculos contra datos D1, que siguen fuera de esta revisión parcial.

No se reprodujeron los 10.000 remuestreos ni los intervalos exactos completos. Se mantiene la limitación documentada del horizonte RMST decidido después del protocolo, los Q50/pendientes no estimables, las bandas disponibles sólo para familias completas y la ausencia de calibración global STAT. PARAM-02 conserva su límite de resolución: `256/5001 = 0.05118976204759048`; esta operacionalización Holm no puede rechazar al 5%, y la no-rechazo no establece ausencia de asociación. No se reconstruyen los 93 conteos conjuntos PARAM-01 que no fueron retenidos.

## Revisión real de la presentación preliminar recuperada

Se revisó `/tmp/sigma-framework-final-data/analysis-internal-preliminary-resumed-v1`, separado de la salida fallida. Su índice de evidencia, SHA256 `8887a1565d5d63e8d437b4fa72c0d5629cd7e023afdcd88bd334cd4d0b511d6b`, enlaza 82 archivos cuyos hashes se recalcularon, además de 34 bindings de código/configuración que también se verificaron. El JSON numérico original y el de esta entrega son idénticos byte a byte.

Desde la fuente congelada, con el mismo JSON y `supplemental=None`, se ejecutaron exclusivamente `claim_ledger`, `render_figures`, `write_tables` y `write_report` en `/tmp/sigma-f5-independent-review/regenerated-preliminary-v1`. Los **81 archivos regenerados** coinciden byte a byte con la entrega recuperada: 15 figuras con JSON/CSV/SVG/PNG, nueve tablas con JSON/CSV, ledger C01–C20, reporte y copia del JSON numérico. Esta reproducción de presentación no es una segunda adquisición ni una repetición independiente del bootstrap.

Los 20 claims preservan cobertura incompleta, ausencia de complemento, fuente formal verificada en `c5434ae…` y el significado de clasificación de evidencia, sin aceptación automática del claim de seguridad. Se cotejaron sus estimaciones con las celdas del JSON. El resumen conserva 132.600 success, 9.619 censurados y 1.333 no-success; la tabla de resultados negativos incluye las celdas correspondientes y los faltantes. `performance.json` está vacío porque este preliminar no incluye F3; F14 y F15 no presentan un resultado estimado. F10/F12/F13 siguen sin evidencia adquirida en esta entrega.

Se inspeccionaron visualmente los PNG F02, F03, F09 y F14. F14 muestra explícitamente ausencia de observaciones; F09 contiene sólo controles reducidos en este preliminar, sin D1. No se reprodujo un error numérico o de intervalo en esa inspección. F02/F03/F04/F09 colocan varias condiciones al mismo ancho; las identidades de grupo deben leerse en JSON/CSV y explicarse al usar la imagen en el informe. Esta limitación de lectura no autoriza tratarlas como una única curva ni atribuir al título planificado de F09 resultados a anchura real todavía ausentes. La revisión de captions y gráficos del combinado final queda pendiente.

## Defecto reproducido y resolución monótona

| ID | Evidencia y efecto | Evolución documentada |
|---|---|---|
| F5-01 — procedencia Git de source-root | El preliminar terminó a las 19:17:26 UTC con exit 1 después de guardar `r15-analysis.json`. `claim_ledger` ejecutó `git -C <source-root> rev-parse HEAD`; el `--source-root` era un tar extraído sin `.git`, y Git devolvió 128. No es un fallo estadístico demostrado. | `REPRODUCED` → `OPERATIONALLY_RESOLVED_FOR_PRELIMINARY` a las 19:26:08 UTC. Se preservaron salida, log y estado fallidos; se verificó un checkout Git limpio del mismo commit, se copió el JSON numérico sin cambiar bytes y se ejecutó sólo la cola de presentación en una salida nueva. La presente revisión verificó bindings/índice, claims y regeneración byte idéntica. La restauración desde tar requiere proporcionar un source-root Git verificado para este contrato; no se alteró la fuente congelada. |

El fallo original queda en `/tmp/sigma-framework-final-data/analysis-internal-preliminary.log` (SHA256 `3a9777a83a6453c46336cbca637e15a183e4d209956873484c6f4c3a38123786`) y `analysis-internal-preliminary-status.json` (SHA256 `e816bfec2f07fcba27da7ab8e6b9ee11eb991389b8ff72c7efac5fd19b7eb64a`). `recovery-provenance.json` en la nueva salida conserva el método y la no-repetición numérica; el script de recuperación tiene SHA256 `1f96359afa990a71bbab8ee52eeb4af9aeda98d1adf894292add63738cfe15a4`.

La custodia de la entrega preliminar y del fallo se documentó en `/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-preliminary-recovery-v1` y `/var/tmp/sigma-framework-final-analysis-preliminary-recovery-v1`. Esta revisión contrastó igualdad y SHA256 de ambos `inventory.json` (`8b34026a14a4271633fd7fbd060e4db74373866404d8ba68542ceafb03725e25`) y `custody.json` (`df10c6f019615db5fcd16be4201fb8f4dfff9e6b09fb9a182976f1ec6e562869`); no repitió el readback completo de la custodia. Ningún resultado adverso ni intento fallido se reemplazó por uno favorable.

No se reprodujo otro defecto en el alcance revisado. Las baterías adversas, la cobertura incompleta y los límites de inferencia descritos son evidencia o límites conocidos, no defectos del runner por sí mismos. No se reabren auditorías de producto ni se presentan como resueltos los gates científicos restantes.

## Comandos ejecutados y evidencia de esta acta

Los dos scripts auxiliares son de sólo lectura sobre entradas y guardan sus propios resultados bajo `/tmp`. El primero terminó a las 19:24:37 UTC y el segundo a las 19:29:15 UTC. El segundo exige una salida de regeneración inexistente para conservar evidencia previa. Para una repetición debe usarse una nueva ruta auxiliar, sin sobrescribir esta entrega.

```bash
/tmp/sigma-framework-final-data/venv/bin/python -I \
  /tmp/sigma-f5-independent-review/check_samples.py \
  > /tmp/sigma-f5-independent-review/check-samples.log 2>&1
/tmp/sigma-framework-final-data/venv/bin/python -I \
  /tmp/sigma-f5-independent-review/check_outputs.py \
  > /tmp/sigma-f5-independent-review/check-outputs.log 2>&1
```

| Artefacto auxiliar | SHA256 |
|---|---|
| [check_samples.py](/tmp/sigma-f5-independent-review/check_samples.py) | `d66deaf7441d1a7a3dd89740e27d49652283863a15fc84611a5e477e36aa05e0` |
| [sample-check-report.json](/tmp/sigma-f5-independent-review/sample-check-report.json) | `13370a7f3920f6e09ab52d41dff87129fbac63e6d058080ec0d57298ab3ddb62` |
| [check-samples.log](/tmp/sigma-f5-independent-review/check-samples.log) | `064793966b59d96e43d8043a92bc61d7e68e395db06d90c9ea3c0c09291d6b26` |
| [check_outputs.py](/tmp/sigma-f5-independent-review/check_outputs.py) | `5a2cf9235d9e1e9afd8e8aa445f91030815f3bdbfcc30771b26c626a20d315dc` |
| [output-check-report.json](/tmp/sigma-f5-independent-review/output-check-report.json) | `3618cbd7ca62faab5cc7fa4c8f831488a5342fd481f9b6f6c48d6f84d2468f02` |
| [check-outputs.log](/tmp/sigma-f5-independent-review/check-outputs.log) | `bc0bfb75dc01102186529fd202cc5ea2402f19194bb263220e481caa40744a96` |

El primer intento del script de muestras asumió erróneamente réplica 0 en la celda CONTROL seleccionada; se corrigió el selector auxiliar para usar el primer archivo realmente presente (réplica 1). Su log se conserva como `check-samples-initial-selector-error.log`. No fue un fallo de los datos ni un cambio de matriz. La regeneración usó el cache temporal automático de Matplotlib por el HOME de sólo lectura; terminó con exit 0 e identidad byte a byte, sin cambiar el entorno de adquisición.

## Pendientes para completar el acta

| Comprobación exigida por F5 | Estado al corte |
|---|---|
| Muestra de cada familia interna, seeds, manifests y RunKeys | Completada dentro del alcance muestral descrito; F1 completo se referencia, no se repite |
| STAT: fuente, alcance histórico y ocho registros cerrados | Comprobados parcialmente; dataset exacto 1.536/1.536, familias/celdas restantes y anomalías por celda pendientes |
| F3: once fases pre-D1 | Muestras comprobadas; D1 terminal, 88.864 RunKeys globales y su custodia final pendientes |
| Estimandos históricos | Tres celdas completas contrastadas; revisión numérica de resultados combinados y sus límites pendiente |
| Figuras/tablas/claims | Presentación preliminar regenerada y cotejada; versión combinada final, captions y síntesis Q1–Q6 pendientes |
| Informe y manuscrito | Esta acta no modifica el manuscrito ni v2.2 histórico; deben ligarse los resultados finales y sus condiciones a la entrega final |
| Índice de evidencia y custodia de la revisión | Índice preliminar revisado; conservación de esta acta, scripts, reportes y regeneración, y enlace al índice final pendientes |
| Dos veredictos de §8 | R15 íntegro y cierre de investigación interno permanecen sin emitir; R16 externo abierto |

El siguiente paso es incorporar únicamente datasets terminales auditados y custodiados, verificar sus identidades y ejecutar/revisar la inferencia combinada en una salida nueva; después completar las muestras pendientes, los gráficos, el ledger de claims, el manuscrito y los dos veredictos por separado. La referencia operativa vigente es el [plan de entradas V2 con fuente Git verificada](/tmp/sigma-framework-final-data/final-input-plan-git-source-v2.json), SHA256 `d6aa36b1c79e072e590136f3a1840fecd0c1ee334fbb98608d85cba60465c022`: cambia únicamente los argumentos 4 y 18 del comando científico (archivo del módulo y `--source-root`) a la copia Git del mismo `c5434ae…`; los demás argumentos y gates permanecen idénticos y `commands_executed=false`. El [plan V1](/tmp/sigma-framework-final-data/final-input-plan.json), SHA256 `c91ff4a778624129d6d6eb9a0f053d992045ad7d6d2ac345292c0af48d1aa16d`, se conserva como historial con el source-root tar que causó F5-01. Ninguno se considera una ejecución final.

**No comprobado:** adquisición D1/STAT completa, inferencia combinada final, revisión visual exhaustiva de todas las figuras y nueva reproducción del bootstrap. **Riesgo vigente:** usar el preliminar como cierre o como evidencia de seguridad excedería sus entradas y esta revisión.

## Adenda D1 — muestras independientes sobre snapshot parcial cerrado

Esta adenda revisa únicamente `/tmp/f3-partial-differential-data-20261212T195017Z`, cuyo corte fijo es **2026-12-12T19:50:17.311383+00:00**. No se consultaron paths de adquisición viva ni sus logs de etapa. El snapshot conserva 19.984 registros D1 y 10.528 pre-D1, 30.512 en total. Las 153 celdas D1 tienen entre 119 y 149 de las 512 réplicas previstas; **ninguna está completa**. El summary y el auditor original conservan raíz de ledger `dc51d915d22a65ed6e88366c55ee19ca27b8a13383d13185dd7dd83db104726b`, 58.352 RunKeys D1 faltantes e `integrity_passed=false`.

La revisión se ejecutó el 2026-12-12, entre 20:07:03 y 20:07:04 UTC, con el Python original bajo `-I`. La selección se escribió antes de leer las métricas: **la réplica de menor ID disponible en cada celda congelada suite × tamaño × corpus**, sin filtro por valor o resultado. Esto da 153 registros, uno en cada una de las 17 × 3 × 3 celdas. Las réplicas mínimas coinciden entre las 17 construcciones dentro de cada bloque; por tanto se comprueban **nueve pares de mensajes compartidos**, no 153 contrastes independientes.

| Tamaño | Corpus | Réplica seleccionada en las 17 construcciones | Bit de entrada invertido |
|---:|---|---:|---:|
| 64 B | uniform | 6 | 394 |
| 64 B | counter | 3 | 0 |
| 64 B | alternating | 16 | 476 |
| 1.024 B | uniform | 6 | 6.798 |
| 1.024 B | counter | 2 | 1.326 |
| 1.024 B | alternating | 0 | 2.905 |
| 4.096 B | uniform | 5 | 21.899 |
| 4.096 B | counter | 1 | 7.741 |
| 4.096 B | alternating | 4 | 32.375 |

Las construcciones cubiertas son las seis v2.2 (`lightweight`, `reference`, `simultaneous`, `paranoid-wide`, `paranoid-deep`, `paranoid-deep-vector`), las tres R12 (`REFERENCE_IAP_V3`, `DEEP_V3`, `DEEP_VECTOR_V3`), las tres R12.5 (`REFERENCE_IAP_HISTORY_V3`, `DEEP_HISTORY_V3`, `DEEP_VECTOR_HISTORY_V3`) y SHA256, SHA512, SHA3-512, BLAKE2b-512 y SHAKE256-512. Cada una aporta sus nueve celdas; se conservan los nombres completos y RunKeys en el reporte auxiliar.

### Qué se comprobó realmente

Para cada uno de los 153 registros se ejecutó `verify_case_record` del runner instalado congelado y se verificó independientemente el enlace de ledger seleccionado. Se contrastaron identidad, factores y hash de celda, RunKey, receipt, SHA256 del raw, configuración/manifest/entorno, ID del mensaje y hash del log cerrado referenciado. Se reconstruyeron el material de seed público y el input de su corpus con biblioteca estándar, se cotejaron con `message_bytes` y con el SHA256 persistido del input. El índice `/flip` se derivó de nuevo y se comprobó que la modificación conserva la longitud y cambia exactamente un bit, con la orientación de bits congelada. Los 17 raws de cada bloque conservan el mismo ID, input SHA256 y bit invertido.

Se leyeron los 32 bytes de XOR que sí persisten como `projection_difference_hex`: sus popcounts, `projection_changed_bits` y cociente entre 256 coinciden en los 153 casos. Esta comprobación usa evidencia guardada, sin aumentar la muestra por bits. Para los **45 registros estándar** se calcularon, además, ambos digests con `hashlib` sobre los inputs deterministas reconstruidos: coinciden exactamente el XOR de los primeros 256 bits y los conteos de distancia a anchura nativa. Es una reproducción de validación de muestras existentes, sin emitir registros científicos ni adquirir tiempos.

Para los **108 registros Sigma** se reprodujo sólo la preparación de entrada, sin evaluar las trayectorias. Los anchors v2.2 se obtuvieron con el engine congelado; en v3 se usaron `prepare_input_v3` y `derive_trajectory_parameters`. Los parámetros t/k y el booleano de cambio de anchor coinciden con el raw. Se verificaron los t=17/k=3 fijos de v2.2 y los parámetros derivados por separado en cada input v3. En las 54 muestras v3 cambian t o k; no se excluyeron esos casos. Este control reutiliza los helpers originales, no constituye una implementación independiente de la derivación de anchors o parámetros.

Sobre la evidencia persistida se verificaron también:

- 340 distancias nativas por posición: anchura declarada frente al registro de suites, rango entero del conteo, normalización, longitudes de salida y número de posiciones `min(k_left,k_right)`. El conteo de la proyección cabe en el conteo nativo correspondiente y en su anchura residual.
- 1.845 entradas de traza: índices absolutos consecutivos, conteo/normalización, cobertura izquierda/derecha `t+k`, cobertura común y primer índice de divergencia deducido de los conteos. En 56 muestras con igual t se cotejaron las distancias de ventana con las entradas correspondientes de traza; igualdad de t no se confundió con igualdad simultánea de t y k.
- 789 filas y 3.156 distancias de ramas: número de filas/ramas y anchuras según perfil, conteo y normalización. En 399 filas DeepVector se verificó que la suma de conteos y anchuras de componentes coincide con la traza concatenada, respetando el índice inicial de v2.2 y el desfase de transición de v3. No se aplicó esa identidad a Deep con fold.
- Los resúmenes secundarios por mensaje se recalcularon desde los conteos guardados y coinciden con `_native_summary` de la fuente de análisis congelada: distancia nativa ponderada por bits, media de distancias de traza y media de distancias de ramas, cuando están disponibles. No se calcularon medias por celda, bootstrap, p-valores ni contrastes entre construcciones.

Un caso concreto conserva la distinción de índices: `DEEP_VECTOR_V3`, 1.024 B/uniform, réplica 6, RunKey `sigma-final-20261212-v1:D1:f6b613ee119857f7f4b68733:00000006`, raw SHA256 `caedf295ff85a406ed09a5e22e81b111ebdf32b68dc157c69d72a4045c57583b`. Sus parámetros reproducidos son `(t,k)=(18,3)` y `(22,4)`; conserva tres posiciones nativas, cobertura de traza 21/26 con 21 índices comunes y `native_position_same_index=false`. El XOR guardado tiene 127 bits distintos de 256. La ventana nativa es una comparación posicional entre índices de salida distintos; no se reclasifica como una ventana al mismo índice ni como evidencia inferencial favorable.

No se reprodujo un defecto en estas comprobaciones. Se cotejaron además los bytes de 11 archivos usados por los helpers con los miembros correspondientes del wheel original SHA256 `25a2a472e073290097e22ca7126292daa6bafa75a96b212eda9689b4f74037d4`; todos coincidieron. Se preservó el entorno instalado.

### Qué no permite reconstruir el snapshot

En Sigma se guardó el XOR de la proyección de 256 bits y los conteos de distancias nativas, trazas y ramas. **No se guardaron los bytes completos de los dos estados de salida ni los XOR nativos/de traza/de rama.** Por ello, salvo los estándares reproducidos con `hashlib`, esta adenda no recalcula criptográficamente esos conteos desde los estados originales: verifica su aritmética, cobertura, rangos y relaciones entre campos disponibles. Recalcular una trayectoria completa sería una comprobación distinta y no se hizo aquí.

El SHA256 del input invertido y los hashes de anchors que aparecen en el reporte son evidencia reconstruida para esta revisión; no se presentan como campos originalmente persistidos. Los anchors se cotejan con el booleano guardado y los t/k con los valores guardados. La reconstrucción del input supone la derivación pública y el comportamiento de Python 3.13 congelados; coincide tanto con el helper original como con el hash del input adquirido.

Las 153 muestras siguen siendo un control de registros individuales cerrados dentro de celdas parciales. No justifican una media, intervalo, anomalía, independencia de bits/ramas, comparación de seguridad ni cierre de D1/F3. La inferencia combinada final, sus figuras/claims y los dos veredictos de §8 permanecen pendientes.

### Evidencia y comandos de la adenda

```bash
/tmp/sigma-framework-final-data/venv/bin/python -I \
  /tmp/sigma-f5-independent-d1-review-v1/check_d1_samples.py \
  > /tmp/sigma-f5-independent-d1-review-v1/check-d1-samples.log 2>&1
/tmp/sigma-framework-final-data/venv/bin/python -I \
  /tmp/sigma-f5-independent-d1-review-v1/check_helper_bindings.py \
  > /tmp/sigma-f5-independent-d1-review-v1/check-helper-bindings.log 2>&1
```

Ambos scripts terminaron con exit 0; sólo escriben auxiliares nuevos bajo `/tmp/sigma-f5-independent-d1-review-v1`. La selección y el reporte exigen paths inexistentes para no sobrescribir evidencia. El primer intento del segundo script usó erróneamente `sigma/sources.py` en lugar del paquete `sigma/sources/__init__.py`; ese error de path del checker se corrigió y su log quedó preservado como `check-helper-bindings-initial-path-error.log`. No fue un fallo de la campaña ni un cambio de fuentes.

| Evidencia | SHA256 |
|---|---|
| [Selección previa a métricas](/tmp/sigma-f5-independent-d1-review-v1/review-selection.json) | `64bf805af0545167bc6178dfe5df79dcf7bd28a76baf78d6ebb5de6e3778b563` |
| [Script de muestras D1](/tmp/sigma-f5-independent-d1-review-v1/check_d1_samples.py) | `ad87f0d8b61b36c1fa708fd1db154e3983d9c0fc0ded08fbdacd449bad6c491f` |
| [Reporte completo D1](/tmp/sigma-f5-independent-d1-review-v1/D1-sample-review-report.json) | `d9b07a8f2e13c78de9e89b6ca2ef206345b66b912fce18ceb833d7a59a6ac182` |
| [Log de muestras D1](/tmp/sigma-f5-independent-d1-review-v1/check-d1-samples.log) | `70047d4aaaeed2d0697a0bb7e31a69774e7c264f5c9152a338ddc3dabe9608ca` |
| [Script de bindings de helpers](/tmp/sigma-f5-independent-d1-review-v1/check_helper_bindings.py) | `2ccf634ab8d948cb5e2492d6131aeabc54948635dc2644877957018a81d6b9d6` |
| [Bytes de helpers frente al wheel](/tmp/sigma-f5-independent-d1-review-v1/frozen-helper-byte-check.json) | `112a005e4cf5935ded8e60fd426dd10e00efde06e6002a16e34a632207ba22e0` |
| [Log de bindings de helpers](/tmp/sigma-f5-independent-d1-review-v1/check-helper-bindings.log) | `560647335b0c5fb5ec932e03f6003b12871503a4e80e1ce71ae9b4ceed2d253c` |

El reporte enlaza los diez bindings de fuente/snapshot usados. Entre ellos: selección de origen SHA256 `7ffac4b4e2c158c91772607bdcbf797f0ae127af5dd77e90bead26ef7dd0fd7f`, review del snapshot `8ed6f5b4deb0cf7dd17e7a0d3258192d3f727110a20957c15e5343677b7fb990`, inventario `b79fe1259ff8575bc50159756fe076d620e715462573851a1156e6bfb2cc617a`, ledger `bd459dcd6b8968354bed80b70d7bb6ca721abc5fcc7131c1ab0e8435f5f46071` y summary `34c03ec8d0647d8d43f9667b8c20ea5b19aee0c4e99bfda75f8b1fb66123cac8`. El manifiesto de adquisición y el hash canónico de configuración siguen siendo los originales indicados en el registro inicial.

Un control cruzado separado del coordinador comprobó los diez bindings, las 153 selecciones/triples raw-receipt-log y sus 153 popcounts; su [prueba](/tmp/sigma-framework-final-data/root-D1-independent-review-check-v1.json) tiene SHA256 `e2e32bc221eb8bd94ee8b76a9daac8a79219f5176cfff942ddb4d93b4af13551`. No añade observaciones científicas.

**No comprobado en esta adenda:** estados completos Sigma no persistidos, trayectorias recalculadas, celdas D1 completas, bootstrap e inferencia combinada final. **Riesgo vigente:** confundir checks de consistencia sobre muestras parciales con evidencia de seguridad o con PASS global. El acta permanece `IN_PROGRESS`.

## Adenda de reproducción — 12 trayectorias D1 existentes

El 2026-12-12 entre **20:42:02.443591 y 20:42:03.625497 UTC** se reprodujeron las métricas científicas de doce registros Sigma **ya existentes** del mismo snapshot cerrado. La selección es exactamente la submatriz de 1.024 B/uniform, réplica 6, de la selección estable de la adenda anterior: una muestra por cada una de las seis suites v2.2, tres R12 y tres R12.5. Comparten el mensaje `sigma-final-20261212-v1/input/uniform/1024/6` y el flip del bit 6.798: es un único par de mensajes aplicado a doce construcciones, no doce pares independientes. No se filtraron casos por resultados.

La pasada terminó con exit 0, sin discrepancias ni reintentos: **24 llamadas al helper de motor, 19 campos científicos idénticos por registro** —228 comparaciones de campos superiores, incluidas las listas completas—. La aritmética de XOR, popcounts, distancias, ventanas, trazas, cobertura y ramas se reconstruyó con biblioteca estándar desde los estados obtenidos del motor. El motor Sigma es el mismo código congelado; esto comprueba reproducción determinista, no una implementación independiente ni nueva evidencia inferencial.

La versión del acta anterior a esta ampliación, SHA256 `c887464e31f0dffad794c508908fe0f64c8e943a831e71402478bdb87fa50785`, se conserva sin cambios en `/tmp/sigma-f5-D1-trajectory-reproduction-v1/final-internal-review-before-trajectory-reproduction.md`. Las limitaciones anteriores siguen describiendo lo que permitían los datos persistidos y lo efectivamente hecho en cada corte. Esta adenda añade reevaluación sólo para estos doce casos; no transforma estados reconstruidos en bytes originales recuperados.

### Motor elegido y comparación científica

Se leyeron la firma y la ruta original `execute_case → _diffusion → evaluate_message` del runner `52c3a745…`. Se invocó directamente `evaluate_message(suite, data, config, factors, trace=True, backend='serial')` una vez por cada lado de cada caso. Esta ruta trabaja en memoria y devuelve digest/estados/parámetros/traza, sin la selección, temporización ni escritura de resultados de la CLI de adquisición. No se llamaron `execute_case`, `_worker`, `_diffusion` o `_distance` para adquirir o cotejar métricas.

En v2.2, el propio helper original calcula `hash_bytes` y `trace_bytes` por separado para cada input; esa duplicación interna se conserva y se declara, sin presentarla como una segunda pasada de validación o como un reintento. Los anchors v2.2, ausentes de su objeto de traza, se reconstruyeron con el engine de anchor congelado, sin otra trayectoria. En v3 se tomaron los anchors del binding de la evaluación. Su booleano de cambio coincide con el raw y sus hashes coinciden además con la preparación reconstruida en la adenda previa.

Antes de reevaluar se cotejaron los **147 archivos Python instalados** con los miembros del wheel original SHA256 `25a2a472e073290097e22ca7126292daa6bafa75a96b212eda9689b4f74037d4`; al finalizar sus hashes seguían iguales. El intérprete usó `-I -B`, deshabilitando escrituras de bytecode. Los 36 archivos de entrada seleccionados —doce raws, receipts y logs cerrados— conservaron sus hashes antes y después.

| Grupo | Campos científicos comparados exactamente con el raw |
|---|---|
| Input y flip | `input_sha256`, `source_bit`; reconstrucción determinista del input y cambio comprobado de un único bit |
| Proyección | `projection_bits`, `projection_difference_hex`, `projection_changed_bits`, `normalized_hamming` |
| Parámetros reales | `target_round_left`, `target_round_right`, `state_count_left`, `state_count_right` |
| Salida nativa | `output_bytes_left`, `output_bytes_right`, `native_by_position`, `native_position_same_index` |
| Traza | `matched_trace`, `matched_trace_coverage`, `first_trace_divergence` |
| Ramas y anchor | `branch_distances`, `anchor_changed` |

La igualdad se comprobó serializando canónicamente cada campo, sin tolerancia numérica ni omitir posiciones. Incluye 33 distancias nativas, 208 entradas de traza común y 432 distancias de ramas. Los siguientes tamaños y parámetros son comprobaciones de registros individuales, no estimaciones por celda:

| Suite | (t,k) izquierda → derecha | Posiciones nativas | Traza izquierda/derecha/común | Filas de ramas |
|---|---|---:|---|---:|
| lightweight-v2-2 | (17,3) → (17,3) | 3 | 20/20/20 | 0 |
| reference-v2-2 | (17,3) → (17,3) | 3 | 20/20/20 | 0 |
| simultaneous-v2-2 | (17,3) → (17,3) | 3 | 20/20/20 | 0 |
| paranoid-wide-v2-2 | (17,3) → (17,3) | 3 | 20/20/20 | 0 |
| paranoid-deep-v2-2 | (17,3) → (17,3) | 3 | 20/20/20 | 19 |
| paranoid-deep-vector-v2-2 | (17,3) → (17,3) | 3 | 20/20/20 | 20 |
| REFERENCE_IAP_V3 | (7,4) → (3,4) | 4 | 11/7/7 | 0 |
| DEEP_V3 | (29,4) → (26,2) | 2 | 33/28/28 | 27 |
| DEEP_VECTOR_V3 | (18,3) → (22,4) | 3 | 21/26/21 | 20 |
| REFERENCE_IAP_HISTORY_V3 | (6,2) → (18,2) | 2 | 8/20/8 | 0 |
| DEEP_HISTORY_V3 | (5,2) → (28,3) | 2 | 7/31/7 | 6 |
| DEEP_VECTOR_HISTORY_V3 | (15,2) → (13,4) | 2 | 17/17/17 | 16 |

En particular, se reprodujo el caso `DEEP_VECTOR_V3` de parámetros distintos `(18,3) → (22,4)` identificado en la adenda anterior: coinciden el XOR de 256 bits y sus 127 bits distintos, las tres distancias nativas, 21 entradas de traza común y 80 distancias de ramas, manteniendo `native_position_same_index=false`. Los otros cinco casos v3 también conservan los cambios de t/k; no se seleccionó sólo igualdad de parámetros.

### Temporización excluida y evidencia de una sola pasada

El helper de motor no devuelve temporización científica. Se excluyeron deliberadamente del raw `input_memory_preparation_time_ns`, `rss_aggregate_method`, `rss_aggregate_peak_bytes`, `rss_aggregate_samples`, `rss_method` y `rss_peak_bytes`. Los recursos propios de esta validación se registran sólo como diagnóstico: CPU de proceso total **0,597832836 s** (usuario 0,585686 s; sistema 0,012113 s) y tiempo transcurrido **1,181908116 s**, incluidos comprobaciones e I/O de la validación. No son observaciones B1–B8, no actualizan benchmarks ni sirven para inferir throughput de campaña.

`evaluation-attempts.jsonl` registra exactamente 24 comienzos y 24 terminaciones de llamadas, una pareja left/right por RunKey. El controlador estaba configurado para detenerse en el primer error o discrepancia, guardar la evidencia y no reintentar. No apareció ningún error ni se escribió `first-mismatch.json`. No se emitieron nuevos raws/receipts, no se añadieron casos o seeds y no se ejecutó análisis inferencial/bootstrap.

```bash
/tmp/sigma-framework-final-data/venv/bin/python -I -B \
  /tmp/sigma-f5-D1-trajectory-reproduction-v1/reproduce_existing_sigma_samples.py \
  > /tmp/sigma-f5-D1-trajectory-reproduction-v1/validation.log 2>&1
```

| Evidencia | SHA256 |
|---|---|
| [Script de reproducción](/tmp/sigma-f5-D1-trajectory-reproduction-v1/reproduce_existing_sigma_samples.py) | `9aa831bf0f0d709448b08e59bcd49f0352f22e6c385426adc6f2c099d8fe103e` |
| [Doce casos existentes seleccionados](/tmp/sigma-f5-D1-trajectory-reproduction-v1/selected-existing-cases.json) | `069774545cc322f28470991e935fbc7d722179a130d56ee104a5461675751b9b` |
| [Launch y contrato de validación](/tmp/sigma-f5-D1-trajectory-reproduction-v1/launch.json) | `772cf93304b58e873481630d6b94b6c0fe5c70f13f659975c7121e3786baa121` |
| [Bindings de los 147 archivos Python](/tmp/sigma-f5-D1-trajectory-reproduction-v1/frozen-wheel-bindings.json) | `adf76cbb3f5239b73488cb3b21d86451e137f2ced09f1309a45828f366b543af` |
| [Registro de llamadas iniciadas/terminadas](/tmp/sigma-f5-D1-trajectory-reproduction-v1/evaluation-attempts.jsonl) | `34cdb071396aff4a9d6b38fffc5448e86bc2cc9c9ed77a09eb5fe6a838311f83` |
| [Reporte de reproducción](/tmp/sigma-f5-D1-trajectory-reproduction-v1/trajectory-reproduction-report.json) | `bc8097aa3480481d5906dca4a726bc935d87e1cd05c74682fe8b30590237313f` |
| [Log completo](/tmp/sigma-f5-D1-trajectory-reproduction-v1/validation.log) | `f11574def7e6552f86444283292f56ed7c34f55e49d97bca254d52a7f0273b28` |

El coordinador cotejó separadamente el script, los 147 bindings de Python, los 36 bindings de entrada, la selección de doce casos/un par, los 48 eventos sin duplicados y los doce hashes canónicos de los 19 campos contra los raws originales, sin reevaluar trayectorias. La [prueba de ese control cruzado](/tmp/sigma-framework-final-data/root-D1-trajectory-review-check-v1.json) tiene SHA256 `07054be59f3560a3cd4ea591cbd41bc1fecba3b564bbfa604ce7ed9c6225cb78`.

**No comprobado por esta ampliación:** una implementación independiente de Sigma, las demás trayectorias del snapshot, celdas D1 completas o inferencia combinada final. **Riesgo vigente:** la reproducción con el mismo motor puede conservar un defecto compartido; no añade evidencia de seguridad ni cambia `integrity_passed=false` del dataset parcial. El acta permanece `IN_PROGRESS` y los veredictos globales siguen pendientes.

## F5-02 — correspondencia editorial de Q3, Q4 y Q5

Se reprodujo una discrepancia real entre la tabla de preguntas congelada en [SIGMA-FINAL §2](FINAL-EXPERIMENT-CAMPAIGN.md) y las tres filas constantes de `write_report` en la fuente de análisis c543. El protocolo asigna Q3 a layout/ramas, Q4 a parámetros/reutilización de trabajo y Q5 a anomalías estadísticas. El reporte c543 asignaba Q3 a reutilización/memoria, mezclaba layout en Q4 y agrupaba ramas/difusión bajo Q5. La entrega preliminar conservada reproduce esas filas en las líneas 190–192 de `scientific-report.md`, SHA256 `7e4850f86c51ef7ccd3f843072eae55364ba38015cc8902a936005a4e8fbba1d`.

Es un defecto de presentación: puede atribuir evidencia a una pregunta distinta de la congelada. No se reprodujo un error numérico asociado; las etiquetas aparecen únicamente en seis strings de `write_report`, no en los estimadores. Al corte de esta comprobación, `paper/manuscript.md` §11 referencia el protocolo y conserva sus límites, pero no contiene una correspondencia Q1–Q6 explícita ni una errata de estas etiquetas.

El autor corrigió sólo las constantes Q3/Q4/Q5 en una identidad nueva, sin sobrescribir c543 ni sus freezes, tags o preliminar. Como revisor diferente del autor, se verificaron independientemente:

| Objeto | Identidad o comprobación |
|---|---|
| Fuente anterior, preservada | `c5434ae0a4c61d5597ed8f8ffce69d0e856a3872`; archivo SHA256 `98373a7c9892630b23a4726ee26ca5384d374adffb6d4d405b0be2c13afe7e39` |
| Fuente editorial nueva | Commit `ad235425af6fae59c7ba287948482a38d60631eb`; tag anotado `sigma-final-analysis-amendment-20261212-v2`, pelado y cotejado con ese commit |
| Archivo nuevo | `experiments/final_analysis.py`, SHA256 `57b80cf0f6c882f48ff8e72f2ccfbe334213c9dafc3cf9fc0e7f61b343ac4e93`; coincide con el blob del commit |
| Alcance del commit | Únicamente `experiments/final_analysis.py` |
| AST completo | Idéntico a c543 al restaurar exactamente los tres nodos Constant string Q3/Q4/Q5 dentro de `write_report`; ninguna otra diferencia de AST |
| Bytes completos de fuente | Idénticos a c543 salvo las tres sustituciones de texto; Q1/Q2/Q6, firmas, cálculos, labels numéricos y demás funciones permanecen iguales |

La tabla nueva conserva estas correspondencias:

| Pregunta | Evidencia asignada por el reporte corregido | Límite conservado |
|---|---|---|
| Q3 — layout y ramas | F08/F09, celdas HIST/LAYOUT/BRANCH y contrastes D1 pareados | Layouts values-only y adaptativos son distintos; difusión no establece independencia de ramas |
| Q4 — parámetros y reutilización | F06/F07/F11, PARAM, `tmto_groups` y B8 | Uniformidad y grinding son preguntas distintas; faltan los conteos conjuntos; Pareto mantiene anchura/estrategia/presupuesto comparables y trabajo histórico separado |
| Q5 — anomalías estadísticas | F14, STAT-01 y screening D1 separado | Proporciones raw descriptivas, sin calibración global; los tests no establecen seguridad |

### Reproducción de reporte, sin repetir inferencia

La prueba independiente terminó con exit 0 a las **21:34:15.242049 UTC**. Ejecutó una sola llamada a `write_report` de la fuente nueva con el JSON numérico preliminar ya guardado, SHA256 `e0b20e783e535cc75fd32003bbaed7ad4237bfd2c5415f304e3c9281eeef08b0`, `supplemental=None` y el índice de figuras del reporte preliminar. No ejecutó `r15_analysis`, adquisición, bootstrap, `render_figures` ni regeneración de imágenes.

La salida nueva y aislada `/tmp/sigma-f5-Q-label-editorial-review-v2/report-only/scientific-report.md`, SHA256 `3f6bf6054cef814dce8d623045b603816fb588c5e9691d5fbf0a8e763cd615d4`, difiere del reporte preliminar **exclusivamente en las líneas 190, 191 y 192**, con las sustituciones Q3/Q4/Q5 comprobadas. La igualdad del resto se verificó byte a byte; los inputs, ambas fuentes y el reporte preliminar conservaron sus hashes antes y después. Este Markdown es una prueba de presentación con entradas incompletas, no una nueva entrega científica final ni sustitución del preliminar custodiado.

```bash
/tmp/sigma-framework-final-data/venv/bin/python -I -B \
  /tmp/sigma-f5-Q-label-editorial-review-v2/check_editorial_delta.py \
  > /tmp/sigma-f5-Q-label-editorial-review-v2/editorial-review.log 2>&1
```

| Evidencia independiente | SHA256 |
|---|---|
| [Script de revisión editorial](/tmp/sigma-f5-Q-label-editorial-review-v2/check_editorial_delta.py) | `13095d09ced51a9af7e17dae442e54f8cae9fa71e7a3e11e1c43bdc6978fd2dd` |
| [Prueba independiente de AST, bytes y reporte](/tmp/sigma-f5-Q-label-editorial-review-v2/independent-editorial-review.json) | `e6eebce206ef9881e017728adf3d3b8e686f868485e2e89aef8d4c502c385154` |
| [Log](/tmp/sigma-f5-Q-label-editorial-review-v2/editorial-review.log) | `55abce1cfa4e257c55c60b1d456b4763e0feb73c8e63eaaef3ec5a3b073eddb2` |
| [Reporte de prueba aislado](/tmp/sigma-f5-Q-label-editorial-review-v2/report-only/scientific-report.md) | `3f6bf6054cef814dce8d623045b603816fb588c5e9691d5fbf0a8e763cd615d4` |

La [prueba del autor](/tmp/sigma-framework-final-data/analysis-editorial-v2-validation/root-editorial-delta-proof.json), SHA256 `a8d9788fe16d059885b8c7e7888d14924c777dc45114d75f48958129857b34b9`, registra el mismo alcance y sus checks Ruff/formato. La revisión independiente no usa esa afirmación como sustituto de sus propias comparaciones. La versión anterior del acta, SHA256 `93081fa7bb255af5bca5115fb62ae4d7ca3a6522de855e6609f83fb353d65e1b`, queda preservada byte a byte en `/tmp/sigma-f5-Q-label-editorial-review-v2/final-internal-review-before-F5-02.md`.

La resolución monótona de **F5-02** es `REPRODUCED` → `EDITORIAL_CORRECTION_IN_NEW_IDENTITY` → `INDEPENDENTLY_VERIFIED` → `PREPARED_AND_CUSTODIED` para la fuente/tag V2 y su integración editorial. A las **2026-12-12T21:40:15.452063+00:00**, el runner terminó la custodia de `/tmp/sigma-framework-final-data/analysis-freeze-v2`: 510 archivos y 16.878.337 bytes en `/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-freeze-v2` (dispositivo 8:17) y `/var/tmp/sigma-framework-final-analysis-freeze-v2` (8:2), con readback completo según el informe de custodia. Esta revisión comprobó los hashes de manifests, inventarios y sidecars de custodia en ambas copias, y los bytes del acta `be0fda4c43713677568cac82b74156c8b37ecd77247912f704b8d9291ad6417b` y del plan V3 preservados en ellas; no repitió el readback de los 510 archivos. El manifest tiene SHA256 `663eea7dafe7c56681fd54ae8e766b8adc5e77d051b5a3461231c429d1be53bb`; el inventario, `1f76e013b3d24c66a442c1578bb0fba141aefeba6485f6488d0ee9fb6712e023`; y el [informe de custodia](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-freeze-v2-custody.json), `2840c5d819e6f8d133f56414dd1a8116c742696dff1efc1c1a24b9c80f63bb67`.

La referencia operativa preparada es ahora el [plan V3 editorial](/tmp/sigma-framework-final-data/final-input-plan-editorial-source-v3.json), SHA256 `b4d845d07ca392ace3537543477d6c54afbff300488660b99c7b3dd3a41f073f`. Se contrastó independientemente su derivación de V2: sólo cambian los argumentos científicos 4 y 18 hacia `/tmp/sigma-framework-final-data/analysis-source-git-v2`, la identidad de análisis a `ad235425af6fae59c7ba287948482a38d60631eb` y los metadatos editoriales/fecha. Los demás argumentos, los cinco datasets, configuraciones, cardinalidades, comando de integridad y gates anteriores/posteriores son idénticos. Conserva `commands_executed=false` y estado `PREPARED_NOT_EXECUTED_WAITING_FOR_REQUIRED_ACQUISITIONS`; preparación y custodia no son ejecución de inferencia. Se verificaron HEAD, fuente SHA256 y estado limpio del checkout Git V2, con `.github` ausente. La [verificación de restauración](/tmp/sigma-framework-final-data/analysis-git-source-restoration-verification-v2.json), SHA256 `fb68689e7a0e914eba538316b868da8d8037bdfb94edd3389fe9d3bacc2ef2a0`, registra además 468 archivos idénticos al archive. El [control cruzado de custodia del coordinador](/tmp/sigma-framework-final-data/analysis-editorial-v2-validation/root-freeze-custody-review.json), SHA256 `9aefa43c2a4f7b84a8a58766dbe399b76b91dc1a34036ea3f74135aeea4f4f1d`, verificó los 1.020 hashes de payload de ambas copias, cuatro sidecars, 468 archivos del checkout y 225 miembros instalados, con los tags anteriores inmóviles. El plan V2 citado anteriormente queda como historia de su corte. No se modificó el wheel de adquisición, la fuente 52, las configuraciones ni los datos científicos.

**No comprobado aquí:** inferencia combinada, cobertura terminal STAT/F3, gráficos finales o ejecución del plan V3. **Riesgo vigente:** usar el reporte c543 sin su errata atribuye evidencia a Q3–Q5 incorrectas; la corrección editorial no aporta resultados científicos nuevos ni un veredicto global. El acta permanece `IN_PROGRESS`.
