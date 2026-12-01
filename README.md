# Quotation Costing Engine

A destination management company already knows what was booked for a trip, but the prices
are scattered across contracts, rate sheets and supplier messages. A consultant normally
joins those facts by hand in a spreadsheet, one service at a time.

This engine automates that join. It produces one line for every booked service, cites the
source of each selected unit rate, calculates the line cost in code, and lists every decision a human
must still resolve before the quotation can be sent.

## The Problem

The facts needed to price a trip live in different documents:

| Input | What it answers | What it does not answer |
|---|---|---|
| Operational quotation | What was booked, for whom, where and when | What it costs |
| Supplier rate pack | Contracted prices, units, validity dates and rules | Which booking line each rate belongs to |
| Supplier correspondence | Corrections and overrides | Whether the rest of the pack is still current |

Automation must join them without hiding uncertainty. A rate read from a current contract,
an expired rate and a rate inferred from conflicting documents must not look equally safe.

A line has only three honest outcomes:

- **Priced:** the documents support one defensible value.
- **Ambiguous:** the documents support several values; the output keeps the options.
- **Unresolved:** the documents support no value; the line stays unpriced.

The design goal is not to price every line. It is to avoid a confident, tidy, wrong number.

## The Pipeline

```mermaid
flowchart TB
    subgraph INPUTS["Inputs"]
        direction LR
        Q["Operational quotation<br/>what was booked; no prices"]:::input
        R["Supplier rate pack<br/>prices, units, dates and rules"]:::input
        M["Supplier correspondence<br/>corrections and overrides"]:::input
    end

    subgraph READ["Read"]
        direction TB
        C["1. Classify each document<br/>with deterministic signals"]:::det
        CF["Model fallback<br/>only if classification is unclear"]:::llm
        X["2. Extract typed records<br/>copy values; do not calculate"]:::llm
        C -.->|unclear only| CF
        C --> X
        CF --> X
    end

    subgraph DECIDE["Decide"]
        direction TB
        J["3. Match each booked service<br/>to a compatible rate, or refuse"]:::det
        K{"What do the documents support?"}:::det
        P["One value<br/>calculate quantity × rate"]:::det
        A["Several values<br/>keep every supported option"]:::review
        U["No value<br/>leave the line unpriced"]:::review
        V["4. Validate values, citations<br/>and output invariants"]:::det
        J --> K
        K -->|one| P
        K -->|several| A
        K -->|none| U
        P --> V
        A --> V
        U --> V
    end

    subgraph OUTS["Output"]
        direction LR
        L["Costed lines<br/>value + confidence + why + source"]:::output
        N["needs_review<br/>owner + field + issue + next action"]:::output
        T["Honest totals<br/>resolved + partial range + unpriced"]:::output
    end

    Q --> C
    R --> C
    M --> C
    X --> J
    V --> L
    V --> N
    V --> T

    classDef input fill:#ffffff,stroke:#68706b,color:#252b28
    classDef det fill:#eef1ef,stroke:#7c8c84,color:#252b28
    classDef llm fill:#3a4842,stroke:#252b28,color:#ffffff
    classDef review fill:#f6f1f0,stroke:#bd8d87,color:#8d6662
    classDef output fill:#ffffff,stroke:#4f6158,color:#252b28

    style INPUTS fill:#ffffff,stroke:#e6d6d3,color:#434a46
    style READ fill:#ffffff,stroke:#3a4842,color:#3a4842
    style DECIDE fill:#ffffff,stroke:#e6d6d3,color:#434a46
    style OUTS fill:#ffffff,stroke:#4f6158,color:#4f6158
```

*The same diagram as an image, for viewers that do not render Mermaid:*
[`docs/pipeline.png`](docs/pipeline.png)

**Forest green is where the model may read language. Gray-green is deterministic. Rose means
the system refuses to collapse uncertainty into one value.** The boundary is deliberate:

- Classification uses ordinary document signals first and asks the model only when they are
  inconclusive.
- Extraction uses the model to copy messy text and tables into typed records.
- Matching, precedence rules, quantity semantics, arithmetic, confidence and validation are
  code. The model cannot choose a convenient rate or repair a contradiction.

The three sample documents classify without a model call. Extraction batches their text
into one request, with retries if the response cannot be parsed or validated. Everything
after extraction is reproducible from the saved records. The included snapshot was
prepared manually; its checks are separate from any evaluation of model extraction.

## How One Line Is Costed

For each booked service, the engine follows the same sequence:

1. Read the booked service, dates, supplier, count and written unit.
2. Reject incompatible room types and charging units; compare location and route.
   Some route or location mismatches keep a provisional price and require review.
3. Apply written precedence, validity, season and supplement rules.
4. Keep one value, several supported options, or no value at all.
5. Calculate the charged quantity and line total with `Decimal`.
6. Attach confidence, reasoning and source provenance, then create any `needs_review` item.
7. Validate the cited values and the complete output before writing JSON.

The language model supplies records to this sequence. It does not make any of its decisions.

## Run the Demo Without a Key

The example uses fictional suppliers and manually transcribed records. It demonstrates
matching, costing and validation; it does **not** demonstrate model extraction accuracy.
The documents are plain text; this demo needs neither a PDF reader nor credentials.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m src.run_cli samples/documents --snapshot samples/extraction.json --out output/sample-quotation.json
```

The snapshot command checks the exact source-file hashes, validates the saved records
and their citations, then runs the deterministic engine. Unknown fields and any validation
warning or error stop this curated-snapshot path. It skips classification and
model extraction, never reads the extraction cache and never calls a model. Changed,
missing or additional source documents cause an error. A snapshot is an explicit input,
not a cache entry presented as a model result.

See [samples/README.md](samples/README.md) for the cases, measured output and limitations.
The reviewed output is also available in [output/sample-quotation.json](output/sample-quotation.json).

## Extract Your Own Documents

To run classification and extraction with a model, configure your own Azure endpoint,
key and deployment in an ignored `.env` file:

```bash
cp .env.example .env
# Fill in your own credentials, then:
python -m src.run_cli samples/documents --refresh --out output/model-quotation.json
```

This is a separate online run. The public sample has not been evaluated through model
extraction, and no runtime or accuracy claim is made for that path. Extraction batches
classified documents; classification fallback and retries may add model calls.

After an online run, `--offline` can reuse its matching cache without calling a model:

```bash
python -m src.run_cli samples/documents --offline --out output/model-quotation.json
```

Unlike `--snapshot`, `--offline` requires a matching local cache and fails if none exists.
Caches are keyed on document text and extraction prompts and are not included here.
For different inputs, replace `samples/documents` with your folder. PDF inputs require
Poppler's `pdftotext` (`apt install poppler-utils` or `brew install poppler`). TXT, Markdown
and EML inputs do not.

Local verification uses **Python 3.14**. CI targets **3.12 and 3.14**; see the workflow
results for the versions that have actually passed on GitHub.

## API

```bash
python -m uvicorn src.main:app --reload   # http://localhost:8000/docs
python -m src.export_openapi             # regenerate api/openapi.json
```

The API runs the normal classification and extraction pipeline; the snapshot shortcut is
CLI-only. `api/openapi.json` is the generated contract for Postman, Insomnia or Hoppscotch.
See [api/README.md](api/README.md). Treat this as a local demonstration API: authentication,
request limits and deployment hardening are outside its current scope.

## Reading the Output

Each output line keeps the booked facts beside the pricing decision. A unit rate read from a
document is a **figure**: value, confidence, reason, source locator and original quote. A line
total is calculated; its `why` records the formula while the cited unit rate stays beside it.
If anything still needs a decision, `review` links the line to one actionable finding.

This is an illustrative shape, not a case from the supplied documents:

```json
{
  "id": "L01",
  "service": "Supplier - booked service",
  "quantity": 6,
  "unit": "per unit per night",
  "unit_rate": {
    "value": 100.0,
    "confidence": "assumed",
    "why": "The rate matches, but one booking condition still needs confirmation.",
    "source": "rate-pack.pdf - page 2, line 14",
    "quote": "Booked service 100.00 per unit per night"
  },
  "line_total": {
    "value": 600.0,
    "confidence": "assumed",
    "why": "6 charged units × 100.00."
  },
  "review": ["R-001"]
}
```

### Every Key

| Key | Meaning |
|---|---|
| `quotation_ref` | The reference printed on the operational quotation. |
| `currency` | Currency of every figure in the file. There's only one. |
| `travellers` | Number of travelers, which drives every per-person quantity. |
| `lines[]` | One entry per booked service. |
| `lines[].id` | Stable reference, e.g. `L04`. `needs_review` points back at these. |
| `lines[].date` | Date of the service. For a stay, the arrival date. |
| `lines[].service` | Supplier and service as booked. |
| `lines[].quantity` | How many units are charged. Not always what the quotation printed. |
| `lines[].unit` | What one unit is, taken from the rate that priced the line. |
| `lines[].unit_rate` | The rate, as a figure. |
| `lines[].line_total` | Quantity times rate. Its `why` states the calculation. |
| `lines[].review` | Ids of the `needs_review` items this line raised. Absent if none. |
| *figure* `.value` | The amount. **Absent when the figure is unresolved or ambiguous.** |
| *figure* `.confidence` | How it was arrived at. Seven values, below. |
| *figure* `.why` | Why this value and why this confidence, citing the rule that applied. |
| *figure* `.source` | On document-read figures, the document plus page and line. |
| *figure* `.quote` | On document-read figures, the original text carrying the value. |
| *figure* `.options` | Only on `ambiguous` figures: the readings the documents allow. |
| `needs_review[].id` | Stable reference, e.g. `R-006`. |
| `needs_review[].severity` | `blocking` (can't be sent), `material` (money turns on it), `advisory`. |
| `needs_review[].lines` | Every costed line this affects. One issue is reported once. |
| `needs_review[].supplier` | Who has to be asked. |
| `needs_review[].field` | Which field is in doubt, e.g. `unit_rate` or `quantity`. |
| `needs_review[].issue` | What's wrong, and why the documents can't settle it. |
| `needs_review[].resolution` | What a human should do about it. |
| `needs_review[].exposure` | Money at stake between the possible readings. |
| `totals.resolved` | Sum of the lines that priced with no doubt attached. |
| `totals.low` | Total if every ambiguity resolves to the cheaper reading. |
| `totals.high` | Total if every ambiguity resolves to the dearer reading. |
| `totals.unpriced_lines` | Lines with no rate at all. Excluded from every figure above. |
| `totals.statement` | Plain-English statement of what these totals are and aren't. |

A key with nothing to say is left out rather than written as `null`; a line with no
doubts attached stays clean to read.

### Confidence

| Value | Meaning |
|---|---|
| `contracted` | Taken from a matching pack rate, with no detected conflict. This does not verify a signature. |
| `superseded` | A written precedence rule selects the supplier correspondence over the pack. |
| `derived` | A documented rule was applied, rather than a rate read directly. |
| `assumed` | An assumption was needed. It's stated in `why`. |
| `expired` | The rate exists, but its validity doesn't reach the travel date. |
| `ambiguous` | The documents support more than one value. Both are in `options`. |
| `unresolved` | No rate could be established. The figure carries no value at all. |

A label rather than a score, because `0.6` doesn't tell you whether the problem is an
expired tariff or a guessed transfer direction, and those get fixed in different ways.
A calculated line total inherits the **weakest** confidence of the inputs used to build it.

### Totals

There's no single headline number, because the documents don't support one. `resolved`
covers only lines that priced cleanly and raised no review. `low` and `high` bracket the
explicit ambiguities among priced lines while retaining the current point estimate for other
reviewed figures. Every unpriced line is excluded. The range therefore is **not a bound on
the eventual total**: missing prices and reviewed point estimates can still move it.

## Tests

```bash
python -m pytest -q
UPDATE_GOLDEN=1 python -m pytest tests/test_golden.py  # accept a reviewed output change
```

No API calls or private documents needed. Unit fixtures in `tests/conftest.py` build a
small trip in code (a supersession, an overlapping season boundary, a room type missing
from the pack, a flight, and a per-person-sharing suite); the suite runs on a clean
clone.

| File | What it pins |
|---|---|
| `test_resolver.py` | The matcher's **refusals**: a room type not in the pack never borrows a similar one, a per-pax charge never takes a per-group rate, a supplement never takes a room rate, and two equally good rates are a tie rather than a winner. |
| `test_rules.py` | The pack's rules and the arithmetic they drive: per-person-sharing multiplies by travelers not rooms, overlapping season bands both match the shared date, expired validity is reported as expired. |
| `test_engine.py` | End-to-end costing: correspondence beats the pack, a missing room type is never priced, an ambiguity becomes a range, air is never priced, nothing is dropped or invented. |
| `test_engine.py::test_the_supersession_review_states_which_document_is_stale` | The review explains the chronology correctly for earlier, later, equal, missing and unreadable dates. |
| `test_validation.py` | A fabricated amount is fatal; a citation assembled from two places is only a warning; whitespace in a layout PDF doesn't break verification. |
| `test_classification.py` | The three document kinds are told apart with no model call, filenames lose to content when they lie, and an unrecognisable document isn't guessed at. |
| `test_snapshot.py` | Saved records run without network or the model graph; changed sources, missing citations and invalid snapshots are rejected. |
| `test_golden.py` | The whole costed output, compared against `tests/golden/fixture-quotation.json`. Any change in a value, a confidence or a sentence shows up as a diff. |

The unit tests each pin one behavior; the golden file pins all of them together, which is
what catches the changes nobody thought to write a test for.

## What Validation Checks

`src/validation.py` runs on every pass, and is itself covered by tests.

1. **Every amount must appear in a source document.** The model transcribes amounts as
   verbatim strings. A value absent from every source fails this check; a value present
   somewhere in a document can still be associated with the wrong service.
2. **A citation assembled from two places is reported.** When a model reads a table and
   stitches a row to its column header, the figures are real but the quote isn't literal.
   That's a warning, not a failure.
3. Every booked service appears exactly once. Nothing dropped, nothing invented.
4. Every priced unit rate carries document provenance; every calculated total states its formula.
5. Every non-firm line is checked for a `needs_review` link.
6. Accommodation nights account for the length of the trip.

Provenance is **computed, not claimed**: the quote is searched for in the documents, and the
locator comes from where it was found, not from what the model said it read.

## Layout

```
src/
  graph.py              the pipeline, as a LangGraph
  models.py             Confidence, Figure, CostedLine, NeedsReviewItem, Totals
  classification/       signals first, then the model only if they're inconclusive
  extraction/           document reading, schemas, prompts, the model client
  costing/              rules, resolver, engine, review. No model anywhere below here
  validation.py         the checks above
  main.py               FastAPI
  run_cli.py            the script-and-a-file path
  snapshot.py           verified saved records, without a model or cache
api/                    generated OpenAPI contract and client import instructions
tests/                  behavior tests and a golden file, fixtures built in code
samples/                example documents, their coverage and verification status
```

`AI-COLLABORATION.md` records how this was built with AI assistance, including where it got
things wrong.

## Limits

This is a regional costing prototype. Route checks recognize a fixed set of southern
African city names and airport aliases; they are not a general geocoder. Commercial
conditions are interpreted by keyword rules; unfamiliar wording can be missed.
The complimentary-transfer handler reports the nearby stay length but does not enforce
every eligibility condition; its zero price needs to be checked against the source rule.
The matcher is conservative about room types but does not understand every supplier
naming convention. Documents with multiple currencies need a different data model.

Quote checks establish that text and amounts occur in the inputs. They do not establish
that extraction found every fact, assigned it to the right service, or captured all
conditions. Hashes bind a snapshot to files; they do not prove semantic correctness.
Human review of the records and unresolved commercial questions remains necessary.
