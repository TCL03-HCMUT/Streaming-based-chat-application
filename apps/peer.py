import json
import uuid
from threading import Lock, Thread
from daemon import StreapRous
from daemon.crypto import encrypt_bytes, decrypt_bytes, pair_key, not_encrypted, setup, my_public
from streaprous_socket.streaprous_raw_connection import (
    create_raw_socket,
    connect,
    run_conn_send,
    run_conn_recv,
    close_connection,
)

app = StreapRous()
raw_sock = None

tracker_addr = None
tracker_pub = None
current_user = ""
peers = {}
connected_peers = set()
channels = ["connected"]
messages = []
files = {}
file_chunks = {}
peer_lock = Lock()

CHUNK_SIZE = 32768


def send_file_chunks(peer_ip, peer_port, file_id, peer_pub):
    with peer_lock:
        data = files.get(file_id, "")
    total = max(1, (len(data) + CHUNK_SIZE - 1) // CHUNK_SIZE)
    for i in range(total):
        chunk = data[i * CHUNK_SIZE:(i + 1) * CHUNK_SIZE]
        send_request("POST", peer_ip, peer_port, "/add-chunk/", {
            "id": file_id,
            "index": i,
            "total": total,
            "data": chunk
        },peer_pub=peer_pub)


def send_request(method, host, port, path, payload=None, cookie="", peer_pub=None, encrypt=True):
    """Send one HTTP request to another node and return (body, status).
    peer_pub: public key of the receiver; the AES key is DH(my key, peer_pub)."""
    global raw_sock
    if encrypt and not peer_pub:
        return json.dumps({"error": "No public key for {}:{}".format(host, port)}), 500
    key = pair_key(peer_pub) if encrypt else None
    body = json.dumps(payload) if payload is not None else ""
    if body and encrypt:
        body = encrypt_bytes(body.encode("utf-8"), key).decode("ascii")
    req = (
        "{} {} HTTP/1.1\r\n"
        "Host: {}:{}\r\n"
        "Content-Type: application/json\r\n"
        "Content-Length: {}\r\n"
        "Cookie: {}\r\n"
        "{}"
        "Connection: close\r\n"
        "\r\n"
        "{}"
    ).format(method, path, host, port, len(body.encode("utf-8")), cookie,
             "X-Encrypted: 1\r\nX-Pub: {}\r\n".format(my_public()) if encrypt else "", body)

    if raw_sock is None:
        raw_sock = create_raw_socket()
    conn_info = connect(raw_sock, app.ip, app.port, host, port)
    if conn_info is None:
        return json.dumps({"error": "Cannot reach {}:{}".format(host, port)}), 500

    res = b""
    try:
        run_conn_send(raw_sock, conn_info, req.encode("utf-8"))
        while True:
            chunk = run_conn_recv(raw_sock, conn_info)
            if not chunk:
                break
            res += chunk
    finally:
        close_connection(raw_sock, conn_info)

    if b"\r\n\r\n" not in res:
        return json.dumps({"error": "No answer from {}:{}".format(host, port)}), 500
    head, body = res.decode("utf-8").split("\r\n\r\n", 1)
    status = int(head.split("\r\n")[0].split(" ")[1])
    if body and encrypt:
        body = decrypt_bytes(body.encode("ascii"), key).decode("utf-8")  # CryptoError -> 403
    return body, status


def pub_of(ip, port):
    """Public key of a peer, from the list the tracker gave us."""
    return peers.get((ip, port), {}).get("pub")


@app.route('/login/', methods=['POST'])
def login(headers="guest", body="anonymous"):
    print("[Peer] Send login to tracker {}".format(tracker_addr))
    info = json.loads(body)
    global tracker_pub
    res, status = send_request("GET", tracker_addr[0], tracker_addr[1], "/public-key/", encrypt=False)
    if status != 200:
        return res.encode("utf-8"), status
    info_dh = json.loads(res)
    setup(info_dh["p"], info_dh["g"])   # same (p, g) as the tracker, new key pair
    tracker_pub = info_dh["pub"]
    res, status = send_request("POST", tracker_addr[0], tracker_addr[1], "/login/", info,
                               peer_pub=tracker_pub)
    if status != 200:
        return res.encode("utf-8"), status

    res_data = json.loads(res)
    global current_user
    current_user = info.get("username", "")
    sid = res_data.get("SID", "")

    cookie = "SID={}; Path=/".format(sid)
    return json.dumps({}).encode("utf-8"), 200, cookie



@app.route('/submit-info/', methods=['POST'])
def submit_info(headers="guest", body="anonymous"):
    res, status = send_request("POST", tracker_addr[0], tracker_addr[1], "/submit-info/", {
        "ip": app.ip,
        "port": app.port,
        "channels": channels,
        "pub": my_public(),
    }, headers.get("cookie", ""), peer_pub=tracker_pub)
    return res.encode("utf-8"), status


@app.route('/add-channel/', methods=['POST'])
def add_channel(headers="guest", body="anonymous"):
    info = json.loads(body)
    ch = info.get("channel")
    if ch and ch not in channels:
        channels.append(ch)
    res, status = send_request("POST", tracker_addr[0], tracker_addr[1], "/add-list/", {
        "ip": app.ip,
        "port": app.port,
        "channels": channels,
        "pub": my_public(),
    }, headers.get("cookie", ""), peer_pub=tracker_pub)
    return res.encode("utf-8"), status


@app.route('/add-peer/', methods=['POST'])
def add_peer(headers="guest", body="anonymous"):
    if not_encrypted(headers):
        return json.dumps({"error": "Encryption required"}).encode("utf-8"), 403
    info = json.loads(body)
    peer_ip = info.get("ip")
    peer_port = info.get("port")
    with peer_lock:
        connected_peers.add((peer_ip, peer_port))
    return json.dumps({}).encode("utf-8"), 200


@app.route('/get-list/', methods=['GET'])
def get_list(headers="guest", body="anonymous"):
    res, status = send_request("GET", tracker_addr[0], tracker_addr[1], "/get-list/", cookie=headers.get("cookie", ""),
                               peer_pub=tracker_pub)
    if status != 200:
        return res.encode("utf-8"), status

    res_data = json.loads(res)
    with peer_lock:
        for p in res_data.get("peers", []):
            peers[(p["ip"], p["port"])] = p
        connected = [peers[k]["username"] for k in connected_peers if k in peers]

    return json.dumps({"peers": list(peers.values()), "connected_peers": connected}).encode("utf-8"), 200


@app.route('/get-messages/', methods=['GET'])
def get_messages(headers="guest", body="anonymous"):
    return json.dumps({"messages": messages}).encode("utf-8"), 200


@app.route('/add-chunk/', methods=['POST'])
def add_chunk(headers="guest", body="anonymous"):
    info = json.loads(body)
    file_id = info.get("id", "")
    if not file_id:
        file_id = str(uuid.uuid4())
    index = info.get("index", 0)
    total = info.get("total", 1)
    chunk = info.get("data", "")
    with peer_lock:
        if file_id not in file_chunks:
            file_chunks[file_id] = {}
        file_chunks[file_id][index] = chunk
        if len(file_chunks[file_id]) == total:
            files[file_id] = "".join(file_chunks[file_id][i] for i in range(total))
            del file_chunks[file_id]
    return json.dumps({"id": file_id}).encode("utf-8"), 200


@app.route('/get-file/', methods=['POST'])
def get_file(headers="guest", body="anonymous"):
    info = json.loads(body)
    file_id = info.get("id", "")
    with peer_lock:
        data = files.get(file_id, "")
    return json.dumps({"id": file_id, "data": data}).encode("utf-8"), 200


@app.route('/connect-peer/', methods=['POST'])
def connect_peer(headers="guest", body="anonymous"):
    info = json.loads(body)
    peer_ip = info.get("ip")
    peer_port = info.get("port")
    key = (peer_ip, peer_port)
    with peer_lock:
        connected_peers.add(key)
        
    send_request("POST", peer_ip, peer_port, "/add-peer/", {"ip": app.ip, "port": app.port},
                 peer_pub=pub_of(peer_ip, peer_port))
    return json.dumps({}).encode("utf-8"), 200


@app.route('/send-peer/', methods=['POST'])
def send_peer(headers="guest", body="anonymous"):
    info = json.loads(body)
    if (info["ip"], info["port"]) not in connected_peers:
        return json.dumps({"error": "Peer not connected"}).encode("utf-8"), 403
    
    info["sender"] = current_user
    if "file" in info:
        send_file_chunks(info["ip"], info["port"], info["file"]["id"], peer_pub=pub_of(info["ip"], info["port"]))
    res, status = send_request("POST", info["ip"], info["port"], "/add-message/", info,
                               peer_pub=pub_of(info["ip"], info["port"]))
    if status != 200:
        return res.encode("utf-8"), status
    
    with peer_lock:
        messages.append(info)
    return json.dumps({}).encode("utf-8"), 200


@app.route('/add-message/', methods=['POST'])
def add_message(headers="guest", body="anonymous"):
    if not_encrypted(headers):
        return json.dumps({"error": "Encryption required"}).encode("utf-8"), 403
    info = json.loads(body)
    with peer_lock:
        messages.append(info)
    return json.dumps({}).encode("utf-8"), 200


def send_to_peer(peer, msg):
    if peer["ip"] == app.ip and peer["port"] == app.port:
        return
    if "file" in msg:
        send_file_chunks(peer["ip"], peer["port"], msg["file"]["id"], peer_pub=pub_of(peer["ip"], peer["port"]))
    send_request("POST", peer["ip"], peer["port"], "/add-message/", msg,
                 peer_pub=pub_of(peer["ip"], peer["port"]))


@app.route('/broadcast-peer/', methods=['POST'])
def broadcast_peer(headers="guest", body="anonymous"):
    info = json.loads(body)
    msg = {
        "sender": current_user,
        "channel": info.get("channel"),
        "text": info.get("text", ""),
    }
    if "file" in info:
        msg["file"] = info["file"]
    with peer_lock:
        messages.append(msg)
        if msg["channel"] == "connected":
            targets = [{"ip": k[0], "port": k[1]} for k in connected_peers]
        else:
            targets = [p for p in peers.values() if msg["channel"] in p["channels"]]

    threads = [Thread(target=send_to_peer, args=(peer, msg)) for peer in targets]
    [t.start() for t in threads]
    [t.join() for t in threads]

    return json.dumps({}).encode("utf-8"), 200


def create_peer(ip, port, tracker):
    global tracker_addr
    tracker_addr = tracker
    app.prepare_address(ip, port)
    app.run()
