import errno
import selectors
import socket
import unittest

from netlab.passive import PassiveCapture


class DownPort:
    """A readable capture socket whose port has just gone down."""

    def __init__(self):
        self.reader, self.writer = socket.socketpair()
        self.writer.send(b"x")

    def fileno(self):
        return self.reader.fileno()

    def recvmsg_into(self, buffers, ancbufsize, flags):
        raise OSError(errno.ENETDOWN, "Network is down")

    def getsockopt(self, level, option, size):
        return bytes(size)

    def close(self):
        self.reader.close()
        self.writer.close()


class PassiveCaptureTests(unittest.TestCase):
    def test_port_going_down_is_reported_not_fatal(self):
        capture, port = PassiveCapture(), DownPort()
        self.addCleanup(port.close)
        link = ("s2-eth3", None, 1)
        capture.desired = {"s1-eth3": link}
        ports = {"s1-eth3": (link, port, 0)}
        with selectors.DefaultSelector() as selector:
            selector.register(port, selectors.EVENT_READ, "s1-eth3")
            capture.collect(selector, ports, {}, {})
        self.assertIn("Network is down", capture.report()["errors"]["s1-eth3"])
        self.assertIn("s1-eth3", ports)
