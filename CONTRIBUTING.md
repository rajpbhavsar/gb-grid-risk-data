# Contributing

Bug reports, data-quality findings and source corrections are the most useful contributions.

## Reporting a data problem

Open an issue with the "Data problem" template. Include:
- the table, settlement date and period, or the target time;
- what you expected, and the source evidence (an Elexon or NESO page, API response or document);
- the release version, or the `content_fingerprint` from `manifest.json`.

## Changing code

```bash
pip install -e ".[dev,examples]"
python -m pytest -q
```

- Run the tests from a clone; the source distribution does not include the fixtures.
- Tests run offline. A new behaviour needs a test, using a trimmed real API excerpt in `tests/fixtures/` where possible.
- Keep tables at their native grain. Do not add joins across grains.
- Every row must keep `information_class`, `available_at_utc` and `available_at_basis`. Do not describe data as leakage-free unless its availability time comes from the source.
- Negative and extreme prices are valid. Never filter or cap them.
- Do not commit data, credentials or large files. Real data lives outside the repository (`GBGRID_DATA_ROOT`).
- The data dictionary is generated: after changing `src/gbgrid/schemas.py`, regenerate its column reference from `gbgrid schema`.

## Licence

Code contributions are accepted under the MIT licence. Data keeps its source licences (`docs/licensing.md`).
