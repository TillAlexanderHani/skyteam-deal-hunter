import datetime as dt
import tempfile
import unittest
from pathlib import Path

from dealhunter.anomaly import detect
from dealhunter.config import ROOT, Config
from dealhunter.models import Leg
from dealhunter.optimizer import Optimizer
from dealhunter.store import Store

CFG = """
[general]
home = "LON"
[miles]
redeemable = ["flyingblue"]
signals = ["delta"]
value_eur = { flyingblue = 0.01 }
[alerts]
award_max_miles = { flyingblue = 5000 }
cash_max_eur = 10
drop_pct = 40
error_fare_pct = 65
min_history_runs = 3
[fx]
USD = 0.9
[[trip]]
name = "WE"
destinations = ["AMS", "PAR", "BRU"]
out_days = [4]
back_days = [6]
min_nights = 2
max_nights = 2
openjaw_km = 350
[[trip]]
name = "LH"
destinations = ["NYC"]
out_days = [0,1,2,3,4,5,6]
back_days = [0,1,2,3,4,5,6]
min_nights = 5
max_nights = 10
positioning_hubs = ["AMS"]
min_connection_hours = 4
[metros]
LON = ["LHR", "LGW"]
PAR = ["CDG", "ORY"]
NYC = ["JFK", "EWR"]
"""

FRI = dt.date(2027, 1, 8)   # a Friday
SUN = FRI + dt.timedelta(days=2)


def cfg() -> Config:
    p = Path(tempfile.mkdtemp()) / "c.toml"
    p.write_text(CFG)
    return Config(p)


def leg(kind, o, d, date, oc, dc, miles=0, eur=0.0, dep="10:00", arr="12:00", program=None):
    return Leg(kind=kind, program=program or ("flyingblue" if kind == "award" else "cash"),
               origin=o, dest=d, origin_city=oc, dest_city=dc, date=date,
               departs=f"{date} {dep}", arrives=f"{date} {arr}", miles=miles, taxes_eur=eur)


class OptimizerTest(unittest.TestCase):
    def test_mixed_picks_cheapest_combo_and_respects_weekdays(self):
        c = cfg()
        legs = [
            leg("cash", "LHR", "AMS", FRI, "LON", "AMS", eur=80),
            leg("award", "LHR", "AMS", FRI, "LON", "AMS", miles=6000, eur=50),          # 110
            leg("cash", "AMS", "LHR", SUN, "AMS", "LON", eur=30),
            leg("cash", "AMS", "LHR", SUN + dt.timedelta(days=1), "AMS", "LON", eur=5),  # Monday: not allowed
        ]
        trips = Optimizer(c).best_trips(legs, c.trips[0])
        self.assertEqual(len(trips), 1)
        t = trips[0]
        self.assertEqual(t.score_eur, 110)
        self.assertEqual([l.kind for l in t.out + t.back], ["cash", "cash"])
        self.assertEqual(t.nights, 2)

    def test_miles_mode_excludes_cash_main_legs(self):
        c = cfg()
        legs = [
            leg("cash", "LHR", "AMS", FRI, "LON", "AMS", eur=20),
            leg("award", "LHR", "AMS", FRI, "LON", "AMS", miles=6000, eur=50),
            leg("award", "AMS", "LHR", SUN, "AMS", "LON", miles=6000, eur=90),
            leg("cash", "AMS", "LHR", SUN, "AMS", "LON", eur=20),
        ]
        t = Optimizer(c).best_trips(legs, c.trips[0], mode="miles")[0]
        self.assertTrue(all(l.kind == "award" for l in t.out + t.back))
        self.assertEqual(t.total_miles, 12000)

    def test_open_jaw_within_radius(self):
        c = cfg()
        legs = [
            leg("award", "LHR", "CDG", FRI, "LON", "PAR", miles=8000, eur=40),
            leg("cash", "BRU", "LHR", SUN, "BRU", "LON", eur=25),   # PAR-BRU ~ 260 km
        ]
        trips = Optimizer(c).best_trips(legs, c.trips[0])
        self.assertEqual(trips[0].dest_city, "PAR")
        self.assertTrue(any("Open-jaw" in n for n in trips[0].notes))

    def test_positioning_chain_needs_connection_buffer(self):
        c = cfg()
        d0 = dt.date(2027, 1, 5)
        ret = d0 + dt.timedelta(days=7)
        legs = [
            # direct award from London: expensive taxes (UK APD)
            leg("award", "LHR", "JFK", d0, "LON", "NYC", miles=18750, eur=320, dep="11:00", arr="14:00"),
            # positioning cash LON->AMS arriving 09:00, award AMS->JFK at 14:00 (5h buffer OK)
            leg("cash", "LHR", "AMS", d0, "LON", "AMS", eur=35, dep="07:00", arr="09:00"),
            leg("award", "AMS", "JFK", d0, "AMS", "NYC", miles=18750, eur=210, dep="14:00", arr="16:00"),
            # a too-tight positioning: arrives 12:30 for a 14:00 award -> rejected
            leg("cash", "LGW", "AMS", d0, "LON", "AMS", eur=10, dep="10:30", arr="12:30"),
            leg("award", "JFK", "LHR", ret, "NYC", "LON", miles=18750, eur=140),
        ]
        t = Optimizer(c).best_trips(legs, c.trips[1], mode="miles")[0]
        self.assertEqual([l.origin for l in t.out], ["LHR", "AMS"])
        self.assertEqual(t.out[0].taxes_eur, 35)
        self.assertTrue(any("Positionnement" in n for n in t.notes))
        self.assertAlmostEqual(t.score_eur, 35 + 210 + 187.5 + 140 + 187.5)


class AnomalyTest(unittest.TestCase):
    def test_threshold_then_history_drop(self):
        c = cfg()
        store = Store(Path(tempfile.mkdtemp()) / "h.sqlite")
        base = dt.datetime(2027, 1, 1, 6)
        for i in range(4):  # 4 days of history at 12 000 miles
            store.record([leg("award", "LHR", "AMS", FRI, "LON", "AMS", miles=12000, eur=50)],
                         base + dt.timedelta(days=i))
        now = base + dt.timedelta(days=5)
        an = detect(c, store, [leg("award", "LHR", "AMS", FRI, "LON", "AMS", miles=6000, eur=50)], now)
        self.assertEqual(an[0].level, "promo")
        self.assertAlmostEqual(an[0].drop_pct, 50)
        an = detect(c, store, [leg("award", "LHR", "AMS", FRI, "LON", "AMS", miles=3000, eur=50)], now)
        self.assertEqual(an[0].level, "erreur")
        # signal programs never alert; non-home routes never alert
        an = detect(c, store, [leg("award", "LHR", "AMS", FRI, "LON", "AMS", miles=10, program="delta"),
                               leg("cash", "AMS", "CDG", FRI, "AMS", "PAR", eur=1)], now)
        self.assertEqual(an, [])
        # absolute cash threshold without history
        an = detect(c, store, [leg("cash", "LHR", "CDG", FRI, "LON", "PAR", eur=9)], now)
        self.assertEqual(an[0].level, "seuil")

    def test_alert_dedup(self):
        store = Store(Path(tempfile.mkdtemp()) / "h.sqlite")
        now = dt.datetime(2027, 1, 1)
        self.assertTrue(store.should_alert("k", 100, 10, 7, now))
        store.mark_alerted("k", 100, now)
        self.assertFalse(store.should_alert("k", 95, 10, 7, now))
        self.assertTrue(store.should_alert("k", 89, 10, 7, now))
        self.assertTrue(store.should_alert("k", 100, 10, 7, now + dt.timedelta(days=7)))


class ConfigTest(unittest.TestCase):
    def test_money_and_shipped_config(self):
        c = cfg()
        self.assertAlmostEqual(c.parse_money("$100.00 USD"), 90.0)
        self.assertEqual(c.parse_money("$. USD"), 0.0)
        shipped = Config(ROOT / "config.toml")
        self.assertEqual(shipped.home, "LON")
        self.assertTrue(shipped.trips)


if __name__ == "__main__":
    unittest.main()


class ResilienceTest(unittest.TestCase):
    def test_breaker_opens_only_without_success(self):
        from dealhunter.skiplagged import Breaker
        b = Breaker("x", limit=3)
        for _ in range(3):
            b.record(False)
        self.assertTrue(b.open)
        b2 = Breaker("y", limit=3)
        b2.record(True)
        for _ in range(5):
            b2.record(False)
        self.assertFalse(b2.open)

    def test_positioning_with_date_only_cash_leg(self):
        c = cfg()
        d0 = dt.date(2027, 1, 5)
        legs = [
            Leg(kind="cash", program="cash", origin="LON", dest="AMS", origin_city="LON", dest_city="AMS",
                date=d0 - dt.timedelta(days=1), taxes_eur=30),          # calendar leg, no times
            Leg(kind="cash", program="cash", origin="LON", dest="AMS", origin_city="LON", dest_city="AMS",
                date=d0, taxes_eur=5),                                   # same day, no times: rejected
            leg("award", "AMS", "JFK", d0, "AMS", "NYC", miles=18750, eur=210),
            leg("award", "JFK", "LHR", d0 + dt.timedelta(days=7), "NYC", "LON", miles=18750, eur=140),
        ]
        t = Optimizer(c).best_trips(legs, c.trips[1], mode="miles")[0]
        self.assertEqual(t.out[0].taxes_eur, 30)
        self.assertTrue(any("la veille" in n for n in t.notes))
