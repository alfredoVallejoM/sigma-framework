# Sigma — propiedades matemáticas y límites de seguridad

**Borrador S1:** consolidación para revisión; no auditoría criptográfica ni resultado de adquisición. Autoridad de planificación: ../docs/SIGMA-PAPER-PLAN.md. Construcción: SIGMA.md.

## M1. Codificación
Para cada tipo y esquema cerrado, lengths, magic, tags/orden, discriminadores y parsing estricto permiten recuperar la tupla de campos de un record aceptado. La prueba por tipos y el contrato de colocación deben revisarse: se decodifica plan, se recuperan campos por orden y longitud y base restante; encodings distintos no pueden representar el mismo objeto aceptado. Esto no implica inyectividad de la función hash. Tests de referencia, propiedades y parsers negativos verifican la implementación.

## M2. Historia causal
Fijados C,P, H0 depende sólo de ellos. H_(i+1)=G(C,P,i,H_i,S_i). Inductivamente H_i=Phi(C,P,S0,...,S_(i-1)); S_i no es argumento de H_i en el paso de índice i. Es dependencia funcional del prefijo, no recuperabilidad ni inyectividad criptográfica del prefijo.

## M3. Separación de frames
Para C, suite e índice fijados y frames canónicos válidos, si P,H o S difieren, el plan y/o body decodificado difiere; por inyectividad de placed y transcript, Q != Q'. En particular mismo S y H distinto da consulta distinta. Incluso mismo plan no elimina H explícito. No implica outputs siempre distintos. Deep usa frames de rama que incluyen posición, algoritmo y frame completo; DeepVector usa vector completo.

## M4. Coalescencia
Fijados C,P,i, si (H_i,S_i)=(H'_i,S'_i), ambos successors deterministas coinciden; inducción en transiciones posteriores. Igualdad sólo de S_i no obliga a igualdad del siguiente frame. Si P distinto no llamar igualdad del par una coalescencia de todas las condiciones. La representación pública no contiene todo el estado dinámico.

## M5. Persistencia bajo modelo ideal
Para dos nuevas consultas distintas a una función aleatoria escalar de n bits, condicionadas al historial previo y a sus entradas antes de responder, la probabilidad de igualdad de respuestas es 2^-n. Para historia ideal de h bits existe argumento análogo; no multiplicar probabilidades de primitivas concretas sin independencia demostrada. Un control de estado oculto de igual capacidad puede tener comportamiento similar; T caracteriza la diferencia, no se presupone superioridad de Sigma.

## M6. Ventanas y pérdida de separación
W=(S_t,...,S_(t+k-1)). En un modelo escalar con una secuencia de pares de consultas (incluido el par generador de S_t) elegidos antes de las respuestas de cada paso, definir Good_j: nuevas y distintas respecto al historial hasta ese paso, y Match_j: igualdad de las dos respuestas de ese paso. Condicionada al pasado y a consultas Good_j, la probabilidad de Match_j es <=2^-n. Definir Match^(k)=intersección de Match_j y Good^(k)=intersección de Good_j, para j=1,...,k. Por inducción sobre el evento conjunto de todos los Match_j y Good_j, P[Match^(k) y Good^(k)] <=2^(-kn). Por unión, P[Match^(k)] <=2^(-kn)+P[unión de not Good_j], añadiendo término de desviación de modelo cuando se justifique. La afirmación de modelo requiere controlar cualquier intercalación/adaptación de consultas; no reemplazarla por P[Match|Good futuro]=2^(-kn) sin prueba. Distinguir SameP/DiffP, colisión histórica, join antes de t, BadFresh, BadEnc, BadFold y BadInst. No deducir fuerza concreta k*n de una ventana. En el modelo reducido, añadir estado o encabezado refina las clases y nunca aumenta sus pares coincidentes; cuantificar magnitud y comparar salida directa de igual longitud.

## M7. Composición y fold
Igualdad de vector ordenado implica igualdad de cada componente; las ramas de DeepVector consumen vector previo completo. Para contexto C e índice fijados, el fold determinista es función del vector ordenado: no separa entradas iguales y puede unir clases adicionales. Su entrada real es el frame completo, que también contiene C e índice; la afirmación no compara folds con metadata distinta. Comparar WideFold de igual anchura para aislar efecto dimensional. Una reducción a componente requiere formular propiedad concreta, dominio y adversario; no sumar anchuras ni asumir independencia de SHA3/SHAKE.

## M8. Ancla y digest
Para mensajes distintos bajo mismo C, igualdad de digest canónico implica mismo contexto, header, ancla y ventana; por igualdad de anclas ordenadas se obtienen coincidencias de cada A_j sobre transcripts canónicos de M y M' distintos. Es reducción de colisión, no de preimagen ni garantía aditiva; binding interno J no está publicado. En segunda preimagen del digest se debe igualar header y distinguir P igual/diferente; coincidencia de ventana reducida no es colisión del digest completo. Comparar ancla sola, ancla+ventana y ancla+XOF.

## M9. Adaptividad
En rechazo ideal sobre espacio de 2^(8n), aceptar x<limit múltiplo de w y reducir módulo w genera w valores equiprobables. La uniformidad ideal sobre 93 pares no prueba uniformidad de fuente concreta ni impide buscar entre bindings. El coste r=t+k-1 varía. A mide preparación, selección y trayectoria, no claims PoW/KDF.

## M10. Equivalencia de ejecución
Una fuente conforme entrega los mismos bytes y un backend conforme devuelve exactamente las ramas ordenadas de sus frames. Por determinismo de preparación, init y transición, todos los estados y digest coinciden. La prueba requiere contratos de snapshot/validación y no afirma que cualquier implementación sea conforme. Conformidad y referencia independiente son evidencia de software, no prueba de seguridad criptográfica.

## Juegos y límites
Separar collision/preimage/second-preimage de digest, window-match, visible crossing, full-state collision, history collision y conformidad. Especificar distribución, dominio, queries, preparación, tiempo, memoria, procesamiento previo y censura. Los experimentos reducidos usan funciones truncadas y enumeraciones finitas; no representan búsquedas adaptativas de producción ni prueban ausencia de ataques. No seguridad numérica, entropy amplification, independencia de primitivas, constant-time, memory-hardness, VDF/PoSW o cheap verification. Completar revisión formal y bibliografía primaria en S1/S4. Fuente histórica de argumentos: specification/security-analysis-v3-r13.md en base ca21474ec911922d5297ab68aade67c67fde85cd, mantenida como provenance; el presente texto corrige la formulación de freshness y distingue las conclusiones de modelo.
