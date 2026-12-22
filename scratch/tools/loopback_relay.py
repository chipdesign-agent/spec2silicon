"""Expose a WSL localhost service to a Windows loopback port only."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import socket
import threading


def bridge(client: socket.socket, target: tuple[str, int]) -> None:
    try:
        upstream = socket.create_connection(target, timeout=5)
    except OSError:
        client.close()
        return

    def pump(source: socket.socket, destination: socket.socket) -> None:
        try:
            while chunk := source.recv(65536):
                destination.sendall(chunk)
        except OSError:
            pass
        finally:
            try:
                destination.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    a = threading.Thread(target=pump, args=(client, upstream), daemon=True)
    b = threading.Thread(target=pump, args=(upstream, client), daemon=True)
    a.start()
    b.start()
    a.join()
    b.join()
    client.close()
    upstream.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--listen-port", type=int, required=True)
    parser.add_argument("--target-port", type=int, required=True)
    parser.add_argument("--allow-peer", default="172.21.192.1")
    args = parser.parse_args()
    target = ("127.0.0.1", args.target_port)
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("0.0.0.0", args.listen_port))
        server.listen(64)
        with ThreadPoolExecutor(max_workers=64) as pool:
            while True:
                client, peer = server.accept()
                if peer[0] != args.allow_peer:
                    client.close()
                    continue
                pool.submit(bridge, client, target)


if __name__ == "__main__":
    main()
