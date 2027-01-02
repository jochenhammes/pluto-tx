"""The rtl_tcp server of a receiving ESP32-S3 as a process of its own, started by pluto_advanced_rx/devices/espdr.py.

The server reads the board's USB port in Python. Sharing an interpreter with a receiver flowgraph, whose Python blocks
hold the interpreter lock, it came late often enough that the chip had to drop samples.

Prints "ADDRESS host:port" once it listens and runs until its standard input ends: the parent holds the other end, so
the server goes with it, also when the parent crashes. Does not load firmware (the parent did)."""
import argparse
import os
import socket
import sys
import threading

from espdr import board, nb, rtltcp

STOP_TIMEOUT_S = 4.0


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--native", default="", help="the board's native port, if the operator named one")
    parser.add_argument("--found", default="", help="the port the firmware was found on")
    parser.add_argument("--gain", type=int, default=60)
    parser.add_argument("--sim", type=float, metavar="HZ", help="no board: a simulated one with a signal at HZ")
    args = parser.parse_args(argv)
    link = []

    def open_link():
        if args.sim is not None:
            port = nb.Link(rtltcp.SimEsp(rf_hz=args.sim))
        else:
            # the name can change if the board resets
            port = nb.open_link(board.find_native(args.native or None) or args.found)
            nb.check_firmware(port)
        link[:] = [port]
        return port

    server = rtltcp.Bridge(open_link, ("127.0.0.1", 0), ppm=0.0, gain=args.gain)

    def stop_with_parent():
        sys.stdin.buffer.read()
        server.quit = True
        if server.session is not None:
            server.session.close()
        try:
            server.srv.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        threading.Event().wait(STOP_TIMEOUT_S)
        os._exit(1)  # the board did not answer anymore

    threading.Thread(target=stop_with_parent, daemon=True).start()
    print(f"ADDRESS 127.0.0.1:{server.address[1]}", flush=True)
    server.run()
    if link:
        try:
            link[0].ser.close()
        except Exception:  # noqa: BLE001 - the board may be unplugged
            pass


if __name__ == "__main__":
    main()
