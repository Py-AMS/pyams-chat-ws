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
Generic test helpers for pyams_chat_ws
"""

__docformat__ = 'restructuredtext'

import asyncio
from unittest.mock import AsyncMock, patch

import fakeredis

from pyams_chat_ws.app import ChatApp
from pyams_chat_ws.webapp import create_application


REDIS_URL = 'redis://localhost:6379/0'


def new_redis(server):
    """Create a new fake async Redis client bound to given fake server"""
    return fakeredis.FakeAsyncRedis(server=server, decode_responses=True)


async def _create_lock():
    return asyncio.Lock()


def new_lock():
    """Create a new asyncio lock

    With Python 3.9, a lock can't be created without a current event loop.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_create_lock())
    return asyncio.Lock()


def new_app(config=None, server=None):
    """Create a chat application using a fake Redis server

    Sessions and sessions lock are defined as class attributes, so they are
    reset on the instance to isolate tests.
    """
    config = {'redis_host': REDIS_URL, **(config or {})}
    app = ChatApp(config)
    app.redis = new_redis(server or fakeredis.FakeServer())
    app.sessions = {}
    app.sessions_lock = new_lock()
    return app


def create_test_application(config=None, server=None):
    """Create a complete application, including authentication, using a fake Redis server"""
    server = server or fakeredis.FakeServer()
    config = {'redis_host': REDIS_URL, **(config or {})}
    with patch('redis.asyncio.from_url', lambda *args, **kwargs: new_redis(server)):
        app = asyncio.run(create_application(config))
    app.sessions = {}
    app.sessions_lock = new_lock()
    return app


class FakeUser:
    """Fake authenticated user"""

    def __init__(self, username, context=None):
        self.username = username
        self.context = context if context is not None else {}


class FakeWebSocket:
    """Fake websocket, recording sent messages"""

    def __init__(self, client, origin='http://example.com', username='user:1',
                 principals=('user:1',), context=None):
        self.client = client
        self.headers = {'origin': origin} if origin else {}
        if context is None:
            context = {'principal': {'id': username, 'principals': list(principals)}}
        self.user = FakeUser(username, context)
        self.send_json = AsyncMock()
