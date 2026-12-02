import json
import uuid
from threading import Lock
from daemon import StreapRous

app = StreapRous()

users = {}
peers = {}
tracker_lock = Lock()


@app.route('/login/', methods=['POST'])
def login(headers="guest", body="anonymous"):
    print("[Tracker] Logging in {} to {}".format(headers, body))
    info = json.loads(body)
    username = info.get("username", "")
    password = info.get("password", "")
    if username not in users:
        users[username] = password
    if users[username] == password:
        with tracker_lock:
            sid = str(uuid.uuid4())
            peers[sid] = {"username": username}
        return json.dumps({"SID": sid}).encode("utf-8"), 200

    return json.dumps({"error": "Unauthorized"}).encode("utf-8"), 401


@app.route('/submit-info/', methods=['POST'])
def submit_info(headers="guest", body="anonymous"):
    return add_list(headers, body)


@app.route('/add-list/', methods=['POST'])
def add_list(headers="guest", body="anonymous"):
    sid = headers.get("cookies", {}).get("SID")
    if sid not in peers:
        return json.dumps({"error": "Unauthorized"}).encode("utf-8"), 401

    info = json.loads(body)
    with tracker_lock:
        peers[sid].update({
            "ip": info.get("ip"),
            "port": info.get("port"),
            "channels": info.get("channels"),
        })
    print("[Tracker] Add list:", peers)
    return json.dumps({}).encode("utf-8"), 200


@app.route('/get-list/', methods=['GET'])
def get_list(headers="guest", body="anonymous"):
    sid = headers.get("cookies", {}).get("SID")
    if sid not in peers:
        return json.dumps({"error": "Unauthorized"}).encode("utf-8"), 401

    active_peers = [p for p in peers.values() if "ip" in p]
    print("[Tracker] Get list:", active_peers)
    return json.dumps({"peers": active_peers}).encode("utf-8"), 200


def create_tracker(ip, port):
    app.prepare_address(ip, port)
    app.run()
