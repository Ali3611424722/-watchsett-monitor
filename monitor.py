import json, re, os, asyncio
from datetime import datetime, timezone
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).parent
CONFIG = json.loads((ROOT / 'products.json').read_text(encoding='utf-8'))
OUT = ROOT / 'docs' / 'results.json'

def clean_num(s):
    if not s: return None
    s = s.translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٬٫', '0123456789,.'))
    m = re.search(r'[0-9][0-9,\.]*', s.replace('٬',''))
    return m.group(0).replace(',', '') if m else None

async def main():
    results = []
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(locale='fa-IR')
        for product in CONFIG.get('products', []):
            base = {k: product.get(k) for k in ('supplier','category','name','url')}
            try:
                await page.goto(product['url'], wait_until='domcontentloaded', timeout=60000)
                await page.wait_for_timeout(2500)
                selects = page.locator('form.variations_form select[name^="attribute_"]')
                count = await selects.count()
                if count == 0:
                    body = await page.locator('body').inner_text()
                    results.append({**base, 'color':'(بدون گزینه رنگ)', 'status':'نامشخص', 'quantity':None, 'price':clean_num(await page.locator('.summary .price').first.inner_text() if await page.locator('.summary .price').count() else ''), 'checked_at':datetime.now(timezone.utc).isoformat(), 'note':'گزینه متغیر در صفحه پیدا نشد'})
                    continue
                # Most supplied products have one color attribute. For multiple attributes, test each available combination sequentially.
                options = await selects.nth(0).locator('option').all()
                labels = []
                for opt in options:
                    val = await opt.get_attribute('value')
                    label = (await opt.inner_text()).strip()
                    if val and label and 'انتخاب' not in label:
                        labels.append((val,label))
                wanted = product.get('colors') or [x[1] for x in labels]
                for wanted_color in wanted:
                    match = None
                    for val,label in labels:
                        if wanted_color.strip() == label or wanted_color.strip() in label or label in wanted_color.strip():
                            match = (val,label); break
                    if not match:
                        results.append({**base, 'color':wanted_color, 'status':'گزینه رنگ پیدا نشد', 'quantity':None, 'price':None, 'checked_at':datetime.now(timezone.utc).isoformat()})
                        continue
                    await selects.nth(0).select_option(match[0])
                    await page.wait_for_timeout(1800)
                    variation = page.locator('.woocommerce-variation, .single_variation').first
                    text = ''
                    try: text = await variation.inner_text(timeout=4000)
                    except: pass
                    avail = page.locator('.woocommerce-variation-availability, .stock').first
                    try: stock_text = await avail.inner_text(timeout=1500)
                    except: stock_text = ''
                    combined = (text + ' ' + stock_text).strip()
                    low = combined.lower()
                    if any(x in low for x in ['در انبار موجود نیست','ناموجود','out of stock','اتمام موجودی']):
                        status, qty = 'ناموجود', 0
                    elif any(x in low for x in ['موجود','in stock','عدد']):
                        status = 'موجود'
                        q = re.search(r'([0-9۰-۹]+)\s*عدد', combined)
                        qty = int(clean_num(q.group(1))) if q else None
                    else:
                        status, qty = 'نامشخص', None
                    price_text = ''
                    try: price_text = await page.locator('.woocommerce-variation-price .price, .single_variation .price, .summary .price').first.inner_text(timeout=2000)
                    except: pass
                    results.append({**base, 'color':match[1], 'status':status, 'quantity':qty, 'price':clean_num(price_text), 'price_text':price_text.strip(), 'stock_text':combined, 'checked_at':datetime.now(timezone.utc).isoformat()})
            except Exception as e:
                results.append({**base, 'color':'(خطا)', 'status':'خطا در بررسی', 'quantity':None, 'price':None, 'error':str(e)[:500], 'checked_at':datetime.now(timezone.utc).isoformat()})
        await browser.close()
    OUT.parent.mkdir(exist_ok=True)
    old = {}
    if OUT.exists():
        try: old = json.loads(OUT.read_text(encoding='utf-8'))
        except: pass
    previous = {(x.get('url'),x.get('color')):x for x in old.get('items',[])}
    for item in results:
        prev = previous.get((item.get('url'),item.get('color')))
        if prev:
            item['previous_status'] = prev.get('status')
            item['previous_quantity'] = prev.get('quantity')
            item['previous_price'] = prev.get('price')
            item['changed'] = any(item.get(k) != prev.get(k) for k in ('status','quantity','price'))
        else: item['changed'] = False
    OUT.write_text(json.dumps({'updated_at':datetime.now(timezone.utc).isoformat(),'items':results}, ensure_ascii=False, indent=2), encoding='utf-8')

if __name__ == '__main__': asyncio.run(main())
