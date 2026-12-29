#!/usr/bin/env python3
"""
fidelity_to_qfx.py - Convert Fidelity account history CSV to QFX for YNAB import

Handles all three Fidelity export formats:
  Format A - Single-account:  Run Date, Action, Symbol, Description, Type, ...
  Format B - Multi-account:   Run Date, Account, Account Number, Action, Symbol, ...
  Format C - 401(k):          Date, Investment, Transaction Type, Shares/Unit, Amount

Requirements: Python 3.6+ (no external libraries needed)
"""

from collections import Counter
import csv
import sys
import os
import re
from datetime import datetime


def parse_date(date_str):
    """Convert MM/DD/YYYY to YYYYMMDD for OFX format."""
    dt = datetime.strptime(date_str.strip(), "%m/%d/%Y")
    return dt.strftime("%Y%m%d")


def clean_description(action):
    """Strip trailing '(Cash)' and common prefixes for a cleaner payee name."""
    desc = re.sub(r'\s*\(Cash\)\s*$', '', action).strip()
    for prefix in ("DIRECT DEBIT ", "DIRECT DEPOSIT ", "DEBIT CARD PURCHASE ", "CASH ADVANCE "):
        if desc.upper().startswith(prefix):
            desc = desc[len(prefix):]
            break
    return desc


# Transactions that are pure portfolio rebalances — no net cash impact
EXCLUDE_PREFIXES = (
    "YOU BOUGHT",
    "YOU SOLD",
    "CHANGE IN MARKET VALUE",
    "REINVESTMENT",
)

def parse_amount(value):
    """Accept US thousands separators without guessing ambiguous comma formats."""
    if re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+(\.\d+)?", value):
        value = value.replace(",", "")
    return float(value)


def skip_reason(action, symbol):
    """Apply row filters before matching dividend credits to reinvestments."""
    action_upper = action.upper()
    if action_upper.startswith("DIVIDEND RECEIVED"):
        return None
    for prefix in EXCLUDE_PREFIXES:
        if action_upper.startswith(prefix):
            return f"portfolio activity ({prefix})"

    symbol = symbol.strip() if symbol else ""
    if symbol and symbol.upper() not in ("", "CASH"):
        return f"brokerage trade (symbol={symbol})"

    return None


def trntype_for(amount, action=""):
    """Determine OFX transaction type from amount and action string."""
    if "ATM" in action.upper() or "CASH ADVANCE" in action.upper():
        return "ATM"
    return "CREDIT" if amount > 0 else "DEBIT"


def detect_format(header_row):
    """Detect which of the three Fidelity CSV formats this file uses."""
    cols = [c.strip().lower() for c in header_row]
    if cols[0] == "date" and "investment" in cols and "transaction type" in cols:
        return "401k"
    elif "account" in cols:
        return "multi"
    else:
        return "single"


def parse_standard_csv(reader, fmt, excluded=None, parse_errors=None):
    """Parse Format A (single) or Format B (multi). Returns (transactions, account_id).

    If provided, `excluded` and `parse_errors` lists are appended in place with
    per-row diagnostic detail, for the run log.
    """
    transactions = []
    account_id = "UNKNOWN"
    if excluded is None:
        excluded = []
    if parse_errors is None:
        parse_errors = []

    if fmt == "multi":
        cols = {"date": 0, "account_no": 2, "action": 3, "symbol": 4, "type": 6, "amount": 12}
    else:
        cols = {"date": 0, "account_no": None, "action": 1, "symbol": 2, "type": 4, "amount": 10}

    candidates = []
    reinvestments = Counter()
    for row in reader:
        if not row or not row[0].strip():
            continue
        if re.match(r'.*(brokerage|fidelity|date downloaded).*', row[0].strip(), re.IGNORECASE):
            continue
        if len(row) < 5:
            continue

        try:
            date_str   = row[cols["date"]].strip()
            action     = row[cols["action"]].strip()
            symbol     = row[cols["symbol"]].strip() if len(row) > cols["symbol"] else ""
            tx_type    = row[cols["type"]].strip() if len(row) > cols["type"] else ""
            amount_str = row[cols["amount"]].strip() if len(row) > cols["amount"] else ""

            if not date_str or not amount_str:
                continue

            # Multi-account: skip non-Cash rows (401k etc.)
            if fmt == "multi" and tx_type.lower() != "cash":
                excluded.append({
                    "date": date_str, "action": action, "amount": amount_str,
                    "reason": f"non-cash row (type={tx_type or 'blank'})",
                })
                continue

            # Pick up account number from data if not yet known
            if cols["account_no"] is not None and account_id == "UNKNOWN":
                acct_no = row[cols["account_no"]].strip()
                if acct_no:
                    account_id = acct_no

            amount = parse_amount(amount_str)

            date = parse_date(date_str)
            account = row[cols["account_no"]].strip().upper() if fmt == "multi" else ""
            key = (account, date, symbol.upper(), abs(amount))
            if amount < 0 and action.upper().startswith("REINVESTMENT"):
                reinvestments[key] += 1

            reason = skip_reason(action, symbol)
            if reason:
                excluded.append({
                    "date": date_str, "action": action, "amount": amount,
                    "reason": reason,
                })
                continue

            if amount == 0:
                excluded.append({
                    "date": date_str, "action": action, "amount": amount,
                    "reason": "zero amount",
                })
                continue

            candidates.append((key, date_str, action, amount))

        except (ValueError, IndexError) as e:
            parse_errors.append({"row": row, "error": str(e)})
            continue

    # Fidelity can list either side first. Consume each debit at most once.
    for key, date_str, action, amount in candidates:
        if amount > 0 and action.upper().startswith("DIVIDEND RECEIVED") and reinvestments[key]:
            reinvestments[key] -= 1
            excluded.append({
                "date": date_str, "action": action, "amount": amount,
                "reason": "dividend matched to same-day reinvestment",
            })
            continue
        transactions.append({
            "date": key[1], "amount": amount, "action": action,
            "clean": clean_description(action),
        })

    return transactions, account_id


def parse_401k_csv(reader, account_id, excluded=None, parse_errors=None):
    """Parse Format C (401k): Date, Investment, Transaction Type, Shares/Unit, Amount."""
    transactions = []
    if excluded is None:
        excluded = []
    if parse_errors is None:
        parse_errors = []

    skip_types = {"change in market value"}

    for row in reader:
        if not row or not row[0].strip():
            continue
        if re.match(r'.*(brokerage|fidelity|date downloaded).*', row[0].strip(), re.IGNORECASE):
            continue
        if len(row) < 5:
            continue

        try:
            date_str   = row[0].strip()
            investment = row[1].strip()
            txn_type   = row[2].strip()
            amount_str = row[4].strip()

            if not date_str or not amount_str:
                continue

            action = f"{txn_type} - {investment}"

            if txn_type.lower() in skip_types:
                excluded.append({
                    "date": date_str, "action": action, "amount": amount_str,
                    "reason": f"401(k) excluded type ({txn_type})",
                })
                continue

            amount = parse_amount(amount_str)
            if amount == 0:
                excluded.append({
                    "date": date_str, "action": action, "amount": amount,
                    "reason": "zero amount",
                })
                continue

            transactions.append({
                "date":   parse_date(date_str),
                "amount": amount,
                "action": action,
                "clean":  f"{txn_type[:20]} {investment[:10]}".strip(),
            })

        except (ValueError, IndexError) as e:
            parse_errors.append({"row": row, "error": str(e)})
            continue

    return transactions, account_id


def build_qfx(transactions, account_id):
    """Render a list of transaction dicts to a QFX string."""
    transactions.sort(key=lambda t: t["date"])
    date_counters = {}
    for txn in transactions:
        d = txn["date"]
        date_counters[d] = date_counters.get(d, 0) + 1
        txn["fitid"] = f"{d}-{date_counters[d]}"

    start_date = transactions[0]["date"]
    end_date   = transactions[-1]["date"]
    now_str    = datetime.now().strftime("%Y%m%d%H%M%S")

    lines = [
        "OFXHEADER:100", "DATA:OFXSGML", "VERSION:102", "SECURITY:NONE",
        "ENCODING:USASCII", "CHARSET:1252", "COMPRESSION:NONE",
        "OLDFILEUID:NONE", "NEWFILEUID:NONE", "",
        "<OFX>",
        "<SIGNONMSGSRSV1><SONRS><STATUS>",
        "<CODE>0</CODE><SEVERITY>INFO</SEVERITY>",
        "</STATUS>",
        f"<DTSERVER>{now_str}</DTSERVER>",
        "<LANGUAGE>ENG</LANGUAGE>",
        "</SONRS></SIGNONMSGSRSV1>",
        "<BANKMSGSRSV1><STMTTRNRS>",
        "<TRNUID>1001</TRNUID>",
        "<STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>",
        "<STMTRS><CURDEF>USD</CURDEF>",
        "<BANKACCTFROM>",
        "<BANKID>000000000</BANKID>",
        f"<ACCTID>{account_id}</ACCTID>",
        "<ACCTTYPE>CHECKING</ACCTTYPE>",
        "</BANKACCTFROM>",
        "<BANKTRANLIST>",
        f"<DTSTART>{start_date}</DTSTART>",
        f"<DTEND>{end_date}</DTEND>",
    ]

    for txn in transactions:
        lines += [
            "<STMTTRN>",
            f"<TRNTYPE>{trntype_for(txn['amount'], txn['action'])}</TRNTYPE>",
            f"<DTPOSTED>{txn['date']}</DTPOSTED>",
            f"<TRNAMT>{txn['amount']:.2f}</TRNAMT>",
            f"<FITID>{txn['fitid']}</FITID>",
            f"<NAME>{txn['clean'][:32]}</NAME>",
            f"<MEMO>{txn['action'][:255]}</MEMO>",
            "</STMTTRN>",
        ]

    lines += [
        "</BANKTRANLIST>",
        "</STMTRS></STMTTRNRS>",
        "</BANKMSGSRSV1>",
        "</OFX>",
    ]

    return "\n".join(lines)


def app_dir():
    """Folder containing the script — or the .exe, when frozen by PyInstaller
    (where __file__ points into a temp extraction dir that's deleted on exit)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


LOG_DIR = os.path.join(app_dir(), "log")


def write_log(input_path, output_path, fmt, account_id, transactions, excluded, parse_errors):
    """Write a per-run diagnostic log to log/ so excluded/failed rows can be audited later."""
    os.makedirs(LOG_DIR, exist_ok=True)

    run_time = datetime.now()
    stem = os.path.splitext(os.path.basename(input_path))[0]
    safe_stem = re.sub(r'[^\w\-_. ]', '_', stem)
    log_path = os.path.join(LOG_DIR, f"{run_time.strftime('%Y%m%d_%H%M%S')}_{safe_stem}.log")

    included_sum = sum(t["amount"] for t in transactions)
    excluded_sum = sum(e["amount"] for e in excluded if isinstance(e["amount"], (int, float)))

    lines = [
        "Fidelity CSV -> QFX conversion log",
        f"Run time:      {run_time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"Input file:    {input_path}",
        f"Output file:   {output_path}",
        f"Detected format: {fmt}",
        f"Account ID:    {account_id}",
        "",
        "Summary:",
        f"  Included transactions: {len(transactions)}  (sum: ${included_sum:,.2f})",
        f"  Excluded transactions: {len(excluded)}  (sum: ${excluded_sum:,.2f})",
        f"  Parse errors:          {len(parse_errors)}",
        "",
        "Excluded transactions (with reason):",
    ]

    if excluded:
        for e in excluded:
            amt = e["amount"]
            amt_str = f"${amt:,.2f}" if isinstance(amt, (int, float)) else str(amt)
            lines.append(f"  {e['date']:>12}  {amt_str:>12}  [{e['reason']}]  {e['action']}")
    else:
        lines.append("  (none)")

    lines += ["", "Parse errors (rows that failed to process — check manually!):"]
    if parse_errors:
        for pe in parse_errors:
            lines.append(f"  {pe['error']}: {pe['row']}")
    else:
        lines.append("  (none)")

    with open(log_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    return log_path


def csv_to_qfx(input_path, output_path):
    account_id = "UNKNOWN"
    basename = os.path.basename(input_path)
    match = re.search(r'Account_(\w+)', basename)
    if match:
        account_id = match.group(1)

    excluded = []
    parse_errors = []

    with open(input_path, newline='', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        fmt = None

        for row in reader:
            if not row:
                continue
            first = row[0].strip().lower()
            if first in ("run date", "date"):
                fmt = detect_format(row)
                break

        if fmt is None:
            raise ConversionError("Could not detect file format. Is this a Fidelity CSV?")

        if fmt == "401k":
            transactions, account_id = parse_401k_csv(reader, account_id, excluded, parse_errors)
        else:
            transactions, acct_from_data = parse_standard_csv(reader, fmt, excluded, parse_errors)
            if acct_from_data != "UNKNOWN":
                account_id = acct_from_data

    if not transactions:
        raise ConversionError("No transactions found. Check that the file is a Fidelity account history CSV.")

    qfx_content = build_qfx(transactions, account_id)

    with open(output_path, "w", encoding="ascii", errors="replace") as f:
        f.write(qfx_content)

    log_path = write_log(input_path, output_path, fmt, account_id, transactions, excluded, parse_errors)

    return {
        "format":         fmt,
        "account_id":     account_id,
        "output_path":    output_path,
        "log_path":       log_path,
        "included":       len(transactions),
        "included_sum":   sum(t["amount"] for t in transactions),
        "excluded":       len(excluded),
        "excluded_sum":   sum(e["amount"] for e in excluded if isinstance(e["amount"], (int, float))),
        "parse_errors":   len(parse_errors),
        "start_date":     transactions[0]["date"],
        "end_date":       transactions[-1]["date"],
    }


class ConversionError(Exception):
    """Input file couldn't be converted (unrecognized format, no transactions)."""


def open_path(path):
    """Open a file or folder with its default Windows/macOS/Linux handler."""
    if sys.platform == "win32":
        os.startfile(path)
    else:
        import subprocess
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path])


def run_gui(initial_path=None):
    """Pick a CSV and it converts immediately to <input>.qfx; results show in-window."""
    import shutil
    import tkinter as tk
    from tkinter import filedialog, messagebox, font as tkfont

    if sys.platform == "win32":
        try:  # crisp (non-bitmap-stretched) text on high-DPI displays
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    BG, CARD, BORDER = "#f5f6f8", "#ffffff", "#dfe1e6"
    TEXT, MUTED = "#1f2328", "#656d76"
    ACCENT, ACCENT_HOVER = "#0b6bcb", "#0958a8"
    BANNERS = {  # kind -> (background, foreground)
        "info":  ("#eaf2fb", "#0b4f94"),
        "ok":    ("#e6f4ea", "#1a7f37"),
        "warn":  ("#fff4e0", "#8a5300"),
        "error": ("#fdecec", "#b42318"),
    }
    FORMAT_NAMES = {"single": "Single account", "multi": "All accounts", "401k": "401(k)"}

    root = tk.Tk()
    root.title("Fidelity CSV → QFX for YNAB")
    root.resizable(False, False)
    root.configure(bg=BG)
    scale = root.winfo_fpixels("1i") / 96
    px = lambda n: int(round(n * scale))  # pixel spacing that keeps up with DPI scaling

    base = tkfont.nametofont("TkDefaultFont")
    if sys.platform == "win32":
        base.configure(family="Segoe UI")
    base.configure(size=10)
    family = base.actual("family")
    title_font = tkfont.Font(family=family, size=16, weight="bold")
    bold = tkfont.Font(family=family, size=10, weight="bold")

    last = {}

    def button(parent, text, command, primary=False):
        """Flat button with a 1px border and hover state; returns (outer frame, button)."""
        if root.tk.call("tk", "windowingsystem") == "aqua":
            # Native macOS buttons manage their own foreground and background.
            from tkinter import ttk
            outer = tk.Frame(parent, bg=BG)
            b = ttk.Button(outer, text=text, command=command)
            b.pack()
            return outer, b
        normal, hover, fg = (ACCENT, ACCENT_HOVER, "#ffffff") if primary else (CARD, "#eef0f3", TEXT)
        outer = tk.Frame(parent, bg=ACCENT if primary else BORDER, padx=1, pady=1)
        b = tk.Button(outer, text=text, command=command, relief="flat", bd=0, cursor="hand2",
                      bg=normal, fg=fg, activebackground=hover, activeforeground=fg,
                      font=bold if primary else base,
                      padx=px(18 if primary else 12), pady=px(7 if primary else 4))
        b.pack()
        b.bind("<Enter>", lambda e: b.configure(bg=hover))
        b.bind("<Leave>", lambda e: b.configure(bg=normal))
        return outer, b

    def money(v):
        return f"-${-v:,.2f}" if v < 0 else f"${v:,.2f}"

    def show(kind, message, details=False):
        """Set the status banner; show the results card + actions only on success."""
        for w in (banner, card, actions):
            w.pack_forget()
        bg, fg = BANNERS[kind]
        if kind == "error":
            message = f"✕  {message}"
        banner.configure(bg=bg)
        banner_lbl.configure(text=message, bg=bg, fg=fg)
        banner.pack(fill="x", pady=(px(18), 0))
        if details:
            card.pack(fill="x", pady=(px(10), 0))
            actions.pack(fill="x", pady=(px(14), 0))

    def convert(path):
        file_lbl.configure(text=os.path.basename(path), fg=TEXT)
        choose_btn.configure(text="Choose another CSV…")
        if not os.path.isfile(path):
            show("error", f"Can't find {path}")
            return
        show("info", "Converting…")
        root.update_idletasks()

        try:
            r = csv_to_qfx(path, os.path.splitext(path)[0] + ".qfx")
        except ConversionError as e:
            show("error", str(e))
            return
        except Exception as e:  # surface anything unexpected instead of dying silently
            show("error", f"Conversion failed — {type(e).__name__}: {e}")
            return

        last.clear()
        last.update(r)
        d = lambda s: f"{s[4:6]}/{s[6:]}/{s[:4]}"
        stats["account"].configure(text=r["account_id"])
        stats["format"].configure(text=FORMAT_NAMES.get(r["format"], r["format"]))
        stats["dates"].configure(text=f"{d(r['start_date'])} – {d(r['end_date'])}")
        stats["included"].configure(text=f"{r['included']} transactions  ·  {money(r['included_sum'])}")
        stats["excluded"].configure(text=f"{r['excluded']} rows  ·  {money(r['excluded_sum'])}  (reasons in log)")
        stats["saved"].configure(text=r["output_path"])

        if r["parse_errors"]:
            show("warn", f"⚠  Converted, but {r['parse_errors']} row(s) failed to parse and were "
                         "left out — check the log.", details=True)
        else:
            show("ok", f"✓  QFX saved. Review excluded rows before importing into YNAB.",
                 details=True)

    def browse_input():
        current = last.get("output_path", "")
        path = filedialog.askopenfilename(
            title="Select Fidelity CSV file",
            initialdir=os.path.dirname(current) or None,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if path:
            convert(os.path.normpath(path))

    def save_copy():
        src = last["output_path"]
        dest = filedialog.asksaveasfilename(
            title="Save a copy of the QFX",
            defaultextension=".qfx",
            initialdir=os.path.dirname(src),
            initialfile=os.path.basename(src),
            filetypes=[("QFX files", "*.qfx"), ("All files", "*.*")],
        )
        if not dest or os.path.normcase(os.path.abspath(dest)) == os.path.normcase(src):
            return
        try:
            shutil.copyfile(src, dest)
        except OSError as e:
            messagebox.showerror("Couldn't save copy", str(e))
            return
        stats["saved"].configure(text=f"{src}\n{os.path.normpath(dest)}")

    # --- layout ---
    outer = tk.Frame(root, bg=BG, padx=px(28), pady=px(24))
    outer.pack(fill="both", expand=True)

    tk.Label(outer, text="Fidelity → QFX for YNAB", font=title_font, bg=BG, fg=TEXT).pack(anchor="w")
    tk.Label(outer, text="Choose a Fidelity history CSV. Your QFX saves beside it, all on this computer.",
             bg=BG, fg=MUTED).pack(anchor="w", pady=(px(2), px(18)))

    pick_row = tk.Frame(outer, bg=BG)
    pick_row.pack(fill="x")
    choose_wrap, choose_btn = button(pick_row, "Choose CSV…", browse_input, primary=True)
    choose_wrap.pack(side="left")
    file_lbl = tk.Label(pick_row, text="No file selected", bg=BG, fg=MUTED, anchor="w")
    file_lbl.pack(side="left", padx=(px(14), 0))

    banner = tk.Frame(outer, padx=px(14), pady=px(10))
    banner_lbl = tk.Label(banner, font=bold, anchor="w", justify="left", wraplength=px(540))
    banner_lbl.pack(fill="x")

    card = tk.Frame(outer, bg=CARD, highlightthickness=1, highlightbackground=BORDER,
                    padx=px(16), pady=px(12))
    stats = {}
    for i, (key, label) in enumerate([("account", "Account"), ("format", "Format"),
                                      ("dates", "Date range"), ("included", "Included"),
                                      ("excluded", "Excluded"), ("saved", "Saved to")]):
        tk.Label(card, text=label, bg=CARD, fg=MUTED).grid(row=i, column=0, sticky="nw", pady=px(3))
        v = tk.Label(card, bg=CARD, fg=TEXT, anchor="w", justify="left", wraplength=px(440))
        v.grid(row=i, column=1, sticky="w", padx=(px(18), 0), pady=px(3))
        stats[key] = v

    actions = tk.Frame(outer, bg=BG)
    for text, cmd in [("Open log", lambda: open_path(last["log_path"])),
                      ("Open folder", lambda: open_path(os.path.dirname(last["output_path"]))),
                      ("Save copy as…", save_copy)]:
        button(actions, text, cmd)[0].pack(side="left", padx=(0, px(8)))

    # Keep the window from jumping width as results appear.
    root.minsize(px(620), 0)

    if initial_path:
        root.after_idle(lambda: convert(os.path.abspath(initial_path)))

    root.mainloop()


if __name__ == "__main__":
    # A CSV path on the command line (or dropped onto the .exe) converts immediately.
    run_gui(sys.argv[1] if len(sys.argv) > 1 else None)