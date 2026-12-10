#
# Copyright (c) 2015-2026 Thierry Florac <tflorac AT ulthar.net>
# All Rights Reserved.
#
# This software is subject to the provisions of the Zope Public License,
# Version 2.1 (ZPL).  A copy of the ZPL should accompany this distribution.
# THIS SOFTWARE IS PROVIDED "AS IS" AND ANY AND ALL EXPRESS OR IMPLIED
# WARRANTIES ARE DISCLAIMED, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
# WARRANTIES OF TITLE, MERCHANTABILITY, AGAINST INFRINGEMENT, AND FITNESS
# FOR A PARTICULAR PURPOSE.
#

"""
Tests of pyams_chat_ws.auth module
"""

__docformat__ = 'restructuredtext'

import json
import unittest

import fakeredis
from starlette.requests import HTTPConnection

from pyams_chat_ws.auth import DEFAULT_TICKET_PREFIX, MAX_TICKET_LENGTH, \
    TicketAuthenticationBackend, TicketUser
from pyams_chat_ws.tests import new_redis


def new_connection(ticket=None, origin=None):
    """Create a websocket connection with given ticket and origin"""
    headers = []
    if origin:
        headers.append((b'origin', origin.encode()))
    query = f'ticket={ticket}' if ticket is not None else ''
    return HTTPConnection({
        'type': 'websocket',
        'path': '/ws/chat',
        'query_string': query.encode(),
        'headers': headers
    })


class TicketAuthenticationTestCase(unittest.IsolatedAsyncioTestCase):
    """Ticket authentication backend test case"""

    def setUp(self):
        self.redis = new_redis(fakeredis.FakeServer())
        self.backend = TicketAuthenticationBackend({}, self.redis)

    async def add_ticket(self, ticket, data, prefix=DEFAULT_TICKET_PREFIX):
        if not isinstance(data, str):
            data = json.dumps(data)
        await self.redis.set(f'{prefix}{ticket}', data)

    async def test_valid_ticket(self):
        context = {'principal': {'id': 'user:1', 'principals': ['user:1']}}
        await self.add_ticket('abc', {
            'principal_id': 'user:1',
            'host': 'http://example.com',
            'context': context
        })
        result = await self.backend.authenticate(
            new_connection('abc', origin='http://example.com'))
        self.assertIsNotNone(result)
        credentials, user = result
        self.assertEqual(credentials.scopes, ['authenticated'])
        self.assertIsInstance(user, TicketUser)
        self.assertEqual(user.username, 'user:1')
        self.assertTrue(user.is_authenticated)
        self.assertEqual(user.context, context)
        self.assertEqual(user.host, 'http://example.com')

    async def test_ticket_is_single_use(self):
        await self.add_ticket('abc', {'principal_id': 'user:1'})
        self.assertIsNotNone(await self.backend.authenticate(new_connection('abc')))
        self.assertIsNone(await self.redis.get(f'{DEFAULT_TICKET_PREFIX}abc'))
        self.assertIsNone(await self.backend.authenticate(new_connection('abc')))

    async def test_ticket_without_host_and_context(self):
        await self.add_ticket('abc', {'principal_id': 'user:1'})
        _, user = await self.backend.authenticate(
            new_connection('abc', origin='http://other.com'))
        self.assertEqual(user.context, {})
        self.assertIsNone(user.host)

    async def test_missing_ticket(self):
        self.assertIsNone(await self.backend.authenticate(new_connection()))
        self.assertIsNone(await self.backend.authenticate(new_connection('')))

    async def test_too_long_ticket(self):
        ticket = 'a' * (MAX_TICKET_LENGTH + 1)
        await self.add_ticket(ticket, {'principal_id': 'user:1'})
        self.assertIsNone(await self.backend.authenticate(new_connection(ticket)))
        # ticket is not consumed
        self.assertIsNotNone(await self.redis.get(f'{DEFAULT_TICKET_PREFIX}{ticket}'))

    async def test_max_length_ticket(self):
        ticket = 'a' * MAX_TICKET_LENGTH
        await self.add_ticket(ticket, {'principal_id': 'user:1'})
        self.assertIsNotNone(await self.backend.authenticate(new_connection(ticket)))

    async def test_unknown_ticket(self):
        self.assertIsNone(await self.backend.authenticate(new_connection('unknown')))

    async def test_invalid_json_data(self):
        await self.add_ticket('abc', 'not a JSON value')
        self.assertIsNone(await self.backend.authenticate(new_connection('abc')))

    async def test_invalid_data_type(self):
        await self.add_ticket('abc', json.dumps(['user:1']))
        self.assertIsNone(await self.backend.authenticate(new_connection('abc')))

    async def test_missing_principal_id(self):
        await self.add_ticket('abc', {'context': {}})
        self.assertIsNone(await self.backend.authenticate(new_connection('abc')))

    async def test_origin_mismatch(self):
        await self.add_ticket('abc', {'principal_id': 'user:1',
                                      'host': 'http://example.com'})
        self.assertIsNone(await self.backend.authenticate(
            new_connection('abc', origin='http://evil.com')))
        # ticket is consumed anyway
        self.assertIsNone(await self.redis.get(f'{DEFAULT_TICKET_PREFIX}abc'))

    async def test_missing_origin_with_host(self):
        await self.add_ticket('abc', {'principal_id': 'user:1',
                                      'host': 'http://example.com'})
        self.assertIsNone(await self.backend.authenticate(new_connection('abc')))

    async def test_custom_prefix(self):
        backend = TicketAuthenticationBackend({'ticket_prefix': 'custom:'}, self.redis)
        await self.add_ticket('abc', {'principal_id': 'user:1'})
        self.assertIsNone(await backend.authenticate(new_connection('abc')))
        await self.add_ticket('abc', {'principal_id': 'user:1'}, prefix='custom:')
        self.assertIsNotNone(await backend.authenticate(new_connection('abc')))


if __name__ == '__main__':
    unittest.main()
