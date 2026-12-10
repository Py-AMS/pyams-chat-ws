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
Tests of pyams_chat_ws.monitor module
"""

__docformat__ = 'restructuredtext'

import sys
import unittest

from starlette.testclient import TestClient

from pyams_chat_ws.tests import create_test_application


class MonitorTestCase(unittest.TestCase):
    """Monitoring endpoint test case"""

    def test_monitor(self):
        app = create_test_application()
        client = TestClient(app)
        response = client.get('/monitor')
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result['status'], 'OK')
        self.assertEqual(result['sessions_count'], 0)
        server = result['server'].split(' ')
        self.assertEqual(server[0],
                         f'Python/{sys.version_info.major}.{sys.version_info.minor}')
        self.assertEqual([item.split('/')[0] for item in server],
                         ['Python', 'websockets', 'Starlette', 'PyAMS-chat-ws'])

    def test_sessions_count(self):
        app = create_test_application()
        app.sessions.update({1: {}, 2: {}})
        result = TestClient(app).get('/monitor').json()
        self.assertEqual(result['sessions_count'], 2)

    def test_custom_endpoint(self):
        app = create_test_application({'monitor_endpoint': '/status'})
        client = TestClient(app)
        self.assertEqual(client.get('/status').json()['status'], 'OK')
        self.assertEqual(client.get('/monitor').status_code, 404)

    def test_post_not_allowed(self):
        client = TestClient(create_test_application())
        self.assertEqual(client.post('/monitor').status_code, 405)


if __name__ == '__main__':
    unittest.main()
