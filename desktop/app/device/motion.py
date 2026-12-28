"""MOTION (used by motion_live.py on the PC, not on the board yet): which rooms should be lit, worked out for the whole flat from the lamps' own sensing.

WiZ SpaceSense says per zone "somebody" (src "wfsens") or "nobody" (src "intl"), and calls a room empty when people sit
still. This puts the flat on top of it: the only way out of a room is the corridor, so a room that goes quiet without
anybody in the corridor afterwards is not empty. The corridor itself is only passed through: lit briefly, off as soon as
somebody turns up in another room than the one they came from.
Works on the PC and in MicroPython. tests/motion_lab.py tries it on simulated people."""

PASS = 60             # s the corridor stays lit after the last movement there
STAY = 3 * 3600       # s after which a quiet room is taken as empty in any case
ALONE = 60 * 60       # s: the same if the corridor can't be sensed (corridor=None)
GRACE = 20            # s: movement in the corridor counts as leaving a room up to this long before its last movement


class Flow:
    def __init__(self, rooms, corridor="corridor"):
        self.corridor = corridor
        self.seen = {r: None for r in rooms}      # last movement in a room
        self.here = {r: False for r in rooms}     # what we believe
        self.quiet = {r: None for r in rooms}     # since when its zone says "nobody"
        self.walk = None                          # last movement in the corridor
        self.came = None                          # the room somebody was last in before the corridor
        self.until = 0                            # corridor lit until

    def event(self, zone, somebody, t):
        if zone == self.corridor:
            if somebody:
                active = [(s, r) for r, s in self.seen.items() if s is not None and self.here[r]]
                if self.walk is None or t - self.walk > PASS:
                    self.came = max(active)[1] if active else None
                self.walk, self.until = t, t + PASS
            return
        if somebody:
            if zone != self.came and self.walk is not None and t - self.walk < PASS:
                self.until = min(self.until, t + 3)               # arrived: the corridor has done its job
            self.seen[zone], self.quiet[zone], self.here[zone] = t, None, True
        else:
            self.quiet[zone] = t

    def lit(self, t):
        """The rooms that should have light at time t."""
        out = []
        for r in self.here:
            if self.here[r] and self.corridor is None:            # gone = somebody turned up in another room since, or long quiet
                after = [s for q, s in self.seen.items() if q != r and s is not None and s > self.seen[r] + GRACE]
                if after and (self.quiet[r] is not None or t - self.seen[r] > 120) or t - self.seen[r] > ALONE:
                    self.here[r] = False
            elif self.here[r] and self.quiet[r] is not None:
                left = self.walk is not None and self.walk > self.seen[r] - GRACE
                if left or t - self.seen[r] > STAY:
                    self.here[r] = False
            if self.here[r]:
                out.append(r)
        if self.corridor is not None and t < self.until:
            out.append(self.corridor)
        return out


def from_wiz(params):
    """True / False / None (no movement news) from what a lamp pushes; "intl" alone is only believed by the caller
    after a "wfsens", other programs may cause it too."""
    return {"wfsens": True, "intl": False}.get(params.get("src")) if "state" in params else None
