# Primary-source review for Sigma

This is the focused literature record used for Section 2 of
[the manuscript](../paper/manuscript.md), not an exhaustive priority search or
an external cryptographic review. Entries in [references.bib](../paper/references.bib)
refer to the versions below. Statements comparing Sigma with these works are
our analysis of the current specification; the cited authors did not evaluate
Sigma. Scientific results remain pending S3.

## Sources, checked scope and limits

| BibTeX key and primary source | Content checked | Use and boundary |
| --- | --- | --- |
| `lucks-2004` — [IACR ePrint 2004/253](https://eprint.iacr.org/2004/253) | Archive abstract/metadata and indexed first-page manuscript text; title checked as *Design Principles for Iterated Hash Functions*. | Enlarging internal state beyond output width is established prior art. No detailed theorem from an unread proof is imported into Sigma. |
| `joux-2004` — [CRYPTO 2004 chapter](https://link.springer.com/chapter/10.1007/978-3-540-28628-8_19) | Publisher abstract and bibliographic record: LNCS 3152, pp. 306–316. Full chapter access was unavailable. | Multicollisions in iterated hashing and consequences for concatenated constructions motivate caution. The abstract does not establish an attack on Sigma or a security exponent for its windows. |
| `fischlin-lehmann-pietrzak-2008` — [author-hosted full text](https://www.cryptoplexity.informatik.tu-darmstadt.de/media/crypt/publications_1/fischlinmulti-revisited2008.pdf), [publisher metadata](https://link.springer.com/chapter/10.1007/978-3-540-70583-3_53) | Abstract/introduction on robust, property-specific combiners; publisher confirms LNCS 5126, pp. 655–666. The author page lists inconsistent volume/pages, so the chapter record governs the BibTeX entry. | Concatenation and XOR have different preservation properties. Component retention/folding does not by itself prove general robustness or independent primitive security. |
| `biham-dunkelman-haifa` — [archived NIST workshop manuscript](https://csrc.nist.rip/groups/ST/hash/documents/DUNKELMAN_NIST3.pdf), [author institution record](https://cris.haifa.ac.il/en/publications/a-framework-for-iterative-hash-functions-haifa/) | Title/author frontmatter and Section 3's bit counter and salt in the nine-page copy; institutional metadata dates the workshop version to 2006. | Iterative metadata is prior art. Cite the 2006 workshop copy separately from ePrint 2007/278; do not silently conflate their dates or transfer HAIFA's analysis to Sigma. |
| `nist-sp800-185` — [NIST publication record](https://csrc.nist.gov/pubs/sp/800/185/final) | Official December 2016 title, authors and abstract. The linked full PDF was inaccessible in this session. | cSHAKE customization and unambiguous TupleHash inputs are prior art. No detailed encoding theorem is claimed from an unread section. This entry cites the 2016 edition. |
| `fips180-4` — [official August 2015 PDF](https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.180-4.pdf) | Title/version and named SHA-512 algorithm. | Identifies the reused primitive; not a certification of Sigma or its implementation. |
| `fips202` — [official August 2015 PDF](https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.202.pdf) | SHA3/SHAKE definitions and Table 4's output/strength distinction. | SHAKE256 requested for 512 bits is a control. More output is not an unlimited security parameter. |
| `rfc7693` — [RFC Editor document](https://www.rfc-editor.org/rfc/rfc7693) | Header, abstract and BLAKE2b example. Full title includes “(MAC)”; category is Informational. | Specifies reused unkeyed BLAKE2b-512. Neither RFC status nor availability of a keyed mode supplies a composition proof. |
| `cohen-pietrzak-2018` — [EUROCRYPT chapter](https://link.springer.com/chapter/10.1007/978-3-319-78375-8_15), [preprint 2018/183](https://eprint.iacr.org/2018/183) | Publisher abstract/metadata, indexed preprint introduction; LNCS 10821, pp. 451–467. | Sequential-work soundness and efficient public verification are separate requirements. Sigma's exposed trajectory is not presented as that proof system. |

## Scope and citation changes

The supported contribution is a specified combination and controlled study of
persistent input binding, causal history, public windows and scalar/vector
organisation. Larger states, multiple primitives, framing and XOF output are
not claimed as inventions. Whether the chosen combination has useful effects
or acceptable costs remains an experimental question. No “first” claim,
additive-bit argument, generic superiority claim or cryptographic audit follows
from this review.

The previous bibliography's Certificate Transparency (RFC 6962) and Argon2
(RFC 9106) entries were removed because the current study implements neither a
transparency-log protocol nor a password/PoW application. Their removal makes
no claim about those documents' correctness. Boneh–Boyen 2006 was replaced in
this focused list by the directly discussed multi-property-combiner paper;
no impossibility theorem from the former is asserted here. Correct and relevant
primitive references were retained, with verified titles, dates, DOI and URLs.
The HAIFA workshop/preprint distinction and the combiner chapter metadata were
corrected rather than inferred from a search-result date.

Before stronger claims are added, read the corresponding full proofs and check
their models against Sigma. An exhaustive novelty claim, security amplification,
proof of sequential work, production suitability and external review are outside
what the present text establishes. The [research checklist](../paper/review-checklist.md)
keeps final evidence review separate from authorization for external actions.
