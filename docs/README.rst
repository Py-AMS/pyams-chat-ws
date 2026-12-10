=====================
PyAMS_chat WS package
=====================

.. contents::


What is PyAMS?
==============

PyAMS (Pyramid Application Management Suite) is a small suite of packages written for applications
and content management with the Pyramid framework.

**PyAMS** is actually mainly used to manage web sites through content management applications (CMS,
see PyAMS_content package), but many features are generic and can be used inside any kind of web
application.

All PyAMS documentation is available on `ReadTheDocs <https://pyams.readthedocs.io>`_; source code
is available on `Gitlab <https://gitlab.com/pyams>`_ and pushed to `Github
<https://github.com/py-ams>`_. Doctests are available in the *doctests* source folder.


What is PyAMS chat WS?
======================

PyAMS_chat_WS is an async WebSocket server based on Starlette, which can be deployed using GUnicorn
and Uvicorn.

It relies on a Redis server's channel to which it subscribes to get messages which are dispatched
against WebSockets clients.

Messages are sent by applications using PyAMS_chat package.


Authentication
==============

A browser can't provide an *Authorization* header when opening a WebSocket connection, so
authentication relies on short-lived, single-use **tickets**:

1. the client requests a ticket from the PyAMS application REST API provided by PyAMS_chat
   (*GET /api/chat/ws-ticket*, authenticated with the JWT access token like any other API call);
   the application stores the ticket in the shared Redis server (key *ticket_prefix* + ticket),
   with the principal ID, its chat context and the requesting host, for a few seconds;

2. the client opens the WebSocket connection with the ticket in the query string
   (*wss://chat.example.com/ws/chat?ticket=...*);

3. the server consumes the ticket atomically from Redis (it can't be replayed), and checks that
   the connection *Origin* header matches the host for which the ticket was issued.

When the ticket is missing, invalid or expired, the connection is closed with the **4401** code,
so that the client can request a new ticket; a connection from an origin which is not included in
the *allowed_origins* setting is closed with the **4403** code.

The MyAMS client (*WebSocketManager*) implements this protocol natively, using these
*app-config* settings (dedicated *chat* entry, provided by the *pyams_chat* package)::

    "chat": {
        "wsUrl": "wss://chat.example.com/ws/chat",
        "ticketUrl": "https://www.example.com/api/chat/ws-ticket",
        "heartbeatTimeout": 75000
    }


Configuration
=============

The server is configured with a JSON file (see *docs/config.json*):

- *monitor_endpoint*: path of the monitoring HTTP endpoint (default: */monitor*)
- *ws_endpoint*: path of the WebSocket endpoint (default: */ws/chat*)
- *allowed_origins*: optional list of allowed connection origins
- *heartbeat_interval*: interval, in seconds, between heartbeat messages
  (*{"type": "heartbeat", "payload": {"timestamp": "..."}}*) sent to every connection; they keep
  connections alive through proxies, and allow clients to detect dropped connections (default:
  30, 0 to disable)
- *redis_host*: Redis server URL
- *ticket_prefix*: Redis key prefix of WebSocket tickets; must match the
  *pyams_chat.ws_ticket_prefix* setting of the PyAMS application (default: *chat:ws-ticket:*)
- *channel_name*: Redis PubSub channel name (default: *chat:main*)
- *notifications_key*, *notifications_length*: Redis list storing the last notifications
- *apm_\**: optional ElasticAPM settings
