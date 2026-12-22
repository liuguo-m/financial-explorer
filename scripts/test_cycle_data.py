import json
import unittest
from bs4 import BeautifulSoup
import cycle_data as c
import cycle_sources as sources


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

    def test_article_scope(self):
        soup=BeautifulSoup('<title>周报：全国水泥价格</title><div id="text">概述：全国窑线运转率35%</div><aside>出库量99万吨</aside>','html.parser')
        data={'series':{}}
        self.assertEqual(c.cement(data,c.cement_text(soup),'https://www.100njz.com/a/25121115/example.html'),1)
        self.assertNotIn('C01 全国水泥出库量',data['series'])

    def test_week_and_inventory_dates(self):
        d={'series':{}}
        text='本周，国内纯碱产量70万吨。截至2025年12月11日，国内纯碱厂家总库存100万吨。氨碱法纯碱理论利润-92.38元/吨'
        for _ in range(2):
            sources.east_asia(d,'纯碱202512192025.12.22','https://www.eafutures.com/',text)
        self.assertIn('2025-12-11',d['series']['A02 国内纯碱厂家库存']['rows'])
        self.assertEqual(d['series']['A03 氨碱法理论利润']['rows']['2025-12-19']['value'],-92.38)
        self.assertEqual(len(d['series']),3)
        self.assertNotIn('revisions',d)

    def test_actual_only(self):
        d={'series':{}}
        item=dict(inArticleUrl='https://xny.mysteel.com/a/',publishTime='2025-12-02',content='据预计，2025年11月光伏组件国内企业产能利用率在40%')
        sources.flash(d,item)
        self.assertFalse(d['series'])
        item['content']='2025年11月光伏组件国内企业产能利用率在43%。预计12月份为45%'
        sources.flash(d,item)
        self.assertEqual(d['series']['S01 组件产能利用率']['rows']['2025-11-30']['value'],43)

    def test_replacement_cows(self):
        d={'series':{}}
        sources.research(d,'华泰证券 2025-11-10','https://stock.finance.sina.com.cn/',
                         '10月末，全国奶牛总存栏579.1万头，其中成母牛环比+2.7万头、对应后备牛环比-0.8万头')
        self.assertEqual(d['series']['D01 后备奶牛存栏月增量']['rows']['2025-10-31']['value'],-0.8)

    def test_price_specs(self):
        d={'series':{}}
        for spec in ['4.8/5mm','5/6mm']:
            sources.nbs(d,'浮法平板玻璃（'+spec+'）','2025-12-10',1234,'https://www.stats.gov.cn/')
        self.assertEqual(len(d['series']),2)

    def test_old_weeklies(self):
        d={'series':{}}
        sources.east_asia(d,'纯碱202306092023.06.10','https://www.eafutures.com/',
            '本周纯碱产量60万吨。本周纯碱厂库24万吨；隆众华东联碱毛利993元/吨')
        self.assertIn('A02 纯碱厂库（按报告周）',d['series'])
        self.assertNotIn('A02 国内纯碱厂家库存',d['series'])
        sources.east_asia(d,'纯碱202306162023.06.17','https://www.eafutures.com/',
            '截至本周四，国内纯碱厂家总库存27万吨')
        self.assertIn('2023-06-15',d['series']['A02 国内纯碱厂家库存']['rows'])

    def test_dairy_reprint(self):
        d={'series':{}}
        soup=BeautifulSoup('<span>2016-01-08</span><div class="content">采集日为12月30日，内蒙古、河北等10个奶牛主产省（区）生鲜乳平均价格3.54元/公斤</div>','html.parser')
        self.assertTrue(sources.dairy_bulletin(d,soup,'https://www.jbzyw.com/'))
        self.assertIn('2015-12-30',d['series']['D02 10 个主产省生鲜乳均价']['rows'])

    def test_monthly_output(self):
        rows=''.join(f'<tr><td>1</td><td>2024年{m}月</td><td>101</td><td>213</td><td>4</td><td>6</td></tr>' for m in range(1,9))
        soup=BeautifulSoup('<title>纯碱（碳酸钠）产量</title><table><tr><th>当月产量(万吨)</th></tr>'+rows+'</table>','html.parser')
        d={'series':{}}
        sources.production(d,'纯碱',soup,c.date(2025,1,1))
        series=d['series']['A01 全国纯碱（碳酸钠）月产量']
        self.assertEqual(len(series['rows']),6)
        self.assertEqual(series['rows']['2024-03-31']['value'],101)

    def test_solar_range(self):
        d={'series':{}}
        url='https://www.infolink-group.com/energy-article/cn/pv-spot-price-20200603'
        sources.silicon_review(d,'更新日期|June03,2020|本周单晶用料价格落在每公斤58-60元人民币。预计致密料每公斤80-85元人民币',url)
        self.assertEqual(len(d['series']),2)
        self.assertEqual(d['series']['S03 单晶用料周评价格区间下限']['rows']['2020-06-03']['value'],58)

    def test_coverage(self):
        data=json.loads(c.PATH.read_text(encoding='utf8'))
        self.assertEqual(set(data['metrics']),{key[:3] for key in data['series']})
        for _,_,links in data['metrics'].values():
            self.assertTrue(set(links.split('、'))<=set(data['links']))


if __name__=='__main__':
    unittest.main()
