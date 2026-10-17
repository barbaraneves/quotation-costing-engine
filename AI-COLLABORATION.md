# Building This With AI

A decision log of how the work was divided. Claude Code (Opus) produced most of the initial
implementation. Codex was used for the final correction pass, tests, API contract and
documentation. The human remained responsible for accepting a design, checking the
source documents and deciding whether a number was safe enough to publish.

The development findings below came from the original private inputs. They are described
without supplier identities or commercial figures. The later sample preparation and its
separate verification are recorded at the end; those samples did not produce the earlier
findings.

Tags: `[AI proposed]` · `[accepted]` · `[human directed]` · `[AI wrong, overridden]` ·
`[AI wrong, self-caught]` · `[AI wrong, caught in testing]` ·
`[AI wrong, caught in output review]`

---

## The Short Version

| Stage | AI contribution | Human control |
|---|---|---|
| Design | Proposed architectures and output shapes | Chose the boundary: the model reads; code decides |
| Build | Drafted extraction, matching, costing and tests | Directed classification, schema simplification and call budget |
| Review | Helped trace failures and implement corrections | Compared output to every source document and rejected unsafe matches |
| Final pass | Added regression tests, clearer docs and the generated API contract | Confirmed scope, time statement and what reviewers should be told |

The useful measure of AI assistance here is not how much code it produced. It is whether a
plausible but unsupported number survived review. Several did not. Each important failure
below ends with the rule or regression test that now prevents it.

---

## Design Decisions

**The model reads, the code decides.** `[AI proposed]` `[accepted]`
Three options were on the table: model extraction with a deterministic engine,
deterministic PDF parsing with the model only on the free-text email, or no model at all.
The first was chosen. It lets the model read varied layouts while keeping decisions and
arithmetic inspectable in code.

**Every commercial number is a `Figure`.** `[AI proposed]` `[accepted]`
Value, confidence, reason, source and quote in one object, used identically for a unit
rate, a line total and a total. The alternative considered was a separate provenance
ledger keyed by id, rejected because one of the two reviewers checks the output against
the source documents by hand and should not have to jump around the file.

**Confidence is a label with a reason, not a score.** `[AI proposed]` `[accepted]`
`0.62` does not say whether the problem is an expired tariff or a guessed transfer
direction, and those get resolved in completely different ways. Seven named states, each
carrying the sentence from the document that justifies it.

**Classification is its own module.** `[human directed]`
The first design had two stages. Incoming documents are not necessarily labeled or
ordered; the pipeline must identify their roles before extracting records. The current
reader accepts PDF, TXT, Markdown and EML files.

**LangGraph, kept simple.** `[human directed]`
No checkpointer, no cycles, no agent. Its value here is that the model boundary becomes
visible node by node, and the conditional edge out of `classify` gives the pipeline the
same refusal-to-guess the output has line by line.

**Simple JSON, with every key explainable in one line.** `[human directed]`
The rule that fell out of it: a key that needs a paragraph to explain should not exist.
Provenance became two flat strings instead of a nested object, `currency` moved to the top
level, and null keys are dropped. The key table in the README was written while the code
was, not from memory afterwards.

**OpenAPI as the single client artifact.** `[human directed]`
A hand-written Bruno collection was built first, then removed during final review because it
duplicated the generated contract and drifted into weaker request names. `api/openapi.json`
is now the source of truth for the collection name, direct request titles, descriptions and
response schemas in any compatible client.

---

## Where the AI Got It Wrong

**Paying a model to read a `From:` header.** `[AI wrong, overridden]`
The proposal was one classification call per document plus one extraction call per
document: `2 x N`, six calls for three files. That was rejected as wasteful, correctly.
Classification became deterministic signals first, with a single batched model call only
for what they cannot settle. On the original three documents the fallback never fired;
classification cost **zero calls** and extraction used one. This also became a third
answer to "where do you keep the model out of the loop": not just arithmetic and rule
application, but classification whenever the signal is deterministic.

**Essay-length docstrings.** `[AI wrong, overridden]`
Several modules opened with three paragraphs of rationale. Trimmed to a summary plus
`Args`/`Returns`, with the reasoning kept only where a reader would otherwise undo the
decision.

**pdfplumber as the default PDF reader.** `[AI wrong, self-caught]`
Chosen because it needs no system package. On the original rate pack it merged rows and
corrupted an amount in the extracted text. The first fix was to prefer poppler with a
silent pdfplumber fallback, which was worse: the same input would produce different numbers
on different machines. pdfplumber was removed entirely.

**Matching by similarity alone.** `[AI wrong, self-caught]`
The first resolver scored token overlap against the shorter of the two names; a name
that is a prefix of another scored a perfect 1.0. It priced **an unlisted room type from a
similarly named room's rate and marked it `contracted`**. Three more of the same class were
in that run: a per-person entrance fee priced from a vehicle entrance fee, a transfer priced from
the wrong routing, and a conservation levy priced from a room rate.

The fix was to stop letting one fuzzy number decide anything. A room type must match
exactly; a rate whose scope contradicts the booking is rejected; a supplement can never
take a per-room rate; and a transfer is checked against where the vehicle actually goes.

The room-type rule does not establish whether two names refer to different accommodation.
It leaves that question to the supplier and creates a `needs_review` item listing the room
types the pack actually carries.

**Taking the first candidate on a tie.** `[AI wrong, self-caught]`
Two conservation levies at two lodges scored identically, and the engine took
`matches[0]`. One property's levy was priced using the other property's rate and presented
as almost certain. A tie means "I cannot tell" and must never collapse into a
number. Now the section disambiguates properly, and where it still cannot, the line comes
back `ambiguous` with both readings and a blocking review item.

**Letting the supplier name carry the score.** `[AI wrong, self-caught]`
Scoring `supplier + item` against `supplier + description` meant a lodge's name, which
appears on every rate it files, could lift an unrelated room rate over the threshold for a
levy line. The supplier is now a bounded tiebreaker on top of the base score, never part
of it.

**Clamping the score at 1.0.** `[AI wrong, self-caught]`
It flattened the margin that decisive evidence creates; a transfer with the drop-off
airport named in exactly one rate came back as a tie. Scores are only ever compared;
the clamp was removed.

---

## Where the Model Got the Extraction Wrong

Caught by reading the first extraction against the PDFs by hand, before any costing was
written. All four were fixed by tightening the prompt, not by patching around them.

| Miss | Consequence |
|---|---|
| Did not split a booking containing two room types into two services | Hid the room type the pack did not carry |
| Skipped the condition excluding airfares from the pack | Flight lines would have lost the citation explaining why no rate was available |
| Skipped the paragraph making an airport transfer complimentary | The line would have been unpriceable rather than free |
| **Invented a validity period** for a conservation levy | Copied from the season table above it. The prompt forbids inferring a field, and this was the rule being broken |

The last one is the reason the extraction prompt now says never to take a validity date
from a neighboring table, and the reason every amount comes back as a verbatim string
that gets checked against the source rather than as a number.

One extraction behavior was left alone rather than fixed. On the seasonal tables the model
returns a quote assembled from the rate row plus the dates in its column header. The
figures are real; the citation is not one contiguous span. The validator reports it as a
warning instead of an error, because the distinction between "this number is fabricated"
and "this citation was stitched together" is worth keeping.

---

## What a Human Did That the AI Would Not Have

Read the extracted JSON against the source PDFs line by line, which is how all four
extraction misses were found. Cut the call budget from six to one. Rejected the documents
being committed to the repository. And challenged the room-type rule's claim that two
similar names meant different places. The documents did not establish that distinction,
and the code's comment was corrected to describe uncertainty rather than assert it.

---

## Final Correction Pass

**`--offline` could still call the model.** `[AI wrong, caught in testing]`
The flag only disabled model-assisted classification. On an extraction cache miss the graph
still built the model client. The extraction boundary now receives `allow_llm`; offline cache
misses exit clearly with status 1 and a regression test proves the client is never reached.

**`POST /classify` ran the whole graph.** `[AI wrong, caught in testing]`
The endpoint returned only classifications but invoked extraction, costing and validation as
a side effect. It now calls the classifier directly; a deterministic classification cannot
spend the extraction model call. A route-level regression test pins that boundary.

**`totals.resolved` included reviewed figures.** `[AI wrong, caught in output review]`
The implementation summed every priced, non-ambiguous line, including `assumed`, `expired`
and `superseded` figures with open review items. That contradicted the documented meaning of
“priced cleanly.” `resolved` now includes only `contracted` or `derived` lines with no review.
The low/high range is described separately and never presented as a bound on the eventual
quote because unpriced lines still exist.

**Whole-number quantities were emitted as decimals.** `[AI wrong, caught in output review]`
Quantities such as travelers and nights appeared as `3.0`. The arithmetic was correct, but
the representation made the JSON harder for a non-technical reviewer to read. A serializer
now emits an integer when the value is whole while preserving genuine fractional quantities.

**A multiline source could produce a loose locator.** `[AI wrong, caught in testing]`
The first locator search matched pieces independently and could point at a wider region than
the cited quote. It now searches the normalized multiline text as one sequence and tests the
exact start and end lines.

**The documented test command depended on how pytest was launched.**
`[AI wrong, caught in testing]`
The suite passed with `python -m pytest` but direct `pytest` could not import `src` on a clean
shell. `pytest.ini` now fixes the project root for both entry points; the command printed
in the README is the command that was actually verified.

**The first API client artifact duplicated the contract.** `[human directed]`
A hand-written Bruno collection and an OpenAPI-derived collection described the same three
requests with different names. Bruno was removed. FastAPI now owns the collection title,
Title Case request summaries and stable operation ids; two schema tests make drift visible.

---

## Verification After the Corrections

The original final pass checked the implementation, an offline run using the private
documents and their extraction cache, and the consistency of the JSON and API contract.
That history is separate from the current sample checks below.

## Preparing the Public Demonstration

Barbara chose the name **Quotation Costing Engine**, approved fictional examples and asked
Claude and Codex to coordinate the preparation. The private delivery was preserved. All
public-version changes were prepared in a separate directory without its Git history,
credentials, extraction cache or original output.

**Fictional names did not establish independent source text.**
`[AI wrong, caught in output review]`
Claude's first sample set was described as wholly new. Codex compared it with the private
sources and found inherited sentences and a room tariff. A later review by Claude found
more structural overlap. That draft was discarded. Claude wrote a new plain-text itinerary,
tariff sheet and supplier email, plus explicitly manual extraction records. Codex prepared
independent unit fixtures, regenerated their golden output and checked the public demo.
These checks were performed by coding agents, not attributed to Barbara's personal review.

**An override explanation assumed an order the dates did not establish.**
`[AI wrong, caught in output review]`
The original review text assumed that the supplier email preceded the pack. Claude added
an earlier/later comparison. Codex found that equal or unreadable dates still reached the
later-email branch, then added neutral wording and regression cases for equal, missing
and invalid dates. Written precedence and document chronology are separate facts.

**A manual extraction could look like a model cache hit.**
`[AI wrong, caught in output review]`
The first sample work wrote hand-built records into the normal extraction cache. The public
demo instead loads an explicit snapshot labeled `manual`. Its source-file hashes must match;
its schema and citations are checked before deterministic costing. It bypasses the model
graph and cache. Tests reject altered documents and untraceable citations and prevent
network access during the snapshot command.

**An invalid CLI result could overwrite an earlier file.**
`[AI wrong, caught in testing]`
The CLI used to write the output before checking the validation report. It now returns a
failure before writing when validation fails, with a regression test that preserves an
existing result.

**A misspelled snapshot field was silently ignored.**
`[AI wrong, caught in testing]`
Claude's review renamed `check_in` to `checkin` in a temporary snapshot. Nested schemas
ignored the unknown field, and a warning about the incomplete stay did not stop the CLI.
Codex made the snapshot reject unknown fields recursively and treat output-validation
warnings as failures. Regression tests cover both cases. The ordinary model-extraction
path retains its separate warning policy.

**Review messages assumed conditions not stated in the new documents.**
`[AI wrong, caught in output review]`
Claude found fixed text claiming a prohibition on reused airfares, an indicative tariff
and an excess-luggage condition. Codex replaced those claims with the actual source notes
and neutral requests for confirmation. The seasonal message was also corrected to refer
to a night within the stay rather than assume the overlap occurred on arrival.

The reviewed demonstration and its numbers are recorded in [samples/README.md](samples/README.md).
The saved records were prepared by Claude and reviewed by Codex. Passing the tests and
source checks does not measure model extraction quality or prove all commercial decisions
correct. No model call was made for this public sample. Fixed regional names and keyword
rules remain limitations, documented in the root README.
