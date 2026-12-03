"""Accept MQTT over WebSocket through the separate synthetic-LAN relay."""

import base64
import json
import secrets
import socket
import sys
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from queue import Queue

from paho.mqtt import client as mqtt
from probe import CLIENT_USER

TOPIC = "hassfleet/phase2/websocket-retention"
PORTS = {"websockets": 8083, "tcp": 1883}


@contextmanager
def connected(host, password, *, transport="websockets", admitted=True):
    outcomes = Queue()
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id="hf-ws-" + secrets.token_hex(6),
        protocol=mqtt.MQTTv5,
        reconnect_on_failure=False,
        transport=transport,
    )
    if transport == "websockets":
        client.ws_set_options(path="/mqtt")
    if password is not None:
        client.username_pw_set(CLIENT_USER, password)

    def on_connect(_client, _userdata, _flags, reason, _properties):
        outcomes.put((reason.is_failure, reason.value))

    client.on_connect = on_connect
    if client.connect(host, PORTS[transport], keepalive=10) != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError("MQTT transport did not connect")
    client.loop_start()
    try:
        failed, code = outcomes.get(timeout=7)
        if admitted:
            assert (failed, code) == (False, 0), "MQTT rejected the admitted credential"
        else:
            assert failed and code in {134, 135}, (
                "Expected broker authentication denial"
            )
        yield client
    finally:
        client.disconnect()
        client.loop_stop()


def publish(client, marker):
    acknowledgements = Queue()

    def on_publish(_client, _userdata, mid, reason, _properties):
        acknowledgements.put((mid, reason.is_failure))

    client.on_publish = on_publish
    result = client.publish(TOPIC, marker, qos=1, retain=True)
    assert result.rc == mqtt.MQTT_ERR_SUCCESS
    assert acknowledgements.get(timeout=7) == (result.mid, False)


def subscribe(client, marker):
    acknowledgements, messages = Queue(), Queue()

    def on_subscribe(_client, _userdata, mid, reasons, _properties):
        acknowledgements.put((mid, [reason.value for reason in reasons]))

    def on_message(_client, _userdata, message):
        messages.put((message.topic, message.payload, message.qos, message.retain))

    client.on_subscribe = on_subscribe
    client.on_message = on_message
    result, mid = client.subscribe(TOPIC, qos=1)
    assert result == mqtt.MQTT_ERR_SUCCESS
    assert acknowledgements.get(timeout=7) == (mid, [1])
    assert messages.get(timeout=7) == (TOPIC, marker, 1, True)


def deny_other_routes(host):
    http = HTTPConnection(host, PORTS["websockets"], timeout=4)
    try:
        http.request(
            "GET",
            "/outside-mqtt",
            headers={
                "Connection": "Upgrade",
                "Upgrade": "websocket",
                "Sec-WebSocket-Key": base64.b64encode(secrets.token_bytes(16)).decode(),
                "Sec-WebSocket-Protocol": "mqtt",
                "Sec-WebSocket-Version": "13",
            },
        )
        assert http.getresponse().status == 404, (
            "Stock listener accepted a different path"
        )
    finally:
        http.close()
    for target in ((host, 18083), (host, 8084), ("emqx", 8083)):
        try:
            with socket.create_connection(target, timeout=3):
                raise AssertionError("Unadmitted endpoint reachable from synthetic LAN")
        except OSError:
            continue


def main():
    mode, host, marker = sys.argv[1:]
    if mode not in {"setup", "verify"}:
        raise ValueError("Unknown MQTT WebSocket probe action")
    marker = marker.encode()
    credentials = json.loads(Path("/probe-secret/credentials.json").read_text())
    password = credentials["mqtt"]
    deny_other_routes(host)
    for rejected in (None, "deliberately-invalid"):
        with connected(host, rejected, admitted=False):
            pass
    print(
        "PASS MQTT WebSocket rejects absent/wrong MQTT credentials and unadmitted endpoints"
    )
    if mode == "setup":
        with connected(host, password) as publisher:
            publish(publisher, marker)
    with connected(host, password) as subscriber:
        subscribe(subscriber, marker)
    with connected(host, password, transport="tcp") as tcp_subscriber:
        subscribe(tcp_subscriber, marker)
    print(
        f"PASS {mode} authenticated QoS 1 WebSocket MQTT and TCP interop with the retained message"
    )


if __name__ == "__main__":
    main()
