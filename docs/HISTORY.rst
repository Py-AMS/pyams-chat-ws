Changelog
=========

3.0.2
-----
 - updated sequence diagram

3.0.1
-----
 - added tests to Gitlab CI

3.0.0
-----
 - updated Python support for versions 3.9 to 3.15
 - migrated to PyAMS v3
 - replaced JWT authentication provided in *Sec-WebSocket-Protocol* header by single-use
   tickets provided in query string and stored in Redis by PyAMS_chat; user chat context is
   provided by the ticket, so *ws_protocol*, *jwt_authority*, *jwt_header*, *context_url* and
   *ssl_verify* settings, as well as *httpx* dependency, were removed
 - unauthenticated connections are closed with 4401 code instead of receiving a *logout* message
 - added *allowed_origins* setting (connections from other origins are closed with 4403 code)
 - added periodic heartbeat messages (*heartbeat_interval* setting)
 - added unit tests

2.0.2
-----
 - removed principals IDs from notifications messages
 - added support for Python 3.12

2.0.1
-----
 - added asyncio context manager to application
 - removed aioredis dependency

2.0.0
-----
 - upgraded to Pyramid 2.0

1.1.7
-----
 - updated packaging

1.1.6
-----
 - remove targets list from dispatched messages
 - added support for Python 3.10 and 3.11

1.1.5
-----
 - merge avec origin/master

1.1.4
-----
 - added configuration option to disable SSL certificates verification
 - updated logging

1.1.3
-----
 - updated package dependencies

1.1.2
-----
 - updated package dependencies

1.1.1
-----
 - updated package dependencies

1.1.0
-----
 - added HTTP monitoring endpoint
 - added Elastic-APM support
 - added configuration file example

1.0.0
-----
 - initial release
