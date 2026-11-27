import unittest
from tools.check_imerg import break_screen, midranks, summarize


class PrecipitationCrossCheckTests(unittest.TestCase):
    def test_prespecified_break_and_unknown_break_agree_for_a_step(self):
        months = [f'{year}-{month:02d}' for year in range(2012,2017) for month in range(1,13)]
        rows = [{'month':month,'imerg_to_power_ratio':.8 if month<'2014-06' else 1.2} for month in months]
        result = break_screen(rows)
        self.assertEqual(result['pettitt_split_after_month'],'2014-05')
        self.assertEqual(result['mann_whitney_u'],0.)
        self.assertTrue(result['nominal_break_flag_0_05'])
        for row in rows:
            row['imerg_to_power_ratio'] = 1.
        self.assertEqual(break_screen(rows)['mann_whitney_two_sided_p_nominal'],1.)
        self.assertFalse(break_screen(rows)['nominal_break_flag_0_05'])
        self.assertEqual(midranks([0,4,4,4,1])[0],[1.,4.,4.,4.,2.])

    def test_positive_bias_is_power_above_imerg(self):
        rows = [{'month':'2017-01','power_mm':10.,'imerg_mm':5.},
                {'month':'2017-02','power_mm':20.,'imerg_mm':15.}]
        result = summarize(rows)
        self.assertEqual(result['power_minus_imerg_mean_bias_mm_month'],5.)
        self.assertEqual(result['rmse_mm_month'],5.)
        self.assertAlmostEqual(result['correlation'],1.)
        self.assertEqual(result['precipitation_total_ratio_imerg_to_power'],2/3)
