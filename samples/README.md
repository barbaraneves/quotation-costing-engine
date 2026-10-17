# Example Documents

A fictional four-person trip runs from September 10 to 19, 2028, through Namibia,
Botswana and Zambia. Dunefield Journeys is the invented booking company; suppliers,
people and prices are fictional. Place names and airport codes are real.

The example includes a booking, a tariff sheet and an email changing two hotel rates.
The saved extraction was **written manually by Claude and reviewed by Codex**. No model
was called to produce it. This makes the costing demonstration reproducible without
credentials, but it does not measure extraction quality.

## Files

| File | Purpose |
|---|---|
| [Booking](documents/Operational-Quotation-DFJ-2028-0914.txt) | Fifteen services for four travelers over nine nights, without prices. |
| [Tariff sheet](documents/Supplier-Tariff-Sheet-DFJ-2028-A.txt) | Room, transfer and activity prices, seasonal bands and written conditions. |
| [Supplier email](documents/Supplier-email-Quiver-Tree-House-2028-rates.txt) | Two hotel rates effective for arrivals from March 1, 2028. |
| [Manual snapshot](extraction.json) | Source-file hashes, `origin: manual`, and typed extraction records. |
| [Costed output](../output/sample-quotation.json) | The reproducible result, including every unresolved line and review item. |

## Run It

Install the dependencies as described in the [root README](../README.md), then run:

```bash
python -m src.run_cli samples/documents --snapshot samples/extraction.json --out output/sample-quotation.json
```

No credentials, cache or PDF reader are needed. The command checks source-file hashes
and citations before costing, rejects unknown fields, and fails on validation warnings. It refuses changed input files rather than silently applying
old extraction records. Classification and model extraction are skipped on this path.

## Cases and Results

| Lines | What the example demonstrates | Reviewed result |
|---|---|---|
| L01, L02, L12, L15 | Ordinary supported charges | Arrival assistance, two airport transfers and a guided tour are priced from the sheet. |
| L03 | Written supplier override | Two rooms for two nights at USD 205.00, totaling USD 820.00; the sheet still says USD 185.00. |
| L04 | Mismatched pickup | The airport-origin tariff is applied provisionally to a hotel pickup and requires confirmation. |
| L05 | Conditional luggage charge | USD 55.00 requires review: the party has four travelers, below the five-person condition, and luggage volume is unknown. |
| L06 | Overlapping seasonal dates | September 14 belongs to both bands. Two chalets over three nights cost USD 2,460.00 or USD 2,710.00. |
| L07 | Per-person, per-night levy | Four travelers times three nights times USD 25.00 = USD 300.00. |
| L08, L11 | Flights excluded from the sheet | Both remain unpriced and require live fares. |
| L09 | Complimentary transfer | USD 0.00; the source condition is a stay of at least two nights, which this booking meets. |
| L10 | Per-person-sharing accommodation | Four travelers times two nights times USD 1,150.00 = USD 9,200.00, regardless of the two-room count. |
| L13 | Missing room type | River Family Room is absent; the engine does not substitute River Room or Garden Family Room. |
| L14 | Expired tariff | The 2027 cruise price is shown as expired for the 2028 booking and requires confirmation. |

The complimentary handler does not generally enforce eligibility conditions. This example's
stay satisfies the written rule, verified against the booking; that is narrower than proving
the handler safe for other bookings. See the root README for other limitations.

## Verification

| Check | Observed result |
|---|---|
| Manual extraction | 15 services, 17 rate rows, 6 notes, 2 emailed overrides. |
| Quote and output checks | 0 errors, 0 warnings. |
| Output | 15 lines, 8 review items, 3 unpriced lines. |
| Resolved subtotal | USD 10,045.00. |
| Range over priced lines | USD 14,360.00 to USD 14,610.00. |
| Separate deterministic classification check | Booking 1.00, tariff sheet 1.00, email 0.95; no model calls. These are rule scores, not measured accuracy. |

The resolved subtotal excludes all reviewed figures. The range includes reviewed point
estimates and both readings of the seasonal boundary, but excludes three unpriced services.
It is **not a bound on the final quotation total**.

The snapshot integration test checks the arithmetic, quantities, source validation and
agreement with the committed output. Unit fixtures use separate invented records to test
individual behaviors. None of these checks measures how a model would extract the documents.

Source quotes are compared after whitespace normalization. A matched quote establishes
that text occurs in a source, not that every field was attached to the correct service.
The season records cite the table row; their validity dates also depend on the table headers,
which were inspected separately. File hashes detect changed sources, not reasoning errors.
