from datetime import date, datetime, timezone

import pyarrow as pa
import pytest
from conftest import load_fixture

from gbgrid import schemas as S
from gbgrid import transform as T
from gbgrid.quality import audit
from gbgrid.transform import normalise_boundary_records, normalise_price_records

CTX = T.Context("2026-11-18T10:00:00Z", "test:x", "raw/test", {})


# ---------------------------------------------------------------- v0.1 tests (adapted)
def test_elexon_schema_and_negative_prices():
    sample = {"retrieved_at_utc": "2026-11-18T10:00:00Z", "source_url": "https://test.invalid/",
              "response": {"data": [{"settlementDate": "2026-11-17", "settlementPeriod": 1,
                                     "startTime": "2026-11-17T00:00:00Z", "systemSellPrice": -10,
                                     "systemBuyPrice": -10, "netImbalanceVolume": -15}]}}
    rows = normalise_price_records(sample)
    assert rows[0]["system_sell_price_gbp_mwh"] == -10
    assert rows[0]["start_time_utc"] == "2026-11-17T00:00:00Z"
    assert rows[0]["information_class"].startswith("ex_post")


def test_neso_retroactive_publication_is_marked():
    sample = {"retrieved_at_utc": "2026-11-18T10:00:00Z", "source_resource_id": "x",
              "records": [{"Publication Date": "2026-06-24", "Data Date": "2025-12-26",
                           "B6_Actual": 4400, "B6_Forecast": 6200}]}
    rows = normalise_boundary_records(sample)
    assert len(rows) == 2
    assert all(r["historical_publication_after_data_date"] for r in rows)
    assert {r["measure_type"] for r in rows} == {"actual", "forecast"}
    # a forecast published after the date it describes cannot be a pre-delivery forecast
    assert {r["information_class"] for r in rows if r["measure_type"] == "forecast"} == {S.UNKNOWN_ASOF}


def test_unknown_asof_not_pretended():
    sample = {"retrieved_at_utc": "2026-11-18T10:00:00Z", "source_resource_id": "x",
              "records": [{"Publication Date": "2026-06-24", "Data Date": "2026-12-26", "B6_Forecast": 6200}]}
    row = normalise_boundary_records(sample)[0]
    assert row["historical_publication_after_data_date"] is False
    # date-only publication: availability is a conservative bound, never an exact time
    assert row["available_at_basis"] == S.BASIS_PUBLICATION_DATE
    assert row["available_at_utc"] == "2026-06-25T00:00:00Z"


def test_duplicates_fail():
    day = {"settlement_date": "2026-11-17", "settlement_period": 1,
           "start_time_utc": "2026-11-17T00:00:00Z", "system_sell_price_gbp_mwh": 11}
    with pytest.raises(ValueError, match="duplicate"):
        audit([day, day], [])


def test_dst_days_allowed():
    # UTC observations are unique even on clock-change settlement dates.
    from datetime import timedelta
    start = datetime(2026, 10, 24, 23, 0, tzinfo=timezone.utc)
    rows = [{"settlement_date": "2026-10-25", "settlement_period": i + 1,
             "start_time_utc": (start + timedelta(minutes=30 * i)).isoformat(),
             "system_sell_price_gbp_mwh": 0} for i in range(50)]
    assert audit(rows, [])["price_periods"] == 50


def test_wrong_period_count_for_date_fails():
    # v0.1 accepted 46 periods on any date; a normal day needs exactly 48.
    rows = [{"settlement_date": "2026-11-17", "settlement_period": i + 1,
             "start_time_utc": f"2026-11-17T{i // 2:02d}:{(i % 2) * 30:02d}:00Z",
             "system_sell_price_gbp_mwh": 1} for i in range(46)]
    with pytest.raises(ValueError, match="nonstandard"):
        audit(rows, [])


# ---------------------------------------------------------------- real-response fixtures
def test_system_prices_real_clock_change_day():
    rows = T.normalise_system_prices(T.elexon_records([load_fixture("elexon_system_prices_2026-10-25.json")]), CTX)
    assert len(rows) == 50
    assert set(S.SYSTEM_PRICES.column_names) == set(rows[0])
    assert rows[0]["start_time_utc"] == "2026-10-24T23:00:00Z"
    assert rows[0]["available_at_utc"] is None and rows[0]["available_at_basis"] == S.BASIS_UNKNOWN
    assert all(r["information_class"] == S.EX_POST_REVISABLE for r in rows)


def test_boundary_real_excerpt():
    rows = T.normalise_boundary(T.ckan_records([load_fixture("neso_boundary_excerpt.json")]), CTX)
    assert {r["boundary"] for r in rows} >= {"B4_B5_MIN", "B6", "GM_SNOW"}
    assert all(r["limit_mw"] > 0 for r in rows)


def test_boundary_actual_published_before_its_week_is_known_in_advance():
    rec = {"Publication Date": "2026-11-18", "Data Date": "2026-11-21", "B6_Actual": 4800, "B6_Forecast": 4600}
    late = dict(rec, **{"Publication Date": "2026-11-25"})
    rows = {(r["publication_date"], r["measure_type"]): r for r in T.normalise_boundary([rec, late], CTX)}
    early = rows[("2026-11-18", "actual")]
    assert early["measure_type"] == "actual"  # source label preserved, never relabelled as forecast
    assert early["information_class"] == S.EX_ANTE_PUBLISHED
    assert rows[("2026-11-18", "forecast")]["information_class"] == S.FORECAST_PUBLISHED
    assert rows[("2026-11-25", "actual")]["information_class"] == S.EX_POST_REVISABLE
    assert rows[("2026-11-25", "forecast")]["information_class"] == S.UNKNOWN_ASOF
    assert str(early["available_at_utc"]).startswith("2026-11-19")  # day after publication


def test_constraint_costs_text_and_thousands_separators():
    recs = T.ckan_records([load_fixture("neso_constraint_breakdown_2025-2026_excerpt.json")])
    assert isinstance(recs[0]["Thermal constraints cost"], str)  # real source quirk
    ctx = T.Context("2026-11-18T10:00:00Z", "neso:x", "raw/x", {"financial_year": "2025-2026"})
    rows = T.normalise_constraint_costs(recs, ctx)
    assert rows[0]["thermal_constraints_cost_gbp"] == 3535292.0
    assert rows[0]["thermal_constraints_volume_mwh"] < 0  # source sign convention preserved
    assert T.numeric("2,128,995", "x", thousands=True) == 2128995.0
    assert rows[0]["financial_year"] == "2025-2026"


def test_wind_forecast_publish_window_and_horizon():
    recs = T.elexon_records([load_fixture("elexon_windfor_2026-10-24_excerpt.json")])
    ctx = T.Context("2026-11-18T10:00:00Z", "elexon:WINDFOR", "raw/x", {"publish_date": "2026-10-24"})
    rows = T.normalise_wind_forecast(recs, ctx)
    assert rows and all(r["published_at_utc"].startswith("2026-10-24") for r in rows)
    assert all(r["available_at_utc"] == r["published_at_utc"] for r in rows)
    assert any(r["forecast_horizon_hours"] < 0 for r in rows)  # past targets are present in source
    outside = T.Context("x", "x", "x", {"publish_date": "2026-10-23"})
    assert T.normalise_wind_forecast(recs, outside) == []


def test_outturn_and_demand_real_fixtures():
    wind = T.normalise_wind_outturn(T.elexon_records([load_fixture("elexon_fuelhh_wind_2026-10-25.json")]), CTX)
    demand = T.normalise_demand_outturn(T.elexon_records([load_fixture("elexon_demand_outturn_2026-10-25.json")]), CTX)
    assert len(wind) == 50 and len(demand) == 50
    assert all(r["information_class"] == S.EX_POST_OBSERVATION for r in wind + demand)
    ctx = T.Context("2026-11-18T10:00:00Z", "elexon:NDF", "raw/x", {"publish_date": "2026-10-24"})
    ndf = T.normalise_demand_forecast(T.elexon_records([load_fixture("elexon_ndf_2026-10-24_excerpt.json")]), ctx)
    assert ndf and all(r["forecast_horizon_hours"] > 0 for r in ndf)


def test_non_wind_fuel_rows_are_ignored():
    rec = load_fixture("elexon_fuelhh_wind_2026-10-25.json")["data"][0]
    assert T.normalise_wind_outturn([{**rec, "fuelType": "CCGT"}], CTX) == []


def test_to_arrow_types_and_required_columns():
    rows = T.normalise_system_prices(T.elexon_records([load_fixture("elexon_system_prices_2026-10-25.json")]), CTX)
    table = T.to_arrow(list(reversed(rows)), S.SYSTEM_PRICES)
    assert table.schema.field("start_time_utc").type == pa.timestamp("us", tz="UTC")
    assert table.schema.field("settlement_date").type == pa.date32()
    assert table.column("settlement_period").to_pylist()[:3] == [1, 2, 3]  # sorted by key
    assert table.column("settlement_date")[0].as_py() == date(2026, 10, 25)
    with pytest.raises(ValueError, match="required column"):
        T.to_arrow([{**rows[0], "start_time_utc": None}], S.SYSTEM_PRICES)


def test_naive_and_non_finite_values_rejected():
    with pytest.raises(ValueError):
        T.iso_utc("2026-10-25T00:00:00")
    with pytest.raises(ValueError):
        T.numeric("nan", "x")


def test_suspect_outturn_drops_flags_isolated_collapse_only():
    import pandas as pd
    from gbgrid.quality import suspect_drops
    start = pd.date_range("2025-03-11T08:00Z", periods=10, freq="30min")
    mw = [9100, 9200, 9150, 9369, 0, 0, 1553, 8999, 9050, 9000]  # pattern seen on 2025-03-11
    df = pd.DataFrame({"start_time_utc": start, "generation_mw": mw, "settlement_period": range(17, 27),
                       "settlement_date": [date(2025, 3, 11)] * 10,
                       "published_at_utc": start + pd.Timedelta(hours=4)})
    out = suspect_drops(df, "generation_mw")
    assert out["rows"] == 2 and out["examples"][0].startswith("2025-03-11#21: 0 MW")  # 1,553 MW is above 25%
    calm = df.assign(generation_mw=[300, 250, 0, 280, 310, 0, 290, 300, 305, 295])  # low wind: below floor
    assert suspect_drops(calm, "generation_mw")["rows"] == 0
