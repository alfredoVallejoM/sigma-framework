# Fuentes primarias de los métodos estadísticos

Verificación bibliográfica del 14 de diciembre de 2026. Se contrastaron fuentes
de las revistas/editoriales y el archivo autorizado de la revista. Este registro
añade antecedentes de métodos a [references.bib](../paper/references.bib), sin
modificar el plan, los estimadores congelados ni los resultados de S3, que siguen
bloqueados. No constituye una lectura exhaustiva de pruebas ni una auditoría
estadística externa.

| Clave BibTeX | Fuente primaria verificada | Lectura efectuada y alcance |
|---|---|---|
| `clopper-pearson-1934` | Clopper y Pearson, *Biometrika* 26(4), 404–413. [Ficha editorial y DOI](https://academic.oup.com/biomet/article-abstract/26/4/404/291538), DOI `10.1093/biomet/26.4.404`. | Metadatos de la ficha editorial indexada; la apertura directa no fue accesible. No se afirma lectura íntegra del PDF. Antecedente del intervalo binomial exacto. |
| `kaplan-meier-1958` | Kaplan y Meier, *JASA* 53(282), 457–481. [Abstract y DOI editoriales](https://www.tandfonline.com/doi/abs/10.1080/01621459.1958.10501452), DOI `10.1080/01621459.1958.10501452`. | Abstract editorial indexado y metadatos; apertura directa no accesible. El abstract expone el estimador producto-límite y la independencia entre tiempo de evento y pérdida potencial. La fecha histórica es 1958; 2012 corresponde a publicación online del archivo. |
| `holm-1979` | Holm, *Scandinavian Journal of Statistics* 6(2), 65–70. [Artículo en JSTOR](https://www.jstor.org/stable/4615733), [índice autorizado del número](https://www.jstor.org/stable/i412579). | Autor, título, año, volumen, número y páginas comprobados en el índice de la revista. El visor no entregó texto completo legible. Se conserva el identificador estable; no se añade un DOI no verificado. |
| `field-welsh-2007` | Field y Welsh, *JRSS Series B* 69(3), 369–390. [Abstract y metadatos Wiley](https://rss.onlinelibrary.wiley.com/doi/10.1111/j.1467-9868.2007.00593.x), DOI `10.1111/j.1467-9868.2007.00593.x`. | Abstract y metadatos leídos; no se revisaron las pruebas completas. Estudia bootstrap de datos agrupados y advierte que la consistencia depende del modelo. No prueba la cobertura del estimador particular de Sigma. |
| `schuirmann-1987` | Schuirmann, *Journal of Pharmacokinetics and Biopharmaceutics* 15, 657–680. [Abstract y metadatos Springer](https://link.springer.com/article/10.1007/BF01068419), DOI `10.1007/BF01068419`. | Abstract y ficha leídos; texto completo de suscripción no revisado. Contrasta los dos tests unilaterales con el enfoque basado en potencia, y relaciona TOST con el intervalo de nivel `1−2α`. |
| `royston-parmar-2013` | Royston y Parmar, *BMC Medical Research Methodology* 13, artículo 152. [Texto primario abierto](https://link.springer.com/article/10.1186/1471-2288-13-152), DOI `10.1186/1471-2288-13-152`. | Metadatos, abstract, definición de RMST y apartado de estimación leídos. Define `E[min(T,τ)]` como integral de supervivencia hasta `τ`. Su análisis distingue integración KM, jackknife y modelos paramétricos; prefiere estos últimos para su estudio clínico. No se presenta como validación del bootstrap KM de Sigma. |

## Correspondencia con el diseño propio

Las siguientes decisiones pertenecen al plan de Sigma y a
[statistics.py](../experiments/statistics.py) y
[REPORTING.md](../experiments/REPORTING.md), no a una certificación de los autores
citados:

- **Intervalos binomiales.** El modelo requiere ensayos Bernoulli independientes
  con una probabilidad común para el estimando. La unidad experimental declarada
  debe justificar ese modelo; contar bits, pares derivados o permutaciones
  dependientes como nuevos ensayos no lo justifica. La cota unilateral con cero
  eventos se obtiene de `(1−p)^n = α`; no equivale al extremo de un intervalo
  bilateral con el mismo nivel nominal. «Exacto» se refiere al modelo binomial,
  no a que se haya demostrado independencia de los datos de Sigma.
- **KM y RMST.** La interpretación requiere una regla de evento/censura apropiada
  y censura no informativa para el objetivo. Sigma fija un horizonte finito y
  conserva las búsquedas sin coincidencia como censuras, no como eventos. Su
  tratamiento de empates, mediana no alcanzada, horizonte soportado e intervalos
  no estimables es una política explícita del diseño. El remuestreo conserva
  contextos y todas sus permutaciones conjuntamente; el artículo KM original no
  demuestra cobertura para ese esquema agrupado particular.
- **Holm.** La familia de nueve hipótesis está fijada por el plan. El control de
  error familiar depende de que los p-valores originales sean válidos para sus
  nulas; aplicar el ajuste no corrige modelos de independencia o p-valores
  inválidos. La convención de entradas ausentes con `p=1` conserva la familia,
  pero no aporta evidencia negativa ni completa la adquisición.
- **Bootstrap agrupado y emparejado.** Sigma remuestrea unidades independientes
  completas: contexto, par de mensajes, estado base o bloque de benchmark.
  Promedia dentro de unidad y pondera unidades por igual; esto fija un estimando
  distinto de promediar todas las observaciones internas. La reutilización de
  índices entre métricas exige conjuntos de IDs idénticos y conserva el
  emparejamiento. Los intervalos percentiles de 10.000 réplicas son descriptivos
  y puntuales, no simultáneos; pocas unidades o distribuciones degeneradas
  limitan su interpretación. Field–Welsh motiva examinar el modelo, pero no
  certifica esta ponderación, los cocientes emparejados, los remuestreos de
  supervivencia ni su cobertura finita.
- **TOST emparejado.** El contraste usa diferencias por mensaje, margen estricto
  `(-4,+4)` bits y un modelo t de Student declarado. La independencia es entre
  mensajes; normalidad de las diferencias es la condición del modelo t exacto,
  y usarlo como aproximación fuera de ese modelo necesita justificación propia.
  La convención de varianza cero, el margen elegido, el tamaño muestral y el
  ajuste de multiplicidad son decisiones preespecificadas de Sigma. No rechazar
  diferencia cero no demuestra equivalencia; un resultado TOST tampoco mide
  bits de seguridad criptográfica.

No se ejecutaron nuevos experimentos, simulaciones ni reestimaciones al preparar
esta bibliografía. S3 permanece incompleto y su reporting cancelado no adquiere
validez por añadir referencias metodológicas.
