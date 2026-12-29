import unittest

from fidelity_to_qfx import build_qfx, parse_amount, parse_standard_csv


class ConverterTests(unittest.TestCase):
    def test_cash_activity(self):
        def row(action, symbol, amount):
            return ["01/05/2026", action, symbol, "", "Cash"] + [""] * 5 + [amount]

        excluded, errors = [], []
        rows = [
            row("DIRECT DEPOSIT ACME (Cash)", "", "1,500.00"),
            row("DEBIT CARD PURCHASE CORNER MARKET (Cash)", "CASH", "-42"),
            row("DIVIDEND RECEIVED", "SPAXX", "12.40"),
            row("REINVESTMENT", "SPAXX", "-12.40"),
            row("CHANGE IN MARKET VALUE", "", "87"),
            row("YOU SOLD", "", "10"),
            row("YOU BOUGHT", "", "-10"),
            row("TRANSFER", "", "0"),
        ]
        transactions, _ = parse_standard_csv(rows, "single", excluded, errors)
        self.assertEqual(errors, [])
        self.assertEqual(len(excluded), 6)
        self.assertEqual(sum(t["amount"] for t in transactions), 1458)
        qfx = build_qfx(transactions, "TEST")
        self.assertEqual(qfx.count("<STMTTRN>"), 2)
        self.assertIn("<NAME>CORNER MARKET", qfx)
        self.assertIn("<MEMO>DIRECT DEPOSIT ACME (Cash)", qfx)

    def test_ambiguous_comma(self):
        with self.assertRaises(ValueError):
            parse_amount("12,34")

class DividendTests(unittest.TestCase):
    @staticmethod
    def row(amount="9.75", account="A", symbol="ABC", date="01/05/2026",
            action="DIVIDEND RECEIVED", kind="Cash"):
        return [date, "Example", account, action, symbol, "", kind] + [""] * 5 + [amount]

    def parse(self, *rows):
        excluded, errors = [], []
        txns, _ = parse_standard_csv(rows, "multi", excluded, errors)
        self.assertEqual(errors, [])
        return txns, excluded

    def debit(self, amount="-9.75", **kwargs):
        return self.row(amount, action="REINVESTMENT", **kwargs)

    def test_cash_credit_in_qfx(self):
        txns, excluded = self.parse(self.row())
        self.assertEqual(excluded, [])
        qfx = build_qfx(txns, "A")
        self.assertIn("<TRNAMT>9.75", qfx)
        self.assertIn("<TRNTYPE>CREDIT", qfx)

    def test_reversed_order_and_duplicate_credit(self):
        txns, excluded = self.parse(self.debit(symbol="abc"), self.row(), self.row())
        self.assertEqual([t["amount"] for t in txns], [9.75])
        self.assertEqual(len(excluded), 2)
        self.assertIn("matched", excluded[-1]["reason"])

    def test_distinct_pairs(self):
        txns, excluded = self.parse(self.row(), self.row(), self.debit(), self.debit())
        self.assertEqual(txns, [])
        self.assertEqual(len(excluded), 4)

    def test_unrelated_reinvestments(self):
        for other in (self.debit(account="B"), self.debit(symbol="XYZ"),
                      self.debit(date="01/06/2026"), self.debit("-5"),
                      self.debit("9.75"), self.debit(kind="Margin")):
            with self.subTest(other=other):
                txns, _ = self.parse(self.row(), other)
                self.assertEqual([t["amount"] for t in txns], [9.75])
