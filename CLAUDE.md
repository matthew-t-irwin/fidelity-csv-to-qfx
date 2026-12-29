# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

`fidelity_to_qfx.py` — a single-file Python CLI/GUI tool that converts Fidelity account history CSV exports into QFX files for import into YNAB (or any OFX-compatible tool). See `README.md` for full user-facing documentation of formats, inclusion/exclusion rules, and logging.

`reconcile_ynab.py` — a companion tool for when the user's YNAB balance for this account drifts from their real Fidelity balance. Diffs a Fidelity CSV against a YNAB "Selected Transactions" export and reports what's unmatched on either side.

## Setup & Running

No external dependencies (stdlib only, including `tkinter` for the file picker).

```bash
python fidelity_to_qfx.py
```

Opens a small tkinter window (`run_gui`): picking a CSV converts it immediately to `<input>.qfx` (no Convert button, no up-front output choice) and shows a colored status banner + results card with Open log / Open folder / Save copy as… buttons. Errors show in the banner, not in modal dialogs. A CSV path passed as `argv[1]` converts on launch (this is how drag-onto-exe works). The window is styled with plain `tk` widgets (not ttk) so colors apply; it sets Windows DPI awareness and scales pixel spacing through `px()`. Writes a diagnostic log to `log/` (see below).

```bat
build_exe.bat
```

Builds `dist\FidelityToQFX.exe` and `dist\YNABReconcile.exe` with PyInstaller (`--onefile --windowed`; intermediates go to `%TEMP%`). Rebuild after any change to either script (the reconcile exe bundles `fidelity_to_qfx.py` too, for `app_dir`/`open_path`). When frozen, `reconcile_ynab.py`'s `main()` always opens the GUI (dropped files pre-fill the pickers) and never takes the printing CLI path. Because it's windowed there's no console: `sys.stdout` is `None`, so **never add `print()` calls to the conversion path**. Report results through `csv_to_qfx`'s return dict and errors through `ConversionError`.

```bash
python reconcile_ynab.py <fidelity_csv> <ynab_csv> [--as-of YYYY-MM-DD] [--tolerance-days N]
```

Run with either file missing to open a tkinter window (`run_gui`, pre-filled with any arguments given): pick both files, set as-of date and tolerance, Reconcile, and read the summary + full report in-window with an Open log button. It imports `app_dir`/`open_path` from `fidelity_to_qfx.py`, so the two scripts must sit side by side. See the "Reconciling against YNAB" section in `README.md` for the full explanation of what it does and how to read its output; the short version is in Architecture below.

## Architecture

Everything lives in `fidelity_to_qfx.py`.

- **Format detection** (`detect_format`): Fidelity exports three CSV shapes — single-account, multi-account ("all accounts"), and 401(k). Detected from the header row.
- **Parsing** (`parse_standard_csv`, `parse_401k_csv`): each returns `(transactions, account_id)`; both accept optional `excluded`/`parse_errors` lists that get populated in place with per-row diagnostic detail for the log.
- **Inclusion logic**: `skip_reason` lets dividends through the symbol filter. `parse_standard_csv` removes matching dividend credits one-to-one using a counter of reinvestment debits by account, date, symbol and magnitude.
- **QFX generation** (`build_qfx`): sorts transactions by date, assigns `FITID` as `<date>-<position within this run>` (not a content hash — dedup on re-import relies on YNAB's own matching, not this ID), and renders the OFX/QFX SGML.
- **Diagnostic logging** (`write_log`, `LOG_DIR`): every run writes a timestamped log to `log/` (created next to the script) recording included/excluded counts and sums, every excluded row with its reason, and any row that raised a parse error and was silently dropped. This is the primary tool for auditing why a YNAB balance might drift from the real Fidelity balance — check here first before re-deriving exclusion logic from scratch.
- **`csv_to_qfx`** returns a summary dict (format, account, counts/sums, date range, log path) and raises `ConversionError` for unrecognized/empty files — no printing or `sys.exit`, so the GUI can show the result.
- **`app_dir()`**: folder of the script, or of the `.exe` when frozen (`sys.frozen`). `LOG_DIR` is built from it, because under PyInstaller onefile `__file__` points into a temp dir that's deleted on exit.
- **Account ID**: taken from the CSV's account-number column when present, else parsed from the input filename (`Account_XXXXXXXXX` pattern).

`reconcile_ynab.py`:

- **`load_fidelity`** deliberately does **not** apply `skip_reason`/exclusion logic — it loads every raw dollar-amount row from the CSV, because the point of reconciliation is to compare against Fidelity's true ledger, not against what the QFX chose to include.
- **`load_ynab`** merges consecutive same-date rows whose memo starts with `Split (` into one combined transaction (e.g. a mortgage payment split into interest + principal lines) before matching, since Fidelity only shows it as a single debit.
- **`reconcile`** does global greedy matching on `(amount, date-within-tolerance)` pairs, smallest date-gap first, so it doesn't accidentally pair a closer real match with a coincidentally-same-amount decoy.
- Known real-world unmatched patterns worth checking for first, before assuming something new: **`OUTSTAND AUTH`** memos are pending-authorization holds that a bank/card feed created before the real transaction settled — if the real settled transaction later posted too, both are sitting in YNAB as a duplicate (check for a same-amount, no-`AUTHID` "OUTSTAND AUTH" row alongside a same-amount row with a real `AUTHID`). Also check for YNAB's own auto-generated **"Reconciliation Balance Adjustment"** entries — those mean a past manual reconciliation already papered over a mismatch instead of it being fixed.

## Known gotchas (don't re-discover these)

- The "multi" (all-accounts) format filters to `Type == Cash` but does **not** separate rows by account — if a combined export contains more than one account, their cash activity gets merged into one QFX tagged with whichever account number appeared first in the file.
- The QFX never includes a `<LEDGERBAL>`. YNAB's account balance is opening balance (set manually by the user) + every transaction ever imported — there's no automatic reconciliation against a real statement balance.
- When testing changes by importing the module directly (`from fidelity_to_qfx import ...`) rather than running it as a script, clean up the `__pycache__/` directory it leaves behind.
