# Preparación de clientes de coste B/C

Los clientes usan la API segura de Rust y el ABI C público, respectivamente.
El contrato común de siete argumentos, región medida y campos está en
`benchmarks/native/protocol.md`. El motor recibe contexto, mensaje y evidencia;
las expectativas permanecen en el controlador exterior.

`observe_hash_bytes` conserva la salida de `hash_bytes`, exige lote 1 y activa
contadores después de dos calentamientos. B expone los contadores compatibles
y físicos reales del crate. C sólo expone los compatibles del ABI público;
sus físicos son `null`. Las operaciones ordinarias dejan ambos campos a
`null`. La fase de observación queda separada de las mediciones ordinarias.

El controlador `tools/rust_native_cost_check.py` prepara tres KAT originales
autenticados y conserva stdout/stderr completos antes de comparar. Comprueba
wire completo, veredictos positivos/negativos, ambas formas incrementales,
backends paralelos aplicables, capacidades de observación y rechazos de
argumentos/wire. El lote normal utiliza dos calentamientos y una operación;
sus métricas se conservan únicamente como validación funcional preliminar.
No constituyen piloto, confirmación ni una conclusión de velocidad.

Cuatro pruebas stdlib del controlador pasan en
`evidence/native-cost-transport-unit-4.log`: claves JSON duplicadas,
capacidades/orden de contadores, conservación del primer desacuerdo y
primer offset de bytes con ambas longitudes. La prueba cubre manifests con
hash simple y con identidad completa `{bytes,sha256}`. Los lotes anteriores
y el fallo intermedio del adaptador de manifest se conservan.

El primer build B y su Clippy pasaron antes de una corrección posterior de
spool productivo. Se preservaron binario, fuentes anteriores a la operación
de observación, logs y manifest de bundle 5 en
`.sigma-runtime/rust/artifacts/native-cost-preliminary-20261225-1/` del
repositorio compartido. Su recibo declara cero ejecuciones, C sin compilar e
identidad compilada sin cierre formal. Ese binario no se reutiliza con una
biblioteca o worker de identidad diferente.

La reconstrucción contra native7 y el preflight real están cerrados en
`.sigma-runtime/rust/artifacts/native-cost-clients-20261225-2/`. Conserva
120 fuentes y herramientas, los dos ejecutables, biblioteca/worker matching,
inputs y recibos de build/runtime. Los 88 comandos (44 por cliente) pasan,
con dos calentamientos y lote 1 por ruta exitosa, sin PATH disponible.
Los contadores compatibles coinciden entre B/C en las tres suites; B expone
16/20/22 filas físicas reales y C declara ausencia. La comparación con los
contadores de Python original pertenece a la fase exterior de observación.
Los 120 archivos siguen idénticos antes/después de construir y ejecutar.

El recibo `native-cost-clients-validation.json` identifica binarios, flags,
logs y alcance. Native7 es un artefacto de desarrollo con árbol sucio
declarado. Este PASS es funcional del autor, pendiente de revisión raíz;
no es aceptación formal, piloto, confirmación ni evidencia de aceleración.
