import json
import os
import urllib.error
import urllib.request

BASE_URL = os.getenv("OPSPULSE_URL", "http://localhost:5000")
ACME_KEY = os.getenv("ACME_API_KEY", "op_fb0345f22decfcb4a19dec2d86374258")
DEFAULT_MONITOR_ID = os.getenv("DEFAULT_MONITOR_ID", "bae2888e")


def req(path, method="GET", headers=None, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req_headers = headers.copy() if headers else {}
    if payload is not None:
        req_headers["Content-Type"] = "application/json"
    r = urllib.request.Request(f"{BASE_URL}{path}", data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=5) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def run_tests():
    # 1. Unauthenticated access must fail with 401
    code, _ = req("/monitors")
    assert code == 401, f"Expected 401 on /monitors without key, got {code}"

    code, _ = req("/")
    assert code == 401, f"Expected 401 on / without key, got {code}"

    # 2. Valid key returns only that tenant's monitors
    code, body = req("/monitors", headers={"X-API-Key": ACME_KEY})
    assert code == 200, f"Expected 200 for acme, got {code}"
    acme_ids = [m["id"] for m in json.loads(body)]
    assert DEFAULT_MONITOR_ID not in acme_ids, "Leak! default monitor visible to acme"

    # 3. Cross-tenant webhook, edit, and delete must return 404
    headers = {"X-API-Key": ACME_KEY}
    code, _ = req(f"/test-webhook/{DEFAULT_MONITOR_ID}", method="POST", headers=headers)
    assert code == 404, f"Expected 404 on cross-tenant webhook, got {code}"

    code, _ = req(f"/edit/{DEFAULT_MONITOR_ID}", method="POST", headers=headers, payload={"interval_seconds": 99})
    assert code == 404, f"Expected 404 on cross-tenant edit, got {code}"

    code, _ = req(f"/delete/{DEFAULT_MONITOR_ID}", method="DELETE", headers=headers)
    assert code == 404, f"Expected 404 on cross-tenant delete, got {code}"

    # 4. Unauthenticated webhook trigger must return 401
    code, _ = req(f"/test-webhook/{DEFAULT_MONITOR_ID}")
    assert code == 401, f"Expected 401 on unauth webhook, got {code}"

    print("PASS: All multi-tenant isolation checks passed.")


if __name__ == "__main__":
    run_tests()
