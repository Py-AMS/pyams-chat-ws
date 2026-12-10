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
Tests of pyams_chat_ws.webapp module
"""

__docformat__ = 'restructuredtext'

import unittest
from unittest.mock import Mock, patch

import fakeredis
from starlette.middleware.authentication import AuthenticationMiddleware

from pyams_chat_ws import webapp
from pyams_chat_ws.app import ChatApp
from pyams_chat_ws.auth import TicketAuthenticationBackend
from pyams_chat_ws.tests import new_redis


class CreateApplicationTestCase(unittest.IsolatedAsyncioTestCase):
    """Application factory test case"""

    async def create(self, config):
        server = fakeredis.FakeServer()
        with patch('redis.asyncio.from_url', lambda *args, **kwargs: new_redis(server)):
            return await webapp.create_application(config)

    def get_middleware(self, app, cls):
        return [middleware for middleware in app.user_middleware
                if middleware.cls is cls]

    async def test_authentication(self):
        config = {'ticket_prefix': 'custom:'}
        app = await self.create(config)
        self.assertIsInstance(app, ChatApp)
        self.assertIs(app.config, config)
        middlewares = self.get_middleware(app, AuthenticationMiddleware)
        self.assertEqual(len(middlewares), 1)
        backend = middlewares[0].kwargs['backend']
        self.assertIsInstance(backend, TicketAuthenticationBackend)
        self.assertIs(backend.redis, app.redis)
        self.assertEqual(backend.prefix, 'custom:')

    async def test_apm(self):
        apm_class = Mock()
        make_client = Mock()
        apm_config = {'SERVICE_NAME': 'chat'}
        config = {'apm': apm_config}
        with patch.object(webapp, 'ElasticAPM', apm_class), \
                patch.object(webapp, 'make_apm_client', make_client):
            app = await self.create(config)
        make_client.assert_called_once_with(apm_config)
        self.assertNotIn('apm', config)
        middlewares = self.get_middleware(app, apm_class)
        self.assertEqual(len(middlewares), 1)
        self.assertIs(middlewares[0].kwargs['client'], make_client.return_value)

    async def test_empty_apm_config(self):
        make_client = Mock()
        with patch.object(webapp, 'ElasticAPM', Mock()), \
                patch.object(webapp, 'make_apm_client', make_client):
            app = await self.create({'apm': {}})
            await self.create({})
        make_client.assert_not_called()
        self.assertEqual(len(app.user_middleware), 1)

    async def test_apm_not_installed(self):
        config = {'apm': {'SERVICE_NAME': 'chat'}}
        with patch.object(webapp, 'ElasticAPM', None):
            app = await self.create(config)
        self.assertIn('apm', config)
        self.assertEqual(len(app.user_middleware), 1)


if __name__ == '__main__':
    unittest.main()
