# Acta F5 de revisión interna — en curso

**Estado: `IN_PROGRESS`. Corte de esta revisión: 2026-12-12 19:33:43 UTC.**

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
