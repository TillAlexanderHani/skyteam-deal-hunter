import datetime as dt
import tempfile
import unittest
from pathlib import Path

from dealhunter import deals as D
from dealhunter import digest, names
from dealhunter.config import ROOT, Config
from dealhunter.kiwi import month_windows
from dealhunter.models import Leg, RoundTrip
from dealhunter.skiplagged import Breaker
from dealhunter.store import Store

CFG = """
[general]
home = "LON"
nearby = ["PAR"]
[awards]
program = "flyingblue"
cabins = ["economy", "business"]
longhaul_min_km = 3000
mile_value_eur = 0.01
[awards.anomaly]
max_ratio = { economy = 0.42, business = 0.55 }
good_deal_cabins = ["business"]
good_deal_max_ratio = 0.65
good_deal_route_ratio = 0.5
history_ratio = 0.65
min_history_days = 3
fallback_model = { economy = [433.8, 0.494], business = [865.7, 0.520] }
[skyteam_cash]
deal_ratio = 0.6
error_ratio = 0.4
[xp]
bands_miles = [2000, 3500, 5000]
economy = [5, 8, 10, 12]
business = [15, 24, 30, 36]
[weekend]
destinations = ["LIS"]
out_days = [4]
back_days = [6]
min_nights = 2
max_nights = 2
max_price_eur = 150
min_discount_pct = 30
[fx]
USD = 0.9
[metros]
LON = ["LHR", "LGW"]
PAR = ["CDG", "ORY"]
NYC = ["JFK", "EWR"]
"""
TODAY = dt.date(2026, 11, 26)


def cfg() -> Config:
    p = Path(tempfile.mkdtemp()) / "c.toml"
    p.write_text(CFG)
    return Config(p)


def store() -> Store:
    return Store(Path(tempfile.mkdtemp()) / "h.sqlite")


def award(o, d, date, miles, cabin="business", taxes=300.0, oc=None, dc=None):
    c = cfg()
    return Leg(kind="award", program="flyingblue", origin=o, dest=d, origin_city=oc or c.city_of(o),
               dest_city=dc or c.city_of(d), date=date, miles=miles, taxes_eur=taxes, cabin=cabin,
               carriers=["AF"], url=f"u/{o}{d}{date}")


class AwardTest(unittest.TestCase):
    def test_tahiti_like_business_is_a_real_anomaly(self):
        c = cfg()
        legs = [award("CDG", "PPT", TODAY + dt.timedelta(days=10), 60000)]          # ~15 700 km
        legs += [award("PPT", "CDG", TODAY + dt.timedelta(days=d), 130000) for d in range(20, 26)]
        ds = D.award_deals(c, legs, store(), TODAY)
        self.assertEqual(len(ds), 1)
        self.assertTrue(ds[0].strong)
        self.assertIn("Paris → Papeete (Tahiti) · Business", ds[0].title)
        self.assertIn("🔥", ds[0].lines[0])
        self.assertEqual(ds[0].meta["direction"], "out")
        self.assertIsNotNone(ds[0].meta["award_comp"])

    def test_short_haul_and_normal_prices_are_ignored(self):
        c = cfg()
        legs = [award("LHR", "AMS", TODAY + dt.timedelta(days=d), 6000, "economy") for d in range(1, 9)]
        legs += [award("LHR", "JFK", TODAY + dt.timedelta(days=d), 45000) for d in range(1, 9)]   # 0.58: normal
        self.assertEqual(D.award_deals(c, legs, store(), TODAY), [])

    def test_business_good_deal_needs_cheap_vs_other_dates(self):
        c = cfg()
        legs = [award("CDG", "MEX", TODAY + dt.timedelta(days=d), 150000) for d in range(1, 10)]
        legs.append(award("CDG", "MEX", TODAY + dt.timedelta(days=12), 60000))
        ds = D.award_deals(c, legs, store(), TODAY)
        self.assertEqual(len(ds), 1)
        self.assertFalse(ds[0].strong)
        self.assertIn("d'habitude 120\u202f000+", ds[0].lines[0])
        self.assertNotIn("Eurostar", " ".join(ds[0].lines))

    def test_history_makes_a_route_drop_an_anomaly(self):
        c, st = cfg(), store()
        for i in range(3):
            st.record_min("award", "economy", "LON", "NYC", 40000, TODAY - dt.timedelta(days=5 - i))
        legs = [award("LHR", "JFK", TODAY + dt.timedelta(days=3), 25000, "economy")]
        ds = D.award_deals(c, legs, st, TODAY)
        self.assertEqual(len(ds), 1)
        self.assertTrue(ds[0].lines[0].startswith("🔥"))


class CashTest(unittest.TestCase):
    def rt(self, price, window, out=dt.date(2027, 3, 7)):
        return RoundTrip("business", "LHR", "BKK", "LON", "BKK", out, out + dt.timedelta(days=14), price,
                         ["KL"], [("LHR", "AMS", "KL", "business"), ("AMS", "BKK", "KL", "business"),
                                  ("BKK", "AMS", "KL", "business"), ("AMS", "LHR", "KL", "business")],
                         "k", window)

    def test_cheap_window_vs_other_windows_with_xp(self):
        trips = [self.rt(3200, "2027-01"), self.rt(3300, "2027-03"), self.rt(3100, "2027-05"),
                 self.rt(1200, "2027-07")]
        ds = D.cash_deals(cfg(), trips, store(), TODAY, record=True)
        self.assertEqual(len(ds), 1)
        self.assertIn("Erreur de prix probable", ds[0].lines[0])
        self.assertIn("XP", ds[0].lines[2])
        self.assertIn("UXP", ds[0].lines[2])

    def test_normal_prices_no_deal(self):
        trips = [self.rt(p, w) for p, w in [(3200, "a"), (3000, "b"), (2900, "c")]]
        self.assertEqual(D.cash_deals(cfg(), trips, store(), TODAY, record=False), [])

    def test_xp_bands(self):
        c = cfg()
        self.assertEqual(c.xp_for(400, "business"), 15)       # medium haul
        self.assertEqual(c.xp_for(9200, "business"), 36)      # > 5000 miles
        self.assertEqual(c.xp_for(5850, "economy"), 10)       # 3 600 miles


class WeekendTest(unittest.TestCase):
    def test_weekend_far_below_usual(self):
        c = cfg()
        fri = dt.date(2027, 1, 8)
        legs = []
        for w in range(6):
            f = fri + dt.timedelta(weeks=w)
            out = 20 if w == 3 else 90
            legs.append(Leg("cash", "cash", "LON", "LIS", "LON", "LIS", f, taxes_eur=out, url="o"))
            legs.append(Leg("cash", "cash", "LIS", "LON", "LIS", "LON", f + dt.timedelta(days=2),
                            taxes_eur=25 if w == 3 else 80, url="r"))
        ds = D.weekend_deals(c, legs, store(), TODAY, record=True)
        self.assertEqual(len(ds), 1)
        self.assertIn("45 € A/R", ds[0].lines[0])
        self.assertIn("Lisbonne", ds[0].title)


class PlumbingTest(unittest.TestCase):
    def test_breaker(self):
        b = Breaker("x", limit=3)
        for _ in range(3):
            b.record(False)
        self.assertTrue(b.open)
        b2 = Breaker("y", limit=3, max_consecutive=4)
        b2.record(True)
        for _ in range(4):
            b2.record(False)
        self.assertTrue(b2.open)

    def test_alert_dedup(self):
        st = store()
        now = dt.datetime(2027, 1, 1)
        self.assertTrue(st.should_alert("k", 100, 10, 7, now))
        st.mark_alerted("k", 100, now)
        self.assertFalse(st.should_alert("k", 95, 10, 7, now))
        self.assertTrue(st.should_alert("k", 89, 10, 7, now))

    def test_month_windows_cover_ten_months(self):
        w = month_windows(dt.date(2026, 11, 26), 10, 2)
        self.assertEqual(len(w), 5)
        self.assertEqual(w[0][0], dt.date(2026, 12, 1))
        self.assertEqual(w[-1][1], dt.date(2027, 9, 30))

    def test_french_dates_and_digest(self):
        self.assertEqual(names.date_list([dt.date(2026, 11, 27), dt.date(2026, 12, 2), dt.date(2026, 12, 3)]),
                         "27 nov. · 2, 3 déc.")
        from dealhunter.models import Deal
        msgs = digest.telegram({"awards": [Deal("awards", "k", 1, 0.5, "A ⇄ B", ["l1"], [("Voir", "u?a=1&b=2")])]},
                               dt.datetime(2026, 11, 26))
        self.assertIn("ANOMALIES FLYING BLUE", msgs[0])
        self.assertIn('href="u?a=1&amp;b=2"', msgs[0])

    def test_shipped_config_loads(self):
        c = Config(ROOT / "config.toml")
        self.assertEqual(c.home, "LON")
        self.assertIn("PAR", c.home_group)


if __name__ == "__main__":
    unittest.main()


class MaydayRulesTest(unittest.TestCase):
    def m(self):
        from dealhunter.mayday import Mayday
        return Mayday(Config(ROOT / "config.toml"))

    def test_economy_needs_35_percent_below_usual(self):
        m = self.m()
        self.assertEqual(m.verdict("economy", 390, 600, 600), "below_usual")
        self.assertIsNone(m.verdict("economy", 450, 600, 600))

    def test_premium_at_economy_price_or_well_below_usual(self):
        m = self.m()
        self.assertEqual(m.verdict("premium", 750, 1500, 600), "near_eco")        # <= 1.3 x eco
        self.assertEqual(m.verdict("premium", 1000, 1500, 600), "below_usual")    # -33 % and <= 2 x eco
        self.assertIsNone(m.verdict("premium", 1300, 1500, 600))                  # only -13 %

    def test_business_must_drop_a_lot(self):
        m = self.m()
        self.assertEqual(m.verdict("business", 900, 2800, 600), "near_eco")       # <= 1.6 x eco
        self.assertEqual(m.verdict("business", 1600, 2800, 600), "below_usual")   # -43 % and <= 3 x eco
        self.assertIsNone(m.verdict("business", 1900, 2800, 600))                 # -32 %: not enough
        self.assertIsNone(m.verdict("business", 1600, 2800, 450))                 # -43 % but 3.6 x eco


class LongerHorizonTest(unittest.TestCase):
    def test_far_months_rotate_and_near_always_scanned(self):
        from dealhunter.skiplagged import Skiplagged
        c = Config(ROOT / "config.toml")
        sk = Skiplagged(c)
        today = dt.date(2026, 12, 6)
        allc = sk.centres(today)
        self.assertGreaterEqual(len(allc), 5)                       # ~10 months
        seen = set()
        for k in range(len(allc)):
            cs = sk.todays_centres(today + dt.timedelta(days=k))
            self.assertEqual(len(cs), 2)
            seen.add((cs[1] - (today + dt.timedelta(days=k))).days)
        self.assertGreaterEqual(len(seen), 3)                       # different far blocks over the days

    def test_weekends_spread_over_months_with_one_far(self):
        from dealhunter.deals import diversify
        from dealhunter.models import Deal
        def deal(d1, ratio):
            x = Deal("weekend", d1, 1, ratio, d1, ["x"])
            x.meta = {"d1": d1}
            return x
        ds = [deal("2027-01-08", .2), deal("2027-01-15", .25), deal("2027-02-05", .3), deal("2027-06-04", .4)]
        out = diversify(ds, dt.date(2026, 12, 6))
        self.assertEqual([d.meta["d1"] for d in out[:3]], ["2027-01-08", "2027-06-04", "2027-02-05"])
