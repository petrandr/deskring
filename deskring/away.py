"""What happens once the phone has been gone for a while."""
LOCK_SECONDS = 60  # a short dropout must not lock the user out
CLEAR_AFTER = (("Never", 0), ("1 minute", 1), ("5 minutes", 5), ("15 minutes", 15),
               ("1 hour", 60))


class Absence:
    """Tells, once each time the phone leaves, that it has been gone for long enough."""
    def __init__(self, clock):
        self._clock = clock
        self._seen = None  # when the phone was last here
        self._since = None

    def due(self, here, seconds):
        """To be called every few seconds, and when the phone comes or goes. 0 is never."""
        if here:
            self._seen, self._since = self._clock(), None
            return False
        if self._seen is not None:  # not from now: the computer may have slept since
            self._since, self._seen = self._seen, None
        if not seconds or self._since is None or self._clock() - self._since < seconds:
            return False
        self._since = None
        return True

    def restart(self):
        """The user has just chosen how long: that counts from now."""
        if self._since is not None:
            self._since = self._clock()
