#!/usr/bin/env python3
"""
reconcile_ynab.py - Diff a Fidelity CSV export against a YNAB transaction export
to find where an account's YNAB balance and its real Fidelity balance diverge.

Matches transactions by amount and date (within a tolerance, since YNAB's posted
date and Fidelity's settlement date can drift a few days), merges YNAB "Split (i/2)"
rows that represent a single real-world transaction, and reports whatever is left
unmatched on either side -- that's where the money going missing (or double-counted)
actually is.

Usage:
    python reconcile_ynab.py <fidelity_csv> <ynab_csv> [--as-of YYYY-MM-DD] [--tolerance-days N]

    With either file missing, opens a GUI (pre-filled with any arguments given).

Requirements: Python 3.6+ (no external libraries needed)
"""

import csv
import sys
import os
import argparse
from datetime import datetime

from fidelity_to_qfx import app_dir, open_path


def money(s):
    return round(float(s.replace('$', '').replace(',', '')), 2)


def load_ynab(path, as_of):
    """Return a list of YNAB transactions on/before `as_of`, with Split (i/N) rows
    on the same date merged into a single combined transaction."""
    with open(path, newline='', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))

    raw = []
    for r in rows:
        d = datetime.strptime(r['Date'].strip(), "%m/%d/%Y")
        if d > as_of:
            continue
        raw.append({
            "date": d,
            "amt": money(r['Inflow']) - money(r['Outflow']),
            "payee": r['Payee'],
            "memo": r['Memo'],
            "cleared": r['Cleared'],
        })

    merged = []
    i = 0
    while i < len(raw):
        cur = raw[i]
        if cur["memo"].strip().startswith("Split ("):
            group = [cur]
            j = i + 1
            while j < len(raw) and raw[j]["date"] == cur["date"] and raw[j]["memo"].strip().startswith("Split ("):
                group.append(raw[j])
                j += 1
            merged.append({
                "date": cur["date"],
                "amt": round(sum(g["amt"] for g in group), 2),
                "payee": " + ".join(g["payee"] for g in group),
                "memo": "MERGED SPLIT",
                "cleared": cur["cleared"],
            })
            i = j
        else:
            merged.append(cur)
            i += 1

    for t in merged:
        t["matched"] = False
    return merged


def load_fidelity(path):
    """Return every dollar-amount row from a Fidelity single/multi-account CSV,
    with no exclusion logic applied -- we want the raw ledger here, not the
    YNAB-filtered version, since the whole point is to compare against it."""
    with open(path, newline='', encoding='utf-8-sig') as f:
        rows = list(csv.reader(f))

    header_idx = next(i for i, r in enumerate(rows) if r and r[0].strip().lower() in ("run date", "date"))
    txns = []
    for r in rows[header_idx + 1:]:
        if not r or not r[0].strip():
            continue
        if "brokerage" in r[0].lower() or "date downloaded" in r[0].lower():
            continue
        if len(r) < 11:
            continue
        try:
            d = datetime.strptime(r[0].strip(), "%m/%d/%Y")
            amt = money(r[10])
        except (ValueError, IndexError):
            continue
        txns.append({"date": d, "amt": amt, "action": r[1].strip() if len(r) > 1 else "", "matched": False})
    return txns


def reconcile(fid, ynab, tolerance_days):
    pairs = []
    for fi, f in enumerate(fid):
        for yi, y in enumerate(ynab):
            if y["amt"] == f["amt"] and abs((y["date"] - f["date"]).days) <= tolerance_days:
                pairs.append((abs((y["date"] - f["date"]).days), fi, yi))
    pairs.sort(key=lambda p: p[0])

    for _, fi, yi in pairs:
        if not fid[fi]["matched"] and not ynab[yi]["matched"]:
            fid[fi]["matched"] = True
            ynab[yi]["matched"] = True

    return [f for f in fid if not f["matched"]], [y for y in ynab if not y["matched"]]


def report(fid, ynab, unmatched_fid, unmatched_ynab):
    lines = []
    lines.append(f"Fidelity txns: {len(fid)} | matched: {len(fid) - len(unmatched_fid)} | unmatched: {len(unmatched_fid)}")
    lines.append(f"YNAB txns (post-split-merge): {len(ynab)} | matched: {len(ynab) - len(unmatched_ynab)} | unmatched: {len(unmatched_ynab)}")
    lines.append("")
    fid_sum = round(sum(f["amt"] for f in unmatched_fid), 2)
    ynab_sum = round(sum(y["amt"] for y in unmatched_ynab), 2)
    lines.append(f"Sum of UNMATCHED Fidelity txns: {fid_sum:.2f}")
    lines.append(f"Sum of UNMATCHED YNAB txns:     {ynab_sum:.2f}")
    lines.append(f"Net (YNAB unmatched - Fidelity unmatched): {round(ynab_sum - fid_sum, 2):.2f}")
    lines.append("  (this net figure is roughly the size/direction of your YNAB-vs-real balance gap)")
    lines.append("")
    lines.append("=== Unmatched Fidelity transactions (real money YNAB doesn't have) ===")
    if unmatched_fid:
        for f in sorted(unmatched_fid, key=lambda x: x["date"]):
            lines.append(f"  {f['date'].date()}  {f['amt']:>10.2f}   {f['action']}")
    else:
        lines.append("  (none)")
    lines.append("")
    lines.append("=== Unmatched YNAB transactions (in YNAB, no matching Fidelity txn) ===")
    if unmatched_ynab:
        for y in sorted(unmatched_ynab, key=lambda x: x["date"]):
            lines.append(f"  {y['date'].date()}  {y['amt']:>10.2f}   {y['payee']} | {y['memo']} | {y['cleared']}")
    else:
        lines.append("  (none)")
    return "\n".join(lines)


def run_reconcile(fidelity_path, ynab_path, as_of, tolerance_days):
    """Load, match, and report; write the report to log/. Returns a summary dict."""
    fid = load_fidelity(fidelity_path)
    ynab = load_ynab(ynab_path, as_of)
    unmatched_fid, unmatched_ynab = reconcile(fid, ynab, tolerance_days)

    output = report(fid, ynab, unmatched_fid, unmatched_ynab)

    log_dir = os.path.join(app_dir(), "log")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_reconcile.log")
    with open(log_path, "w", encoding="utf-8") as f:
        f.write(f"Fidelity file: {fidelity_path}\nYNAB file: {ynab_path}\nAs-of: {as_of.date()}\nTolerance: {tolerance_days} days\n\n")
        f.write(output + "\n")

    fid_sum = round(sum(f["amt"] for f in unmatched_fid), 2)
    ynab_sum = round(sum(y["amt"] for y in unmatched_ynab), 2)
    return {
        "report": output,
        "log_path": log_path,
        "fid_count": len(fid),
        "ynab_count": len(ynab),
        "unmatched_fid": len(unmatched_fid),
        "unmatched_ynab": len(unmatched_ynab),
        "net": round(ynab_sum - fid_sum, 2),
    }


def run_gui(fidelity_path=None, ynab_path=None, as_of=None, tolerance_days=7):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    from tkinter.scrolledtext import ScrolledText

    root = tk.Tk()
    root.title("Reconcile Fidelity ↔ YNAB")

    fid_var  = tk.StringVar(value=os.path.abspath(fidelity_path) if fidelity_path else "")
    ynab_var = tk.StringVar(value=os.path.abspath(ynab_path) if ynab_path else "")
    asof_var = tk.StringVar(value=(as_of or datetime.now()).strftime("%Y-%m-%d"))
    tol_var  = tk.IntVar(value=tolerance_days)
    status_var = tk.StringVar(value="Select a Fidelity CSV and a YNAB 'Selected Transactions' export.")
    last = {}

    def update_button(*_):
        run_btn.state(["!disabled"] if fid_var.get() and ynab_var.get() else ["disabled"])

    def browse(var, title):
        path = filedialog.askopenfilename(
            title=title,
            initialdir=os.path.dirname(var.get()) or None,
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if path:
            var.set(os.path.normpath(path))

    def run():
        fp, yp = fid_var.get(), ynab_var.get()
        for p in (fp, yp):
            if not os.path.isfile(p):
                messagebox.showerror("File not found", f"Can't find:\n{p}")
                return
        try:
            as_of_dt = datetime.strptime(asof_var.get().strip(), "%Y-%m-%d")
        except ValueError:
            messagebox.showerror("Bad date", "As-of date must be YYYY-MM-DD.")
            return
        try:
            tol = int(tol_var.get())
        except (ValueError, tk.TclError):
            messagebox.showerror("Bad tolerance", "Tolerance must be a whole number of days.")
            return
        try:
            r = run_reconcile(fp, yp, as_of_dt, tol)
        except StopIteration:
            messagebox.showerror("Reconcile failed", "Couldn't find a 'Run Date' header row — is the first file a Fidelity CSV?")
            return
        except KeyError as e:
            messagebox.showerror("Reconcile failed", f"Missing column {e} — is the second file a YNAB transaction export?")
            return
        except Exception as e:  # surface anything unexpected instead of dying silently
            messagebox.showerror("Reconcile failed", f"{type(e).__name__}: {e}")
            return

        last.update(r)
        balanced = not r["unmatched_fid"] and not r["unmatched_ynab"]
        status_var.set(
            "✓ Everything matched." if balanced else
            f"Unmatched: {r['unmatched_fid']} Fidelity / {r['unmatched_ynab']} YNAB  —  "
            f"net gap ≈ ${r['net']:,.2f} (YNAB − Fidelity)"
        )
        status_lbl.configure(foreground="" if balanced else "#b00020")
        report_txt.configure(state="normal")
        report_txt.delete("1.0", "end")
        report_txt.insert("1.0", r["report"])
        report_txt.configure(state="disabled")
        log_btn.state(["!disabled"])

    frm = ttk.Frame(root, padding=12)
    frm.grid(sticky="nsew")
    root.columnconfigure(0, weight=1)
    root.rowconfigure(0, weight=1)
    frm.columnconfigure(1, weight=1)
    frm.rowconfigure(5, weight=1)

    ttk.Label(frm, text="Fidelity CSV:").grid(row=0, column=0, sticky="w")
    ttk.Entry(frm, textvariable=fid_var, width=70, state="readonly").grid(row=0, column=1, sticky="ew", padx=6, pady=2)
    ttk.Button(frm, text="Browse…", command=lambda: browse(fid_var, "Select Fidelity CSV export")).grid(row=0, column=2)

    ttk.Label(frm, text="YNAB export:").grid(row=1, column=0, sticky="w")
    ttk.Entry(frm, textvariable=ynab_var, width=70, state="readonly").grid(row=1, column=1, sticky="ew", padx=6, pady=2)
    ttk.Button(frm, text="Browse…", command=lambda: browse(ynab_var, "Select YNAB transaction export")).grid(row=1, column=2)

    opts = ttk.Frame(frm)
    opts.grid(row=2, column=0, columnspan=3, sticky="w", pady=(8, 0))
    ttk.Label(opts, text="As of (YYYY-MM-DD):").pack(side="left")
    ttk.Entry(opts, textvariable=asof_var, width=12).pack(side="left", padx=(4, 16))
    ttk.Label(opts, text="Date tolerance (days):").pack(side="left")
    ttk.Spinbox(opts, from_=0, to=60, textvariable=tol_var, width=5).pack(side="left", padx=4)

    run_btn = ttk.Button(frm, text="Reconcile", command=run, state="disabled")
    run_btn.grid(row=3, column=1, pady=(10, 6))

    status_lbl = ttk.Label(frm, textvariable=status_var, justify="left")
    status_lbl.grid(row=4, column=0, columnspan=3, sticky="w", pady=(2, 6))

    report_font = ("Consolas", 9) if sys.platform == "win32" else "TkFixedFont"
    report_txt = ScrolledText(frm, width=100, height=24, font=report_font, state="disabled", wrap="none")
    report_txt.grid(row=5, column=0, columnspan=3, sticky="nsew")

    btns = ttk.Frame(frm)
    btns.grid(row=6, column=0, columnspan=3, sticky="e", pady=(8, 0))
    log_btn = ttk.Button(btns, text="Open log", state="disabled",
                         command=lambda: open_path(last["log_path"]))
    log_btn.pack(side="left", padx=4)
    ttk.Button(btns, text="Close", command=root.destroy).pack(side="left", padx=4)

    fid_var.trace_add("write", update_button)
    ynab_var.trace_add("write", update_button)
    update_button()

    root.mainloop()


def main():
    # The windowed .exe has no console (sys.stdout is None), so never take the
    # printing CLI path there. Files dropped onto the .exe pre-fill the pickers.
    if getattr(sys, "frozen", False):
        paths = (sys.argv[1:] + [None, None])[:2]
        run_gui(*paths)
        return

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("fidelity_csv", nargs="?", help="Fidelity account history CSV")
    parser.add_argument("ynab_csv", nargs="?", help="YNAB 'Selected Transactions' export CSV")
    parser.add_argument("--as-of", help="Ignore YNAB transactions after this date (YYYY-MM-DD). Defaults to today.")
    parser.add_argument("--tolerance-days", type=int, default=7,
                         help="Max days apart a Fidelity/YNAB transaction pair can be and still count as a match (default: 7)")
    args = parser.parse_args()

    as_of = datetime.strptime(args.as_of, "%Y-%m-%d") if args.as_of else datetime.now()

    # Missing either file -> open the GUI, pre-filled with whatever was given.
    if not args.fidelity_csv or not args.ynab_csv:
        run_gui(args.fidelity_csv, args.ynab_csv, as_of, args.tolerance_days)
        return

    r = run_reconcile(args.fidelity_csv, args.ynab_csv, as_of, args.tolerance_days)
    print(r["report"])
    print(f"\nLog: {r['log_path']}")


if __name__ == "__main__":
    main()
