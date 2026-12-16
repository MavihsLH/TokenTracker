import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from antigravity import antigravity
from app import Index
from usage import add_step, codex, prompt, summarize


def event(kind, **data):
    return {'type': 'event_msg', 'timestamp': 100, 'payload': dict(type=kind, **data)}


def usage(i, c, o, r):
    return dict(input_tokens=i, cached_input_tokens=c, output_tokens=o,
                reasoning_output_tokens=r, total_tokens=i + o)


def snapshot(total, last=None, **limits):
    return event('token_count', info=dict(total_token_usage=total, last_token_usage=last),
                 rate_limits=limits)


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'session.jsonl'

    def write(self, *records):
        self.path.write_text('\n'.join(json.dumps(r) for r in records) + '\n', encoding='utf8')

    def test_codex_mirrors_and_parallel_calls(self):
        u = usage(1000, 900, 100, 80)
        self.write(event('task_started'), {'type': 'turn_context', 'payload': {'model': 'gpt-6.2-sol'}},
                   event('item_completed', item={'type': 'UserMessage', 'content': [{'text': 'Fix it'}]}),
                   {'type': 'response_item', 'payload': dict(type='function_call', name='shell',
                                                            arguments='{"command":"ls"}')},
                   {'type': 'response_item', 'payload': dict(type='custom_tool_call', name='apply_patch',
                                                            input='*** Update File: foo.py\n')},
                   {'type': 'token_usage_record', 'payload': dict(response_id='one', usage=u)},
                   snapshot(u, u, primary={'used_percent': 30}), snapshot(u, u))
        rows, limits, errors = codex(self.path)
        r = summarize(rows[0])
        self.assertEqual(errors, 0)
        self.assertEqual(limits['primary']['used_percent'], 30)
        self.assertEqual((r['text'], r['count'], r['tools']), ('Fix it', 1, 2))
        self.assertEqual(rows[0]['steps'][0]['calls'], [['shell', 'ls'], ['apply_patch', 'foo.py']])
        self.assertEqual((r['fresh'], r['cached'], r['output'], r['reason']), (100, 900, 100, 80))
        self.assertAlmostEqual(r['cost'], .00129)
        self.assertAlmostEqual(r['saved'], .00171)

    def test_cumulative_delta_reset_and_incomplete_line(self):
        u = usage(100, 10, 20, 8)
        self.write(event('user_message', message='First'), snapshot(u), snapshot(u),
                   event('user_message', message='Second'), snapshot(usage(160, 45, 35, 9)),
                   snapshot(usage(10, 0, 1, 0)))
        with self.path.open('a') as stream:
            stream.write('{"type":')
        rows, _, errors = codex(self.path)
        self.assertEqual(errors, 1)
        self.assertEqual(len(rows), 2)
        self.assertEqual(summarize(rows[0])['count'], 1)
        r = summarize(rows[1])
        self.assertEqual((r['fresh'], r['cached'], r['output'], r['reason']), (35, 35, 16, 1))
        self.assertIsNone(r['cost'])

    def test_read_only_antigravity(self):
        # Small protobuf fixtures with one-byte lengths and one- or two-byte tags.
        def chunk(key, value):
            tag = key * 8 + 2
            prefix = [tag] if tag < 128 else [128 | (tag & 127), tag >> 7]
            return bytes(prefix + [len(value)]) + value

        path = self.path.with_suffix('.db')
        con = sqlite3.connect(path)
        con.executescript('CREATE TABLE gen_metadata(data BLOB);'
                          'CREATE TABLE steps(idx INTEGER,step_type INTEGER,metadata BLOB,step_payload BLOB);')
        con.execute('INSERT INTO gen_metadata VALUES (?)',
                    (chunk(1, b'\x18\x01' + chunk(19, b'gemini-4-neon')),))
        user = b'\x9a\x01\x04' + chunk(2, b'Hi')
        md = chunk(9, b'\x08\x01\x10\x64\x18\x10\x28\x20\x48\x03')
        tool = chunk(4, chunk(2, b'view_file') + chunk(3, b'{"path":"a.txt"}'))
        con.executemany('INSERT INTO steps VALUES (?,?,?,?)',
                        [(0, 14, chunk(1, b'\x08\x64'), user), (1, 15, md, None), (2, 9, tool, None)])
        con.commit()
        con.close()
        before = path.read_bytes()
        rows, _, errors = antigravity(path)
        self.assertEqual(before, path.read_bytes())
        self.assertEqual(errors, 0)
        r = summarize(rows[0])
        self.assertEqual((r['text'], r['model'], r['at']), ('Hi', 'gemini-4-neon', 100))
        self.assertEqual((r['fresh'], r['cached'], r['output'], r['reason']), (100, 32, 16, 3))
        self.assertEqual(rows[0]['steps'][0]['calls'], [['view_file', 'a.txt']])

    def test_model_split_and_partial_cost(self):
        r = prompt('a', 1, 0)
        add_step(r, 0, 'gpt-6.2-sol', [], 300000, 0, 1000, 500)
        add_step(r, 1, 'unpriced', [], 100, 10, 2, 1)
        a = summarize(r)
        self.assertEqual(a['missing'], 1)
        self.assertAlmostEqual(a['cost'], 1.215)
        self.assertEqual([p['fresh'] for p in a['by_model']], [300000, 100])

    def test_cache_refresh_and_deletion(self):
        self.write(event('user_message', message='Hello'), snapshot(usage(100, 0, 40, 30)))
        index = Index('codex', [self.path.parent])
        first = index.get({})
        q = {'v': [str(first['version'])]}
        self.assertNotIn('rows', index.get(q))
        with self.path.open('a') as stream:
            stream.write(json.dumps(snapshot(usage(230, 50, 70, 35))))
        self.assertEqual(index.get(q)['rows'][0]['count'], 2)
        self.path.unlink()
        self.assertFalse(index.get({})['rows'])


if __name__ == '__main__':
    unittest.main()
