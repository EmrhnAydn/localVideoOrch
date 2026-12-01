from multiprocessing import AuthenticationError
import os
from pathlib import Path
import secrets
import socket
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from uuid import uuid4

from adapters.store import ProductStore
from services.product_broker import Broker, receive, send
from services import worker_transport


class BrokerTransportTests(unittest.TestCase):
    def test_silent_then_wrong_key_then_real_worker(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            key = secrets.token_bytes(32)
            key_file = root / "key"
            key_file.write_bytes(key)
            address = r"\\.\pipe\studio-test-" + uuid4().hex if os.name == "nt" else str(root / "worker.sock")
            with patch.dict(os.environ, {"STUDIO_WORKER_KEY": str(key_file), "STUDIO_WORKER_SOCKET": address,
                                         "STUDIO_WORKER_SID": ""}):
                ProductStore.initialize(root)
                broker = Broker(root, root / "artifacts")
                def accept_three():
                    for _ in range(2):
                        broker.dispatch(broker.listener.accept())
                    # Finish the valid worker's queue operation before temporary storage is removed.
                    broker.connections.acquire()
                    broker.authenticate_and_process(broker.listener.accept())
                thread = Thread(target=accept_three, daemon=True)
                thread.start()
                if os.name == "nt":
                    silent = worker_transport.windows_client(address)
                else:
                    silent = socket.socket(socket.AF_UNIX)
                    silent.connect(address)
                try:
                    with self.assertRaises(AuthenticationError):
                        worker_transport.connection(address, secrets.token_bytes(32))
                    with worker_transport.connection(address, key) as valid:
                        send(valid, "plan")
                        self.assertIsNone(receive(valid))
                finally:
                    silent.close()
                    thread.join(5)
                    broker.listener.close()
                self.assertFalse(thread.is_alive())
