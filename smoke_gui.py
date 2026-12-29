"""Exercise the desktop windows in separate processes on a graphical runner."""
import csv
import sys
import tempfile
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch

import fidelity_to_qfx as converter
import reconcile_ynab as reconcile


def widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)


def check_window(root):
    try:
        root.update()
        assert root.winfo_ismapped(), "Window did not open"
        print(sys.argv[1], root.tk.call("tk", "windowingsystem"))
        if sys.platform == "darwin":
            assert root.tk.call("tk", "windowingsystem") == "aqua"
        if sys.argv[1] == "converter":
            labels = [w.cget("text") for w in widgets(root) if isinstance(w, tk.Label)]
            assert any("QFX saved" in label for label in labels), labels
        else:
            button = next(w for w in widgets(root)
                          if isinstance(w, ttk.Button) and w.cget("text") == "Reconcile")
            button.invoke()
            root.update()
            report = next(w for w in widgets(root) if isinstance(w, tk.Text))
            text = report.get("1.0", "end")
            assert "matched: 1 | unmatched: 1" in text and "CEDAR BOOKS" in text, text
    finally:
        root.destroy()


def run(folder):
    history = folder / "History_for_Account_DEMO.csv"
    ynab = folder / "YNAB sample.csv"
    with history.open("w", newline="", encoding="utf8") as stream:
        csv.writer(stream).writerows([
            ["Run Date", "Action", "Symbol", "Description", "Type"] + [""] * 5 + ["Amount"],
            ["04/01/2026", "DIRECT DEPOSIT DEMO", "", "", "Cash"] + [""] * 5 + ["100"],
            ["04/19/2026", "DEBIT CARD PURCHASE CEDAR BOOKS", "", "", "Cash"] + [""] * 5 + ["-24.50"],
        ])
    ynab.write_text("Date,Payee,Memo,Inflow,Outflow,Cleared\n04/01/2026,Demo,,100,0,Cleared\n",
                    encoding="utf8")
    with patch.object(tk.Tk, "mainloop", check_window), patch("tkinter.messagebox.showerror") as error:
        if sys.argv[1] == "converter":
            with patch.object(converter, "LOG_DIR", str(folder / "log")):
                converter.run_gui(str(history))
            qfx = history.with_suffix(".qfx").read_text(encoding="ascii")
            assert qfx.count("<STMTTRN>") == 2 and "<TRNAMT>-24.50" in qfx
        else:
            with patch.object(reconcile, "app_dir", return_value=str(folder)):
                reconcile.run_gui(str(history), str(ynab), datetime(2026, 4, 30))
        error.assert_not_called()
        assert any((folder / "log").glob("*.log"))


if __name__ == "__main__":
    if sys.argv[1:] not in (["converter"], ["reconcile"]):
        sys.exit("Usage: python smoke_gui.py converter|reconcile")
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
