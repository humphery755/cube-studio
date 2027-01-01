"""WP-J3 多语言资源守卫测试：8 国语言前端 locales 与后端 messages.po。

运行：bash -c 'set -a; source .env.local; set +a; .venv/bin/python myapp/tests/admin/test_locales.py'
"""
import json
import os
import re
import unittest

from babel.messages import pofile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
LOCALES_DIR = os.path.join(ROOT, 'myapp', 'frontend', 'src', 'locales')
TRANSLATIONS_DIR = os.path.join(ROOT, 'myapp', 'translations')
LANGUAGES = ('zh', 'en', 'ja', 'ko', 'fr', 'de', 'es', 'ru')
NEW_LANGUAGES = ('ja', 'ko', 'fr', 'de', 'es', 'ru')
PAIR_RE = re.compile(r'^\s*("(?:[^"\\]|\\.)*")\s*:\s*("(?:[^"\\]|\\.)*")\s*,?\s*$', re.M)
PLACEHOLDER_RE = re.compile(r'\{[^{}]*\}')


def _parse_ts(lang):
    path = os.path.join(LOCALES_DIR, 'main.%s.ts' % lang)
    with open(path, encoding='utf-8') as f:
        source = f.read()
    pairs = PAIR_RE.findall(source)
    data = {json.loads(k): json.loads(v) for k, v in pairs}
    return data, [json.loads(k) for k, _v in pairs]


def _placeholders(text):
    return set(PLACEHOLDER_RE.findall(str(text)))


def _read_po(lang):
    path = os.path.join(TRANSLATIONS_DIR, lang, 'LC_MESSAGES', 'messages.po')
    with open(path, 'rb') as f:
        return pofile.read_po(f)


class FrontendLocalesTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = {lang: _parse_ts(lang) for lang in LANGUAGES}

    def test_all_eight_language_files_exist(self):
        for lang in LANGUAGES:
            path = os.path.join(LOCALES_DIR, 'main.%s.ts' % lang)
            self.assertTrue(os.path.isfile(path), '缺少语言文件 %s' % path)
            data, _keys = self.data[lang]
            self.assertTrue(data, '%s 语言文件无翻译条目' % lang)

    def test_key_sets_and_order_match_en_and_zh(self):
        en_data, en_keys = self.data['en']
        zh_data, zh_keys = self.data['zh']
        self.assertEqual(set(en_data), set(zh_data))
        self.assertEqual(en_keys, zh_keys)
        for lang in LANGUAGES:
            data, keys = self.data[lang]
            self.assertEqual(set(data), set(en_data), '%s 缺少或多出 key' % lang)
            self.assertEqual(keys, en_keys, '%s key 顺序与英文不一致' % lang)

    def test_all_values_non_empty_and_placeholders_preserved(self):
        en_data, _ = self.data['en']
        for lang in LANGUAGES:
            data, _keys = self.data[lang]
            for key, value in data.items():
                self.assertIsInstance(value, str, '%s:%s 必须是字符串' % (lang, key))
                self.assertTrue(value.strip(), '%s:%s 译文为空' % (lang, key))
                expected = _placeholders(key) | _placeholders(en_data[key])
                self.assertEqual(_placeholders(value), expected,
                                 '%s:%s 占位符不一致: %r' % (lang, key, value))

    def test_new_languages_are_translated_not_copied_from_english(self):
        en_data, _ = self.data['en']
        for lang in NEW_LANGUAGES:
            data, _ = self.data[lang]
            total = len(en_data)
            changed = sum(1 for key in en_data if data[key] != en_data[key])
            self.assertGreaterEqual(changed / total, 0.9,
                                    '%s 疑似大量直接复制英文' % lang)
            self.assertNotEqual(data['查询'], 'query')
            self.assertNotEqual(data['删除'], 'delete')


class BackendTranslationsTest(unittest.TestCase):

    def test_po_files_parse_and_have_translations(self):
        en_catalog = _read_po('en')
        en_msg = en_catalog['Page not found'].string
        self.assertEqual(en_msg, 'Page not found')
        for lang in LANGUAGES:
            path = os.path.join(TRANSLATIONS_DIR, lang, 'LC_MESSAGES', 'messages.po')
            self.assertTrue(os.path.isfile(path), '缺少后端翻译文件 %s' % path)
            catalog = _read_po(lang)
            self.assertTrue(catalog.charset, '%s messages.po 缺少 header' % lang)
            message = catalog['Page not found']
            self.assertIsNotNone(message, '%s 缺少 Page not found 条目' % lang)
            self.assertTrue(message.string.strip(), '%s 译文为空' % lang)
            if lang in NEW_LANGUAGES:
                self.assertNotEqual(message.string, en_msg,
                                    '%s 译文不应直接复制英文' % lang)


if __name__ == '__main__':
    unittest.main()
