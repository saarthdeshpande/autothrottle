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

# Request mix and names follow the parent project's TeaStore workload
# (cola/locustfiles/ts_cola.py).
BASE = '/tools.descartes.teastore.webui'
CATEGORY_IDS = list(range(2, 8))   # 6 tea categories
PRODUCT_IDS = list(range(7, 43))   # ~36 products

mean_iat = 1  # seconds

request_log_file = open('request.log', 'a')


class TeaStoreUser(FastHttpUser):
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

    def on_start(self):
        self.client.get(f'{BASE}/', name='index', context={'type': 'index'})
        self.client.post(f'{BASE}/loginAction', data={'username': 'user1', 'password': 'password'},
            name='login', context={'type': 'login'})

    @task(10)
    def index(self):
        self.client.get(f'{BASE}/', name='index', context={'type': 'index'})

    @task(30)
    def browse_category(self):
        self.client.get(f'{BASE}/category?category={random.choice(CATEGORY_IDS)}&page=1',
            name='browseCategory', context={'type': 'browseCategory'})

    @task(20)
    def view_product(self):
        self.client.get(f'{BASE}/product?id={random.choice(PRODUCT_IDS)}',
            name='viewProduct', context={'type': 'viewProduct'})

    @task(30)
    def add_to_cart(self):
        self.client.post(f'{BASE}/cartAction?productid={random.choice(PRODUCT_IDS)}&addToCart=Add+to+Cart',
            name='addToCart', context={'type': 'addToCart'})

    @task(20)
    def view_cart(self):
        self.client.get(f'{BASE}/cart', name='viewCart', context={'type': 'viewCart'})

    @task(10)
    def checkout(self):
        self.client.post(f'{BASE}/cartAction', data={'checkout': 'Proceed to Checkout'},
            name='checkout', context={'type': 'checkout'})
        self.client.post(f'{BASE}/cartAction', data={'confirm': 'Confirm'},
            name='checkout_confirm', context={'type': 'checkout_confirm'})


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
