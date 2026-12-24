"""Helper for actions that are refused for a few seconds after an earlier test started them."""

import time


def post_after_cooldown(api, url, **json):
    """POST ``json``; when the cool-down answers 429, wait as long as it says and try once more."""
    response = api.post(url, json=json)
    if response.status_code == 429:
        time.sleep(int(response.headers["Retry-After"]))
        response = api.post(url, json=json)
    return response
