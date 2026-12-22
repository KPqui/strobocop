"""Simulator: no hardware. The UI shows the colours, nothing is sent anywhere."""


class SimDriver:
    name = "sim"

    def __init__(self, fixtures):
        self.status = {f["id"]: "sim" for f in fixtures}

    async def start(self):
        pass

    def latency(self):
        return {}

    async def send(self, frame, fast=False, keep_on=False, unlimited=False, off=(), work=(), work_white=None, white=0.0):
        pass

    async def stop(self):
        pass
