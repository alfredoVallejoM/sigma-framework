# RUST-2.4 · Digest, evidencia explícita y verificaciones

El origen es `sigma/outputs/digest.py` de la base `db8d3848`. El destino es
`crates/sigma-core/src/outputs/{digest,evidence,verify}.rs`. Los resultados del
evaluador tienen constructores privados; los objetos wire tienen constructores
validados y getters inmutables. La lectura no necesita una fuente de mensajes.

`Digest` verifica perfil, suite, firma de longitud ligada al contexto, igualdad de
parámetros y anchura de cada estado. `ExplicitAuditEvidence` usa el identificador
de evidencia separado, exige igualdad del binding con la cabecera y comprueba
los parámetros derivados. Ambos serializan exactamente los registros originales.

`verify_structure` devuelve una inspección cuyo indicador de relación con el
mensaje permanece falso. `verify_prepared` compara el wire completo mediante
`subtle`, dependencia ya usada por los proveedores. La verificación completa
exige un contexto esperado y devuelve falso antes de consultar la fuente si
difiere. Los errores de I/O, cancelación, cambio de fuente y cuotas se propagan;
no se convierten en discrepancias del mensaje. La verificación explícita compara
también el binding persistente completo.

`conformance/generate_outputs.py` captura los argumentos exactos de los 48 casos
originales de `experiments/conformity.py::negative_cases`, sin reescribir sus
recetas. El Python instalado aislado es el único motor de referencia. El corpus
`negative-fixtures` conserva 36 rechazos de sintaxis y 12 de verificación, además
de tres positivos explícitos. Su manifiesto liga fuente, generador y corpus base.

`conformance/generate_explicit.py` añade un corpus separado de 42 rechazos propios
del contenedor explícito, congelados contra el mismo Python: discriminadores,
estructura, digest anidado y binding incompatible. No cambia los 48 originales.
Las pruebas nativas cubren además mensaje erróneo, contexto centinela sin I/O,
cancelación y errores de lectura en ambos verificadores.

La revisión independiente identificó que los parsers convertían errores de cuota
en errores de documento. El arreglo traduce sólo fallos de validación de campos.
Una regresión reproduce cuotas insuficientes al comenzar el digest y después de
decodificarlo dentro del envelope. El acta conserva el hallazgo y su seguimiento.

Los cuatro tests de `tests/outputs.rs` pasan en debug; los comandos y resultados
están en `evidence/rust2-outputs-2.log`. La aceptación de fase requiere también
el lote optimizado, el cliente diferencial completo y los dictámenes enlazados.
