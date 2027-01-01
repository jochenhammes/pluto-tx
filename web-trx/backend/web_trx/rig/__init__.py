"""One "rig" = one process that owns a session backend (GNU Radio flowgraphs).

The server process only talks to a RigBackend (proxy.py), which looks like any other SessionBackend. Flowgraphs can
therefore neither stall the control channel, the audio or the waterfall of the server, and a second receiver is simply a
second rig. The worker side is worker.py.
"""
