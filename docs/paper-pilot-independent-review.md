# Revisión independiente del piloto retenido

Revisor: `library_surface`, distinto del autor del ejecutor. Lectura del 14 de diciembre de 2026 de `/tmp/sigma-paper-data`; sin iniciar procesos científicos, reportes, reintentos ni objetos `BudgetLedger`. No se modificó la fuente congelada ni el almacén de evidencia.

El alcance es el snapshot terminal de adquisición de 302 intentos, hash `1731b8f4…`, preservado también en `/tmp/sigma-paper-terminal-pilot-ledger.json`. Durante la revisión, el supervisor raíz añadió al ledger vivo trabajos operacionales en fase `report` para custodia y diagnóstico. Esas entradas posteriores no son bloques científicos nuevos ni sustituyen el snapshot; los conteos y costes siguientes corresponden expresamente a este último.

El piloto está **incompleto y bloqueado por presupuesto**. Sus 301 bloques científicos terminaron, pero el intento 302, la prueba sintética de coste del informe, fue cancelado. No existe una proyección aprobada ni una campaña confirmatoria.

## Cobertura e integridad

Se reconstruyó el subconjunto piloto desde el plan y la fuente congelados. Coinciden exactamente los 301 IDs esperados, sin duplicados, faltantes ni extras, y su orden de despacho. Los 4153 bloques del manifiesto son la matriz completa; no representan adquisición confirmatoria realizada.

| Batería | Bloques piloto esperados y conservados |
|---|---:|
| C | 60 |
| T | 4 |
| W | 2 |
| D | 20 |
| A | 14 |
| P, incluida instrumentación | 201 |
| Total | 301 |

La comprobación verificó:

- JSON canónico e identidad del manifiesto, PlanHash, las 4153 expansiones, semillas de bloque/entrada y orden congelado.
- Los 71 archivos de fuente/normativa y su hash conjunto frente a la fuente actual.
- Los recibos de los 301 bloques: 618 archivos, 9.762.344 bytes; nombres, tamaños, SHA-256, RunKey, identidad de manifiesto y estados `completed`.
- Los 301 resúmenes frente a sus recibos, y los hashes de salida/log de cada intento completado frente al ledger.
- En el snapshot: 302 intentos registrados, 301 completados y uno cancelado, todos de fase `pilot`. Ausencia de `confirmatory/`, `active-confirmatory.json`, `pilot-projection.json` y del artefacto final de la prueba de informe.

Estas fueron aserciones de lectura, sin repetir evaluaciones. La comprobación principal consumió aproximadamente 457 ms de CPU del proceso de revisión. No valida nuevamente los resultados matemáticos ni constituye una nueva observación experimental.

## Coste observado y motivo de parada

El snapshot registra **1199,146809 segundos de CPU** de piloto y 721,507796 segundos de tiempo transcurrido. El techo es 1200 segundos; quedaban 0,853191 segundos, inferiores al margen de parada de un segundo. El último intento piloto registra `cancelled`, `returncode=-15` y `CPU limit/stop margin for pilot`.

| Componente registrado | CPU, segundos |
|---|---:|
| Supervisor y trabajo propio fuera de sus hijos | 395,924128 |
| P8, 20 bloques | 251,131480 |
| P1, 84 bloques | 146,800126 |
| C1–C2, 9 bloques | 124,556905 |
| P5, 4 bloques | 99,030774 |
| Otros bloques completados | 162,163759 |
| Prueba de informe cancelada | 19,539637 |
| Total | 1199,146809 |

La CPU de hijos cargada suma 803,222681 segundos; `wait4` suma 803,157519. La diferencia de 0,065162 segundos corresponde a que el ledger conserva el mayor consumo observado durante el sondeo. La diferencia entre CPU total e hijos identifica el coste agregado propio del supervisor, aproximadamente un tercio del total; el ledger no permite asignarlo con exactitud a funciones concretas.

La inspección de la fuente muestra trabajo repetido de contabilidad, recorridos del almacén, validación y persistencia del ledger. Son candidatos a perfilar en desarrollo, no un diagnóstico de tiempos por función. En P8, los backends de procesos acumulan 239,357546 de los 251,131480 segundos: el contrato actual incluye el arranque real de los pools por transición, dos calentamientos y la operación medida. No se debe descontar ese coste ni convertir estos totales agregados en una conclusión de rendimiento del algoritmo.

La retención registrada fue 13.277.088 bytes y el scratch registrado, cero. El límite que produjo esta parada fue CPU de piloto. El informe sintético no terminó; no se conoce su coste completo ni cuánto trabajo le faltaba.

## ¿Cabe corregir una ineficiencia y continuar sin reiniciar?

**No en este piloto.** El margen vigente impide otro despacho piloto y el intento de informe cancelado no admite reintento automático. Una optimización no recupera CPU ya consumida. Cambiar la fuente también rompería su identidad congelada; trasladar el intento a otra fase, reiniciar contadores o ampliar el techo no cerraría válidamente este piloto.

La actuación compatible con el estado actual es conservar los 301 bloques como evidencia parcial y el resultado bloqueado. No hay base para declarar S3 completo ni autorizar adquisición confirmatoria. Cualquier decisión posterior debe partir de esta evidencia y de sus contadores conservados.

## Identidades verificadas

| Entrada | SHA-256 |
|---|---|
| Manifiesto piloto | `912795ac2195bdfcdd89f0b637149798e97a1fd7d7f45072f008b2ad560bfdc0` |
| PlanHash | `097dd358126f2b4c2db5f97b0e4d1773d7eb6783598af3e1abd73c7e718a2e1a` |
| Hash conjunto de fuentes | `b1f2ca983ba72fdcdf5a125a7df13bfd6449a79a76527c066e99063ca8996263` |
| Snapshot terminal original de `resource-ledger.json` | `1731b8f485d2b9f4433322240963fa14e8815c6d9f30e3f69182225a60527f3f` |
| `pilot-outcome.json` | `79ebeadee9c724c4c2d2f23c230f06dc9e12a30aca1dfd98ef64ad18dec57703` |
| `calibration.json` | `4f72b8e7b7689f833b77607e2e4b751ff688f38b93de4d91879953ed044a7388` |
| `readiness.json` | `fffdb2e78e574d7a9f7bd730a78df8d9825e5ed9a7de3a06b2f0df9e335ef4f6` |
| `pilot-report.log` | `2904f865168db1b5323aeaae74167ea13da831a186f82dbce19538a2e3abb949` |

El hash del outcome no cambió. El hash del snapshot original coincide con su copia preservada; el ledger vivo siguió creciendo por las operaciones concurrentes del supervisor y no se presenta como un archivo inmutable.
