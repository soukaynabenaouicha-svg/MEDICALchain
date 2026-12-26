"""Réseau pair-à-pair sur TCP avec authentification mutuelle (défi-réponse Ed25519).
Même interface que le simulateur : le moteur de consensus est inchangé."""
import asyncio
import json
import os
import time
from ..crypto.primitives import verify

MAX_FRAME = 32 * 1024 * 1024


async def read(r):
    n = int.from_bytes(await r.readexactly(4), "big")
    if n > MAX_FRAME:
        raise ValueError("trame trop grande")
    return json.loads(await r.readexactly(n))


def frame(m):
    d = json.dumps(m, separators=(",", ":")).encode()
    return len(d).to_bytes(4, "big") + d


class Peer:
    """Point d'accès d'un noeud. peers : id -> (hôte, port, clé publique)."""

    def __init__(self, nid, key, peers):
        self.id, self.key, self.peers, self.handler = nid, key, peers, None
        self.out, self.tasks, self.server = {}, [], None
        self.loop, self.serving = None, set()

    async def start(self):
        self.loop = asyncio.get_running_loop()
        host, port, _ = self.peers[self.id]
        self.server = await asyncio.start_server(self._serve, host, port)
        for i in self.peers:
            if i != self.id:
                self.out[i] = asyncio.Queue(20_000)
                self.tasks.append(self.loop.create_task(self._pump(i)))

    async def stop(self):
        self.server.close()
        for t in self.tasks + list(self.serving):
            t.cancel()
        await asyncio.gather(*self.tasks, *self.serving, return_exceptions=True)

    async def _serve(self, r, w):
        me = asyncio.current_task()
        self.serving.add(me)
        me.add_done_callback(self.serving.discard)
        try:
            nonce = os.urandom(16).hex()
            w.write(frame({"nonce": nonce}))
            hello = await asyncio.wait_for(read(r), 5)
            who = hello["id"]
            if who not in self.peers or not verify(self.peers[who][2], ["hello", who, self.id, nonce], hello["sig"]):
                return
            w.write(frame({"sig": self.key.sign(["welcome", self.id, who, hello["nonce"]])}))
            while True:
                m = await read(r)
                if self.handler:
                    self.handler(m, who)
        except (asyncio.IncompleteReadError, ConnectionError, ValueError, KeyError, TypeError,
                asyncio.TimeoutError):
            pass
        finally:
            w.close()

    async def _pump(self, dst):
        host, port, pub = self.peers[dst]
        while True:
            try:
                r, w = await asyncio.open_connection(host, port)
                ch, mine = await read(r), os.urandom(16).hex()
                w.write(frame({"id": self.id, "nonce": mine,
                               "sig": self.key.sign(["hello", self.id, dst, ch["nonce"]])}))
                if not verify(pub, ["welcome", dst, self.id, mine], (await read(r))["sig"]):
                    raise ConnectionError("pair non authentifié")
                while True:
                    w.write(await self.out[dst].get())
                    await w.drain()
            except (OSError, ConnectionError, asyncio.IncompleteReadError, ValueError, KeyError):
                await asyncio.sleep(0.2)

    # ---- interface env ----
    def now(self):
        return time.time()

    def send(self, dst, m):
        if dst in self.out:
            try:
                self.out[dst].put_nowait(frame(m))
            except asyncio.QueueFull:
                pass                    # la synchronisation rattrapera

    def broadcast(self, m):
        for i in self.out:
            if i != "client":
                self.send(i, m)

    def timer(self, delay, fn):
        self.loop.call_later(delay, fn)
