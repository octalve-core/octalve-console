"""Live registrar procurement readback (no chargeable operations).

Official contracts: https://docs.spaceship.dev/ (v1 TLD prices),
https://www.dynadot.com/domain/api-commands (stable API3 tld_price/balance).
Do not use Dynadot's beta REST mutation contract in production. Never treat a
catalogue price as availability, ownership or payment evidence.
"""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, InvalidOperation
import re
import time

import requests
from django.views.decorators.debug import sensitive_variables
from .connection_verification import ProviderReadbackFailed

ADAPTERS = frozenset(('spaceship', 'dynadot'))
SPACESHIP = 'https://spaceship.dev/api/v1'
DYNADOT = 'https://api.dynadot.com/api3.json'
MAX_RESPONSE = 2_000_000
TLD = re.compile(r'\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?){0,2}')
CURRENCY = re.compile(r'[A-Z]{3}')


def _currency(value):
    if not isinstance(value, str) or not CURRENCY.fullmatch(value):
        raise ProviderReadbackFailed()
    return value


def _decimal(value, *, zero=False):
    if not isinstance(value, str) or not re.fullmatch(r'\d{1,14}(?:\.\d{1,8})?', value):
        raise ProviderReadbackFailed()
    amount = Decimal(value)
    if amount < 0 or (not zero and amount == 0):
        raise ProviderReadbackFailed()
    return amount


def _extension(value):
    if not isinstance(value, str):
        raise ProviderReadbackFailed()
    value = '.' + value.lower().lstrip('.')
    if len(value) > 50 or not TLD.fullmatch(value):
        raise ProviderReadbackFailed()
    return value


@sensitive_variables('credentials', 'headers', 'params', 'response', 'session', 'raw')
def _get(adapter, credentials, path, params=None, *, session_factory=None):
    """No arbitrary URL, redirects, retries, proxies or vendor exception text.

    Dynadot API3 explicitly requires the key in the query; suppress request
    exceptions and never emit the URL. All calls are read-only fixed commands.
    """
    if adapter == 'spaceship':
        if path != '/tlds/pricing' and not re.fullmatch(r'/tlds/[a-z0-9.-]{1,49}/pricing', path):
            raise ProviderReadbackFailed()
        url = SPACESHIP + path
        headers = {'X-API-Key': credentials['api_key'], 'X-API-Secret': credentials['api_secret']}
    elif adapter == 'dynadot' and path in ('tld_price', 'get_account_balance'):
        url = DYNADOT
        headers = {}
        params = {**(params or {}), 'key': credentials['api_key'], 'command': path}
    else:
        raise ProviderReadbackFailed()
    headers['Accept'] = 'application/json'
    session = (session_factory or requests.Session)()
    session.trust_env = False
    session.headers.clear()
    try:
        with session.get(url, params=params, headers=headers, timeout=(3, 8), verify=True,
                         allow_redirects=False, stream=True) as response:
            if response.status_code != 200:
                raise ProviderReadbackFailed()
            length = response.headers.get('Content-Length', '')
            if length and (not str(length).isdigit() or int(length) > MAX_RESPONSE):
                raise ProviderReadbackFailed()
            raw = bytearray()
            for chunk in response.iter_content(8192):
                raw.extend(chunk)
                if len(raw) > MAX_RESPONSE:
                    raise ProviderReadbackFailed()
            import json
            obj = json.loads(raw)
            if not isinstance(obj, dict):
                raise ProviderReadbackFailed()
            return obj
    except (requests.RequestException, ValueError, TypeError, KeyError, UnicodeError):
        raise ProviderReadbackFailed() from None
    finally:
        session.close()


def _spaceship_price(item):
    """Use regular prices, not finite account promotions, for durable costs."""
    prices = item['prices']
    result, currencies = {}, set()
    for wire, op in (('register', 'registration'), ('renew', 'renewal'), ('transfer', 'transfer')):
        terms = prices.get(wire, [])
        if not isinstance(terms, list):
            raise ProviderReadbackFailed()
        annual = [x for x in terms if x.get('period') == {'value': 1, 'unit': 'y'}]
        if len(annual) > 1:
            raise ProviderReadbackFailed()
        if annual:
            amount = annual[0]['priceInDefaultCurrency']['regularPrice']
            currencies.add(_currency(amount['currency']))
            value = _decimal(amount['amount'], zero=op=='transfer')
            if value > 0:
                result[op + '_cost'] = str(value)
    if not {'registration_cost', 'renewal_cost'} <= result.keys() or len(currencies) != 1:
        raise ProviderReadbackFailed()
    return {'currency': currencies.pop(), **result}


def _dynadot_envelope(data, name):
    result = data[name]
    if (not isinstance(result, dict) or type(result.get('ResponseCode')) not in (int, str) or result.get('ResponseCode') not in (0, '0')
            or result.get('Status') != 'success'):
        raise ProviderReadbackFailed()
    return result


def _dynadot_inventory(data):
    envelope = _dynadot_envelope(data, 'TldPriceResponse')
    currency = _currency(envelope['Currency'])
    items = envelope['TldPrice']
    if not isinstance(items, list) or len(items) > 2000:
        raise ProviderReadbackFailed()
    result, seen = {}, set()
    for item in items:
        try:
            tld = _extension(item['Tld'])
        except ProviderReadbackFailed:
            continue
        if tld in seen:
            raise ProviderReadbackFailed()
        seen.add(tld)
        # API3 returns one price, not a reliable separate regular-price field
        # for sales. Skip promotional TLDs rather than understate landed cost.
        if str(item.get('OnSale', '')).lower() not in ('no', 'false', '0'):
            continue
        price = item['Price']
        if price.get('Unit') != '(Price/1 year)' or item.get('minDuration') not in (1, '1'):
            continue
        try:
            costs = {op+'_cost': str(_decimal(price[key], zero=op=='transfer'))
                     for key,op in (('Register','registration'),('Renew','renewal'),('Transfer','transfer'))
                     if key in price and price[key] not in ('', '-', None)}
            if costs.get('transfer_cost') is not None and Decimal(costs['transfer_cost']) == 0:
                del costs['transfer_cost']
            if {'registration_cost','renewal_cost'} <= costs.keys():
                result[tld] = {'currency': currency, **costs}
        except ProviderReadbackFailed:
            continue
    return result


@sensitive_variables('credentials')
def price_inventory(adapter, credentials, tld=None, *, session_factory=None, exclude=()):
    """Import standard one-year costs from live account inventory.

    Currently supported sale currency is the existing NGN commerce authority.
    Multi-year totals are not inferred from provider unit pricing.
    """
    try:
        if tld is not None and _extension(tld) != tld:
            raise ProviderReadbackFailed()
        if adapter == 'dynadot':
            # API3 documents these pagination parameters. Keep the complete response bounded.
            data = _get(adapter, credentials, 'tld_price', {'count_per_page': 2000, 'page_index': 1}, session_factory=session_factory)
            result = _dynadot_inventory(data)
            return result[tld] if tld else {k:v for k,v in result.items() if k not in exclude}
        if adapter != 'spaceship':
            raise ProviderReadbackFailed()
        if tld:
            data = _get(adapter, credentials, '/tlds/'+tld[1:]+'/pricing', session_factory=session_factory)
            if _extension(data['tld']) != tld:
                raise ProviderReadbackFailed()
            return _spaceship_price(data)
        result, seen = {}, set()
        def read_page(offset):
            return _get(adapter, credentials, '/tlds/pricing', {'take':25,'skip':offset},
                        session_factory=session_factory)
        def consume(page, offset, total):
            items = page['items']
            if (type(page['total']) is not int or page['total'] != total
                    or not isinstance(items, list) or len(items) != min(25, max(0,total-offset))):
                raise ProviderReadbackFailed()
            for item in items:
                try:
                    tld_key = _extension(item['tld'])
                except ProviderReadbackFailed:
                    continue
                if tld_key in seen:
                    raise ProviderReadbackFailed()
                seen.add(tld_key)
                if tld_key in exclude or 'errorCode' in item:
                    continue
                try:
                    result[tld_key] = _spaceship_price(item)
                except ProviderReadbackFailed:
                    continue
        started = time.monotonic()
        first = read_page(0)
        total = first['total']
        if type(total) is not int or not 0 <= total <= 2000:
            raise ProviderReadbackFailed()
        consume(first, 0, total)
        offsets = list(range(25,total,25))
        # At most 20 requests per burst, below the documented 25/5s limit.
        # Five concurrent fixed-origin reads avoid one request per extension.
        with ThreadPoolExecutor(max_workers=5) as pool:
            for i in range(0,len(offsets),19):
                if i:
                    time.sleep(max(0,5-(time.monotonic()-window_started)))
                if time.monotonic()-started >= 14:
                    raise ProviderReadbackFailed()
                window_started = time.monotonic()
                window = offsets[i:i+19]
                for offset, page in zip(window,pool.map(read_page,window)):
                    consume(page,offset,total)
        return result
    except (KeyError, TypeError, AttributeError, ValueError, InvalidOperation):
        raise ProviderReadbackFailed() from None


@sensitive_variables('credentials')
def dynadot_balances(credentials, *, session_factory=None):
    try:
        response = _dynadot_envelope(_get('dynadot', credentials, 'get_account_balance',
                                         session_factory=session_factory), 'GetAccountBalanceResponse')
        balances = response['BalanceList']
        if not isinstance(balances, list) or not 1 <= len(balances) <= 50:
            raise ProviderReadbackFailed()
        output = {}
        for row in balances:
            currency = _currency(row['Currency'])
            if currency in output:
                raise ProviderReadbackFailed()
            output[currency] = str(_decimal(row['Amount'], zero=True))
        return output
    except (KeyError, TypeError, AttributeError, ValueError, InvalidOperation):
        raise ProviderReadbackFailed() from None


@sensitive_variables('credentials')
def verify_access(adapter, credentials, environment, *, session_factory=None):
    if environment != 'live':
        raise ProviderReadbackFailed()
    if adapter == 'spaceship':
        price_inventory(adapter, credentials, '.com', session_factory=session_factory)
        # There is no documented wallet balance endpoint; unknown is not zero.
        return {'authenticated': True, 'read_only': True, 'balance_supported': False, 'registration_enabled': False}
    if adapter == 'dynadot':
        balances = dynadot_balances(credentials, session_factory=session_factory)
        return {'authenticated': True, 'read_only': True, 'balance_supported': True,
                'balances': balances, 'registration_enabled': False}
    raise ProviderReadbackFailed()
