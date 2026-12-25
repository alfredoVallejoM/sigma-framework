Revisión independiente del puente privado de fuentes Python (2026-12-25)

El revisor no implementó `python_bridge/source_state.rs`. Se cotejaron los
préstamos, cursores y cierres con los contratos originales de fuentes y con los
adaptadores Python que invocan el puente. No se encontró otro defecto bloqueante
en los dos `unsafe` que extienden el préstamo del cursor, bajo la exclusión que
debe garantizar el binding Python.

`Rc<SourceOwner>` mantiene estable la dirección del `NativeSource`. El `Ref`
retenido impide moverlo o mutarlo mientras existe el iterador. Tanto `stop` como
`Drop` liberan primero el iterador, después el `Ref` y finalmente el `Rc`; una
construcción fallida también destruye su préstamo antes de la referencia fuerte
local. El registro del padre contiene `Weak`, elimina entradas muertas al crear
cursores y no forma ciclos fuertes. El cierre del padre detiene los cursores
antes de cerrar archivos o spools. Un cursor conserva una referencia fuerte y
responde `STATE` si el padre se ha cerrado. Cada respuesta copia el chunk antes
de devolverlo, por lo que Python nunca recibe un préstamo a un buffer mutable.

Los outputs se inicializan antes del trabajo que puede fallar. Los callbacks de
spooling son préstamos síncronos; un status no OK o `written > capacity` se
clasifica como `CALLBACK`. Los snapshots son propietarios independientes. La
evaluación mantiene un préstamo compartido hasta terminar el resultado, y las
mutaciones rechazan el préstamo de un cursor activo mediante `try_borrow_mut`.
No se ejecutó una carrera Rust deliberada para comprobar estas propiedades.

OPEN: `ctypes.CDLL` libera el GIL, pero el antiguo `Owner._active` sólo contaba
llamadas y no rechazaba simultaneidad. Dos llamadas podían tocar los mismos
contadores no atómicos de `Rc`/`RefCell`. El finalizador de un cursor tampoco
protegía a su padre. La reproducción inicial usa funciones simuladas y barreras,
sin desreferenciar punteros Rust.

FIXED por el revisor, con autorización del agente raíz: los leases Python se
reservan de forma atómica; fuente, cursor, hasher, primitiva y transcript
rechazan simultaneidad y reentrada. Contextos, resultados, cancelación y
snapshots de opciones pueden compartirse. Los setters de opciones conservan
exclusión. Los observers sólo permiten reentrada en el mismo hilo. Las
dependencias retenidas participan en la misma reserva y los finalizadores se
aplazan hasta que acaba la operación que las usa. La coordinación admite GC
reentrante y nunca mantiene el bloqueo mientras ejecuta `free` nativo.

El agente de memoria corrigió además la adopción: `create` y las respuestas
opcionales del cursor adoptan el owner antes de liberar el lease del padre. Un
deleter preparado antes de C cubre `MemoryError`, incluso si `Owner` ya había
registrado su finalizador, y sólo libera la publicación una vez.

Trece tests simulados ejercitan el código real de leases extraído por AST;
incluyen barreras, reentrada, opciones compartidas, finalizadores, ciclos, GC
dentro de coordinación, adopción, fallos parciales y restauración del contexto
de excepciones de callbacks. El log y las huellas están en los recibos de esta
entrega. Estos tests no acreditan todavía la futura integración de observación
ni el paquete Python instalado; el agente raíz verifica de forma independiente
el cambio de leases y ejecuta los lotes nativos coordinados.
