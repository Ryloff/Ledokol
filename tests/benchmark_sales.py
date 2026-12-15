"""Reproducible Russian sales benchmark for the local demo. Run from bi-mvp."""
import collections
import json
import os
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / '.local/packages')]
from app import Question, ask
from database import connect
from fastapi.encoders import jsonable_encoder

CLOCK = datetime(2026, 12, 14, 12, 2, tzinfo=ZoneInfo('Europe/Moscow'))
NOV = ('2026-11-01', '2026-11-30')
OCT = ('2026-10-01', '2026-10-31')
YEAR = ('2025-01-01', '2025-12-31')
KEYS = 'revenue orders avg_check units cost gross_profit gross_margin median max_order min_order'.split()
NAMES = ['Выручка', 'Количество заказов', 'Средний чек', 'Проданные единицы', 'Себестоимость',
         'Валовая прибыль', 'Валовая маржа', 'Медианный чек', 'Максимальный чек', 'Минимальный чек']
MONTHS = 'январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь'.split()
SHORT = 'янв фев мар апр май июн июл авг сен окт ноя дек'.split()
REGIONS = ['Москва', 'Санкт-Петербург', 'Казань', 'Екатеринбург', 'Новосибирск']
cases = []


def add(group, question, metric, period=NOV, **args):
    cases.append(dict(group=group, q=question, m=metric, period=period, **args))


def month(n, year=2026):
    start = date(year, n, 1)
    return str(start), str((start + timedelta(days=32)).replace(day=1) - timedelta(days=1))


def generate():
    for m, name in enumerate(NAMES):
        for phrase, lo, hi in [
            ('за февраль 2024', '2024-02-01', '2024-02-29'),
            ('за III квартал 2025', '2025-07-01', '2025-09-30'),
            ('за второе полугодие 2023', '2023-07-01', '2023-12-31'),
            ('с 27 декабря 2024 по 4 января 2025', '2024-12-27', '2025-01-04'),
            ('за предыдущую неделю', '2026-12-07', '2026-12-13'),
            ('за прошедшие 3 дня', '2026-12-11', '2026-12-13'),
            ('позавчера', '2026-12-12', '2026-12-12'),
            ('за прошлый год', *YEAR),
            ('за 01.05.2024', '2024-05-01', '2024-05-01'),
            ('с 01.08.2022 по 14.08.2022', '2022-08-01', '2022-08-14'),
        ]:
            add('Календарь', f'{name} {phrase}', m, (lo, hi))
        variants = [
            'Оборот|Сколько денег получили|Доход от продаж|Сумма продаж|Общая выручка|Объём продаж в рублях|Суммарный доход|Сколько наторговали|Сколько выручили|Выручка итого',
            'Заказы|Сколько заказов|Число заказов|Сколько было заказов|Количество покупок|Сколько покупок совершили|Сколько заказов оплатили|Общее число заказов|Число оплаченных заказов|Кол-во заказов',
            'Средний чек|Средняя сумма заказа|Средняя стоимость заказа|Средний размер чека|Чек в среднем|Сколько в среднем платили за заказ|Средняя сумма покупки|Средняя цена заказа|Какой средний чек|Средний доход на заказ',
            'Сколько штук продали|Сколько единиц продано|Количество товаров|Продано товаров в штуках|Объём продаж в штуках|Сколько товаров продано|Продано единиц|Сколько штук купили|Сумма проданных единиц|Число проданных товаров',
            'Себестоимость товаров|COGS|Общая себестоимость|Себестоимость продаж|Затраты на закупку проданного товара|Себестоимость всех продаж|Какова себестоимость|Суммарная себестоимость|Себестоимость реализации|Итого себестоимость',
            'Валовая прибыль|Прибыль до вычета операционных расходов|Маржа в рублях|Валовый доход от продаж за вычетом себестоимости|Выручка минус себестоимость|Валовая прибыль в рублях|Суммарная валовая прибыль|Валовая прибыль всего|Валовая прибыль от продаж|Сумма валовой прибыли',
            'Валовая маржа|Маржинальность|Маржа в процентах|Валовая рентабельность продаж|Маржа в %|Процент валовой прибыли от выручки|Какова маржинальность|Маржинальность продаж|Валовая маржа в процентах|Доля валовой прибыли в выручке',
            'Медианный чек|Медиана чека|Медианная сумма заказа|Медианная стоимость покупки|Медиана суммы заказа|Медианная стоимость заказа|Медиана чеков|Чек по медиане|Медианный размер чека|Медианная сумма покупки',
            'Максимальный чек|Самый большой чек|Максимальная сумма заказа|Самый дорогой заказ|Крупнейший чек|Чек на наибольшую сумму|Самый крупный заказ|Наибольший чек|Самая дорогая покупка|Максимальная стоимость заказа',
            'Минимальный чек|Самый маленький чек|Минимальная сумма заказа|Самый дешёвый заказ|Наименьший чек|Чек на наименьшую сумму|Самый маленький заказ|Минимальная стоимость заказа|Самая дешёвая покупка|Самый низкий чек',
        ]
        for j, phrase in enumerate(variants[m].split('|')):
            add('Разговорные формулировки', f'{phrase} за {MONTHS[j]} 2025?', m, month(j+1, 2025))
        for phrase, filters in [
            ('в Москве', {1:['Москва']}), ('в СПб', {1:['Санкт-Петербург']}),
            ('в Казани и Новосибирске', {1:['Казань','Новосибирск']}),
            ('кроме Москвы и Казани', {1:REGIONS[1:2]+REGIONS[3:]}),
            ('у Громовой', {3:['Громова']}), ('у Смирновой в Питере', {3:['Смирнова'],1:['Санкт-Петербург']}),
            ('по электронике в Екатеринбурге', {2:['Электроника'],1:['Екатеринбург']}),
            ('по одежде у Кузнецовой', {2:['Одежда'],3:['Кузнецова']}),
            ('без продуктов', {2:['Дом и сад','Одежда','Электроника']}),
            ('в категории «Дом и сад»', {2:['Дом и сад']}),
        ]:
            add('Фильтры', f'{name} {phrase} за ноябрь 2026', m, filters=filters)
        for phrase, dim in [
            ('по регионам','region'), ('по менеджерам','manager'), ('по категориям','category'),
            ('по дням','day'), ('по неделям','week'), ('помесячно','month'),
            ('по дням недели','weekday'), ('по городам и категориям','region/category'),
            ('по категориям и менеджерам','category/manager'), ('по неделям и регионам','week/region'),
        ]:
            period = YEAR if dim=='month' else NOV
            add('Графики', f'{name} {phrase} за '+('2025 год' if period==YEAR else 'ноябрь 2026'),m,period,dim=dim)
        for phrase, minutes in [
            ('за последний час по МСК',60), ('за последние полчаса',30), ('за последние 45 минут',45),
            ('за последние 90 мин',90), ('за последние три часа',180), ('за сутки',1440),
            ('за прошлый час',-1), ('сегодня с 8 до 10',-2), ('вчера с 23:00 до 01:00',-3),
            ('за последние 2 часа по 15 минут',120),
        ]:
            end = CLOCK
            if minutes==-1:
                end=CLOCK.replace(minute=0); start=end-timedelta(hours=1)
            elif minutes==-2:
                start=CLOCK.replace(hour=8,minute=0);end=start+timedelta(hours=2)
            elif minutes==-3:
                end=CLOCK.replace(hour=1,minute=0);start=end-timedelta(hours=2)
            else:
                start=end-timedelta(minutes=minutes)
            add('Время МСК',f'{name} {phrase}',m,(start.isoformat(),end.isoformat()),dim='quarter_hour' if minutes==120 else '')
        for phrase, dims, opt in [
            ('в будни','', 'work'), ('по выходным','', 'off'), ('по рабочим дням','', 'work'),
            ('в выходные по категориям','category','off'), ('в будние дни по городам','region','work'),
            ('для заказов от 10 000 до 50 000','', 'mid'), ('для заказов дороже 60000','', 'high'),
            ('для заказов дешевле 5000','', 'low'), ('для заказов от 30000 по регионам','region','min'),
            ('для заказов до 2500 по менеджерам','manager','max')
        ]:
            add('Дни и суммы',f'{name} {phrase} за октябрь 2026',m,OCT,dim=dims,opt=opt)
    for m in (0,1,2,3,4,5,6,7,8,9):
        for d, (word,dim) in enumerate([('городов','region'),('менеджеров','manager'),('категорий','category'),('недель','week'),('месяцев','month')]):
            for rank in ('asc','desc'):
                prefix='Антитоп' if rank=='asc' else 'Топ'
                add('Рейтинги', f'{prefix}-3 {word} за 2025 год, показатель — {NAMES[m].lower()}',m,YEAR,dim=dim,rank=rank)
    for j in range(10):
        for k, (tail,dim) in enumerate([('по городам','region'),('по категориям','category'),('по менеджерам','manager'),
                ('по неделям','week'),('по дням','day'),('только в Казани',''),('только в Москве',''),
                ('по месяцам','month'),('по дням недели','weekday'),('только по одежде','')]):
            m=(j+k)%10
            filters={5:{1:['Казань']},6:{1:['Москва']},9:{2:['Одежда']}}.get(k,{})
            add('Диалог',f'А теперь за {MONTHS[j]} 2025 {tail}?',m,month(j+1,2025),dim=dim,filters=filters,
                prior=f'{NAMES[m]} за ноябрь 2026')
    for j, loc in enumerate(['Самаре','Сочи','Ростове','Омске','Тюмени','Твери','Уфе','Иркутске','Перми','Краснодаре']):
        for phrase in [f'{NAMES[j]} в {loc}', 'Сколько уникальных покупателей','Покажи чистую прибыль',
                       'Сколько потратили на рекламу','Какой был НДС','Сколько возвратов','Сколько новых клиентов',
                       'Покажи продажи','Сколько было отменённых заказов','Сколько неоплаченных заказов']:
            add('Нет данных или неоднозначность', f'{phrase} за {MONTHS[j]} 2025?',None)
    for j in range(10):
        for m in [0,1,2,5,6]:
            add('Сравнения и несколько метрик',f'Сравни {NAMES[m].lower()} за {MONTHS[j+1]} 2025 с {MONTHS[j]} 2025',m,month(j+2,2025),compare=month(j+1,2025))
        for m,n in [(0,1),(0,2),(0,4),(1,3),(5,6)]:
            add('Сравнения и несколько метрик',f'{NAMES[m]} и {NAMES[n].lower()} по категориям за {MONTHS[j]} 2025',m,month(j+1,2025),dim='category',more=n)
    assert len(cases)==len({c['q'].lower() for c in cases})==1000

def run_case(c):
    try:
        body = Question(question=c['q'], prefer_local=True)
        if 'prior' in c:
            body.previous_plan = previous[c['prior']]
        response = jsonable_encoder(ask(body))
        return {k:response.get(k) for k in ('type','text','value','chart','parameters','plan','columns','reason')}
    except Exception as exc:
        return {'type':'exception','text':type(exc).__name__}


def run(folder):
    folder.mkdir(exist_ok=True,parents=True)
    if os.getenv("BI_DATABASE_URL"):
        raise RuntimeError("Only run against the local demo")
    with connect() as db:
        db.execute("SET TIME ZONE 'Europe/Moscow'")
        data = db.execute("SELECT sale_date, region, category, manager, qty, amount, cost, sold_at FROM analytics.sales_feed WHERE sold_at < %s", (CLOCK,)).fetchall()
        assert max(row[-1] for row in data) == CLOCK.replace(minute=0)
        (folder/'snapshot.json').write_text(json.dumps(data,default=str),encoding='utf8')
    global previous
    with patch('bi.moscow_now',return_value=CLOCK),patch('time_windows.moscow_now',return_value=CLOCK),patch('app.moscow_now',return_value=CLOCK),patch('app.data_date',return_value=CLOCK.date()):
        previous={q:ask(Question(question=q,prefer_local=True))['plan'] for q in {c['prior'] for c in cases if 'prior' in c}}
        with ThreadPoolExecutor(4) as pool, (folder/'answers.jsonl').open('w',encoding='utf8') as out:
            for i,(c,a) in enumerate(zip(cases,pool.map(run_case,cases)),1):
                print(json.dumps([c,a],ensure_ascii=False),file=out)
                if i%100==0:
                    out.flush()
                    print(i,flush=True)

def calculate(rows, metric):
    n=len(rows)
    amounts=[r[5] for r in rows]
    total=sum(amounts)
    cost=sum(r[6] for r in rows)
    if not n:
        return 0 if metric==1 else None
    if metric==2:
        return int((Decimal(total)/n).quantize(Decimal(1),rounding=ROUND_HALF_UP))
    if metric==6:
        return float((Decimal(100)*(total-cost)/total).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
    return {0:total,1:n,3:sum(r[4] for r in rows),4:cost,5:total-cost,7:statistics.median(amounts),
            8:max(amounts),9:min(amounts)}[metric]


def expected(c, rows):
    lo,hi=c['period']
    dim=c.get('dim','')
    if 'T' in lo:
        start,end=map(datetime.fromisoformat,(lo,hi))
        selected=[r for r in rows if start<=r[-1]<end]
    else:
        start,end=map(date.fromisoformat,(lo,hi))
        if c.get('rank') and dim=='week':
            start+=timedelta(days=(-start.weekday())%7)
            end-=timedelta(days=(end.weekday()+1)%7)
        selected=[r for r in rows if start<=r[0]<=end]
    for k,values in c.get('filters',{}).items():
        selected=[r for r in selected if r[int(k)] in values]
    if 'opt' in c:
        conditions={'work':lambda r:r[0].weekday()<5,'off':lambda r:r[0].weekday()>=5,
                    'mid':lambda r:10000<=r[5]<=50000,'low':lambda r:r[5]<5000,
                    'high':lambda r:r[5]>60000,'min':lambda r:r[5]>=30000,'max':lambda r:r[5]<=2500}
        selected=list(filter(conditions[c['opt']],selected))
    if not dim:
        return calculate(selected,c['m'])
    groups=collections.defaultdict(list)
    for r in selected:
        d=r[0]
        labels=dict(region=r[1],category=r[2],manager=r[3],day=d,weekday=d.weekday(),
                    month=d.replace(day=1), week=d-timedelta(days=d.weekday()),
                    quarter_hour=r[-1].replace(minute=r[-1].minute//15*15,second=0))
        groups[tuple(labels[k] for k in dim.split('/'))].append(r)
    def label(key):
        x=key[0]
        if dim=='day':
            x=x.strftime('%d.%m.%Y')
        elif dim=='month':
            x=f'{SHORT[x.month-1]} {x.year}'
        elif dim=='quarter_hour':
            x=x.strftime('%d.%m %H:%M')
        elif dim.startswith('week') and dim!='weekday':
            x=f'{max(x,start):%d.%m}–{min(x+timedelta(days=6),end):%d.%m.%Y}'
        elif dim=='weekday':
            x='Понедельник Вторник Среда Четверг Пятница Суббота Воскресенье'.split()[x]
        return ' · '.join([x,*key[1:]])
    points=[[label(k),calculate(groups[k],c['m'])] for k in sorted(groups)]
    if c.get('rank'):
        points=sorted(points,key=lambda x:x[1],reverse=c['rank']=='desc')[:3]
    return points


def evaluate(c,a,rows):
    if c['m'] is None:
        reason='metric' if c['q'].startswith('Покажи продажи') else 'data'
        return ('OK' if a['type']=='clarify' and a['reason']==reason else 'Нужно уточнение'), reason
    exp=expected(c,rows)
    if a['type']!='answer':
        return 'Нет отчёта',exp
    p=a['plan']
    chart=a['chart'] or {}
    if p['metric_id']!=KEYS[c['m']]:
        return 'Метрика',exp
    if p['rank']!=c.get('rank',''):
        return 'Порядок',exp
    if not c.get('rank') and a['parameters'][:2]!=list(c['period']):
        return 'Период',exp
    if '/'.join(filter(None,[p['dimension'],p['secondary']]))!=c.get('dim',''):
        return 'Разрез',exp
    if isinstance(exp,list):
        actual=list(map(list,zip(chart.get('labels',[]),chart.get('values',[]))))
        if (actual!=exp if c.get('rank') else sorted(actual)!=sorted(exp)):
            return 'График',exp
    elif a['value']!=exp:
        return 'Сумма',exp
    if 'compare' in c:
        prev=expected(dict(c,period=c['compare']),rows)
        if chart.get('values')!=[prev,exp]:
            return 'Сравнение',[prev,exp]
    if 'more' in c:
        more=expected(dict(c,m=c['more']),rows)
        if p['more']!=[KEYS[c['more']]] or not a['columns'] or sorted(map(list,zip(chart['labels'],a['columns'][0]['values'])))!=sorted(more):
            return 'Вторая метрика',more
    elif p['more']:
        return 'Лишняя метрика',exp
    return 'OK',exp


def verify(folder):
    rows=[(date.fromisoformat(d),*v,datetime.fromisoformat(t)) for d,*v,t in json.loads((folder/'snapshot.json').read_text())]
    stats=collections.defaultdict(collections.Counter)
    details=[]
    for line in (folder/'answers.jsonl').read_text(encoding='utf8').splitlines():
        c,a=json.loads(line)
        verdict,expected_value=evaluate(c,a,rows)
        stats[c['group']][verdict]+=1
        details.append([verdict,expected_value])
    assert len(details)==1000
    (folder/'results.json').write_text(json.dumps(details,ensure_ascii=False),encoding='utf8')
    for section,counts in stats.items():
        print(section,dict(counts))
    passed = sum(s["OK"] for s in stats.values())
    print(passed, "/ 1000")
    if passed != len(cases):
        raise SystemExit(1)

if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit("usage: benchmark_sales.py RUN_NAME [--read]")
    generate()
    if not sys.argv[1].replace("-", "").isalnum():
        raise SystemExit("Use a short run name without path separators")
    target = ROOT / '.local' / ('bench-' + sys.argv[1])
    if '--read' not in sys.argv:
        run(target)
    verify(target)
