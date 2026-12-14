# Registro de revisión independiente

## S1 — especificación y propiedades matemáticas

Revisor independiente: `revision_cierre`. Base revisada: `a30fcd0ce63273884e57bef1a3250fdee866402c`. Fecha: 2026-12-14. No adquisición experimental.

| ID | Defecto reproducido | Corrección | Estado |
|---|---|---|---|
| S1-001 | M6 usa sólo el último evento de frescura en la cota de ventana; falla con una primera consulta repetida y un segundo par fresco. | Definir las intersecciones de coincidencia/frescura y sumar la probabilidad de la unión de todos los fallos de frescura. | Corregido y releído independientemente por `library_surface`. |
| S1-002 | M7 presenta el fold como función sólo del vector; el frame contiene contexto e índice. | Fijar contexto e índice al formular el refinamiento y considerar el frame completo. | Corregido y releído independientemente por `library_surface`. |
| S1-003 | El tag 13 del contexto no fija el valor de branch count; Wide también codifica 4. | Fijar 4 para las tres suites y distinguirlo de las transiciones escalares visibles. | Corregido y releído independientemente por `library_surface`. |

El revisor contrastó los tres KAT, sus 23 campos, dominios y fórmulas principales con implementación, corpus y referencia independiente. Esta revisión no ejecuta ni acredita todavía el gate S1, ni sustituye una auditoría criptográfica externa.

| ID | Precisión de contrato | Corrección | Estado |
|---|---|---|---|
| S1-004 | El borrador dejaba abierto el consumo del cursor para intervalos singleton. | Fijar n=max(1,ceil(bit_length(w-1)/8)); consume un byte también para singleton, conservando el contrato existente. | Corregido y releído independientemente por `revision_cierre`. |
| S1-005 | La verificación pública describía expected_context como opcional. | Exigirlo explícitamente y comparar contexto/suite antes de recomputar. | Corregido y releído independientemente por `revision_cierre`. |

## S2 — modelo reducido, ventanas y estadística

Revisor independiente: `library_surface`, distinto del autor `revision_cierre`. Antes de piloto/adquisición.

| ID | Defecto reproducido | Corrección | Estado |
|---|---|---|---|
| S2-001 | H1 acepta 32641 pares coincidentes aunque T1 sólo contiene C(256,2)=32640 pares; con cuarenta bloques devuelve una significación inválida. | Validar límites físicos de conteos de H1–H5, conservar la regla predeclarada para denominadores cero y marcar datos imposibles como unavailable/p=1. | Corregido y releído independientemente; 43 fixtures de estadística/recursos PASS en /tmp/sigma-s2-independent-review.xml. |

La revisión contrastó dominios, widths, split HiddenState, cuentas T1/T2/W, arrays compartidos, supervivencia finita, cobertura de 40/400 unidades, Holm y márgenes estrictos. No acredita todavía S2 global ni recursos.

| S2-002 | Un nuevo supervisor no cargaba su CPU de arranque/imports tras reanudación. | Contabilizar su CPU completa una vez por identidad de proceso. | Corregido y releído por library_surface; incluido en los 43 fixtures. |
| S2-003 | El decoder admitía shape=[N,999] pero ignoraba dimensiones adicionales. | Exigir exactamente shape=[len(array)] en el formato de arrays unidimensional. | Corregido y releído por library_surface; 20 fixtures de manifiesto/arrays PASS. |
| S2-004 | El worker de performance creaba un PGID fuera del supervisor global. | El modo gestionado conserva el PGID y el supervisor puede contabilizar y cancelar a todos sus descendientes. | Corregido por library_validation y releído por library_surface; 52 fixtures independientes PASS. |
| S2-005 | La regresión comprobaba tamaños de mensaje, sin fijar fronteras por longitud nativa de transcript. | 24 combinaciones de primitiva/frontera/chunking registran y contrastan B−1/B/B+1 frente a stdlib. | Corregido y releído por library_surface; no añade observaciones ni modifica la matriz C. |

P/A y C/D tienen revisión cruzada de autores distintos, con 52 y 23 fixtures respectivamente. El ejecutor, proyección y reporting globales siguen pendientes de integración y revisión; S2 global no se acredita aún.

## S1 — gate de ingeniería ejecutado

El gate completo de desarrollo ejecutó 511 pruebas (104,46 s), 10.000 mutaciones por cada uno de los seis parsers, corpus congelado, Ruff/mypy, wheel y sdist, instalación aislada y CLI de las tres suites: PASS. Cobertura focal observada: formatos 98,46%; historia 93,77%; herramientas de release 94,12%. Reporte original: /tmp/sigma-s1-engineering-gate.json. La pasada final enlazará hashes de las fuentes y verificará también los nuevos fixtures de integración. No acredita adquisición científica ni auditoría criptográfica externa.

## S2 — integración y revisión final antes del piloto

| ID | Defecto reproducido | Corrección | Estado |
|---|---|---|---|
| S2-006 | El consumer W aceptaba k omitidos, metadata contradictoria o series/búsquedas ausentes. | Exigir 15 tablas, 39 ventanas, 13 series y 208 búsquedas únicas con límites y terminales válidos, cotejando proyecciones sin adquirir. | Corregido y releído por library_surface; 60 fixtures de informes/estadística PASS, render duplicado determinista. |
| S2-007 | Los punteros podían intercambiar fases piloto/confirmatoria durante reanudación. | Comprobar fase al cargar, resolver dentro del workspace y rechazar symlinks. | Corregido y releído por library_surface; regresiones de intercambio y escapes PASS. |
| S2-008 | El enlace al manifiesto piloto se tomaba del nombre de directorio sin verificar el archivo. | Cargar el manifiesto canónico piloto, validar fase y hash real, rechazar ausencia/alteración. | Corregido y releído por library_surface; 82 fixtures finales manifest/campaign/resources PASS, /tmp/sigma-s2-runner-final-review.xml. |
| S2-009 | Instrumentación P y timings se fusionaban en proyección; controles estándar recibían factor de profundidad; check no comprobaba ledger agotado. | Separar pasadas instrumentadas de una operación, incluir lotes y dos warmups sólo en timings, usar t/k validados, bloquear fases tras cualquier cap y comprobar contabilidad existente. | Corregido por root/library_validation/revision_cierre y revisado con 38 fixtures del coordinador y regresiones independientes de recursos. |

Revisión cruzada: biblioteca/core y API por autores distintos; C/D por library_validation (23 fixtures); modelo reducido/estadística/informes por library_surface (60 fixtures); coordinator completo por library_surface (82 fixtures). Son revisiones internas, no auditoría criptográfica externa. El diseño no ha cambiado y no se han consumido semillas confirmatorias.

El último intento integrado anterior pasó los tests de ingeniería y CLI aislada, pero el checker de sdist rechazó el setup.py de compatibilidad que genera setuptools; se ha incluido ese archivo de metadatos de build en el contrato y se repite el gate. No se declara PASS del último intento antes de obtener su reporte completo enlazado a las fuentes.

## Gate integrado de fuentes revisadas

La pasada final enlazada a100 fuentes de código/normas/tests terminó PASS:637 pruebas en194,77s;23stages de formato, lint, tipos(60 módulos), compile/corpus, fuzz10000×6, build, alcance wheel+sdist e instalación/CLI aislada. Reporte: /tmp/sigma-s1-s2-integrated-gate.json. S1/S2 cerrados para las fuentes exactas de docs/paper-internal-review.json; S3 sigue pendiente de piloto real, cobertura y auditoría experimental. No se afirma que el diseño quepa en los límites antes de medirlo.

## S3 — revisión independiente del piloto terminal

Revisor: `library_surface`, distinto del autor del coordinador. La lectura verificó los 301 IDs piloto esperados, su orden, semillas, 301 recibos con 618 archivos, hashes de resúmenes/logs y los 71 archivos de fuente congelada. El manifiesto describe 4153 bloques completos de diseño; no se adquirieron bloques confirmatorios. El intento 302, la prueba sintética de coste del informe, quedó cancelado por el margen de parada del piloto. S3 está bloqueado, con evidencia parcial conservada y sin proyección aprobada.

El snapshot terminal registra 1199,146809 segundos de CPU frente al techo de 1200, con 0,853191 segundos restantes y margen de parada de un segundo. Su SHA-256 es `1731b8f485d2b9f4433322240963fa14e8815c6d9f30e3f69182225a60527f3f`; el ledger vivo incorpora después operaciones de custodia/diagnóstico, sin reemplazar ese snapshot. La [revisión del piloto](paper-pilot-independent-review.md) detalla las comprobaciones y el coste agregado. Las dos copias de custodia se verificaron por tamaño y hash en dispositivos distintos. El diagnóstico conservador incompleto falla varios topes y desconoce el coste completo del informe: no es una duración final ni autoriza adquisición.

## S4 — revisión del borrador previo a datos y reproducción

Revisor: `library_surface`, distinto del autor del borrador `revision_cierre`. Se contrastaron el [manuscrito previo a datos](../paper/manuscript-s4-predata.md) y su [estado de evidencia](paper-s4-evidence-state.md) con la especificación, M1–M10, el protocolo y el piloto conservado. La revisión cubrió las condiciones de freshness de M6, metadata fija en el fold, separación entre digest/ventana, H1–H9, unidades independientes, censura, cobertura y límites de las conclusiones. No se detectaron claims de seguridad concreta, ventaja empírica o cierre confirmatorio sin respaldo. Se aclararon la censura A2 cuando no aparece candidato y la etiqueta de los 48 casos negativos de C.

Las seis entradas estadísticas añadidas se contrastaron con metadatos/abstracts primarios accesibles y el índice autorizado de Holm, con los límites de acceso registrados en [fuentes estadísticas](paper-statistical-references.md). No certifican la cobertura de los estimadores particulares ni sustituyen sus supuestos. La guía de reproducción distingue snapshot y ledger vivo; el README conserva el mismo contexto en hash/verify y separa Python de biblioteca del entorno exacto del estudio.

Textos S4 revisados: manuscrito SHA-256 `e4fb607c7661df62aeaa2ab3f444813689037a67fbcfe4b542e5577700e4b432`; estado de evidencia `e4aa319d0e446ab0d46b22028261ca3bd966bd8d33f9058f23719c159fb46d77`. La [propuesta de presupuesto](paper-budget-decision.md) está explícitamente pendiente de decisión y no se aplicó por esta revisión. S1/S2 siguen acreditados como ingeniería; S3 está bloqueado y S4 es un borrador parcial previo a datos. Faltan adquisición autorizada, resultados/figuras/tablas y revisión final de correspondencia entre claims y evidencia para el cierre empírico original. Esta revisión sólo leyó documentos, JSON, hashes y fuentes primarias; no ejecutó tests, builds, runner ni ciencia y no cambió fuentes congeladas o presupuestos.
