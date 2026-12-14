# Decisión pendiente: presupuesto del piloto

Nota histórica: esta propuesta no se aplicó. La instrucción posterior del usuario
autoriza la [ejecución automática](paper-automatic-execution.md) con los límites
globales originales y sin la transferencia de W propuesta aquí. El bloqueo que
se describe a continuación corresponde al estado anterior a esa instrucción.

Esta propuesta **no está aprobada ni aplicada**. La fuente, las semillas, los límites y los contadores originales siguen conservados. S3 permanece bloqueado.

El piloto completó 301 bloques, consumió 1199,146809 segundos de CPU en su snapshot terminal y canceló la prueba de coste de informe. Quedaba menos del margen de parada de un segundo. Una optimización no recupera CPU ya consumida. La revisión de integridad está en `paper-pilot-independent-review.md`; los archivos y sus copias verificadas están inventariados en `paper-pilot-status.json`.

## Mantener el plan vigente

Entregar la biblioteca, la referencia, los ejecutores y estimadores probados, los paquetes y el manuscrito previo a datos. S1 y S2 superados; S3 bloqueado y S4 pendiente de resultados. No ejecutar más piloto ni adquisición confirmatoria. El resultado sería una entrega parcial explícita, sin cierre científico.

## Propuesta de continuación acotada

Reasignar **30 minutos CPU de W al piloto**: piloto 50, W 90; C15, T15, D90, A25, P160 y report35 sin cambios. La suma sigue siendo **480 minutos CPU**. Mantener el límite absoluto original de **240 minutos de reloj**, cuatro trabajadores, los límites de disco y el margen del 25%. Conservar todos los costes e intentos anteriores; ningún contador vuelve a cero.

Las ineficiencias de supervisión y creación repetida de pools se corrigieron en la rama separada `paper/sigma-performance`, con revisión independiente y gate de 689 pruebas y 23 etapas. También se completó el vínculo de fuentes del gate y se corrigió la cota operativa A2 para cubrir hasta dos continuaciones, sin cambiar muestras, estimadores estadísticos, función matemática ni límites. La [revisión de estos cambios](paper-performance-review.md) conserva su evidencia y sus limitaciones; no establece viabilidad ni recupera CPU ya consumida.

Cualquier medición necesaria de la implementación corregida debe quedar separada del piloto original, con identidad de fuente y semillas propias, procedencia explícita y costes añadidos al mismo ledger; no sustituir ni borrar los 301 bloques originales. La semántica de continuación y su identidad requieren implementar y revisar esta enmienda antes de medir.

La adquisición confirmatoria seguiría prohibida hasta completar las mediciones de viabilidad y aprobar una proyección conservadora de **todas** las fases con sus márgenes. Si vuelve a fallar, detener antes de adquirir. La reasignación no garantiza que la campaña quepa: el diagnóstico actual falla varios límites y desconoce el coste completo del informe. No autoriza reutilizar ciencia antigua, relanzar STAT, reducir muestras, ampliar el total de CPU, mover el inicio del reloj ni publicar una release.

La estimación preliminar de W está por debajo de su reserva propuesta, pero procede del proyector original y no sustituye el gate completo. Esta opción requiere decisión explícita porque cambia la asignación por fase y las reglas de identidad de un piloto ya iniciado, aunque conserva el techo global.
