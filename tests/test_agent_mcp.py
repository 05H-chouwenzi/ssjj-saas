"""Tests for the Windows-MCP client used by agents to drive the client.

These tests never touch the real desktop: the transport is replaced by a
stub, so the suite stays safe to run unattended.  What is checked is the
part that is easy to get wrong and expensive to discover the hard way --
namely the coordinate conversion between this project's logical pixels and
the physical pixels the server expects.
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from desktop import agent


class StubTransport:
    """Answers MCP calls from a scripted table and records what it received."""

    def __init__(self):
        self.calls = []
        self.tools = ['Click', 'Move', 'Type', 'Shortcut', 'Screenshot']
        self.fail_on = None

    def post(self, body):
        self.calls.append(body)
        method = body.get('method')
        if method == 'initialize':
            return {'jsonrpc': '2.0', 'id': body.get('id'),
                    'result': {'protocolVersion': agent.PROTOCOL_VERSION,
                               'capabilities': {},
                               'serverInfo': {'name': 'windows-mcp',
                                              'version': 'test'}}}
        if method == 'tools/list':
            return {'jsonrpc': '2.0', 'id': body.get('id'),
                    'result': {'tools': [{'name': n} for n in self.tools]}}
        if method == 'tools/call':
            name = body['params']['name']
            if self.fail_on == name:
                return {'jsonrpc': '2.0', 'id': body.get('id'),
                        'result': {'isError': True,
                                   'content': [{'type': 'text',
                                                'text': 'tool exploded'}]}}
            return {'jsonrpc': '2.0', 'id': body.get('id'),
                    'result': {'isError': False,
                               'content': [{'type': 'text',
                                            'text': '%s ok' % name}]}}
        return None


class FakeMcp(agent.WindowsMcp):
    """A client whose HTTP layer is replaced by the stub."""

    def __init__(self, scale=1.5):
        super().__init__()
        self.stub = StubTransport()
        self._scale = scale

    def _post(self, body):
        return self.stub.post(body)

    def scale(self):
        return self._scale


class CoordinateConversionTests(unittest.TestCase):
    """Logical pixels in, physical pixels out."""

    def test_logical_point_becomes_physical(self):
        mcp = FakeMcp(scale=1.5)
        self.assertEqual(mcp.to_physical(853, 456), (1280, 684))

    def test_scale_one_is_identity(self):
        mcp = FakeMcp(scale=1.0)
        self.assertEqual(mcp.to_physical(100, 200), (100, 200))

    def test_click_sends_physical_coordinates(self):
        mcp = FakeMcp(scale=1.5).connect()
        mcp.click(853, 456)
        call = [c for c in mcp.stub.calls if c.get('method') == 'tools/call'][-1]
        self.assertEqual(call['params']['name'], 'Click')
        self.assertEqual(call['params']['arguments']['loc'], [1280, 684])

    def test_move_sends_physical_coordinates(self):
        mcp = FakeMcp(scale=1.5).connect()
        mcp.move(300, 700)
        call = [c for c in mcp.stub.calls if c.get('method') == 'tools/call'][-1]
        self.assertEqual(call['params']['arguments']['loc'], [450, 1050])


class SessionTests(unittest.TestCase):
    def test_connect_handshakes_once(self):
        mcp = FakeMcp().connect()
        mcp.connect()
        inits = [c for c in mcp.stub.calls if c.get('method') == 'initialize']
        self.assertEqual(len(inits), 1)

    def test_list_tools(self):
        mcp = FakeMcp().connect()
        self.assertIn('Click', mcp.list_tools())

    def test_tool_failure_raises(self):
        mcp = FakeMcp().connect()
        mcp.stub.fail_on = 'Click'
        with self.assertRaises(agent.McpError):
            mcp.click(10, 10)

    def test_unreachable_server_raises(self):
        mcp = agent.WindowsMcp(url='http://127.0.0.1:1/mcp', timeout=2)
        with self.assertRaises(agent.McpUnavailable):
            mcp.connect()


if __name__ == '__main__':
    unittest.main()
