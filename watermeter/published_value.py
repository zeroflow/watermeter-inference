"""The value Home Assistant gets for an accepted value, and when a new meter cycle starts.

Home Assistant adds every difference of ``water_usage`` to its statistics. A changed ``last_reset`` starts a new
cycle at 0 instead. Sent for the first time on an existing sensor it adds the whole meter value, so it is absent
until the first real cycle.
"""

import logging
from datetime import datetime

from .meter_state import MeterState
from .position_utils import get_position_ids

logger = logging.getLogger(__name__)

DECIMALS = 4  # as in the MQTT payload
NEW_METER_BELOW = 0.9  # share of the last published value; only after a reset


def excess(published: float, accepted: float) -> float:
    """How much the published value is above the accepted one, without the noise of float differences."""
    return round(round(published, DECIMALS) - round(accepted, DECIMALS), DECIMALS)


def is_held(published: float, accepted: float, config: dict) -> bool:
    """A small excess stays until the meter has caught up."""
    return 0 < excess(published, accepted) <= config.get("plausibility", {}).get("max_rate_per_reading", 0.15)


def _is_new_cycle(state: MeterState, accepted: float, config: dict) -> bool:
    """The meter rolled over, or the owner has reset the value and the new one is clearly lower."""
    published = state.published_value
    if published is None:
        return False
    meter_range = 10 ** len(get_position_ids(config)[0])
    if published - accepted > meter_range / 2:
        return True
    return state.first_after_reset and accepted < NEW_METER_BELOW * published


def follow_accepted(state: MeterState, accepted: float, config: dict, *, by_hand: bool = False) -> None:
    """Set ``published_value`` and ``last_reset`` for a newly accepted value. The caller stores and sends them.

    A new cycle comes before a hold, and a value entered by hand is never held.
    """
    if _is_new_cycle(state, accepted, config):
        state.last_reset = datetime.now().astimezone().isoformat()
        logger.warning(f"New meter cycle: {state.published_value:.4f} → {accepted:.4f}")
    elif not by_hand and state.published_value is not None and is_held(state.published_value, accepted, config):
        accepted = state.published_value
    state.first_after_reset = False
    state.published_value = accepted
