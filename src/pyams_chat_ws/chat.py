#
# Copyright (c) 2015-2021 Thierry Florac <tflorac AT ulthar.net>
# All Rights Reserved.
#
# This software is subject to the provisions of the Zope Public License,
# Version 2.1 (ZPL).  A copy of the ZPL should accompany this distribution.
# THIS SOFTWARE IS PROVIDED "AS IS" AND ANY AND ALL EXPRESS OR IMPLIED
# WARRANTIES ARE DISCLAIMED, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
# WARRANTIES OF TITLE, MERCHANTABILITY, AGAINST INFRINGEMENT, AND FITNESS
# FOR A PARTICULAR PURPOSE.
#

"""PyAMS_chat_ws.chat module

This module defines a websocket endpoint used for chat.
"""

# pylint: disable=logging-fstring-interpolation

from starlette.authentication import UnauthenticatedUser
from starlette.endpoints import WebSocketEndpoint
from starlette.websockets import WebSocket

from pyams_chat_ws import LOGGER


__docformat__ = 'restructuredtext'


WS_CLOSE_AUTH_REFUSED = 4401
'''Close code sent when authentication is refused (invalid, expired or missing ticket)'''

WS_CLOSE_ORIGIN_REFUSED = 4403
'''Close code sent when connection origin is not allowed'''


class WSChatEndpoint(WebSocketEndpoint):
    """Main chat endpoint"""

    encoding = 'text'

    async def on_connect(self, ws: WebSocket):  # pylint: disable=arguments-renamed
        """Websocket connection handler

        The connection is accepted before being closed, so that the client receives the
        close code (a connection refused during handshake is only seen as 1006 by browsers).
        """
        LOGGER.debug(f'Accepting connection {ws}...')
        await ws.accept()
        app = self.scope.get('app', None)
        allowed_origins = app.config.get('allowed_origins') if app is not None else None
        if allowed_origins and (ws.headers.get('origin') not in allowed_origins):
            LOGGER.debug(f'Origin {ws.headers.get("origin")} not allowed, closing connection...')
            await ws.close(WS_CLOSE_ORIGIN_REFUSED)
            return
        if 'authenticated' not in ws.auth.scopes:
            LOGGER.debug('Unauthenticated connection, closing...')
            await ws.close(WS_CLOSE_AUTH_REFUSED)
            return
        if app is not None:
            LOGGER.debug(f'Adding user session for {ws.user.username}...')
            await app.add_session(ws)

    async def on_disconnect(self, ws: WebSocket, close_code: int):  # pylint: disable=arguments-renamed
        """Websocket disconnection handler"""
        app = self.scope.get('app', None)
        if app is not None:
            if isinstance(ws.user, UnauthenticatedUser):
                LOGGER.debug(f'Dropping session for unauthenticated user...')
            else:
                LOGGER.debug(f'Dropping user session for {ws.user.username}...')
            app.drop_session(ws)

    async def on_receive(self, ws: WebSocket, data):  # pylint: disable=arguments-renamed
        """Websocket message handler"""
        LOGGER.debug(f'Received message: {data}')
        if data == 'PING':
            await ws.send_text('PONG')
            return
        if 'authenticated' in ws.auth.scopes:
            app = self.scope.get('app', None)
            if app is not None:
                await app.dispatch(data)
