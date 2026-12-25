# Revalidación pública contra native7

Los productores C11, RAII C++17 y cgo se reconstruyeron desde copias congeladas
de sus fuentes, bajo la guardia compartida de 1.999.998.976 bytes efectivos,
swap cero y un trabajo de compilación. Se preservaron la biblioteca y el worker
del mismo bundle native7 junto a los ejecutables. No se modificó core/FFI.

| Cliente | Casos core/rutas | Valores públicos comparados | Negativos originales adicionales |
|---|---:|---:|---:|
| C | 1.096 | 48.744 | Fuera de este replay C de corpus positivo/rutas |
| C++ | 384 | 45.184 | 48 |
| Go | 384 | 45.184 | 48 |

El corpus y sus expectativas son los originales autenticados. El motor sólo
recibe contexto, mensaje, evidencia y ruta; no recibe salidas esperadas.
Los 236 comandos suplementarios de wrappers pasan, incluidos 126 veredictos
de contrato por cliente, codecs admitidos, evidencia recíproca, fuentes y
backends, ownership, errores, callbacks, cuotas, cancelación y uso concurrente
permitido de objetos inmutables. Se repitieron además seis errores I/O reales
con contexto correcto, evidencia original coincidente y fuente ausente.
En total se preservan 2.106 comandos de productores con stdout/stderr completos
antes del parseo/comparación. El comparador conserva diagnóstico del primer
desacuerdo; esta ejecución no tuvo divergencias.

Go oficial pasa dos tests y los tres subtests KAT; los seis tests stdlib del
transporte C/wrappers también pasan. La compilación utiliza los flags estrictos
y toolchains identificados en el recibo de build. No se ejecutó una nueva
campaña de sanitizers; sus pruebas históricas conservan su propio alcance.

La evidencia inmutable queda en
`.sigma-runtime/rust/artifacts/public-clients-native7-20261225-1/` del repositorio
compartido: 18 fuentes/herramientas, manifest de 111 fuentes productivas,
biblioteca/worker, tres productores, builds, tests y recibos separados de
`c-run`, `wrappers-run` y `extra-io`. Las identidades se mantienen antes/después
de construcción y ejecución. El recibo agregado está también en
`public-native7-validation.json`.

Es conformidad funcional del autor contra un bundle de desarrollo con árbol
sucio declarado, pendiente de revisión raíz. No contiene medición de
rendimiento ni acredita aceptación formal. Los bundles y recibos previos
permanecen separados y no se atribuyen al candidato nuevo.
