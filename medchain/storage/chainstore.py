"""Journal des blocs sur disque (une ligne JSON par bloc), revérifié au redémarrage."""
import json
import os


class ChainStore:
    def __init__(self, path):
        self.path = path

    def append(self, block, qc):
        with open(self.path, "a") as f:
            f.write(json.dumps([block, qc]) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def load(self):
        if os.path.exists(self.path):
            with open(self.path, "rb+") as f:
                good = 0
                for line in f.read().splitlines(keepends=True):
                    if not line.endswith(b"\n"):
                        f.truncate(good)    # dernière écriture interrompue : on la retire
                        return
                    good += len(line)
                    yield json.loads(line)
