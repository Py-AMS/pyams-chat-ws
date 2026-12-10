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

"""PyAMS_chat_ws.auth module

This module provides the ticket authentication backend.

A websocket connection can't carry an *Authorization* header from a browser; the client
first requests a short-lived, single-use ticket from the PyAMS application (using its JWT
access token), and provides this ticket in the *ticket* query string parameter of the
websocket URL.

The PyAMS application stores the ticket in the shared Redis server, with the user chat
context; the ticket is consumed atomically by this backend, so it can't be replayed.
"""

# pylint: disable=logging-fstring-interpolation

import json

from starlette.authentication import AuthCredentials, AuthenticationBackend, SimpleUser
from starlette.requests import HTTPConnection

from pyams_chat_ws import LOGGER


__docformat__ = 'restructuredtext'


DEFAULT_TICKET_PREFIX = 'chat:ws-ticket:'
'''Default Redis key prefix of websocket tickets'''

TICKET_PARAM = 'ticket'
'''Query string parameter used to provide the websocket ticket'''

MAX_TICKET_LENGTH = 256
'''Maximum accepted ticket length'''


class TicketUser(SimpleUser):
    """Ticket authenticated user

    The user chat context and origin host are provided by the ticket.
    """

    def __init__(self, username: str, context: dict, host: str = None):
        super().__init__(username)
        self.context = context
        self.host = host


class TicketAuthenticationBackend(AuthenticationBackend):
    """Websocket ticket authentication backend"""

    def __init__(self, config: dict, redis):
        super().__init__()
        self.config = config
        self.redis = redis
        self.prefix = config.get('ticket_prefix', DEFAULT_TICKET_PREFIX)

    async def consume_ticket(self, ticket: str):
        """Get and delete ticket data atomically from Redis"""
        key = f'{self.prefix}{ticket}'
        async with self.redis.pipeline(transaction=True) as pipe:
            data, _ = await pipe.get(key).delete(key).execute()
        return data

    async def authenticate(self, conn: HTTPConnection):  # pylint: disable=arguments-renamed
        """Connection authentication"""
        ticket = conn.query_params.get(TICKET_PARAM)
        if not ticket:
            LOGGER.debug('No websocket ticket, authentication refused!')
            return None
        if len(ticket) > MAX_TICKET_LENGTH:
            LOGGER.debug('Invalid websocket ticket, authentication refused!')
            return None
        data = await self.consume_ticket(ticket)
        if not data:
            LOGGER.debug('Unknown or expired websocket ticket, authentication refused!')
            return None
        try:
            data = json.loads(data)
            username = data['principal_id']
        except (ValueError, TypeError, KeyError):
            LOGGER.debug('Invalid websocket ticket data, authentication refused!')
            return None
        # a ticket is bound to the origin of the page which requested it
        host = data.get('host')
        origin = conn.headers.get('origin')
        if host and (origin != host):
            LOGGER.debug(f'Websocket origin {origin} doesn\'t match ticket host {host}, '
                         f'authentication refused!')
            return None
        LOGGER.debug(f'Websocket ticket username: {username}')
        return AuthCredentials(['authenticated']), \
            TicketUser(username, data.get('context') or {}, host)
