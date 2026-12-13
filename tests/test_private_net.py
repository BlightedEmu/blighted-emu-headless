# SPDX-License-Identifier: AGPL-3.0-or-later
import shutil
import socket
import sys
import unittest
from pathlib import Path

from hcbot import private_net

LOOPBACK = "127.0.0.1"
ANY_ADDRESS = "0.0.0.0"
FREE_PORT = 0
NO_ERROR = 0
SERVER_TCP = (443, 8444)
SERVER_UDP = (33435,)
NO_PORTS = ()
# The private side looks again for a short time, while pasta gets ready.
REACH_TRIES = 30
REACH_PAUSE_S = 0.2
SANDBOX = ["--dev-bind", "/", "/", "--"]

BIND_LOOPBACK = """
import socket, sys
probe = socket.socket()
probe.bind(("127.0.0.1", int(sys.argv[1])))
"""
REACH_LOOPBACK = """
import socket, sys, time
for _ in range(int(sys.argv[2])):
    try:
        socket.create_connection(("127.0.0.1", int(sys.argv[1])), timeout=1).close()
        sys.exit(0)
    except OSError:
        time.sleep(float(sys.argv[3]))
sys.exit(1)
"""


def listening(address: str) -> socket.socket:
    listener = socket.socket()
    listener.bind((address, FREE_PORT))
    listener.listen()
    return listener


def pasta(tcp=SERVER_TCP, udp=SERVER_UDP) -> list[str]:
    return private_net.pasta_command(1234, Path("/run/pasta.pid"), tcp, udp)


class PastaCommandTest(unittest.TestCase):
    def test_the_bot_side_reaches_only_the_server_ports_of_the_host(self):
        command = pasta()
        self.assertEqual(command[0], "pasta")
        self.assertIn("--config-net", command)
        self.assertEqual(command[command.index("--tcp-ns") + 1], "443,8444")
        self.assertEqual(command[command.index("--udp-ns") + 1], "33435")
        self.assertEqual(command[command.index("--pid") + 1], "/run/pasta.pid")
        self.assertEqual(command[-1], "1234")

    def test_no_port_list_forwards_nothing(self):
        command = pasta(tcp=NO_PORTS, udp=NO_PORTS)
        self.assertEqual(command[command.index("--tcp-ns") + 1], "none")
        self.assertEqual(command[command.index("--udp-ns") + 1], "none")

    def test_no_host_port_leads_into_the_bot(self):
        command = pasta()
        self.assertEqual(command[command.index("--tcp-ports") + 1], "none")
        self.assertEqual(command[command.index("--udp-ports") + 1], "none")

    def test_the_proxy_port_is_never_forwarded(self):
        with self.assertRaises(private_net.PrivateNetError):
            pasta(tcp=(443, private_net.AWS_PROXY_PORT))
        with self.assertRaises(private_net.PrivateNetError):
            pasta(udp=(private_net.AWS_PROXY_PORT,))

    def test_bwrap_gets_its_own_network_and_waits_for_pasta(self):
        command = private_net.bwrap_command(["--dev-bind", "/", "/", "--", "game"], 5, 6)
        self.assertEqual(command[:2], ["bwrap", "--unshare-net"])
        self.assertEqual(command[command.index("--info-fd") + 1], "5")
        self.assertEqual(command[command.index("--block-fd") + 1], "6")
        self.assertEqual(command[-5:], ["--dev-bind", "/", "/", "--", "game"])


@unittest.skipUnless(shutil.which("bwrap") and shutil.which("pasta"), "needs bwrap and pasta")
class PrivateNetTest(unittest.TestCase):
    def test_a_loopback_port_the_host_holds_is_free_inside(self):
        with listening(LOOPBACK) as held:
            port = held.getsockname()[1]
            code = private_net.run(
                [*SANDBOX, sys.executable, "-c", BIND_LOOPBACK, str(port)], NO_PORTS, NO_PORTS
            )
        self.assertEqual(code, NO_ERROR)

    def test_a_server_port_of_the_host_is_reached_on_loopback_inside(self):
        with listening(ANY_ADDRESS) as server:
            port = server.getsockname()[1]
            code = private_net.run(
                [*SANDBOX, sys.executable, "-c", REACH_LOOPBACK,
                 str(port), str(REACH_TRIES), str(REACH_PAUSE_S)],
                (port,), NO_PORTS,
            )
        self.assertEqual(code, NO_ERROR)

    def test_the_exit_code_of_the_command_comes_back(self):
        failed = 3
        code = private_net.run(
            [*SANDBOX, sys.executable, "-c", f"raise SystemExit({failed})"], NO_PORTS, NO_PORTS
        )
        self.assertEqual(code, failed)


if __name__ == "__main__":
    unittest.main()
