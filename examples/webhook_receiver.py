"""A minimal webhook receiver with Flask (pip install flask).

    HYJOBS_WEBHOOK_SECRET=whsec_... flask --app examples/webhook_receiver run
"""

import os

from flask import Flask, abort, request

from hyjobs import SignatureVerificationError, construct_event

app = Flask(__name__)
SECRET = os.environ["HYJOBS_WEBHOOK_SECRET"]


@app.post("/hyjobs")
def hyjobs_webhook():
    try:
        # The raw body, before any JSON parsing: the signature is computed on it.
        event = construct_event(SECRET, request.headers.get("HyJobs-Signature"), request.get_data())
    except SignatureVerificationError:
        abort(400)
    # Answer at once, work afterwards: HyJobs waits 10 seconds at most. The same event can come twice: use event["id"].
    for job in event["data"]:
        print(event["type"], job["id"], job["title"])
    return "", 204
