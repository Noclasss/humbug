"""Re-collect real UK prices + pictures and rebuild the ITEMS list in index.html.

Run from the repo root: python3 tools/refresh.py. It only reads public listing pages.
It writes nothing if too few items come back (shop blocked us, layout changed, wrong currency).
"""
import datetime, html, json, os, random, re, subprocess, sys, tempfile, urllib.parse

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
JAR = tempfile.NamedTemporaryFile(delete=False).name


def get(url, cookies=""):
    cmd = ["curl", "-sL", "-m", "30", "-A", UA, "-H", "Accept-Language: en-GB", "-b", JAR, "-c", JAR, url]
    if cookies: cmd[-1:-1] = ["-H", "Cookie: " + cookies]
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def john_lewis(queries):
    out = []
    for q in queries:
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',
                      get("https://www.johnlewis.com/search?search-term=" + urllib.parse.quote(q)), re.S)
        if not m: print("JL no data:", q, file=sys.stderr); continue
        for p in json.loads(m.group(1))['props']['pageProps']['productListingData']['products']:
            v = p.get('variantPriceRange', {}).get('value', {})
            if p.get('type') != 'product' or not v.get('min') or not p.get('image'): continue
            out.append(dict(brand=p.get('brand') or '', name=p['title'], price=float(v['min']),
                            img='https:' + p['image'].rstrip('?') + '?wid=500',
                            url='https://www.johnlewis.com' + p['url'], shop='John Lewis'))
    return out


def shopify(host, shop, queries):
    gb = "localization=GB; cart_currency=GBP"
    try: cur = json.loads(get(f"https://{host}/cart.js", gb)).get('currency')
    except ValueError: cur = None
    if cur != 'GBP': print(f"{shop}: currency {cur}, skipped", file=sys.stderr); return []
    out = []
    for q in queries:
        u = f"https://{host}/search/suggest.json?q={urllib.parse.quote(q)}&resources%5Btype%5D=product&resources%5Blimit%5D=10"
        try: ps = json.loads(get(u, gb))['resources']['results']['products']
        except (ValueError, KeyError): print(shop, "no data:", q, file=sys.stderr); continue
        for p in ps:
            if not p.get('available') or not p.get('image'): continue
            out.append(dict(brand=p.get('vendor') or '', name=p['title'], price=float(p['price']),
                            img=p['image'].split('?')[0] + '?width=500',
                            url=f"https://{host}" + p['url'].split('?')[0], shop=shop))
    return out


def tu(queries):
    out = []
    for q in queries:
        h = get("https://www.tu.co.uk/search?q=" + urllib.parse.quote(q))
        for m in re.finditer(r'<a href="/product/(tuc\d+)"[^>]*><img alt="([^"]+)"[^>]*src="([^"]+)"', h):
            card = re.sub(r'<[^>]+>', ' ', h[m.end():h.find('<a href="/product/', m.end())])
            pm = re.search(r'(?<!Save)\s£(\d+(?:\.\d\d)?)', re.sub(r'\s+', ' ', card))  # skip "Save £x"
            if not pm: continue
            name = html.unescape(m.group(2)).strip()
            caps = re.match(r"([A-Z][A-Z&' ]*[A-Z])\s+(?=[A-Z0-9][a-z])", name)  # "MONSOON London ..." sold via Tu
            brand = caps.group(1).title() if caps else 'Tu'
            out.append(dict(brand=brand, name=name, price=float(pm.group(1)),
                            img=html.unescape(m.group(3)).split('?')[0] + '?w=540&h=732&fmt=webp',
                            url='https://www.tu.co.uk/product/' + m.group(1), shop="Tu at Sainsbury's"))
    return out


# Order matters: "Sweater Cat Socks" is socks, "Sweatshirt Pyjama Set" is pyjamas, "sweater with scarf" is a jumper.
CATS = [('socks', r'sock'), ('pyjamas', r'pyjama|pajama|onesie'), ('slippers', r'slipper'), ('gloves', r'glove|mitten'),
        ('jumper', r'jumper|sweater|sweatshirt|cardigan'), ('scarf', r'scarf|snood'), ('hat', r'\bhat\b|beanie|bobble|earmuff')]
BAD = re.compile(r"kid|baby|girl|boy|toddler|child|infant|sleepsuit|jojo maman|years|sunglass|dog|craft|bag|mail|blouse|"
                 r"balaclava|sneaker|gift box|gift set|advent|trainer|tights|tutu|puppet|ballerina|self scarf", re.I)
FEST = re.compile(r'christmas|xmas|fair ?isle|reindeer|santa|snow|festive|holiday|elf|penguin|gingerbread|cashmere|nordic|pom', re.I)
BANDS = [0, 15, 50, 150, 400, float('inf')]


def tidy(x):
    b, n = x['brand'].strip(), x['name'].strip()
    b = {'Polo Ralph Lauren': 'Ralph Lauren', 'Moncler Grenoble': 'Moncler'}.get(b, b)
    n = re.sub(r'^(Polo |Lauren )?' + re.escape(b) + r"('s)?\s+", '', n, flags=re.I)
    n = re.sub(r'^Brand Threads?\s+', '', n)
    if x['shop'] == 'John Lewis' and ',' in n: n = n.rsplit(',', 1)[0]  # drop ", Colour"
    n = re.sub(r'\s+', ' ', n).strip()
    return b, n[:1].upper() + n[1:]


def curate(raw):
    seen, pool = set(), []
    for x in raw:
        cat = next((c for c, r in CATS if re.search(r, x['name'], re.I)), None)
        if not cat or x['url'] in seen or BAD.search(x['name']): continue
        seen.add(x['url']); x['cat'] = cat; pool.append(x)
    random.Random(7).shuffle(pool)
    pool.sort(key=lambda x: not FEST.search(x['name']))  # festive first
    picked, per_brand, dupes = {}, {}, set()
    for x in pool:
        band = next(i for i in range(5) if BANDS[i] <= x['price'] < BANDS[i + 1])
        b, n = tidy(x)
        key, bk, dk = (x['cat'], band), (x['cat'], b), (x['cat'], b, x['price'])
        if len(picked.setdefault(key, [])) >= 3 or per_brand.get(bk, 0) >= 2 or dk in dupes: continue
        picked[key].append([b, n, x['price'], x['img'], x['url'], x['shop'], x['cat']])
        per_brand[bk] = per_brand.get(bk, 0) + 1; dupes.add(dk)
    return [i for k in sorted(picked) for i in picked[k]]


def main():
    raw = (john_lewis(["christmas jumper", "mens christmas jumper", "santa hat", "beanie hat", "cashmere scarf", "leather gloves",
                       "slippers", "christmas pyjamas", "christmas socks", "moncler", "barbour", "ralph lauren jumper", "ugg slippers",
                       "mulberry scarf", "hugo boss"])
           + shopify("brownsfashion.com", "Browns", ["moncler beanie", "gucci scarf", "prada beanie", "loewe scarf", "burberry scarf",
                     "canada goose hat", "acne studios scarf", "gucci gloves", "balenciaga beanie", "christmas jumper", "cashmere jumper",
                     "slippers", "gucci slippers", "socks", "moncler gloves"])
           + shopify("www.oipolloi.com", "Oi Polloi", ["beanie", "scarf", "gloves", "jumper", "socks"])
           + tu(["christmas jumper", "santa hat", "christmas hat", "beanie", "scarf", "gloves", "christmas pyjamas",
                 "christmas socks", "slippers"]))
    items = curate(raw)
    counts = {c: sum(i[6] == c for i in items) for c, _ in CATS}
    print(len(raw), "raw ->", len(items), "items", counts, file=sys.stderr)
    if len(items) < 60 or min(counts.values()) < 6:
        sys.exit("Too few items; leaving index.html alone.")
    path = os.path.join(os.path.dirname(__file__), '..', 'index.html')
    page = open(path).read()
    js = 'const ITEMS = [\n' + ',\n'.join(json.dumps(i, ensure_ascii=True) for i in items) + '\n];'
    page = re.sub(r'const ITEMS = \[\n.*?\n\];', lambda _: js, page, count=1, flags=re.S)
    page = re.sub(r'checked \d{1,2} \w{3} \d{4}', 'checked ' + datetime.date.today().strftime('%-d %b %Y'), page, count=1)
    open(path, 'w').write(page)


if __name__ == '__main__':
    main()
