#!/bin/sh
# Обновляет цену АИ-95 с хоста: у контейнера нет IPv6, а по IPv4 сайт отвечает 403.
set -eu
cd "$1"
curl -6 -fsS -A 'Mozilla/5.0' --max-time 20 -o /tmp/azs39601.html https://fuelprice.ru/azs39601
python3 -c 'import re, json
html = open("/tmp/azs39601.html", encoding="utf-8", errors="ignore").read()
match = re.search(r"product_name[^>]*>\s*Аи-95\s*</span>\s*<span[^>]*>\s*([0-9]+[.,][0-9]+)\s*</span>.*?<small[^>]*>\s*(\d{4}-\d{2}-\d{2})", html, re.S)
if not match:
    raise SystemExit("price not found")
payload = {"price": match.group(1).replace(",", "."), "date": match.group(2)}
open("/tmp/benz_price.json", "w").write(json.dumps(payload))
print(payload)'
cid=$(docker-compose ps -q web)
docker cp /tmp/benz_price.json "$cid":/app/media/benz_price.json
