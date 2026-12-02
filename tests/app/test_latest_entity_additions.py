"""The latest confirmed additions survive no-op and unrelated observations."""
import sqlite3

import pytest

from arknights_unpacker.application import AppServices
from arknights_unpacker.contracts import DecodedTable, TableSourceSet, as_jsonable
from arknights_unpacker.gamedata.repository import CORE


def load(monkeypatch, service, game, operators, modules, *, version='80.0.0',
         diagnostics=(), lost_table=None, renamed=None):
    renamed = renamed or {}
    tables = {name: DecodedTable(name, {}) for name in CORE}
    tables['character_table'].data = {
        char_id: {'name': renamed.get(char_id, char_id), 'phases': [{'maxLevel': 1}], 'skills': [],
                  'talents': [], 'favorKeyFrames': [], 'potentialRanks': []}
        for char_id in operators
    }
    tables['uniequip_table'].data = {'equipDict': {
        equip_id: {'charId': 'char_a', 'uniEquipName': renamed.get(equip_id, equip_id)} for equip_id in modules
    }}
    tables['battle_equip_table'].data = {equip_id: {'phases': []} for equip_id in modules}
    for name in ('character_table', 'uniequip_table'):
        tables[name].field_evidence = {'resourceVerification': {'manifestMatch': True, 'sizeMatch': True}}
    if lost_table:
        del tables[lost_table]
    result = TableSourceSet(tables, version, 'same-resource-version', diagnostics=list(diagnostics))
    monkeypatch.setattr(service.runner, 'run', lambda *args, **kwargs: as_jsonable(result))
    return service.load_data(game)


def latest(service):
    return tuple({row['id'] for row in rows() if row.get('latest_added', row['status'] == 'added')}
                 for rows in (service.operators, service.modules))


def test_additions_follow_ids_and_keep_independent_batches_after_restart(tmp_path, monkeypatch):
    game = tmp_path / 'game'
    game.mkdir()
    (game / 'sample.ab').write_bytes(b'fixture')
    service = AppServices(tmp_path / 'data')
    try:
        load(monkeypatch, service, game, ['char_a'], ['mod_a'])
        assert latest(service) == (set(), set())

        load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'])
        assert latest(service) == ({'char_b'}, {'mod_b'})

        load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'])
        assert not service.entity_changes.operators and not service.entity_changes.modules
        assert latest(service) == ({'char_b'}, {'mod_b'})

        load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'], version='80.1.0')
        assert latest(service) == ({'char_b'}, {'mod_b'})

        load(monkeypatch, service, game, ['char_a', 'char_b', 'char_c'], ['mod_a', 'mod_b'], version='80.1.0')
        assert latest(service) == ({'char_c'}, {'mod_b'})
    finally:
        service.shutdown()

    reopened = AppServices(tmp_path / 'data')
    try:
        reopened.restore(game)
        assert latest(reopened) == ({'char_c'}, {'mod_b'})
        load(monkeypatch, reopened, game, ['char_a', 'char_b', 'char_c'],
             ['mod_a', 'mod_b', 'mod_c'], version='80.1.0')
        assert latest(reopened) == ({'char_c'}, {'mod_c'})
    finally:
        reopened.shutdown()


def test_recover_latest_from_legacy_cache_and_ignore_failed_identity_read(tmp_path, monkeypatch):
    game = tmp_path / 'game'
    game.mkdir()
    (game / 'sample.ab').write_bytes(b'fixture')
    service = AppServices(tmp_path / 'data')
    try:
        baseline = load(monkeypatch, service, game, ['char_a'], ['mod_a'])
        load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'])
        load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'], version='next')
        with sqlite3.connect(service.store.db_path) as db:
            db.execute("DELETE FROM result_state WHERE kind NOT IN ('data', 'scan')")
        service.restore(game)
        assert latest(service) == ({'char_b'}, {'mod_b'})

        partial = load(monkeypatch, service, game, ['char_a', 'char_b', 'char_c'],
                       ['mod_a', 'mod_b'], diagnostics=['gamedata_const: decode failed'])
        assert not partial.complete
        assert latest(service) == ({'char_c'}, {'mod_b'})

        load(monkeypatch, service, game, ['char_a', 'char_b', 'char_c'],
             ['mod_a', 'mod_b', 'mod_c'], lost_table='character_table')
        assert latest(service) == (set(), {'mod_c'})
        load(monkeypatch, service, game, ['char_a', 'char_b', 'char_c'], ['mod_a', 'mod_b', 'mod_c'])
        assert latest(service) == ({'char_c'}, {'mod_c'})

        comparison = service.compare_snapshot(baseline.snapshot_id)
        assert {row['id'] for row in comparison.operators if row['kind'] == 'added'} == {'char_b', 'char_c'}
        assert latest(service) == ({'char_c'}, {'mod_c'})
    finally:
        service.shutdown()


@pytest.mark.parametrize('legacy', [False, True], ids=['current', 'legacy-explicit-result'])
def test_explicit_additions_survive_partial_reload_and_restart(tmp_path, monkeypatch, legacy):
    game = tmp_path / 'game'
    reference = tmp_path / 'reference'
    for root in (game, reference):
        root.mkdir()
        (root / 'sample.ab').write_bytes(b'fixture')
    history = tmp_path / 'history.json'

    service = AppServices(tmp_path / 'data')
    try:
        service.config['data_locale'] = 'zh_CN'
        load(monkeypatch, service, reference, ['char_a'], ['mod_a'])
        service.export_snapshot(history)
        load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'])
        assert latest(service) == (set(), set())

        service.import_baseline(history)
        assert latest(service) == ({'char_b'}, {'mod_b'})
        if legacy:
            with sqlite3.connect(service.store.db_path) as db:
                db.execute("DELETE FROM result_state WHERE kind='entity_additions'")
            service.restore(game)
            assert latest(service) == ({'char_b'}, {'mod_b'})

        partial = load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'],
                       diagnostics=['gamedata_const: decode failed'])
        assert not partial.complete and not service.entity_changes.operators
        assert latest(service) == ({'char_b'}, {'mod_b'})
    finally:
        service.shutdown()

    reopened = AppServices(tmp_path / 'data')
    try:
        reopened.restore(game)
        assert latest(reopened) == ({'char_b'}, {'mod_b'})
        load(monkeypatch, reopened, game, ['char_a', 'char_b', 'char_c'], ['mod_a', 'mod_b'])
        assert latest(reopened) == ({'char_c'}, {'mod_b'})
    finally:
        reopened.shutdown()


def test_resume_after_older_software_appends_local_snapshots(tmp_path, monkeypatch):
    game = tmp_path / 'game'
    game.mkdir()
    (game / 'sample.ab').write_bytes(b'fixture')
    service = AppServices(tmp_path / 'data')
    try:
        load(monkeypatch, service, game, ['char_a'], ['mod_a'])
        load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'])
        assert latest(service) == ({'char_b'}, {'mod_b'})

        with monkeypatch.context() as old_release:
            old_release.setattr(service.store, '_record_entity_additions', lambda *_: None)
            load(old_release, service, game, ['char_a', 'char_b', 'char_c'], ['mod_a', 'mod_b'])
            load(old_release, service, game, ['char_a', 'char_b', 'char_c'],
                 ['mod_a', 'mod_b', 'mod_c'])
    finally:
        service.shutdown()

    reopened = AppServices(tmp_path / 'data')
    try:
        reopened.restore(game)
        assert latest(reopened) == ({'char_c'}, {'mod_c'})
        load(monkeypatch, reopened, game, ['char_a', 'char_b', 'char_c'],
             ['mod_a', 'mod_b', 'mod_c'], version='next')
        assert latest(reopened) == ({'char_c'}, {'mod_c'})
    finally:
        reopened.shutdown()


def observed_update_times(service):
    return {row['id']: row['updated_at'] for rows in (service.operators(), service.modules()) for row in rows}


def test_update_times_follow_automatic_entity_differences_and_survive_restart(tmp_path, monkeypatch):
    game = tmp_path / 'game'
    game.mkdir()
    (game / 'sample.ab').write_bytes(b'fixture')
    service = AppServices(tmp_path / 'data')
    try:
        baseline = load(monkeypatch, service, game, ['char_a'], ['mod_a'])
        assert observed_update_times(service) == {'char_a': None, 'mod_a': None}

        added = load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'])
        times = observed_update_times(service)
        assert times['char_b'] == times['mod_b'] == added.created_at
        assert times['mod_a'] is None

        new_names = {'char_b': 'changed operator', 'mod_b': 'changed module'}
        changed = load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'], renamed=new_names)
        times = observed_update_times(service)
        assert times['char_b'] == times['mod_b'] == changed.created_at

        service.compare_snapshot(baseline.snapshot_id)
        assert observed_update_times(service) == times
        load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'],
             renamed=new_names, version='next')
        assert observed_update_times(service) == times
    finally:
        service.shutdown()

    reopened = AppServices(tmp_path / 'data')
    try:
        reopened.restore(game)
        assert observed_update_times(reopened) == times
    finally:
        reopened.shutdown()


@pytest.mark.parametrize('partial', [False, True], ids=['saved-semantic-diff', 'verified-identities'])
def test_old_cache_recovers_update_times_from_saved_comparison_or_identity_history(tmp_path, monkeypatch, partial):
    game = tmp_path / 'game'
    game.mkdir()
    (game / 'sample.ab').write_bytes(b'fixture')
    service = AppServices(tmp_path / 'data')
    try:
        load(monkeypatch, service, game, ['char_a'], ['mod_a'])
        if partial:
            changed = load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'],
                           diagnostics=['gamedata_const: decode failed'])
            observed_ids = ('char_b', 'mod_b')
        else:
            changed = load(monkeypatch, service, game, ['char_a'], ['mod_a'],
                           renamed={'char_a': 'changed operator', 'mod_a': 'changed module'})
            observed_ids = ('char_a', 'mod_a')

        with sqlite3.connect(service.store.db_path) as db:
            db.execute("DELETE FROM result_state WHERE kind='entity_additions'")
        service.restore(game)
        times = observed_update_times(service)
        assert all(times[identifier] == changed.created_at for identifier in observed_ids)

        if partial:
            load(monkeypatch, service, game, ['char_a', 'char_b'], ['mod_a', 'mod_b'])
            times = observed_update_times(service)
            assert all(times[identifier] == changed.created_at for identifier in observed_ids)
    finally:
        service.shutdown()
