# Estado actual de Sigma Framework

Corte: **2026-12-14 14:50:48 Europe/Madrid** (13:50:48 UTC). Rama: `r15-local-closure`.

Este documento reemplaza como estado operativo los cortes anteriores del 12 de diciembre. El proyecto **no está cerrado** y **no se declara PASS global de R15**. [Snapshot verificable](checkpoint-20261214/checkpoint.json).

## Código y validación

La rama conserva la implementación del runner y del análisis SIGMA-FINAL, las correcciones de recuperación/identidad y STAT, las regresiones, los métodos congelados y las revisiones/documentación de reproducibilidad. El historial anterior a este checkpoint termina en `29a5a902cf6c420b7cd261b0179b3551e563a2c9`. Las comprobaciones de implementación registradas se conservan en [closure-status.json](closure-status.json); este checkpoint documental no repite pruebas largas ni genera observaciones científicas.

## Ejecución y evidencia

| Parte | Estado en este corte | Pendiente |
|---|---|---|
| F0/F1 | Artefactos históricos preservados; 143.552 registros internos originales auditados | Mantener sus identidades y evidencia |
| F3 | Runner y auditor global terminados: **88.864/88.864**, cero faltantes | Custodia final completa en dos discos y revisión independiente; el último corte independiente custodiado sigue siendo de 50.230 |
| STAT | **116 registros emitidos**, 36 shards con driver cerrado (108 registros); esas cifras todavía no tienen revisión independiente acumulada | El último hito estrictamente revisado y custodiado es **60/1.536**, en 20 shards; no inferir cobertura de toda la matriz |
| F4/F5 | Análisis preliminar y revisiones parciales disponibles | Inferencia combinada del alcance elegido, manuscrito, claims, índice de evidencia, reproducibilidad y revisión final |

**La cola de nuevos lotes STAT está detenida.** Se suspendió únicamente el controlador de despacho (PID 20778, start ticks 2713333, estado `T`). Los 4 trabajadores ya iniciados terminan su shard normalmente. No se suspendieron sus generadores ni baterías. No reanudar automáticamente la cola ni lanzar nueva adquisición; la siguiente decisión queda en manos del usuario. El estado `running` del supervisor histórico no elimina esta retención explícita.

## De dónde salió la estimación de 22 días

El diseño íntegro contiene 24 celdas × 64 flujos × 64 MiB = 1.536 flujos, 96 GiB lógicos. El piloto midió prefijos de 1 MiB y extrapoló: unas 1.663 horas CPU de generación Sigma y 464 horas de NIST como proxy, divididas entre cuatro trabajadores y 24 horas/día: **22,16 días ideales de calendario**. No es duración medida ni un plazo garantizado; omite algunos costes y variaciones. [Mediciones y supuestos originales](checkpoint-20261214/generation-cost-projection.json).

[El plan, §8](FINAL-EXPERIMENT-CAMPAIGN.md#8-f5--entrega-y-cierre-definitivo), permite cerrar la investigación interna con R15 parcial si se entregan resultados, faltantes, causas y límites, sin declarar PASS completo ni validación de seguridad. La decisión sobre el siguiente alcance queda pendiente; este push conserva el estado, no declara un cierre parcial ya completado.

## Qué se publica y cómo continuar

Se publican el código, el historial y estos informes compactos con sus SHA-256 en el snapshot. Los raws, receipts, logs completos, archivos de custodia y entornos voluminosos siguen en HDD/SSD locales fuera de Git; **esta subida no es un respaldo de todos los datos experimentales**. Conservar esos discos y los manifiestos antes de limpiar directorios temporales.

1. Acordar el siguiente alcance con el usuario antes de reactivar la cola.
2. Custodiar y revisar el F3 completo; verificar/preservar el STAT ya emitido sin seleccionar por resultado.
3. Completar análisis y documentos del alcance acordado, con cobertura y límites explícitos.
4. Emitir el veredicto correspondiente después de la revisión final. R16 externo queda abierto.

Los informes anteriores conservan sus cortes históricos. Para el estado de este envío, usar este documento y `checkpoint-20261214/checkpoint.json`.
