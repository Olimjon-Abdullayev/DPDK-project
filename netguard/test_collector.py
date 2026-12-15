import unittest
from collector import normalize

class CollectorTest(unittest.TestCase):
    def test_normalize(self):
        rows = normalize({0: {"tx_pps": 100, "rx_pps": 90, "oerrors": 0}}, [0])
        self.assertEqual(rows[0]["tx_pps"], 100)
        self.assertIsNone(rows[0]["ipackets"])
        self.assertEqual(rows[0]["oerrors"], 0)
    def test_missing_port(self):
        with self.assertRaises(ValueError):
            normalize({}, [0])
    def test_nonfinite(self):
        self.assertIsNone(normalize({0: {"tx_pps": float("nan")}}, [0])[0]["tx_pps"])

if __name__ == "__main__":
    unittest.main()
