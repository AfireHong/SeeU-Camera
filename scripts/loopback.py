"""Optional local-only TCP bridge for browsers unable to reach the LAN.

Run on the viewing machine. No login, credential storage or changes to pairing.
The destination is fixed at startup. This program never binds to the LAN.
"""

import argparse
import asyncio
import ipaddress


async def copy(reader, writer, timeout=None):
    try:
        while data := await asyncio.wait_for(reader.read(65536), timeout):
            writer.write(data)
            await asyncio.wait_for(writer.drain(), 10)
    finally:
        writer.close()


async def relay(reader, writer, board):
    try:
        remote, outgoing = await asyncio.wait_for(asyncio.open_connection(board, 8890), 4)
        try:
            # A GET request sends nothing while an MJPEG response is streaming.
            await asyncio.gather(copy(reader, outgoing), copy(remote, writer, 30))
        finally:
            outgoing.close()
    except (OSError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()


async def run(board, port):
    listener = await asyncio.start_server(lambda r, w: relay(r, w, board), "127.0.0.1", port)
    print(f"SeeU local only · http://127.0.0.1:{port}/", flush=True)
    async with listener:
        await listener.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=ipaddress.IPv4Address)
    parser.add_argument("--port", default=18995, type=int)
    args = parser.parse_args()
    if not args.board.is_private or args.board.is_loopback or args.board.is_unspecified:
        parser.error("Provide the private IPv4 address of the camera board")
    try:
        asyncio.run(run(str(args.board), args.port))
    except KeyboardInterrupt:
        pass
