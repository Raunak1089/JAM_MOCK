import unittest
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal

from jam_analytics import build_merit_lists, build_score_trends, get_merit_lists


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        self.attempts = [
            {'id': i, 'paper_id': i, 'test_type_id': 1, 'test_type_name': 'JAM',
             'status': 'submitted', 'score': Decimal(i),
             'submitted_at': datetime(2026, 1, i), 'paper_title': f'Paper {i}'}
            for i in range(1, 7)
        ]
        self.rows = [
            {'paper_id': 1, 'student_id': i, 'score': Decimal(10 - i),
             'full_name': f'Student {i}', 'paper_title': 'Paper 1'}
            for i in range(1, 7)
        ]

    def test_trend_requires_six_distinct_scored_papers(self):
        self.assertEqual(build_score_trends(self.attempts[:5]), [])
        repeated = dict(self.attempts[0], id=20, score=Decimal(25), submitted_at=datetime(2026, 2, 1))
        self.assertEqual(build_score_trends(self.attempts[:5] + [repeated]), [])
        points = build_score_trends(self.attempts + [repeated])[0]['points']
        self.assertEqual(len(points), 6)
        self.assertEqual(points[-1]['score'], 25)
        self.assertEqual(build_score_trends([dict(a, status='in_progress') for a in self.attempts]), [])

    def test_merit_requires_six_students_and_uses_best_score(self):
        self.assertEqual(build_merit_lists(self.rows[:5] + [dict(self.rows[0], score=30)]), [])
        self.rows[1]['score'] = self.rows[0]['score']
        entries = build_merit_lists(self.rows + [dict(self.rows[-1], score=30)])[0]['entries']
        self.assertEqual([entry['rank'] for entry in entries], [1, 2, 2, 4, 5, 6])
        self.assertEqual(entries[0]['student_id'], 6)

    def test_merit_query_is_scoped_to_submitted_student(self):
        calls = []
        rows = self.rows
        class Cursor:
            def execute(self, query, parameters):
                calls.append((query, parameters))
            def fetchall(self):
                return rows
        @contextmanager
        def database(dictionary=False):
            yield None, Cursor()
        self.assertEqual(len(get_merit_lists(database, 42)), 1)
        self.assertIn('mine.student_id = %s', calls[0][0])
        self.assertEqual(calls[0][1], (42,))
        get_merit_lists(database)
        self.assertEqual(calls[1][1], ())


if __name__ == '__main__':
    unittest.main()
