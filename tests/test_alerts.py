import datetime as dt

import pytest

from collector import alerts

MT = alerts.TZ


def at(h, day=6):
    return dt.datetime(2026, 12, day, h, 0, tzinfo=MT)


def resort(rid="brighton", **kw):
    base = {"id": rid, "name": rid.title(), "road": "SR-190", "facts": {}, "lots": [],
            "weather": {"next_72h_in": 1}, "road_status": {}, "verdict": {"label": "Good to go", "tone": "ok"}}
    base.update(kw)
    return base


@pytest.fixture
def sent(tmp_path, monkeypatch):
    monkeypatch.setattr(alerts, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(alerts, "MODE", "on")
    posts = []
    monkeypatch.setattr(alerts, "post", lambda topic, title, *a: posts.append((topic, title)))
    alerts.check({}, [resort(), resort("solitude")], now=at(7))   # first run: baseline only
    assert posts == []
    return posts


def titles(posts):
    return sorted({t for _, t in posts})


def test_parking_escalates_once_per_level_per_day(sent):
    prev = {"x": {}}
    alerts.check(prev, [resort(lots=[{"fill_pct": 80}])], now=at(8))
    alerts.check(prev, [resort(lots=[{"fill_pct": 82}])], now=at(8))          # same level: quiet
    alerts.check(prev, [resort(lots=[{"fill_pct": 93}])], now=at(9))
    assert titles(sent) == ["Brighton: parking almost full", "Brighton: parking filling"]
    # each alert goes to resort, resort-type, all, all-type
    assert {t for t, _ in sent} >= {"wasatch-live-brighton", "wasatch-live-brighton-parking",
                                    "wasatch-live-all", "wasatch-live-all-parking"}
    sent.clear()
    alerts.check(prev, [resort(lots=[{"fill_pct": 80}])], now=at(8, day=7))   # new day re-arms
    assert titles(sent) == ["Brighton: parking filling"]


def test_quiet_hours_defer_then_send_at_5am(sent):
    prev = {"x": {}}
    storm = resort(weather={"next_72h_in": 14})
    alerts.check(prev, [storm], now=at(23))
    assert sent == []
    alerts.check(prev, [storm], now=at(5, day=7))
    assert titles(sent) == ['Brighton: 14" forecast']
    sent.clear()
    alerts.check(prev, [storm], now=at(9, day=7))                              # once per storm
    assert sent == []


def test_road_closure_ignores_quiet_hours_and_reopen_is_sent(sent):
    prev = {"x": {}}
    closed = resort(road_status={"restriction": "Closed", "severity": 3})
    alerts.check(prev, [closed], now=at(2))
    assert titles(sent) == ["SR-190: Closed"]
    sent.clear()
    alerts.check(prev, [resort()], now=at(7))
    assert titles(sent) == ["SR-190: restriction lifted"]


def test_shared_road_posts_once_to_all_topics(sent):
    prev = {"x": {}}
    tl = {"restriction": "Traction Law", "severity": 2}
    alerts.check(prev, [resort(road_status=tl), resort("solitude", road_status=tl)], now=at(8))
    all_posts = [t for t, _ in sent if t.startswith("wasatch-live-all")]
    assert len(all_posts) == 2                       # all + all-roads, once
    assert ("wasatch-live-solitude-roads", "SR-190: Traction Law") in sent


def test_daily_cap(sent):
    prev = {"x": {}}
    alerts.check(prev, [resort(lots=[{"fill_pct": 80}], facts={"new_snow_24h_in": 8},
                               weather={"next_72h_in": 15},
                               road_status={"restriction": "Traction Law", "severity": 2})], now=at(8))
    assert len(titles(sent)) == 3                    # 4 candidates, capped at 3


def test_powder_once_per_day(sent):
    prev = {"x": {}}
    pow_ = resort(facts={"new_snow_24h_in": 9})
    alerts.check(prev, [pow_], now=at(5))
    alerts.check(prev, [pow_], now=at(6))
    assert titles(sent) == ['Brighton: 9" new snow']
