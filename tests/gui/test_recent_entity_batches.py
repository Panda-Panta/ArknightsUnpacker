"""Recent additions drive both entity workbenches and their export actions."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt

from arknights_unpacker.contracts import EntityChangeSet, GameInstallation
from arknights_unpacker.ui.entity_view import EntityView
from arknights_unpacker.ui.workbench.entities import WorkbenchEntities
from test_explorer import make_window, wait_idle


@pytest.mark.parametrize('kind', ['operators', 'modules'])
@pytest.mark.parametrize('baseline', ['older-baseline', None])
def test_recent_batch_filters_and_exports_independently_of_current_diff(qtbot, tmp_path, kind, baseline):
    window, services = make_window(qtbot, tmp_path)
    game = tmp_path / 'game'
    game.mkdir()
    window.root_edit.setText(str(game))
    services.load_data(str(game))
    services.installation = GameInstallation(game, 'fixture-installation')
    recent_status = 'modified' if baseline else 'current'
    rows = [
        {'id': 'recent', 'name': '最近新增', 'status': recent_status, 'latest_added': True},
        {'id': 'historical', 'name': '历史对照新增', 'status': 'added' if baseline else 'current', 'latest_added': False},
    ]
    setattr(services, kind, lambda query='': [row for row in rows if query in row['name']])
    changes = [{'id': row['id'], 'kind': row['status']} for row in rows] if baseline else []
    services.entity_changes = EntityChangeSet(baseline, services.gamedata.snapshot_id, **{kind: changes})
    exports = []

    def export(operators, modules, output, formats, spec, options, **_kwargs):
        exports.append((operators, modules, options.title))
        return []

    services.export = export
    window.show_report_artifacts = lambda *args, **kwargs: None
    window.refresh_entities()
    view = getattr(window, kind)
    view.only_new.setChecked(True)
    assert [row['id'] for row in view.model.rows] == ['recent']
    status_column = next(index for index in range(view.model.columnCount())
                         if view.model.headerData(index, Qt.Orientation.Horizontal) == '状态')
    assert view.model.index(0, status_column).data() == '新增'
    view.search.setText('历史对照')
    assert not view.model.rows
    assert view.export_new.isEnabled()
    view.export_new.click()
    wait_idle(qtbot, window)

    bridge = WorkbenchEntities(SimpleNamespace(root=str(game), services=services, queue=window.queue,
        output_root=window.output_root, check_report_binding=window.check_report_binding,
        show_report_artifacts=window.show_report_artifacts), lambda: None)
    result = bridge.dispatch('entitiesList', {'kind': kind, 'status': 'added'})
    assert [row['id'] for row in result['rows']] == ['recent']
    assert result['rows'][0]['status'] == recent_status
    assert result['hasAdditions']
    search = bridge.dispatch('entitiesList', {'kind': kind, 'status': 'added', 'query': '历史对照'})
    assert not search['rows'] and search['hasAdditions']
    changed = bridge.dispatch('entitiesList', {'kind': kind, 'status': 'modified'})
    assert [row['id'] for row in changed['rows']] == (['recent'] if baseline else [])
    bridge.dispatch('entitiesReport', {'kind': kind, 'onlyNew': True, 'ids': ['historical']})
    wait_idle(qtbot, window)

    expected = (['recent'], [], '') if kind == 'operators' else ([], ['recent'], '最近新增模组')
    assert exports == [expected, expected]


@pytest.mark.parametrize('kind', ['operators', 'modules'])
def test_entity_update_column_sorts_known_seconds_and_keeps_unknown_last(qtbot, kind):
    view = EntityView(kind)
    qtbot.addWidget(view)
    view.set_rows([
        {'id': 'missing', 'name': '缺时间', 'updated_at': None},
        {'id': 'early', 'name': '较早', 'updated_at': 1786235100},
        {'id': 'tied-first', 'name': '同秒一', 'updated_at': 1786235145.9, 'latest_added': True},
        {'id': 'tied-second', 'name': '同秒二', 'updated_at': 1786235145.1, 'latest_added': True},
    ])
    column = next(index for index in range(view.model.columnCount())
                  if view.model.headerData(index, Qt.Orientation.Horizontal) == '资料更新时间')
    view.table.sortByColumn(column, Qt.SortOrder.DescendingOrder)
    assert [row['id'] for row in view.model.rows] == ['tied-first', 'tied-second', 'early', 'missing']
    assert view.model.index(3, column).data() == '—'
    assert view.model.index(0, column).data() == view.model.index(1, column).data()
    view.table.sortByColumn(column, Qt.SortOrder.AscendingOrder)
    assert [row['id'] for row in view.model.rows] == ['early', 'tied-first', 'tied-second', 'missing']
    view.only_new.setChecked(True)
    assert [row['id'] for row in view.model.rows] == ['tied-first', 'tied-second']
