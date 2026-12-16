import unittest

from metrics import classification_metrics, clustering_metrics, regression_metrics


class MetricsTest(unittest.TestCase):
    def test_classification_metrics_values(self):
        m = classification_metrics([0, 1, 1, 0], [0, 1, 0, 0])
        self.assertEqual(m['accuracy'], 0.75)
        self.assertEqual(m['precision'], 1.0)
        self.assertEqual(m['recall'], 0.5)
        self.assertAlmostEqual(m['f1'], 2 / 3)
        self.assertEqual(m['confusion_matrix'], [[2, 0], [1, 1]])

    def test_regression_metrics_values(self):
        m = regression_metrics([1.0, 2.0, 3.0], [1.0, 2.0, 5.0])
        self.assertAlmostEqual(m['mae'], 2 / 3)
        self.assertAlmostEqual(m['rmse'], (4 / 3) ** 0.5)
        self.assertAlmostEqual(m['r2'], -1.0)

    def test_clustering_metrics_keys(self):
        X = [[1.0, 1.0], [1.1, 1.0], [5.0, 5.0], [5.1, 5.0]]
        m = clustering_metrics(X, [0, 0, 1, 1])
        self.assertIn('silhouette', m)
        self.assertIn('inertia', m)
        self.assertTrue(-1.0 <= m['silhouette'] <= 1.0)


if __name__ == '__main__':
    unittest.main()
