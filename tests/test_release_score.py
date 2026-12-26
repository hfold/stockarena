"""Aspetti dai comunicati 8-K: i confronti li fa il codice (src.brief.release_score.aspects_from).
Casi veri del 27/10/2026: FFIV (margini compressi nella prima previsione FY27), Hilton (previsione sugli utili
2026 alzata rispetto al comunicato di luglio, senza dirlo), Visa (fatto vecchio ripetuto nel comunicato)."""
import unittest

from src.brief import release_score as rs


class TestAspectsFrom(unittest.TestCase):
    def test_ffiv_margins_squeezed_in_new_year_outlook(self):
        res = {"numbers": {"guided_fiscal_year": 2027, "rev_growth_year_pct": 11, "guided_rev_growth_low_pct": 8,
                           "guided_rev_growth_high_pct": 9, "eps_year_reported": 17.49, "guided_eps_low": 18.0,
                           "guided_eps_high": 18.3}, "facts": {}}
        asp, info = rs.aspects_from(res, "2026-10-27", surprise=3.87,
                                    prev={"guided_fiscal_year": 2026, "guided_eps_low": 17.0, "guided_eps_high": 17.2})
        self.assertEqual(asp["earnings"], 1)
        self.assertEqual(asp["margins"], -1)                 # +3.8% di utili contro +8.5% di ricavi
        self.assertNotIn("guidance", asp)                    # anno diverso dal precedente: niente confronto

    def test_slowing_growth_alone_is_not_negative(self):
        # Visa: crescita prevista sotto quella passata, ma nessuna previsione sugli utili: niente aspetti
        res = {"numbers": {"rev_growth_year_pct": 15, "guided_fiscal_year": 2027, "guided_rev_growth_low_pct": 10,
                           "guided_rev_growth_high_pct": 12}, "facts": {}}
        asp, _ = rs.aspects_from(res, "2026-10-27", surprise=1.14)
        self.assertEqual(asp, {"earnings": 1})

    def test_hilton_guidance_raised_vs_previous_release(self):
        res = {"numbers": {"guided_fiscal_year": "2026", "guided_eps_low": "9.07", "guided_eps_high": "9.13",
                           "guided_gaap_eps_low": 8.38, "guided_gaap_eps_high": 8.44}, "facts": {}}
        prev = {"guided_fiscal_year": 2026, "guided_eps_low": 8.89, "guided_eps_high": 9.01,
                "guided_gaap_eps_low": 8.22, "guided_gaap_eps_high": 8.35}
        asp, info = rs.aspects_from(res, "2026-10-27", surprise=3.57, prev=prev)
        self.assertEqual(asp["guidance"], 1)                 # 8.95 -> 9.10 rettificato con rettificato
        self.assertNotIn("margins", asp)

    def test_gaap_compared_with_gaap_only(self):
        res = {"numbers": {"guided_fiscal_year": 2026, "guided_gaap_eps_low": 3.70, "guided_gaap_eps_high": 3.80}}
        prev = {"guided_fiscal_year": 2026, "guided_eps_low": 4.6, "guided_eps_high": 4.8,
                "guided_gaap_eps_low": 3.74, "guided_gaap_eps_high": 3.76}
        asp, _ = rs.aspects_from(res, "2026-10-27", prev=prev)
        self.assertEqual(asp["guidance"], 0)                 # 3.75 -> 3.75: non 4.70 -> 3.75

    def test_numbers_win_over_model_statement(self):
        # Hilton 28/10: utili previsti alzati, il modello dice "lowered" per l'EBITDA: decidono i numeri
        res = {"numbers": {"guidance_vs_prior": "lowered", "guided_fiscal_year": 2026, "guided_eps_low": 9.07,
                           "guided_eps_high": 9.13}}
        asp, _ = rs.aspects_from(res, "2026-10-27", prev={"guided_fiscal_year": 2026, "guided_eps_low": 8.89,
                                                          "guided_eps_high": 9.01})
        self.assertEqual(asp["guidance"], 1)

    def test_unchanged_midpoint_is_zero_despite_float(self):
        # PNR: 4.6-4.8 -> 4.7 (stesso punto medio; in virgola mobile 4.6999.. < 4.7)
        res = {"numbers": {"guided_fiscal_year": 2026, "guided_eps_low": 4.7, "guided_eps_high": 4.7}}
        asp, _ = rs.aspects_from(res, "2026-10-27", prev={"guided_fiscal_year": 2026, "guided_eps_low": 4.6,
                                                          "guided_eps_high": 4.8})
        self.assertEqual(asp["guidance"], 0)

    def test_statement_used_without_comparable_numbers(self):
        res = {"numbers": {"guidance_vs_prior": "lowered", "guided_fiscal_year": 2026}}
        asp, _ = rs.aspects_from(res, "2026-10-27")
        self.assertEqual(asp["guidance"], -1)

    def test_assumptions_reit_deals_and_asset_gains_do_not_count(self):
        f = lambda s, q: {"score": s, "quote": q, "date": None, "new": True}
        asp, _ = rs.aspects_from({"numbers": {}, "facts": {
            "other": f(-1, "The EPS ranges are based on an adjusted tax rate of 22.0%")}}, "2026-10-28")
        self.assertEqual(asp, {})
        asp, _ = rs.aspects_from({"numbers": {}, "facts": {
            "deals": f(1, "Executed 74 leases in the third quarter")}}, "2026-10-28", reit=True)
        self.assertEqual(asp, {})
        asp, _ = rs.aspects_from({"numbers": {}, "facts": {
            "deals": f(1, "gain on sale of MD-11 assets of $33 million")}}, "2026-10-28")
        self.assertEqual(asp, {})

    def test_old_facts_do_not_count(self):
        res = {"numbers": {}, "facts": {
            "deals": {"score": 1, "quote": "On August 3, 2026, Visa announced ... BioCatch", "date": "2026-08-03", "new": True},
            "other": {"score": 1, "quote": "In September, RCL announced ... Sandals", "date": "2026-09", "new": True},
            "legal_regulatory": {"score": 1, "quote": "previously announced approval", "date": None, "new": False},
            "capital_return": {"score": 1, "quote": "increased its quarterly dividend 16%", "date": "2026-10-27", "new": True}}}
        asp, info = rs.aspects_from(res, "2026-10-27")
        self.assertEqual(asp, {"capital_return": 1})
        self.assertEqual(len(info["old_facts"]), 3)

    def test_routine_facts_do_not_count(self):
        f = lambda k, s, q: {"score": s, "quote": q, "date": None, "new": True}
        res = {"numbers": {}, "facts": {
            "deals": f("deals", 1, "Marvell entered into a Third Amended and Restated Revolving Credit Agreement"),
            "other": f("other", 1, "published our annual Corporate Sustainability Report"),
            "management": f("management", 1, "appointed Jane Doe to its Board of Directors"),
            "capital_return": f("capital_return", 1, "Cadence used $400 million to repurchase shares")}}
        asp, info = rs.aspects_from(res, "2026-10-27")
        self.assertEqual(asp, {})
        self.assertEqual(len(info["routine"]), 4)

    def test_real_facts_count(self):
        f = lambda s, q: {"score": s, "quote": q, "date": None, "new": True}
        res = {"numbers": {}, "facts": {
            "deals": f(1, "Nordson today announced that it has acquired Contrinex"),
            "capital_return": f(1, "Cash dividend declared $0.94 $0.87"),
            "other": f(-1, "results reflect asset impairment and restructuring")}}
        asp, _ = rs.aspects_from(res, "2026-10-27")
        self.assertEqual(asp, {"deals": 1, "capital_return": 1, "other": -1})

    def test_completed_acquisition_is_old(self):
        res = {"numbers": {}, "facts": {"deals": {"score": 1, "quote": "CRH completes $8.5B acquisition of Arcosa",
                                                  "date": None, "new": True}}}
        asp, info = rs.aspects_from(res, "2026-10-26")
        self.assertEqual(asp, {})
        self.assertEqual(len(info["old_facts"]), 1)

    def test_reit_uses_ffo_not_yahoo_eps(self):
        res = {"numbers": {"guided_fiscal_year": 2026, "guided_ffo_low": 4.30, "guided_ffo_high": 4.40,
                           "guided_eps_low": 2.0, "guided_eps_high": 2.1}}
        prev = {"guided_fiscal_year": 2026, "guided_ffo_low": 4.20, "guided_ffo_high": 4.30,
                "guided_eps_low": 2.5, "guided_eps_high": 2.6}
        asp, info = rs.aspects_from(res, "2026-10-27", surprise=-8.2, prev=prev, reit=True)
        self.assertEqual(asp, {"guidance": 1})               # FFO 4.25 -> 4.35; niente sorpresa Yahoo
        self.assertIn("FFO/share", info["guidance_change"])

    def test_other_negative_needs_a_negative_event(self):
        f = lambda q: {"numbers": {}, "facts": {"other": {"score": -1, "quote": q, "date": None, "new": True}}}
        self.assertEqual(rs.aspects_from(f("SG&A expenses increased 29.7% to $176.3 million"), "2026-10-29")[0], {})
        for q in ["includes a $1.38 billion non-cash goodwill impairment charge",
                  "results reflect asset impairment and restructuring activities",
                  "a $182 million charge associated with a goodwill write-down"]:
            self.assertEqual(rs.aspects_from(f(q), "2026-10-29")[0], {"other": -1}, q)

    def test_prior_stated_in_release_wins(self):
        # BIIB 29/10: "raises the lower end ... to $12.20 to $13.00 from $12.00 to $13.00"; il comunicato di luglio
        # letto male dava 15.25-16.25
        res = {"numbers": {"guided_fiscal_year": 2026, "guided_eps_low": 12.2, "guided_eps_high": 13.0,
                           "prior_guided_eps_low": 12.0, "prior_guided_eps_high": 13.0}}
        asp, info = rs.aspects_from(res, "2026-10-28", prev={"guided_fiscal_year": 2026, "guided_eps_low": 15.25,
                                                             "guided_eps_high": 16.25})
        self.assertEqual(asp["guidance"], 1)
        self.assertIn("stated in the release", info["guidance_change"])

    def test_underlying_before_reported(self):
        # LLY 30/10: underlying alzata, riportata piu' bassa per gli oneri IPR&D
        res = {"numbers": {"guided_fiscal_year": 2026, "guided_eps_low": 35.0, "guided_eps_high": 36.0,
                           "prior_guided_eps_low": 35.5, "prior_guided_eps_high": 36.5,
                           "guided_eps_underlying_low": 39.5, "guided_eps_underlying_high": 40.5,
                           "prior_guided_eps_underlying_low": 35.5, "prior_guided_eps_underlying_high": 36.5}}
        asp, _ = rs.aspects_from(res, "2026-10-30")
        self.assertEqual(asp["guidance"], 1)

    def test_implausible_ratio_falls_back_to_statement(self):
        # HSY 30/10: crescita % (36-38.5) letta come utili in dollari, contro 8.36-8.52
        res = {"numbers": {"guided_fiscal_year": 2026, "guided_eps_low": 36, "guided_eps_high": 38.5,
                           "guidance_vs_prior": "raised"}}
        asp, info = rs.aspects_from(res, "2026-10-30", prev={"guided_fiscal_year": 2026, "guided_eps_low": 8.36,
                                                             "guided_eps_high": 8.52})
        self.assertEqual(asp["guidance"], 1)
        self.assertIn("guidance_not_comparable", info)

    def test_dividend_from_numbers(self):
        f = lambda now, before, buy=None, q="Declared a quarterly cash dividend": {"numbers": {}, "facts": {
            "capital_return": {"score": 1, "quote": q, "date": None, "new": True, "dividend_per_share": now,
                               "previous_dividend_per_share": before, "new_buyback_usd": buy}}}
        self.assertEqual(rs.aspects_from(f(0.46, 0.46, q="0.46, a 2.2% year-over-year increase"), "2026-10-29")[0], {})
        self.assertEqual(rs.aspects_from(f(0.94, 0.87), "2026-10-27")[0], {"capital_return": 1})
        self.assertEqual(rs.aspects_from(f(0.20, 0.50), "2026-10-27")[0], {"capital_return": -1})
        self.assertEqual(rs.aspects_from(f(0.46, 0.46, 5e9), "2026-10-27")[0], {"capital_return": 1})

    def test_deal_type(self):
        f = lambda t, q, cp=None, val=None: {"numbers": {}, "facts": {"deals": {
            "score": 1, "quote": q, "date": "2026-10-28", "new": True, "type": t, "counterparty": cp, "value_usd": val}}}
        self.assertEqual(rs.aspects_from(f("marketing", "Coca-Cola and Sprite were highlighted at 60 festivals"),
                                         "2026-10-28")[0], {})
        self.assertEqual(rs.aspects_from(f("product", "Expanded Reddit Max campaigns"), "2026-10-30")[0], {})
        self.assertEqual(rs.aspects_from(f("acquisition", "announced a definitive agreement to acquire Instacart"),
                                         "2026-10-30")[0], {"deals": 1})
        self.assertEqual(rs.aspects_from(f("contract", "Signed an agreement valued at $2.0+ billion with AWS", "AWS"),
                                         "2026-10-27")[0], {"deals": 1})

    def test_undated_deal_needs_announcement_words(self):
        f = lambda q: {"numbers": {}, "facts": {"deals": {"score": 1, "quote": q, "date": None, "new": True,
                                                          "type": "acquisition"}}}
        self.assertEqual(rs.aspects_from(f("The full year 2026 guidance includes the acquisition of Taco"),
                                         "2026-10-28")[0], {})
        self.assertEqual(rs.aspects_from(f("Nordson today announced that it has acquired Contrinex"),
                                         "2026-10-26")[0], {"deals": 1})

    def test_surprise_from_release_eps_when_yahoo_differs(self):
        res = {"numbers": {"eps_quarter_reported": 2.95}}
        yahoo = {"estimate": 2.80, "reported": 1.97, "surprise": -29.5}
        asp, info = rs.aspects_from(res, "2026-10-29", yahoo=yahoo)
        self.assertEqual(asp["earnings"], 1)
        self.assertIn("release EPS", info["eps_surprise_source"])
        asp, _ = rs.aspects_from({"numbers": {"eps_quarter_reported": 2.0}}, "2026-10-29", yahoo=yahoo)
        self.assertEqual(asp["earnings"], -1)                # stesso utile di Yahoo: vale la sorpresa di Yahoo

    def test_iprd_added_back(self):
        res = {"numbers": {"guided_fiscal_year": 2026, "guided_eps_low": 35.0, "guided_eps_high": 36.0,
                           "prior_guided_eps_low": 35.5, "prior_guided_eps_high": 36.5, "iprd_charge_in_guidance_eps": 4.57}}
        asp, info = rs.aspects_from(res, "2026-10-30")
        self.assertEqual(asp["guidance"], 1)
        self.assertIn("IPR&D", info["guidance_change"])

    def test_earlier_quarter_fact_is_old(self):
        f = lambda q: {"numbers": {}, "facts": {"other": {"score": -1, "quote": q, "date": None, "new": True}}}
        self.assertEqual(rs.aspects_from(f("a restructuring charge in the first quarter of 2026"), "2026-10-30")[0], {})
        self.assertEqual(rs.aspects_from(f("a $1.38 billion goodwill impairment charge in the third quarter"),
                                         "2026-10-29")[0], {"other": -1})

    def test_year_over_year_dividend_and_buyback_key(self):
        f = lambda extra, q: {"numbers": {}, "facts": {"capital_return": {
            "score": 1, "quote": q, "date": None, "new": True, "dividend_per_share": 0.28, **extra}}}
        self.assertEqual(rs.aspects_from(f({}, "a 7.7% increase over the corresponding period of the prior year"),
                                         "2026-10-30")[0], {})
        self.assertEqual(rs.aspects_from(f({"new_buyout_usd": 2e9}, "2.2% year-over-year increase"),
                                         "2026-10-29")[0], {"capital_return": 1})

    def test_captured_contract_counts(self):
        res = {"numbers": {}, "facts": {"deals": {"score": 1, "date": None, "new": True, "type": "contract",
               "value_usd": 6.3e9, "quote": "Captured a $6.3 billion seven-year undefinitized contract"}}}
        self.assertEqual(rs.aspects_from(res, "2026-10-30")[0], {"deals": 1})

    def test_miss_is_negative(self):
        asp, _ = rs.aspects_from({"numbers": {}, "facts": {}}, "2026-10-27", surprise=-2.5)
        self.assertEqual(asp, {"earnings": -1})


class TestHelpers(unittest.TestCase):
    def test_outlook_keeps_only_guidance_passages(self):
        text = "x" * 3000 + " Full Year 2026 Outlook: EPS projected between $9.07 and $9.13. " + "y" * 3000
        out = rs._outlook(text)
        self.assertIn("9.07", out)
        self.assertLess(len(out), 3500)
        self.assertEqual(rs._outlook("no forecast here"), "")

    def test_fiscal_year(self):
        self.assertEqual(rs._fy({"guided_fiscal_year": "FY2027"}), 2027)
        self.assertIsNone(rs._fy({"guided_fiscal_year": None}))
        self.assertIsNone(rs._fy(None))



class TestUtiliInRitardo(unittest.TestCase):
    """18/12: LEN votato alle 05 UTC senza l'EPS di Yahoo (risultati delle 21:34 del giorno prima): il giro dopo
    lo completa senza modello, con l'orario di adesso."""
    def test_completa_solo_chi_non_aveva_la_sorpresa(self):
        import json
        import pandas as pd
        from unittest import mock
        det_no = json.dumps([{"accession": "a1", "items": "2.02,9.01", "aspects": {}}])
        det_ok = json.dumps([{"accession": "a2", "items": "2.02", "aspects": {"earnings": 1}, "eps_surprise_pct": 3.0}])
        h = pd.DataFrame([{"day": "2026-12-17", "ticker": "LEN", "details": det_no, "aspects": "{}"},
                          {"day": "2026-12-17", "ticker": "JBL", "details": det_ok, "aspects": '{"earnings": 1}'}])
        cons = pd.DataFrame({"ticker": ["LEN", "JBL"], "GICS Sector": ["Consumer Discretionary", "Information Technology"]})
        with mock.patch.object(rs, "_history", return_value=h), mock.patch.object(rs.cc, "_constituents", return_value=cons), \
                mock.patch.object(rs, "rescore_offline", return_value={"LEN": {"aspects": '{"earnings": -1}'}}) as ro:
            self.assertEqual(rs.late_eps("2026-12-17"), ["LEN"])
        self.assertEqual(ro.call_args.kwargs["only"], {"LEN"})
        self.assertTrue(ro.call_args.kwargs["stamp"])

if __name__ == "__main__":
    unittest.main()
