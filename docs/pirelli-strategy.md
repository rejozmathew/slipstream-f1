# Published Pirelli strategy

This document is the normative description of Slipstream's published-strategy sidecar. Pirelli is an official pre-race baseline, not team intent or a guaranteed outcome. Slipstream adds only deterministic facts observed at the selected replay cursor. It does not invent a replacement plan.

## Evidence pipeline

1. The current-weekend server-owned coordinator uses the official Pirelli Formula 1 RSS feed as an optional fast path, the exact event archive page as the first per-meeting fallback, and the exact event/tag RSS when the archive is insufficient. A malformed shared RSS response cannot poison a sweep; one event failure belongs only to that meeting. It follows sparse pre-weekend, post-session, race-morning, final-pre-race, and post-race triggers, plus startup recovery for missing/stale evidence. A failed attempt is observable and retries after 30 minutes; it is not recorded as success.
2. Responses are archived immutably under `/data/.slipstream/pirelli/<meeting_key>/` with retrieval and source metadata.
3. Deterministic HTML/prose and structured extractors normalize compound nominations, ranked or unranked strategy options, published pit windows, explicit delta seconds/ranges, source-local conditions/caveats, concise compound/strategy outlook, other context facts, and optional native-text PDF tyre-bank rows. Strong sentence-local prospective Grand Prix strategy outranks incidental compound-selection and earlier Sprint/Qualifying recap language in the same official release; generic mentions of strategy do not. Exact-event nominations may inherit their proven event scope; releases with separate nomination triplets still require local meeting binding. Multi-event context retains section boundaries and fails closed when the target meeting cannot be proven. Obvious Practice/Qualifying-only and historical sentences are excluded from Race context unless the sentence states a Race implication.
4. Validation requires source-backed evidence. Strategy purpose and target scope are explicit: Practice/Qualifying prose cannot populate Race, Sprint cannot populate Race, and Race cannot populate Sprint. WEEKEND compound nominations are reusable only inside their meeting; UNKNOWN applicability fails closed.
5. Admission requires the selected `meeting_key`, target session, session scope, and `evidence_cutoff`. Strict model admission rejects a release retrieved after the cutoff unless source metadata proves that exact version existed by the cutoff. Every contributing child artifact must independently pass the same cutoff test; it cannot inherit the parent HTML page's timestamp.
6. The admitted baseline is supplied to the cursor-synchronized analytics builder. No browser code fetches Pirelli data.

OCR, image parsing, VLM/LLM extraction, and manual product transcription are deliberately absent. A missing machine-readable tyre bank is ordinary absence and never blocks Strategy.

The coordinator checks due work every 30 minutes. Its scheduled triggers are one hour after each session, six hours before the Race, 75 minutes before the Race, and two hours after the Race. A failed attempt retries after 30 minutes. The importer uses verified event tag aliases when the schedule and Pirelli use different names, including Mexican Grand Prix and Brazilian Grand Prix.

The `pirelli` object returned by `GET /api/v1/diagnostics` exposes the loop status and times. Per meeting it reports the attempt, completed sweep, last normalization success, trigger, error, discovered and normalized release counts, strategy option count, skips, and reasons. Docker logs report the same outcome and counts. `NO_ARTICLES`, `NO_USABLE_RELEASE`, and `NO_STRATEGY_OPTIONS` distinguish empty results from `STRATEGY_OPTIONS` and `FAILED`.

A Sprint/Qualifying recap can still contain prospective Grand Prix guidance. Explicit next-day Grand Prix identity and starting-tyre advice take precedence over the recap's session words. A preferred opening compound followed immediately by explicit second-stint alternatives and a one-stop description can form ordered options, while absent windows and rankings remain unspecified. A comparison describing the slower two-stop plan is not assigned to those one-stop options.

## Bundled seed and historical catch-up

`slipstream.pirelli.seed.v1` is a deterministic gzip-compressed distribution artifact containing validated normalized releases plus the minimal artifact provenance required by existing admission. It contains no raw HTML, PDF, image, article body, evidence excerpt, or text offsets. The runtime normalizer is `slipstream-pirelli-v5-adapted.7`. The bundled seed remains on `adapted.6` and is still accepted. Older immutable derivations remain on disk and consumers deterministically select the newer normalizer. The maintenance commands are:

```sh
slipstream renormalize-pirelli --data-root recordings --from-year 2017 --through-year 2026
slipstream refresh-pirelli-seed --data-root recordings --from-year 2017 --through-year 2026 --output src/slipstream/data/pirelli-seed-v1.json.gz
slipstream build-pirelli-seed --data-root recordings --from-year 2017 --through-year 2026 --output pirelli-seed-v1.json.gz
```

The product horizon is fixed at ten seasons (2017–2026 for this release). Explicit maintainer `--from-year`, `--through-year`, `--year`, and `--years` bounds make release builds reproducible; they are not normal runtime customization. `renormalize-pirelli` is offline. Exact-event discovery proof is retained as immutable derived provenance for later offline normalizer upgrades; a legacy archive without that proof is reprocessed only when its article text/title names the target event. `refresh-pirelli-seed` updates private metadata, re-normalizes local immutable sources, uses the normal backfill path for genuine gaps, and refuses an empty release seed. Build output records the requested `horizon`, exact `materialized` meeting/release contents, the current normalizer, and a legacy v1 `coverage` alias matching the horizon. It is canonical, integrity-hashed, and deterministic. Writable application startup only validates/imports the seed; it never runs the release workflow or scrapes ten years. Import writes individual immutable normalized records atomically, is idempotent after interruption/retry, and preserves an equal-source local release when its normalizer/fact/retrieval quality is newer or better. Seed failure is logged and startup continues.

After import, `PirelliHistoricalCoordinator` uses the same discovery → acquisition → normalization → validation → evidence-store path as runtime ingestion. It has one lock, attempts at most one historical Race meeting per low-frequency pass, re-normalizes obsolete covered meetings before using the network, persists attempt/failure/next-retry state, and prioritizes a selected missing meeting when available. `DEFAULT_PIRELLI_HISTORY_YEARS` is 10 and is shared by the coordinator and maintenance defaults; the normal API/CLI does not expose an override. Meeting/session discovery uses a separate small `.slipstream/pirelli-metadata.json` cache, so ten-season Pirelli discovery neither expands the independently configurable replay catalog nor requires historical timing downloads. Meetings ending within the current two-day window are left to the faster current-weekend coordinator. Late acquisition retains the existing cutoff rules and cannot manufacture strict provenance.

A selected historical priority wakes the protected initial delay and later six-hour cadence. Repeated requests for the same meeting remain idempotent under the single coordinator lock. The API reports `FETCHING`, or `RETRYING` while a retryable failure is in backoff, until a later analytics request observes `PRESENT`.

The production artifact for this release declares the 2017–2026 horizon and contains 69 meeting entries / 218 normalized releases. Its source-backed Race baseline is materialized for 66 of the 93 Race descriptors returned by the private metadata source (70.96774193548387%): 9 meetings have an explicit strategy, 46 have compound selection only, and 11 have useful context only. All 66 admitted Race baselines are `STRICT_MODEL`; none require the display-only tier. Three additional normalized meeting entries contain only post-race evidence and therefore correctly fail the Race cutoff. The metadata provider returned no Race descriptors for 2017–2022, so those seasons remain an explicit metadata-source gap rather than fabricated coverage. The complete release report and remaining 2023–2026 gap classification are recorded in [Pirelli V1 closure](pirelli-v1-closure.md).

The optional overtaking-difficulty, track-position-cost, and generic undercut context requested for evaluation remains deferred. The modern examples did not justify a compact high-precision pattern without broader language interpretation or source-specific rules. Explicit VSC conditions attached directly to an option are supported; no wider strategic implication is inferred.

## Evidence tiers

`PirelliEvidenceStore` tries the tiers in order:

1. `STRICT_MODEL`: each contributing artifact version is independently proven to have existed by the replay cutoff. The resulting baseline is model-admissible.
2. `DISPLAY_ONLY_OFFICIAL_HISTORICAL`: used only after strict admission is absent and only for approved official Pirelli hosts, correct meeting/session scope, and a known `published_at` no later than the cutoff. It is labelled `PUBLISHED PRE-RACE · ARCHIVED LATER` and sets `modelAdmissible: false`.

Display-only evidence may preserve official options and context for retrospective presentation, but `published_strategy.py` supplies no model-comparable options from it. It therefore cannot silently become a matching/diverged model relation or produce future windows.

## Published contract

`AnalyticsSnapshot.publishedStrategy` is authored in `src/slipstream/published_strategy.py` and uses model version `pirelli-published-strategy-v2`.

- `status`, `lifecycle`, and `modelVersion` describe the sidecar.
- `baseline` contains source/retrieval/cutoff metadata, `evidenceTier`, `modelAdmissible`, `provenanceLabel`, all published `options` in source order, physical `compoundSelection`, optional `tyreBank`, context facts, and an availability reason. Target-scoped source-backed Race context alone can be `PRESENT` with zero options; it remains official context, never fabricated team intent.
- each option preserves `rank`, `order`, stop count, compounds, published windows/deltas, conditions, and caveats;
- `drivers[number]` retains the API-v1 distinct-compound relation/window fields and adds the stop-preserving factual `actualStrategy`, the server-owned dry-tyre requirement, an authored Pirelli assessment/summary, and per-option factual stop-lap comparisons;
- `fieldFacts` contains only cursor-valid contextual statements such as rainfall or an active SC/VSC overlapping a published window.

Ranks are `FASTEST_PUBLISHED`, `EQUIVALENT_FASTEST`, `ALTERNATIVE`, `CONDITIONAL`, and `UNRANKED`. Orders are `ORDERED`, `ANY_ORDER`, `PARTIALLY_ORDERED`, and `UNKNOWN`. The UI must not rename these to Primary/Alternate or choose the first equivalent option.

## Deterministic derivation

The legacy relation removes consecutive repeats from observed compound history and prefix-compares only `ORDERED` published options. Those compatibility fields are unchanged:

- one matching prefix: `MATCHING_ONE`;
- multiple matching prefixes: `MATCHING_MULTIPLE`;
- evidence conflicts with every comparable option: `DIVERGED`;
- options exist but do not define a comparable order: `NOT_COMPARABLE`;
- factual terminal lifecycle: `TERMINAL`;
- absent baseline or compound evidence: `UNKNOWN`.

Every declared transition window for every compatible option remains in the contract. A window whose corresponding compound transition is already observed is `COMPLETED`; otherwise its state relative to the factual current lap is `BEFORE`, `ACTIVE`, `PASSED`, or `UNKNOWN`. Final/chequered state retains the baseline for retrospective comparison but publishes no live/future windows or action language. Terminal drivers likewise receive no future action. Rain leaves the dry baseline visible while explicitly stating that it is not directly applicable. SC/VSC overlap states only that neutralization and a published window coincide; it never claims a cheap, optimal, or free stop.

The product-facing `actualStrategy` starts from normalized pit events at the inclusive cursor. It appends every factual new compound, including a repeat, so sequences such as `S → S` and `M → M → H` preserve the actual stops, including after a driver stops. `completedStops` and `observedStops` count the available normalized pit observations, and `stopLaps` records their factual laps. Canonical `pit_count` may increment at pit entry, so it cannot independently establish another completed stop. `evidenceComplete` additionally requires reconciliation with that counter and known compounds. The first compound comes from the first event's previous compound or earliest lap evidence; without pit events, current compound can identify the initial stint. An event's missing new compound stays null, rather than borrowing the current tyre or a future stint. Missing or conflicting evidence stays incomplete and produces `UNKNOWN` rather than a fabricated sequence.

For each ordered Pirelli option, factual compounds and stop laps author one of: `STILL_APPLICABLE` before the required stop; `ALIGNED` when the completed compounds and every published stop bound align; `SAME_COMPOUNDS_DIFFERENT_TIMING`; `SAME_COMPOUNDS_TIMING_UNKNOWN`; `EXTRA_SAME_COMPOUND_STOP`; or `NO_MATCH`. Unordered, display-only, and incomplete cases remain `NOT_COMPARABLE`, `REFERENCE_ONLY`, or `UNKNOWN`. The legacy relation and these product-facing assessments have separate meanings and must not be substituted for each other.

`ANY_ORDER`, `PARTIALLY_ORDERED`, and `UNKNOWN` options remain visible as published context but are not prefix-compared. The UI uses a non-directional separator for `ANY_ORDER` and never silently selects the first option or first window when several remain compatible.

A display-only baseline follows the same presentation/provenance contract but is deliberately excluded from the comparable option set. Current race facts remain authoritative regardless of Pirelli tier.

Backward and forward seeks rebuild `RaceState`, session evidence, and this sidecar from the inclusive replay cursor. Request order and wall-clock time do not affect results.

## Presentation semantics

The shared compound-badge vocabulary is semantic across Pirelli, Timing Tower, Driver, Battle, Race Now, TV, and pit transitions: Soft is red, Medium yellow, Hard white, Intermediate green, and Wet blue. Driver surfaces present actual tyre strategy first and Pirelli strategy second. Timing Tower Strategy mode presents actual tyre strategy and the last factual stop only. The server-owned dry-tyre requirement is `UNSATISFIED`, `SATISFIED`, `NOT_APPLICABLE`, or `UNKNOWN`. Only `UNSATISFIED` becomes an actionable warning; `UNKNOWN` never infers one. Directional arrows represent source-published or factually observed order; they are not an inferred preferred strategy. Replay clients re-request analytics only while Weekend Context is preparing or the Pirelli baseline is `FETCHING`, and stop once it becomes `PRESENT` or another stable state.

## Parser corpus result

The supplied 17-source corpus was evaluated once before and once after the bounded generic correction on 2026-08-22. Windowless shorthand for an exact compound sequence was previously retained beside a later, more specific windowed extraction. The parser now drops the weaker duplicate when sequence and order match.

After the correction, 12 artifacts were measurable with no evaluation errors: 17 facts extracted, 51 expected, 15 exact, 2 false positives, 88.24% exact precision, and 29.41% exact recall. The 2023 Australia case has no remaining false positives. The two remaining false positives are legacy 2020 Sakhir/Bahrain prose and are returned with `NEEDS_REVIEW`; conservative abstention and incomplete legacy recall remain known limitations.

A separate bounded live check on 2026-08-22 used four official modern pages: 2025 Abu Dhabi and 2026 China headline one-stop options/windows were captured; 2026 Austria captured the explicit Medium-Hard-Hard route but omitted its prose-only Soft-Medium-Hard alternative window; 2026 Hungary captured the two explicitly hyphenated slower alternatives but omitted the cross-sentence main one/two-stop constructions. These omissions remain explicit `NEEDS_REVIEW`, not fabricated facts. This was a sanity sample, not a corpus-wide recall claim.

## Acceptance coverage

| ID | Coverage |
| --- | --- |
| P1-P4 | Published option/rank/order contract and non-comparable ANY_ORDER behavior in `tests/test_published_strategy.py` |
| P5-P7 | Absent baseline and optional tyre-bank contract/component omission |
| P8-P10 | One/multiple/diverged observed-path relations and compatible option IDs |
| P11 | Terminal relation suppresses windows |
| P12-P14 | Pure cursor inputs, deterministic rebuild, and final-window suppression |
| P15-P16 | Rain and SC/VSC field facts without optimal-stop claims |
| P17-P19 | Meeting/session/cutoff admission tests in `tests/test_pirelli.py` |
| P20 | Frontend static contract test confirms no direct Pirelli fetch |
| P21 | Australia three-leg and weaker-shorthand regression tests |
| P22-P23 | Render test excludes legacy Strategy Outlook, Primary/Alternate/Next, undercut, and Net Pit Loss surfaces |
| P24 | Physical C3/C4/C5 nomination remains separate from H/M/S display semantics |
| P25 | Exact-tag runtime feed -> discovery -> ingestion -> archive/store -> published baseline in `tests/test_pirelli_runtime.py` |
| P26 | Race/Sprint purpose isolation and meeting-scoped WEEKEND nomination reuse through discovery+ingestion |
| P27 | Child-artifact cutoff proof, failed-refresh retry/observability, and a persisted PRESENT state matrix |
| P28 | Offline older-normalizer → adapted.6 repair preserves the old derivation and builds/imports a current non-empty seed |
| P29 | Exact 69-meeting/218-release bundled manifest, semantic sidebar-contamination guard, deterministic compressed hash, multi-season representatives, and seed-only clean-install API acceptance for Dutch 2026 and Canada 2026 |
| P30 | Prioritized Canada-missing self-backfill becomes PRESENT without restart |
| P31 | Event-specific RSS, exact-event nomination inheritance, Race context filtering, and multi-event isolation |
| P32 | Miami 2026 deliberately removed from a production-seed copy, then immediately prioritized for self-backfill from `FETCHING` to `PRESENT` without restart, with honest client polling termination |
| P33 | Stop-preserving `S→S` and `M→M→H` actual strategy, no-stop applicability, inside/outside Pirelli timing, incomplete evidence, and dry-rule presentation |

M3.5 product Strategy surfaces pair this admitted baseline with factual `raceRead` fields (current tyre and completed-stop distributions, observed compound sequences, stint context, dry-requirement landscape, recent pits, and factual pace/population context). They remain useful when no Pirelli baseline is present. Legacy projection-heavy `raceStrategy` fields remain wire-compatible but are not read by Strategy/Session/Driver/TV product components. Automated tests cover those ownership boundaries; final visual/product acceptance still requires human replay inspection.
