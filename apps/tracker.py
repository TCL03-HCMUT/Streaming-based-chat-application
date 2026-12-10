import json
import uuid
from threading import Lock
from daemon import StreapRous
from daemon.crypto import setup, my_public
from daemon import crypto
from streaprous_socket.streaprous_raw_connection import (
    create_raw_socket,
    connect,
    run_conn_send,
    run_conn_recv,
    close_connection,
)

app = StreapRous()
raw_sock = None
next_trackers = []

users = {}
peers = {}
tracker_lock = Lock()


def send_request(method, host, port, path, cookie="", visited=""):
    global raw_sock
    req = (
        "{} {} HTTP/1.1\r\n"
        "Host: {}:{}\r\n"
        "Cookie: {}\r\n"
        "X-Visited: {}\r\n"
        "Connection: close\r\n"
        "\r\n"
    ).format(method, path, host, port, cookie, visited)

    if raw_sock is None:
        raw_sock = create_raw_socket()
    conn_info = connect(raw_sock, app.ip, app.port, host, port)
    if conn_info is None:
        return "", 500
    run_conn_send(raw_sock, conn_info, req.encode("utf-8"))
    res = b""
    while True:
        chunk = run_conn_recv(raw_sock, conn_info)
        if not chunk:
            break
        res += chunk
    close_connection(raw_sock, conn_info)
    msg = res.decode("utf-8")
    head, body = msg.split("\r\n\r\n", 1)
    status_line = head.split("\r\n")[0]
    status = status_line.split(" ")[1]
    return body, int(status)


def check_session_recursive(sid, visited_raw=""):

    with tracker_lock:
        if sid in peers:
            return peers[sid]["username"]

    current_id = "{}:{}".format(app.ip, app.port)
    visited = [v.strip() for v in visited_raw.split(",")]
    if current_id not in visited:
        visited.append(current_id)
    visited_header = ",".join(visited)

    for next_ip, next_port in next_trackers:
        if "{}:{}".format(next_ip, next_port) in visited:
            continue
        res, status = send_request("GET", next_ip, next_port, "/check-session/", "SID={}".format(sid), visited_header)
        if status == 200:
            username = json.loads(res)["username"]
            with tracker_lock:
                peers[sid] = {"username": username}
            return username
    return None


@app.route('/check-session/', methods=['GET'])
def check_session(headers="guest", body="anonymous"):
    sid = headers.get("cookies", {}).get("SID")
    username = check_session_recursive(sid, headers.get("x-visited", ""))
    if not username:
        return json.dumps({"error": "Unauthorized"}).encode("utf-8"), 401
    return json.dumps({"username": username}).encode("utf-8"), 200


@app.route('/public-key/', methods=['GET'])
def public_key(headers="guest", body="anonymous"):
    numbers = crypto.PARAMS.parameter_numbers()
    return json.dumps({"p": numbers.p, "g": numbers.g, "pub": my_public()}).encode("utf-8"), 200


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
    if not check_session_recursive(sid):
        return json.dumps({"error": "Unauthorized"}).encode("utf-8"), 401

    info = json.loads(body)
    with tracker_lock:
        peers[sid].update({
            "ip": info.get("ip"),
            "port": info.get("port"),
            "channels": info.get("channels"),
            "pub": info.get("pub"),
        })
    print("[Tracker] Add list:", peers)
    return json.dumps({}).encode("utf-8"), 200


@app.route('/get-list/', methods=['GET'])
def get_list(headers="guest", body="anonymous"):
    sid = headers.get("cookies", {}).get("SID")
    if not check_session_recursive(sid):
        return json.dumps({"error": "Unauthorized"}).encode("utf-8"), 401

    merged = {}
    with tracker_lock:
        for p in peers.values():
            if "ip" in p:
                key = (p["ip"], p["port"])
                merged[key] = {
                    "username": p["username"],
                    "ip": p["ip"],
                    "port": p["port"],
                    "channels": list(p.get("channels", [])),
                    "pub": p.get("pub"),
                }

    current_id = "{}:{}".format(app.ip, app.port)
    visited_raw = headers.get("x-visited", "")
    visited = [v.strip() for v in visited_raw.split(",") if v.strip()]
    if current_id not in visited:
        visited.append(current_id)
    visited_header = ",".join(visited)

    for next_ip, next_port in next_trackers:
        if "{}:{}".format(next_ip, next_port) in visited:
            continue
        res, status = send_request("GET", next_ip, next_port, "/get-list/", "SID={}".format(sid), visited_header)
        if status == 200:
            for p in json.loads(res).get("peers", []):
                key = (p["ip"], p["port"])
                if key not in merged:
                    merged[key] = p
                else:
                    if not merged[key].get("pub") and p.get("pub"):
                        merged[key]["pub"] = p["pub"]
                    for ch in p.get("channels", []):
                        if ch not in merged[key]["channels"]:
                            merged[key]["channels"].append(ch)

    active_peers = list(merged.values())
    print("[Tracker] Get list:", active_peers)
    return json.dumps({"peers": active_peers}).encode("utf-8"), 200


def create_tracker(ip, port, trackers=None):
    global next_trackers
    if trackers is not None:
        next_trackers = trackers
    else:
        next_trackers = []
    setup()
    app.prepare_address(ip, port)
    app.run()
