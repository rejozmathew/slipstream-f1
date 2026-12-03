import asyncio
from collections import Counter
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import aiohttp
import pytest
from test_pirelli import _release, _save_release
from test_pirelli_runtime import (
    _FakeClient,
    _page,
    _Payload,
    _run_race_article_pipeline,
)

from slipstream.pirelli.acquisition import PirelliPublicClient
from slipstream.pirelli.archive import PirelliArchive
from slipstream.pirelli.contracts import (
    Compound,
    ExtractionStatus,
    PitWindow,
    SessionScope,
    SourceType,
    StrategyOption,
    StrategyOrder,
    StrategyRank,
)
from slipstream.pirelli.coordinator import build_ingestion_target
from slipstream.pirelli.discovery import (
    PIRELLI_F1_RSS_URL,
    FeedEntry,
    ReleasePurpose,
    classify_release_purpose,
    discover_for_meeting,
    parse_formula1_feed,
    pirelli_event_archive_urls,
    pirelli_event_rss_url,
    pirelli_event_tags,
)
from slipstream.pirelli.extractors.prose import extract_strategy_prose
from slipstream.pirelli.ingest import PirelliIngestionService, PirelliIngestionTarget
from slipstream.pirelli.metadata import PirelliSessionDescriptor
from slipstream.pirelli.store import PirelliEvidenceStore


def _install_chunked_feed_response(
    monkeypatch, chunks: tuple[bytes, ...]
) -> list[bytes]:
    pending = iter(chunks)
    consumed: list[bytes] = []

    class ChunkedBody:
        async def read(self, size: int) -> bytes:
            # A bounded StreamReader.read may return the available chunk before EOF.
            chunk = next(pending, b"")
            consumed.append(chunk)
            return chunk[:size]

        async def iter_chunked(self, size: int):
            for chunk in pending:
                assert len(chunk) <= size
                consumed.append(chunk)
                yield chunk

    response = SimpleNamespace(
        url=PIRELLI_F1_RSS_URL,
        headers={"Content-Type": "application/rss+xml; charset=utf-8"},
        content=ChunkedBody(),
        raise_for_status=lambda: None,
    )

    def get(url, *, allow_redirects):
        assert url == PIRELLI_F1_RSS_URL
        assert allow_redirects
        return nullcontext(response)

    monkeypatch.setattr(
        aiohttp, "ClientSession", lambda **kwargs: nullcontext(SimpleNamespace(get=get))
    )
    return consumed


def test_chunked_feed_is_archived_in_full_at_the_size_limit(monkeypatch, tmp_path):
    chunks = (
        b"<rss><channel><item><title>Race strategy</title>",
        b"<link>https://press.pirelli.com/race-strategy/</link>",
        b"</item></channel></rss>",
    )
    consumed = _install_chunked_feed_response(monkeypatch, chunks)
    body = b"".join(chunks)
    archive = PirelliArchive(tmp_path)
    client = PirelliPublicClient(max_bytes=len(body), attempts=1)

    acquired = asyncio.run(
        client.acquire(archive=archive, meeting_key="feed", url=PIRELLI_F1_RSS_URL)
    )

    assert consumed == list(chunks)
    assert acquired.body == body
    assert acquired.artifact.source_type == SourceType.RSS
    assert archive.load_asset_bytes("feed", acquired.artifact.artifact_id) == body
    [entry] = parse_formula1_feed(acquired.body.decode())
    assert entry.title == "Race strategy"


def test_oversize_chunked_feed_stops_before_archiving(monkeypatch, tmp_path):
    chunks = (b"1234", b"5678", b"9ab", b"tail")
    consumed = _install_chunked_feed_response(monkeypatch, chunks)
    archive = PirelliArchive(tmp_path)
    client = PirelliPublicClient(max_bytes=10, attempts=1)

    with pytest.raises(ValueError, match="Pirelli artifact exceeds 10 bytes"):
        asyncio.run(
            client.acquire(archive=archive, meeting_key="feed", url=PIRELLI_F1_RSS_URL)
        )

    assert consumed == list(chunks[:3])
    assert archive.list_versions("feed") == ()


def _target(name: str, location: str, country: str) -> PirelliIngestionTarget:
    start = datetime(2026, 11, 22, 4, tzinfo=UTC)
    descriptor = PirelliSessionDescriptor(
        key="race-regression",
        meeting_key="meeting-regression",
        meeting_name=name,
        session_name="Race",
        session_type="Race",
        date_start=start.isoformat(),
        date_end=(start + timedelta(hours=2)).isoformat(),
        year=2026,
        location=location,
        country=country,
    )
    return build_ingestion_target(
        descriptor.meeting_key, descriptor, [descriptor], None
    )


@pytest.mark.parametrize(
    ("meeting_name", "location", "country", "pirelli_tag"),
    [
        ("Mexico City Grand Prix", "Mexico City", "Mexico", "2026 Mexican Grand Prix"),
        ("São Paulo Grand Prix", "São Paulo", "Brazil", "2026 Brazilian Grand Prix"),
    ],
)
def test_official_alternate_event_tag_matches_unlabelled_headline(
    meeting_name, location, country, pirelli_tag
):
    meeting = _target(meeting_name, location, country).meeting
    entry = FeedEntry(
        "A first pole after a close fight",
        "https://press.pirelli.com/qualifying-headline/",
        meeting.weekend_start - timedelta(hours=12),
        (pirelli_tag,),
        "Qualifying report",
    )

    assert pirelli_tag in pirelli_event_tags(meeting)
    [candidate] = discover_for_meeting((entry,), meeting)
    assert candidate.status == ExtractionStatus.ACCEPTED
    assert candidate.match_reason == "exact_event_tag"


def test_austin_tag_does_not_match_the_other_us_races():
    austin = _target("United States Grand Prix", "Austin", "United States").meeting
    entry = FeedEntry(
        "Pirelli selects the compounds for Austin",
        "https://press.pirelli.com/austin-compounds/",
        austin.weekend_start - timedelta(days=7),
        ("2026 United States Grand Prix",),
        "Pirelli announced the compound selection today.",
    )

    [candidate] = discover_for_meeting((entry,), austin)
    assert candidate.status == ExtractionStatus.ACCEPTED
    for event in ("Las Vegas", "Miami"):
        other = _target(f"{event} Grand Prix", event, "United States").meeting
        assert "2026 United States Grand Prix" not in pirelli_event_tags(other)
        assert discover_for_meeting((entry,), other) == ()


@pytest.mark.parametrize(
    ("name", "location", "country", "codes"),
    [
        ("Las Vegas Grand Prix", "Las Vegas", "United States", ("C3", "C4", "C5")),
        ("Qatar Grand Prix", "Lusail", "Qatar", ("C1", "C2", "C3")),
    ],
)
def test_summary_only_nomination_keeps_each_races_own_triplet(
    tmp_path, name, location, country, codes
):
    target = _target(name, location, country)
    meeting = target.meeting
    source = "https://press.pirelli.com/compounds-for-the-final-rounds/"
    published = meeting.weekend_start - timedelta(days=4)
    entry = FeedEntry(
        "Tyre compounds selected for the final three rounds",
        source,
        published,
        ("2026 Season", "Formula 1"),
        "Nominations for Las Vegas, Abu Dhabi, and Lusail in Qatar.",
    )
    article = (
        "Pirelli announced the selections for the final three rounds. "
        "The C3, C4 and C5 are set for Las Vegas and Abu Dhabi, while Qatar gets C1, C2 and C3. "
        f"The fastest race strategy in {location} is a one-stop Soft-Medium. "
        f"Tyre degradation in {location} should be high during the Grand Prix."
    )
    payloads = {
        source: _Payload(_page(article), SourceType.NEWSROOM_HTML, published),
        **{
            url: _Payload(_page("No matching articles"), SourceType.NEWSROOM_HTML)
            for url in pirelli_event_archive_urls(meeting)
        },
        **{
            pirelli_event_rss_url(tag): _Payload(
                b"<rss><channel/></rss>",
                SourceType.RSS,
                media_type="application/rss+xml",
            )
            for tag in pirelli_event_tags(meeting)
        },
    }
    [candidate] = discover_for_meeting((entry,), meeting)
    assert candidate.status == ExtractionStatus.ACCEPTED
    assert candidate.match_reason == "meeting_alias_in_summary"
    store = PirelliEvidenceStore(tmp_path)
    service = PirelliIngestionService(store.archive, _FakeClient(payloads))

    report = asyncio.run(service.refresh(target, now=published, feed_entries=(entry,)))
    availability = store.load(
        meeting_key=meeting.meeting_key,
        target_session_key=target.target_session_key,
        evidence_cutoff=meeting.weekend_start,
        session_scope=SessionScope.RACE,
    )

    assert not report.issues
    assert len(report.normalized_release_ids) == 1
    assert report.strategy_options == 0
    assert availability.status == "PRESENT"
    assert availability.snapshot is not None
    [selection] = availability.snapshot.compound_selections
    assert (selection.hard, selection.medium, selection.soft) == codes
    assert selection.applicability.meeting_key == meeting.meeting_key
    assert selection.source_evidence[0].source_url == source
    assert not availability.snapshot.strategy_releases
    assert not availability.snapshot.context_facts
    assert not availability.snapshot.tyre_bank_snapshots


def test_archived_austin_release_is_excluded_from_both_vegas_evidence_tiers(tmp_path):
    archive = PirelliArchive(tmp_path)
    source = "https://press.pirelli.com/in-the-land-of-the-cowboys/"
    retrieved = datetime(2026, 10, 20, 16, tzinfo=UTC)
    saved = {}
    for meeting in ("1297", "1300"):
        release = _release(meeting=meeting, retrieved=retrieved)
        option = release.strategies[0]
        evidence = replace(option.source_evidence[0], source_url=source)
        saved[meeting] = _save_release(
            archive,
            meeting=meeting,
            release=replace(
                release,
                source_url=source,
                published_at=retrieved,
                strategies=(replace(option, source_evidence=(evidence,)),),
            ),
        )

    store = PirelliEvidenceStore(tmp_path)
    austin_cutoff = datetime(2026, 10, 25, 19, tzinfo=UTC)
    vegas_cutoff = datetime(2026, 11, 22, 4, tzinfo=UTC)
    for lookup in (store.releases_as_of, store.display_releases_as_of):
        [admitted] = lookup("1297", evidence_cutoff=austin_cutoff)
        assert admitted.release_id == saved["1297"].release_id
        assert lookup("1300", evidence_cutoff=vegas_cutoff) == ()
    assert archive.get_version("1300", saved["1300"].release_id) is not None


def test_qatar_qualifying_release_admits_race_guidance_despite_f2_sprint(tmp_path):
    title = "The front row is decided for the Qatar Grand Prix"
    article = (
        "The race gets under way tomorrow evening at Lusail. "
        "The most competitive simulation on paper features two stints on Hard "
        "and one on Medium. "
        "A rookie wins the F2 Sprint Race in Lusail."
    )
    race_start = datetime(2026, 11, 29, 16, tzinfo=UTC)

    assert classify_release_purpose(title, article) == ReleasePurpose.RACE_STRATEGY
    availability, published = _run_race_article_pipeline(
        tmp_path,
        meeting_key="qatar-2026",
        meeting_name="Qatar Grand Prix",
        title=title,
        article=article,
        published_at=race_start - timedelta(hours=18),
        race_start=race_start,
        current_lap=1,
    )

    assert availability.status == "PRESENT"
    [option] = published["baseline"]["options"]
    assert Counter(option["compounds"]) == Counter(HARD=2, MEDIUM=1)
    assert option["order"] == "UNKNOWN"
    assert option["rank"] == "FASTEST_PUBLISHED"
    assert option["pitWindows"] == [None, None]


@pytest.mark.parametrize(
    ("title", "article", "expected"),
    [
        (
            "Strategy for the Sprint",
            (
                "Tomorrow's race is the Sprint. A one-stop strategy is the preferred "
                "option. Sunday's Grand Prix follows."
            ),
            ReleasePurpose.SPRINT,
        ),
        (
            "A rookie wins the Sprint",
            (
                "Tomorrow's race will be challenging. A one-stop strategy emerges as the "
                "preferred option."
            ),
            ReleasePurpose.SPRINT,
        ),
        (
            "Two drivers fight for pole in qualifying",
            "The best qualifying strategy was to preserve a fresh Soft for Q3.",
            ReleasePurpose.QUALIFYING_STRATEGY,
        ),
    ],
)
def test_session_specific_strategy_remains_scoped(title, article, expected):
    assert classify_release_purpose(title, article) == expected


def _strategy_options(text: str) -> tuple[StrategyOption, ...]:
    result = extract_strategy_prose(
        text,
        source_url="https://press.pirelli.com/regression/",
        artifact_id="recent-race-strategy",
    )
    return tuple(fact for fact in result.facts if isinstance(fact, StrategyOption))


def test_immediately_following_pit_window_keeps_the_vegas_one_stop():
    [option] = _strategy_options(
        "The fastest strategy is a one-stop race, with Soft-Medium the preferred "
        "combination. The pit-stop window falls between laps 22 and 28."
    )

    assert option.compounds == (Compound.SOFT, Compound.MEDIUM)
    assert option.pit_windows == (PitWindow(22, 28),)
    assert option.order == StrategyOrder.ORDERED


def test_following_window_does_not_get_assigned_to_multiple_options():
    options = _strategy_options(
        "Possible one-stop strategies are Soft-Medium and Medium-Hard. "
        "The pit-stop window falls between laps 22 and 28."
    )

    assert {option.compounds for option in options} == {
        (Compound.SOFT, Compound.MEDIUM),
        (Compound.MEDIUM, Compound.HARD),
    }
    assert all(option.pit_windows == (None,) for option in options)


def test_explicit_first_middle_and_final_stints_keep_their_order():
    options = _strategy_options(
        "The alternative two-stop strategy would involve starting on the Soft, "
        "followed by a stint on the Medium and a final stint once again on the Soft."
    )

    [option] = options
    assert option.compounds == (Compound.SOFT, Compound.MEDIUM, Compound.SOFT)
    assert option.order == StrategyOrder.ORDERED
    assert option.pit_windows == (None, None)


def test_ranked_sao_paulo_stint_counts_keep_unknown_sequence_unordered():
    [option] = _strategy_options(
        "With a dry track expected for tomorrow's Grand Prix, the teams reviewed the "
        "strategies. A two-stop strategy emerges as the preferred option, featuring "
        "two stints on Soft and one on Medium."
    )

    assert Counter(option.compounds) == Counter({Compound.SOFT: 2, Compound.MEDIUM: 1})
    assert option.order == StrategyOrder.UNKNOWN
    assert option.rank == StrategyRank.UNRANKED
    assert option.pit_windows == (None, None)
