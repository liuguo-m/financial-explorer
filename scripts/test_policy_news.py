import unittest
from datetime import date
import policy_news as p


class NewsTests(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(p.classify('中国拟增发特别国债'),'财政税收')
        self.assertEqual(p.classify('China weighs property stimulus, sources say'),'楼市')
        for title in ['美国拟对中国加征关税','China GDP growth target announced','中国央行已宣布降准','香港今年房市可能见底','美联储或将降息，中国资产上涨']:
            self.assertIsNone(p.classify(title))

    def test_feed(self):
        xml = b'<rss><channel><item><title>China weighs stimulus - Reuters</title><source url="https://www.reuters.com">Reuters</source><pubDate>Wed, 09 Dec 2026 21:00:00 GMT</pubDate><link>https://news.google.com/rss/articles/a</link></item></channel></rss>'
        row = next(p.parse(xml, '', None))
        self.assertEqual(row[0],date(2026,12,10))
        self.assertIsNone(p.candidate(row,date(2026,12,9)))
        self.assertIsNone(p.candidate(row,date(2027,3,1)))
        x=p.candidate(row,row[0])
        self.assertTrue(x['via'])
        direct=dict(x,via=False,url='https://www.reuters.com/article')
        self.assertEqual(p.merge([x],[direct],[],{}),[direct])
        self.assertEqual(p.merge([direct],[],[],{}),[direct])
        self.assertIsNone(p.outlet('https://fake-reuters.com'))

    def test_review(self):
        article=dict(day='2026-12-09',title='中国考虑专项债',url='https://www.ft.com/a',media='金融时报',via=False)
        review=dict(article,match='专项债',media='路透社',url='https://www.reuters.com/b')
        related={}
        self.assertEqual(p.merge([], [article,article], [review], related),[])
        self.assertEqual(related[review['url']],[article])


if __name__ == '__main__':
    unittest.main()
