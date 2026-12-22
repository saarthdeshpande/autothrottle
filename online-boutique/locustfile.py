from locust import FastHttpUser, LoadTestShape, task, events
import locust.stats
import random
import logging
import time
import json
from pathlib import Path

locust.stats.CONSOLE_STATS_INTERVAL_SEC = 600
locust.stats.HISTORY_STATS_INTERVAL_SEC = 60
locust.stats.CSV_STATS_INTERVAL_SEC = 60
locust.stats.CSV_STATS_FLUSH_INTERVAL_SEC = 60
locust.stats.CURRENT_RESPONSE_TIME_PERCENTILE_WINDOW = 60
locust.stats.PERCENTILES_TO_REPORT = [0.50, 0.80, 0.90, 0.95, 0.98, 0.99, 0.995, 0.999, 1.0]

random.seed(time.time())
logging.basicConfig(level=logging.INFO)

# Request mix and names follow the parent project's Online Boutique workload
# (cola/locustfiles/ob_cola.py); products are the v0.10.3 catalog.
PRODUCT_IDS = [
    'OLJCESPC7Z', '66VCHSJNUP', '1YMWWN1N4O', 'L9ECAV7KIM',
    '2ZYFJ3GM2N', '0PUK6V6EV0', 'LS4PSXUNUM', '9SIQT8TOJO',
    '6E92ZMYYFZ',
]
CURRENCIES = ['USD', 'EUR', 'GBP', 'CAD', 'JPY']

mean_iat = 1  # seconds

request_log_file = open('request.log', 'a')


class OnlineBoutiqueUser(FastHttpUser):
    # return wait time in second
    def wait_time(self):
        global mean_iat
        return random.expovariate(lambd=1/mean_iat)

    @events.request.add_listener
    def on_request(response_time, context, **kwargs):
        request_log_file.write(json.dumps({
            'time': time.perf_counter(),
            'latency': response_time / 1e3,
            'context': context,
        }) + '\n')

    @task(15)
    def index(self):
        self.client.get('/', name='index', context={'type': 'index'})

    @task(10)
    def set_currency(self):
        self.client.post('/setCurrency', data={'currency_code': random.choice(CURRENCIES)},
            name='setCurrency', context={'type': 'setCurrency'})

    @task(30)
    def browse_product(self):
        self.client.get('/product/' + random.choice(PRODUCT_IDS), name='browseProduct',
            context={'type': 'browseProduct'})

    @task(20)
    def add_to_cart(self):
        self.client.post('/cart', data={'product_id': random.choice(PRODUCT_IDS), 'quantity': 1},
            name='addToCart', context={'type': 'addToCart'})

    @task(8)
    def view_cart(self):
        self.client.get('/cart', name='viewCart', context={'type': 'viewCart'})

    @task(4)
    def checkout(self):
        self.client.post('/cart/checkout', data={
            'email': 'someone@example.com',
            'street_address': '1600 Amphitheatre Parkway',
            'zip_code': '94043',
            'city': 'Mountain View',
            'state': 'CA',
            'country': 'US',
            'credit_card_number': '4432801561520454',
            'credit_card_expiration_month': '1',
            'credit_card_expiration_year': '2030',
            'credit_card_cvv': '672',
        }, name='checkout', context={'type': 'checkout'})


RPS = list(map(int, Path('rps.txt').read_text().splitlines()))


class CustomShape(LoadTestShape):
    time_limit = len(RPS)
    spawn_rate = 100

    def tick(self):
        run_time = self.get_run_time()
        if run_time < self.time_limit:
            user_count = RPS[int(run_time)]
            return (user_count, self.spawn_rate)
        return None
