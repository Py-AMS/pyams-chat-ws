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
Tests of pyams_chat_ws.chat module

These tests use the complete application, including authentication middleware.
"""

__docformat__ = 'restructuredtext'

import json
import unittest

import fakeredis
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from pyams_chat_ws.auth import DEFAULT_TICKET_PREFIX
from pyams_chat_ws.chat import WS_CLOSE_AUTH_REFUSED, WS_CLOSE_ORIGIN_REFUSED
from pyams_chat_ws.tests import create_test_application


HOST = 'http://example.com'


class BaseWSChatTestCase(unittest.TestCase):
    """Base websocket chat endpoint test case"""

    config = {
        'heartbeat_interval': 0
    }

    def setUp(self):
        self.server = fakeredis.FakeServer()
        self.redis = fakeredis.FakeRedis(server=self.server, decode_responses=True)
        self.app = create_test_application(self.config, self.server)
        self.client = TestClient(self.app)

    def add_ticket(self, ticket, username, principals=None, host=HOST):
        self.redis.set(f'{DEFAULT_TICKET_PREFIX}{ticket}', json.dumps({
            'principal_id': username,
            'host': host,
            'context': {
                'principal': {
                    'id': username,
                    'principals': principals or [username]
                }
            }
        }))

    def connect(self, ticket=None, origin=HOST, path='/ws/chat'):
        url = f'{path}?ticket={ticket}' if ticket else path
        headers = {'origin': origin} if origin else {}
        return self.client.websocket_connect(url, headers=headers)

    def assert_closed(self, ws, code):
        with self.assertRaises(WebSocketDisconnect) as context:
            ws.receive_text()
        self.assertEqual(context.exception.code, code)


class WSChatTestCase(BaseWSChatTestCase):
    """Websocket chat endpoint test case"""

    def test_connection(self):
        self.add_ticket('ticket1', 'user:1')
        with self.connect('ticket1') as ws:
            ws.send_text('PING')
            self.assertEqual(ws.receive_text(), 'PONG')
            self.assertEqual(len(self.app.sessions), 1)
            session = next(iter(self.app.sessions.values()))
            self.assertEqual(session['principal_id'], 'user:1')
            self.assertEqual(session['host'], HOST)
            self.assertEqual(session['context']['principal']['principals'], ['user:1'])
        self.assertEqual(self.app.sessions, {})

    def test_missing_ticket(self):
        with self.connect() as ws:
            self.assert_closed(ws, WS_CLOSE_AUTH_REFUSED)
        self.assertEqual(self.app.sessions, {})

    def test_invalid_ticket(self):
        with self.connect('unknown') as ws:
            self.assert_closed(ws, WS_CLOSE_AUTH_REFUSED)
        self.assertEqual(self.app.sessions, {})

    def test_replayed_ticket(self):
        self.add_ticket('ticket1', 'user:1')
        with self.connect('ticket1') as ws:
            ws.send_text('PING')
            self.assertEqual(ws.receive_text(), 'PONG')
        with self.connect('ticket1') as ws:
            self.assert_closed(ws, WS_CLOSE_AUTH_REFUSED)

    def test_ticket_origin_mismatch(self):
        self.add_ticket('ticket1', 'user:1')
        with self.connect('ticket1', origin='http://evil.com') as ws:
            self.assert_closed(ws, WS_CLOSE_AUTH_REFUSED)
        self.assertEqual(self.app.sessions, {})

    def test_message_dispatch(self):
        self.add_ticket('ticket1', 'user:1')
        self.add_ticket('ticket2', 'user:2', principals=['user:2', 'group:admins'])
        # both connections share the same client address
        with self.connect('ticket1') as ws1, self.connect('ticket2') as ws2:
            # make sure that both sessions are registered
            for ws in (ws1, ws2):
                ws.send_text('PING')
                self.assertEqual(ws.receive_text(), 'PONG')
            self.assertEqual(len(self.app.sessions), 2)
            ws1.send_text(json.dumps({
                'data': {
                    'host': HOST,
                    'source': {'id': 'user:1'},
                    'recipients': {'principals': ['user:1', 'group:admins']},
                    'payload': {'message': 'Hello!'}
                }
            }))
            # emitter doesn't receive its own message
            self.assertEqual(ws2.receive_json(), {'message': 'Hello!'})
            ws1.send_text('PING')
            self.assertEqual(ws1.receive_text(), 'PONG')

    def test_invalid_message(self):
        self.add_ticket('ticket1', 'user:1')
        with self.connect('ticket1') as ws:
            ws.send_text('not JSON')
            ws.send_text('PING')
            self.assertEqual(ws.receive_text(), 'PONG')


class WSChatOriginsTestCase(BaseWSChatTestCase):
    """Websocket chat endpoint test case, with allowed origins"""

    config = {
        'heartbeat_interval': 0,
        'allowed_origins': [HOST, 'http://other.com']
    }

    def test_origin_not_allowed(self):
        self.add_ticket('ticket1', 'user:1', host='http://evil.com')
        with self.connect('ticket1', origin='http://evil.com') as ws:
            self.assert_closed(ws, WS_CLOSE_ORIGIN_REFUSED)
        self.assertEqual(self.app.sessions, {})

    def test_missing_origin(self):
        self.add_ticket('ticket1', 'user:1', host=None)
        with self.connect('ticket1', origin=None) as ws:
            self.assert_closed(ws, WS_CLOSE_ORIGIN_REFUSED)

    def test_origin_checked_before_authentication(self):
        with self.connect(origin='http://evil.com') as ws:
            self.assert_closed(ws, WS_CLOSE_ORIGIN_REFUSED)

    def test_other_allowed_origin(self):
        self.add_ticket('ticket1', 'user:1', host='http://other.com')
        with self.connect('ticket1', origin='http://other.com') as ws:
            ws.send_text('PING')
            self.assertEqual(ws.receive_text(), 'PONG')


class WSChatLifespanTestCase(unittest.TestCase):
    """Websocket chat test case, including application lifespan"""

    def setUp(self):
        self.server = fakeredis.FakeServer()
        self.redis = fakeredis.FakeRedis(server=self.server, decode_responses=True)

    def connect(self, client, username):
        self.redis.set(f'{DEFAULT_TICKET_PREFIX}{username}', json.dumps({
            'principal_id': username,
            'host': HOST,
            'context': {'principal': {'id': username, 'principals': [username]}}
        }))
        return client.websocket_connect(f'/ws/chat?ticket={username}',
                                        headers={'origin': HOST})

    def test_redis_notification(self):
        app = create_test_application({
            'heartbeat_interval': 0,
            'notifications_key': 'chat:notifications'
        }, self.server)
        message = {
            'host': HOST,
            'source': {'id': 'system:admin'},
            'recipients': {'principals': ['user:1']},
            'payload': {'message': 'Hello!'}
        }
        with TestClient(app) as client, self.connect(client, 'user:1') as ws:
            ws.send_text('PING')
            self.assertEqual(ws.receive_text(), 'PONG')
            self.redis.publish('chat:main', json.dumps(message))
            self.assertEqual(ws.receive_json(), {'message': 'Hello!'})
        self.assertEqual(self.redis.lrange(f'chat:notifications::{HOST}', 0, -1),
                         [json.dumps(message)])

    def test_heartbeat(self):
        app = create_test_application({'heartbeat_interval': 0.05}, self.server)
        with TestClient(app) as client, self.connect(client, 'user:1') as ws:
            message = ws.receive_json()
        self.assertEqual(message['type'], 'heartbeat')
        self.assertIn('timestamp', message['payload'])


if __name__ == '__main__':
    unittest.main()
