#!/usr/bin/python
#
# Copyright 2018 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import glob
import math
import os
import random
import threading
from collections import defaultdict

from locust import FastHttpUser, TaskSet, between, events, task
from faker import Faker
import csv
import datetime
import json
import logging
import socket
import time

logging.basicConfig(level=logging.ERROR)

locust_environment = None
service_files_dir = None
real_time = False
last_record_time = time.time()

# --- RPS replay globals ---
rps_schedules = {}        # endpoint -> list of rps values (per 15s bucket)
replay_interval = 15.0    # seconds per CSV row
SCALE_FACTOR = 0.03

@events.init_command_line_parser.add_listener
def _(parser):
    parser.add_argument("-d", "--dir", type=str, default="../../release/cpu_memory_", help="Directory containing *service.txt files")
    parser.add_argument("--realtime", action="store_true")

@events.test_start.add_listener
def _(environment, **kwargs):
    print(f"Service files directory: {service_files_dir}")
    print(f"Realtime: {real_time}")

send_every = 0 # seconds
start_time = None

def send_dict_via_socket(dictionary, host='localhost', port=8001):
    # Create a socket object
    global start_time
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if len(dictionary) == 42: # all endpoints
        try:
            if start_time is None:
                start_time = time.time()
            elif time.time() >= start_time + send_every:
                start_time = time.time()
                # Connect to the server
                client.connect((host, port))

                # Convert dictionary to JSON string and encode to bytes
                json_data = json.dumps(dictionary).encode('utf-8')

                # Send the data
                client.send(json_data)

                # Receive acknowledgment
                response = client.recv(1024).decode('utf-8')
                print(f"Server response: {response}")
        except ConnectionRefusedError as cre:
            logging.info(cre)
        finally:
            # Close the socket
            client.close()

def record_rps():
    global locust_environment, last_record_time, service_files_dir, real_time
    if locust_environment:
        service_files = glob.glob(f"{service_files_dir}/*service.txt")
        stats = locust_environment.runner.stats
        filename = "rps.txt"
        if real_time is True:
            filename = "rt_rps.txt"
            real_time_stats = {
                key: value
                for endpoint, data in stats.entries.items()
                for key, value in [
                    (f"{endpoint}_rps", data.current_rps),
                    (f"{endpoint}_p95", data.get_response_time_percentile(0.95)),
                    (f"{endpoint}_p99", data.get_response_time_percentile(0.99))
                ]
            }
            # with request_lock:
            #     for endpoint, latencies in request_latencies.items():
            #         for latency in latencies:
            #             real_time_stats[f"{endpoint}_latency"] = latency
            #
            #     # Clear the stored latencies after processing
            #     request_latencies.clear()
            # current_endpoint = (request_type, name)  # Format to match Locust's endpoint format
            # real_time_stats[f"{current_endpoint}_latency"] = response_time
            send_dict_via_socket(real_time_stats)
            # also write rps
            total_rps = stats.total.current_rps
        with open(f"{service_files_dir}/{filename}", "a") as rps_output_file:
            # rps_output_file.write(f"total_rps: {total_rps};")
            for endpoint, data in stats.entries.items():
                rps = data.current_rps
                p95 = data.get_response_time_percentile(0.95)
                p99 = data.get_response_time_percentile(0.99)
                rps_output_file.write(f"{endpoint}_rps: {rps};")
                rps_output_file.write(f"{endpoint}_p95: {p95};")
                rps_output_file.write(f"{endpoint}_p99: {p99};")
                # with request_lock:
                #     for endpoint, latencies in request_latencies.items():
                #         for latency in latencies:
                #             rps_output_file.write(f"{endpoint}_latency: {latency};")
                #
                #     # Clear the stored latencies after processing
                #     request_latencies.clear()
                # current_endpoint = (request_type, name)  # Format to match Locust's endpoint format
                # rps_output_file.write(f"{current_endpoint}_latency: {response_time};")
            rps_output_file.write(f"\n")
            rps_output_file.close()
        # if len(service_files) > 0:
        #     if os.path.getsize(service_files[0]) > 0:
        #         total_rps = stats.total.current_rps
        #         if total_rps >= 1.0:
        #             with open(f"{service_files_dir}/rps.txt", "a") as rps_output_file:
        #                 rps_output_file.write(f"total_rps: {total_rps};")
        #                 for endpoint, data in stats.entries.items():
        #                     rps = data.current_rps
        #                     p95 = data.get_response_time_percentile(0.95)
        #                     p99 = data.get_response_time_percentile(0.99)
        #                     rps_output_file.write(f"{endpoint}_rps: {rps};")
        #                     rps_output_file.write(f"{endpoint}_p95: {p95};")
        #                     rps_output_file.write(f"{endpoint}_p99: {p99};")
        #                     # with request_lock:
        #                     #     for endpoint, latencies in request_latencies.items():
        #                     #         for latency in latencies:
        #                     #             rps_output_file.write(f"{endpoint}_latency: {latency};")
        #                     #
        #                     #     # Clear the stored latencies after processing
        #                     #     request_latencies.clear()
        #                     # current_endpoint = (request_type, name)  # Format to match Locust's endpoint format
        #                     # rps_output_file.write(f"{current_endpoint}_latency: {response_time};")
        #                 rps_output_file.write(f"\n")

@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    global last_record_time, locust_environment, service_files_dir, real_time
    service_files_dir = environment.parsed_options.dir
    real_time = environment.parsed_options.realtime
    last_record_time = time.time()
    locust_environment = environment

    # TODO: comment out when using ratios
    t = threading.Thread(target=periodic_rps_writer, daemon=True)
    t.start()

request_latencies = defaultdict(list)
write_lock = threading.Lock()

# @events.request.add_listener
# def on_request(request_type, name, response_time, response_length, exception, **kwargs):
#     global last_record_time, request_latencies, collection_active, real_time
#
#     with write_lock:
#         current_time = time.time()
#         time_diff = current_time - last_record_time
#
#         # with request_lock:
#         #     # Check if 15 seconds have passed since last collection
#         #     if time_diff >= 14.5 or time_diff <= 0.5:
#         #         endpoint = (name, request_type)
#         #         if endpoint not in request_latencies.keys():
#         #             request_latencies[endpoint].append(response_time)
#         if time_diff >= 15:
#             record_rps()
#             last_record_time = current_time


fake = Faker()

products = [
    '0PUK6V6EV0',
    '1YMWWN1N4O',
    '2ZYFJ3GM2N',
    '66VCHSJNUP',
    '6E92ZMYYFZ',
    '9SIQT8TOJO',
    'L9ECAV7KIM',
    'LS4PSXUNUM',
    'OLJCESPC7Z']

def index(l):
    l.client.get("/")

def setCurrency(l):
    currencies = ['EUR', 'USD', 'JPY', 'CAD', 'GBP', 'TRY']
    l.client.post("/setCurrency",
        {'currency_code': random.choice(currencies)})

def browseProduct(l):
    # 100 times select one product; all others only once
    l.client.get("/product/" + random.choice(products))

def viewCart(l):
    l.client.get("/cart")

def addToCart(l):
    product = random.choice(products)
    l.client.get("/product/" + product)
    l.client.post("/cart", {
        'product_id': product,
        'quantity': random.randint(1,10)})

def empty_cart(l):
    l.client.post('/cart/empty')

def checkout(l):
    addToCart(l)
    current_year = datetime.datetime.now().year+1
    l.client.post("/cart/checkout", {
        'email': fake.email(),
        'street_address': fake.street_address(),
        'zip_code': fake.zipcode(),
        'city': fake.city(),
        'state': fake.state_abbr(),
        'country': fake.country(),
        'credit_card_number': fake.credit_card_number(card_type="visa"),
        'credit_card_expiration_month': random.randint(1, 12),
        'credit_card_expiration_year': random.randint(current_year, current_year + 70),
        'credit_card_cvv': f"{random.randint(100, 999)}",
    })

def logout(l):
    l.client.get('/logout')

def _call_endpoint(user_taskset, endpoint_name):
    # Call the existing functions you already defined
    if endpoint_name == "index":
        index(user_taskset)
    elif endpoint_name == "setCurrency":
        setCurrency(user_taskset)
    elif endpoint_name == "browseProduct":
        browseProduct(user_taskset)
    elif endpoint_name == "addToCart":
        addToCart(user_taskset)
    elif endpoint_name == "viewCart":
        viewCart(user_taskset)
    elif endpoint_name == "checkout":
        checkout(user_taskset)
    else:
        pass  # Unknown endpoint; ignore

import gevent
def _drive_endpoint(user_taskset, endpoint_name, series, t0):
    for i, rps in enumerate(series):
        lam = rps
        while time.time() - t0 < (i + 1) * replay_interval:
            u = random.random()
            if u == 0:  # Avoid log(0)
                u = 1e-9

            # Calculate the inter-arrival time using the exponential distribution
            inter_arrival_time = -math.log(u) / lam

            # Wait for the calculated time before sending the next request
            gevent.sleep(inter_arrival_time)

            if time.time() - t0 >= (i + 1) * replay_interval:
                break
            try:
                _call_endpoint(user_taskset, endpoint_name)
            except Exception as e:
                logging.info(e)

def replay_poisson(user_taskset):
    if not rps_schedules:
        return

    t0 = time.time()
    greens = []
    for endpoint, series in rps_schedules.items():
        if not series or all(r <= 0 for r in series):
            print(f"Endpoint {endpoint} has no valid schedule; skipping")
            continue
        g = gevent.spawn(_drive_endpoint, user_taskset, endpoint, series, t0)
        greens.append(g)

    gevent.joinall(greens)  # small cushion
    # hard stop any stragglers
    for g in greens:
        if not g.ready():
            g.kill()

def load_rps_files(dir_path):
    """
    Loads 5 CSV files (timestamp,rps) and maps them to endpoints.
    Expected file order is arbitrary; we map by sorted filename to these endpoints:
      0 -> index
      1 -> setCurrency
      2 -> browseProduct
      3 -> addToCart
      4 -> viewCart
      5 -> checkout
    """
    files = sorted(glob.glob("alibaba_workload/alibaba_*.csv"))
    # Keep only files that look like the provided RPS format
    csv_files = [f for f in files if os.path.isfile(f)]
    if len(csv_files) < 6:
        raise FileNotFoundError(f"WARNING: expected 6 RPS CSV files, found {len(csv_files)} in {dir_path}")

    target_endpoints = ["index", "setCurrency", "browseProduct", "addToCart", "viewCart","checkout"]
    for i, endpoint in enumerate(target_endpoints):
        if i >= len(csv_files):
            rps_schedules[endpoint] = []
            continue
        path = csv_files[i]
        rows = []
        with open(path, newline="") as fh:
            reader = csv.DictReader(fh)
            # for _ in range(480):
            #     next(reader, None)
            for row in reader:
                rps = float(row["rps"]) * SCALE_FACTOR
                rows.append(rps)
        rps_schedules[endpoint] = rows
    # Return the max number of steps across files
    max_len = max((len(v) for v in rps_schedules.values()), default=0)
    return max_len

def periodic_rps_writer():
    global locust_environment, service_files_dir, real_time
    while True:
        try:
            record_rps()
            time.sleep(15)
        except Exception as e:
            logging.info(f"rps writer error: {e}")

class UserBehavior(TaskSet):

    def on_start(self):
        load_rps_files("alibaba_workload")

        # Ensure index still warms up a session
        index(self)

        replay_poisson(self)


        # tasks = {index: 15,
        #          setCurrency: 10,
        #          browseProduct: 30,  # correlated to recommendation service
        #          addToCart: 20,
        #          viewCart: 8,
        #          checkout: 10}

    # Disable Locust's weighted scheduler; we drive calls from the replay thread
    @task
    def _idle(self):
        # Do nothing; just keep the greenlet alive so Locust sees a task.
        time.sleep(3600)

class WebsiteUser(FastHttpUser):
    tasks = [UserBehavior]
    wait_time = between(0, 0)

