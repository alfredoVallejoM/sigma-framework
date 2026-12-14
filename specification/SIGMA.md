# Sigma — especificación de las construcciones oficiales

**Estado:** borrador de consolidación S1; pendiente de revisión byte a byte y gate de conformidad. No es una nueva función ni un wire nuevo. Las tres suites existentes, sus codecs y el corpus congelado son la referencia de equivalencia hasta cerrar S1.

## 1. Bytes y registro

Enteros unsigned big-endian de anchura indicada; las longitudes son en bytes. Un campo de record TLV = u16(tag)||u32(len(value))||value. Record = magic de 8 bytes || u16(3) || u32(body_len) || body. Tags estrictamente crecientes, únicos, completos y cerrados; rechazar desconocidos, duplicados, desordenados, ausentes, truncados y bytes sobrantes. Máximo body de record 2^20 bytes. u16seq(X)=u16(len(X))||concat(u16(x)); byteseq(X)=u16(len(X))||concat(u32(len(x))||x); máximo 64 items y 65536 bytes por item en secuencia de bytes. Un transcript usa campos u16(tag)||u64(len(value))||value y puede procesarse streaming sin el límite de record pequeño.

```text
TR(D, fields) = ASCII("SIGMA3TR") || u16(3) || u16(D) || TLV64(fields)
DST(D)        = ASCII("SIGMA3DS") || u16(D)
H_alg(D,X)    = hash_alg(DST(D) || X)
```

El número del formato binario se preserva; no forma parte del nombre de las construcciones. Ninguna recodificación implícita de evidencia antigua/incompatible.

| Algoritmo, orden registrado | ID | Salida bytes |
|---|---:|---:|
| SHA-512 | 0x0001 | 64 |
| SHA3-512 | 0x0002 | 64 |
| BLAKE2b-512 | 0x0003 | 64 |
| SHAKE256 con extracción de 64 bytes | 0x0004 | 64 |

| Suite | ID | Round profile | Estado bytes |
|---|---:|---:|---:|
| Sigma-Wide | 0x0321 | 0x0301 | 64 |
| Sigma-Deep | 0x0323 | 0x0302 | 64 |
| Sigma-DeepVector | 0x0324 | 0x0303 | 256 |

Input, anchor, output, cardinality y joint profiles = 0x0301; layout y trajectory profiles = 0x0321. Cuatro algoritmos en ancla y joint; orden anterior, chunk_size=2^20 en descriptor (las particiones de I/O externas no cambian función), t_min=2,t_max=32,k_min=2,k_max=4. State algo SHA-512, length algo SHA3-512, history algo SHA3-512. ID 0x0302 identifica sólo envelope de auditoría explícita, no hash. Los IDs antiguos no se reasignan.

Dominios activos (hex; los restantes valores previos quedan reservados/no se reutilizan):
| Nombre | ID |
|---|---:|
| ANCHOR_BRANCH | 0301 |
| LENGTH_SIGNATURE | 0303 |
| JOINT_SIGNATURE | 0304 |
| PARAMETER_DERIVATION | 0305 |
| LAYOUT_INIT | 0306 |
| INIT_FRAME | 0308 |
| BINDING_FIELD | 030a |
| EVIDENCE | 030c |
| EXPLICIT_EVIDENCE | 030f |
| HISTORY_SEED | 0317 |
| HISTORY_STEP | 0318 |
| HISTORY_LAYOUT_ROUND | 0319 |
| HISTORY_ROUND_FRAME | 031a |
| HISTORY_VECTOR_ROUND_FRAME | 031b |
| HISTORY_DEEP_BRANCH_FRAME | 031c |
| HISTORY_DEEP_FOLD | 031d |
| HISTORY_BINDING_FIELD | 031f |

## 2. Contexto canónico

Record SIGMACT3:
| tag | valor | tag | valor |
|---:|---|---:|---|
| 1 | suite u16 | 2 | input profile u16 |
| 3 | anchor profile u16 | 4 | round profile u16 |
| 5 | output profile u16 | 6 | cardinality profile u16 |
| 7 | joint profile u16 | 8 | layout profile u16 |
| 9 | trajectory profile u16 | 10 | anchor algorithms u16seq |
| 11 | joint algorithms u16seq | 12 | state algo u16 |
| 13 | branch count u16 = 4 | 14 | chunk size u32 |
| 15 | state size u16 | 16/17 | t_min/t_max u32 |
| 18/19 | k_min/k_max u16 | 20 | salt bytes |
| 21 | challenge bytes | 22 | application context bytes |
| 23 | length algo u16 | | |

Cada campo de descriptor coincide exactamente con la suite registrada; salt, challenge y application_context <=4096 bytes cada uno. El campo branch count vale 4 en las tres suites, también en Wide: cuenta los algoritmos de ancla y no las evaluaciones visibles de su transición escalar. C denota el record canónico completo. Ningún argumento de scheduling entra en C.

## 3. Binding persistente

Sea M la secuencia de bytes canónica exacta, kappa = record(SIGMA3CD,{1:u64(len(M))}).

```text
TA = TR(ANCHOR_BRANCH,{1:C,2:kappa,3:M})
A_j = H_j(ANCHOR_BRANCH,TA)
A = record(SIGMA3AN,{1:u16(suite),2:u64(len(M)),3:u16seq(algs),4:byteseq(A_j)})
TL = TR(LENGTH_SIGNATURE,{1:C,2:kappa})
Lambda_digest = H_SHA3_512(LENGTH_SIGNATURE,TL)
Lambda = record(SIGMA3LS,{1:kappa,2:Lambda_digest})
TJ = TR(JOINT_SIGNATURE,{1:C,2:kappa,3:M,4:A,5:Lambda})
J_j = H_j(JOINT_SIGNATURE,TJ)
J = record(SIGMA3JS,{1:u16seq(algs),2:byteseq(J_j)})
P = record(SIGMA3BI,{1:A,2:kappa,3:Lambda,4:J})
```

IDs de campos para colocación: anchor 0301, cardinality 0302, length signature 0303, joint signature 0304, history 0305 (sólo round). Preparación streaming reproduce transcripts; SHA256 operativo de fuente para detectar replay mutable no entra en función Sigma. No prometer detección de toda modificación arbitraria concurrente sin contrato de snapshot/fuente estable.

## 4. Parámetros derivados

seed=TR(PARAMETER_DERIVATION,{1:C,2:P}). Cursor SHAKE256 de DST(PARAMETER_DERIVATION)||seed. Para muestrear [a,b], w=b-a+1, n=max(1,ceil(bit_length(w-1)/8)) bytes; space=2^(8n), limit=space-(space mod w); leer n bytes hasta x<limit, retornar a+x mod w. Un intervalo singleton consume un byte del cursor aunque sólo pueda devolver su único valor. Extraer t en [2,32] y luego k en [2,4] del mismo cursor. Parámetros = record(SIGMA3TP,{1:u64(t),2:u64(k)}). La uniformidad es propiedad condicionada a fuente ideal, no una prueba empírica de XOF.

## 5. Inicialización y colocación

INIT kind=0x0301, i=0, L=len(M):
```text
seed = TR(LAYOUT_INIT,{1:C,2:Lambda,3:u16(kind),4:u64(i),5:u64(L)})
```
Cursor SHAKE256 bajo DST(LAYOUT_INIT), un slot en [0,L] por cada uno de los cuatro campos persistentes en orden de ID, muestreo por rechazo. Ordenar placements por (slot,field_id). placement=record(SIGMA3LP,{1:u16(field),2:u64(slot)}); plan=record(SIGMA3PL,{1:u64(i),2:u64(L),3:TLV(placements 1..4),4:u16(kind)}). Field=ASCII("SIGMA3BF")||DST(BINDING_FIELD)||u16(field)||u64(len(value))||value. Body inserta fields antes del byte en el slot original, ties por ID, slot L tras último byte; no desplazar slots de otros campos. Placed=ASCII("SIGMA3PS")||u16(3)||u32(len(plan))||plan||u64(len(body))||body.

InitFrame=TR(INIT_FRAME,{1:C,2:INIT_plan,3:placed(M,P)}). Wide/Deep S0=H_SHA512(INIT_FRAME,InitFrame); DeepVector V0=concat_j H_j(INIT_FRAME,InitFrame) en orden registrado.

## 6. Historia causal

H_i es el record SIG3HIST con campos {1:u64(i),2:digest de64 bytes} y compromete el prefijo estricto previo a S_i.

```text
H0 = record(SIG3HIST,{1:u64(0),
  2:H_SHA3_512(HISTORY_SEED, TR(HISTORY_SEED,{1:C,2:P}))})
H_(i+1) = record(SIG3HIST,{1:u64(i+1),
  2:H_SHA3_512(HISTORY_STEP,
    TR(HISTORY_STEP,{1:C,2:P,3:u64(i),4:H_i,5:S_i}))})
E_i = record(SIG3RDBD,{1:P,2:H_i})
```

No S_-1 sintético ni circularidad. Ambos successors usan H_i,S_i anteriores, no H_(i+1) para calcular S_(i+1). Para DeepVector S_i denota el vector completo. H_i no se publica en la ventana ordinaria.

## 7. Layout de transición

ROUND kind=0x0302. L=len(S_i) de 64 o 256 bytes.
```text
seed = TR(HISTORY_LAYOUT_ROUND,
 {1:C,2:Lambda,3:H_i,4:u16(ROUND),5:u64(i),6:u64(L)})
```
Cursor SHAKE256 bajo mismo dominio, cinco slots en [0,L], muestreo por rechazo en orden de ID 0301..0305; ordenar (slot,field_id). placement=record(SIG3HPLC,{1:u16(field),2:u64(slot)}). plan=record(SIG3HPLN,{1:u64(i),2:u64(L),3:TLV(placements 1..5),4:u16(ROUND)}). Field=ASCII("SIG3HFLD")||DST(HISTORY_BINDING_FIELD)||u16(field)||u64(len(value))||value. Body de colocación usa S_i original y cinco valores de E_i; placed=ASCII("SIG3HPS0")||u16(3)||u32(len(plan))||plan||u64(len(body))||body. Colisión de planes no borra valor histórico.

## 8. Transiciones

Sea Z_i=(H_i,S_i). Ejecutar exactamente r=t+k-1 transiciones i=0..r-1.

Sigma-Wide:
```text
F_i=TR(HISTORY_ROUND_FRAME,{1:C,2:u64(i),3:plan,4:placed(S_i,E_i)})
S_(i+1)=H_SHA512(HISTORY_ROUND_FRAME,F_i)
```

Sigma-Deep: mismo F_i escalar. Para j=0..3, alg_j en orden del registro:
```text
D_i,j=TR(HISTORY_DEEP_BRANCH_FRAME,{1:C,2:u64(i),3:u16(j),4:u16(alg_j),5:F_i})
R_i,j=H_j(HISTORY_DEEP_BRANCH_FRAME,D_i,j)
Q_i=TR(HISTORY_DEEP_FOLD,{1:C,2:u64(i),3:byteseq(R_i,*)})
S_(i+1)=H_SHA512(HISTORY_DEEP_FOLD,Q_i)
```

Sigma-DeepVector: F_i usa HISTORY_VECTOR_ROUND_FRAME en vez de HISTORY_ROUND_FRAME, base V_i completa; cada rama recibe ese mismo frame completo, usa D_i,j y H_j anteriores; V_(i+1)=R_i,0||R_i,1||R_i,2||R_i,3. No fold ni cadenas independientes. Los backends reciben tareas con position/algorithm/frame exactos; ordenar resultados y validar antes de consumir, sin alterar función.

Para las tres, calcular H_(i+1) como sección6 usando el S_i anterior. Ventana W=(S_t,...,S_(t+k-1)).

## 9. Evidencia y verificación

```text
Header = record(SIGMA3PH,{1:kappa,2:A,3:Lambda,4:parameters})
Window = record(SIGMA3TW,{1:parameters,2:byteseq(window_states)})
Digest = record(SIGMA3DG,{1:u16(0x0301),2:DST(EVIDENCE),3:C,4:Header,5:Window})
Audit = record(SIGMA3EA,{1:u16(0x0302),2:u16(0x0302),3:DST(EXPLICIT_EVIDENCE),4:Digest,5:P})
```

Rechazar incoherencias entre context/header/parameters/ventana, anchuras o conteos. verify_structure sólo parsea y verifica coherencia interna, no message-binding. verify_prepared compara evaluación ya calculada y evidencia. verify full recompone P,H, trayectoria y ventana desde M; la interfaz pública exige expected_context como argumento explícito y comprueba su igualdad y la suite antes de recomputar; no aceptar contexto cambiado silenciosamente. Audit full compara también P explícito. No publicar J/H como independencia adicional ni llamar al audit una suite.

## 10. Ejecución

Bytes, fichero estable, snapshot privado mmap, reader, spool e incremental conformes dan mismo digest. Un checkpoint de prefijo es provisional; puede requerir replay. Cancelación, cambio de fuente y error abortan sin digest parcial. Backend de ramas cambia planificación, no framing ni orden de resultados. La API puede aplicar política local de memoria, disco y recursos sin redefinir wire. No confundir memoria acotada con ausencia de spool.

## 11. Conformidad y provenance

Corpus de regresión original: test-vectors/conformance-v3-r12-5.json.gz.b64, base64(gzip(JSON)); compresión sólo almacenamiento. Los siguientes SHA256 de wires KAT se mantienen, no son digest de mensajes sin contexto:
| Suite | t,k | SHA256(wire) |
|---|---|---|
| Sigma-Wide | 2,2 | 7a193b729984b4000d86ae97db449164dc7e1dbbde18f343216e2043d275e63b |
| Sigma-Deep | 2,2 | f20d6f602264a5b024651faa9da29a3adbb4f9df9345c19dcab82dc119193258 |
| Sigma-DeepVector | 2,2 | a2305b9e18a873224ddedef1f6dd6938d199b0bdfc1b59dfd3d37fcd41ee3809 |

S1 debe verificar los schemas, discriminadores, widths, layout/placed wire, parámetros, frames, intermediarios y parser contra implementación y referencia independiente en corpus y pruebas de propiedades; desarrollar además los102 vectores nuevos de C. El borrador conserva la construcción matemática, no certifica que toda transcripción/renombrado esté ya comprobado. Fuentes: base ca21474ec911922d5297ab68aade67c67fde85cd, specification/sigma-v3.md, specification/sigma-v3-r12-5-history.md, sigma/spec, binding, layout, rounds/history*, reference/independent_v3.py. Los nombres históricos aparecen aquí únicamente para localizar los objetos de procedencia. No claim de seguridad numérica, constant-time, memory-hardness, VDF, resistencia ASIC/GPU o verificación barata.
