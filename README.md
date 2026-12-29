# Fidelity CSV → QFX for YNAB

Convert a Fidelity account history CSV into a QFX file for YNAB. Keep everyday spending, deposits and cash dividends in your register while filtering out trades and matched reinvestments.

Use the converter for manual imports or to fill gaps in linked transactions. If your balance drifts, the reconciliation tool compares your Fidelity and YNAB exports to help you find missing or duplicate entries.

## Run with Python on macOS or Windows

Both tools open desktop windows and process files locally. They use the Python standard library, including Tkinter. You don’t need to install any third-party packages or enter account credentials.

1. Install [Python 3](https://www.python.org/downloads/) if needed.
2. [Download the source ZIP](https://github.com/matthew-t-irwin/fidelity-csv-to-qfx/archive/refs/heads/main.zip) and extract it to a writable folder. Keep `fidelity_to_qfx.py` and `reconcile_ynab.py` together.
3. Open a terminal in the extracted folder. Use the command for the tool you want.

| Tool | macOS Terminal | Windows PowerShell |
| --- | --- | --- |
| Convert Fidelity CSV to QFX | `python3 fidelity_to_qfx.py` | `py fidelity_to_qfx.py` |
| Reconcile Fidelity and YNAB | `python3 reconcile_ynab.py` | `py reconcile_ynab.py` |

**Mac tip:** In Terminal, type `cd` followed by a space, drag the extracted folder into the window and press Return. To check Tkinter, run `python3 -m tkinter`. A small demo window should appear. Close it before starting the converter.

**Windows option:** If you prefer a standalone app, download the portable [converter](https://github.com/matthew-t-irwin/fidelity-csv-to-qfx/releases/latest/download/FidelityToQFX.exe) or [reconciliation tool](https://github.com/matthew-t-irwin/fidelity-csv-to-qfx/releases/latest/download/YNABReconcile.exe) for Windows x64. [Release notes and checksums](https://github.com/matthew-t-irwin/fidelity-csv-to-qfx/releases/latest) are available on GitHub.

![FidelityToQFX showing eight imported transactions and two excluded rows for the DEMO account](docs/screenshots/converter.png)

*In this fictional April export, the converter keeps eight transactions and skips a dividend and its matching reinvestment. The two excluded rows net to $0.*

## Why filter the CSV?

A straight conversion can put fund activity in the same register as groceries and paychecks. Suppose Fidelity reports a $12.40 SPAXX dividend and automatically reinvests it. Importing both rows adds two entries to reconcile. Importing only the dividend makes it look like you have $12.40 more to spend.

| Example Fidelity history | What reaches YNAB |
| --- | --- |
| DIRECT DEPOSIT ACME (Cash) · +$1,500 | ACME · +$1,500 |
| DEBIT CARD PURCHASE CORNER MARKET (Cash) · −$42 | CORNER MARKET · −$42 |
| DIVIDEND RECEIVED · SPAXX · +$12.40 | Skipped with the matching reinvestment |
| REINVESTMENT · SPAXX · −$12.40 | Skipped with the matching dividend |
| DIVIDEND RECEIVED · ABC · +$9.75 | Cash dividend · +$9.75 |
| CHANGE IN MARKET VALUE · +$87 | Skipped because it is a valuation change |

The three imported transactions keep their original descriptions in the memo. The log explains each exclusion.

### What happens to cash dividends?

**Cash dividends are included, even when they have a ticker.** For brokerage and cash management exports, the converter looks for a positive `DIVIDEND RECEIVED` and a negative `REINVESTMENT` with the same account, run date, symbol and dollar amount. It skips both rows and records the exclusions in the log. Either row can appear first. If two identical dividends share one matching reinvestment, one dividend is imported.

Matching only covers the selected CSV. A partial reinvestment, a different posting date or a missing row can leave the full dividend in the QFX. Unmatched reinvestments are still excluded. Check **Open log** and compare the cash total with Fidelity in these cases, especially at the edges of your export.

The converter also skips zero amounts, securities purchases and sales (`YOU BOUGHT` and `YOU SOLD`), market value changes and other rows with a symbol besides blank or `CASH`. This tool does not track investment performance.

## Import in three steps

1. Choose the dates you need and export transaction history for **one Fidelity account** as a CSV.
2. Open the converter and click **Choose CSV…**. Conversion starts immediately and replaces any same-named QFX beside the CSV.
3. Check the account, dates and totals. Click **Open log** to review exclusions or parsing errors. Import the QFX into the corresponding YNAB account and review matches, especially for overlapping dates. The file contains transactions only. Set your opening balance separately.

## Privacy

Both apps process the files you select on your computer. They do not connect to Fidelity or YNAB, upload your data, collect analytics or send crash reports. The project maintainers receive no data from the apps. You choose whether to import the QFX into YNAB.

The converter saves a QFX beside your CSV. Both apps write local logs or reports in `log/` beside the app. These files can contain account numbers, transaction details and file paths in plain text. Keep them private and out of bug reports. If you use a synced folder, your sync service may copy them to the cloud.

## When the balances disagree

Open the reconciliation tool. Choose the Fidelity CSV and a YNAB **Export Selected Transactions** CSV covering the same account and period. Set the cutoff date and click **Reconcile**.

Use a **single-account Fidelity CSV** for reconciliation. The report compares unfiltered Fidelity activity (including dividends and reinvestments) with YNAB entries by amount within a date window (seven days by default). Check unmatched rows on both sides for missed imports, duplicate charges or a YNAB reconciliation adjustment. Equal amounts can match by coincidence. The report gives you leads to investigate and never edits YNAB or deletes adjustments.

![YNABReconcile showing seven matches and an unmatched $24.50 Cedar Books purchase](docs/screenshots/reconcile.png)

*In this fictional example, a $24.50 purchase at Cedar Books is missing from YNAB, leaving its balance $24.50 higher than Fidelity’s.*

## Other exports

- **All accounts** keeps only Cash rows and merges them into one QFX under the first detected account number. Export separately to keep registers separate.
- **401(k)** uses a separate parser for Date, Investment, Transaction Type, Shares/Unit and Amount. It skips market value changes. The standard brokerage filters above do not apply.

## Testing

Run `python3 -m unittest` for the unit tests. To exercise each window with fictional data, run `python3 smoke_gui.py converter` and `python3 smoke_gui.py reconcile`. On Windows, replace `python3` with `py`.

Independent community project, unaffiliated with Fidelity or YNAB. [MIT license](LICENSE).
