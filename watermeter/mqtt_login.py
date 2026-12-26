"""One login at an MQTT broker, and the reasons why a connection does not work in plain words.

The texts are shown in the web UI. They are fixed, so they can never contain a user name, a password or an address.
"""

import time

import paho.mqtt.client as mqtt

ANSWER_TIMEOUT_S = 5.0  # for the answer to the login, after the connection is open

NOT_A_BROKER = (
    "Something answers at this address and port, but it is not an MQTT broker, or it expects an encrypted connection, "
    "which is not supported. Check the address and the port. The usual port is 1883."
)
NO_ANSWER = "The broker did not answer the login in time. Check the address and the port. The usual port is 1883."
LOST = "The connection to the broker was lost."

# Reason codes of paho, which translates the return codes of MQTT 3.1.1
_BAD_LOGIN = (134, 135)
_REFUSALS = {
    132: "The broker does not support this version of MQTT (3.1.1).",
    133: "The broker refused the client ID. Enter another one.",
    136: "The broker is not available at the moment. Try again later.",
}


def refusal(code: int, has_login: bool) -> str:
    """Why the broker refused the connection. ``code`` is the value of paho's reason code."""
    if code in _BAD_LOGIN:
        if has_login:
            return "The broker refused the login. Check the user name and the password."
        return "The broker needs a login. Enter a user name and a password."
    return _REFUSALS.get(code, f"The broker refused the connection (code {code}).")


def unreachable(error: BaseException | None) -> str:
    """Why no connection could be opened. The text of an exception can quote the address, so only its type counts."""
    if type(error).__name__ == "gaierror" or isinstance(error, UnicodeError):  # only url_guard.py may use socket
        return "The address of the MQTT broker is not known in the network. Check it."
    if isinstance(error, ConnectionRefusedError):
        return "Nothing answers at the address and port of the broker. Check that it is running, and the port."
    if isinstance(error, TimeoutError):
        return "The broker does not answer. Check that it is running, and its address."
    return "The broker cannot be reached. Check that it is running, its address and the network."


def log_in(client: mqtt.Client, broker: str, port: int, timeout: float | None = None) -> str | None:
    """One attempt with a client that is not running. Returns None if the broker accepted the login, or the reason.

    Blocks, so call it in a thread. Raises OSError if no connection can be opened.
    """
    answers: list[int] = []
    has_login = client.username is not None

    def on_connect(client, userdata, flags, reason_code, properties):
        answers.append(reason_code.value)

    client.on_connect = on_connect
    client.connect(broker, port, 5)
    try:
        end = time.monotonic() + (ANSWER_TIMEOUT_S if timeout is None else timeout)
        # loop() and not loop_start(): one attempt, and no thread that connects again
        while not answers:
            left = end - time.monotonic()
            if left <= 0:
                return NO_ANSWER
            try:
                ended = client.loop(min(left, 0.5)) != mqtt.MQTT_ERR_SUCCESS
            except Exception:  # paho stumbles over bytes that are not MQTT
                ended = True
            if ended and not answers:
                return NOT_A_BROKER
        return refusal(answers[0], has_login) if answers[0] else None
    finally:
        client.disconnect()


def log_in_any(client: mqtt.Client, addresses: list[str], port: int) -> str | None:
    """``log_in`` at the first address that can be reached. Raises the OSError of the last one if none can."""
    for address in addresses[:-1]:
        try:
            return log_in(client, address, port)
        except OSError:
            continue
    return log_in(client, addresses[-1], port)
