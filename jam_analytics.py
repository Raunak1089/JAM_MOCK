"""Read-only score trends and paper-specific merit lists for JAM Mock."""

from collections import defaultdict
from decimal import Decimal


def build_score_trends(attempts):
    """Use the latest scored submission per paper; require six distinct papers."""
    by_exam = defaultdict(dict)
    for attempt in attempts:
        if (attempt.get('status') != 'submitted' or attempt.get('score') is None
                or not attempt.get('paper_id') or not attempt.get('test_type_id')):
            continue
        when = (attempt.get('submitted_at') or attempt.get('last_saved_at')
                or attempt.get('started_at') or attempt.get('created_at'))
        if when is None:
            continue
        point = {
            'paper_id': attempt['paper_id'],
            'paper': attempt.get('paper_title') or attempt.get('paper_code') or 'Paper',
            'score': float(attempt['score']),
            'date': when.isoformat(),
            'attempt_id': attempt['id'],
        }
        papers = by_exam[(attempt['test_type_id'], attempt.get('test_type_name') or 'Mock test')]
        previous = papers.get(attempt['paper_id'])
        if previous is None or (point['date'], point['attempt_id']) > (previous['date'], previous['attempt_id']):
            papers[attempt['paper_id']] = point
    return [
        {'exam': exam_name, 'points': sorted(papers.values(), key=lambda p: (p['date'], p['attempt_id']))}
        for (_, exam_name), papers in sorted(by_exam.items(), key=lambda item: (item[0][1].casefold(), item[0][0]))
        if len(papers) > 5
    ]


def build_merit_lists(rows):
    """Rank each student's best submitted score per paper using competition ranks."""
    papers = {}
    for row in rows:
        if row.get('paper_id') is None or row.get('student_id') is None or row.get('score') is None:
            continue
        group = papers.setdefault(row['paper_id'], {
            'paper_id': row['paper_id'],
            'paper_code': row.get('paper_code') or '',
            'paper_title': row.get('paper_title') or 'Paper',
            'students': {},
        })
        student_id = row['student_id']
        score = Decimal(str(row['score']))
        previous = group['students'].get(student_id)
        if previous is None or score > previous['score']:
            group['students'][student_id] = {
                'student_id': student_id,
                'name': row.get('full_name') or 'Student',
                'score': score,
            }
    result = []
    for group in papers.values():
        if len(group['students']) <= 5:
            continue
        entries = sorted(group.pop('students').values(), key=lambda entry: (-entry['score'], entry['name'].casefold(), entry['student_id']))
        previous_score = None
        rank = 0
        for index, entry in enumerate(entries, start=1):
            if entry['score'] != previous_score:
                rank = index
                previous_score = entry['score']
            entry['rank'] = rank
        group['entries'] = entries
        result.append(group)
    return sorted(result, key=lambda group: (group['paper_title'].casefold(), group['paper_id']))


def get_merit_lists(database, student_id=None):
    """Fetch only papers submitted by this student, or all papers for admin."""
    student_filter = ''
    parameters = ()
    if student_id is not None:
        student_filter = '''AND EXISTS (
            SELECT 1 FROM exam_attempts mine
            WHERE mine.paper_id = a.paper_id AND mine.student_id = %s
              AND mine.status = 'submitted' AND mine.score IS NOT NULL
        )'''
        parameters = (student_id,)
    with database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''SELECT a.paper_id, a.student_id, a.score, s.full_name,
                      p.paper_code, p.title AS paper_title
               FROM exam_attempts a
               JOIN students s ON s.id = a.student_id
               JOIN papers p ON p.id = a.paper_id
               WHERE a.status = 'submitted' AND a.score IS NOT NULL ''' + student_filter,
            parameters,
        )
        return build_merit_lists(cursor.fetchall())
