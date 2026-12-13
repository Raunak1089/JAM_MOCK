from flask import Flask, request, send_file, render_template, redirect, url_for, jsonify, session
import mysql.connector
import os
import re
import secrets
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from string import Template

import base64
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import pickle
from googleapiclient.discovery import build
from google.auth.transport.requests import Request
import random

import json

from jam_analytics import build_score_trends, get_merit_lists



app = Flask(__name__)
app.secret_key = "manbearpig_MUDMAN888"




# ____________________________ JAM MOCK TEST _________________________________________


# --- DATABASE CONFIG ---
# Replace with your PythonAnywhere details
DB_CONFIG = {
    'user': 'Raunak1089',
    'password': 'rrray8840',
    'host': 'Raunak1089.mysql.pythonanywhere-services.com',
    'database': 'Raunak1089$jam_db'
}

BASE_DIR = Path(__file__).resolve().parent
PAPERS_DIR = BASE_DIR / 'jam_mock' / 'papers'
ALLOWED_QUESTION_TYPES = {'MCQ', 'MSQ', 'NAT'}
STUDENT_LOGIN_URL = 'https://raunak1089.pythonanywhere.com/jam_student_login'
STUDENT_OTP_TTL_SECONDS = 10 * 60
DISPLAY_TIMEZONE = ZoneInfo('Asia/Kolkata')
DATABASE_TIMEZONE = timezone(timedelta(hours=5, minutes=30))


@app.template_filter('jam_datetime')
def jam_datetime(value, format_string='%d %b %Y, %H:%M IST'):
    if value in (None, ''):
        return '-'

    if isinstance(value, str):
        value = value.strip()
        if not value:
            return '-'
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            for pattern in (
                '%Y-%m-%d %H:%M:%S.%f',
                '%Y-%m-%d %H:%M:%S',
                '%Y-%m-%d',
            ):
                try:
                    parsed = datetime.strptime(value, pattern)
                    break
                except ValueError:
                    continue
            else:
                return value
        value = parsed

    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.combine(value, datetime.min.time())
        except TypeError:
            return str(value)

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=DATABASE_TIMEZONE)
    return dt.astimezone(DISPLAY_TIMEZONE).strftime(format_string)


@contextmanager
def jam_database(dictionary=False):
    connection = mysql.connector.connect(**DB_CONFIG)
    connection.cmd_query("SET time_zone = '+05:30'")
    cursor = connection.cursor(dictionary=dictionary)
    try:
        yield connection, cursor
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


def jam_decimal_value(value):
    if isinstance(value, Decimal):
        return float(value)
    return value


def jam_normalize_email(email):
    return str(email or '').strip().lower()


def jam_validate_account_password(password, confirm_password=None):
    password = str(password or '')
    if len(password) < 6:
        raise ValueError('Password must contain at least 6 characters.')
    if len(password) > 255:
        raise ValueError('Password cannot exceed 255 characters.')
    if confirm_password is not None and password != str(confirm_password):
        raise ValueError('Password and confirm password do not match.')
    return password


def jam_generate_account_password():
    return secrets.token_hex(5)


def jam_render_email_file(filename, **values):
    template_path = BASE_DIR / 'jam_mock' / filename
    template_text = template_path.read_text(encoding='utf-8')
    return Template(template_text).safe_substitute(
        {key: str(value) for key, value in values.items()}
    )


def jam_store_student_otp(email, purpose):
    otp = f'{secrets.randbelow(1_000_000):06d}'
    session['jam_student_otp'] = {
        'email': jam_normalize_email(email),
        'purpose': purpose,
        'otp': otp,
        'expires_at': int(time.time()) + STUDENT_OTP_TTL_SECONDS,
    }
    session.modified = True
    return otp


def jam_verify_student_otp(email, purpose, otp):
    otp_data = session.get('jam_student_otp')
    if not isinstance(otp_data, dict):
        raise ValueError('Request a new OTP first.')
    if otp_data.get('email') != jam_normalize_email(email):
        raise ValueError('This OTP was issued for a different email address.')
    if otp_data.get('purpose') != purpose:
        raise ValueError('This OTP cannot be used for this request.')
    if int(otp_data.get('expires_at', 0)) < int(time.time()):
        session.pop('jam_student_otp', None)
        raise ValueError('The OTP has expired. Request a new OTP.')
    if not secrets.compare_digest(str(otp_data.get('otp', '')), str(otp or '').strip()):
        raise ValueError('The OTP is incorrect.')


def jam_consume_student_otp():
    session.pop('jam_student_otp', None)
    session.modified = True


def jam_validate_student_profile(data, require_password=False):
    full_name = str(data.get('full_name') or '').strip()
    mobile = str(data.get('mobile') or '').strip()
    email = jam_normalize_email(data.get('email'))
    if not full_name or not mobile or not email:
        raise ValueError('Name, mobile number, and email are required.')
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
        raise ValueError('Enter a valid email address.')
    try:
        grad_year = int(data.get('grad_year', ''))
    except (TypeError, ValueError):
        raise ValueError('Enter a valid graduation year.')
    if grad_year < 1900 or grad_year > 2200:
        raise ValueError('Enter a valid graduation year.')

    profile = {
        'full_name': full_name,
        'mobile': mobile,
        'email': email,
        'grad_year': grad_year,
    }
    if require_password:
        profile['password'] = jam_validate_account_password(
            data.get('password'),
            data.get('confirm_password'),
        )
    return profile


def jam_clear_attempt_session():
    for key in ('attempt_id', 'student_id', 'user_name'):
        session.pop(key, None)


def jam_get_logged_in_student():
    student_id = session.get('student_account_id')
    if not student_id:
        return None
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT id, full_name, mobile, email, password, grad_year,
                   email_verified_at, last_login_at, created_at
            FROM students
            WHERE id = %s
            ''',
            (student_id,),
        )
        student = cursor.fetchone()
    if not student or student['email_verified_at'] is None:
        session.pop('student_account_id', None)
        session.pop('student_account_name', None)
        return None
    return student


def jam_parse_mark(value, field_name, allow_negative=False):
    text = str(value if value is not None else '').strip().replace(' ', '')
    if not text:
        raise ValueError(f'{field_name} is required.')
    try:
        mark = Fraction(text)
    except (ValueError, ZeroDivisionError):
        raise ValueError(f'{field_name} must be a number or fraction such as 2, 0.5, or 2/3.')

    if allow_negative:
        if mark > 0:
            raise ValueError(f'{field_name} must be zero or negative, for example 0 or -1/3.')
    elif mark < 0:
        raise ValueError(f'{field_name} cannot be negative.')
    return mark


def jam_mark_label(mark, include_positive_sign=False):
    fraction = mark if isinstance(mark, Fraction) else Fraction(str(mark)).limit_denominator(1000)
    if fraction.denominator == 1:
        label = str(abs(fraction.numerator))
    else:
        label = f'{abs(fraction.numerator)}/{fraction.denominator}'
    if fraction < 0:
        return f'-{label}'
    if include_positive_sign and fraction > 0:
        return f'+{label}'
    return label


def jam_mark_input(value, mark):
    text = str(value).strip().replace(' ', '')
    if '/' in text:
        return jam_mark_label(mark)
    decimal_value = Decimal(text)
    normalized = format(decimal_value.normalize(), 'f')
    return '0' if normalized in {'-0', '+0'} else normalized


def jam_safe_json_filename(filename):
    clean_name = os.path.basename(str(filename or '').strip())
    if not clean_name or clean_name != str(filename or '').strip():
        raise ValueError('Invalid paper filename.')
    if not clean_name.lower().endswith('.json'):
        raise ValueError('Question papers must be JSON files.')
    return clean_name


def jam_resolve_paper_path(filename):
    clean_name = jam_safe_json_filename(filename)
    direct_path = PAPERS_DIR / clean_name
    if direct_path.is_file():
        return direct_path
    if PAPERS_DIR.is_dir():
        for file_path in PAPERS_DIR.iterdir():
            if file_path.is_file() and file_path.name.casefold() == clean_name.casefold():
                return file_path
    return direct_path


def jam_json_paper_files():
    if not PAPERS_DIR.is_dir():
        return []
    return sorted(
        (
            file_path for file_path in PAPERS_DIR.iterdir()
            if file_path.is_file() and file_path.suffix.casefold() == '.json'
        ),
        key=lambda file_path: file_path.name.casefold(),
    )


def jam_validate_paper_data(paper_data, expected_questions=None):
    errors = []
    if not isinstance(paper_data, dict):
        return ['The JSON root must be an object.']

    questions = paper_data.get('questions')
    answers = paper_data.get('answers')
    if not isinstance(questions, list):
        errors.append('"questions" must be an array.')
        questions = []
    if not isinstance(answers, list):
        errors.append('"answers" must be an array.')
        answers = []

    if len(questions) != len(answers):
        errors.append('The questions and answers arrays must have the same length.')
    if expected_questions is not None and len(questions) != expected_questions:
        errors.append(
            f'This test type requires {expected_questions} questions; the file contains {len(questions)}.'
        )

    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            errors.append(f'Question {index} must be an object.')
            continue
        if not isinstance(question.get('text'), str) or not question['text'].strip():
            errors.append(f'Question {index} must contain non-empty text.')
        options = question.get('options')
        if options is not None and (
            not isinstance(options, list)
            or not all(isinstance(option, str) for option in options)
        ):
            errors.append(f'Question {index} options must be an array of text values.')

    return errors


def jam_rule_for_question(exam_config, question_number):
    return next(
        (
            rule for rule in exam_config.get('rules', [])
            if int(rule['start']) <= question_number <= int(rule['end'])
        ),
        None,
    )


def jam_normalize_paper_format(paper_data, exam_config):
    if not isinstance(paper_data, dict) or not isinstance(paper_data.get('questions'), list):
        return False

    changed = False
    for question_number, question in enumerate(paper_data['questions'], start=1):
        if not isinstance(question, dict):
            continue
        rule = jam_rule_for_question(exam_config, question_number)
        if rule and str(rule['type']).upper() == 'NAT' and 'options' in question:
            question.pop('options')
            changed = True
    return changed


def jam_validate_paper_for_config(paper_data, exam_config):
    errors = jam_validate_paper_data(paper_data, exam_config['total_questions'])
    questions = paper_data.get('questions', []) if isinstance(paper_data, dict) else []
    answers = paper_data.get('answers', []) if isinstance(paper_data, dict) else []

    for question_number, question in enumerate(questions, start=1):
        rule = jam_rule_for_question(exam_config, question_number)
        if not rule or not isinstance(question, dict):
            continue
        if rule['type'] in {'MCQ', 'MSQ'}:
            options = question.get('options')
            if not isinstance(options, list) or len(options) < 2:
                errors.append(
                    f'Question {question_number} is {rule["type"]} and needs at least two options.'
                )
        elif rule['type'] == 'NAT' and 'options' in question:
            errors.append(
                f'Question {question_number} is NAT and must not contain an options field.'
            )
        if question_number <= len(answers) and jam_answer_is_empty(answers[question_number - 1]):
            errors.append(f'Question {question_number} needs a correct answer.')

    return errors


def jam_load_paper_file(filename, expected_questions=None):
    clean_name = jam_safe_json_filename(filename)
    file_path = jam_resolve_paper_path(clean_name)
    if not file_path.is_file():
        raise FileNotFoundError(f'Question paper {clean_name} was not found.')

    with file_path.open('r', encoding='utf-8-sig') as paper_file:
        paper_data = json.load(paper_file)

    errors = jam_validate_paper_data(paper_data, expected_questions)
    if errors:
        raise ValueError(' '.join(errors))
    return paper_data


def jam_infer_paper_metadata(paper_code, test_type_code):
    suffix = paper_code[len(test_type_code):].strip('_')
    parts = [part for part in suffix.split('_') if part]
    subject_code = parts[0] if parts else None
    year_label = ' '.join(parts[1:]) if len(parts) > 1 else None
    title = paper_code.replace('_', ' ')
    return title, subject_code, year_label


def jam_find_test_type_for_paper_code(cursor, paper_code):
    cursor.execute(
        '''
        SELECT id, code, name, total_questions
        FROM test_types
        ORDER BY LENGTH(code) DESC, code
        '''
    )
    for test_type in cursor.fetchall():
        code = test_type['code'].upper()
        if paper_code == code or paper_code.startswith(f'{code}_'):
            return test_type
    return None


def jam_get_upload_config(test_type):
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT section_code AS id, section_name AS name,
                   start_question AS start, end_question AS end
            FROM test_type_sections
            WHERE test_type_id = %s ORDER BY display_order
            ''',
            (test_type['id'],),
        )
        sections = cursor.fetchall()
        cursor.execute(
            '''
            SELECT start_question AS start, end_question AS end,
                   question_type AS type, correct_marks,
                   negative_marks_numerator AS negative_numerator,
                   negative_marks_denominator AS negative_denominator
            FROM test_type_question_rules
            WHERE test_type_id = %s ORDER BY display_order
            ''',
            (test_type['id'],),
        )
        rules = cursor.fetchall()

    if not sections or not rules:
        raise ValueError('Configure this test type before uploading papers for it.')

    normalized_rules = []
    for rule in rules:
        stored_correct_marks = str(rule['correct_marks'])
        correct_fraction = Fraction(stored_correct_marks).limit_denominator(1000)
        denominator = int(rule['negative_denominator'])
        incorrect_fraction = Fraction(-int(rule['negative_numerator']), denominator)
        normalized_rules.append({
            **rule,
            'correct_marks': float(correct_fraction),
            'correct_marks_label': jam_mark_input(stored_correct_marks, correct_fraction),
            'negative_marks': abs(float(incorrect_fraction)),
            'negative_label': jam_mark_label(incorrect_fraction),
        })

    return {
        'test_type_id': test_type['id'],
        'test_type_code': test_type['code'],
        'total_questions': int(test_type['total_questions']),
        'sections': sections,
        'rules': normalized_rules,
    }


def jam_sync_paper_catalog():
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)

    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            'SELECT id, code, total_questions FROM test_types ORDER BY LENGTH(code) DESC'
        )
        test_types = cursor.fetchall()
        cursor.execute(
            '''
            SELECT test_type_id, start_question AS start, end_question AS end,
                   question_type AS type
            FROM test_type_question_rules
            ORDER BY test_type_id, display_order
            '''
        )
        rules_by_test_type = {}
        for rule in cursor.fetchall():
            rules_by_test_type.setdefault(rule.pop('test_type_id'), []).append(rule)
        cursor.execute(
            'SELECT id, paper_code, json_filename, test_type_id FROM papers'
        )
        existing_papers = cursor.fetchall()

        by_filename = {paper['json_filename'].lower(): paper for paper in existing_papers}
        by_code = {paper['paper_code'].lower(): paper for paper in existing_papers}
        cursor.execute('UPDATE papers SET is_available = 0')

        for file_path in jam_json_paper_files():
            paper_code = file_path.stem.upper()
            paper = by_filename.get(file_path.name.lower()) or by_code.get(paper_code.lower())
            test_type = None

            if paper:
                test_type = next(
                    (item for item in test_types if item['id'] == paper['test_type_id']),
                    None,
                )
            else:
                test_type = next(
                    (
                        item for item in test_types
                        if paper_code.upper() == item['code'].upper()
                        or paper_code.upper().startswith(f"{item['code'].upper()}_")
                    ),
                    None,
                )

            if not test_type:
                continue

            question_count = 0
            is_available = 0
            try:
                with file_path.open('r', encoding='utf-8-sig') as paper_file:
                    paper_data = json.load(paper_file)
                paper_config = {
                    'total_questions': int(test_type['total_questions']),
                    'rules': rules_by_test_type.get(test_type['id'], []),
                }
                if paper_config['rules'] and jam_normalize_paper_format(
                    paper_data,
                    paper_config,
                ):
                    temporary_path = file_path.with_name(
                        f'.{file_path.name}.{os.getpid()}.tmp'
                    )
                    temporary_path.write_text(
                        json.dumps(paper_data, ensure_ascii=False, indent=2),
                        encoding='utf-8',
                    )
                    os.replace(str(temporary_path), str(file_path))
                questions = paper_data.get('questions') if isinstance(paper_data, dict) else None
                question_count = len(questions) if isinstance(questions, list) else 0
                is_available = 1 if paper_config['rules'] and not jam_validate_paper_for_config(
                    paper_data,
                    paper_config,
                ) else 0
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                pass

            if paper:
                cursor.execute(
                    '''
                    UPDATE papers
                    SET json_filename = %s, question_count = %s, is_available = %s
                    WHERE id = %s
                    ''',
                    (file_path.name, question_count, is_available, paper['id']),
                )
            else:
                title, subject_code, year_label = jam_infer_paper_metadata(
                    paper_code,
                    test_type['code'],
                )
                cursor.execute(
                    '''
                    INSERT INTO papers
                        (paper_code, title, test_type_id, subject_code, year_label,
                         json_filename, question_count, is_available, display_order)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 1000)
                    ''',
                    (
                        paper_code,
                        title,
                        test_type['id'],
                        subject_code,
                        year_label,
                        file_path.name,
                        question_count,
                        is_available,
                    ),
                )


def jam_get_available_papers():
    jam_sync_paper_catalog()
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT p.id, p.paper_code, p.title, p.subject_code, p.year_label,
                   p.question_count, t.code AS test_type_code, t.name AS test_type_name
            FROM papers p
            JOIN test_types t ON t.id = p.test_type_id
            WHERE p.is_available = 1
            ORDER BY t.name, p.display_order, p.title
            '''
        )
        papers = cursor.fetchall()

    groups = []
    for paper in papers:
        if not groups or groups[-1]['code'] != paper['test_type_code']:
            groups.append({
                'code': paper['test_type_code'],
                'name': paper['test_type_name'],
                'papers': [],
            })
        groups[-1]['papers'].append(paper)
    return groups


def jam_get_exam_config(paper_id):
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT p.id AS paper_id, p.paper_code, p.title, p.json_filename,
                     p.question_count, p.is_available,
                   t.id AS test_type_id, t.code AS test_type_code,
                   t.name AS test_type_name, t.duration_minutes,
                   t.total_questions
            FROM papers p
            JOIN test_types t ON t.id = p.test_type_id
            WHERE p.id = %s
            ''',
            (paper_id,),
        )
        paper = cursor.fetchone()
        if not paper:
            raise ValueError('The assigned paper no longer exists.')

        cursor.execute(
            '''
            SELECT section_code AS id, section_name AS name,
                   start_question AS start, end_question AS end
            FROM test_type_sections
            WHERE test_type_id = %s
            ORDER BY display_order
            ''',
            (paper['test_type_id'],),
        )
        sections = cursor.fetchall()
        cursor.execute(
            '''
            SELECT start_question AS start, end_question AS end,
                   question_type AS type, correct_marks,
                   negative_marks_numerator AS negative_numerator,
                   negative_marks_denominator AS negative_denominator
            FROM test_type_question_rules
            WHERE test_type_id = %s
            ORDER BY display_order
            ''',
            (paper['test_type_id'],),
        )
        rules = cursor.fetchall()

    if not sections or not rules:
        raise ValueError('The assigned test type is not fully configured.')

    normalized_rules = []
    configured_questions = 0
    for rule in rules:
        rule_type = str(rule['type']).upper()
        if rule_type not in ALLOWED_QUESTION_TYPES:
            raise ValueError(f'Unsupported question type: {rule_type}.')
        denominator = int(rule['negative_denominator'])
        if denominator <= 0:
            raise ValueError('Negative-mark denominators must be greater than zero.')
        start_question = int(rule['start'])
        end_question = int(rule['end'])
        stored_correct_marks = str(rule['correct_marks'])
        correct_fraction = Fraction(stored_correct_marks).limit_denominator(1000)
        incorrect_fraction = Fraction(-int(rule['negative_numerator']), denominator)
        configured_questions += end_question - start_question + 1
        normalized_rules.append({
            'start': start_question,
            'end': end_question,
            'type': rule_type,
            'correct_marks': float(correct_fraction),
            'correct_marks_label': jam_mark_input(stored_correct_marks, correct_fraction),
            'negative_numerator': int(rule['negative_numerator']),
            'negative_denominator': denominator,
            'negative_marks': abs(float(incorrect_fraction)),
            'negative_label': jam_mark_label(incorrect_fraction),
        })

    total_questions = int(paper['total_questions'])
    if configured_questions != total_questions:
        raise ValueError('The configured question rules do not cover the full test.')

    return {
        'paper_id': int(paper['paper_id']),
        'paper_code': paper['paper_code'],
        'title': paper['title'],
        'json_filename': paper['json_filename'],
        'test_type_code': paper['test_type_code'],
        'test_type_name': paper['test_type_name'],
        'duration_minutes': int(paper['duration_minutes']),
        'total_questions': total_questions,
        'sections': [
            {
                'id': section['id'],
                'name': section['name'],
                'start': int(section['start']),
                'end': int(section['end']),
            }
            for section in sections
        ],
        'rules': normalized_rules,
    }


def jam_normalize_saved_responses(raw_responses, total_questions, duration_minutes):
    empty_state = {
        'answers': [None] * total_questions,
        'times': [0] * total_questions,
        'time_left': duration_minutes * 60,
    }
    if not raw_responses:
        return empty_state

    try:
        saved = json.loads(raw_responses) if isinstance(raw_responses, str) else raw_responses
    except (TypeError, json.JSONDecodeError):
        return empty_state

    if isinstance(saved, list):
        saved = {'answers': saved}
    if not isinstance(saved, dict):
        return empty_state

    answers = saved.get('answers') if isinstance(saved.get('answers'), list) else []
    times = saved.get('times') if isinstance(saved.get('times'), list) else []
    normalized = {
        'answers': (answers + [None] * total_questions)[:total_questions],
        'times': (times + [0] * total_questions)[:total_questions],
        'time_left': saved.get('time_left', duration_minutes * 60),
    }
    try:
        normalized['time_left'] = max(0, min(
            int(normalized['time_left']),
            duration_minutes * 60,
        ))
    except (TypeError, ValueError):
        normalized['time_left'] = duration_minutes * 60
    return normalized


def jam_find_available_paper(cursor, selection):
    selection = str(selection or '').strip()
    if not selection:
        return None

    if selection.isdigit():
        where_clause = 'p.id = %s'
        parameter = int(selection)
    else:
        where_clause = 'p.paper_code = %s'
        parameter = selection

    cursor.execute(
        f'''
        SELECT p.id, p.paper_code, p.title, p.json_filename, p.question_count
        FROM papers p
        JOIN test_types t ON t.id = p.test_type_id
        WHERE {where_clause}
                    AND p.is_available = 1
        ''',
        (parameter,),
    )
    return cursor.fetchone()


def jam_generate_password(cursor):
    for _ in range(100):
        password = str(random.randint(100000, 999999))
        cursor.execute(
            'SELECT id FROM exam_attempts WHERE password = %s LIMIT 1',
            (password,),
        )
        if cursor.fetchone() is None:
            return password
    raise RuntimeError('A unique test password could not be generated.')


def jam_upsert_student(cursor, full_name, mobile, email, grad_year):
    normalized_email = jam_normalize_email(email)
    if not normalized_email:
        raise ValueError('Email is required.')

    cursor.execute(
        '''
        INSERT INTO students
            (full_name, mobile, email, password, email_verified_at, grad_year)
        VALUES (%s, %s, %s, %s, NOW(), %s)
        ON DUPLICATE KEY UPDATE
            id = LAST_INSERT_ID(id),
            full_name = VALUES(full_name),
            mobile = VALUES(mobile),
            grad_year = VALUES(grad_year)
        ''',
        (
            str(full_name or '').strip(),
            str(mobile or '').strip() or None,
            normalized_email,
            jam_generate_account_password(),
            grad_year,
        ),
    )
    return cursor.lastrowid


def jam_get_attempt_details(attempt_id):
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT a.id, a.student_id, a.paper_id, a.password,
                   a.status, a.exam_responses, a.config_snapshot, a.score,
                   a.started_at, a.last_saved_at, a.submitted_at, a.created_at,
                   s.full_name, s.mobile, s.email, s.grad_year,
                   p.paper_code, p.title AS paper_title, p.json_filename
            FROM exam_attempts a
            JOIN students s ON s.id = a.student_id
            LEFT JOIN papers p ON p.id = a.paper_id
            WHERE a.id = %s
            ''',
            (attempt_id,),
        )
        return cursor.fetchone()


def jam_get_attempt_config(attempt):
    snapshot = attempt.get('config_snapshot') if attempt else None
    if snapshot:
        try:
            config = json.loads(snapshot) if isinstance(snapshot, str) else snapshot
            if isinstance(config, dict) and config.get('rules') and config.get('sections'):
                for rule in config['rules']:
                    correct_fraction = Fraction(
                        str(rule.get('correct_marks', 0))
                    ).limit_denominator(1000)
                    rule['correct_marks'] = float(correct_fraction)
                    rule['correct_marks_label'] = rule.get(
                        'correct_marks_label',
                        jam_mark_label(correct_fraction),
                    )
                    negative_fraction = Fraction(
                        str(rule.get('negative_marks', 0))
                    ).limit_denominator(1000)
                    rule['negative_marks'] = abs(float(negative_fraction))
                    rule['negative_label'] = jam_mark_label(-abs(negative_fraction))
                return config
        except (TypeError, json.JSONDecodeError):
            pass
    return jam_get_exam_config(attempt['paper_id'])


def jam_create_attempt(cursor, student_id, paper, config):
    password = jam_generate_password(cursor)
    cursor.execute(
        '''
        INSERT INTO exam_attempts
            (student_id, paper_id, requested_paper_code, password, status, config_snapshot)
        VALUES (%s, %s, %s, %s, 'assigned', %s)
        ''',
        (
            student_id,
            paper['id'],
            paper['paper_code'],
            password,
            json.dumps(config),
        ),
    )
    return cursor.lastrowid, password


def jam_answer_is_empty(answer):
    return answer is None or answer == '' or answer == []


def jam_answer_letters(answer):
    if isinstance(answer, list):
        values = answer
    else:
        values = str(answer or '').split(',')
    return {str(value).strip().upper() for value in values if str(value).strip()}


def jam_answer_status(answer, correct_answer, question_type):
    if correct_answer == 'X':
        return 'correct'
    if jam_answer_is_empty(answer):
        return 'unattempted'

    is_correct = False
    if question_type == 'MSQ':
        is_correct = jam_answer_letters(answer) == jam_answer_letters(correct_answer)
    elif question_type == 'NAT':
        try:
            numeric_answer = float(answer)
            if isinstance(correct_answer, list) and len(correct_answer) == 2:
                lower, upper = float(correct_answer[0]), float(correct_answer[1])
                is_correct = lower <= numeric_answer <= upper
            else:
                is_correct = numeric_answer == float(correct_answer)
        except (TypeError, ValueError):
            is_correct = False
    else:
        is_correct = str(answer).strip().upper() == str(correct_answer).strip().upper()

    return 'correct' if is_correct else 'incorrect'


def jam_calculate_score(paper_data, exam_config, responses):
    answers = responses.get('answers', [])
    correct_answers = paper_data.get('answers', [])
    score = 0.0

    for question_number in range(1, exam_config['total_questions'] + 1):
        answer = answers[question_number - 1] if question_number <= len(answers) else None
        correct_answer = correct_answers[question_number - 1]
        rule = next(
            (
                item for item in exam_config['rules']
                if item['start'] <= question_number <= item['end']
            ),
            None,
        )
        if not rule:
            continue

        status = jam_answer_status(answer, correct_answer, rule['type'])
        if status == 'correct':
            score += float(rule['correct_marks'])
        elif status == 'incorrect':
            score -= float(rule['negative_marks'])

    return round(score, 3)


def jam_number_label(value):
    return f'{float(value):.3f}'.rstrip('0').rstrip('.')


def jam_build_instruction_data(exam_config):
    type_names = {
        'MCQ': 'Multiple Choice Questions',
        'MSQ': 'Multiple Select Questions',
        'NAT': 'Numerical Answer Type',
    }
    sections = []
    total_marks = Fraction(0)
    paper_types = []

    for section in exam_config['sections']:
        section_groups = []
        section_marks = Fraction(0)
        section_types = []

        for rule in exam_config['rules']:
            start = max(int(section['start']), int(rule['start']))
            end = min(int(section['end']), int(rule['end']))
            if start > end:
                continue

            question_type = str(rule['type']).upper()
            if question_type not in section_types:
                section_types.append(question_type)
            if question_type not in paper_types:
                paper_types.append(question_type)
            question_count = end - start + 1
            correct_marks = Fraction(str(rule['correct_marks'])).limit_denominator(1000)
            group_marks = question_count * correct_marks
            section_marks += group_marks
            total_marks += group_marks
            incorrect_marks_label = rule.get('negative_label', '0')
            section_groups.append({
                'start': start,
                'end': end,
                'count': question_count,
                'range_label': f'Q.{start}' if start == end else f'Q.{start} – Q.{end}',
                'type': question_type,
                'type_name': type_names[question_type],
                'correct_marks_label': rule.get(
                    'correct_marks_label',
                    jam_mark_label(correct_marks),
                ),
                'incorrect_marks_label': incorrect_marks_label,
                'deduction_marks_label': incorrect_marks_label.lstrip('-'),
            })

        sections.append({
            'id': section['id'],
            'name': section['name'],
            'start': int(section['start']),
            'end': int(section['end']),
            'question_count': int(section['end']) - int(section['start']) + 1,
            'total_marks_label': jam_number_label(float(section_marks)),
            'types': [
                {'code': question_type, 'name': type_names[question_type]}
                for question_type in section_types
            ],
            'groups': section_groups,
            'negative_groups': [
                group for group in section_groups
                if group['incorrect_marks_label'] != '0'
            ],
            'zero_negative_groups': [
                group for group in section_groups
                if group['incorrect_marks_label'] == '0'
            ],
        })

    number_words = {
        1: 'one', 2: 'two', 3: 'three', 4: 'four', 5: 'five',
        6: 'six', 7: 'seven', 8: 'eight', 9: 'nine', 10: 'ten',
    }
    section_ids = [str(section['id']) for section in sections]
    if len(section_ids) > 1:
        section_labels_sentence = f"{', '.join(section_ids[:-1])} and {section_ids[-1]}"
    else:
        section_labels_sentence = section_ids[0] if section_ids else ''

    return {
        'paper_code': exam_config['paper_code'],
        'paper_title': exam_config['title'],
        'test_type_code': exam_config.get('test_type_code', ''),
        'test_type_name': exam_config.get('test_type_name') or exam_config.get('test_type_code', 'Examination'),
        'duration_minutes': int(exam_config['duration_minutes']),
        'total_questions': int(exam_config['total_questions']),
        'total_marks_label': jam_number_label(float(total_marks)),
        'section_count': len(sections),
        'section_count_word': number_words.get(len(sections), str(len(sections))),
        'section_labels': ', '.join(str(section['id']) for section in sections),
        'section_labels_sentence': section_labels_sentence,
        'question_types': [
            {'code': question_type, 'name': type_names[question_type]}
            for question_type in paper_types
        ],
        'sections': sections,
    }


def jam_time_label(value):
    try:
        total_seconds = max(0, int(float(value)))
    except (TypeError, ValueError):
        total_seconds = 0
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f'{hours}h {minutes}m {seconds}s'
    if minutes:
        return f'{minutes}m {seconds}s'
    return f'{seconds}s'


def jam_answer_label(answer, question_type):
    if jam_answer_is_empty(answer):
        return 'Not answered'
    if question_type == 'NAT' and isinstance(answer, list) and len(answer) == 2:
        return f'{answer[0]} to {answer[1]}'
    if isinstance(answer, list):
        return ', '.join(str(value) for value in answer)
    return str(answer)


def jam_build_attempt_report(attempt, paper_data, exam_config):
    responses = jam_normalize_saved_responses(
        attempt.get('exam_responses'),
        exam_config['total_questions'],
        exam_config['duration_minutes'],
    )
    answers = responses['answers']
    times = responses['times']
    correct_answers = paper_data['answers']
    counts = {'correct': 0, 'incorrect': 0, 'unattempted': 0}
    question_rows = []
    total_marks = 0.0

    for question_number, question in enumerate(paper_data['questions'], start=1):
        rule = next(
            item for item in exam_config['rules']
            if item['start'] <= question_number <= item['end']
        )
        answer = answers[question_number - 1]
        correct_answer = correct_answers[question_number - 1]
        status = jam_answer_status(answer, correct_answer, rule['type'])
        counts[status] += 1
        total_marks += float(rule['correct_marks'])

        is_choice_question = rule['type'] in {'MCQ', 'MSQ'}
        selected_letters = (
            jam_answer_letters(answer)
            if is_choice_question and not jam_answer_is_empty(answer)
            else set()
        )
        correct_letters = (
            jam_answer_letters(correct_answer)
            if is_choice_question and correct_answer != 'X'
            else set()
        )
        options = []
        choice_options = question.get('options') or [] if is_choice_question else []
        for option_index, option_text in enumerate(choice_options):
            letter = chr(65 + option_index)
            selected = letter in selected_letters
            correct = letter in correct_letters
            if correct_answer == 'X':
                option_state = 'neutral'
            elif correct and selected:
                option_state = 'correct-selected'
            elif correct:
                option_state = 'correct-unselected'
            elif selected:
                option_state = 'incorrect-selected'
            else:
                option_state = 'neutral'
            options.append({
                'letter': letter,
                'text': option_text,
                'selected': selected,
                'correct': correct,
                'state': option_state,
            })

        time_seconds = times[question_number - 1]
        question_rows.append({
            'number': question_number,
            'question': question,
            'rule': rule,
            'status': status,
            'status_label': status.capitalize(),
            'options': options,
            'selected_answer': jam_answer_label(answer, rule['type']),
            'correct_answer': (
                'Marks awarded to all'
                if correct_answer == 'X'
                else jam_answer_label(correct_answer, rule['type'])
            ),
            'all_awarded': correct_answer == 'X',
            'time_label': jam_time_label(time_seconds),
        })

    attempted = counts['correct'] + counts['incorrect']
    total_questions = exam_config['total_questions']
    accuracy = counts['correct'] / attempted * 100 if attempted else 0
    obtained_marks = jam_calculate_score(paper_data, exam_config, responses)
    correct_degrees = counts['correct'] / total_questions * 360 if total_questions else 0
    incorrect_degrees = (
        (counts['correct'] + counts['incorrect']) / total_questions * 360
        if total_questions else 0
    )

    return {
        'attempt_id': attempt['id'],
        'student_name': attempt['full_name'],
        'student_email': attempt['email'],
        'paper_code': exam_config['paper_code'],
        'paper_title': exam_config['title'],
        'submitted_at': attempt.get('submitted_at'),
        'counts': counts,
        'attempted': attempted,
        'total_questions': total_questions,
        'accuracy': round(accuracy, 2),
        'accuracy_label': f'{accuracy:.2f}',
        'obtained_marks': obtained_marks,
        'obtained_marks_label': jam_number_label(obtained_marks),
        'total_marks': round(total_marks, 3),
        'total_marks_label': jam_number_label(total_marks),
        'correct_degrees': round(correct_degrees, 3),
        'incorrect_degrees': round(incorrect_degrees, 3),
        'question_rows': question_rows,
    }


def jam_validate_ranges(items, total_questions, item_name):
    if not isinstance(items, list) or not items:
        raise ValueError(f'At least one {item_name} is required.')

    expected_start = 1
    normalized = []
    for display_order, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise ValueError(f'Each {item_name} must be an object.')
        try:
            start = int(item.get('start'))
            end = int(item.get('end'))
        except (TypeError, ValueError):
            raise ValueError(f'Every {item_name} needs numeric start and end questions.')
        if start != expected_start or end < start or end > total_questions:
            raise ValueError(
                f'{item_name.capitalize()} ranges must be continuous from question 1 through {total_questions}.'
            )
        normalized.append({**item, 'start': start, 'end': end, 'display_order': display_order})
        expected_start = end + 1

    if expected_start != total_questions + 1:
        raise ValueError(
            f'{item_name.capitalize()} ranges must end at question {total_questions}.'
        )
    return normalized


def jam_validate_test_type_payload(data):
    code = str(data.get('code') or '').strip().upper()
    name = str(data.get('name') or '').strip()
    if not re.fullmatch(r'[A-Z0-9_-]{2,30}', code):
        raise ValueError('Test type code must contain 2-30 letters, numbers, underscores, or hyphens.')
    if not name:
        raise ValueError('Test type name is required.')

    try:
        duration_minutes = int(data.get('duration_minutes'))
        total_questions = int(data.get('total_questions'))
    except (TypeError, ValueError):
        raise ValueError('Duration and total questions must be whole numbers.')
    if duration_minutes <= 0 or total_questions <= 0:
        raise ValueError('Duration and total questions must be greater than zero.')

    sections = jam_validate_ranges(data.get('sections'), total_questions, 'section')
    rules = jam_validate_ranges(data.get('rules'), total_questions, 'question rule')

    for section in sections:
        section['id'] = str(section.get('id') or '').strip().upper()
        section['name'] = str(section.get('name') or '').strip()
        if not section['id'] or not section['name']:
            raise ValueError('Every section needs a code and name.')

    for rule in rules:
        rule['type'] = str(rule.get('type') or '').strip().upper()
        if rule['type'] not in ALLOWED_QUESTION_TYPES:
            raise ValueError('Question type must be MCQ, MSQ, or NAT.')
        correct_mark = jam_parse_mark(rule.get('correct_marks'), 'Correct-response marks')
        incorrect_mark = jam_parse_mark(
            rule.get('incorrect_marks', 0),
            'Incorrect-response marks',
            allow_negative=True,
        )
        rule['correct_marks'] = jam_mark_input(rule.get('correct_marks'), correct_mark)
        rule['correct_marks_label'] = rule['correct_marks']
        rule['negative_numerator'] = abs(incorrect_mark.numerator)
        rule['negative_denominator'] = incorrect_mark.denominator
        rule['incorrect_marks'] = jam_mark_label(incorrect_mark)

    return {
        'id': data.get('id'),
        'code': code,
        'name': name,
        'duration_minutes': duration_minutes,
        'total_questions': total_questions,
        'sections': sections,
        'rules': rules,
    }


def jam_response_summary(raw_responses):
    if not raw_responses:
        return {'attempted': 0, 'total_saved': 0, 'json': ''}
    try:
        data = json.loads(raw_responses) if isinstance(raw_responses, str) else raw_responses
    except (TypeError, json.JSONDecodeError):
        return {'attempted': 0, 'total_saved': 0, 'json': str(raw_responses)}
    if isinstance(data, list):
        answers = data
        data = {'answers': data}
    else:
        answers = data.get('answers', []) if isinstance(data, dict) else []
    return {
        'attempted': sum(not jam_answer_is_empty(answer) for answer in answers),
        'total_saved': len(answers),
        'json': json.dumps(data, indent=2),
    }


def jam_backfill_attempt_metadata():
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT id, paper_id, status, exam_responses, config_snapshot, score
            FROM exam_attempts
            WHERE paper_id IS NOT NULL
              AND (config_snapshot IS NULL OR (status = 'submitted' AND score IS NULL))
            ORDER BY id
            '''
        )
        attempts = cursor.fetchall()

    for attempt in attempts:
        try:
            config = jam_get_attempt_config(attempt)
        except (ValueError, json.JSONDecodeError):
            continue

        score = attempt['score']
        if attempt['status'] == 'submitted' and score is None:
            try:
                responses = jam_normalize_saved_responses(
                    attempt['exam_responses'],
                    config['total_questions'],
                    config['duration_minutes'],
                )
                paper_data = jam_load_paper_file(
                    config['json_filename'],
                    config['total_questions'],
                )
                score = jam_calculate_score(paper_data, config, responses)
            except (FileNotFoundError, ValueError, json.JSONDecodeError):
                score = None

        try:
            with jam_database() as (_, cursor):
                cursor.execute(
                    '''
                    UPDATE exam_attempts
                    SET config_snapshot = COALESCE(config_snapshot, %s),
                        score = CASE
                            WHEN status = 'submitted' AND score IS NULL THEN %s
                            ELSE score
                        END
                    WHERE id = %s
                    ''',
                    (json.dumps(config), score, attempt['id']),
                )
        except (TypeError, ValueError):
            continue


def jam_get_admin_data():
    jam_sync_paper_catalog()
    jam_backfill_attempt_metadata()
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT
                (SELECT COUNT(*) FROM students) AS students,
                (SELECT COUNT(*) FROM papers WHERE is_available = 1) AS papers,
                (SELECT COUNT(*) FROM exam_attempts) AS attempts,
                (SELECT COUNT(*) FROM exam_attempts WHERE status = 'submitted') AS submitted,
                (SELECT COUNT(*) FROM exam_attempts WHERE status = 'in_progress') AS in_progress
            '''
        )
        stats = cursor.fetchone()

        cursor.execute(
            '''
                 SELECT s.id, s.full_name, s.mobile, s.email, s.password,
                     s.email_verified_at, s.last_login_at, s.grad_year,
                     s.created_at, COUNT(a.id) AS attempt_count,
                   MAX(a.created_at) AS latest_attempt_at
            FROM students s
            LEFT JOIN exam_attempts a ON a.student_id = s.id
                 GROUP BY s.id, s.full_name, s.mobile, s.email, s.password,
                    s.email_verified_at, s.last_login_at, s.grad_year, s.created_at
            ORDER BY s.full_name, s.id
            '''
        )
        students = cursor.fetchall()

        cursor.execute(
            '''
            SELECT a.id, a.student_id, a.password, a.status,
                   a.exam_responses, a.score, a.started_at, a.last_saved_at,
                   a.submitted_at, a.created_at, s.full_name, s.email,
                   p.paper_code, p.title AS paper_title
            FROM exam_attempts a
            JOIN students s ON s.id = a.student_id
            LEFT JOIN papers p ON p.id = a.paper_id
            ORDER BY a.created_at DESC, a.id DESC
            '''
        )
        attempts = cursor.fetchall()

        cursor.execute(
            '''
            SELECT p.id, p.paper_code, p.title, p.subject_code, p.year_label,
                     p.json_filename, p.question_count, p.is_available,
                   p.display_order, t.id AS test_type_id, t.code AS test_type_code,
                     t.name AS test_type_name, t.total_questions
            FROM papers p
            JOIN test_types t ON t.id = p.test_type_id
            ORDER BY t.name, p.display_order, p.title
            '''
        )
        papers = cursor.fetchall()

        cursor.execute(
            '''
            SELECT id, code, name, duration_minutes, total_questions
            FROM test_types
            ORDER BY name
            '''
        )
        test_types = cursor.fetchall()
        cursor.execute(
            '''
            SELECT test_type_id, section_code AS id, section_name AS name,
                   start_question AS start, end_question AS end
            FROM test_type_sections
            ORDER BY test_type_id, display_order
            '''
        )
        sections = cursor.fetchall()
        cursor.execute(
            '''
            SELECT test_type_id, start_question AS start, end_question AS end,
                   question_type AS type, correct_marks,
                   negative_marks_numerator AS negative_numerator,
                   negative_marks_denominator AS negative_denominator
            FROM test_type_question_rules
            ORDER BY test_type_id, display_order
            '''
        )
        rules = cursor.fetchall()

    for attempt in attempts:
        attempt['score'] = jam_decimal_value(attempt['score'])
        attempt['response_summary'] = jam_response_summary(attempt.pop('exam_responses'))

    config_by_id = {test_type['id']: test_type for test_type in test_types}
    for test_type in test_types:
        test_type['duration_minutes'] = int(test_type['duration_minutes'])
        test_type['total_questions'] = int(test_type['total_questions'])
        test_type['sections'] = []
        test_type['rules'] = []
    for section in sections:
        config_by_id[section.pop('test_type_id')]['sections'].append(section)
    for rule in rules:
        stored_correct_marks = str(rule['correct_marks'])
        correct_fraction = Fraction(stored_correct_marks).limit_denominator(1000)
        incorrect_fraction = Fraction(
            -int(rule['negative_numerator']),
            int(rule['negative_denominator']),
        )
        rule['correct_marks'] = float(correct_fraction)
        rule['correct_marks_input'] = jam_mark_input(stored_correct_marks, correct_fraction)
        rule['incorrect_marks'] = jam_mark_label(incorrect_fraction)
        config_by_id[rule.pop('test_type_id')]['rules'].append(rule)

    for paper in papers:
        file_path = jam_resolve_paper_path(paper['json_filename'])
        paper['file_exists'] = file_path.is_file()
        paper['modified_at'] = (
            datetime.fromtimestamp(file_path.stat().st_mtime, tz=DISPLAY_TIMEZONE)
            if paper['file_exists'] else None
        )
        if paper['file_exists']:
            try:
                jam_load_paper_file(paper['json_filename'], int(paper['total_questions']))
                paper['availability_error'] = None
            except (OSError, ValueError, json.JSONDecodeError) as error:
                paper['availability_error'] = str(error)
        else:
            paper['availability_error'] = 'File not found on disk.'

    paper_groups = []
    for paper in papers:
        if not paper['file_exists']:
            continue
        if not paper_groups or paper_groups[-1]['code'] != paper['test_type_code']:
            paper_groups.append({
                'code': paper['test_type_code'],
                'name': paper['test_type_name'],
                'papers': [],
            })
        paper_groups[-1]['papers'].append(paper)

    return stats, students, attempts, papers, paper_groups, test_types


# --- GMAIL API SETUP ---
SCOPES = ['https://mail.google.com/']

def jam_get_service():
    creds = None
    # PATH UPDATE: jam_mock/
    token_path = 'jam_mock/token.pickle'
    creds_path = 'jam_mock/credentials.json'

    if os.path.exists(token_path):
        with open(token_path, 'rb') as token:
            creds = pickle.load(token)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            # SERVER NOTE: We cannot run local_server on PythonAnywhere because there is no browser.
            # If the token is totally invalid, we must return None.
            return None

        # Save the credentials for the next run
        with open(token_path, 'wb') as token:
            pickle.dump(creds, token)

    # PYTHONANYWHERE FIX: cache_discovery=False is required here
    service = build('gmail', 'v1', credentials=creds, cache_discovery=False)
    return service

def jam_create_message(sender, to, subject, message_text):
    message = MIMEMultipart()
    message['to'] = to
    message['from'] = sender
    message['subject'] = subject

    message.attach(MIMEText(message_text, 'html'))

    raw_message = base64.urlsafe_b64encode(message.as_string().encode('utf-8'))
    return {'raw': raw_message.decode('utf-8')}

def jam_send_message(service, user_id, message):
    try:
        message = service.users().messages().send(userId=user_id, body=message).execute()
        return message
    except Exception as e:
        print('An error occurred: {}'.format(e))
        return None

# --- MAIN LOGIC FUNCTION ---

def jam_send_credentials(name, email, password, paper_id):
    try:
        # 1. Get Service
        service = jam_get_service()
        if not service:
            return False, "Failed to connect (Token missing or invalid)"

        # 2. Prepare Email Body
        email_body = f"""
        <html>
        <body style="font-family: 'Segoe UI', Helvetica, Arial, sans-serif; background-color: #f4f6f9; margin: 0; padding: 0;">

            <div style="max-width: 600px; margin: 30px auto; background-color: #ffffff; padding: 40px; border-radius: 12px; box-shadow: 0 5px 20px rgba(108, 92, 231, 0.1); border-top: 6px solid #6C5CE7;">

                <div style="text-align: center; margin-bottom: 30px; border-bottom: 1px solid #eeeeee; padding-bottom: 20px;">
                    <img src="https://raunak1089.github.io/Required-files/Mercury/mercury_logo.png" alt="Mercury Logo" style="height: 50px; width: auto;">
                    <h2 style="color: #2D3436; margin: 10px 0 0 0; font-size: 24px; font-family: 'Segoe UI', sans-serif;">Registration Successful</h2>
                </div>

                <p style="font-size: 16px; color: #555555; line-height: 1.6;">Dear {name.split(' ')[0].capitalize()},</p>

                <p style="font-size: 16px; color: #555555; line-height: 1.6;">
                    Thank you for choosing <strong>Mercury</strong> for your preparation. Your mock test account has been created. Please find your login credentials below:
                </p>

                <div style="background-color: #F0F3FF; border: 1px solid #e0e6ed; border-left: 5px solid #6C5CE7; padding: 25px; margin: 25px 0; border-radius: 6px;">
                    <p style="margin: 5px 0; font-size: 15px; color: #2D3436;">
                        <strong>Test Paper:</strong> <span style="color: #6C5CE7; font-weight: bold; font-size: 16px;">{paper_id}</span>
                    </p>
                    <p style="margin: 10px 0 5px 0; font-size: 15px; color: #2D3436;">
                        <strong>Email ID:</strong> <span style="color: #555;">{email}</span>
                    </p>
                    <p style="margin: 10px 0 5px 0; font-size: 15px; color: #2D3436;">
                        <strong>Password:</strong> <span style="background-color: #E8F7F6; color: #00b894; padding: 5px 10px; border-radius: 4px; font-weight: bold; border: 1px solid #00CEC9; letter-spacing: 1px;">{password}</span>
                    </p>
                </div>

                <div style="text-align: center; margin: 35px 0;">
                    <a href="http://raunak1089.pythonanywhere.com/jam_login" style="background-color: #6C5CE7; color: #ffffff; padding: 14px 30px; text-decoration: none; border-radius: 50px; font-weight: bold; font-size: 16px; display: inline-block; box-shadow: 0 4px 15px rgba(108, 92, 231, 0.3);">Attempt Test Now</a>
                </div>

                <div style="background-color: #f9f9f9; padding: 20px; border-radius: 8px; font-size: 14px; color: #555; margin-top: 30px;">
                    <h3 style="margin-top: 0; color: #2D3436; font-size: 16px; border-bottom: 2px solid #00CEC9; display: inline-block; padding-bottom: 5px;">Important Instructions</h3>
                    <ul style="padding-left: 20px; margin-top: 15px; line-height: 1.6;">
                        <li style="margin-bottom: 10px;">
                            <strong>One-Time Attempt:</strong> You may start the test whenever you wish, but please note that these credentials allow for <strong>only one attempt</strong>. Once submitted, you cannot retake the test.
                        </li>
                        <li style="margin-bottom: 10px;">
                            <strong>Retake / New Paper:</strong> To attempt this paper again or try a different paper, please visit <a href="https://raunak1089.pythonanywhere.com/jam_landing" style="color:#6C5CE7; text-decoration:none; font-weight:bold;">our registration page</a> and register again.
                        </li>
                        <li>
                            <strong>Results & Solutions:</strong> To check which questions went wrong and view your detailed result report, simply <a href="https://raunak1089.pythonanywhere.com/jam_login" style="color:#6C5CE7; text-decoration:none; font-weight:bold;">login here</a> using the same password shared above.
                        </li>
                    </ul>
                </div>

                <div style="text-align: center; margin-top: 40px; border-top: 1px solid #eeeeee; padding-top: 20px;">
                    <p style="font-size: 12px; color: #999;">
                        &copy; 2025 Mercury - The Sufficient Statistic for Success.<br>
                        Need help? Reply to this email.
                    </p>
                </div>
            </div>
        </body>
        </html>
        """

        # 3. Create Message
        msg = jam_create_message(
            sender='m.ost1001wante.d@gmail.com',
            to=email,
            subject=f'{paper_id.split("_")[0]} Mock Test Login Credentials',
            message_text=email_body
        )

        # 4. Send Message
        result = jam_send_message(service, 'me', msg)

        if result:
            return True, "Email sent successfully"
        else:
            return False, "Gmail API returned no result"

    except Exception as e:
        return False, str(e)


def jam_send_student_otp(name, email, otp, purpose):
    try:
        service = jam_get_service()
        if not service:
            return False, 'Failed to connect (Token missing or invalid)'

        action = 'complete your registration' if purpose == 'register' else 'reset your password'
        email_body = jam_render_email_file(
            'student_otp_email.html',
            first_name=(str(name or '').strip().split(' ')[0] or 'Student').capitalize(),
            otp=otp,
            action=action,
            expiry_minutes=STUDENT_OTP_TTL_SECONDS // 60,
        )
        message = jam_create_message(
            sender='m.ost1001wante.d@gmail.com',
            to=email,
            subject='Mercury student account verification code',
            message_text=email_body,
        )
        result = jam_send_message(service, 'me', message)
        return (True, 'OTP sent successfully') if result else (False, 'Gmail API returned no result')
    except Exception as error:
        return False, str(error)


def jam_send_student_welcome(name, email, password):
    try:
        service = jam_get_service()
        if not service:
            return False, 'Failed to connect (Token missing or invalid)'

        email_body = jam_render_email_file(
            'student_welcome_email.html',
            first_name=(str(name or '').strip().split(' ')[0] or 'Student').capitalize(),
            email=email,
            password=password,
            login_url=STUDENT_LOGIN_URL,
        )
        message = jam_create_message(
            sender='m.ost1001wante.d@gmail.com',
            to=email,
            subject='Your Mercury student account is ready',
            message_text=email_body,
        )
        result = jam_send_message(service, 'me', message)
        return (True, 'Welcome email sent successfully') if result else (False, 'Gmail API returned no result')
    except Exception as error:
        return False, str(error)

# --- ROUTES ---


@app.route('/jam_terms')
def jam_terms():
    return render_template('jam_mock/terms.html')

@app.route('/jam_landing')
def jam_home():
    registration_result = session.pop('jam_registration_result', None)
    try:
        student_account = jam_get_logged_in_student()
    except Exception:
        student_account = None
    try:
        paper_groups = jam_get_available_papers()
        paper_error = None
    except Exception as error:
        paper_groups = []
        paper_error = str(error)

    return render_template(
        'jam_mock/landing.html',
        paper_groups=paper_groups,
        paper_error=paper_error,
        success=bool(registration_result),
        custom_request=False,
        registration_result=registration_result,
        student_account=student_account,
    )


@app.route('/jam_student_register', methods=['GET', 'POST'])
def jam_student_register():
    if request.method == 'GET':
        if jam_get_logged_in_student():
            return redirect(url_for('jam_student_dashboard'))
        return render_template('jam_mock/student_register.html')

    try:
        profile = jam_validate_student_profile(request.form, require_password=True)
        jam_verify_student_otp(profile['email'], 'register', request.form.get('otp'))

        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                'SELECT id FROM students WHERE LOWER(email) = %s LIMIT 1',
                (profile['email'],),
            )
            if cursor.fetchone():
                raise ValueError('An account already exists for this email. Log in instead.')
            cursor.execute(
                '''
                INSERT INTO students
                    (full_name, mobile, email, password, email_verified_at,
                     last_login_at, grad_year)
                VALUES (%s, %s, %s, %s, NOW(), NOW(), %s)
                ''',
                (
                    profile['full_name'], profile['mobile'], profile['email'],
                    profile['password'], profile['grad_year'],
                ),
            )
            student_id = cursor.lastrowid

        jam_consume_student_otp()
        jam_clear_attempt_session()
        session['student_account_id'] = student_id
        session['student_account_name'] = profile['full_name']
        email_sent, email_message = jam_send_student_welcome(
            profile['full_name'], profile['email'], profile['password'],
        )
        session['jam_student_notice'] = (
            'Your account was created. Welcome to Mercury.'
            if email_sent
            else f'Your account was created, but the welcome email could not be sent: {email_message}'
        )
        return redirect(url_for('jam_student_dashboard'))
    except mysql.connector.IntegrityError:
        error = 'An account already exists for this email. Log in instead.'
    except (TypeError, ValueError) as exception:
        error = str(exception)
    except Exception as exception:
        error = f'Account creation failed: {exception}'

    return render_template(
        'jam_mock/student_register.html',
        error=error,
        form_data=request.form,
        otp_sent=True,
    ), 400


@app.route('/jam_student_register/otp', methods=['POST'])
def jam_student_registration_otp():
    try:
        data = request.get_json(silent=True) or {}
        profile = jam_validate_student_profile(data, require_password=True)
        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                'SELECT id FROM students WHERE LOWER(email) = %s LIMIT 1',
                (profile['email'],),
            )
            if cursor.fetchone():
                return jsonify({
                    'status': 'error',
                    'message': 'An account already exists for this email. Log in instead.',
                }), 409

        otp = jam_store_student_otp(profile['email'], 'register')
        sent, message = jam_send_student_otp(
            profile['full_name'], profile['email'], otp, 'register',
        )
        if not sent:
            jam_consume_student_otp()
            return jsonify({'status': 'error', 'message': f'OTP email failed: {message}'}), 502
        return jsonify({'status': 'success', 'message': 'OTP sent. It expires in 10 minutes.'})
    except (TypeError, ValueError) as exception:
        return jsonify({'status': 'error', 'message': str(exception)}), 400
    except Exception as exception:
        return jsonify({'status': 'error', 'message': str(exception)}), 500


@app.route('/jam_student_login', methods=['GET', 'POST'])
def jam_student_login():
    if request.method == 'GET':
        if jam_get_logged_in_student():
            return redirect(url_for('jam_student_dashboard'))
        return render_template('jam_mock/student_login.html')

    email = jam_normalize_email(request.form.get('email'))
    password = str(request.form.get('password') or '')
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT id, full_name, password, email_verified_at
            FROM students
            WHERE LOWER(email) = %s
            LIMIT 1
            ''',
            (email,),
        )
        student = cursor.fetchone()
        password_matches = (
            student
            and student['password'] is not None
            and secrets.compare_digest(str(student['password']), password)
        )
        if password_matches and student['email_verified_at'] is not None:
            cursor.execute(
                'UPDATE students SET last_login_at = NOW() WHERE id = %s',
                (student['id'],),
            )

    if not student or not password_matches:
        return render_template(
            'jam_mock/student_login.html',
            error='Invalid email or password.',
            email=email,
        ), 401
    if student['email_verified_at'] is None:
        return render_template(
            'jam_mock/student_login.html',
            error='This email address has not been verified.',
            email=email,
        ), 403

    jam_clear_attempt_session()
    session['student_account_id'] = student['id']
    session['student_account_name'] = student['full_name']
    return redirect(url_for('jam_student_dashboard'))


@app.route('/jam_student_forgot_password', methods=['GET', 'POST'])
def jam_student_forgot_password():
    if request.method == 'GET':
        return render_template('jam_mock/student_forgot_password.html')

    try:
        email = jam_normalize_email(request.form.get('email'))
        password = jam_validate_account_password(
            request.form.get('password'),
            request.form.get('confirm_password'),
        )
        jam_verify_student_otp(email, 'reset', request.form.get('otp'))
        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                '''
                SELECT id, full_name
                FROM students
                WHERE LOWER(email) = %s AND email_verified_at IS NOT NULL
                LIMIT 1
                ''',
                (email,),
            )
            student = cursor.fetchone()
            if not student:
                raise ValueError('No verified account was found for this email.')
            cursor.execute(
                'UPDATE students SET password = %s, last_login_at = NOW() WHERE id = %s',
                (password, student['id']),
            )

        jam_consume_student_otp()
        jam_clear_attempt_session()
        session['student_account_id'] = student['id']
        session['student_account_name'] = student['full_name']
        session['jam_student_notice'] = 'Your password was changed successfully.'
        return redirect(url_for('jam_student_dashboard'))
    except (TypeError, ValueError) as exception:
        error = str(exception)
    except Exception as exception:
        error = f'Password reset failed: {exception}'
    return render_template(
        'jam_mock/student_forgot_password.html',
        error=error,
        email=request.form.get('email', ''),
        otp_sent=True,
    ), 400


@app.route('/jam_student_forgot_password/otp', methods=['POST'])
def jam_student_password_otp():
    try:
        data = request.get_json(silent=True) or {}
        email = jam_normalize_email(data.get('email'))
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
            raise ValueError('Enter a valid email address.')
        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                '''
                SELECT id, full_name
                FROM students
                WHERE LOWER(email) = %s AND email_verified_at IS NOT NULL
                LIMIT 1
                ''',
                (email,),
            )
            student = cursor.fetchone()
        if not student:
            return jsonify({'status': 'error', 'message': 'No verified account was found for this email.'}), 404

        otp = jam_store_student_otp(email, 'reset')
        sent, message = jam_send_student_otp(student['full_name'], email, otp, 'reset')
        if not sent:
            jam_consume_student_otp()
            return jsonify({'status': 'error', 'message': f'OTP email failed: {message}'}), 502
        return jsonify({'status': 'success', 'message': 'OTP sent. It expires in 10 minutes.'})
    except (TypeError, ValueError) as exception:
        return jsonify({'status': 'error', 'message': str(exception)}), 400
    except Exception as exception:
        return jsonify({'status': 'error', 'message': str(exception)}), 500


@app.route('/jam_student_profile', methods=['GET', 'POST'])
def jam_student_profile():
    student = jam_get_logged_in_student()
    if not student:
        return redirect(url_for('jam_student_login'))

    if request.method == 'GET':
        return render_template(
            'jam_mock/student_profile.html',
            student=student,
            student_account=student,
            notice=session.pop('jam_student_notice', None),
        )

    try:
        password = jam_validate_account_password(
            request.form.get('password'),
            request.form.get('confirm_password'),
        )
        jam_verify_student_otp(
            student['email'],
            'profile_password',
            request.form.get('otp'),
        )
        with jam_database() as (_, cursor):
            cursor.execute(
                'UPDATE students SET password = %s WHERE id = %s',
                (password, student['id']),
            )
        jam_consume_student_otp()
        session['jam_student_notice'] = 'Your password was changed successfully.'
        return redirect(url_for('jam_student_profile'))
    except (TypeError, ValueError) as exception:
        error = str(exception)
    except Exception as exception:
        error = f'Password change failed: {exception}'

    return render_template(
        'jam_mock/student_profile.html',
        student=student,
        student_account=student,
        error=error,
        otp_sent=True,
    ), 400


@app.route('/jam_student_profile/otp', methods=['POST'])
def jam_student_profile_otp():
    student = jam_get_logged_in_student()
    if not student:
        return jsonify({'status': 'error', 'message': 'Log in to continue.'}), 401

    try:
        otp = jam_store_student_otp(student['email'], 'profile_password')
        sent, message = jam_send_student_otp(
            student['full_name'],
            student['email'],
            otp,
            'profile_password',
        )
        if not sent:
            jam_consume_student_otp()
            return jsonify({'status': 'error', 'message': f'OTP email failed: {message}'}), 502
        return jsonify({'status': 'success', 'message': 'OTP sent. It expires in 10 minutes.'})
    except Exception as exception:
        return jsonify({'status': 'error', 'message': str(exception)}), 500


@app.route('/jam_student_dashboard')
def jam_student_dashboard():
    student = jam_get_logged_in_student()
    if not student:
        return redirect(url_for('jam_student_login'))

    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT a.id, a.paper_id, p.test_type_id, a.status, a.score, a.started_at, a.last_saved_at,
                   a.submitted_at, a.created_at, p.paper_code,
                   p.title AS paper_title, t.name AS test_type_name
            FROM exam_attempts a
            LEFT JOIN papers p ON p.id = a.paper_id
            LEFT JOIN test_types t ON t.id = p.test_type_id
            WHERE a.student_id = %s
            ORDER BY a.created_at DESC, a.id DESC
            ''',
            (student['id'],),
        )
        attempts = cursor.fetchall()

    for attempt in attempts:
        attempt['score'] = jam_decimal_value(attempt['score'])
    attempt_groups = {
        status: [attempt for attempt in attempts if attempt['status'] == status]
        for status in ('assigned', 'in_progress', 'submitted')
    }
    notice = session.pop('jam_student_notice', None)
    return render_template(
        'jam_mock/student_dashboard.html',
        student=student,
        attempts=attempts,
        attempt_groups=attempt_groups,
        score_trends=build_score_trends(attempts),
        merit_by_paper={item['paper_id']: item for item in get_merit_lists(jam_database, student['id'])},
        notice=notice,
    )


@app.route('/jam_student_instructions/<int:attempt_id>')
def jam_student_instructions(attempt_id):
    student = jam_get_logged_in_student()
    if not student:
        return redirect(url_for('jam_student_login'))

    attempt = jam_get_attempt_details(attempt_id)
    if (
        not attempt
        or int(attempt['student_id']) != int(student['id'])
        or not attempt['paper_id']
        or attempt['status'] not in {'assigned', 'in_progress'}
    ):
        return redirect(url_for('jam_student_dashboard'))

    jam_clear_attempt_session()
    exam_config = jam_get_attempt_config(attempt)
    return render_template(
        'jam_mock/instructions.html',
        user_name=student['full_name'],
        paper_id=exam_config['paper_code'],
        instruction_data=jam_build_instruction_data(exam_config),
        preview_mode=True,
    )


@app.route('/jam_student_attempt/<int:attempt_id>')
def jam_student_attempt(attempt_id):
    student = jam_get_logged_in_student()
    if not student:
        return redirect(url_for('jam_student_login'))
    with jam_database(dictionary=True) as (_, cursor):
        cursor.execute(
            '''
            SELECT id, status
            FROM exam_attempts
            WHERE id = %s AND student_id = %s
            ''',
            (attempt_id, student['id']),
        )
        attempt = cursor.fetchone()
    if not attempt:
        return redirect(url_for('jam_student_dashboard'))

    session['attempt_id'] = attempt['id']
    session['student_id'] = student['id']
    session['user_name'] = student['full_name']
    if attempt['status'] in {'in_progress', 'submitted'}:
        return redirect(url_for('jam_assessment'))
    return redirect(url_for('jam_instructions'))


@app.route('/jam_student_logout')
def jam_student_logout():
    jam_clear_attempt_session()
    for key in ('student_account_id', 'student_account_name', 'jam_student_otp'):
        session.pop(key, None)
    return redirect(url_for('jam_student_login'))

@app.route('/jam_register', methods=['POST'])
def jam_register():
    student_account = jam_get_logged_in_student()
    if not student_account:
        return redirect(url_for('jam_student_login'))

    try:
        full_name = student_account['full_name']
        email = student_account['email']
        paper_selection = request.form.get('paper_selection', '').strip()
        if not paper_selection:
            raise ValueError('Select an available paper.')

        jam_sync_paper_catalog()
        with jam_database(dictionary=True) as (_, cursor):
            paper = jam_find_available_paper(cursor, paper_selection)
            if not paper:
                raise ValueError('The selected paper is not available.')
            config = jam_get_exam_config(paper['id'])
            attempt_id, password = jam_create_attempt(
                cursor,
                student_account['id'],
                paper,
                config,
            )

        email_sent, email_message = jam_send_credentials(
            full_name,
            email,
            password,
            paper['paper_code'],
        )
        session['jam_registration_result'] = {
            'attempt_id': attempt_id,
            'paper_title': paper['title'],
            'email_sent': email_sent,
            'message': email_message,
        }
        return redirect(url_for('jam_home'))

    except Exception as e:
        try:
            paper_groups = jam_get_available_papers()
        except Exception:
            paper_groups = []
        return render_template(
            'jam_mock/landing.html',
            paper_groups=paper_groups,
            paper_error=None,
            form_error=str(e),
            success=False,
            student_account=student_account,
        ), 400

@app.route('/jam_login', methods=['GET', 'POST'])
def jam_login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '').strip()

        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                '''
                SELECT a.id AS attempt_id, a.student_id, a.status,
                       s.full_name, p.paper_code
                FROM exam_attempts a
                JOIN students s ON s.id = a.student_id
                JOIN papers p ON p.id = a.paper_id
                WHERE LOWER(s.email) = %s AND a.password = %s
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT 1
                ''',
                (email, password),
            )
            user = cursor.fetchone()

        if user:
            session['attempt_id'] = user['attempt_id']
            session['student_id'] = user['student_id']
            session.pop('user_id', None)
            session['user_name'] = user['full_name']
            if user['status'] == 'submitted':
                return redirect(url_for('jam_assessment'))
            return redirect(url_for('jam_instructions'))
        else:
            return render_template('jam_mock/login.html', error="Invalid Email or Password")

    # Looks for templates/jam_mock/login.html
    return render_template('jam_mock/login.html')

@app.route('/jam_instructions')
def jam_instructions():
    attempt_id = session.get('attempt_id')
    if not attempt_id:
        return redirect(url_for('jam_login'))
    attempt = jam_get_attempt_details(attempt_id)
    if not attempt or not attempt['paper_id']:
        jam_clear_attempt_session()
        return redirect(url_for('jam_login'))
    if attempt['status'] == 'submitted':
        return redirect(url_for('jam_assessment'))
    exam_config = jam_get_attempt_config(attempt)
    return render_template(
        'jam_mock/instructions.html',
        user_name=attempt['full_name'],
        paper_id=exam_config['paper_code'],
        instruction_data=jam_build_instruction_data(exam_config),
    )

@app.route('/jam_admin')
def jam_admin():
    try:
        stats, students, attempts, papers, paper_groups, test_types = jam_get_admin_data()
        return render_template(
            'jam_mock/admin.html',
            stats=stats,
            students=students,
            attempts=attempts,
            papers=papers,
            paper_groups=paper_groups,
            test_types=test_types,
            merit_lists=get_merit_lists(jam_database),
        )
    except Exception as error:
        return render_template(
            'jam_mock/admin.html',
            stats={'students': 0, 'papers': 0, 'attempts': 0, 'submitted': 0, 'in_progress': 0},
            students=[],
            attempts=[],
            papers=[],
            paper_groups=[],
            test_types=[],
            page_error=str(error),
        ), 500


@app.route('/jam_admin/students/save', methods=['POST'])
def jam_admin_save_student():
    try:
        data = request.get_json(silent=True) or {}
        full_name = str(data.get('full_name') or '').strip()
        email = str(data.get('email') or '').strip().lower()
        mobile = str(data.get('mobile') or '').strip() or None
        if not full_name or not email:
            raise ValueError('Name and email are required.')
        try:
            grad_year = int(data['grad_year']) if data.get('grad_year') not in (None, '') else None
        except (TypeError, ValueError):
            raise ValueError('Graduation year must be a whole number.')

        student_id = data.get('id')
        with jam_database(dictionary=True) as (_, cursor):
            if student_id:
                cursor.execute(
                    '''
                    UPDATE students
                    SET full_name = %s, mobile = %s, email = %s,
                        grad_year = %s
                    WHERE id = %s
                    ''',
                    (full_name, mobile, email, grad_year, int(student_id)),
                )
                if cursor.rowcount == 0:
                    cursor.execute('SELECT id FROM students WHERE id = %s', (int(student_id),))
                    if not cursor.fetchone():
                        return jsonify({'status': 'error', 'message': 'Student not found.'}), 404
                saved_id = int(student_id)
            else:
                saved_id = jam_upsert_student(cursor, full_name, mobile, email, grad_year)

        return jsonify({'status': 'success', 'student_id': saved_id})
    except mysql.connector.IntegrityError:
        return jsonify({'status': 'error', 'message': 'That email belongs to another student.'}), 409
    except (TypeError, ValueError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/students/<int:student_id>/delete', methods=['POST'])
def jam_admin_delete_student(student_id):
    try:
        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                'SELECT id FROM students WHERE id = %s',
                (student_id,),
            )
            student = cursor.fetchone()
            if not student:
                return jsonify({'status': 'error', 'message': 'Student not found.'}), 404
            cursor.execute('DELETE FROM exam_attempts WHERE student_id = %s', (student_id,))
            deleted_attempts = cursor.rowcount
            cursor.execute('DELETE FROM students WHERE id = %s', (student_id,))

        if (
            session.get('student_id') == student_id
            or session.get('student_account_id') == student_id
        ):
            session.clear()
        return jsonify({'status': 'success', 'deleted_attempts': deleted_attempts})
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/students/send-account-credentials', methods=['POST'])
def jam_admin_send_account_credentials():
    try:
        data = request.get_json(silent=True) or {}
        raw_student_ids = data.get('student_ids')
        if not isinstance(raw_student_ids, list) or not raw_student_ids:
            raise ValueError('Select at least one student.')
        student_ids = sorted({int(student_id) for student_id in raw_student_ids})
        placeholders = ','.join(['%s'] * len(student_ids))
        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                f'''
                SELECT id, full_name, email, password
                FROM students
                WHERE id IN ({placeholders})
                ORDER BY full_name
                ''',
                tuple(student_ids),
            )
            students = cursor.fetchall()
        if len(students) != len(student_ids):
            raise ValueError('One or more selected student profiles are unavailable.')

        sent_count = 0
        errors = []
        for student in students:
            sent, message = jam_send_student_welcome(
                student['full_name'], student['email'], student['password'],
            )
            if sent:
                sent_count += 1
            else:
                errors.append(f"{student['email']}: {message}")
        status_code = 200 if not errors else 502
        return jsonify({
            'status': 'success' if not errors else 'error',
            'message': f'Account credentials sent to {sent_count} of {len(students)} students.',
            'errors': errors,
        }), status_code
    except (TypeError, ValueError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/assignments', methods=['POST'])
def jam_admin_create_assignments():
    try:
        data = request.get_json(silent=True) or {}
        raw_student_ids = data.get('student_ids')
        if not isinstance(raw_student_ids, list) or not raw_student_ids:
            raise ValueError('Select at least one student.')
        student_ids = sorted({int(student_id) for student_id in raw_student_ids})
        paper_id = int(data.get('paper_id'))
        send_emails = bool(data.get('send_email', True))

        jam_sync_paper_catalog()
        config = jam_get_exam_config(paper_id)
        created = []
        with jam_database(dictionary=True) as (_, cursor):
            paper = jam_find_available_paper(cursor, paper_id)
            if not paper:
                raise ValueError('The selected paper is not available.')
            placeholders = ','.join(['%s'] * len(student_ids))
            cursor.execute(
                f'''
                SELECT id, full_name, email
                FROM students
                WHERE id IN ({placeholders})
                ORDER BY full_name
                ''',
                tuple(student_ids),
            )
            selected_students = cursor.fetchall()
            if len(selected_students) != len(student_ids):
                raise ValueError('One or more selected student profiles are unavailable.')

            for student in selected_students:
                attempt_id, password = jam_create_attempt(
                    cursor,
                    student['id'],
                    paper,
                    config,
                )
                created.append({
                    'attempt_id': attempt_id,
                    'student_id': student['id'],
                    'name': student['full_name'],
                    'email': student['email'],
                    'password': password,
                    'paper_code': paper['paper_code'],
                })

        results = []
        for assignment in created:
            if send_emails:
                email_sent, message = jam_send_credentials(
                    assignment['name'],
                    assignment['email'],
                    assignment['password'],
                    assignment['paper_code'],
                )
            else:
                email_sent, message = False, 'Assignment created; email was not requested.'
            results.append({
                'attempt_id': assignment['attempt_id'],
                'student_id': assignment['student_id'],
                'name': assignment['name'],
                'email_sent': email_sent,
                'message': message,
            })

        return jsonify({'status': 'success', 'created': len(created), 'results': results})
    except (TypeError, ValueError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500

@app.route('/jam_send_credentials', methods=['POST'])
def jam_send_email_password():
    try:
        data = request.get_json(silent=True) or {}
        attempt = jam_get_attempt_details(int(data.get('attempt_id')))
        if not attempt or not attempt['paper_code']:
            return jsonify({'status': 'error', 'message': 'Attempt not found.'}), 404
        success, message = jam_send_credentials(
            attempt['full_name'],
            attempt['email'],
            attempt['password'],
            attempt['paper_code'],
        )
        return jsonify({'status': 'success' if success else 'error', 'message': message}), 200 if success else 502
    except (TypeError, ValueError):
        return jsonify({'status': 'error', 'message': 'A valid attempt ID is required.'}), 400
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/attempts/<int:attempt_id>/reset', methods=['POST'])
def jam_admin_reset_attempt(attempt_id):
    try:
        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute('SELECT id FROM exam_attempts WHERE id = %s', (attempt_id,))
            if not cursor.fetchone():
                return jsonify({'status': 'error', 'message': 'Attempt not found.'}), 404
            cursor.execute(
                '''
                UPDATE exam_attempts
                SET status = 'assigned', exam_responses = NULL, score = NULL,
                    started_at = NULL, last_saved_at = NULL, submitted_at = NULL
                WHERE id = %s
                ''',
                (attempt_id,),
            )
        return jsonify({'status': 'success'})
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/attempts/<int:attempt_id>/delete', methods=['POST'])
def jam_admin_delete_attempt(attempt_id):
    try:
        with jam_database() as (_, cursor):
            cursor.execute('DELETE FROM exam_attempts WHERE id = %s', (attempt_id,))
            if cursor.rowcount == 0:
                return jsonify({'status': 'error', 'message': 'Attempt not found.'}), 404
        if session.get('attempt_id') == attempt_id:
            session.clear()
        return jsonify({'status': 'success'})
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/attempts/<int:attempt_id>/report')
def jam_admin_attempt_report(attempt_id):
    try:
        attempt = jam_get_attempt_details(attempt_id)
        if not attempt or not attempt['paper_id']:
            return jsonify({'status': 'error', 'message': 'Attempt not found.'}), 404

        exam_config = jam_get_attempt_config(attempt)
        paper_data = jam_load_paper_file(
            exam_config['json_filename'],
            exam_config['total_questions'],
        )
        report = jam_build_attempt_report(attempt, paper_data, exam_config)
        return render_template('jam_mock/attempt_report.html', report=report)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 404
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/papers/upload', methods=['POST'])
def jam_admin_upload_paper():
    temporary_path = None
    try:
        uploaded_file = request.files.get('paper_file')
        if not uploaded_file or not uploaded_file.filename:
            raise ValueError('Choose a JSON paper file.')

        uploaded_name = str(uploaded_file.filename).replace('\\', '/').rsplit('/', 1)[-1]
        uploaded_name = jam_safe_json_filename(uploaded_name)
        paper_code = Path(uploaded_name).stem.upper()
        if not re.fullmatch(r'[A-Z0-9_-]{2,80}', paper_code):
            raise ValueError('Paper code must contain letters, numbers, underscores, or hyphens.')

        try:
            raw_content = uploaded_file.read().decode('utf-8-sig')
            paper_data = json.loads(raw_content)
        except UnicodeDecodeError:
            raise ValueError('The paper must be a UTF-8 JSON file.')
        except json.JSONDecodeError as error:
            raise ValueError(f'Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}')

        with jam_database(dictionary=True) as (_, cursor):
            test_type = jam_find_test_type_for_paper_code(cursor, paper_code)
        if not test_type:
            raise ValueError('The filename must begin with an existing test type code.')

        title, subject_code, year_label = jam_infer_paper_metadata(
            paper_code,
            test_type['code'],
        )
        if not subject_code or not year_label:
            raise ValueError('Use the filename format TESTTYPE_SUBJECT_YEAR-OR-LABEL.json.')

        upload_config = jam_get_upload_config(test_type)
        upload_config['paper_code'] = paper_code
        jam_normalize_paper_format(paper_data, upload_config)
        validation_errors = jam_validate_paper_for_config(paper_data, upload_config)
        if validation_errors:
            return jsonify({'status': 'error', 'message': 'Paper validation failed.', 'errors': validation_errors}), 400

        PAPERS_DIR.mkdir(parents=True, exist_ok=True)
        filename = jam_safe_json_filename(f'{paper_code}.json')
        final_path = PAPERS_DIR / filename
        temporary_path = PAPERS_DIR / f'.{paper_code}.{os.getpid()}.tmp'
        temporary_path.write_text(
            json.dumps(paper_data, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )

        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                'SELECT id, json_filename FROM papers WHERE paper_code = %s',
                (paper_code,),
            )
            existing = cursor.fetchone()
            if existing:
                cursor.execute(
                    '''
                    UPDATE papers
                    SET title = %s, test_type_id = %s, subject_code = %s,
                        year_label = %s, json_filename = %s, question_count = %s,
                        is_available = 1
                    WHERE id = %s
                    ''',
                    (
                        title,
                        test_type['id'],
                        subject_code,
                        year_label,
                        filename,
                        len(paper_data['questions']),
                        existing['id'],
                    ),
                )
                paper_id = existing['id']
            else:
                cursor.execute(
                    '''
                    INSERT INTO papers
                        (paper_code, title, test_type_id, subject_code, year_label,
                        json_filename, question_count, is_available, display_order)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 1, 1000)
                    ''',
                    (
                        paper_code,
                        title,
                        test_type['id'],
                        subject_code,
                        year_label,
                        filename,
                        len(paper_data['questions']),
                    ),
                )
                paper_id = cursor.lastrowid

        os.replace(str(temporary_path), str(final_path))
        temporary_path = None
        if existing and existing['json_filename'] != filename:
            old_path = jam_resolve_paper_path(existing['json_filename'])
            if old_path.is_file() and old_path != final_path:
                old_path.unlink()
        return jsonify({'status': 'success', 'paper_id': paper_id, 'filename': filename})
    except mysql.connector.IntegrityError:
        return jsonify({'status': 'error', 'message': 'That paper code or filename is already in use.'}), 409
    except (TypeError, ValueError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


@app.route('/jam_admin/papers/<int:paper_id>/content', methods=['GET', 'POST'])
def jam_admin_paper_content(paper_id):
    try:
        config = jam_get_exam_config(paper_id)
        if request.method == 'POST':
            paper_data = request.get_json(silent=True)
            if not isinstance(paper_data, dict):
                raise ValueError('The request must contain a JSON paper object.')
            jam_normalize_paper_format(paper_data, config)
            errors = jam_validate_paper_for_config(paper_data, config)
            if errors:
                return jsonify({
                    'status': 'error',
                    'message': 'Paper validation failed.',
                    'errors': errors,
                }), 400

            file_path = jam_resolve_paper_path(config['json_filename'])
            temporary_path = file_path.with_name(f'.{file_path.name}.{os.getpid()}.tmp')
            temporary_path.write_text(
                json.dumps(paper_data, ensure_ascii=False, indent=2),
                encoding='utf-8',
            )
            os.replace(str(temporary_path), str(file_path))
            with jam_database() as (_, cursor):
                cursor.execute(
                    'UPDATE papers SET question_count = %s, is_available = 1 WHERE id = %s',
                    (len(paper_data['questions']), paper_id),
                )
            return jsonify({'status': 'success'})

        file_path = jam_resolve_paper_path(config['json_filename'])
        if not file_path.is_file():
            raise FileNotFoundError(f'Question paper {config["json_filename"]} was not found.')
        raw_text = file_path.read_text(encoding='utf-8-sig')
        try:
            paper_data = json.loads(raw_text)
            errors = jam_validate_paper_for_config(paper_data, config)
        except json.JSONDecodeError as error:
            paper_data = None
            errors = [
                f'Invalid JSON at line {error.lineno}, column {error.colno}: {error.msg}'
            ]
        questions = (
            paper_data.get('questions', [])
            if isinstance(paper_data, dict) and isinstance(paper_data.get('questions'), list)
            else []
        )
        answers = (
            paper_data.get('answers', [])
            if isinstance(paper_data, dict) and isinstance(paper_data.get('answers'), list)
            else []
        )
        return jsonify({
            'status': 'success',
            'paper': {
                'id': paper_id,
                'paper_code': config['paper_code'],
                'title': config['title'],
            },
            'config': config,
            'data': paper_data,
            'raw_text': raw_text,
            'questions': questions,
            'answers': answers,
            'validation_errors': errors,
        })
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 404
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/papers/<int:paper_id>/download')
def jam_admin_download_paper(paper_id):
    try:
        config = jam_get_exam_config(paper_id)
        file_path = jam_resolve_paper_path(config['json_filename'])
        if not file_path.is_file():
            return jsonify({'status': 'error', 'message': 'Paper file not found.'}), 404
        return send_file(str(file_path), as_attachment=True, download_name=file_path.name)
    except (TypeError, ValueError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 404
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/papers/<int:paper_id>/print')
def jam_admin_print_paper(paper_id):
    try:
        config = jam_get_exam_config(paper_id)
        paper_data = jam_load_paper_file(config['json_filename'], config['total_questions'])
        question_rows = []
        for question_number, question in enumerate(paper_data['questions'], start=1):
            rule = next(
                item for item in config['rules']
                if item['start'] <= question_number <= item['end']
            )
            question_rows.append({
                'number': question_number,
                'question': question,
                'rule': rule,
            })
        return render_template(
            'jam_mock/paper_print.html',
            paper=config,
            question_rows=question_rows,
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 404


@app.route('/jam_admin/papers/<int:paper_id>/delete', methods=['POST'])
def jam_admin_delete_paper(paper_id):
    try:
        with jam_database(dictionary=True) as (_, cursor):
            cursor.execute(
                '''
                SELECT p.json_filename, COUNT(a.id) AS attempt_count
                FROM papers p
                LEFT JOIN exam_attempts a ON a.paper_id = p.id
                WHERE p.id = %s
                GROUP BY p.id, p.json_filename
                ''',
                (paper_id,),
            )
            paper = cursor.fetchone()
            if not paper:
                return jsonify({'status': 'error', 'message': 'Paper not found.'}), 404
            if int(paper['attempt_count']) > 0:
                return jsonify({
                    'status': 'error',
                    'message': 'Delete this paper\'s test attempts first; they still depend on it.',
                }), 409
            cursor.execute('DELETE FROM papers WHERE id = %s', (paper_id,))

        file_path = jam_resolve_paper_path(paper['json_filename'])
        if file_path.is_file():
            file_path.unlink()
        return jsonify({'status': 'success'})
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_admin/test-types/save', methods=['POST'])
def jam_admin_save_test_type():
    try:
        config = jam_validate_test_type_payload(request.get_json(silent=True) or {})
        with jam_database(dictionary=True) as (_, cursor):
            if config['id']:
                test_type_id = int(config['id'])
                cursor.execute('SELECT id FROM test_types WHERE id = %s', (test_type_id,))
                if not cursor.fetchone():
                    return jsonify({'status': 'error', 'message': 'Test type not found.'}), 404
                cursor.execute(
                    '''
                    UPDATE test_types
                    SET code = %s, name = %s, duration_minutes = %s,
                        total_questions = %s
                    WHERE id = %s
                    ''',
                    (
                        config['code'], config['name'], config['duration_minutes'],
                        config['total_questions'], test_type_id,
                    ),
                )
                cursor.execute('DELETE FROM test_type_sections WHERE test_type_id = %s', (test_type_id,))
                cursor.execute('DELETE FROM test_type_question_rules WHERE test_type_id = %s', (test_type_id,))
            else:
                cursor.execute(
                    '''
                    INSERT INTO test_types
                        (code, name, duration_minutes, total_questions)
                    VALUES (%s, %s, %s, %s)
                    ''',
                    (
                        config['code'], config['name'], config['duration_minutes'],
                        config['total_questions'],
                    ),
                )
                test_type_id = cursor.lastrowid

            for section in config['sections']:
                cursor.execute(
                    '''
                    INSERT INTO test_type_sections
                        (test_type_id, section_code, section_name,
                         start_question, end_question, display_order)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ''',
                    (
                        test_type_id, section['id'], section['name'],
                        section['start'], section['end'], section['display_order'],
                    ),
                )
            for rule in config['rules']:
                cursor.execute(
                    '''
                    INSERT INTO test_type_question_rules
                        (test_type_id, start_question, end_question, question_type,
                         correct_marks, negative_marks_numerator,
                         negative_marks_denominator, display_order)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ''',
                    (
                        test_type_id, rule['start'], rule['end'], rule['type'],
                        rule['correct_marks'], rule['negative_numerator'],
                        rule['negative_denominator'], rule['display_order'],
                    ),
                )

        jam_sync_paper_catalog()
        return jsonify({'status': 'success', 'test_type_id': test_type_id})
    except mysql.connector.IntegrityError:
        return jsonify({'status': 'error', 'message': 'Test type codes and section codes must be unique.'}), 409
    except (TypeError, ValueError) as error:
        return jsonify({'status': 'error', 'message': str(error)}), 400
    except Exception as error:
        return jsonify({'status': 'error', 'message': str(error)}), 500


@app.route('/jam_submit_exam', methods=['POST'])
def jam_submit_exam():
    return jam_sync_data()


@app.route('/jam_assessment')
def jam_assessment():
    attempt_id = session.get('attempt_id')
    if not attempt_id:
        return redirect(url_for('jam_login'))

    attempt = jam_get_attempt_details(attempt_id)
    if not attempt or not attempt['paper_id']:
        return redirect(url_for('jam_login'))

    try:
        exam_config = jam_get_attempt_config(attempt)
        paper_data = jam_load_paper_file(
            exam_config['json_filename'],
            exam_config['total_questions'],
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as error:
        return render_template(
            'jam_mock/login.html',
            error=f'This paper cannot be opened: {error}',
        ), 409

    saved_responses = jam_normalize_saved_responses(
        attempt['exam_responses'],
        exam_config['total_questions'],
        exam_config['duration_minutes'],
    )

    if not attempt['config_snapshot']:
        with jam_database() as (_, cursor):
            cursor.execute(
                'UPDATE exam_attempts SET config_snapshot = %s WHERE id = %s',
                (json.dumps(exam_config), attempt_id),
            )

    return render_template('jam_mock/assessment.html',
        user_name=attempt['full_name'],
        saved_responses=saved_responses,
        is_submitted=attempt['status'] == 'submitted',
        questions_json=paper_data['questions'],
        correct_ans_json=paper_data['answers'],
        exam_config=exam_config,
        instruction_data=jam_build_instruction_data(exam_config),
        paper_id=exam_config['paper_code'],
    )



@app.route('/jam_sync_data', methods=['POST'])
def jam_sync_data():
    attempt_id = session.get('attempt_id')
    if not attempt_id:
        return jsonify({'status': 'error', 'message': 'Not logged in'}), 401

    try:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({'status': 'error', 'message': 'Invalid request data'}), 400

        attempt = jam_get_attempt_details(attempt_id)
        if not attempt or not attempt['paper_id']:
            return jsonify({'status': 'error', 'message': 'Attempt not found'}), 404
        if attempt['status'] == 'submitted':
            return jsonify({'status': 'success', 'submitted': True})

        config = jam_get_attempt_config(attempt)
        normalized = jam_normalize_saved_responses(
            data,
            config['total_questions'],
            config['duration_minutes'],
        )
        submitted = bool(data.get('submitted'))
        new_status = 'submitted' if submitted else 'in_progress'
        score = None
        if submitted:
            paper_data = jam_load_paper_file(
                config['json_filename'],
                config['total_questions'],
            )
            score = jam_calculate_score(paper_data, config, normalized)

        with jam_database() as (_, cursor):
            cursor.execute(
                '''
                UPDATE exam_attempts
                SET exam_responses = %s,
                    status = %s,
                    score = CASE WHEN %s = 1 THEN %s ELSE score END,
                    started_at = COALESCE(started_at, NOW()),
                    last_saved_at = NOW(),
                    submitted_at = CASE WHEN %s = 1 THEN NOW() ELSE submitted_at END
                WHERE id = %s AND status <> 'submitted'
                ''',
                (
                    json.dumps(normalized), new_status,
                    1 if submitted else 0, score,
                    1 if submitted else 0, attempt_id,
                ),
            )

        return jsonify({'status': 'success', 'submitted': submitted, 'score': score})

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/jam_delete_candidate', methods=['POST'])
def jam_delete_candidate():
    try:
        data = request.get_json(silent=True) or {}
        attempt_id = int(data.get('attempt_id') or data.get('id'))
        return jam_admin_delete_attempt(attempt_id)
    except (TypeError, ValueError):
        return jsonify({'status': 'error', 'message': 'A valid attempt ID is required.'}), 400
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500











