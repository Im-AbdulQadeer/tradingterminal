import unittest
from app import priceaction as pa, structure as st
from tests.helpers import walk

def swings_reference(bars, n=3):
    """The original, slow definition (step 5A) kept here to prove the faster version gives exactly the same answer."""
    out, prev = [], {}
    for i in range(n, len(bars) - n):
        near = [j for j in range(i - n, i + n + 1) if j != i]
        for kind, k, better in (("high", 2, lambda a, b: a > b), ("low", 3, lambda a, b: a < b)):
            p = bars[i][k]
            if all(better(p, bars[j][k]) for j in near):
                q = prev.get(kind)
                if q is None: label = None
                elif p == q: label = "EQ"
                elif kind == "high": label = "HH" if p > q else "LH"
                else: label = "HL" if p > q else "LL"
                prev[kind] = p
                out.append({"i": i, "kind": kind, "price": p, "known": i + n, "label": label})
    return out

class SpeedupTests(unittest.TestCase):
    def test_swings_match_the_original_rule(self):
        for seed in (1, 2, 3):
            bars = walk(400, seed, vol=0.01)
            for n in (3, 20): self.assertEqual(st.swings(bars, n), swings_reference(bars, n))
        flat = [[i, 1, 1, 1, 1, 1] for i in range(30)]                       # equal highs are not a swing
        self.assertEqual(st.swings(flat, 3), swings_reference(flat, 3))

    def test_fast_break_scan_gives_exactly_the_same_answer(self):
        total = 0
        for seed in (1, 2, 3, 4):
            bars = walk(300, seed, vol=0.006)
            fast, slow = pa._break_scan(bars, 5, fast=True), pa._break_scan(bars, 5, fast=False)
            self.assertEqual(fast, slow)
            total += len(slow[0])
        self.assertGreater(total, 10)                                        # the test really saw breakouts

if __name__ == "__main__":
    unittest.main()
