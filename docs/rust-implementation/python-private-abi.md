# Puente privado Python v1

Interfaz interna de la rueda, separada de los 43 símbolos públicos `sigma_v1_*`. El bloque puro compila y pasa sus cinco tests y Clippy; el lote FFI completo pasó 38 tests. Véase `evidence/bridge-pure-validation.json` para hashes, límites y alcance. Falta revisión independiente e integración de las familias con estado: no se acredita paridad Python ni aceptación de fase. No modifica `docs/rust/design/sigma.h`. Los símbolos y opcodes aquí descritos son el contrato de integración para los agentes; cambios posteriores requieren coordinar el loader y sus clientes.

## Transporte puro

```c
typedef struct { const uint8_t *data; size_t length; } sigma_py_bytes;
typedef struct sigma_py_response sigma_py_response;
uint32_t sigma_py_v1_abi(void); /* 0x00010000 */
sigma_status sigma_py_v1_call(uint32_t operation,
    const uint64_t *scalars, size_t scalar_count,
    const sigma_py_bytes *blobs, size_t blob_count,
    sigma_py_response **out);
sigma_status sigma_py_v1_info(const sigma_py_response *, uint32_t *operation,
    size_t *scalar_count, size_t *blob_count);
sigma_status sigma_py_v1_scalar(const sigma_py_response *, size_t index, uint64_t *value);
sigma_status sigma_py_v1_copy(const sigma_py_response *, size_t index,
    uint8_t *dst, size_t capacity, size_t *needed);
void sigma_py_v1_free(sigma_py_response *);
```

`BytesArg` usa layout C con puntero seguido de size_t. Arrays y blobs son préstamos estables, inicializados y sin escritura durante la llamada. NULL/0 representa un array o blob vacío. Máximo 65 535 entradas por array, coherente con la cardinalidad máxima de campo/secuencia de estas operaciones; un exceso devuelve LIMIT antes de acceder al array. Se comprueban multiplicación, rango direccionable y alineación antes de crear slices. Las restricciones del contenido corresponden a cada función nativa. No hay un límite adicional de 1 MiB para una entrada de primitiva prestada.

Los códigos de estado, ownership, no solapamiento, consulta de longitud, BUFFER y excepciones retenidas son los de la ABI común. `call` pone `out=NULL` antes de validar argumentos. info inicializa todos los outputs válidos incluso si otro es NULL. Los outputs escalares y needed quedan a cero en fallo, salvo needed completo en BUFFER. Una respuesta posee todos sus datos; info/scalar/copy no ejecutan cálculo ni serialización. free acepta NULL. Todos los exports falibles contienen unwind Rust; no se permite unwind extranjero.

En las tablas, `S` es la secuencia de u64 y `B` la secuencia de blobs. `[]` exige secuencia vacía. `tags...` y `values...` tienen la misma longitud. Los IDs se comprueban contra u16 y los enums nativos, nunca por ordinal. Un error de forma/aridad es ARGUMENT; una conversión numérica imposible es RANGE; los errores del core conservan su categoría.

## Codecs y primitivas

| Op | Función nativa | S de entrada | B de entrada | S de salida | B de salida |
|---|---|---|---|---|---|
| 1 | encode_uint | value,width | [] | [] | encoded |
| 2 | decode_uint | width | encoded | value | [] |
| 3 | encode_u16_sequence | values... | [] | [] | encoded |
| 4 | decode_u16_sequence | [] | encoded | values... | [] |
| 5 | encode_tlv | tags... | values... | [] | encoded |
| 6 | decode_tlv | allowed_tags... | encoded | present_tags... | present_values... |
| 7 | encode_tlv_field | tag | value | [] | encoded |
| 8 | spec.encoding.domain_tag | domain_u16 | [] | [] | `SIGMADST` + domain |
| 9 | encode_record | tags... | magic8, values... | [] | record |
| 10 | decode_record | allowed_count,required_count,allowed_tags...,required_tags... | record,magic8 | present_tags... | present_values... |
| 11 | validate_record_prefix | expected_tags... | record,magic8,expected_values... | [] | [] |
| 12 | encode_bytes_sequence | [] | items... | [] | encoded |
| 13 | decode_bytes_sequence | [] | encoded | [] | items... |
| 14 | crypto.primitives.domain_tag | DomainId | [] | [] | `SIGMA3DS` + domain |
| 15 | crypto.primitives.hash_bytes | AlgorithmId,DomainId | message | [] | primitive_output64 |
| 16 | encode_transcript | DomainId,tags... | values... | [] | transcript |
| 17 | ConstantTimeEq sobre bytes | [] | left,right | 0 o 1 | [] |

En op10, required_count=`UINT64_MAX` significa None y exige que no se entreguen required_tags; no se convierte ese sentinel a size_t. De otro modo la cuenta debe coincidir exactamente con los tags posteriores. La respuesta de decode se ordena como el BTreeMap del core. Los límites de enteros, secuencias, campos y registros son los del core. op15 no es hash Sigma y conserva un espacio de operación distinto de `sigma_v1_hash_bytes`.

## Valores: op100 parse/proyección y op101 construcción

op100: `S=[type]`, `B=[wire]`. El core descodifica y valida el tipo y congela la proyección. op101: `S=[type, campos escalares...]`, `B=[campos blob...]`. Los campos corresponden a la proyección de op100 después de retirar B[0] (wire), con la extensión de salida type17 descrita abajo. Esto permite construir dataclasses sin implementar codecs canónicos en Python.

| Type | Objeto | Campos escalares en orden | Campos blob después del wire |
|---|---|---|---|
| 1 | Context | suite,input,anchor,round,output,cardinality,joint,layout,trajectory,length_algorithm,state_algorithm,branch_count,chunk_size,state_size,t_min,t_max,k_min,k_max | anchor_algorithms_u16_sequence,joint_algorithms_u16_sequence,salt,challenge,application_context |
| 2 | CardinalityDescriptor | byte_length | [] |
| 3 | Anchor | suite,message_length,algorithms... | components... |
| 4 | JointSignature | algorithms... | components... |
| 5 | LengthSignature | [] | descriptor_wire,digest64 |
| 6 | PersistentBinding | [] | anchor_wire,cardinality_wire,length_signature_wire,joint_signature_wire |
| 7 | TrajectoryParameters | target_round,state_count | [] |
| 8 | PublicTrajectoryHeader | [] | cardinality_wire,anchor_wire,length_signature_wire,parameters_wire |
| 9 | TrajectoryWindow | [] | parameters_wire,states... |
| 10 | HistoryCommitment | round_index | digest64 |
| 11 | RoundBinding | [] | persistent_binding_wire,history_wire |
| 12 | LayoutPlacement | BindingFieldId,slot | [] |
| 13 | LayoutPlan | LayoutKind,round_index,base_length | placement_wires... |
| 14 | HistoryLayoutPlacement | RoundBindingFieldId,slot | [] |
| 15 | HistoryLayoutPlan | round_index,base_length | placement_wires... |
| 16 | Digest | [] | context_wire,header_wire,window_wire |
| 17 | ExplicitAuditEvidence | [] | digest_wire,binding_wire,digest_context_wire,digest_header_wire,digest_window_wire (los tres últimos sólo salida) |
| 18 | PreparedBinding | [] | binding_wire,source_sha256_32 |

Excepción type18: no posee un wire público propio. Sólo op101 está disponible y devuelve `S=[]`, `B=[binding_wire,source_sha256_32]`, sin inventar B[0] wire. El constructor no vuelve a leer un mensaje ni convierte la identidad operativa en parte del digest.

Type17 mantiene su entrada op101 `B=[digest_wire,binding_wire]`; añade a la
proyección tres campos tipados del Digest ya validado. Python construye el
Digest desde esos campos y conserva su wire, sin volver a llamar parse100 sobre
él. Durante op101 sólo la descodificación fronteriza del Digest se envuelve en
`without_compatibility`; se conserva su coste físico y la validación lógica de
`ExplicitAuditEvidence::new` se cuenta normalmente. op100 conserva el coste
lógico original de validar el Digest y la evidencia al descodificarlos.

Context conserva el orden del constructor, que difiere del wire: length_algorithm figura antes de state_algorithm. Los algoritmos se transportan como secuencias u16 nativas (ops3/4). Los constructores nativos mantienen límites genéricos separados: parámetros 0…1 000 000 y 1…64; ventana hasta 4096 bytes por estado; cabecera/digest aplican sus restricciones registradas adicionales. Se comprueban las anchuras y cuentas conocidas antes de copiar componentes o estados desde los préstamos C.

Los objetos devueltos son valores sin procedencia evaluada. Digest o ExplicitAuditEvidence construidos aquí no obtienen un handle de Evaluation ni pueden hacer pasar verify_prepared público. Evaluation no está implementado como tipo importable en este transporte; `result_copy` proyecta resultados evaluados. La auditoría externa usa exclusivamente `sigma_py_v1_trace_audit`, documentada en `python-private-trace-abi.md`, sin publicar un resultado evaluado.

## Derivaciones puras

Las respuestas de una derivación de valor usan exactamente la proyección de su type, incluido wire en B[0].

| Op | Función | S | B | Respuesta |
|---|---|---|---|---|
| 200 | derive_length_signature | [] | context,cardinality | type5 |
| 201 | derive_trajectory_parameters | [] | context,binding | type7 |
| 202 | history_seed | [] | context,binding | type10 |
| 203 | history_step | round_index | context,binding,history,state | type10 |
| 204 | derive_layout | LayoutKind,round_index,base_length | context,binding | type13 |
| 205 | derive_history_layout | round_index,base_length | context,round_binding | type15 |
| 206 | placed_binding_length | [] | binding,layout | S=[length],B=[] |
| 207 | history_placed_length | [] | round_binding,history_layout | S=[length],B=[] |
| 208 | place_binding | [] | base,binding,layout | S=[],B=[placed] |
| 209 | place_round_binding | [] | base,round_binding,history_layout | S=[],B=[placed] |
| 210 | encode_field_record partagé avec PlacementEncoding | kind1persistent/2history,field_u16 | value | S=[],B=[field_record] |

ops208/209 son explícitamente las APIs materializadas y conservan sus límites nativos. No sustituyen a los iteradores streaming. La preparación de un binding completo necesita fuentes/sinks y no se simula con una derivación desde campos.

## Metadatos de registro

op300: `S=[Suite]`, `B=[]`; respuesta `S=[suite,input,anchor,round,output,cardinality,joint,layout,trajectory,length_algorithm,state_algorithm,chunk_size,state_size,t_min,t_max,k_min,k_max]`, `B=[anchor_algorithms_u16_sequence,joint_algorithms_u16_sequence]`. Son los campos de SuiteDescriptor en el orden de su constructor, con las dos listas de algoritmos transportadas separadas; no contiene branch_count.

op301: `S=[EvidenceId]`, `B=[]`; respuesta `S=[suite_id,output_profile,domain,inner_output_profile]`, `B=[]`. Ambos getters leen los descriptores registrados del core. Los constructores genéricos de descriptor y su validación independiente quedan pendientes; no se endurecen sustituyéndolos por el Context cerrado.

## Operaciones pendientes que requieren otro lifecycle

Este catálogo no ofrece aún las siguientes familias. El loader no debe anunciar paridad completa hasta integrarlas y probarlas.

| Familia | Estado o callback necesario | Obligación que no debe simularse |
|---|---|---|
| HashAccumulator | algoritmo/dominio, estado activo/finalizado, update/digest | Finalización única, observación compatible y publicación única. |
| ShakeReader | cursor, límite y buffer nativo | read fragmentado/cero/exceso con consumo exacto y métricas compatibles. |
| TranscriptWriter | sink síncrono, escritor activo/fallido | Emisión progresiva y fallo irreversible después de salida parcial. |
| sample_uniform | ByteReader síncrono externo | Cursor exacto, lectura singleton y rechazo; sin sustituir el lector por otra semilla. |
| prepare_anchor/binding/input | Source repetible, token y segundo sink | Una/dos pasadas, identidad, sink sólo en segunda y errores retenidos. |
| Frames e iteradores de colocación | fuente/base_chunks y sink o iterador con pull acotado | Tercera pasada INIT, identidad, longitud codificada y ausencia de materialización global. |
| CanonicalSource/archivos/mmap/spool | propietario, byte_length, closed/rolled, iterador con lease, temp_dir | Momento eager/lazy original, snapshot privado, límites y cierre del padre después del iterador. |
| IncrementalSpoolSource | update/finalize/snapshot + iteradores | Snapshot independiente, rollback y estados tras fallos. |
| Backend directo | lote/tareas, pool por llamada, worker instalado | Vacío/posiciones arbitrarias directas frente a validación canónica, cuotas y cierre. |
| Observación | contexto explícito por llamada, merge/capture/phase callback | Anidación/restauración, presupuesto y separación de actividad física/compatible. |
| Evaluation externo | campos de traza y validación comprobada | No fabricar procedencia evaluada a partir de una proyección o dataclasses.replace. |
| Constructores de descriptor genérico | validación independiente de registro | No endurecer el descriptor genérico usando Context cerrado; lookup registrado ya está en ops300/301. |
| Hooks privados 5.2 | adaptadores canónicos del core | Formas originales sin ejecutar controles o campañas de investigación. |

Propuesta de transporte de estado para coordinar con root, todavía no fijada ni implementada por este módulo: un `State*` opaco con new(kind,parent*,arrays,out), call(state*,op,arrays,token*,Response**), free; factories de callbacks tipados separadas; evaluate(ctx*,state*,options*,token*,ResultData**) para fuentes privadas. El iterador retiene al propietario mediante lease, nunca un puntero convertido en u64 ni un registro global. Root define y acredita esas firmas antes de que el wrapper las use.
