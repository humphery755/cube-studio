# -*- coding: utf-8 -*-
"""voice-process 单测：参数契约、DSP 纯函数、清洗/增强/评估流程（桩 I/O 注入）。

不依赖 librosa/soundfile/noisereduce（重型依赖通过桩函数注入）。
运行：cd job-template && PYTHONPATH=job/voice-process ../.venv/bin/python -m unittest discover -s job/voice-process/tests
"""
import ast
import csv
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import numpy as np

import audio_common as ac
from _loader import load_module

clean_mod = load_module('clean-audio-dataset')
augment_mod = load_module('augment-audio-dataset')
eval_mod = load_module('audio-dataset-eval')


def _ast_arg_names(path):
    tree = ast.parse(open(path, encoding='utf-8').read())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == 'add_argument' and node.args:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str) \
                    and first.value.startswith('--'):
                names.add(first.value)
    return names


def _sine(freq=440.0, sr=16000, duration=0.5, amp=0.5, dc=0.0):
    t = np.arange(int(sr * duration), dtype=np.float32) / float(sr)
    return (amp * np.sin(2 * np.pi * freq * t) + dc).astype(np.float32)


def _stub_spectral(y, sr):
    return {
        'spectral_centroid': 1000.0, 'spectral_bandwidth': 500.0,
        'spectral_rolloff': 2000.0, 'spectral_flatness': 0.01,
        'spectral_contrast': 5.0, 'zero_crossing_rate': 0.05,
        'mfcc_var': 12.0, 'chroma_std': 0.1, 'loudness_lufs': -20.0,
    }


class AudioCommonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='voice_process_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_parse_exts(self):
        self.assertEqual(ac.parse_exts('flac,wav,.mp3'), ('.flac', '.wav', '.mp3'))
        self.assertEqual(ac.parse_exts('WAV，FLAC'), ('.wav', '.flac'))
        with self.assertRaises(ValueError):
            ac.parse_exts('')

    def test_find_audio_files(self):
        root = os.path.join(self.tmp, 'audio')
        os.makedirs(os.path.join(root, 'sub'))
        open(os.path.join(root, 'b.wav'), 'w').close()
        open(os.path.join(root, 'sub', 'a.flac'), 'w').close()
        open(os.path.join(root, 'notes.txt'), 'w').close()
        open(os.path.join(root, '.hidden.wav'), 'w').close()
        found = ac.find_audio_files(root)
        self.assertEqual([os.path.basename(p) for p in found], ['b.wav', 'a.flac'])
        self.assertEqual(len(found), 2)
        found_wav = ac.find_audio_files(root, ac.parse_exts('wav'))
        self.assertEqual(len(found_wav), 1)
        with self.assertRaises(FileNotFoundError):
            ac.find_audio_files(os.path.join(self.tmp, 'missing'))
        empty = os.path.join(self.tmp, 'empty')
        os.makedirs(empty)
        with self.assertRaises(ValueError):
            ac.find_audio_files(empty)

    def test_rms_normalize_target_and_peak_limit(self):
        y = _sine(amp=0.5, duration=0.2)
        out, gain = ac.rms_normalize(y, target_dbfs=-20.0)
        self.assertAlmostEqual(ac.linear_to_db(ac.rms(out)), -20.0, places=1)
        self.assertLessEqual(ac.peak(out), 0.999 + 1e-6)
        # 高目标响度触发峰值限幅
        loud, _ = ac.rms_normalize(y, target_dbfs=0.0)
        self.assertLessEqual(ac.peak(loud), 0.999 + 1e-6)
        zeros, gain_zero = ac.rms_normalize(np.zeros(100, dtype=np.float32), -20.0)
        self.assertEqual(gain_zero, 1.0)
        self.assertTrue(np.all(zeros == 0))

    def test_clipping_and_silence_and_snr(self):
        signal = _sine(amp=0.5, duration=0.5)
        signal[0] = 1.0
        ratio = ac.clipping_ratio(signal, 0.999)
        self.assertAlmostEqual(ratio, 1.0 / len(signal), places=6)
        self.assertEqual(ac.silence_ratio(np.zeros(4096, dtype=np.float32)), 1.0)
        self.assertLess(ac.silence_ratio(_sine(amp=0.5), threshold_db=-40), 0.1)
        snr_zero = ac.estimate_snr_db(np.zeros(2048, dtype=np.float32))
        self.assertEqual(snr_zero, 0.0)
        self.assertGreaterEqual(ac.estimate_snr_db(_sine(amp=0.5)), 0.0)

    def test_bandpass_filter_validation_and_passband(self):
        y = _sine(freq=1000.0, sr=16000)
        filtered = ac.bandpass_filter(y, 16000, 50.0, 4000.0)
        self.assertEqual(len(filtered), len(y))
        self.assertGreater(ac.rms(filtered), 0.1)
        with self.assertRaises(ValueError):
            ac.bandpass_filter(y, 16000, 50.0, 8000.0)
        with self.assertRaises(ValueError):
            ac.bandpass_filter(y, 16000, 0.0, 100.0)
        with self.assertRaises(ValueError):
            ac.bandpass_filter(y, 16000, 500.0, 100.0)

    def test_sanitize_rel_name_and_quality_gate(self):
        self.assertEqual(ac.sanitize_rel_name('a/b/c.wav'), 'a_b_c')
        self.assertEqual(ac.sanitize_rel_name('dir//file name.flac'), 'dir_file_name')
        with self.assertRaises(ValueError):
            ac.sanitize_rel_name('')
        ok, msg = ac.check_audio_quality(2.0, 0.0, 0.1, 0.4, 30.0, 0.01, 0.98)
        self.assertTrue(ok)
        self.assertEqual(msg, '')
        ok, msg = ac.check_audio_quality(0.1, 0.5, 0.999, 0.4, 30.0, 0.01, 0.98)
        self.assertFalse(ok)
        self.assertIn('min_dur', msg)
        self.assertIn('clipping_ratio', msg)
        self.assertIn('silence_ratio', msg)
        ok, msg = ac.check_audio_quality(60.0, 0.0, 0.0, 0.4, 30.0, 0.01, 0.98)
        self.assertFalse(ok)
        self.assertIn('max_dur', msg)

    def test_write_csv_utf8_bom_and_duration_stats_and_aggregate(self):
        path = os.path.join(self.tmp, 'meta.csv')
        ac.write_csv(path, ['a', 'b'], [{'a': '中文', 'b': 1}])
        raw = open(path, 'rb').read()
        self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
        rows = list(csv.DictReader(open(path, encoding='utf-8-sig')))
        self.assertEqual(rows[0]['a'], '中文')
        stats = ac.duration_stats([1.0, 2.0, 3.0, 4.0])
        self.assertEqual(stats['num_clips'], 4)
        self.assertAlmostEqual(stats['total_duration_s'], 10.0)
        self.assertAlmostEqual(stats['mean_s'], 2.5)
        self.assertAlmostEqual(stats['p50_s'], 2.5)
        records = []
        for i in range(4):
            record = {'duration': 1.0 + i, 'peak': 0.5, 'rms': 0.1, 'clipping_ratio': 0.0,
                      'snr_db': 20.0 + i, 'dynamic_range_db': 30.0, 'silence_ratio': 0.1,
                      'crest_factor': 5.0, 'loudness_lufs': -20.0}
            record.update(_stub_spectral(None, None))
            records.append(record)
        report = ac.aggregate_report(records)
        self.assertEqual(set(report), {'duration_stats', 'audio_quality_stats',
                                       'snr_dynamics_stats', 'spectral_stats',
                                       'audio_features_stats'})
        self.assertAlmostEqual(report['audio_quality_stats']['peak_mean'], 0.5)
        self.assertAlmostEqual(report['snr_dynamics_stats']['snr_db_mean'], 21.5)
        self.assertAlmostEqual(report['spectral_stats']['spectral_centroid_mean'], 1000.0)
        with self.assertRaises(ValueError):
            ac.aggregate_report([])


class CleanScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='voice_clean_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_argparse_names(self):
        expected = {
            '--input_dir', '--output_dir', '--sr', '--trim_top_db', '--target_dbfs',
            '--bp_low_hz', '--bp_high_hz', '--min_dur', '--max_dur',
            '--max_clipping_ratio', '--max_silence_ratio',
        }
        self.assertEqual(_ast_arg_names(clean_mod.__file__), expected)

    def test_validate_args(self):
        args = clean_mod.build_parser().parse_args([])
        clean_mod.validate_args(args)
        for flag, value in (('--sr', '12345'), ('--bp_high_hz', '8000'),
                            ('--bp_low_hz', '9000'), ('--min_dur', '0'),
                            ('--max_dur', '0.1'), ('--max_clipping_ratio', '2'),
                            ('--max_silence_ratio', '-1')):
            bad = clean_mod.build_parser().parse_args([flag, value])
            with self.assertRaises(ValueError, msg=flag):
                clean_mod.validate_args(bad)

    def test_clean_waveform_pipeline_with_stubs(self):
        args = clean_mod.build_parser().parse_args([])
        y = _sine(freq=1000.0, sr=16000, duration=1.0, amp=0.5, dc=0.2)
        out, sr = clean_mod.clean_waveform(
            y, 16000, args,
            denoise=lambda sig, rate: sig,
            vad=lambda sig, rate: sig,
            trim=lambda sig, rate: sig)
        self.assertEqual(sr, 16000)
        self.assertEqual(len(out), len(y))
        self.assertAlmostEqual(float(np.mean(out)), 0.0, places=2)
        self.assertLessEqual(ac.peak(out), 0.999 + 1e-6)
        self.assertAlmostEqual(ac.linear_to_db(ac.rms(out)), -20.0, places=1)
        with self.assertRaises(ValueError):
            clean_mod.clean_waveform(np.zeros(0, dtype=np.float32), 16000, args)

    def test_build_metadata_row_quality_status(self):
        args = clean_mod.build_parser().parse_args([])
        good = _sine(duration=1.0) * 0.05
        row = clean_mod.build_metadata_row('a.wav', '/out/a.wav', 16000, good, args)
        self.assertEqual(row['status'], 'ok')
        self.assertEqual(row['message'], '')
        self.assertEqual(set(row), set(clean_mod.METADATA_FIELDS))
        short = _sine(duration=0.1) * 0.05
        row_short = clean_mod.build_metadata_row('s.wav', '/out/s.wav', 16000, short, args)
        self.assertEqual(row_short['status'], 'skipped')
        self.assertIn('min_dur', row_short['message'])
        clipped = np.ones(16000, dtype=np.float32) * 0.5
        clipped[::10] = 1.0
        row_clip = clean_mod.build_metadata_row('c.wav', '/out/c.wav', 16000, clipped, args)
        self.assertIn('clipping_ratio', row_clip['message'])

    def test_run_clean_with_stub_io_and_csv(self):
        inp = os.path.join(self.tmp, 'in')
        out = os.path.join(self.tmp, 'out')
        os.makedirs(os.path.join(inp, 'spk'))
        wav_a = os.path.join(inp, 'spk', 'a.wav')
        open(wav_a, 'w').close()
        signal = _sine(duration=1.0, amp=0.1)
        written = []
        args = clean_mod.build_parser().parse_args(
            ['--input_dir', inp, '--output_dir', out, '--sr', '16000'])
        with mock.patch.object(ac, 'read_audio', return_value=(signal, 16000)), \
                mock.patch.object(clean_mod, 'clean_waveform', return_value=(signal, 16000)), \
                mock.patch.object(ac, 'write_wav_pcm16',
                                  side_effect=lambda p, y, sr: written.append(p)):
            rows = clean_mod.run_clean(args)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['rel_path'], os.path.join('spk', 'a.wav'))
        self.assertEqual(rows[0]['status'], 'ok')
        self.assertEqual(len(written), 1)
        csv_path = os.path.join(out, 'metadata_clean.csv')
        self.assertTrue(os.path.exists(csv_path))
        with open(csv_path, encoding='utf-8-sig') as f:
            csv_rows = list(csv.DictReader(f))
        self.assertEqual(len(csv_rows), 1)
        self.assertEqual(csv_rows[0]['rel_path'], os.path.join('spk', 'a.wav'))


class AugmentScriptTest(unittest.TestCase):
    def test_argparse_names(self):
        expected = {'--input_dir', '--output_dir', '--num_aug', '--seed'}
        self.assertEqual(_ast_arg_names(augment_mod.__file__), expected)

    def test_resolve_seed(self):
        self.assertEqual(augment_mod.resolve_seed(7), 7)
        generated = augment_mod.resolve_seed(0)
        self.assertGreater(generated, 0)

    def test_pure_augmentations(self):
        y = _sine(amp=0.3, duration=0.5)
        self.assertAlmostEqual(ac.peak(augment_mod.apply_gain(y, 6.0)), ac.peak(y) * ac.db_to_linear(6.0), places=4)
        shifted = augment_mod.time_shift(y, 16000, 0.1)
        self.assertEqual(len(shifted), len(y))
        self.assertTrue(np.all(shifted[:1600] == 0))
        rng = np.random.default_rng(1)
        noisy = augment_mod.add_gaussian_noise(y, 20.0, rng)
        noise = noisy - y
        measured_snr = 20 * np.log10(ac.rms(y) / ac.rms(noise))
        self.assertAlmostEqual(measured_snr, 20.0, delta=1.5)
        zero = augment_mod.add_gaussian_noise(np.zeros(100, dtype=np.float32), 20.0, np.random.default_rng(2))
        self.assertTrue(np.all(zero == 0))
        reverb = augment_mod.add_reverb(y, 16000, 0.3, np.random.default_rng(3))
        self.assertEqual(len(reverb), len(y))
        self.assertTrue(np.all(np.isfinite(reverb)))
        loud = np.array([0.0, 0.5, -0.5, 0.9], dtype=np.float32)
        compressed = augment_mod.compress_dynamic(loud, threshold_db=-6.0, ratio=4.0)
        self.assertAlmostEqual(float(compressed[1]), 0.5)
        self.assertAlmostEqual(float(compressed[3]), ac.db_to_linear(-6.0) + (0.9 - ac.db_to_linear(-6.0)) / 4.0, places=4)
        self.assertAlmostEqual(float(compressed[0]), 0.0)
        with self.assertRaises(ValueError):
            augment_mod.compress_dynamic(loud, ratio=0.5)
        lowpassed = augment_mod.bandlimit(y, 16000, high_hz=1000.0)
        self.assertEqual(len(lowpassed), len(y))
        with self.assertRaises(ValueError):
            augment_mod.bandlimit(y, 16000)
        with self.assertRaises(ValueError):
            augment_mod.bandlimit(y, 16000, high_hz=9000.0)
        clipped = augment_mod.random_clip(np.full(10, 0.8, dtype=np.float32), np.random.default_rng(4))
        self.assertTrue(np.all(np.abs(clipped) <= 1.0))
        self.assertGreater(np.max(np.abs(clipped)), 0.8)
        bg = augment_mod.add_background_noise(y, 16000, np.random.default_rng(5), snr_db=15.0)
        self.assertEqual(len(bg), len(y))
        self.assertTrue(np.all(np.isfinite(bg)))

    def test_apply_augmentation_all_types(self):
        y = _sine(amp=0.3, duration=0.4)
        effects = {
            'time_stretch': lambda sig, rate: sig,
            'pitch_shift': lambda sig, sr, semitones: sig,
            'spec_mask': lambda sig, sr, rng: sig * 0.9,
        }
        self.assertEqual(len(augment_mod.AUGMENTATIONS), 11)
        for name in augment_mod.AUGMENTATIONS:
            rng = np.random.default_rng(11)
            out = augment_mod.apply_augmentation(name, y, 16000, rng, effects=effects)
            self.assertIsInstance(out, np.ndarray, name)
            self.assertEqual(out.dtype, np.float32, name)
            self.assertGreater(out.size, 0, name)
            self.assertTrue(np.all(np.isfinite(out)), name)
        with self.assertRaises(ValueError):
            augment_mod.apply_augmentation('unknown', y, 16000, np.random.default_rng(1))

    def test_run_augment_with_stub_io_and_naming(self):
        tmp = tempfile.mkdtemp(prefix='voice_aug_')
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        inp = os.path.join(tmp, 'in')
        out = os.path.join(tmp, 'out')
        os.makedirs(os.path.join(inp, 'dir'))
        open(os.path.join(inp, 'dir', 'a.wav'), 'w').close()
        signal = _sine(amp=0.3, duration=0.3)
        written = []
        effects = {
            'time_stretch': lambda sig, rate: sig,
            'pitch_shift': lambda sig, sr, semitones: sig,
            'spec_mask': lambda sig, sr, rng: sig,
        }
        args = augment_mod.build_parser().parse_args(
            ['--input_dir', inp, '--output_dir', out, '--num_aug', '2', '--seed', '7'])
        with mock.patch.object(ac, 'read_audio', return_value=(signal, 16000)), \
                mock.patch.object(ac, 'write_wav_pcm16',
                                  side_effect=lambda p, y, sr: written.append(p)):
            rows = augment_mod.run_augment(args, effects=effects)
        self.assertEqual(len(rows), 2)
        self.assertEqual([r['aug_id'] for r in rows], [1, 2])
        self.assertEqual([os.path.basename(r['out_path']) for r in rows],
                         ['dir_a_aug1.wav', 'dir_a_aug2.wav'])
        for row in rows:
            self.assertIn(row['message'], augment_mod.AUGMENTATIONS)
            self.assertEqual(row['status'], 'ok')
        self.assertEqual(len(written), 2)
        csv_path = os.path.join(out, 'metadata_aug.csv')
        with open(csv_path, encoding='utf-8-sig') as f:
            self.assertEqual(len(list(csv.DictReader(f))), 2)
        bad = augment_mod.build_parser().parse_args(['--input_dir', inp, '--num_aug', '0'])
        with self.assertRaises(ValueError):
            augment_mod.run_augment(bad, effects=effects)


class EvalScriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='voice_eval_')
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_argparse_names(self):
        expected = {'--scan-dir', '--sr', '--output-dir', '--audio-ext', '--clip-threshold'}
        self.assertEqual(_ast_arg_names(eval_mod.__file__), expected)

    def test_parse_sr(self):
        self.assertEqual(eval_mod.parse_sr('16000'), 16000)
        self.assertEqual(eval_mod.parse_sr('none'), None)
        self.assertEqual(eval_mod.parse_sr('None'), None)
        self.assertEqual(eval_mod.parse_sr(''), None)
        self.assertEqual(eval_mod.parse_sr(22050), 22050)
        for bad in ('abc', '0', '-1'):
            with self.assertRaises(ValueError, msg=bad):
                eval_mod.parse_sr(bad)

    def test_base_metrics_and_compute_metrics(self):
        y = _sine(amp=0.5, duration=0.5)
        metrics = eval_mod.base_metrics(y, 16000, 0.999)
        self.assertEqual(metrics['duration'], 0.5)
        self.assertAlmostEqual(metrics['peak'], 0.5, places=1)
        self.assertIn('dynamic_range_db', metrics)
        self.assertIn('crest_factor', metrics)
        full = eval_mod.compute_metrics(y, 16000, 0.999, spectral_fn=_stub_spectral)
        for field in eval_mod.METRIC_FIELDS:
            if field in ('rel_path', 'sr'):
                continue
            self.assertIn(field, full, field)
        with self.assertRaises(ValueError):
            eval_mod.base_metrics(np.zeros(0, dtype=np.float32), 16000)

    def test_run_eval_with_stubs_clears_output_and_writes_report(self):
        inp = os.path.join(self.tmp, 'scan')
        os.makedirs(os.path.join(inp, 'sub'))
        open(os.path.join(inp, 'a.wav'), 'w').close()
        open(os.path.join(inp, 'sub', 'b.flac'), 'w').close()
        out = os.path.join(self.tmp, 'result')
        os.makedirs(out)
        open(os.path.join(out, 'stale.txt'), 'w').close()
        plot_calls = []
        args = eval_mod.build_parser().parse_args(
            ['--scan-dir', inp, '--output-dir', out, '--audio-ext', 'wav,flac',
             '--sr', 'none', '--clip-threshold', '0.99'])
        signal = _sine(amp=0.4, duration=0.5)
        with mock.patch.object(ac, 'read_audio', return_value=(signal, 16000)):
            report = eval_mod.run_eval(
                args, read_fn=ac.read_audio, spectral_fn=_stub_spectral,
                plot_fn=lambda records, plots_dir: (os.makedirs(plots_dir, exist_ok=True)
                                                    or plot_calls.append(plots_dir) or []))
        self.assertFalse(os.path.exists(os.path.join(out, 'stale.txt')))
        self.assertEqual(report['meta']['num_files'], 2)
        self.assertEqual(report['meta']['sr'], None)
        self.assertEqual(report['duration_stats']['num_clips'], 2)
        for group in ('audio_quality_stats', 'snr_dynamics_stats', 'spectral_stats',
                      'audio_features_stats'):
            self.assertIn(group, report)
        self.assertTrue(os.path.exists(os.path.join(out, 'audio_eval_report.json')))
        self.assertTrue(os.path.exists(os.path.join(out, 'audio_eval_metrics.csv')))
        self.assertEqual(len(plot_calls), 1)
        saved = json.load(open(os.path.join(out, 'audio_eval_report.json'), encoding='utf-8'))
        self.assertEqual(saved['meta']['num_files'], 2)

    def test_plot_histograms_creates_pngs(self):
        records = [{'duration': 0.5 + i * 0.1, 'peak': 0.5, 'rms': 0.1,
                    'snr_db': 20.0, 'spectral_centroid': 1000.0} for i in range(5)]
        plots_dir = os.path.join(self.tmp, 'plots')
        outputs = eval_mod.plot_histograms(records, plots_dir)
        self.assertEqual(len(outputs), 5)
        for path in outputs:
            self.assertTrue(os.path.exists(path), path)
            self.assertGreater(os.path.getsize(path), 0)

    def test_run_eval_invalid_args(self):
        inp = os.path.join(self.tmp, 'scan2')
        os.makedirs(inp)
        open(os.path.join(inp, 'a.wav'), 'w').close()
        args = eval_mod.build_parser().parse_args(
            ['--scan-dir', inp, '--output-dir', os.path.join(self.tmp, 'o2'),
             '--clip-threshold', '0'])
        with self.assertRaises(ValueError):
            eval_mod.run_eval(args, spectral_fn=_stub_spectral,
                              plot_fn=lambda r, d: [])


if __name__ == '__main__':
    unittest.main()
