#!/usr/bin/env python3
"""Generate {app}/1.json for apps deployed from an existing YAML manifest.

The hand-written generate-json.js files build their apps from scratch. Online
Boutique and TeaStore are instead derived from the exact manifests used in the
parent project, so image versions, env vars and probes stay identical:

    ./generate-k8s-json.py online-boutique <path>/OB_hpa_config.yaml
    ./generate-k8s-json.py teastore        <path>/TS_hpa_config.yaml

Transformations (mirroring what generate-json.js produces for the other apps):
- drop HorizontalPodAutoscalers and anything listed in DROP (e.g. Online
  Boutique's own load generator; locust drives the load here);
- put every object in a Namespace named after the app;
- one replica per Deployment, pinned to a worker with nodeName (PLACEMENT);
- remove CPU requests/limits so the only CPU cap is the one worker-daemon.py
  writes; memory requests/limits are kept as in the source manifest;
- expose the entry Service on NodePort 30001, which evaluation.py targets.

Requires PyYAML (only needed on the machine that regenerates the JSON).
"""
import json
import sys
from pathlib import Path

import yaml

APPS = {
    'online-boutique': {
        'entry': ('frontend', 30001),
        'drop': {('Deployment', 'loadgenerator'), ('ServiceAccount', 'loadgenerator'),
                 ('Service', 'frontend-external')},
        'placement': {
            'autothrottle-2': ['frontend'],
            'autothrottle-3': ['currencyservice', 'productcatalogservice', 'recommendationservice'],
            'autothrottle-4': ['cartservice', 'checkoutservice', 'redis-cart', 'shippingservice'],
            'autothrottle-5': ['adservice', 'emailservice', 'paymentservice'],
        },
    },
    'teastore': {
        'entry': ('teastore-webui', 30001),
        'drop': set(),
        'placement': {
            'autothrottle-2': ['teastore-webui'],
            'autothrottle-3': ['teastore-db', 'teastore-persistence'],
            'autothrottle-4': ['teastore-auth', 'teastore-registry'],
            'autothrottle-5': ['teastore-image', 'teastore-recommender'],
        },
    },
}


def generate(app, manifest):
    cfg = APPS[app]
    node_of = {c: node for node, cs in cfg['placement'].items() for c in cs}
    entry_name, entry_port = cfg['entry']
    items = [{'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': app}}]
    seen = set()
    for doc in yaml.safe_load_all(Path(manifest).read_text()):
        if not doc:
            continue
        kind, name = doc['kind'], doc['metadata']['name']
        if kind == 'HorizontalPodAutoscaler' or (kind, name) in cfg['drop']:
            continue
        doc['metadata']['namespace'] = app
        if kind == 'Deployment':
            if name not in node_of:
                sys.exit(f'{app}: Deployment {name} has no node in PLACEMENT')
            seen.add(name)
            doc['spec']['replicas'] = 1
            pod = doc['spec']['template']['spec']
            pod['nodeName'] = node_of[name]
            for c in pod.get('initContainers', []) + pod['containers']:
                for section in ('requests', 'limits'):
                    c.get('resources', {}).get(section, {}).pop('cpu', None)
        elif kind == 'Service' and name == entry_name:
            doc['spec']['type'] = 'NodePort'
            for p in doc['spec']['ports']:
                p['nodePort'] = entry_port
        items.append(doc)
    missing = set(node_of) - seen
    if missing:
        sys.exit(f'{app}: PLACEMENT names Deployments not in the manifest: {sorted(missing)}')
    out = Path(__file__).parent / app / '1.json'
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({'apiVersion': 'v1', 'kind': 'List', 'items': items}, indent=2) + '\n')
    print(f'wrote {out} ({len(seen)} Deployments)')


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] not in APPS:
        sys.exit(f'usage: {sys.argv[0]} {{{",".join(APPS)}}} <manifest.yaml>')
    generate(sys.argv[1], sys.argv[2])
