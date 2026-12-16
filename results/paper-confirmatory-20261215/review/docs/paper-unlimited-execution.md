# Campaña reanudada sin límites temporales

El 15 de diciembre de 2026 el usuario ordenó ejecutar la campaña sin límite de
 tiempo y dejarla corriendo. Esta orden sustituye los topes de reloj y CPU,
 incluidos los de cada fase, del driver P y del servicio del sistema.

`operations/paper_unlimited.py` carga las fuentes científicas inmutables de
`/tmp/sigma-paper-automatic-work` (`8736a6f`). Conserva el piloto completo,
los 768 bloques confirmatorios iniciales, las semillas, la calibración, los
manifiestos, el inicio y todos los consumos. La nueva política de ejecución se
registra separadamente, con su autorización y el hash del controlador. Los
comandos canónicos conservan su identidad y cada nuevo intento registra también
el comando real y la política aplicada. El informe declara los límites
históricos y la política efectiva sin topes temporales antes de sellar su hash.

Continúan las comprobaciones de integridad, exclusión, cuatro trabajadores y
los límites de disco. STAT sigue detenido. Los errores no provocan reintentos
científicos ni cambios de semillas. No se repite el piloto.

```bash
systemctl --user status sigma-paper-unlimited-20261215.service
cat /tmp/sigma-recovery-runtime-20261214/automatic-campaign-progress.json
tail -n 30 /tmp/sigma-paper-unlimited-execution.log
```

La campaña no depende de Codex. El equipo y la sesión deben permanecer activos.
No se instala reinicio automático después de un fallo ni del sistema operativo.
Las pruebas del controlador son independientes de las observaciones científicas.

## Resultado de la ejecución

El servicio terminó correctamente el 15 de diciembre de 2026 a las 21:48:16 de
Madrid: 4153/4153 bloques confirmatorios válidos, incluidos cuatro casos censurados
de A2, con informe y custodia final en dos dispositivos. Ya no hay una campaña
activa en ese servicio. La [revisión de conclusiones](paper-conclusions-review.md)
del 16 de diciembre documenta los resultados favorables, los controles negativos,
el coste observado y el cierre editorial pendiente. La finalización de la
adquisición no declara completado S4 ni cumplidos los topes temporales históricos.
