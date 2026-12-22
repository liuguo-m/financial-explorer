import json
import unittest
from bs4 import BeautifulSoup
import cycle_data as c


class TestCycles(unittest.TestCase):
    def test_quarter(self):
        cash={'2025-03-31':80,'2025-06-30':230}
        sales={'2025-03-31':100,'2025-06-30':200}
        self.assertEqual(c.quarterly_ratio('2025-03-31',cash,sales),80)
        self.assertEqual(c.quarterly_ratio('2025-06-30',cash,sales),150)
        del sales['2025-03-31']
        self.assertIsNone(c.quarterly_ratio('2025-06-30',cash,sales))

    def test_cement(self):
        data={'series':{}}
        url='https://www.100njz.com/a/25121115/example.html'
        text='全国水泥价格周报 概述：全国水泥价格指数344.94元/吨，出库量环比下降2.23%，全国窑线运转率降至35.41%'
        self.assertEqual(c.cement(data,text,url),2)
        self.assertFalse(any(k.startswith('C01') for k in data['series']))
        self.assertEqual(c.cement(data,text+'。全国水泥出库量247.83万吨',url),3)
        self.assertEqual(len(data['series']),3)

    def test_milk(self):
        data={'series':{}}
        text='日期：2025-01-03采集日为12月30日，10个主产省份生鲜乳平均价格3.14元/公斤'
        for _ in range(2):
            self.assertEqual(c.milk(data,text,'https://xmsyj.moa.gov.cn/'),1)
        self.assertEqual(list(next(iter(data['series'].values()))['rows']),['2024-12-30'])
        self.assertNotIn('revisions',data)

    def test_average(self):
        data={'series':{}}
        html='<p>2025/01/15更新</p><table><tr><th>项目</th><th>高点</th><th>低点</th><th>均价</th></tr><tr><td>N型致密料 (RMB)</td><td>42</td><td>32</td><td>35</td></tr></table>'
        self.assertEqual(c.solar(data,BeautifulSoup(html,'html.parser'),'https://www.energytrend.cn/'),1)
        self.assertEqual(next(iter(data['series'].values()))['rows']['2025-01-15']['value'],35)

    def test_coverage(self):
        data=json.loads(c.PATH.read_text(encoding='utf8'))
        self.assertEqual(set(data['metrics']),{key[:3] for key in data['series']})
        for _,_,links in data['metrics'].values():
            self.assertTrue(set(links.split('、'))<=set(data['links']))


if __name__=='__main__':
    unittest.main()
