# Ejecución científica automática autorizada por el usuario

El 14 de diciembre de 2026 el usuario ordenó ejecutar las campañas científicas
en automático y afirmó expresamente la precedencia de su instrucción sobre el
plan de GitHub. Esta instrucción sustituye la propuesta de transferir 30 minutos
de W al piloto. Esa transferencia no se aprobó ni se aplicó.

La ejecución conserva el máximo acumulado de 480 minutos CPU, las cuatro horas
de reloj desde el inicio original, cuatro trabajadores y los límites de 2 GiB
para evidencia y scratch. El plazo original termina el 15 de diciembre de 2026
a las 00:10:58 en Europe/Madrid. Los consumos anteriores siguen contabilizados.
Los antiguos importes por fase se conservan como objetivos de planificación;
la autorización permite compartir el techo global sin reducir el límite de W.

La autorización queda dentro del mismo ledger, con su hash, los límites previos,
la fuente revisada y las semillas preseleccionadas. El piloto de la versión nueva
usa una identidad distinta; las 301 observaciones del piloto anterior conservan
sus archivos, recibos, tiempos e identidad. No se incorporan como observaciones
de la implementación nueva. STAT continúa retenido.

El flujo automático prepara la identidad, completa el piloto y su calibración,
ejecuta las seis baterías de los 4153 bloques y genera el informe. La decisión
del usuario permite continuar aunque la proyección conservadora no cumpla los
antiguos objetivos operativos. Su resultado y sus infracciones se conservan;
no se convierten en un PASS. Los límites globales reales siguen deteniendo la
ejecución y preservando un resultado parcial si se alcanzan.

Las comprobaciones de fuentes, entorno, semillas, integridad, dependencias y
cobertura exacta siguen siendo obligatorias. La adquisición completa y las
conclusiones científicas sólo pueden declararse después de inspeccionar los
registros y resultados reales. La autorización no modifica algoritmos, muestras,
estimadores ni hipótesis, ni autoriza publicar o fusionar la rama.

## Ejecución sin agente

`python -m experiments.automatic` encadena las etapas sin llamadas a modelos ni
dependencia del chat. Recibe el workspace existente, el directorio de estado,
el gate, la revisión, la autorización y dos destinos de custodia. El bloqueo
exclusivo evita que dos lanzadores midan simultáneamente. No reinicia intentos
científicos fallidos ni cambia las semillas.

La instancia local se ejecuta como `sigma-paper-automatic-20261214.service` en
el gestor de servicios del usuario. Cerrar Codex no detiene ese servicio.
El equipo debe seguir encendido y la sesión del usuario debe permanecer activa;
no se instala arranque automático después de reiniciar o cerrar esa sesión.

```bash
systemctl --user status sigma-paper-automatic-20261214.service
cat /tmp/sigma-recovery-runtime-20261214/automatic-campaign-progress.json
tail -n 40 /tmp/sigma-paper-automatic-execution.log
```

Para detenerlo conservando lo adquirido:

```bash
systemctl --user stop sigma-paper-automatic-20261214.service
```

El estado distingue ejecución, finalización completa y parada con motivo. Los
errores y los límites alcanzados no se convierten en resultados científicos
negativos. La custodia guarda los registros y el log del informe en dos discos;
el lanzador comprueba el límite global al terminar la custodia antes de declarar
completada la ejecución.
