import json
import sys
import tempfile
import time
import traceback

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import lib  # noqa
import sc_cfo, sc_panel, sc_price_plan, sc_e2e_static  # noqa

out = []
for sid, cat, title, expected, fn in lib.REGISTRY:
    wd = tempfile.mkdtemp(prefix="fs_%s_" % sid, dir=None)
    t = time.time()
    try:
        r = fn(wd)
        status, obs, sev = (r + ("",))[:3] if len(r) == 2 else r
        if status == "PASS" and len(r) == 3:
            sev = ""
        if status == "PASS":
            obs = r[1]
    except Exception:
        status, obs, sev = "ERROR", "HARNESS ERROR: " + traceback.format_exc()[-400:], ""
    out.append({"id": sid, "category": cat, "title": title, "expected": expected, "status": status,
                "severity": sev, "observed": obs, "secs": round(time.time() - t, 2)})
json.dump(out, open(__file__.rsplit("/", 1)[0] + "/results.json", "w"), ensure_ascii=False, indent=1)
from collections import Counter
print(len(out), Counter(o["status"] for o in out))
for o in out:
    print(o["id"], o["status"], o["severity"], "|", o["observed"][:150].replace("\n", " "))
