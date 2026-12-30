"""stzb_server: parse, store and aggregate STZB battle reports on the server side.

The clients only slice frames and decode bodies; every business field mapping happens here,
so a game update is fixed in one place instead of in every client.
"""

__version__ = "0.1.0"
