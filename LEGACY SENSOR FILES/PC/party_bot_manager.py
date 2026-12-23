"""Legacy Sensor v1.6.1 BETA - Party Master dancing bots (thin wrapper).
The bots live in PhoneSensorService (phone_sensor_module.py): add_bot() / remove_bots().
Rules (enforced in PhoneSensorService.join): a bot only takes an EMPTY slot 2..6, never slot 1,
never replaces a player. Hand gestures read slot 1 only, so bots cannot use gestures.
"""
try:
    from phone_sensor_module import BOT_TOKENS, BOT_MAX
except Exception:                      # pragma: no cover
    BOT_TOKENS, BOT_MAX = set(), 5


def is_bot_slot(slot):
    try:
        return bool(slot) and slot.get("token") in BOT_TOKENS
    except Exception:
        return False


def p1_is_bot(service):
    """Safety net for gestures: True only if slot 1 were held by a bot (never happens)."""
    try:
        with service.lock:
            return service.slots[0].get("token") in BOT_TOKENS
    except Exception:
        return False


class _Mgr(object):
    def __init__(self, service):
        self.service = service

    @property
    def count(self):
        return self.service.bot_count()

    def add(self):
        return self.service.add_bot()

    def remove_all(self):
        return self.service.remove_bots()


_CACHE = {}


def get_manager(service):
    m = _CACHE.get("m")
    if m is None or m.service is not service:
        m = _Mgr(service)
        _CACHE["m"] = m
    return m
