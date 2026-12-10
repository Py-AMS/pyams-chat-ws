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
Tests of pyams_chat_ws.app module
"""

__docformat__ = 'restructuredtext'

import asyncio
import json
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch

from pyams_chat_ws.app import ChatApp, DEFAULT_HEARTBEAT_INTERVAL
from pyams_chat_ws.tests import FakeWebSocket, REDIS_URL, new_app


HOST = 'http://example.com'


def new_message(payload=None, principals=('user:1',), host=HOST, source='user:0'):
    """Create a chat message"""
    message = {
        'host': host,
        'source': {'id': source},
        'recipients': {'principals': list(principals)},
        'payload': {'message': 'Hello!'} if payload is None else payload
    }
    if host is None:
        del message['host']
    return message


def redis_message(message):
    """Wrap message as received from Redis PubSub"""
    return {'type': 'message', 'channel': 'chat:main', 'data': json.dumps(message)}


async def wait_for(predicate, timeout=3.0):
    """Wait until given predicate is true"""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError('Timeout while waiting for condition')
        await asyncio.sleep(0.01)


class ChatAppTestCase(unittest.IsolatedAsyncioTestCase):
    """Chat application configuration test case"""

    async def test_default_routes(self):
        app = new_app()
        paths = [route.path for route in app.routes]
        self.assertEqual(paths, ['/monitor', '/ws/chat'])

    async def test_custom_routes(self):
        app = new_app({'monitor_endpoint': '/status', 'ws_endpoint': '/ws'})
        paths = [route.path for route in app.routes]
        self.assertEqual(paths, ['/status', '/ws'])

    async def test_redis_client(self):
        with patch('redis.asyncio.from_url') as from_url:
            app = ChatApp({'redis_host': REDIS_URL})
        from_url.assert_called_once_with(REDIS_URL, encoding='utf-8',
                                         decode_responses=True)
        self.assertIs(app.redis, from_url.return_value)


class SessionsTestCase(unittest.IsolatedAsyncioTestCase):
    """Sessions management test case"""

    async def test_add_session(self):
        app = new_app()
        ws = FakeWebSocket(('127.0.0.1', 1000))
        await app.add_session(ws)
        self.assertEqual(app.sessions, {
            id(ws): {
                'ws': ws,
                'host': HOST,
                'context': ws.user.context,
                'principal_id': 'user:1',
                'channels': ['chat:main']
            }
        })

    async def test_add_session_custom_channel(self):
        app = new_app({'channel_name': 'chat:custom'})
        ws = FakeWebSocket(('127.0.0.1', 1000))
        await app.add_session(ws)
        self.assertEqual(app.sessions[id(ws)]['channels'], ['chat:custom'])

    async def test_drop_session(self):
        app = new_app()
        ws1 = FakeWebSocket(('127.0.0.1', 1000))
        ws2 = FakeWebSocket(('127.0.0.1', 1001))
        await app.add_session(ws1)
        await app.add_session(ws2)
        app.drop_session(ws1)
        self.assertEqual(list(app.sessions), [id(ws2)])
        # dropping an unknown session is harmless
        app.drop_session(ws1)
        self.assertEqual(list(app.sessions), [id(ws2)])

    async def test_sessions_with_same_client_address(self):
        app = new_app()
        ws1 = FakeWebSocket(('127.0.0.1', 0), username='user:1')
        ws2 = FakeWebSocket(('127.0.0.1', 0), username='user:2')
        await app.add_session(ws1)
        await app.add_session(ws2)
        self.assertEqual(len(app.sessions), 2)
        app.drop_session(ws1)
        self.assertEqual(list(app.sessions), [id(ws2)])
        self.assertEqual(app.sessions[id(ws2)]['principal_id'], 'user:2')


class DispatchTestCase(unittest.IsolatedAsyncioTestCase):
    """Messages dispatch test case"""

    async def asyncSetUp(self):
        self.app = new_app({'notifications_key': 'chat:notifications'})
        self.ws1 = FakeWebSocket(('127.0.0.1', 1000), username='user:1',
                                 principals=('user:1', 'group:admins'))
        self.ws2 = FakeWebSocket(('127.0.0.1', 1001), username='user:2',
                                 principals=('user:2',))
        await self.app.add_session(self.ws1)
        await self.app.add_session(self.ws2)

    async def get_queue(self, host=HOST):
        data = await self.app.redis.lrange(f'chat:notifications::{host}', 0, -1)
        return [json.loads(item) for item in data]

    async def test_dispatch_to_recipients(self):
        message = new_message(principals=('user:1',))
        await self.app.dispatch(redis_message(message))
        self.ws1.send_json.assert_awaited_once_with(message['payload'])
        self.ws2.send_json.assert_not_awaited()

    async def test_dispatch_to_group(self):
        message = new_message(principals=('group:admins', 'user:2'))
        await self.app.dispatch(redis_message(message))
        self.ws1.send_json.assert_awaited_once_with(message['payload'])
        self.ws2.send_json.assert_awaited_once_with(message['payload'])

    async def test_dispatch_skips_emitter(self):
        message = new_message(principals=('user:1', 'user:2'), source='user:1')
        await self.app.dispatch(redis_message(message))
        self.ws1.send_json.assert_not_awaited()
        self.ws2.send_json.assert_awaited_once_with(message['payload'])

    async def test_dispatch_skips_other_hosts(self):
        message = new_message(principals=('user:1',), host='http://other.com')
        await self.app.dispatch(redis_message(message))
        self.ws1.send_json.assert_not_awaited()
        self.assertEqual(await self.get_queue('http://other.com'), [message])

    async def test_dispatch_skips_invalid_context(self):
        ws3 = FakeWebSocket(('127.0.0.1', 1002), username='user:3', context={})
        await self.app.add_session(ws3)
        message = new_message(principals=('user:1', 'user:3'))
        await self.app.dispatch(redis_message(message))
        ws3.send_json.assert_not_awaited()
        self.ws1.send_json.assert_awaited_once_with(message['payload'])

    async def test_dispatch_from_string(self):
        message = new_message()
        await self.app.dispatch(json.dumps(redis_message(message)))
        self.ws1.send_json.assert_awaited_once_with(message['payload'])

    async def test_dispatch_from_bytes(self):
        message = new_message()
        await self.app.dispatch(json.dumps(redis_message(message)).encode())
        self.ws1.send_json.assert_awaited_once_with(message['payload'])

    async def test_dispatch_from_dict_data(self):
        message = new_message()
        await self.app.dispatch({'data': message})
        self.ws1.send_json.assert_awaited_once_with(message['payload'])

    async def test_dispatch_invalid_messages(self):
        for message in ('not JSON', b'not JSON', {'data': 'not JSON'},
                        {'data': None}, {'data': ''}, {}):
            with self.subTest(message=message):
                await self.app.dispatch(message)
        self.ws1.send_json.assert_not_awaited()
        self.ws2.send_json.assert_not_awaited()
        self.assertEqual(await self.app.redis.keys('*'), [])

    async def test_dispatch_empty_payload(self):
        for payload in ({}, ''):
            message = new_message(payload=payload)
            await self.app.dispatch(redis_message(message))
        self.ws1.send_json.assert_not_awaited()
        self.assertEqual(await self.get_queue(), [])

    async def test_dispatch_without_recipients(self):
        message = new_message(principals=())
        await self.app.dispatch(redis_message(message))
        self.ws1.send_json.assert_not_awaited()
        self.ws2.send_json.assert_not_awaited()
        self.assertEqual(await self.get_queue(), [])

    async def test_notifications_queue(self):
        messages = [new_message(payload={'index': index}) for index in range(3)]
        for message in messages:
            await self.app.dispatch(redis_message(message))
        # last messages are stored first
        self.assertEqual(await self.get_queue(), messages[::-1])

    async def test_notifications_queue_length(self):
        self.app.config['notifications_length'] = 2
        messages = [new_message(payload={'index': index}) for index in range(5)]
        for message in messages:
            await self.app.dispatch(redis_message(message))
        self.assertEqual(await self.get_queue(), [messages[4], messages[3]])

    async def test_notifications_queue_default_length(self):
        for index in range(60):
            await self.app.dispatch(redis_message(new_message(payload={'index': index})))
        queue = await self.get_queue()
        self.assertEqual(len(queue), 50)
        self.assertEqual(queue[0]['payload'], {'index': 59})

    async def test_notifications_queue_without_host(self):
        message = new_message(host=None)
        await self.app.dispatch(redis_message(message))
        self.assertEqual(await self.get_queue('--'), [message])

    async def test_without_notifications_key(self):
        del self.app.config['notifications_key']
        message = new_message()
        await self.app.dispatch(redis_message(message))
        self.ws1.send_json.assert_awaited_once_with(message['payload'])
        self.assertEqual(await self.app.redis.keys('*'), [])


class HeartbeatTestCase(unittest.IsolatedAsyncioTestCase):
    """Heartbeat test case"""

    async def test_heartbeat(self):
        app = new_app()
        ws1 = FakeWebSocket(('127.0.0.1', 1000))
        ws2 = FakeWebSocket(('127.0.0.1', 1001))
        ws1.send_json.side_effect = RuntimeError('Connection closed')
        await app.add_session(ws1)
        await app.add_session(ws2)
        task = asyncio.create_task(app.start_heartbeat(0.01))
        try:
            # a failing session doesn't prevent other sessions to be notified
            await wait_for(lambda: ws2.send_json.await_count >= 2)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.assertGreaterEqual(ws1.send_json.await_count, 2)
        message = ws2.send_json.await_args.args[0]
        self.assertEqual(message['type'], 'heartbeat')
        timestamp = datetime.fromisoformat(message['payload']['timestamp'])
        self.assertIsNotNone(timestamp.tzinfo)


class LifespanTestCase(unittest.IsolatedAsyncioTestCase):
    """Application lifespan test case"""

    async def run_lifespan(self, config, expected):
        app = new_app(config)
        started = []
        cancelled = []

        def fake_task(name):
            async def run(*args):
                started.append((name, args))
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.append(name)
                    raise
            return run

        app.start_chat = fake_task('chat')
        app.start_heartbeat = fake_task('heartbeat')
        async with app.start_app(app):
            await wait_for(lambda: len(started) == expected)
            self.assertEqual(cancelled, [])
        return sorted(started), sorted(cancelled)

    async def test_default_heartbeat(self):
        started, cancelled = await self.run_lifespan({}, 2)
        self.assertEqual(started, [('chat', ()),
                                   ('heartbeat', (DEFAULT_HEARTBEAT_INTERVAL,))])
        self.assertEqual(cancelled, ['chat', 'heartbeat'])

    async def test_custom_heartbeat(self):
        started, _ = await self.run_lifespan({'heartbeat_interval': 5}, 2)
        self.assertIn(('heartbeat', (5,)), started)

    async def test_disabled_heartbeat(self):
        for interval in (0, -1, None):
            with self.subTest(interval=interval):
                started, cancelled = await self.run_lifespan(
                    {'heartbeat_interval': interval}, 1)
                self.assertEqual(started, [('chat', ())])
                self.assertEqual(cancelled, ['chat'])


class PubSubTestCase(unittest.IsolatedAsyncioTestCase):
    """Redis PubSub subscription test case"""

    async def check_subscription(self, config, channel):
        app = new_app(config)
        app.dispatch = AsyncMock()
        task = asyncio.create_task(app.start_chat())
        try:
            async def subscribed():
                return dict(await app.redis.pubsub_numsub(channel))[channel] > 0
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 3
            while not await subscribed():
                self.assertLess(loop.time(), deadline, 'Subscription timeout')
                await asyncio.sleep(0.01)
            await app.redis.publish(channel, 'message data')
            await wait_for(lambda: app.dispatch.await_count > 0)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        # subscription messages are ignored
        app.dispatch.assert_awaited_once()
        message = app.dispatch.await_args.args[0]
        self.assertEqual(message['type'], 'message')
        self.assertEqual(message['channel'], channel)
        self.assertEqual(message['data'], 'message data')

    async def test_default_channel(self):
        await self.check_subscription({}, 'chat:main')

    async def test_custom_channel(self):
        await self.check_subscription({'channel_name': 'chat:custom'}, 'chat:custom')


if __name__ == '__main__':
    unittest.main()
