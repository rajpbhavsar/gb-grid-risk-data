import pandas as pd
import pytest

from gbgrid import schemas as S
from gbgrid.asof import LeakageError, assert_known_at, forecast_asof, known_at

T = lambda s: pd.Timestamp(s, tz="UTC")  # noqa: E731


def frame():
    return pd.DataFrame({
        "start_time_utc": [T("2026-10-25 12:00")] * 3 + [T("2026-10-25 13:00")],
        "available_at_utc": [T("2026-10-24 03:30"), T("2026-10-24 10:30"), T("2026-10-25 11:30"),
                             T("2026-10-24 03:30")],
        "available_at_basis": [S.BASIS_PUBLISH_TIME] * 4,
        "generation_mw": [100.0, 200.0, 300.0, 400.0],
    })


def test_known_at_filters_future_and_unknown_rows():
    df = frame()
    df.loc[3, "available_at_basis"] = S.BASIS_UNKNOWN
    got = known_at(df, T("2026-10-24 12:00"))
    assert got["generation_mw"].tolist() == [100.0, 200.0]


def test_assert_known_at_raises_on_leakage():
    df = frame()
    with pytest.raises(LeakageError, match="after"):
        assert_known_at(df, T("2026-10-24 12:00"))
    df2 = df.iloc[:2].copy()
    df2.loc[0, "available_at_basis"] = S.BASIS_UNKNOWN
    df2.loc[0, "available_at_utc"] = pd.NaT
    with pytest.raises(LeakageError, match="unverifiable"):
        assert_known_at(df2, T("2026-10-26 00:00"))
    assert_known_at(df.iloc[:2], T("2026-10-24 10:30"))  # exact boundary is allowed


def test_forecast_asof_never_uses_later_vintage():
    targets = pd.DataFrame({"start_time_utc": [T("2026-10-25 12:00"), T("2026-10-25 13:00"), T("2026-10-25 12:00")],
                            "decision_time_utc": [T("2026-10-24 12:00"), T("2026-10-24 12:00"), T("2026-10-24 01:00")]})
    out = forecast_asof(frame(), targets, value_cols=["generation_mw"])
    assert out["generation_mw"].tolist()[:2] == [200.0, 400.0]
    assert pd.isna(out["generation_mw"].iloc[2])  # nothing published yet -> missing, not leaked
    assert (out["forecast_available_at_utc"].dropna() <= out["decision_time_utc"][out["forecast_available_at_utc"].notna()]).all()


def test_naive_decision_time_rejected():
    with pytest.raises(ValueError):
        known_at(frame(), pd.Timestamp("2026-10-24 12:00"))




# ---- asof_features -------------------------------------------------------------------------------

def _vintages(value_col, target="2026-10-25 12:00"):
    """Vintages for one target hour: issued 03:30 D-1, 10:30 and 12:30 (after the target starts),
    one with unknown availability and one restated after the fact (unknown_asof)."""
    issued = [T("2026-10-24 03:30"), T("2026-10-25 10:30"), T("2026-10-25 12:30"), T("2026-10-25 09:00"),
              T("2026-10-25 09:30")]
    return pd.DataFrame({
        "start_time_utc": [T(target)] * 5,
        "published_at_utc": issued,
        "available_at_utc": issued[:3] + [pd.NaT, issued[4]],
        "available_at_basis": [S.BASIS_PUBLISH_TIME] * 3 + [S.BASIS_UNKNOWN, S.BASIS_PUBLISH_TIME],
        "information_class": [S.FORECAST_PUBLISHED] * 4 + [S.UNKNOWN_ASOF],
        "retrieved_at_utc": [T("2026-11-18 15:00")] * 5,
        value_col: [100.0, 200.0, 300.0, 999.0, 888.0],
    })


def _frames():
    return {"wind_forecast": _vintages("generation_mw"), "demand_forecast": _vintages("demand_mw")}


def _targets(rows):
    return pd.DataFrame({"start_time_utc": [T(a) for a, _ in rows], "decision_time_utc": [T(b) for _, b in rows]})


def test_asof_features_selects_latest_vintage_published_before_decision():
    from gbgrid.asof import asof_features
    targets = _targets([("2026-10-25 12:00", "2026-10-25 11:00"),   # 10:30 vintage is the latest eligible
                        ("2026-10-25 12:30", "2026-10-25 11:00"),   # half-hour maps to the 12:00 WINDFOR hour
                        ("2026-10-25 12:00", "2026-10-25 10:00"),   # 10:30 published after decision: use 03:30
                        ("2026-10-25 12:00", "2026-10-24 01:00")])  # nothing published yet: missing
    out, rep = asof_features(targets, frames=_frames())
    assert out["wind_forecast_value"].tolist()[:3] == [200.0, 200.0, 100.0]
    assert pd.isna(out.loc[3, "wind_forecast_value"]) and pd.isna(out.loc[3, "wind_forecast_issued_at_utc"])
    d = out["demand_forecast_value"]
    assert d[0] == 200.0 and pd.isna(d[1])  # NDF is per settlement period: no 12:30 vintage exists
    chosen = out["wind_forecast_value"].notna()
    assert (out.loc[chosen, "wind_forecast_available_at_utc"] <= out.loc[chosen, "decision_time_utc"]).all()
    assert out.loc[0, "wind_forecast_lead_hours"] == 1.5
    assert out.loc[0, "wind_forecast_availability_basis"] == S.BASIS_PUBLISH_TIME
    assert out.loc[0, "wind_forecast_retrieved_at_utc"] == T("2026-11-18 15:00")
    s = rep["sources"]["wind_forecast"]
    assert s["excluded_unverifiable_availability"] == 2 and s["excluded_issued_at_or_after_target_start"] == 1
    assert s["targets_with_vintage"] == 3 and s["coverage"] == 0.75
    assert rep["mode"] == "predictive" and "not independently shown" in rep["guarantee"]


def test_predictive_mode_rejects_decision_at_or_after_target_start():
    from gbgrid.asof import asof_features
    for decision in ("2026-10-25 12:00", "2026-10-25 13:00"):  # exactly at start, and after
        targets = _targets([("2026-10-25 12:00", "2026-10-25 11:00"), ("2026-10-25 12:00", decision)])
        with pytest.raises(ValueError, match="mode='retrospective'"):
            asof_features(targets, frames=_frames())


def test_retrospective_mode_allows_late_decisions_but_never_post_start_vintages():
    from gbgrid.asof import asof_features
    targets = _targets([("2026-10-25 12:00", "2026-10-25 13:00")])  # the 12:30 vintage now exists
    out, rep = asof_features(targets, frames=_frames(), mode="retrospective")
    assert out.loc[0, "wind_forecast_value"] == 200.0  # still the 10:30 vintage: 12:30 is not a forecast
    assert rep["mode"] == "retrospective" and rep["decision_at_or_after_target_start"] == 1
    with pytest.raises(ValueError, match="mode must be"):
        asof_features(targets, frames=_frames(), mode="anything")


def test_duplicate_vintages_collapsed_or_rejected():
    from gbgrid.asof import asof_features
    targets = _targets([("2026-10-25 12:00", "2026-10-25 11:00")])
    wind = _vintages("generation_mw")
    exact = pd.concat([wind, wind.iloc[[1]]], ignore_index=True)
    out, rep = asof_features(targets, sources=["wind_forecast"], frames={"wind_forecast": exact})
    assert out.loc[0, "wind_forecast_value"] == 200.0
    assert rep["sources"]["wind_forecast"]["exact_duplicate_vintages_collapsed"] == 1
    clash = pd.concat([wind, wind.iloc[[1]].assign(generation_mw=250.0)], ignore_index=True)
    with pytest.raises(ValueError, match="conflicting"):
        asof_features(targets, sources=["wind_forecast"], frames={"wind_forecast": clash})


def test_order_and_index_preserved():
    from gbgrid.asof import asof_features
    targets = _targets([("2026-10-25 12:00", "2026-10-24 01:00"), ("2026-10-25 12:00", "2026-10-25 11:00"),
                        ("2026-10-25 12:00", "2026-10-25 10:00")])
    targets.index = [7, 7, 3]  # duplicate and unsorted labels
    out, _ = asof_features(targets, sources=["wind_forecast"], frames={"wind_forecast": _vintages("generation_mw")})
    assert list(out.index) == [7, 7, 3]
    assert out["wind_forecast_value"].iloc[1:].tolist() == [200.0, 100.0] and pd.isna(out["wind_forecast_value"].iloc[0])


def test_clock_change_targets_map_to_their_own_vintages():
    """2025-10-26: 01:00 BST and 01:00 GMT are 00:00 and 01:00 UTC; 2025-03-30: 01:00 UTC is 02:00 BST."""
    from gbgrid.asof import asof_features
    starts = ["2025-10-26 00:00", "2025-10-26 00:30", "2025-10-26 01:00", "2025-10-26 01:30", "2025-03-30 01:00"]
    issued = T("2025-03-29 05:00")
    ndf = pd.DataFrame({"start_time_utc": [T(s) for s in starts], "published_at_utc": [issued] * 5,
                        "available_at_utc": [issued] * 5, "available_at_basis": [S.BASIS_PUBLISH_TIME] * 5,
                        "information_class": [S.FORECAST_PUBLISHED] * 5, "retrieved_at_utc": [issued] * 5,
                        "demand_mw": [1.0, 2.0, 3.0, 4.0, 5.0]})
    targets = _targets([(s, "2025-03-29 09:00") for s in starts])
    out, _ = asof_features(targets, sources=["demand_forecast"], frames={"demand_forecast": ndf})
    assert out["demand_forecast_value"].tolist() == [1.0, 2.0, 3.0, 4.0, 5.0]


def test_asof_features_rejects_ex_post_tables_and_bad_times():
    from gbgrid.asof import asof_features
    targets = _targets([("2026-10-25 12:00", "2026-10-25 06:00")])
    for table in ("system_prices", "wind_outturn", "demand_outturn", "constraint_costs", "boundary_limits"):
        with pytest.raises(LeakageError, match="not a forecast table"):
            asof_features(targets, sources=[table], frames={})
    naive = targets.assign(decision_time_utc=pd.Timestamp("2026-10-25 06:00"))
    with pytest.raises(ValueError, match="timezone-aware"):
        asof_features(naive, frames=_frames(), sources=["wind_forecast"])
    missing = targets.assign(decision_time_utc=pd.Series([pd.NaT], dtype="datetime64[ns, UTC]"))
    with pytest.raises(ValueError, match="missing values"):
        asof_features(missing, frames=_frames(), sources=["wind_forecast"])


def test_mixed_datetime_resolutions_are_aligned():
    """Parquet timestamps are microsecond; timestamps built in pandas are often nanosecond.
    pandas 2.x merge_asof rejects mixed units unless they are aligned."""
    from gbgrid.asof import asof_features
    wind = _vintages("generation_mw")
    for col in ("start_time_utc", "published_at_utc", "available_at_utc", "retrieved_at_utc"):
        wind[col] = wind[col].dt.as_unit("us")
    targets = _targets([("2026-10-25 12:00", "2026-10-25 11:00")])
    targets["start_time_utc"] = targets["start_time_utc"].dt.as_unit("us")
    targets["decision_time_utc"] = targets["decision_time_utc"].dt.as_unit("ns")
    out, _ = asof_features(targets, sources=["wind_forecast"], frames={"wind_forecast": wind})
    assert out.loc[0, "wind_forecast_value"] == 200.0


# ---- settlement dates are London dates, target starts are UTC ---------------------------------------

@pytest.fixture
def ndf_folder(tmp_path):
    """On-disk demand_forecast for clock-change years: one vintage per period, issued two days ahead.
    The value encodes the settlement date and period, so a misaligned match cannot pass unnoticed."""
    from datetime import date, datetime, timedelta, timezone

    from gbgrid.pipeline import write_table_files
    from gbgrid.settlement import date_range, period_start_utc, periods_in_day
    from gbgrid.transform import to_arrow

    rows = []
    for first, last in (("2024-02-28", "2024-03-01"), ("2024-03-30", "2024-04-02"), ("2024-10-26", "2024-10-28"),
                        ("2024-12-31", "2025-01-02"), ("2025-03-29", "2025-04-01"), ("2025-07-09", "2025-07-12"),
                        ("2025-10-24", "2025-10-28")):
        for d in date_range(date.fromisoformat(first), date.fromisoformat(last)):
            issued = datetime(d.year, d.month, d.day, 3, tzinfo=timezone.utc) - timedelta(days=2)
            for p in range(1, periods_in_day(d) + 1):
                start = period_start_utc(d, p)
                rows.append({"settlement_date": d, "settlement_period": p, "start_time_utc": start,
                             "published_at_utc": issued, "demand_mw": d.toordinal() * 100.0 + p,
                             "forecast_horizon_hours": (start - issued).total_seconds() / 3600,
                             "information_class": S.FORECAST_PUBLISHED, "available_at_utc": issued,
                             "available_at_basis": S.BASIS_PUBLISH_TIME, "retrieved_at_utc": issued,
                             "source_dataset": "test", "source_snapshot": "test"})
    write_table_files(to_arrow(rows, S.DEMAND_FORECAST), S.DEMAND_FORECAST, tmp_path)
    return tmp_path


def _demand(folder, starts):
    from gbgrid.asof import asof_features
    targets = pd.DataFrame({"start_time_utc": starts})
    targets["decision_time_utc"] = targets["start_time_utc"] - pd.Timedelta(hours=15)
    return asof_features(targets, sources=["demand_forecast"], data_dir=folder)


def _expected(starts):
    from gbgrid.settlement import settlement_period_of
    keys = [settlement_period_of(t.to_pydatetime()) for t in starts]
    return [d.toordinal() * 100.0 + p for d, p in keys]


@pytest.mark.parametrize("day", ["2024-02-29", "2024-03-31", "2024-10-26", "2024-10-27", "2024-12-31", "2025-01-01",
                                 "2025-03-30", "2025-03-31", "2025-07-10", "2025-10-25", "2025-10-26"])
def test_utc_day_of_targets_keeps_every_demand_vintage(ndf_folder, day):
    """In summer the periods starting 23:00 and 23:30 UTC belong to the next settlement date."""
    starts = pd.date_range(day, periods=48, freq="30min", tz="UTC")
    out, report = _demand(ndf_folder, starts)
    assert out["demand_forecast_value"].tolist() == _expected(starts)
    assert report["sources"]["demand_forecast"]["coverage"] == 1.0


def test_features_do_not_depend_on_how_targets_are_batched(ndf_folder):
    starts = pd.date_range("2025-10-25 22:00", "2025-10-27 01:30", freq="30min", tz="UTC")
    whole, _ = _demand(ndf_folder, starts)
    single = [_demand(ndf_folder, starts[[i]])[0]["demand_forecast_value"].iloc[0] for i in range(len(starts))]
    assert single == whole["demand_forecast_value"].tolist() == _expected(starts)


@pytest.mark.parametrize("day, n", [("2025-03-30", 46), ("2025-07-10", 48), ("2025-10-26", 50)])
def test_targets_in_london_time_match_utc_targets(ndf_folder, day, n):
    local = pd.date_range(day, pd.Timestamp(day) + pd.Timedelta(days=1), freq="30min", tz="Europe/London",
                          inclusive="left")
    assert len(local) == n
    out, _ = _demand(ndf_folder, local)
    assert out["demand_forecast_value"].tolist() == _expected(local.tz_convert("UTC"))
    assert out["start_time_utc"].tolist() == list(local)  # the caller's own columns are returned unchanged


def test_london_time_targets_read_the_right_wind_hours(tmp_path):
    """WINDFOR files are filtered by UTC date; local midnight in summer is 23:00 UTC the day before."""
    from gbgrid.asof import asof_features
    from gbgrid.pipeline import write_table_files
    from gbgrid.transform import to_arrow
    issued = T("2025-10-24 03:00").to_pydatetime()
    hours = pd.date_range("2025-10-25 20:00", "2025-10-27 03:00", freq="h", tz="UTC")
    rows = [{"published_at_utc": issued, "start_time_utc": h.to_pydatetime(), "forecast_horizon_hours": 1.0,
             "generation_mw": float(i), "information_class": S.FORECAST_PUBLISHED, "available_at_utc": issued,
             "available_at_basis": S.BASIS_PUBLISH_TIME, "retrieved_at_utc": issued, "source_dataset": "test",
             "source_snapshot": "test"} for i, h in enumerate(hours)]
    write_table_files(to_arrow(rows, S.WIND_FORECAST), S.WIND_FORECAST, tmp_path)
    local = pd.date_range("2025-10-26", "2025-10-27", freq="30min", tz="Europe/London", inclusive="left")
    targets = pd.DataFrame({"start_time_utc": local, "decision_time_utc": local - pd.Timedelta(hours=15)})
    out, _ = asof_features(targets, sources=["wind_forecast"], data_dir=tmp_path)
    assert out["wind_forecast_value"].tolist() == [3.0 + i // 2 for i in range(50)]


def test_frames_in_london_time_match_utc_frames():
    from gbgrid.asof import asof_features
    targets = _targets([("2026-10-25 12:00", "2026-10-25 11:00"), ("2026-10-25 12:30", "2026-10-25 10:00")])
    expected, _ = asof_features(targets, sources=["wind_forecast"], frames=_frames())
    london = {n: f.assign(**{c: f[c].dt.tz_convert("Europe/London") for c in f if c.endswith("_utc")})
              for n, f in _frames().items()}
    for t in (targets, targets.apply(lambda c: c.dt.tz_convert("Europe/London"))):
        out, _ = asof_features(t, sources=["wind_forecast"], frames=london)
        assert out["wind_forecast_value"].tolist() == expected["wind_forecast_value"].tolist() == [200.0, 100.0]


@pytest.mark.parametrize("name", ["_key", "_row", "_target", "_decision", "published_at_utc", "available_at_utc",
                                  "forecast_available_at_utc", "generation_mw", "available_at_basis"])
@pytest.mark.parametrize("role", ["target_col", "decision_col"])
def test_caller_column_names_never_change_the_selection(name, role):
    """A decision column called ``_key`` was once overwritten by the target start, which leaked."""
    from gbgrid.asof import asof_features
    default = {"target_col": "start_time_utc", "decision_col": "decision_time_utc"}[role]
    targets = _targets([("2026-10-25 12:00", "2026-10-25 10:00")]).rename(columns={default: name})
    out, _ = asof_features(targets, sources=["wind_forecast"], frames=_frames(), **{role: name})
    assert out["wind_forecast_value"].tolist() == [100.0]  # the 10:30 vintage came after the decision


def test_empty_targets_give_empty_features(ndf_folder):
    out, report = _demand(ndf_folder, pd.DatetimeIndex([], tz="UTC"))
    assert out.empty and "demand_forecast_value" in out and report["targets"] == 0
