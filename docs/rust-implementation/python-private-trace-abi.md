# Auditoría privada de trazas guardadas

La fábrica original prohíbe crear o reemplazar una Evaluation, pero `_validate`
audita también copias creadas expresamente con `object.__new__`. Los callers
originales son los tres métodos `_validate`, `_validate_common`,
`_validate_wide`, `_validate_deep` y `tests/unit/test_trace_validation.py`.
Las fábricas normales no repiten esta auditoría. La ABI pública de 43 funciones
no cambia; `sigma_v1_validate_trace` mantiene su requisito de procedencia.

```c
typedef struct { const uint8_t *data; size_t length; } BytesArg;
typedef struct { const BytesArg *values; size_t count; } BranchGroupArg;
typedef struct {
    BytesArg context;
    BytesArg binding;
    BytesArg source_sha256;
    BytesArg parameters;
    BytesArg init_layout;
    BytesArg header;
    BytesArg window;
    const BytesArg *round_layouts; size_t round_layout_count;
    const BytesArg *histories; size_t history_count;
    const BytesArg *states; size_t state_count;
    const BranchGroupArg *branches; size_t branch_count;
} TraceSnapshotArg;
int32_t sigma_py_v1_trace_audit(uint16_t profile, const TraceSnapshotArg *value);
```

El layout es C, con alineación/padding nativo. Profile cero pide sólo
`_validate_common`; `0x0301`, `0x0302` y `0x0303` piden la auditoría completa
Wide/Deep/DeepVector respectivamente y exigen el perfil correspondiente del
contexto. No se convierte ningún puntero en escalar ni se crea un registro
global. No hay outputs, callbacks, archivos ni consumo de mensaje.

Los siete BytesArg iniciales contienen los wires canónicos de cada tipo,
excepto source_sha256 que contiene sus 32 bytes operativos. Las tres primeras
arrays contienen wires HistoryLayoutPlan, wires HistoryCommitment y estados
bytes, respectivamente. Cada grupo final contiene sus branch bytes en orden.
Todos los descriptores y payloads son préstamos inmutables inicializados,
estables durante la llamada. NULL/0 representa una array o blob vacío. Las
comprobaciones de rango/alineación y reserva preceden el uso de cada array;
no se impone el límite de entradas del transporte puro a este transporte.

El binding conserva en Python los errores originales de tipo para Context y
PreparedBinding y las fábricas siguen cerradas. Después empaqueta los campos
actuales; no consulta un owner nativo escondido ni confía en un objeto antiguo
para comprobar una copia alterada. `_values.fresh_encode` reconstruye
recursivamente sólo los metadatos de tipos1…15 desde sus campos visibles a
través de los constructores Rust, sin leer ni modificar `_native_wire`.
Así una alteración explícita de un valor ya cacheado también se audita; las
consultas regulares conservan su cache. Ninguno de esos constructores ejecuta
una primitiva, comprobado por el ledger físico y compatible. El núcleo
descodifica los valores y forma un
TraceSnapshot tipado. Su auditoría crea únicamente un valor Rust temporal y
devuelve Result<()>: ni siquiera una copia válida obtiene un handle ResultData
o procedencia evaluada. No hay fuente que autentique INIT o su SHA256; se
comprueban relaciones de metadatos y transiciones conservadas como en Python.

La descodificación fronteriza suprime sólo observaciones compatibles/captura;
su trabajo físico sigue visible. La auditoría sí conserva las observaciones
lógicas originales. Common comprueba parámetros, INIT layout, cantidad de
estados/historias/layouts, anchuras, génesis, cabecera y ventana, en ese orden.
Full añade cantidad de branches y cada layout, branch, estado e historia
sucesora. Conserva los motivos diferenciados usados por los tests originales:
`parameters do not match`, `init layout does not match`, `trace does not cover`,
`one causal history required`, `one history layout required`, `incorrect width`,
`genesis history does not match`, `header does not match`, `window does not match`,
`one branch set required`, `history layout does not match`,
`branch outputs do not match`, `state transition does not match` e
`history transition does not match`.

Un argumento mal formado devuelve ARGUMENT/RANGE/DECODE según la frontera;
errores del motor pasan por status::core y conservan detalle en el colector
temporal de invoke. Todas las rutas falibles contienen unwind Rust y no publican
un resultado parcial. Las pruebas nuevas de snapshot core y FFI aún necesitan
el lote coordinado; no acreditan por sí solas paridad instalada Python.
