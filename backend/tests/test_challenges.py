from contextlib import closing
import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest

from app import parent_tasks, timeutils
from app.challenges import ChallengeConfig, make_entry
from test_backfill import checked, clock, seeded_task
from test_mvp import child_id, login_child, login_parent, setup
from test_task_scoring import submit, today_task


def number_challenge(days=2, rule='qualify', inclusive=True):
    return {
        'days': days, 'input': 'number', 'rule': rule, 'unit': 'kg',
        'upper': {'value': '82', 'inclusive': inclusive} if rule == 'qualify' else None,
    }


@pytest.mark.parametrize(('bound', 'inclusive', 'at_boundary', 'inside', 'outside'), [
    ('lower', True, True, '82.01', '81.99'),
    ('lower', False, False, '82.01', '81.99'),
    ('upper', True, True, '81.99', '82.01'),
    ('upper', False, False, '81.99', '82.01'),
])
def test_numeric_comparators(bound, inclusive, at_boundary, inside, outside):
    config = ChallengeConfig(input='number', rule='qualify', **{bound: {'value': '82', 'inclusive': inclusive}})
    assert make_entry(config, '82.0')['qualifies'] is at_boundary
    assert make_entry(config, inside)['qualifies'] is True
    assert make_entry(config, outside)['qualifies'] is False


def test_independent_range_endpoints_and_numeric_recording():
    config = ChallengeConfig(
        input='number', rule='qualify', lower={'value': '78', 'inclusive': False},
        upper={'value': '82', 'inclusive': True},
    )
    assert make_entry(config, '78')['qualifies'] is False
    assert make_entry(config, '78.000001')['qualifies'] is True
    assert make_entry(config, '82.0')['qualifies'] is True
    assert make_entry(config, '82.000001')['qualifies'] is False
    with pytest.raises(ValueError, match='有效数值'):
        make_entry(config, 'NaN')
    assert make_entry(ChallengeConfig(**number_challenge(rule='record')), '83')['qualifies'] is True


def test_missed_day_and_same_day_numeric_correction_reset_progress(client, clock):
    setup(client)
    clock('2026-12-01T22:00')
    cid = child_id(client)
    task = seeded_task(client, cid, points=100, challenge=number_challenge(days=3))
    first = submit(client, task, challenge_value='82.0')
    assert first['points_awarded'] == 0
    clock('2026-12-02T23:59:59')
    assert today_task(client, task)['challenge_progress']['days'] == 1
    clock('2026-12-03T00:00:00')
    assert today_task(client, task)['challenge_progress']['days'] == 0
    assert submit(client, task, challenge_value='83')['challenge_entry']['qualifies'] is False
    assert today_task(client, task)['challenge_progress']['days'] == 0
    version = today_task(client, task)['challenge_version']
    clock('2026-12-03T00:00:01')
    revised = submit(client, task, challenge_value='82', challenge_version=version)
    assert today_task(client, task)['challenge_progress']['days'] == 1
    assert revised['completed_on'] == '2026-12-03'
    submit(client, task, 400, challenge_value='84', challenge_version=version)
    clock('2026-12-04T20:00')
    assert submit(client, task, challenge_value='81')['points_awarded'] == 0
    clock('2026-12-05T20:00')
    assert submit(client, task, challenge_value='82.00')['points_awarded'] == 100
    submit(client, task, 400, challenge_value='82')
    clock('2026-12-06T20:00')
    assert today_task(client, task)['challenge_progress'] == {'days': 3, 'target': 3, 'completed': True}
    assert checked(client.get(f'/api/points?child_id={cid}'))['balance'] == 100


def test_day_14_award_and_reverse_approval_uses_original_dates(client, clock):
    setup(client)
    cid = child_id(client)
    clock('2026-12-01T20:00')
    task = seeded_task(client, cid, points=45, challenge={'days': 14})
    login_child(client)
    records = []
    for day in range(1, 15):
        clock(f'2026-12-{day:02d}T20:00')
        records.append(submit(client, task))
    assert all(record['status'] == 'pending' for record in records)
    assert today_task(client, task, parent=False)['challenge_progress']['days'] == 0
    login_parent(client)
    clock('2026-12-15T20:00')
    awards = []
    for record in reversed(records):
        result = checked(client.post(f"/api/submissions/{record['id']}/review", json={
            'approve': True, 'challenge_version': record['submitted_at'],
        }))
        assert result['completed_on'] == record['completed_on']
        assert result['bonus_points'] == 0
        awards.append(result['points_awarded'])
    assert awards == [0] * 13 + [45]
    assert checked(client.get(f'/api/points?child_id={cid}'))['balance'] == 45
    assert today_task(client, task)['challenge_progress']['completed'] is True


def test_choice_records_invalid_result_and_has_no_backfill(client, clock):
    setup(client)
    clock('2026-12-01T09:00')
    task = seeded_task(client, child_id(client), challenge={
        'days': 2, 'input': 'choice', 'rule': 'qualify',
        'options': [{'label': '独立完成', 'qualifies': True}, {'label': '需重做'}],
    })
    submit(client, task, 400, challenge_value='未配置选项')
    assert submit(client, task, challenge_value='独立完成')['points_awarded'] == 0
    clock('2026-12-02T09:00')
    assert submit(client, task, challenge_value='需重做')['challenge_entry']['qualifies'] is False
    assert today_task(client, task)['challenge_progress']['days'] == 0
    checked(client.post('/api/submissions/backfill', json={'task_id': task, 'completed_on': '2026-12-01'}), 400)


def test_stale_challenge_review_cannot_approve_corrected_value(client, clock):
    setup(client)
    clock('2026-12-01T08:00')
    task = seeded_task(client, child_id(client), challenge=number_challenge(days=1))
    login_child(client)
    first = submit(client, task, challenge_value='83')
    clock('2026-12-01T08:01')
    updated = submit(client, task, challenge_value='82', challenge_version=first['submitted_at'])
    login_parent(client)
    review = f"/api/submissions/{first['id']}/review"
    checked(client.post(review, json={'approve': True, 'challenge_version': first['submitted_at']}), 409)
    assert checked(client.post(review, json={'approve': True, 'challenge_version': updated['submitted_at']}))['points_awarded'] == 10
    checked(client.post(review, json={'approve': True, 'challenge_version': updated['submitted_at']}), 400)


def test_parent_challenge_awards_depositable_points_and_hides_recorded_value(client, clock, monkeypatch):
    monkeypatch.setattr(parent_tasks, 'utcnow', timeutils.utcnow)
    parent = setup(client)['member']
    cid = child_id(client)
    other = checked(client.post('/api/members', json={'name': '另一位家长', 'role': 'parent', 'pin': '2345'}))
    clock('2026-12-01T09:00')
    task = checked(client.post('/api/parent-tasks', json={
        'child_id': cid, 'assigned_parent_id': parent['id'], 'title': '健康记录',
        'points': 100, 'challenge': number_challenge(),
    }), 201)
    endpoint = f"/api/parent-tasks/{task['id']}/submissions"
    first = checked(client.post(endpoint, json={'challenge_value': '81.246813'}), 201)
    assert first['points'] == 0 and first['challenge_entry']['value'] == '81.246813'
    dashboard = checked(client.get('/api/parent/dashboard'))
    assert dashboard['parent_task_deposit_balances'] == []
    assert dashboard['parent_tasks'][0]['challenge_entry']['value'] == '81.246813'
    login_parent(client, other['id'], '2345')
    checked(client.post(endpoint, json={'challenge_value': '81'}), 403)
    assert '81.246813' not in client.get('/api/parent/dashboard').text
    login_child(client)
    home = checked(client.get('/api/child/home'))
    assert home['parent_tasks'][0]['challenge_entry'] is None
    assert home['parent_tasks'][0]['task']['challenge'] is None
    login_parent(client, parent['id'])
    clock('2026-12-02T09:00')
    final = checked(client.post(endpoint, json={'challenge_value': '82.0'}), 201)
    assert final['points'] == 100
    checked(client.post(endpoint, json={'challenge_value': '82.0'}), 409)
    assert checked(client.get(f'/api/points?child_id={cid}'))['balance'] == 0
    dashboard = checked(client.get('/api/parent/dashboard'))
    assert dashboard['parent_task_deposit_balances'][0]['available_points'] == 100
    checked(client.post(f'/api/parent-task-deposits/{cid}', json={'amount': 100, 'last_deposit_id': None}), 201)
    assert checked(client.get(f'/api/points?child_id={cid}'))['balance'] == 100


def test_migration_of_previous_head_preserves_existing_checkins_and_points(tmp_path, monkeypatch):
    backend = Path(__file__).resolve().parents[1]
    config = Config(str(backend / 'alembic.ini'))
    config.set_main_option('script_location', str(backend / 'alembic'))
    empty = tmp_path / 'empty.db'
    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{empty}')
    command.upgrade(config, 'head')
    with closing(sqlite3.connect(empty)) as db:
        assert db.execute('SELECT version_num FROM alembic_version').fetchone() == ('20261215_010000',)
    previous = tmp_path / 'previous.db'
    monkeypatch.setenv('DATABASE_URL', f'sqlite:///{previous}')
    command.upgrade(config, '20261213_030000')
    with closing(sqlite3.connect(previous)) as db:
        db.executescript('''
            INSERT INTO families VALUES (1, 'test', '2026-12-01');
            INSERT INTO members (id, family_id, name, role, avatar, pin_hash, approval_required, is_active, created_at)
              VALUES (1, 1, 'test child', 'child', '', 'unused', 0, 1, '2026-12-01'),
                     (2, 1, 'test parent', 'parent', '', 'unused', 0, 1, '2026-12-01');
            INSERT INTO tasks (id, family_id, child_id, title, description, points, task_type, requires_photo, active, created_at)
              VALUES (1, 1, 1, 'daily', '', 20, 'daily', 0, 1, '2026-12-01');
            INSERT INTO submissions (id, task_id, child_id, submitted_by_id, status, note, period_key, submitted_at, review_note, points_awarded)
              VALUES (1, 1, 1, 1, 'approved', '', '2026-12-01', '2026-12-01', '', 20);
            INSERT INTO parent_tasks (id, family_id, child_id, assigned_parent_id, title, description, points, task_type, active_weekdays, active, created_at)
              VALUES (1, 1, 1, 2, 'parent daily', '', 30, 'daily', '1,2,3,4,5,6,7', 1, '2026-12-01');
            INSERT INTO parent_task_submissions (id, task_id, child_id, assigned_parent_id, task_title, points, note, period_key, submitted_at, confirmed_at)
              VALUES (1, 1, 1, 2, 'parent daily', 30, '', '2026-12-01', '2026-12-01', '2026-12-01');
            INSERT INTO point_transactions (family_id, child_id, delta, kind, ref_type, ref_id, note, created_at)
              VALUES (1, 1, 20, 'task', 'submission', 1, '', '2026-12-01');
        ''')
    command.upgrade(config, 'head')
    with closing(sqlite3.connect(previous)) as db:
        assert db.execute('SELECT challenge FROM tasks').fetchone() == (None,)
        assert db.execute('SELECT challenge FROM parent_tasks').fetchone() == (None,)
        assert db.execute('SELECT points_awarded, challenge_entry FROM submissions').fetchone() == (20, None)
        assert db.execute('SELECT points, challenge_entry FROM parent_task_submissions').fetchone() == (30, None)
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    command.downgrade(config, '20261213_030000')
    with closing(sqlite3.connect(previous)) as db:
        assert db.execute('SELECT SUM(delta) FROM point_transactions').fetchone() == (20,)
        assert db.execute('SELECT points FROM parent_task_submissions').fetchone() == (30,)
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
