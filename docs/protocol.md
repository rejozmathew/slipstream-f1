# Protocol and data conventions

This document defines the compatibility boundary between source adapters, canonical state, and downstream clients. It describes the current version 1 behavior; it is not a promise that every possible field is already populated by every source.

## Versioning

- Canonical state contains `schema_version: 1`.
- HTTP and WebSocket routes use `/api/v1/`.
- Transport envelopes contain `v: 1`.
- Raw recording formats include their major version in the `format` value.

Adding optional fields is compatible within version 1. Removing a field, changing its meaning, or changing a required type requires a new major version. Clients must ignore unknown object fields and unknown event types.

## Replay catalog calendar metadata

Catalog sessions optionally expose `roundNumber` (a positive championship round) and `isCancelled` (explicit source cancellation). Round numbers come from the public Jolpica season schedule, matched only to an unambiguous Grand Prix Race on the same UTC date. Sprint and testing sessions never establish a round; a matched weekend shares its round across sessions. Cancellation always suppresses a round assignment. Missing/ambiguous metadata stays unnumbered.

Replay pickers order each season by round, with cancelled weekends and testing in separate groups. If any regular weekend lacks round metadata, that group's calendar dates determine order, keeping gaps in their correct place. A year change opens the first regular weekend; metadata refresh does not reset the selected session. TV uses the same ordering and labels.

The optional calendar request has an eight-second timeout, runs only during the existing background catalog refresh, and cannot prevent session metadata from refreshing. A failure drops round labels for that refresh and retains date ordering. Legacy catalogs receive one metadata upgrade; normal catalog freshness then applies.

## Canonical state

`RaceState` is the normalized contract used by the terminal, REST API, WebSocket, and browser. Provider response shapes must not appear in it.

`session.session_kind` distinguishes `practice_1`, `practice_2`, `practice_3`, `qualifying`, `sprint_qualifying`, `sprint`, `race`, and `unknown`. `session.layout_family` maps those discovered kinds to the shared `practice`, `qualifying`, `race`, or `unsupported` presentation family. Catalog entries expose the same values as `sessionKind` and `layoutFamily`.

Practice and Qualifying source-clock facts use `session.qualifying_phase` (`Q1`, `Q2`, `Q3`, `SQ1`, `SQ2`, `SQ3`, or `UNKNOWN`), `session.session_clock`, `session.session_clock_running`, and stable `session.eligible_field_size`. Driver facts add source-observed `activity` (`ON_TRACK`, `IN_PIT`, or `UNKNOWN`), `progress_observed_at_lap`, `qualifying_eliminated`, session-end `qualifying_results`/`qualifying_phase_reached`, and `tyre_usage` (`NEW`, `USED`, or `UNKNOWN`).

F1 provider lifecycle is split into current `source_condition` (`RUNNING`, `IN_PIT`, `STOPPED`, `RETIRED_INDICATED`, or `UNKNOWN`), raw/current `source_retired` and `source_stopped` booleans, and irreversible `classification` (`FINISHED`, `DNF`, `DNS`, `DSQ`, or an authoritative `RETIRED`). Explicit false and positive progress may recover a current condition. STOPPED and RETIRED_INDICATED are not final classification; final facts never project backward. `status` remains a compatibility projection. `NO_RECENT_PROGRESS` is not derived in M3.5.

Session control is deliberately split across factual axes. `session.status` is `SCHEDULED`, `RUNNING`, `SUSPENDED`, `FINISHED`, or `UNKNOWN`. `session.control_status` is `NORMAL`, `RED_FLAG`, `SAFETY_CAR`, `VSC`, `VSC_ENDING`, `CHEQUERED`, or `UNKNOWN`. `session.marshal_status` is `ALL_CLEAR`, `YELLOW`, `RED`, or `UNKNOWN`. Server-authored `session.display_status` applies global UI precedence: suspended/red flag, then Safety Car/VSC, then marshal red/yellow, then user-facing `GREEN` for all-clear. It may deliberately be `UNKNOWN`/omitted when a source proves a red-flag event but cannot prove the later sporting endpoint; clients must not synthesize GREEN/YELLOW from marshal changes in that case. The compatibility field `track_status` mirrors effective state for older consumers; new clients use `display_status`.

```text
RaceState
|-- schema_version
|-- updated_at
|-- session
|-- circuit
|-- weather
|-- drivers[number]
`-- race_control[]
```

Normalized events preserve `source`, `occurred_at`, and optional `received_at`. Event ordering is determined by parsed timestamps, not JSON array order or textual timestamp formatting. Replay seeks and CLI `--at` snapshots include events occurring exactly at the target timestamp.

Source/event timestamps use ISO 8601. Canonical event times are UTC; `session.local_time` intentionally carries the circuit offset derived from `gmt_offset`.

Practice drivers expose additive `best_lap_delta_to_leader` and `best_lap_delta_to_ahead` strings, authored by the reducer from classified best laps at the same cursor, plus their availability entries. Neither field changes Race `gap_to_leader` / `interval_to_ahead` or Qualifying benchmark semantics. P1 and missing/ambiguous comparisons remain null.

## State envelopes

REST state responses and WebSocket snapshots use:

```json
{
  "v": 1,
  "seq": 123,
  "type": "state.snapshot",
  "sessionTime": "2023-09-17T13:30:00+00:00",
  "sourceTime": "2023-09-17T13:30:00+00:00",
  "playback": { "playing": false },
  "data": { "schema_version": 1 },
  "analytics": { "type": "analytics.snapshot", "schemaVersion": 1 }
}
```

`seq` is the number of normalized events applied to the snapshot. `sessionTime` is the viewer's replay playhead. `sourceTime` currently follows the same clock and is reserved for distinguishing source receipt time later.

Replay WebSocket snapshots include `playback.navigationGeneration`, a per-controller counter incremented after each successful seek, relative seek, step, delay, or reset. Ordinary playback leaves it unchanged. Clients use this acknowledged generation to seed story presentation silently at the destination; incrementing a local generation only when sending a command is insufficient because a buffered pre-command snapshot may arrive first.

`analytics` is optional and additive. Replay and live WebSocket snapshots include it when the analytics service is available. It is always reconstructed at the same inclusive `seq` and `sessionTime` as `data`; it is not part of canonical `RaceState`.

The first replay WebSocket snapshot additionally carries `metadata`, `capabilities` and `playbackReady: true`. It represents the official start or requested `seq`, never a transient final state. Complete reconstruction and evidence preparation begin after this snapshot. Clients enable controls only after a valid state envelope and keep timing-initialization errors separate from successful catalog polling. Reconnects can pass `seq`; REST fallback uses `at=start` or the last confirmed `seq`. `GET /api/v1/state` without a cursor retains its legacy final-state behavior.

Live envelopes additionally carry `mode: "live"` and a `live` object containing transport `status`, authoritative product `phase`, `connected`, `stale`, `sequence`, `lastReceivedAt`, `error`, `replayReady`, `finalRecording`, and cursor-scoped `positionMode`. Viewer transport fields are effective `delaySeconds`, `requestedDelaySeconds`, `availableDelaySeconds`, `paused`, source `edgeTime`, `navigationGeneration`, and optional `notice`. `playback.playing` reflects the private viewer's pause state. Product phases are `PRE_EVENT`, `CONNECTING`, `LIVE`, `STALE`, `RECONNECTING`, `FINALIZING`, `COMPLETE`, `REPLAY_READY`, and `UNAVAILABLE`. A live socket whose selected session becomes replay-ready sends one final `mode: "replay", handoff: "REPLAY_READY"` snapshot from the refreshed replay resource, then closes normally. The client retains the selected session and reconnects in Replay mode.

## HTTP API

If a new scheduled session takes over without an overall completion packet for the old session, existing live viewers retain the old canonical state as `STALE`. Its unfinished journal remains incomplete; no sporting completion or `REPLAY_READY` handoff is invented. A retained viewer receives optional `live.nextSessionKey` only after consuming its old tail at its own delay. Follow Live may then advance; explicit session selections remain selected.

Catalog entries and replay metadata include optional `recordingVersion`, an opaque local file identity sampled from filename, size and modification time. Automatic reconnects send the saved identity as the `recording_version` query parameter alongside `seq`, through both WebSocket and REST. A mismatch resets to official start in that same response; a match preserves the cursor. Opening metadata describes the same frozen resource as the state. Unknown identities are not automatically resumed. Legacy explicit `seq` requests without a version remain supported. Analytics requests with a mismatched `recording_version` receive HTTP 409; successful REST analytics include the selected `recordingVersion`, and analytics caches are scoped to it.

On startup, unfinished recent journals are validated for live recovery (inspecting recent catalog candidates, validating embedded session identity and completion evidence, and requiring upstream identity verification), while completed journals are separately published offline without requiring an upstream connection. The offline scanner inspects at most three known numeric catalog sessions per batch, cycling through the inventory. Essential catalog refresh runs independently of optional Pirelli seeding; `initialization.status` (`ready`, `refreshing`, `retrying`) is reported separately from HTTP 200 responses, and optional seed failures do not block essential catalog availability.

| Route | Purpose |
| --- | --- |
| `GET /api/v1/catalog` | List known seasons, weekends, and sessions; identify the default session and whether downloads are writable |
| `GET /api/v1/state` | Return the final normalized state for a selected session resource |
| `GET /api/v1/capabilities` | Describe the selected source/session data capabilities |
| `GET /api/v1/replay` | Return replay and live availability separately, event/time bounds, live source state, and position mode |
| `GET /api/v1/driver-history` | Return one driver's normalized lap evidence on demand, outside high-frequency state snapshots |
| `GET /api/v1/story` | Page recorded story at a required inclusive `seq`, with optional recording identity and older-page offset |
| `GET /api/v1/analytics` | Return the versioned analytics sidecar at an optional inclusive `at` or `seq` cutoff and start non-blocking Weekend Context preparation |
| `POST /api/v1/download` | Download one finished catalog session into the recording directory |
| `GET /api/v1/jobs` | Return bounded in-process download job status |
| `GET /api/v1/diagnostics` | Return bounded collector counters, replay cache, initialization status and Pirelli refresh diagnostics |
| `DELETE /api/v1/replay` | Remove one session's rebuildable replay/timing artifacts while retaining durable context |
| `WS /api/v1/stream` | Create an independent replay controller or delayed-live cursor for one client |

Pass `session_key` as a query parameter where a session can be selected. Omitting it uses the library default.

`POST /api/v1/download?session_key=...` accepts only a known catalog session whose scheduled end is in the past and returns HTTP 202 with a job. Jobs report `QUEUED`, `DOWNLOADING`, `FINALIZING`, `AVAILABLE` or `FAILED`; duplicate active requests coalesce, failures can be retried, and downloads are serialized per instance. `GET /api/v1/jobs` returns `{v: 1, jobs: [...]}`. Job status survives browser refresh but not process restart. Successful publication refreshes the affected session without rebuilding the library.

`DELETE /api/v1/replay?session_key=...` removes supported canonical/raw timing recordings and rebuildable Weekend Context for exactly one session. Catalog metadata, circuit geometry, immutable Pirelli artifacts/releases, and the small source manifest remain. Attempting to delete an active session or a target with active/pending publication returns HTTP 409 Conflict. The catalog session immediately becomes `available: false` and can be downloaded again using the normal preferred-source path.

Fast catalog discovery may leave recording completeness uninspected. A download request verifies that selected artifact before treating it as already complete; an unknown or partial file cannot suppress acquisition solely because it exists. Cancellation of replay work waits for its active compute thread to finish before another command can mutate the same viewer controller.

`GET /api/v1/driver-history?session_key=...&driver_number=...` returns source-neutral completed-lap observations for Driver Focus and future analytics. It is an on-demand viewer endpoint rather than part of `RaceState`; consumers filter the returned evidence against the current replay time or cursor. An unavailable recording returns an empty evidence list with `available: false`.

The driver-history response also contains viewer-oriented `pitEvents`. A pit event keeps the observed pit lap, previous/new compound, stationary `stopDuration`, and complete `pitLaneDuration` independently. Missing values remain `null`; lane duration is never relabelled as stationary stop time.

`GET /api/v1/story?session_key=...&seq=...` requires a nonnegative inclusive event-count cursor. `offset` defaults to 0; `limit` defaults to 80 and accepts 1–100. It returns `type: "story.snapshot"`, `recordingVersion`, `sequence`, `asOf`, `revision`, `events`, `total`, `hasMore`, `nextOffset`, and result state. Pages count backward from the most recent visible activity while each page remains chronological. An unavailable recording or mismatched `recording_version` returns HTTP 409. No omitted-cursor request can silently return future story. Compact analytics story and paginated history use the same ledger; see [story.md](story.md).

## Weekend context and analytics

`GET /api/v1/analytics` returns `analytics.snapshot` schema version 1. Its top-level fields include `modelVersion`, `sessionKind`, `layoutFamily`, `sequence`, `asOf`, stage, context status/provenance, explicit race-wide `raceStrategy`, per-driver models, `raceRead`, projection gates, separate starting/current tyre populations, one dry-rule landscape, pit-loss capability state, completed-lap Battle histories, and the shared stabilized Battle recommendation. `raceStrategy.scope` is `RACE`; `drivers[number].strategy.scope` is `DRIVER` and includes `driverNumber`. Race/TV Strategy must not substitute the first driver model. `context.meetingKey` declares the only meeting whose evidence may contribute to the Weekend model. Metric values use:

- `OBSERVED`: a normalized source fact;
- `DERIVED`: a deterministic calculation from observed facts;
- `ESTIMATE`: a modelled outlook whose assumptions are stated;
- `UNKNOWN`: insufficient evidence; no fallback value is invented.

The wire contract is defined here; the calculation meanings, thresholds, formulae, confidence rules, and limitations are specified in [analytics.md](analytics.md).

Weekend stages are `BASELINE_AVAILABLE`, `WEEKEND_MODEL_READY`, and `LIVE_OUTLOOK`. Context status is `missing`, `preparing`, `ready`, or `unavailable`; playback never waits for it.

Context packs use `slipstream.weekend-context.v1` and live under `/data/.slipstream/weekend-context/<meeting>/<target-session>.json`. They contain `generated_at`, the selected session's start as `evidence_cutoff`, `model_version`, `meeting_key`, discovered same-meeting session inventory, compact earlier-session evidence, capability-gated tyre inventory, and a separate optional external-intelligence envelope. Pack loading and analytics consumption reject session evidence whose `meeting_key` differs from the selected meeting. Sessions after the cutoff, previous race weekends, prior editions at the circuit, and the selected session's later evidence are excluded. External Intelligence is disabled by default and is never silently folded into the Slipstream model.

The allowed sequence is discovered from the catalog: a normal meeting can contribute FP1 → FP2 → FP3 → Qualifying → Grand Prix evidence, while an Alternative Format meeting can contribute FP1 → Sprint Qualifying → Sprint → Qualifying → Grand Prix evidence. The arrows describe possible evidence progression, not a hardcoded session inventory.

### Qualifying intelligence

Every `AnalyticsSnapshot` contains `qualifying`. Outside the Qualifying layout it is `NOT_APPLICABLE`; otherwise it is server-authored and contains `phase`, `phaseEvidence`, `sessionClock`, `sessionClockRunning`, current `benchmark`, `cutLine`, per-driver intelligence, and `modelVersion`.

Additive `settlement` distinguishes `RUNNING`, `SETTLING` after a segment flag, and `SOURCE_COMPLETE` after explicit whole-session completion. `resultStatus` remains `provisional` when result evidence exists. The legacy `final` field identifies the final-segment flag and must not be treated as proof that every flying lap or later classification update has settled.

Per-driver fields include `scopeBest`, `benchmarkDelta`, `intervalToAhead`, `scopeLatestLap`, `cutState`, `qStatus`, completed-lap history, `tyreUsage`, and a server-authored teammate comparison. Benchmark `scope` is `SEGMENT` when factual Q phase is known and `SESSION` when phase is unknown. A current advancement boundary exists only for an explicit season/field-size/segment rule profile selected from stable roster metadata; partial current timing rows never determine field size. `ELIMINATED` additionally requires explicit source/final-result evidence. Completed-lap history is available only by the inclusive cursor. Missing phase, clock, rule profile, validity, usage, or teammate evidence remains internal `UNKNOWN`/`null` and is omitted or rendered as `—` by product UI.

`intervalToAhead` is a numeric best-lap difference in seconds to the immediately preceding classification position, using the same scope as `benchmarkDelta`. It is null for P1, missing/duplicate positions, or missing scoped best times on either driver; it never skips a position. `scopeLatestLap` supplies the latest completed lap and its sectors within that scope. Existing `latestLap` remains session-wide for lap history. Known segments never fall back to earlier-segment times or sectors.

`scopeBestLap` supplies the observed completed lap matching `scopeBest`, with all three sectors from that same lap and the same cursor-scoped sector grades. Qualifying Timing renders this field, so slower cooldown laps cannot replace the displayed sectors. A new segment clears it until a matching completed lap is observed. If the authoritative best result has no matching lap observation, it remains null rather than borrowing another lap's sectors. Each `attempts` entry also carries sector grades compared only against observations from its own phase at the viewing cursor. Driver history groups these laps by phase and labels that comparison; later segments cannot change earlier-segment grades. Existing latest-lap fields retain their original meaning.

`scopeLatestLap.sector1Status` / `sector2Status` / `sector3Status` grade those completed-lap values against observed non-pit completed laps in the same scope at the cursor: `SESSION_BEST` (purple, including ties), `PERSONAL_BEST` (green, including ties), `SLOWER` (yellow), or `UNKNOWN` (neutral). Explicitly invalid, in/out/pit laps, missing and nonpositive sectors do not set benchmarks or receive colours. Unknown lap validity is retained as observed evidence, not certified validity. Pace-quality contamination is not a validity verdict: laps finishing after the flag can still set sector benchmarks. These are observed comparisons, not provider fastest-sector flags; active-lap sector updates never recolour a different completed lap. The qualifying chequered rail names the known segment (`SQ1 ENDED`, for example); its canonical flag and unsettled-lap semantics remain unchanged.

Confirmed eliminated timing rows use the reference 42% opacity; a provisional `BELOW_CUT` verdict never triggers that treatment. An active qualifying collector remains selected between segments, including when their flag arrives after the scheduled session end or the next phase is announced before its running status. A known qualifying phase with explicit `SCHEDULED` status remains eligible for retention and bounded journal recovery: the next segment has not started, but the session has not completed. Existing final-segment completion and drain semantics remain authoritative.

Browser refresh resolves Follow Live through `liveSessionKey` before the historical catalog default. Automatically entering Live persists that intent. A saved Live session remains selected in Live mode during temporary catalog gaps; confirmed `replayReady` can open that same session in Replay. Explicit replay choices remain selected even when another session is live.

## Catalog semantics

Catalog session fields have specific meanings:

- `available`: a local timing recording exists.
- `downloadable`: the scheduled session end is in the past.
- `isLive`: the current clock is inside the scheduled start/end window.
- `circuitShapeAvailable`: cached circuit geometry exists; this says nothing about car position.
- `positionMode`: `precise_xy`, `timing_estimate`, or `unavailable`.
- `gmtOffset`: official circuit offset used for pre-event local-start presentation.
- `livePhase`: authoritative product lifecycle for the selected public-live target.
- `replayReady`: the finalized canonical recording is visible in ReplayLibrary.
- `downloadsEnabled`: the server is using a writable recording directory.

`isLive` is schedule status, not proof that a live source is connected or that the sporting state is `RUNNING`. Schedule metadata never writes sporting state into `RaceState`. `replayAvailable`, `liveAvailable`, `liveConnected`, `liveStale`, `liveStatus`, `livePhase`, and `replayReady` are separate. Sporting suspension/red flag is likewise independent from transport availability: a suspended race can remain connected and Live-capable. The catalog also exposes `liveSessionKey`; an active scheduled session is selected in live mode by default, while a viewer already watching replay is not forcibly switched.

File presence does not imply genuine completion. Replay metadata exposes additive `complete`; a partial local recording can be replayed while collection resumes. Source-authored `session.session_complete` is optional. Chronological session evidence reconciles segment finishes with later activity: Q1/Q2 `FINISHED` does not complete Qualifying; Q3 finish or explicit whole-session completion does. Active sessions can overrun scheduled end and explicitly completed sessions can finish early. F1 timezone-less session boundaries are interpreted using the supplied `gmt_offset`, once; canonical event ordering compares UTC instants before applying a cursor.

The browser labels an available replay with explicit `complete: false` as `PARTIAL RECORDING`. This means session completion is not recorded; it does not establish packet loss or invent missing timing. Null or absent completion metadata is not labelled partial. Playback retains its requested cursor and shows only facts recorded through that time, including empty intervals before the first driver update.

For a catalog-only placeholder without a local replay, `endTime` is capped at the earlier of the scheduled end and current time. An available recording uses its factual recorded bounds, including incomplete recordings that overrun the schedule; clients must not create future seek targets. Qualifying replay bounds include recorded post-flag lap results and changed classification through the last such fact; repeated terminal packets, unchanged results, and pit-only movement do not extend that sporting timeline. The canonical recording still retains the full event stream, and delayed live viewers consume that complete tail before handing off to the same recording and cursor.

For historical races, `session.total_laps` is derived from recorded race-result metadata and is available from the session-start snapshot. Practice and qualifying sessions leave it `null` because they have no meaningful scheduled lap denominator.

## WebSocket commands

Each WebSocket connection receives an initial snapshot and owns its own `ReplayController` or private `LiveViewer`. The following table describes Replay commands.

| Command | Fields | Behavior |
| --- | --- | --- |
| `snapshot` | none | Return the current snapshot without moving the cursor |
| `play` | `speed` | Play at a speed greater than 0 and at most 120 |
| `pause` | none | Stop automatic clock advancement |
| `seek` | `at` or `seq`; optional `playhead` with `seq` | Reconstruct through an inclusive timestamp or event-count cursor; a saved playhead must belong to that cursor's source-time interval |
| `seek_relative` | `seconds` | Move by signed source-clock seconds, clamped to replay bounds |
| `step` | none | Apply one normalized event |
| `delay` | `seconds` | Seek to a non-negative number of seconds behind the newest event |
| `reset` | none | Reconstruct state at the official session-start boundary |

Commands that move the cursor pause current playback first. The browser exposes delay as TV synchronization, and the protocol operation is defined for any replay. A delay of zero means the newest event.

Browser reconnect cursors are scoped to an available recording and the current download revision. Catalog-only placeholder event counts are never reused for a downloaded replay. When a selected replay download completes, its new recording opens at the official session start; a transport reconnect within the same recording retains its cursor. Background replay publication does not reconnect an active Live viewer. Explicit `REPLAY_READY` handoff retains the drained canonical cursor.

Invalid input produces a versioned error frame:

```json
{ "v": 1, "type": "error", "error": "description" }
```

Playback advances in clock batches and emits snapshots at the transport cadence rather than once per source event.

With `mode=live`, `snapshot`, `pause`, `play` at 1×, `delay`, and `reset`/`live` are accepted. Delay must be finite and within 0–300 seconds; invalid values are rejected. `reset`/`live` resumes that viewer at zero delay. Pause holds the private source cursor and accrues effective delay as canonical source time advances. At the five-minute limit playback resumes with a notice and a new `navigationGeneration`. Resume retains the accrued delay at 1×. Requested delay can exceed currently retained history; `delaySeconds` reports the effective value separately. Live does not accept historical seek, relative seek, step, or variable speed, and one viewer's transport state never mutates another viewer.

Live WebSocket and REST opening accept `delay_seconds` (0–300) and optional ISO `live_paused_at`, including reconnects. An active stale feed freezes the last source edge; recovery increments the navigation generation. A completed session's delayed viewer continues consuming its retained tail before receiving `handoff: "REPLAY_READY"`; its state, analytics and clock share that same cursor while the collector may acquire the next session. Only a retained completed tail drains by elapsed wall time. After the factual drain releases the old upstream, publication retries independently of new acquisition. Publication failure remains visibly `FINALIZING` with bounded-backoff retry; handoff requires successful publication as well as reaching the tail. Up to three recent publication contexts are retained; eviction cancels an old retry with an error log and retains its canonical journal for recovery. Process shutdown cancels retries without deleting journals.

The Live UI offers 5s, 10s, 30s, 1m, 2m, 3m, and 5m presets plus exact M:SS entry (0:00–5:00). Invalid syntax, seconds components above 59, and values beyond five minutes are rejected. GO LIVE returns to zero; the active label follows confirmed effective `live.delaySeconds`, and a distinct requested value remains visible when available history is shorter.

Practice, Qualifying, and Sprint Qualifying display source-backed remaining time. The shared server helper extrapolates normalized ExtrapolatedClock observations only while `session_clock_running` is true, to the same inclusive viewer cursor and exact playhead as drivers and analytics. Source UTC anchors are honored on subscription/reconnect. Missing source clocks remain null; no session duration is assumed. Qualifying analytics reuse this helper, including between events at the same sequence. Race and Sprint retain session LAP current / total.

## Capability vocabulary

Session/source descriptors use these boolean capabilities:

- `historical_replay`
- `live_timing`
- `positions`
- `intervals`
- `location_xy`
- `circuit_shape`
- `race_control`
- `weather`
- `local_time`
- `sector_timing`
- `authenticated`

Consumers select behavior from capabilities and `positionMode`, never from provider names.

Driver and weather fields carry an `availability` map separate from their values. Allowed status values are:

- `available`: the source supplied a usable value;
- `unavailable`: the capability exists but no current value is present;
- `unsupported`: the selected source cannot provide the field;
- `stale`: reserved for live data whose last observation is too old.

`null` alone must not mean all four cases.

### Normalized lap evidence

Full accumulated lap history is deliberately excluded from `RaceState` and therefore from high-frequency REST/WebSocket state snapshots. Completed-lap observations remain source-neutral facts in the normalized event stream. The internal `SessionEvidence` sidecar reconstructs them deterministically and can query the evidence available at an inclusive replay timestamp or event-count cursor.

An observation records lap number and start time, duration and sectors when supplied, compound, stint number, tyre age, `qualifying_phase`, `tyre_usage`, factual `lap_validity`, pit-in/pit-out evidence, and provenance-friendly quality fields. `quality` is `representative`, `contaminated`, or `unknown`. `contamination_reasons` names only observed conditions such as `pit_in`, `pit_out`, `neutralized_track`, `neutralization_end_unknown`, or `missing_duration`; it is not a strategy verdict.

Official timing acquisition pairs explicit lap-time values with changed source lap counters, accepting split packets within five source-clock seconds. It never increments or synthesizes lap numbers. Pit transitions, phase changes, cleared times and expiry discard unmatched pairs; current timing remains visible even when a completed-lap association is unavailable. Subscription repeats and fastest-flag-only patches do not create completed laps. Reconnect/recovery seeds already-observed lap identities from canonical history. Legacy qualifying recordings remain unchanged on disk: their history presentation collapses repeated phase/lap/time observations and marks conflicting durations attached to an already-used number with `lap: null, lapNumberStatus: "UNCONFIRMED"`, retaining the recorded time and sectors. These repairs are evaluated only through the viewer's inclusive cursor.

Pit observations may additionally carry `pit_occurred_at`, `previous_compound`, `new_compound`, `stop_duration`, and `pit_lane_duration`. These remain optional and source-capability dependent.

Official `PitLaneTimeCollection.Duration` is admitted as `pit_lane_duration` only when it is positive and no greater than 300 seconds. Values outside that bounded transit domain remain unavailable. This field never populates `stop_duration`, which is reserved for separately defensible stationary/pit-box evidence.

Whole-track contamination is derived from timestamped intervals opened only by genuine track-scoped yellow/red or explicit SC/VSC deployment evidence and closed by a whole-track clear/green transition. Sector- and driver-scoped flags do not neutralize the whole lap. An unclosed interval remains unknown where overlap cannot be proven. Future analytics may consume this evidence, but calculated pace or strategy does not become part of canonical `RaceState`.

## Circuit, position, and conditions

Official mini-sector progress is emitted on newly completed segments; recolouring an already completed segment (including purple to green) and repeated lap counters carry no new position evidence. The adapter compares consecutive provider snapshots for this distinction. Desktop and TV interpolate only between received positions using the viewer clock and recent per-car update cadence; label packing does not hide active car markers. New endpoints preserve displayed velocity and ease toward received progress, with one persistent animation loop across ordinary snapshots; navigation, pause, and reduced motion still snap immediately.

`RaceState.circuit.path` is an ordered array of `[x, y]` points. `rotation` is the source display rotation and `source` preserves geometry provenance.

`circuit_shape` means the outline is available. `location_xy` means driver source coordinates may be present in `x`, `y`, and optional `z`. Placement prefers a driver's X/Y when present and otherwise retains that driver's timing-derived `track_position`; a sparse provider packet does not erase either value. Static catalog geometry is seeded independently and survives later live session updates. When neither per-car mode exists, the circuit remains visible and product UI uses Live- or Replay-specific unavailable wording. Public Live publishes `timing_estimate` only when the cursor contains a complete three-sector mini-sector inventory and defensible timing progress; it never declares X/Y. The Live envelope owns this cursor-specific mode so delayed viewers cannot inherit position capability from future evidence.

Weather carries observation time, air and track temperature in degrees Celsius, humidity percentage, pressure in hPa, rain detection, wind speed in m/s, and wind direction in degrees. Rain detection is a sensor observation; it must not be presented as a guaranteed wet/dry surface classification.

Race-control messages preserve `scope`, `driver_number`, `sector`, and `lap` when supplied. Whole-track messages may update the appropriate control or marshal axis; driver- and sector-scoped flags remain messages only. A persistent reversible control transition is authored only when the source can represent its explicit exit. Public Live therefore uses explicit session-status suspension/restart semantics. Historical OpenF1 retains a red-flag Race Control message but does not create a persistent suspended/red latch for the Dutch replay because that recording has no explicit actual restart event. `TRACK CLEAR`, marshal green/yellow, laps, sectors, and gaps never serve as sporting restart evidence.

## Recording formats

| Format | Purpose |
| --- | --- |
| `slipstream.openf1-recording.v1` | Historical OpenF1 session capture with unmodified endpoint arrays and declared source capabilities |
| `slipstream.openf1-catalog.v1` | Lightweight session/meeting metadata and normalized circuit geometry; no timing events |
| `slipstream.f1-signalr-recording.v1` | Optional raw public live SignalR JSONL evidence; live viewers still consume canonical state |
| normalized event-list JSON | Canonical live product recording; ordinary ReplayLibrary-supported `NormalizedEvent` mappings finalized atomically |
| `slipstream.weekend-context.v1` | Compact operational meeting context for one target-session cutoff; not a replay asset |
| `slipstream.pirelli.seed.v1` | Gzip-compressed deterministic distribution seed recording a requested historical horizon, exact materialized meeting/release counts, and the current normalizer; normalized releases and minimal provenance only, with no raw source bodies |
| `slipstream.pirelli.metadata.v1` | Private lightweight meeting/Race-session discovery cache for the configured Pirelli history horizon; not catalog-visible |
| `slipstream.pirelli.backfill-state.v1` | Private attempt, failure, and retry state for bounded historical Pirelli catch-up |

Historical recording envelopes include capture time, session key, source capabilities, and endpoint arrays. Raw live files begin with a header, followed by rows containing `received_at`, `stream`, optional `source_timestamp`, raw `payload`, and whether the row came from the initial subscription result.

Canonical live recording first appends JSONL mappings to `live-<session>.in-progress.jsonl`, which is never catalog-visible. Explicit completion starts a deterministic drain that is extended only by newly emitted canonical factual events; Heartbeat and other no-op rows do not extend it. The single live collector releases immediately after factual drain, allowing the next live target to progress while publication retries independently with bounded backoff. Finalization writes the ordinary normalized event-list JSON to a temporary sibling and atomically replaces `live-<session>.json`. Valid same-session in-progress JSONL is recovered and deduplicated after restart, and completed journals publish offline without upstream connection; malformed or incompatible recovery fails explicitly. ReplayLibrary refresh then publishes `REPLAY_READY`. A disconnect alone never finalizes either artifact.

Recordings are private operational inputs. Their formats may need migrations independently of API v1, and they must never contain committed credentials or authenticated captures.

### Race-intelligence publication rules

`raceRead` is a deterministic server-side interpretation of factual current-session evidence; clients must not recalculate it. `startingTyreDistribution` uses first-stint evidence and `currentTyreDistribution` uses active runners at the cursor. Each includes an explicit denominator. M3.5 Strategy/Session/Driver/TV product components use factual `raceRead` and published Pirelli context; legacy `raceStrategy`/projection fields remain version-1 compatibility data and are not product inputs.

`drivers[number].strategy.projectionGate` and top-level `projectionGate` contain hard-validity, plausibility, stability, and `publishAllowed`. Future strategy values are absent/`UNKNOWN` unless all gates pass. `finishAssessment` is the positive evidence record behind `TO_FINISH`; the absence of a pit window never implies a run to the flag. `paceTrend` is raw clean-stint pace slope, not isolated tyre degradation; `degradation` remains a compatibility alias.

`battle.histories` contains completed-lap samples for known same-lap pairs. `battle.pairs` provides backend-authored current gaps for arbitrary classified pairs, with `gapSeconds`, `gapBasis`, `comparisonState` (`COMPARABLE` or `NOT_COMPARABLE`), and an explicit unavailable `reason`. Adjacent pairs use the observed interval; nonadjacent pairs require numeric leader gaps and known equal laps. Browser clients must not subtract leader-gap strings themselves. `battle.stabilizedRecommended` and `heldRecommendation` are functions of source history at the cursor and are request-order independent. Recommendations require a RUNNING/GREEN Race or Sprint at race lap 3 or later, both drivers on track on known equal laps, the meaningful-gap threshold, and history spanning the configured hold time.

`sportingRules.dryTyreRequirement.perDriverState` is a map keyed by driver number, not a scalar. Values are `UNSATISFIED`, `SATISFIED`, `NOT_APPLICABLE`, or `UNKNOWN`; only `UNSATISFIED` can drive an actionable warning, and `UNKNOWN` must not invent one. `historical` and `officialPreRace` are separately attributed, target-session-owned optional artifacts; absence is explicit and neither is silently blended into `WeekendContext`. `backtest.status` is `NOT_IMPLEMENTED` and `backtest.metrics` is `null` until a deterministic archived-session evaluator exists.

`netPitLoss.status = NOT_IMPLEMENTED` blocks free-stop, projected-rejoin, and quantified-undercut claims. Raw pit-lane duration does not satisfy that dependency.


## Published strategy sidecar

Every analytics snapshot contains `publishedStrategy`, even when no admissible Pirelli evidence exists. The server authors it; clients must not infer a preferred option.

- `status`: model-comparable sidecar status, `PRESENT` or `ABSENT`.
- `lifecycle`: current strategy lifecycle.
- `baseline`: source metadata, `evidenceCutoff`, ordered published options, physical compound nomination, optional native tyre bank, context facts, and availability reason. `baseline.status` is `PRESENT`, `FETCHING`, `RETRYING`, or `ABSENT`; transient states expose no worker or retry-file internals.
- `baseline.evidenceTier`, `baseline.modelAdmissible`, and `baseline.provenanceLabel`: distinguish `STRICT_MODEL`, `DISPLAY_ONLY_OFFICIAL_HISTORICAL`, and absent evidence.
- `fieldFacts`: at most three cursor-valid race-context statements.
- `drivers`: legacy observed distinct-compound relation/window fields plus `actualStrategy`, `dryTyreRequirement`, `pirelliAssessment`, `pirelliSummary`, and per-option `pirelliReferences`.
- `modelVersion`: `pirelli-published-strategy-v2`.

Driver relations are `MATCHING_ONE`, `MATCHING_MULTIPLE`, `DIVERGED`, `NOT_COMPARABLE`, `TERMINAL`, or `UNKNOWN`. Every compatible option/window is represented. Window states are `BEFORE`, `ACTIVE`, `PASSED`, `COMPLETED`, or `UNKNOWN`; an observed compound transition deterministically marks the corresponding window `COMPLETED`. Final state keeps the baseline but emits no live/future windows. `ANY_ORDER` remains published context but is not prefix-compared or rendered as a directional transition.

`actualStrategy.compounds` is a stop-preserving sequence derived from cursor-scoped normalized completed pit events; repeated compounds are significant. `stopLaps` contains the corresponding factual stop laps; `completedStops` and `observedStops` count completed normalized events. The canonical pit counter is used only to reconcile `evidenceComplete`, because it may increment before pit exit. Missing new compounds remain null rather than being filled from current tyres. Each model-admissible comparable Pirelli reference carries stop comparisons with factual and published laps plus `INSIDE`, `OUTSIDE`, `NOT_OCCURRED`, or `NO_PUBLISHED_LAP`. A `REFERENCE_ONLY` entry deliberately carries no timing comparison or verdict. The authored assessment is one of `STILL_APPLICABLE`, `ALIGNED`, `SAME_COMPOUNDS_DIFFERENT_TIMING`, `SAME_COMPOUNDS_TIMING_UNKNOWN`, `EXTRA_SAME_COMPOUND_STOP`, `NO_MATCH`, `NOT_COMPARABLE`, `REFERENCE_ONLY`, or `UNKNOWN`.

A display-only official historical baseline can be rendered with provenance, but `modelAdmissible: false` forces model-comparable options to an empty set. It therefore cannot produce a matching/diverged model relation or future window state. Strict admission remains cutoff-safe and version-proven.

Pirelli raw/normalized archives live below `/data/.slipstream/pirelli/<meeting_key>/` and are operational evidence, not API payloads. Writable startup validates and imports the bundled seed. Its top-level `normalizerVersion` must identify a supported normalizer and match every included release. `horizon.fromSeason`/`throughSeason` describe the requested search/build horizon, while `materialized.meetingCount`, `releaseCount`, and `meetingKeys` describe exactly what is embedded. Legacy v1 `coverage` mirrors `horizon` for compatibility and is not a density claim. Its private ten-season-by-default metadata cache does not alter catalog API contents. Startup does not run seed maintenance or scrape that horizon. See [Published Pirelli strategy](pirelli-strategy.md) for admission and derivation semantics.
