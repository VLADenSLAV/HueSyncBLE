MIN_LEAD, MAX_LEAD = 150, 750
FAST_DEFAULT = 120
FAST_BOUNDS = (40, 260)


class Tail(list):
    """JSON serializable recent samples, plus an independent lifetime count."""

    def __init__(self):
        super().__init__()
        self.total = 0

    def append(self, item):
        self.total += 1
        if len(self) == 48:
            del self[:24]
        super().append(item)
