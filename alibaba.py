"""Runs an app's own locustfile.py (byte-identical to the parent project's) under Autothrottle.

<app>/locustfile.py replays <app>/alibaba_workload/*.csv itself, so the RPS values in rps.txt are ignored:
only its length (seconds) is used, as the run time. User counts match the parent project's data_collector.py."""
import glob
import importlib.util
import json
import time
from pathlib import Path
from types import SimpleNamespace

import locust.stats
from locust import LoadTestShape, events

locust.stats.CONSOLE_STATS_INTERVAL_SEC = 600
locust.stats.HISTORY_STATS_INTERVAL_SEC = 60
locust.stats.CSV_STATS_INTERVAL_SEC = 60
locust.stats.CSV_STATS_FLUSH_INTERVAL_SEC = 60
locust.stats.CURRENT_RESPONSE_TIME_PERCENTILE_WINDOW = 60
locust.stats.PERCENTILES_TO_REPORT = [0.50, 0.80, 0.90, 0.95, 0.98, 0.99, 0.995, 0.999, 1.0]

USERS = {"online-boutique": (100, 1), "social-network": (1000, 100), "teastore": (100, 1)}  # app: (users, spawn rate)
OB_TYPES = {("GET", "/"): "index", ("POST", "/setCurrency"): "setCurrency", ("POST", "/cart"): "addToCart",
            ("GET", "/cart"): "viewCart", ("POST", "/cart/checkout"): "checkout"}


def request_type(method, name):
    if name.startswith("/product/"):
        return "browseProduct"
    return OB_TYPES.get((method, name), name)  # SN and TS already name requests by type


request_log_file = open("request.log", "a")


@events.request.add_listener
def on_request(name, response_time, **kwargs):
    request_log_file.write(json.dumps({
        "time": time.perf_counter(),
        "latency": response_time / 1e3,
        "context": {"type": request_type(kwargs["request_type"], name)},
    }) + "\n")


def load(app):
    """The app's locustfile contents plus a load shape, for the locust entry file's globals()."""
    here = Path(__file__).resolve().parent / app
    spec = importlib.util.spec_from_file_location("app_locustfile", str(here / "locustfile.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.glob = SimpleNamespace(glob=lambda pattern: glob.glob(str(here / pattern)))  # this app's CSVs, from any cwd
    module.periodic_rps_writer = lambda: None  # the parent project's logging; would write into our rps.txt

    seconds = len(Path("rps.txt").read_text().splitlines())

    class AlibabaShape(LoadTestShape):
        def tick(self):
            return USERS[app] if self.get_run_time() < seconds else None

    return dict(vars(module), AlibabaShape=AlibabaShape)
