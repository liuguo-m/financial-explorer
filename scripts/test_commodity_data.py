import importlib.util
import unittest
import json
import tempfile
from unittest.mock import patch
from datetime import date, timedelta
from pathlib import Path

spec = importlib.util.spec_from_file_location('commodity_data', Path(__file__).resolve().parent / 'commodity_data.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class CommodityTests(unittest.TestCase):
    def test_nbs_reports(self):
        self.assertEqual(m.nbs_day('流通领域重要生产资料市场价格变动情况（2017年1月11-20日）'), '2017-01-20')
        self.assertEqual(m.nbs_day('2024年2月下旬流通领域重要生产资料市场价格变动情况'), '2024-02-29')
        def read(url, selector):
            if url.endswith('html') and 'index' in url:
                return '<a href="./202612/t20261214_1966062.html">2026年12月上旬流通领域重要生产资料市场价格变动情况</a>'
            return ('<table><tr><td>生猪（外三元）</td><td>千克</td><td>9.7</td><td>-0.3</td></tr>'
                    '<tr><td>山西优混（<span>5500</span>大卡）</td><td>吨</td><td>1017.6</td></tr>'
                    '<tr><td>生猪（外三元）</td><td>吨</td><td>9700</td></tr></table>')
        with patch.object(m.time, 'sleep'):
            result = m.nbs_reports(date(2026, 12, 14), read)
        self.assertEqual(result['2026-12-10'][0], {'hog_crossbred_nbs': 9.7, 'thermal_coal_nbs': 1017.6})

    def test_australian_coal_grades_use_distinct_public_quotes(self):
        early = '澳大利亚远期炼焦煤市场。PLV（优质低挥发焦煤）报价在228FOB美金/吨;HCC（硬焦煤）报价在190FOB美金/吨。'
        self.assertEqual(m.parse_australian_coal_quote(early, 'PLV'), 228)
        self.assertEqual(m.parse_australian_coal_quote(early, 'HCC'), 190)
        self.assertIsNone(m.parse_australian_coal_quote(early.replace('FOB', 'CFR'), 'PLV'))
        from unittest.mock import Mock
        html = ('<dd><span class="kx-date">2026-12-17</span><p class="kx-p">'
                '澳大利亚远期炼焦煤市场暂稳运行。现PLV（优质低挥发焦煤）'
                'A10.6报价约在FOB253.0美金/吨；HCC（硬焦煤）报价约在FOB224美金/吨。'
                '</p></dd>')
        with patch.object(m, 'australian_coal_search', return_value=[]), patch.object(m, 'request', return_value=Mock(content=html.encode('utf-8'))):
            self.assertEqual(m.australian_coal_quotes('PLV'), [['2026-12-17', 253]])
            self.assertEqual(m.australian_coal_quotes('HCC'), [['2026-12-17', 224]])

    def test_molasses_report_uses_completed_month(self):
        published = date(2026, 1, 14)
        self.assertEqual(m.molasses_observation('据泛糖副产品销售平台数据，12月广西糖蜜成交均价为800元/吨', published),
                         ('2025-12-31', 800))
        self.assertEqual(m.molasses_observation('据泛糖副产品销售平台，广西12月糖蜜交易均价为806.6元/吨', published),
                         ('2025-12-31', 806.6))
        self.assertEqual(m.molasses_observation(
            '2025年12月，泛糖科技副产品销售平台交易的广西糖蜜交易价格指数为787.23元/吨', published),
            ('2025-12-31', 787.23))
        self.assertIsNone(m.molasses_observation('据泛糖副产品销售平台，1月广西糖蜜成交均价800元/吨', published))
        self.assertIsNone(m.molasses_observation('据泛糖副产品销售平台，12月广西糖蜜乙醇成交均价800元/吨', published))
        self.assertIsNone(m.molasses_observation('12月广西糖蜜成交均价800元/吨', published))

    def test_molasses_chart_estimates_are_excluded_from_statistics(self):
        rows = [['2025-01-31', 700], ['2025-11-30', 861.08], ['2025-12-31', 787.23]]
        today = date(2026, 1, 14)
        stats = m.statistics(rows, self.item, today, ['2025-01-31'])
        self.assertEqual(stats['first_date'], '2025-01-31')
        self.assertEqual(stats['count'], 3)
        self.assertEqual(stats['windows']['1']['samples'], 2)
        self.assertEqual(stats['windows']['1']['min'], 787.23)

    def setUp(self):
        self.today = date(2026, 11, 18)
        self.item = {'stale_days': 12, 'min_samples_year': 200, 'max_gap_days': 20}
        start = date(2015, 1, 1)
        self.rows = [[(start + timedelta(days=i)).isoformat(), 100 + i % 100] for i in range((self.today-start).days+1) if (start+timedelta(days=i)).weekday() < 5]

    def test_retention_correction_and_dedup(self):
        old = [['2026-11-16', 10], ['2026-11-17', 12]]
        result = m.merge(old, [['2026-11-17', 11], ['2026-11-18', 13], ['2026-11-18', 14]], self.today)
        self.assertEqual(result, [['2026-11-16', 10], ['2026-11-17', 11], ['2026-11-18', 14]])
        for bad in [[], [['2026-11-19', 12]], [['2026-11-18', 0]], [['2026-11-16', 10]]]:
            with self.assertRaises(ValueError): m.merge(old, bad, self.today)

    def test_all_windows_required(self):
        self.rows[-1][1] = 1
        s = m.statistics(self.rows, self.item, self.today)
        self.assertTrue(s['attention'])
        self.assertTrue(all(w['percentile'] < 10 for w in s['windows'].values()))
        short = [r for r in self.rows if r[0] >= '2021-01-08']
        self.assertFalse(m.statistics(short, self.item, self.today)['attention'])
        self.assertIsNone(m.statistics(short, self.item, self.today)['windows']['10']['percentile'])
        # Recent low alone is insufficient when older prices were even lower.
        for r in self.rows:
            r[1] = 1 if r[0] < '2025-11-18' else 100
        self.rows[-1][1] = 50
        s = m.statistics(self.rows, self.item, self.today)
        self.assertLess(s['windows']['1']['percentile'], 10)
        self.assertGreater(s['windows']['10']['percentile'], 10)
        self.assertFalse(s['attention'])

    def test_stale_gap_ties_and_leap(self):
        self.rows[-1][1] = 1
        self.assertFalse(m.statistics(self.rows, self.item, self.today+timedelta(days=13))['attention'])
        hole = [r for r in self.rows if not '2020-01-01' <= r[0] <= '2020-06-01']
        self.assertFalse(m.statistics(hole, self.item, self.today)['windows']['10']['complete'])
        for r in self.rows: r[1] = 10
        s = m.statistics(self.rows, self.item, self.today)
        self.assertEqual(s['windows']['1']['percentile'], 50)
        self.assertIsNone(s['windows']['1']['position'])
        self.assertEqual(m.years_before(date(2024, 2, 29), 1), date(2023, 2, 28))

    def test_failed_update_preserves_history_and_suppresses_alert(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'data').mkdir()
            item = {**self.item, 'id': 'test', 'source': 'sina'}
            (root / 'commodities-config.json').write_text(json.dumps({'items': [item]}))
            self.rows[-1][1] = 1
            history = root / 'data/commodity_test.json'
            history.write_text(json.dumps({'source': 'sina', 'rows': self.rows}))
            before = history.read_bytes()
            with patch.object(m, 'ROOT', root), patch.object(m, 'fetch', side_effect=RuntimeError('offline')), patch.object(m.time, 'sleep'):
                m.main()
            self.assertEqual(before, history.read_bytes())
            summary = json.loads((root / 'data/commodities.json').read_text())['items'][0]
            self.assertFalse(summary['attention'])
            self.assertIn('offline', summary['error'])

    def test_hog_adapter_uses_transaction_price_and_deduplicates(self):
        raw = [[1736092800000, 88, None, None, None, 20, 15, 120], [1736092800000, 90, None, None, None, 21, 16, 121]]
        from unittest.mock import Mock
        with patch.object(m, 'request', return_value=Mock(json=lambda: {'data': raw})):
            rows = m.fetch({'source': 'nxin'})
        self.assertEqual(rows[0][1], 15)
        self.assertEqual(m.merge([], rows, self.today), [['2025-01-06', 16]])

    def test_global_oil_excludes_unfinished_day_and_preserves_negative_price(self):
        base = dict(open='30', high='31', low='-40', close='-37.63', volume='100', position='20', settlement='0')
        raw = [dict(base, date='2020-04-20'), dict(base, date='2020-04-21', close='10')]
        rows = m.global_rows(raw, date(2020, 4, 21))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], ['2020-04-20', -37.63, 30, 31, -40, 100, 20, None])
        self.assertEqual(m.merge([], rows, self.today, allow_nonpositive=True), rows)
        with self.assertRaises(ValueError):
            m.merge([], rows, self.today)

    def test_umicore_unit_conversion_and_schema_validation(self):
        text = '\ufeff"Date";"€ / kg"\n"2006-01-03";88,050.00\n"2026-11-18";284,600.00\n'
        self.assertEqual(m.umicore_rows(text), [['2006-01-03', 88.05], ['2026-11-18', 284.6]])
        for bad in [text.replace('€ / kg', '$ / oz'), '<html>unavailable</html>', 'Date;€ / kg\n2026-11-18;NA']:
            with self.assertRaises(ValueError):
                m.umicore_rows(bad)

    def test_umicore_response_decodes_utf8_without_guessing(self):
        from unittest.mock import Mock
        response = Mock(content='"Date";"€ / kg"\n"2026-11-17";31,400.00\n'.encode('utf-8'), text='incorrect charset guess')
        with patch.object(m, 'request', return_value=response):
            self.assertEqual(m.fetch({'source': 'umicore', 'symbol': 'PD'}), [['2026-11-17', 31.4]])

    def test_historical_fx_uses_past_rates_and_rejects_gaps(self):
        rows, fx = m.convert_usd([['2026-11-16', 10], ['2026-11-17', 20]], [['2026-11-16', 1.1], ['2026-11-18', 1.5]])
        self.assertEqual(rows, [['2026-11-16', 11], ['2026-11-17', 22]])
        self.assertEqual(fx['date'], '2026-11-16')
        for rates in [[], [['2026-11-18', 1.1]], [['2026-11-01', 1.1]]]:
            with self.assertRaises(ValueError):
                m.convert_usd([['2026-11-17', 20]], rates)

    def test_fx_migration_is_repeatable_and_retains_originals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'data').mkdir()
            item = {**self.item, 'id': 'test', 'source': 'umicore', 'currency': 'USD'}
            (root / 'commodities-config.json').write_text(json.dumps({'items': [item]}))
            path = root / 'data/commodity_test.json'
            path.write_text(json.dumps({'source': 'umicore', 'rows': [['2026-11-16', 10]]}))
            with patch.object(m, 'ROOT', root), patch.object(m, 'fetch', return_value=[['2026-11-17', 20]]), patch.object(m, 'fetch_usd_rates', return_value=[['2026-11-16', 1.1], ['2026-11-17', 1.2]]), patch.object(m.time, 'sleep'):
                m.main()
                m.main()
            self.assertEqual(json.loads(path.read_text())['rows'], [['2026-11-16', 11], ['2026-11-17', 24]])
            self.assertEqual(json.loads((root / 'data/commodity_test_eur_archive.json').read_text())['rows'], [['2026-11-16', 10], ['2026-11-17', 20]])

    def test_failed_fx_migration_does_not_mislabel_euros(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'data').mkdir()
            item = {**self.item, 'id': 'test', 'source': 'umicore', 'currency': 'USD'}
            (root / 'commodities-config.json').write_text(json.dumps({'items': [item]}))
            path = root / 'data/commodity_test.json'
            path.write_text(json.dumps({'source': 'umicore', 'rows': [['2026-11-17', 20]]}))
            before = path.read_bytes()
            with patch.object(m, 'ROOT', root), patch.object(m, 'fetch_usd_rates', side_effect=RuntimeError('offline')), patch.object(m.time, 'sleep'):
                with self.assertRaises(SystemExit):
                    m.main()
            self.assertEqual(before, path.read_bytes())
            self.assertEqual(json.loads((root / 'data/commodities.json').read_text())['items'][0]['count'], 0)

    def test_native_usd_parser_keeps_troy_ounce_prices(self):
        text = '"Date";"$ / toz"\n' + ''.join(f'"{(date(2025, 1, 1)+timedelta(days=i)).isoformat()}";1,234.50\n' for i in range(200))
        self.assertEqual(m.umicore_usd_rows(text)[0], ['2025-01-01', 1234.5])
        with self.assertRaises(ValueError):
            m.umicore_usd_rows(text.replace('$ / toz', '€ / kg'))

    def test_native_usd_migration_never_splices_converted_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'data').mkdir()
            item = {**self.item, 'id': 'test', 'source': 'umicore_usd', 'currency': 'USD'}
            (root / 'commodities-config.json').write_text(json.dumps({'items': [item]}))
            path = root / 'data/commodity_test.json'
            old = {'source': 'umicore', 'currency': 'USD', 'rows': [['2006-01-03', 20], ['2026-11-17', 40]]}
            path.write_text(json.dumps(old))
            native = [['2010-01-04', 1200], ['2026-11-18', 1500]]
            with patch.object(m, 'ROOT', root), patch.object(m, 'fetch', return_value=native), patch.object(m, 'fetch_usd_rates') as fx, patch.object(m.time, 'sleep'):
                m.main()
                m.main()
                fx.assert_not_called()
            self.assertEqual(json.loads(path.read_text())['rows'], native)
            self.assertEqual(json.loads(path.read_text())['unit'], 'USD/troy_oz')
            self.assertEqual(json.loads((root / 'data/commodity_test_converted_usd_archive.json').read_text()), old)


if __name__ == '__main__': unittest.main()
