"""Simulator: no hardware. The UI shows the colours, nothing is sent anywhere."""


class SimDriver:
    name = "sim"

    def __init__(self, fixtures):
        self.status = {f["id"]: "sim" for f in fixtures}

    async def start(self):
        pass

    async def send(self, frame, fast=False):
        pass

    async def stop(self):
        pass
