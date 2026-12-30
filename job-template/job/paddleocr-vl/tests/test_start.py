# -*- coding: utf-8 -*-
"""paddleocr-vl start.py 测试：小图样例端到端/防OOM重试/多页拼接/输入展开。

paddleocr 依赖通过桩 predictor 注入，不加载真实模型。
运行：cd job-template && PYTHONPATH=job/paddleocr-vl ../.venv/bin/python -m unittest discover -s job/paddleocr-vl/tests
"""
import os
import tempfile
import unittest

import start


class StubPredictor:
    """桩 predictor：predict(path) 按配置返回 1 页或多页 Markdown 文本。"""
    def __init__(self, pages=None, oom_times=0):
        self.pages = pages if pages is not None else ['测试文本页']
        self.oom_times = oom_times
        self.iconic = []  # 记录缩放缩小后的调用

    def predict(self, path):
        self.iconic.append(path)
        if self.oom_times > 0:
            self.oom_times -= 1
            raise RuntimeError('CUDA error: out of memory')
        return self.pages


class CollectInputsTest(unittest.TestCase):
    def test_dir_recursive_skips_hidden_and_result_dir(self):
        import shutil
        from PIL import Image
        tmp = tempfile.mkdtemp(prefix='paddle_in_')
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        Image.new('RGB', (8, 8), 'white').save(os.path.join(tmp, 'a.png'))
        os.makedirs(os.path.join(tmp, start.APP_NAME))
        Image.new('RGB', (8, 8), 'white').save(os.path.join(tmp, start.APP_NAME, 'skip.png'))
        open(os.path.join(tmp, '.hidden.txt'), 'w').close()
        found = start.collect_inputs(tmp)
        names = [os.path.basename(r[1]) for r in found]
        self.assertEqual(names, ['a.png'])

    def test_chinese_comma_normalized(self):
        import shutil
        from PIL import Image
        tmp = tempfile.mkdtemp(prefix='paddle_in2_')
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        a = os.path.join(tmp, 'a.png')
        b = os.path.join(tmp, 'b.png')
        Image.new('RGB', (8, 8), 'white').save(a)
        Image.new('RGB', (8, 8), 'white').save(b)
        found = start.collect_inputs('%s，%s' % (a, b))
        self.assertEqual(len(found), 2)

    def test_missing_path_raises(self):
        with self.assertRaises(ValueError):
            start.collect_inputs('/no/such/path')


class PredictWithAutoResizeTest(unittest.TestCase):
    def setUp(self):
        import shutil
        from PIL import Image
        self.tmp = tempfile.mkdtemp(prefix='paddle_px_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.img = os.path.join(self.tmp, 'sample.png')
        Image.new('RGB', (64, 64), (200, 200, 200)).save(self.img)

    def test_small_image_predicts_ok(self):
        stub = StubPredictor(pages=['页面内容'])
        result = start._predict_image_with_auto_resize(stub, self.img, 0, 0, self.tmp)
        self.assertEqual(result, ['页面内容'])

    def test_oom_triggers_rescale_retry(self):
        stub = StubPredictor(pages=['ok 页面'], oom_times=1)
        result = start._predict_image_with_auto_resize(stub, self.img, 0, 0, self.tmp)
        self.assertEqual(result, ['ok 页面'])
        self.assertEqual(len(stub.iconic), 2)  # 第一次 OOM，缩小后第二次成功

    def test_oom_exhausts_after_max_retries(self):
        stub = StubPredictor(pages=['x'], oom_times=start.MAX_OOM_RETRY + 5)
        with self.assertRaises(RuntimeError):
            start._predict_image_with_auto_resize(stub, self.img, 0, 0, self.tmp)


class FakePaddlexResult(dict):
    """仿 paddlex PaddleOCRVLResult：dict 子类 + .markdown 属性。"""

    def __init__(self, markdown_texts):
        super().__init__({'page_index': 0})
        self._markdown_texts = markdown_texts

    @property
    def markdown(self):
        return {'markdown_texts': self._markdown_texts, 'markdown_images': {}}


class ToMarkdownTest(unittest.TestCase):
    def test_paddlex_result_objects_multi_page(self):
        result = [FakePaddlexResult('# 标题'), FakePaddlexResult('第二页内容')]
        self.assertEqual(start._to_markdown(result), ['# 标题', '第二页内容'])

    def test_single_paddlex_result_object_wrapped(self):
        self.assertEqual(start._to_markdown(FakePaddlexResult('单页')), ['单页'])

    def test_plain_string_and_dict_still_supported(self):
        self.assertEqual(start._to_markdown(['a', {'markdown': 'b'}]), ['a', 'b'])


class PredictPdfTest(unittest.TestCase):
    def test_multi_page_stitched_to_single_markdown(self):
        stub = StubPredictor(pages=['第一页内容', '第二页内容'])
        md = start.predict_pdf(stub, '/p/3p.pdf')
        self.assertIn('第一页内容', md)
        self.assertIn('第二页内容', md)
        self.assertIn('<!-- page 1 of 3p.pdf -->', md)
        self.assertIn('<!-- page 2 of 3p.pdf -->', md)

    def test_stitch_single_page_no_separator(self):
        md = start._stitch_pages(['单独一页'], 'x.pdf')
        self.assertNotIn('<!-- page', md)


class PreprocessImageTest(unittest.TestCase):
    def setUp(self):
        import shutil
        from PIL import Image
        self.tmp = tempfile.mkdtemp(prefix='paddle_pre_')
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.img = os.path.join(self.tmp, 'big.png')
        Image.new('RGB', (100, 50), 'white').save(self.img)

    def test_max_height_scales_down(self):
        from PIL import Image
        scaled = start.preprocess_image(self.img, 25, 0, self.tmp)
        w, h = Image.open(scaled).size
        self.assertLessEqual(h, 25)

    def test_no_limit_keeps_original(self):
        from PIL import Image
        scaled = start.preprocess_image(self.img, 0, 0, self.tmp)
        self.assertEqual(Image.open(scaled).size, (100, 50))


class ConvertFileVersionsTest(unittest.TestCase):
    def test_image_outputs_markdown_file_under_result_dir(self):
        import shutil
        from PIL import Image
        tmp = tempfile.mkdtemp(prefix='paddle_conv_')
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        img = os.path.join(tmp, 'doc.png')
        Image.new('RGB', (32, 32), 'white').save(img)
        stub = StubPredictor(pages=['识别出的文字'])
        out_root = os.path.join(tmp, start.APP_NAME)
        os.makedirs(out_root, exist_ok=True)
        work = os.path.join(tmp, '.work')
        os.makedirs(work, exist_ok=True)
        md = start.convert_file(stub, img, 'doc.png', 0, 0, work)
        target = os.path.join(out_root, 'doc.md')
        with open(target, 'w', encoding='utf-8') as f:
            f.write(md)
        with open(target, encoding='utf-8') as f:
            self.assertIn('识别出的文字', f.read())


if __name__ == '__main__':
    unittest.main()