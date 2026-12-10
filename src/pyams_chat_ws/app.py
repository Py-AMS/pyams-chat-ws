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

"""PyAMS_chat_ws.server module

This module defines main chat server application.
"""

# pylint: disable=logging-fstring-interpolation

import asyncio
import contextlib
import json
from datetime import datetime, timezone

import async_timeout
import redis
from starlette.applications import Starlette
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket

from pyams_chat_ws import LOGGER
from pyams_chat_ws.chat import WSChatEndpoint
from pyams_chat_ws.monitor import MonitorEndpoint


__docformat__ = 'restructuredtext'


DEFAULT_HEARTBEAT_INTERVAL = 30
'''Default interval between heartbeat messages, in seconds (0 to disable)'''


class ChatApp(Starlette):
    """Main chat application"""

    redis = None

    sessions = {}
    sessions_lock = asyncio.Lock()

    def __init__(self, config):
        self.config = config
        self.redis = redis.asyncio.from_url(config.get('redis_host'),
                                            encoding='utf-8',
                                            decode_responses=True)
        super().__init__(routes=[
            Route(config.get('monitor_endpoint', '/monitor'),
                  MonitorEndpoint),
            WebSocketRoute(config.get('ws_endpoint', "/ws/chat"),
                           WSChatEndpoint)
        ], lifespan=self.start_app)

    @contextlib.asynccontextmanager
    async def start_app(self, app):  # pylint: disable=unused-argument
        """Application lifespan handler"""
        tasks = [asyncio.create_task(self.start_chat())]
        interval = self.config.get('heartbeat_interval', DEFAULT_HEARTBEAT_INTERVAL)
        if interval and (interval > 0):
            tasks.append(asyncio.create_task(self.start_heartbeat(interval)))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def start_heartbeat(self, interval):
        """Periodically send a heartbeat message to every session

        This message keeps the connection alive through proxies, and allows clients to
        detect a silently dropped connection (see MyAMS *api.wsHeartbeatTimeout* setting).
        """
        LOGGER.debug(f'>>> Starting heartbeat every {interval} seconds...')
        while True:
            await asyncio.sleep(interval)
            message = {
                'type': 'heartbeat',
                'payload': {
                    'timestamp': datetime.now(timezone.utc).isoformat()
                }
            }
            async with self.sessions_lock:
                sessions = list(self.sessions.values())
            for session in sessions:
                try:
                    await session['ws'].send_json(message)
                except Exception:  # pylint: disable=broad-except
                    LOGGER.debug(f'  > heartbeat failed for {session["ws"].client}')

    async def start_chat(self):
        """Chat application starter"""
        LOGGER.debug('>>> Starting Redis channel subscription...')
        async with self.redis.pubsub() as psub:
            LOGGER.debug(f'  > Getting subscription chanel...')
            chanel_name = self.config.get('channel_name', "chat:main")
            await psub.subscribe(chanel_name)
            LOGGER.debug(f'  > Subscribed to chanel: {chanel_name}')
            while True:
                try:
                    async with async_timeout.timeout(1):
                        msg = await psub.get_message(ignore_subscribe_messages=True)
                        if msg is not None:
                            LOGGER.debug(f'>>> Loaded Redis message: {msg!r}')
                            await self.dispatch(msg)
                    await asyncio.sleep(0.01)
                except asyncio.TimeoutError:
                    pass

    async def add_session(self, ws: WebSocket):  # pylint: disable=invalid-name
        """Add session from given websocket

        The user chat context is provided by the authentication ticket.

        Sessions are indexed by websocket identity, and not by client address: several
        connections can share the same address (for example behind a reverse proxy, where
        the client port is not known).
        """
        LOGGER.debug('>>> Adding new websocket session...')
        LOGGER.debug(f'  > client: {ws.client}')
        context = ws.user.context
        LOGGER.debug(f'  > context data: {context}')
        async with self.sessions_lock:
            self.sessions[id(ws)] = {
                'ws': ws,
                'host': ws.headers.get('origin'),
                'context': context,
                'principal_id': ws.user.username,
                'channels': [self.config.get('channel_name', "chat:main")]
            }
            LOGGER.debug(f'>>> users sessions count: {len(self.sessions)}')

    def drop_session(self, ws: WebSocket):  # pylint: disable=invalid-name
        """Drop session from given websocket"""
        LOGGER.debug(f'>>> dropping session for {ws.client}...')
        self.sessions.pop(id(ws), None)

    async def dispatch(self, message):
        """Dispatch received message"""
        LOGGER.debug(">>> dispatching message...")
        if isinstance(message, (str, bytes)):
            try:
                message = json.loads(message)
            except ValueError:
                return
        message = message.get('data')
        if isinstance(message, (str, bytes)):
            try:
                message = json.loads(message)
            except ValueError:
                return
        if message:
            payload = message.get('payload', None)
            if not payload:
                LOGGER.debug(f"  > skipping message with empty payload")
                return
            principals = set(message.get('recipients', {}).get('principals', []))
            if principals:
                async with self.sessions_lock:
                    for session in self.sessions.values():
                        LOGGER.debug(f"  > checking session: {session}")
                        # don't send messages to other hosts
                        if session['host'] != message.get('host'):
                            LOGGER.debug(f"   > skipping message for session {session['ws'].client} (host mismatch)")
                            continue
                        # don't send messages to message emitter
                        if session['principal_id'] == message.get('source', {}).get('id', None):
                            LOGGER.debug(f"   > skipping message for session {session['ws'].client} (emitter)")
                            continue
                        # filter message targets
                        try:
                            if set(session['context']['principal']['principals']) & principals:
                                LOGGER.debug(f"  > sending message: {payload}")
                                await session['ws'].send_json(payload)
                        except KeyError:
                            continue
                # update Redis notifications queue
                cache_key = self.config.get('notifications_key')
                if cache_key:
                    cache_key = f"{cache_key}::{message.get('host', '--')}"
                    cache_length = self.config.get('notifications_length', 50)
                    LOGGER.debug(f"   > adding message to Redis queue {cache_key}")
                    async with self.redis.pipeline(transaction=True) as pipe:
                        await pipe \
                            .lpush(cache_key, json.dumps(message)) \
                            .ltrim(cache_key, 0, cache_length - 1) \
                            .execute()
                    data = await self.redis.lrange(cache_key, 0, -1)
                    LOGGER.debug(f"   < Redis queue: {len(data)} messages")
