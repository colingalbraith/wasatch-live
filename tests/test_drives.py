from collector import drives


def test_minutes_after_parses_sign_text():
    assert drives.minutes_after("BIG  COTTONWOOD\nCANYON  TOP\n26min", "BIG COTTONWOOD CANYON TOP") == 26
    assert drives.minutes_after("TIME TO\nU OF U\t7min\nPARK CITY\t16min", "PARK CITY") == 16
    assert drives.minutes_after("TIME TO\nWENDOVER\t1hr 9min", "WENDOVER") == 69
    assert drives.minutes_after("LITTLE COTTONWOOD\nCANYON TOP\nCLOSED", "LITTLE COTTONWOOD CANYON TOP") is None


def test_drive_time_skips_stale_and_falls_back():
    signs = [{"Name": "A sign", "Messages": ["X TOP 20min"], "LastUpdated": 0},
             {"Name": "B sign", "Messages": ["X TOP 31min"], "LastUpdated": 9000}]
    cfg = [{"sign": "A", "match": "X TOP", "from": "a"}, {"sign": "B", "match": "X TOP", "from": "b"}]
    t = drives.drive_time(signs, cfg, now_ts=9100)
    assert t["minutes"] == 31 and t["from"] == "b"


def test_road_weather_flags_ice_and_drops_junk():
    st = [{"StationName": "low", "SurfaceTemp": "35", "AirTemperature": "33", "SurfaceStatus": "Wet", "WindSpeedGust": "4"},
          {"StationName": "top", "SurfaceTemp": "12.4", "AirTemperature": "-148", "SurfaceStatus": "Wet", "WindSpeedGust": "20"}]
    wx = drives.road_weather(st, ["low", "missing", "top"])
    assert [w["ice"] for w in wx] == [False, True]
    assert wx[1]["air_f"] is None
    s = drives.summarize(wx)
    assert s["risk"] == "ice" and s["coldest"]["name"] == "top" and s["gust"]["gust_mph"] == 20
