"""Build disposable, fictional v2 history. Never use the machine's T3 home."""
import datetime as dt
import json
from pathlib import Path
import sqlite3
import sys


def create(folder, count):
    folder.mkdir(parents=True, exist_ok=False)
    db = sqlite3.connect(folder / 'statev2.sqlite')
    try:
        db.executescript('''
            CREATE TABLE orchestration_v2_projection_threads
                (thread_id, project_id, created_at, payload_json, archived_at, deleted_at);
            CREATE TABLE orchestration_v2_projection_messages
                (thread_id, created_at, run_id, payload_json, role, streaming);
            CREATE TABLE orchestration_v2_projection_runs
                (run_id, thread_id, status, requested_at, completed_at, payload_json);
            CREATE TABLE orchestration_v2_projection_provider_turns
                (run_attempt_id, node_id, payload_json);
            CREATE TABLE orchestration_v2_projection_run_attempts
                (run_id, attempt_id, root_node_id);
        ''')
        start = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        for i in range(count):
            when = start + dt.timedelta(seconds=i * 601)
            stamp = when.isoformat()
            if i % 50 == 0:
                db.execute('INSERT INTO orchestration_v2_projection_threads VALUES (?,?,?,?,NULL,NULL)',
                           (i // 50, 'FictionOnlyProject', stamp, '{"createdBy":"user"}'))
            prompt = dict(creationSource='mobile' if i % 2 else 'web', createdBy='user',
                          text='你好 🌙 مرحبا café नमस्ते FictionOnlyMessage </script> keep going please')
            db.execute('INSERT INTO orchestration_v2_projection_messages VALUES (?,?,?,?,?,0)',
                       (i // 50, stamp, i + 1, json.dumps(prompt, ensure_ascii=False), 'user'))
            model = 'FictionOnlyAlias' if i % 3 else 'gpt-5'
            run = dict(startedAt=stamp, modelSelection=dict(model=model))
            db.execute('INSERT INTO orchestration_v2_projection_runs VALUES (?,?,?,?,?,?)',
                       (i + 1, i // 50, 'completed', stamp, (when + dt.timedelta(seconds=20)).isoformat(), json.dumps(run)))
        db.commit()
    finally:
        db.close()


if __name__ == '__main__':
    create(Path(sys.argv[1]) / 'userdata', int(sys.argv[2]))
