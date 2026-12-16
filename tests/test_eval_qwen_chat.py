import unittest

from scripts.eval_qwen_chat import check_facts, peps, select_tools


class ProbeTests(unittest.TestCase):
    def test_scoped_tools_only_from_granted_registry(self):
        tools = {'search_web': {'tool_id': 'builtin:search_web'},
                 'fetch_url': {'tool_id': 'external:fetch_url'},
                 'view_chat': {'tool_id': 'builtin:view_chat'}}
        self.assertEqual(list(select_tools(tools, 'web')), ['search_web'])
        self.assertEqual(len(select_tools(tools, 'full')), 3)
        self.assertEqual(select_tools({}, 'web'), {})
        with self.assertRaises(ValueError):
            select_tools(tools, 'invalid')

    def test_pep_markers_are_not_arbitrary_numbers(self):
        self.assertEqual(peps('703, PEP 7440, PEP 703, pep-744, PEP **703**'), ['703', '744'])
        self.assertEqual(peps('703 744'), [])

    def test_claim_needs_matching_feature_default_and_read_source(self):
        text = 'Free threading | PEP 703 | Tắt mặc định | [1]\nJIT | PEP 744 | Tắt | [1]'
        sources = {'[1]': ['703', '744']}
        self.assertTrue(all(check_facts(text, sources).values()))
        self.assertFalse(any(check_facts(text, {}).values()))
        for altered in (text.replace('703', '744'), text.replace('Tắt', 'Bật'),
                        text.replace('[1]', '[2]')):
            self.assertFalse(check_facts(altered, sources)['free threading'])
        self.assertTrue(check_facts(text.replace('Tắt |', 'Tắt mặc định (thử nghiệm) |'), sources)['jit'])
        self.assertFalse(check_facts(text.replace('Tắt |', 'Tắt mặc định (bật) |'), sources)['jit'])
