import json
import re
import socket
from django.shortcuts import render, redirect, reverse
import datetime
from .models import Lpg

import requests
from bs4 import BeautifulSoup
from urllib3.util import connection as urllib3_connection

PRICE_FILE = '/app/media/benz_price.json'


def _fetch_azs_page():
    """Страница АЗС по IPv4 отвечает 403, по IPv6 открывается."""
    url = 'https://fuelprice.ru/azs39601'
    headers = {'User-Agent': 'Mozilla/5.0'}
    original_family = urllib3_connection.allowed_gai_family
    last_error = None
    for family in (socket.AF_INET6, socket.AF_INET):
        urllib3_connection.allowed_gai_family = lambda family=family: family
        try:
            response = requests.get(
                url, verify=False, timeout=(5, 8), headers=headers)
        except Exception as exc:
            last_error = exc
            continue
        if response.status_code == 200 and 'Аи-95' in response.text:
            urllib3_connection.allowed_gai_family = original_family
            return response
        last_error = ValueError('status {}'.format(response.status_code))
    urllib3_connection.allowed_gai_family = original_family
    raise last_error


def _price_from_file():
    """Цена, которую хост скачал по IPv6: из контейнера этот адрес закрыт."""
    try:
        with open(PRICE_FILE, encoding='utf-8') as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    price = str(data.get('price', '')).strip()
    date = str(data.get('date', '')).strip()
    if not price or not date:
        return None
    return {'price': price, 'date': date}


def get_benz_price():
    """Парсим текущую цену бензина АИ-95 для АЗС General Fueller №14."""
    cached = _price_from_file()
    if cached:
        return cached
    response = _fetch_azs_page()
    soup = BeautifulSoup(response.text, 'lxml')
    for li in soup.find_all('li'):
        if 'Аи-95' not in li.get_text():
            continue
        price_span = li.find('span', class_=lambda c: c and 'text-green-600' in c)
        date_tag = li.find('small')
        price_text = price_span.get_text(strip=True) if price_span else ''
        if not price_text:
            match = re.search(r'(\d+[.,]\d+)', li.get_text(' ', strip=True))
            price_text = match.group(1).replace(',', '.') if match else ''
        if not price_text or date_tag is None:
            continue
        return {
            'price': price_text,
            'date': date_tag.get_text(strip=True),
        }
    raise ValueError('Аи-95 price not found for AZS 39601')


def lpg_success(request):
    """View-функция успешное добавление данных о заправке."""
    template = 'lpg/success.html'
    return render(request, template)


def lpg_view(request):
    """View-функция регистрации заправки газом."""
    if request.user.username not in ('faa', 'Patriot'):
        return redirect('/auth/login/')
    template = 'lpg/lpg.html'
    try:
        price = get_benz_price()
    except Exception:
        price = {'price': '0', 'date': 'Ошибка парсинга!'}
    lpgs = Lpg.objects.filter(car=request.user)
    last_lpg = lpgs.first()
    maintenance = last_lpg.maintenance
    lpg_maintenance = last_lpg.lpg_maintenance
    next_gas = int(last_lpg.mileage_total) + 300
    car = request.user.username
    context = {'status': '',
               'is_lpg': True,
               'price': price['price'],
               'date': price['date'],
               'maintenance': maintenance,
               'lpg_maintenance': lpg_maintenance,
               'car': car,
               'next_gas': next_gas,
               }
    if request.method == 'POST':
        now = datetime.datetime.now()
        pricelpg = request.POST['pricelpg']
        litres = request.POST['litres']
        mileage_total = int(request.POST['mileage'])
        mileage_gasoline = int(request.POST['mileage_gasoline'])
        price95 = request.POST['price95']
        f = Lpg()
        f.date = now
        f.price = round(float(pricelpg), 2)
        f.volume = round(float(litres), 2)
        f.benz_price = round(float(price95), 2)
        f.cost = round(float(pricelpg) * float(litres), 2)
        mileage_delta = 0
        if mileage_gasoline != 0:
            mileage_delta = mileage_gasoline - mileage_total
            f.mileage_total = round(float(mileage_gasoline), 2)
        else:
            f.mileage_total = round(float(mileage_total), 2)
        mileage = 0
        if len(lpgs) > 0:
            mileage = mileage_total - last_lpg.mileage_total
        f.mileage = mileage
        f.consump = round((last_lpg.volume / float(mileage) * 100), 2)
        f.saving = round((float(
            mileage) / 100 * 15.5 * last_lpg.benz_price - last_lpg.cost), 2)

        f.maintenance = last_lpg.maintenance - int(mileage) - mileage_delta
        f.lpg_maintenance = last_lpg.lpg_maintenance - int(mileage) - mileage_delta
        f.car = request.user
        f.save()
        return redirect(reverse('lpg:success'))
    return render(request, template, context)


def get_summary_data(car):
    """Получаем данные для вывода саммари."""

    lpgs = Lpg.objects.filter(car=car)
    last_lpg = lpgs.last()
    first_lpg = lpgs.first()
    total_saving = 0
    total_volume = 0
    total_cost = 0
    total_consump = 0
    count = 0
    chart_data = []
    chart_mileage = {}
    chart_cost = {}
    for lpg in lpgs:
        data = []
        date_str = f'{lpg.date.date().year}, {lpg.date.date().month}'
        if date_str not in chart_mileage:
            chart_mileage[date_str] = 0
            chart_cost[date_str] = 0
        chart_mileage[date_str] += lpg.mileage
        chart_cost[date_str] += lpg.cost
        data.append(date_str)
        data.append(lpg.price)
        data.append(lpg.benz_price)
        chart_data.append(data)
        count += 1
        total_saving += lpg.saving
        total_volume += lpg.volume
        total_cost += lpg.cost
        total_consump += lpg.consump
    chart_data.reverse()
    chart_mileage = list(map(list, chart_mileage.items()))
    chart_mileage.reverse()
    chart_cost = list(map(list, chart_cost.items()))
    chart_cost.reverse()
    total_consump = round((total_consump / (count - 1)), 2)
    total_volume = round(total_volume, 2)
    total_cost = round(total_cost, 2)
    total_saving = round(total_saving, 2)
    total_days = datetime.date.today() - last_lpg.date.date()
    total_days = total_days.days
    total_mileage = 0
    if len(lpgs) > 1:
        total_mileage = first_lpg.mileage_total - last_lpg.mileage_total
    total_cost_per_km = 0
    if len(lpgs) > 1:
        total_cost_per_km = round(
            (total_cost - first_lpg.cost) / total_mileage,
            2)
    maintenance = first_lpg.maintenance
    lpg_maintenance = first_lpg.lpg_maintenance
    car = car
    context = {
        'total_saving': total_saving,
        'total_volume': total_volume,
        'total_cost': total_cost,
        'total_consump': total_consump,
        'total_days': total_days,
        'total_mileage': total_mileage,
        'lpg': lpgs,
        'is_lpg': True,
        'chart_data': chart_data,
        'chart_mileage': chart_mileage,
        'chart_cost': chart_cost,
        'lpg_maintenance': lpg_maintenance,
        'maintenance': maintenance,
        'car': car,
        'total_cost_per_km': total_cost_per_km,
    }

    return context


def lpg_summary(request):
    """View-функция для просмотра статистики."""
    if request.user.username not in ('faa', 'Patriot'):
        return redirect('/auth/login/')
    template = 'lpg/lpg_summary.html'
    context = get_summary_data(request.user)

    return render(request, template, context)


def _dashboard_for_car(username):
    """Собираем цифры и серии для одной машины."""
    rows = list(Lpg.objects.filter(car_id=username).order_by('date'))
    count = len(rows)
    oldest = rows[0]
    newest = rows[-1]
    total_saving = round(sum(row.saving or 0 for row in rows), 2)
    total_volume = round(sum(row.volume or 0 for row in rows), 2)
    total_cost = round(sum(row.cost or 0 for row in rows), 2)
    total_mileage = 0
    cost_per_km = 0
    avg_consump = 0
    if count > 1:
        total_mileage = round(newest.mileage_total - oldest.mileage_total, 1)
        if total_mileage:
            cost_per_km = round((total_cost - oldest.cost) / total_mileage, 2)
        avg_consump = round(
            sum(row.consump or 0 for row in rows) / (count - 1), 2)
    petrol_equivalent = round(total_cost + total_saving, 2)
    share = 0
    if petrol_equivalent:
        share = round(total_saving / petrol_equivalent * 100, 1)

    months = {}
    labels = []
    lpg_prices = []
    benz_prices = []
    consump = []
    saving_total = []
    running_saving = 0
    for row in rows:
        key = row.date.strftime('%Y-%m')
        bucket = months.setdefault(
            key, {'mileage': 0, 'cost': 0, 'saving': 0})
        bucket['mileage'] += row.mileage or 0
        bucket['cost'] += row.cost or 0
        bucket['saving'] += row.saving or 0
        labels.append(row.date.date().isoformat())
        lpg_prices.append(round(row.price or 0, 2))
        benz_prices.append(round(row.benz_price or 0, 2))
        point = row.consump or 0
        if not row.mileage or point <= 0 or point > 30:
            consump.append(None)
        else:
            consump.append(round(point, 2))
        running_saving += row.saving or 0
        saving_total.append(round(running_saving, 2))

    recent = []
    for row in reversed(rows[-18:]):
        recent.append({
            'date': row.date.date().isoformat(),
            'price': round(row.price or 0, 2),
            'volume': round(row.volume or 0, 2),
            'cost': round(row.cost or 0, 2),
            'consump': round(row.consump or 0, 2) if row.mileage else None,
            'saving': round(row.saving or 0, 2),
            'mileage': round(row.mileage or 0, 1),
        })

    return {
        'car': username,
        'kpis': {
            'saving': total_saving,
            'cost': total_cost,
            'volume': total_volume,
            'mileage': total_mileage,
            'consump': avg_consump,
            'cost_per_km': cost_per_km,
            'days': (datetime.date.today() - oldest.date.date()).days,
            'maintenance': newest.maintenance or 0,
            'lpg_maintenance': newest.lpg_maintenance or 0,
            'fills': count,
            'last_price': round(newest.price or 0, 2),
            'last_benz': round(newest.benz_price or 0, 2),
            'share': share,
            'from': oldest.date.date().isoformat(),
            'to': newest.date.date().isoformat(),
            'avg_price': round(total_cost / total_volume, 2) if total_volume else 0,
        },
        'series': {
            'labels': labels,
            'lpg': lpg_prices,
            'benz': benz_prices,
            'consump': consump,
            'saving': saving_total,
        },
        'months': {
            'labels': list(months.keys()),
            'mileage': [round(item['mileage'], 1) for item in months.values()],
            'cost': [round(item['cost'], 2) for item in months.values()],
            'saving': [round(item['saving'], 2) for item in months.values()],
        },
        'recent': recent,
    }


def lpg_dashboard(request):
    """Закрытый дашборд заправок. Доступ только по секретному пути."""
    usernames = list(
        Lpg.objects.order_by().values_list('car_id', flat=True).distinct()
    )
    preferred = [name for name in ('faa', 'Patriot') if name in usernames]
    rest = sorted(name for name in usernames if name not in preferred)
    cars = [_dashboard_for_car(name) for name in preferred + rest]
    response = render(request, 'lpg/dashboard.html', {'cars': cars})
    response['X-Robots-Tag'] = 'noindex, nofollow, noarchive, nosnippet'
    response['Referrer-Policy'] = 'no-referrer'
    response['Cache-Control'] = 'private, no-store'
    return response
