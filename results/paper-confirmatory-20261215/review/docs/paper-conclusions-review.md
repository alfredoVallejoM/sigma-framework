# Revisión de conclusiones de la campaña

Revisión del 16 de diciembre de 2026. Alcance: contrastar las conclusiones con
las observaciones conservadas, revisar su interpretación y distinguir la
adquisición terminada del cierre editorial y de la librería. No se adquirieron
observaciones nuevas durante esta revisión.

## Dictamen

La campaña terminó con **4153 de 4153 bloques válidos**, sin identidades ausentes,
inesperadas o duplicadas ni incidencias de análisis. La recomputación independiente
coincide con los nueve contrastes primarios y sus ajustes de Holm. No se encontró
un defecto numérico en esos contrastes.

Los datos apoyan los criterios declarados sobre separación en modelos reducidos,
acoplamiento por intervención y equivalencia de medias de difusión. También
contienen resultados desfavorables que deben figurar en las conclusiones:
las ventanas no ofrecen una ventaja general frente a XOF, las construcciones
Sigma medidas cuestan más que las primitivas de referencia y ningún modo paralelo
medido acelera el serial en este equipo.

Esto permite cerrar la revisión de los resultados primarios. **No acredita
seguridad criptográfica de producción ni completa S4**: el manuscrito conserva
secciones anteriores a la adquisición y falta integrar y revisar el artículo
final, sus figuras y la documentación de distribución.

## Cobertura y procedencia

| Batería | Bloques válidos |
| --- | ---: |
| C | 153 |
| T | 80 |
| W | 40 |
| D | 780 |
| A | 400 |
| P | 2700 |
| Total | 4153 |

Hay 4149 bloques con estado `completed` y cuatro `censored`. Los cuatro pertenecen
a A2 y representan búsquedas sin éxito hasta el horizonte fijado de 40 candidatos;
son observaciones censuradas válidas. A2 obtuvo 39/40 éxitos en Sigma-Wide,
39/40 en Sigma-Deep y 38/40 en Sigma-DeepVector. No se eliminaron esos casos ni se
convirtieron en éxitos. El piloto de 301 bloques queda separado del confirmatorio;
los datos históricos de otra fuente tampoco se incorporan como observaciones nuevas.

Las observaciones corresponden al commit científico
`8736a6face6b9d7b00d76b27c964364332cbd4af`, hash de las 72 fuentes
`0e8e3e7af7a6799502d07beaf79b7bc8269b1af35ddfd3b1dec3f9566bf54b53`.
El manifiesto confirmatorio es
`9f8137375b1ddeab07ff8df05a8fcda3c7d59fe0e4a8358b830c7cf0d93dfea5`.
El recibo [conclusions-review.json](paper-evidence/conclusions-review.json)
vincula los resultados, los controles independientes y sus archivos de evidencia
mediante SHA-256. Las fuentes científicas y el informe sellado permanecen intactos.

## Los nueve contrastes primarios

Se mantiene la familia completa de nueve contrastes, sin selección posterior de
casos favorables. H1–H6 usan 40 unidades independientes por contraste. Cada uno
observa 40 unidades favorables; su p exacta unilateral es `2^-40` y el intervalo
binomial bilateral de Clopper–Pearson del 95 % para la probabilidad del criterio
es aproximadamente `[0,911903; 1]`, bajo el modelo de muestreo declarado.

| Contraste | Criterio y resultado | p ajustada de Holm |
| --- | --- | ---: |
| H1 | T1, n=h=8: colisiones visibles con historia como máximo la mitad del control BindingOnly; 40/40 | 8,18545 × 10⁻¹² |
| H2 | T1: recuentos con historia y memoria oculta dentro de un factor dos en cada contexto; 40/40 | 8,18545 × 10⁻¹² |
| H3 | W con binding fijo, n=h=8, k=2: colisiones de la ventana con historia como máximo la mitad de BindingOnly; 40/40 | 8,18545 × 10⁻¹² |
| H4 | W con ancla derivada, n=4, k=2: colisiones de ancla más ventana como máximo la mitad de las del ancla sola; 40/40 | 8,18545 × 10⁻¹² |
| H5 | W con ancla derivada, n=4, k=3: colisiones estrictamente menores que dos veces las de ancla más XOF12; 40/40 | 8,18545 × 10⁻¹² |
| H6 | D3: proporción media de cambios fuera de la diagonal superior a 0,25 en cada estado base; 40/40 | 8,18545 × 10⁻¹² |
| H7 | D1, Sigma-Wide frente a SHAKE256-512: diferencia media −0,330 bits; 400 pares | 4,99100 × 10⁻⁶ |
| H8 | D1, Sigma-Deep frente a SHAKE256-512: diferencia media −0,940 bits; 400 pares | 7,42052 × 10⁻⁵ |
| H9 | D1, Sigma-DeepVector frente a SHAKE256-512: diferencia media +0,415 bits; 400 pares | 1,14813 × 10⁻⁵ |

H7–H9 rechazan la no equivalencia de la **media** dentro del margen abierto
de ±4 bits mediante TOST pareado Student-t, en mensajes uniformes de 128 bytes y
proyecciones de 512 bits. El resultado depende de los supuestos de ese modelo.
No demuestra igualdad de distribuciones, independencia de bits ni equivalencia
de seguridad. H2 comprueba consistencia dentro de un factor dos; tampoco es una
prueba general de equivalencia entre construcciones.

## Efectos y controles que condicionan la conclusión

**Separación de trayectorias.** En T1 con n=h=8, la probabilidad media de colisión
visible es 1 en BindingOnly, 0,00383655 en HiddenState y 0,00397901 en
HistoryFeedback. La historia separa trayectorias frente al control que las hace
coincidir, pero estos datos no establecen una ventaja sobre memoria oculta
genérica. Son intervenciones en estados de modelos reducidos; no se presupone que
todos sean alcanzables desde mensajes ordinarios de las suites completas.

**Ventanas frente a XOF.** En el control de binding fijo y salidas de 16 bits,
la probabilidad media exacta de colisión es 0,00395347 para HistoryFeedback
(n=8, k=2), 0,0709265 para HistoryFeedback (n=4, k=4) y 0,0000153072 para
DirectXOF16. En esos controles, las ventanas presentan muchas más colisiones.
Una ventana más larga no puede separar estados completos que ya han coalescido.

En el control con ancla compartida, ancla más ventana (n=4, k=3) tiene media
0,0000166546 frente a 0,0000154593 de ancla más XOF12, con 16 bits totales en ambos
casos. La ventana presenta **más colisiones en 31/40 contextos**, iguales en uno
y menos en ocho. La media de los cocientes por contexto es 1,08321
(rango 0,81343–1,37288). H5 resulta favorable porque su criterio es `<2×`,
no porque exija superar a XOF. La media de cocientes y el cociente de medias son
estimandos distintos. No se extrapolan estas colisiones de dominio reducido a la
resistencia a colisiones de las suites completas.

**Dependencia estructural.** D3 observa una media fuera de la diagonal de
255,535 bits cambiados de 512, proporción 0,499093, en VectorCoupled; en
ComponentOnly es cero por construcción. Esto acredita acoplamiento bajo las
intervenciones medidas. No acredita independencia entre primitivas ni permite
sumar bits de seguridad. D4 compara retención de información y plegado; no cambia
esa limitación.

**Coste y paralelismo.** En P1, con entradas de 1 MiB y 20 bloques por celda:

| Construcción | Tiempo medio (ms) | Intervalo descriptivo del 95 % (ms) |
| --- | ---: | ---: |
| Sigma-Wide | 39,578 | 37,989–41,130 |
| Sigma-Deep | 49,348 | 45,113–53,622 |
| Sigma-DeepVector | 64,377 | 60,095–68,627 |
| SHA-512 | 1,464 | 1,450–1,484 |
| SHAKE256-512 | 2,713 | 2,677–2,758 |

Son tiempos de las implementaciones y el equipo observados; sus estructuras y
salidas difieren y la tabla no presupone igual seguridad. En P8, todas las celdas
paralelas tienen aceleración menor que uno frente a su serial emparejado:
aproximadamente 0,749–0,876× con hilos y 0,103–0,292× con procesos, con los
intervalos descriptivos del 95 % íntegramente por debajo de uno. No se obtuvo
aceleración en los tamaños y modos ensayados. No se generaliza a otro hardware.

El coste adicional no se explica sólo por emitir más bytes: en P2, a 1 MiB,
SHAKE256 con longitud de ventana equiparada cuesta aproximadamente
0,0416–0,0676 veces el Sigma correspondiente. En P3, el control
IteratedHash-Time usa la calibración congelada del piloto, pero sus cocientes
observados de tiempo frente a Sigma son 0,607–0,707; no es una comparación de
tiempos exactamente iguales. Estos cocientes son descriptivos de los bloques
emparejados.

La comprobación sólo estructural de P7 cuesta aproximadamente 0,00262–0,00425
veces generar Sigma a 1 MiB, mientras que la verificación completa cuesta
aproximadamente una generación. La primera omite recomputar la fuente: ese ahorro
no debe presentarse como verificación completa del mensaje y del digest.

**Conformidad, censura y ausencia de exposición.** T1 contabiliza 102 vectores de
referencia, 814 rutas, 48 casos negativos y 12288 mutaciones. Son comprobaciones
de conformidad, no pruebas de resistencia criptográfica. Entre las mutaciones,
777 seguían siendo parseables y satisfacían su contrato; no se afirma que todas
debieran rechazarse. Los costes de búsqueda
de A2 deben acompañarse de su censura. Además, cobertura de bloques completa no
implica que todos los cocientes condicionales estén disponibles: en F2,
HistoryFeedback derivado con n=8 sólo dispone de 12 y 10 contextos con denominador
en los cruces de los pasos 1 y 2; 28 y 30 quedan sin ese estimando. Un cero observado
o un intervalo bootstrap `[0,0]` no prueba imposibilidad. Los intervalos bootstrap
ordinarios son descriptivos y puntuales; el ajuste familiar declarado corresponde
a H1–H9.

## Verificaciones realizadas

La revisión se dividió entre tres revisores: recomputación estadística, auditoría
de evidencia y revisión de las afirmaciones del artículo. La primera vuelve a
contar desde arrays y endpoints conservados, usando predicados enteros y cálculos
de binomial exacta, Student-t y Holm independientes del selector del informe.
Incluye 520 identidades de registros, 120 recuentos T1, 160 W, 80 matrices D3,
2000 distancias Hamming D1, 2400 vínculos de endpoints al estado público y 40
dependencias D3 con D1. Comparte únicamente la decodificación del formato del runner.

La auditoría de evidencia verifica los 52 artefactos declarados, las 72 fuentes,
los vínculos de los 4153 registros con sus recibos, resúmenes y leases, muestras de
las baterías y la custodia en dos dispositivos. El directorio tiene 55 archivos:
los 52 del mapa más `runner-report.json`, `evidence-index.json` y
`execution-policy.json`. Esa diferencia no es una pérdida de cobertura.

Se conservaron dos intentos preliminares del helper de auditoría y sus correcciones:
D3 hereda la semilla de su D1 de origen, y el ledger conserva un campo histórico
adicional de bloqueo. Los predicados iniciales del revisor no contemplaban esos
contratos. Se corrigió el helper, sin cambiar observaciones ni fuentes científicas.

Se regeneró F3 desde los resúmenes persistidos, sin repetir adquisición ni
bootstrap: SVG, PDF y PNG coinciden byte a byte con los originales. Se inspeccionaron
visualmente F3 y F5; esto no equivale a una revisión visual completa de las siete
figuras. Quedan problemas de densidad de etiquetas que resolver para el artículo.

## Recursos y cierre pendiente

El cierre quedó registrado el 15 de diciembre de 2026 a las **21:48:16 de Madrid**.
El ledger registra aproximadamente 658,47 minutos CPU acumulados, incluidos pilotos
de distintas fuentes, validaciones de ingeniería, supervisión/custodia e informe;
no son CPU exclusiva de adquisición confirmatoria. Registra 25,62 horas de reloj
desde el inicio original, con pausas y recuperación, no latencia de un benchmark.
El último control de uso del ledger contabiliza 822010106 bytes retenidos y cero
bytes de scratch. El usuario había sustituido expresamente los topes de CPU
y reloj por ejecución sin límites temporales; se conservaron los cuatro
trabajadores y los controles de disco e integridad. **No se declara cumplido el
presupuesto temporal original**. STAT histórico no se reanudó.

| Hallazgo de revisión | Disposición |
| --- | --- |
| El manuscrito sigue diciendo que no hay datos y mantiene resultados y conclusión pendientes | Abierto para S4: integrar esta revisión en resumen, métodos, resultados, discusión y conclusión, sin anticipar el pase editorial |
| H2 podría leerse como equivalencia, H5 como superioridad frente a XOF y TOST como equivalencia criptográfica | Interpretaciones corregidas y delimitadas en esta revisión; trasladarlas al artículo |
| La cobertura completa podría ocultar censura o cocientes sin exposición | Casos y denominadores explicitados arriba; conservarlos en tablas y pies |
| El presupuesto histórico podría confundirse con la política efectiva | Ambos se mantienen separados; no se reclama el pase del contrato original |
| Legibilidad de figuras, desarrollo y revisión de M1–M10, concordancia de README/SECURITY/distribución y revisión manual final | Pendientes de S4; no se marca el checklist como completado |

No se ejecutaron nuevas campañas ni se repitió la batería de ingeniería para una
revisión documental. No se realizó una auditoría criptográfica externa, una
comprobación nueva de originalidad bibliográfica ni una publicación. La revisión
respalda las afirmaciones acotadas anteriores y deja trazadas las tareas restantes.
