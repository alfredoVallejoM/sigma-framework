# Estado privado de primitivas y transcripts

Estos símbolos pertenecen a la rueda; no amplían `sigma.h`. Códigos, propiedad,
salidas inicializadas y préstamo de buffers siguen el contrato común. Los
propietarios son exclusivos, también durante callbacks; reentrada devuelve STATE.
Una respuesta tiene el mismo formato inmutable que `sigma_py_v1_call` y usa su
`info/scalar/copy/free` (operation es cero para estas respuestas de estado).

```c
sigma_status sigma_py_v1_primitive_new(uint32_t kind, uint16_t algorithm,
    uint16_t domain, const uint8_t *seed, size_t n, primitive **out);
sigma_status sigma_py_v1_primitive_call(primitive *, uint32_t operation,
    uint64_t amount, const uint8_t *data, size_t n, sigma_py_response **out);
void sigma_py_v1_primitive_free(primitive *);
```

kind1 crea HashAccumulator y exige seed vacío; kind2 crea ShakeReader y exige
algorithm=0. DomainId siempre cerrado. Operaciones: 1=update de acumulador
(amount=0), 2=digest único (amount=0, data vacío), 3=read SHAKE (amount=longitud,
data vacío), 4=buffered_bytes SHAKE (amount=0, data vacío). update no devuelve
campos; digest/read devuelven un blob; buffered_bytes devuelve un escalar.
El núcleo aplica el límite SHAKE original de 1 MiB y conserva su cursor.

```c
typedef sigma_status (*write_fn)(void *, const uint8_t *, size_t);
typedef sigma_status (*next_fn)(void *, sigma_py_bytes *, uint8_t *eof);
sigma_status sigma_py_v1_transcript_new(uint16_t domain, write_fn, void *user,
    transcript **out);
sigma_status sigma_py_v1_transcript_field(transcript *, uint16_t tag,
    uint64_t length, next_fn, void *user);
sigma_status sigma_py_v1_transcript_finish(transcript *);
void sigma_py_v1_transcript_free(transcript *);
```

write/user viven hasta free, se llaman sin conservar el slice ni permitir unwind.
next/user viven durante field; cada chunk prestado permanece válido hasta la
siguiente llamada next o el retorno de field. El adaptador copia exclusivamente
ese chunk antes de avanzar. eof es 0 para un chunk (incluido vacío), o 1 con
longitud cero para fin. Un estado no OK, eof inválido o buffer inválido se traduce
a CALLBACK; el wrapper conserva y relanza la excepción extranjera original.
El encabezado de transcript se emite en new, el del campo antes de consumir su
iterador. Fallo después de empezar a emitir invalida irreversiblemente el writer.
No se materializa la secuencia completa ni se cambia la partición de chunks.

Código integrado con pruebas de cursor/finalización y fallo parcial. Compilación,
ejecución y revisión independiente pendientes del siguiente lote coordinado.
