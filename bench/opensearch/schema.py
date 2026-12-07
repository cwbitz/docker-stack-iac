#!/usr/bin/env python3
"""Apply the Snort3 index templates the stack uses to the benchmark cluster.

The mapping comes from the role's provisioner, so the benchmark measures the
same field types as the deployed stack. An index template only applies to
indices created after it, so this runs before the generator starts.
"""

import argparse
import json
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROLE = HERE.parents[1] / "roles/observability/files/opensearch"
sys.path.insert(0, str(ROLE))

import provision_snort3  # noqa: E402 - the role path is set above

INDEX_PATTERN = "snort3-*"


def call(method, url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or b"{}")


def apply(base):
    base = base.rstrip("/")
    templates = {
        "single-node": {
            "index_patterns": ["*"],
            "priority": 0,
            "template": {"settings": {"index": {"number_of_replicas": "0"}}},
        },
        "ids-snort3": {
            "index_patterns": [INDEX_PATTERN],
            "priority": 500,
            "template": {
                "settings": {"index": {"codec": "best_compression",
                                       "number_of_replicas": "0"}},
                "mappings": {
                    "dynamic_templates": [{"strings": {
                        "match_mapping_type": "string",
                        "mapping": {"type": "keyword", "ignore_above": 1024}}}],
                    "properties": {name: {"type": es_type}
                                   for name, es_type
                                   in provision_snort3.FIELD_TYPES.items()},
                },
            },
        },
    }
    for name, body in templates.items():
        call("PUT", f"{base}/_index_template/{name}", body)
        print(f"template {name}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--os", default="http://127.0.0.1:9200")
    args = parser.parse_args()
    apply(args.os)
    return 0


if __name__ == "__main__":
    sys.exit(main())
