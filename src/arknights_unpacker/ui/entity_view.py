from __future__ import annotations
from math import floor
from PySide6.QtCore import QSignalBlocker, Signal, Qt
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QCheckBox, QPushButton, QSplitter, QTableView, QTextBrowser, QAbstractItemView, QComboBox, QFrame, QStackedWidget
from arknights_unpacker.contracts import BuildSpec
from .models import RecordsModel, STATUS, is_latest_addition, selected_records, time_text, value
from .profile_html import profile_html


PROFESSIONS = {'PIONEER': '先锋', 'WARRIOR': '近卫', 'TANK': '重装', 'SNIPER': '狙击',
               'CASTER': '术师', 'MEDIC': '医疗', 'SUPPORT': '辅助', 'SPECIAL': '特种'}


def rarity_text(row):
    rarity = row.get('rarity', '')
    if str(rarity).startswith('TIER_'):
        return str(rarity).split('_')[-1] + ' ★'
    return str(rarity)


def _update_second(row):
    updated_at = row.get('updated_at')
    return None if updated_at is None else floor(updated_at)


class _ModuleRecordsModel(RecordsModel):
    """Module-only checks follow IDs while the visible records change."""
    checks_changed = Signal()

    def __init__(self, columns, parent=None):
        super().__init__(columns, parent)
        self.checked_ids = set()

    def _checkable(self, index):
        return (index.isValid() and index.column() == 0 and 0 <= index.row() < len(self.rows)
                and self.rows[index.row()].get('status') != 'removed')

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.CheckStateRole and self._checkable(index):
            return Qt.CheckState.Checked if str(self.rows[index.row()]['id']) in self.checked_ids else Qt.CheckState.Unchecked
        return super().data(index, role)

    def flags(self, index):
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsUserCheckable if self._checkable(index) else flags

    def setData(self, index, state, role=Qt.ItemDataRole.EditRole):
        if role != Qt.ItemDataRole.CheckStateRole or not self._checkable(index):
            return False
        checked = set(self.checked_ids)
        entity_id = str(self.rows[index.row()]['id'])
        if state in (Qt.CheckState.Checked, Qt.CheckState.Checked.value):
            checked.add(entity_id)
        else:
            checked.discard(entity_id)
        self.set_checked_ids(checked)
        return True

    def set_checked_ids(self, ids):
        ids = set(ids)
        if ids == self.checked_ids:
            return
        self.checked_ids = ids
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 0), [Qt.ItemDataRole.CheckStateRole])
        self.checks_changed.emit()


class EntityView(QWidget):
    load_requested = Signal()
    export_requested = Signal(list, bool)
    profile_requested = Signal(str, object)
    preview_requested = Signal(list)

    def __init__(self, kind='operators', parent=None):
        super().__init__(parent)
        self.kind = kind
        self.all_rows = []
        self.changes = None
        self.current_profile = None
        self._active_entity_id = None
        self._has_loaded = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        top = QHBoxLayout()
        load = QPushButton('解析核心数据')
        load.clicked.connect(self.load_requested)
        self.summary = QLabel('尚未解析。选择游戏目录后，手动解析核心数据以建立资料快照。')
        self.summary.setWordWrap(True)
        self.summary.setProperty('muted', True)
        top.addWidget(self.summary, 1)
        top.addWidget(load)
        layout.addLayout(top)
        self.diagnostics = QLabel()
        self.diagnostics.setObjectName(kind + 'Diagnostics')
        self.diagnostics.setWordWrap(True)
        self.diagnostics.setProperty('notice', 'warning')
        self.diagnostics.hide()
        layout.addWidget(self.diagnostics)
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索模组、所属干员或 ID' if kind == 'modules' else '搜索干员名称或 ID')
        self.search.setObjectName(kind + 'Search')
        self.search.setAccessibleName('搜索模组资料' if kind == 'modules' else '搜索干员资料')
        self.search.setClearButtonEnabled(True)
        tools.addWidget(self.search, 1)
        self.only_changes = QCheckBox('只看新增／变化', self)
        self.only_changes.hide()
        self.only_new = QCheckBox('只看新增')
        tools.addWidget(self.only_new)
        self.clear_filters_button = QPushButton('清除筛选')
        self.clear_filters_button.clicked.connect(self.clear_filters)
        tools.addWidget(self.clear_filters_button)
        layout.addLayout(tools)
        split = QSplitter()
        split.setChildrenCollapsible(False)
        list_panel = QWidget()
        list_panel.setMinimumWidth(300)
        list_layout = QVBoxLayout(list_panel)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_title = QLabel('模组列表' if kind == 'modules' else '干员列表')
        list_title.setProperty('role', 'sectionTitle')
        list_heading = QHBoxLayout()
        list_heading.addWidget(list_title)
        if kind == 'modules':
            check_note = QLabel('勾选跨筛选保留 · 未勾选用选中行')
            check_note.setProperty('muted', True)
            check_note.setToolTip('合并导出和预览包含全部已勾选项；未勾选时使用选中行。')
            list_heading.addWidget(check_note, 1, Qt.AlignmentFlag.AlignRight)
        else:
            list_heading.addStretch()
        list_layout.addLayout(list_heading)
        columns = [('干员名称', lambda r: r.get('name', '') + (' · 未确认可获取' if r.get('obtainable') is False else '')),
                   ('星级', rarity_text), ('职业', lambda r: PROFESSIONS.get(r.get('profession'), r.get('profession', ''))),
                   ('状态', self.status_label), ('ID', 'id')]
        if kind == 'modules':
            columns = [('模组名称', 'name'), ('所属干员', 'char_name'), ('类型', 'type'), ('状态', self.status_label), ('ID', 'id')]
        columns.insert(-1, ('资料更新时间', lambda row: time_text(_update_second(row)), _update_second))
        self.model = (_ModuleRecordsModel if kind == 'modules' else RecordsModel)(columns, self)
        self.table = QTableView()
        self.table.setObjectName(kind + 'Table')
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        for column, width in enumerate([190, 140, 65, 110, 172] if kind == 'modules' else [190, 70, 80, 110, 172]):
            self.table.setColumnWidth(column, width)
        self.table.selectionModel().selectionChanged.connect(self.select_profile)
        self.list_stack = QStackedWidget()
        self.list_stack.addWidget(self.table)
        self.empty_state = QFrame()
        self.empty_state.setProperty('role', 'surface')
        empty_layout = QVBoxLayout(self.empty_state)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(12)
        empty_layout.addStretch()
        self.empty_title = QLabel()
        self.empty_title.setProperty('role', 'emptyTitle')
        self.empty_title.setWordWrap(True)
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_title)
        self.empty_description = QLabel()
        self.empty_description.setProperty('muted', True)
        self.empty_description.setWordWrap(True)
        self.empty_description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_description)
        self.empty_action = QPushButton()
        self.empty_action.setProperty('primary', True)
        self.empty_action.clicked.connect(self.recover_empty_state)
        empty_layout.addWidget(self.empty_action, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch()
        self.list_stack.addWidget(self.empty_state)
        list_layout.addWidget(self.list_stack, 1)
        split.addWidget(list_panel)
        detail = QWidget()
        detail.setMinimumWidth(300)
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(6, 0, 0, 0)
        detail_title = QLabel('单项预览')
        detail_title.setProperty('role', 'sectionTitle')
        detail_layout.addWidget(detail_title)
        options = QHBoxLayout()
        options.addWidget(QLabel('静态面板'))
        self.module_choice = QComboBox()
        self.module_choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.module_choice.setMinimumContentsLength(10)
        self.module_choice.setToolTip('选择静态属性面板使用的模组；不改变导出范围。')
        self.module_choice.addItem('无模组 · 满级／满潜／满信赖', None)
        self.module_choice.currentIndexChanged.connect(self.select_profile)
        options.addWidget(self.module_choice, 1)
        if kind == 'operators':
            detail_layout.addLayout(options)
        else:
            self.module_choice.hide()
        self.details = QTextBrowser()
        self.details.setObjectName(kind + 'Details')
        self.details.setOpenExternalLinks(False)
        self.details.document().setDocumentMargin(18)
        self.details.setHtml('<h2>从列表中选择一项</h2><p>解析完成后，可查看当前属性、技能、后勤及模组资料。</p>')
        self.profile_navigation = None
        if kind == 'operators':
            from .profile_navigation import ProfileNavigation
            self.profile_navigation = ProfileNavigation(self.details, detail)
            detail_layout.addWidget(self.profile_navigation)
        self.navigation = self.profile_navigation
        detail_layout.addWidget(self.details, 1)
        split.addWidget(detail)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 6)
        split.setSizes([600, 680])
        layout.addWidget(split, 1)
        footer = QFrame()
        footer.setProperty('role', 'surface')
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(12, 8, 12, 8)
        footer_layout.setSpacing(6)
        selection_row = QHBoxLayout()
        self.count = QLabel()
        self.count.setWordWrap(True)
        self.count.setProperty('muted', True)
        selection_row.addWidget(self.count, 1)
        self.select_all_button = QPushButton('全选当前筛选' if kind == 'modules' else '全选当前筛选结果')
        self.select_all_button.clicked.connect(self.check_all_visible if kind == 'modules' else self.table.selectAll)
        selection_row.addWidget(self.select_all_button)
        if kind == 'modules':
            self.select_all_button.setToolTip('将当前筛选中可导出的模组加入勾选，保留其他筛选中已勾选的项。')
            self.clear_checked_button = QPushButton('清空勾选')
            self.clear_checked_button.setToolTip('清除全部勾选，包括当前筛选中隐藏的模组。')
            self.clear_checked_button.clicked.connect(lambda: self.model.set_checked_ids(set()))
            selection_row.addWidget(self.clear_checked_button)
        footer_layout.addLayout(selection_row)
        buttons = QHBoxLayout()
        self.preview_selected = QPushButton('预览模组合集' if kind == 'modules' else '预览所选资料')
        self.preview_selected.clicked.connect(self.request_preview)
        buttons.addWidget(self.preview_selected)
        buttons.addStretch()
        self.export_selected = QPushButton('合并导出选中模组' if kind == 'modules' else '导出选中资料')
        self.export_selected.setProperty('primary', True)
        self.export_selected.clicked.connect(lambda: self.request_export(False))
        self.export_new = QPushButton('合并导出最近新增' if kind == 'modules' else '一键导出最近新增')
        if kind == 'modules':
            scope_tip = '优先使用全部已勾选模组（包含被筛选隐藏的项）；未勾选时使用选中行。PNG 按设置排版，HTML 合并为一个页面。'
            self.export_selected.setToolTip(scope_tip)
            self.preview_selected.setToolTip(scope_tip)
            self.export_new.setToolTip('合并导出最近一批确认新增的全部模组。')
        self.export_new.setEnabled(False)
        self.export_new.clicked.connect(lambda: self.request_export(True))
        buttons.addWidget(self.export_new)
        buttons.addWidget(self.export_selected)
        if kind == 'modules':
            self.model.checks_changed.connect(self.update_count)
        footer_layout.addLayout(buttons)
        layout.addWidget(footer)
        self.search.textChanged.connect(self.refresh)
        self.only_changes.toggled.connect(self.refresh)
        self.only_new.toggled.connect(self.refresh)
        self.refresh()

    def set_rows(self, rows, changes=None, snapshot=None):
        self._has_loaded = True
        if self.kind == 'modules':
            self.model.set_checked_ids(set())
        self.changes = changes
        comparable = bool(value(changes, 'baseline_id'))
        diagnostics = value(changes, 'diagnostics', [])
        status_map = {str(r.get('id', r.get('char_id', r.get('equip_id', '')))): r.get('status', r.get('kind', 'unknown')) for r in value(changes, self.kind, [])}
        self.all_rows = []
        for row in rows:
            row = dict(row)
            # Without a baseline a service's first inventory never becomes all-new.
            row['status'] = status_map.get(str(row['id']), 'unknown' if diagnostics else 'unchanged') if comparable else 'unknown'
            if row['status'] == 'current':
                row['status'] = 'unchanged'
            self.all_rows.append(row)
        known_ids = {str(r['id']) for r in self.all_rows}
        if comparable:
            for change in value(changes, self.kind, []):
                entity_id = str(change.get('id', change.get('char_id', change.get('equip_id', ''))))
                if entity_id not in known_ids:
                    self.all_rows.append({'id': entity_id, 'name': change.get('name', entity_id),
                                          'status': change.get('kind', 'removed')})
        has_additions = any(is_latest_addition(row) for row in self.all_rows)
        self.export_new.setEnabled(has_additions)
        locale = value(snapshot, 'locale', 'unknown')
        locale_label = {'unknown': '区服未知', 'zh_CN': '简体中文／国服（用户声明）'}.get(locale, str(locale))
        comparison_label = f'对照基线 {value(changes, "baseline_id")}' if comparable else '首次数据快照，历史未知。可导入同服完整历史基线。'
        if not comparable and has_additions:
            comparison_label = '已保留最近新增名单'
        self.summary.setText(f'{len(rows):,} 项资料　·　版本 {value(snapshot, "version", "未知")}　·　{locale_label}　·　{comparison_label}')
        self.diagnostics.setText('\n'.join(str(message) for message in diagnostics))
        self.diagnostics.setVisible(bool(diagnostics))
        self.refresh()

    def clear_data(self):
        self._has_loaded = False
        if self.kind == 'modules':
            self.model.set_checked_ids(set())
        self.all_rows = []
        self.changes = self.current_profile = None
        self._active_entity_id = None
        self.export_new.setEnabled(False)
        self.summary.setText('尚未解析。点击“解析核心数据”建立当前目录的资料快照。')
        self.diagnostics.clear()
        self.diagnostics.hide()
        if self.profile_navigation is not None:
            self.profile_navigation.clear()
        self.details.setHtml('<h2>从列表中选择一项</h2><p>解析完成后，可查看当前属性、技能、后勤及模组资料。</p>')
        self.module_choice.blockSignals(True)
        self.module_choice.clear()
        self.module_choice.addItem('无模组 · 满级／满潜／满信赖', None)
        self.module_choice.blockSignals(False)
        self.refresh()

    def status_label(self, row):
        if self.only_new.isChecked() and is_latest_addition(row):
            return STATUS['added']
        status = row.get('status', '历史未知')
        return STATUS.get(status, status)

    def refresh(self, *_):
        query = self.search.text().strip().casefold()
        rows = [row for row in self.all_rows if not query or query in
                ' '.join(str(field) for key, field in row.items() if key != 'latest_added').casefold()]
        if self.only_new.isChecked():
            rows = [row for row in rows if is_latest_addition(row)]
        self.model.replace(rows)
        self.update_empty_state()
        self.select_profile()

    def clear_filters(self):
        with QSignalBlocker(self.search), QSignalBlocker(self.only_changes), QSignalBlocker(self.only_new):
            self.search.clear()
            self.only_changes.setChecked(False)
            self.only_new.setChecked(False)
        self.refresh()
        self.search.setFocus()

    def recover_empty_state(self):
        if self.all_rows:
            self.clear_filters()
        else:
            self.load_requested.emit()

    def update_empty_state(self):
        self.clear_filters_button.setEnabled(bool(self.search.text() or self.only_new.isChecked()))
        if self.model.rows:
            self.list_stack.setCurrentWidget(self.table)
            return
        self.list_stack.setCurrentWidget(self.empty_state)
        if not self._has_loaded:
            self.empty_title.setText('尚未建立资料快照')
            self.empty_description.setText('先选择游戏目录，再解析核心数据。解析完成后即可浏览和导出资料。')
            self.empty_action.setText('解析核心数据')
        elif not self.all_rows:
            self.empty_title.setText('未找到模组资料' if self.kind == 'modules' else '未找到干员资料')
            self.empty_description.setText('本次解析没有可显示的资料。请检查所选游戏目录及上方诊断，再重新解析。')
            self.empty_action.setText('重新解析核心数据')
        else:
            self.empty_title.setText('没有符合筛选的资料')
            self.empty_description.setText('尝试其他名称或 ID，或清除筛选查看全部资料。勾选的模组仍会保留。' if self.kind == 'modules'
                                           else '尝试其他名称或 ID，或清除筛选查看全部资料。')
            self.empty_action.setText('清除筛选')

    @property
    def checked_ids(self):
        return frozenset(self.model.checked_ids) if self.kind == 'modules' else frozenset()

    def check_all_visible(self):
        if self.kind == 'modules':
            visible = {str(row['id']) for row in self.model.rows if row.get('status') != 'removed'}
            self.model.set_checked_ids(self.checked_ids | visible)

    def update_count(self):
        selected = len(selected_records(self.table))
        text = f'显示 {len(self.model.rows):,} / {len(self.all_rows):,} 项　·　已选 {selected:,} 项'
        if self.kind == 'modules':
            hidden = len(self.checked_ids - {str(row['id']) for row in self.model.rows})
            text += f'　·　已勾选 {len(self.checked_ids):,} 项'
            if hidden:
                text += f'（隐藏 {hidden:,} 项）'
        self.count.setText(text)
        exportable = bool(self.chosen_ids())
        self.preview_selected.setEnabled(exportable)
        self.export_selected.setEnabled(exportable)
        self.select_all_button.setEnabled(any(row.get('status') != 'removed' for row in self.model.rows)
                                          if self.kind == 'modules' else bool(self.model.rows))
        if self.kind == 'modules':
            self.clear_checked_button.setEnabled(bool(self.checked_ids))

    def select_profile(self, *_):
        rows = selected_records(self.table)
        self.update_count()
        if len(rows) != 1:
            if self.profile_navigation is not None:
                self.profile_navigation.clear()
            title = f'已选择 {len(rows):,} 项资料' if rows else '从列表中选择一项'
            description = ('点击列表中的一行查看详情；下方可预览或导出所选资料。' if self._has_loaded
                           else '解析完成后，可查看当前属性、技能、后勤及模组资料。完整来源随 JSON 资料保存。')
            self.details.setHtml(f'<h2>{title}</h2><p>{description}</p>')
            return
        if len(rows) == 1:
            entity_id = str(rows[0]['id'])
            if entity_id != self._active_entity_id:
                self._active_entity_id = entity_id
                self.current_profile = None
                if self.profile_navigation is not None:
                    self.profile_navigation.clear()
                self.module_choice.blockSignals(True)
                self.module_choice.clear()
                self.module_choice.addItem('无模组 · 满级／满潜／满信赖', None)
                self.module_choice.blockSignals(False)
                self.details.setPlainText('正在读取当前资料…')
            if rows[0].get('status') == 'removed':
                if self.profile_navigation is not None:
                    self.profile_navigation.clear()
                entity_type = '干员' if self.kind == 'operators' else '模组'
                self.details.setHtml(f'<h2>已删除的资料</h2><p>当前快照中已无此{entity_type}，无法查看或导出当前资料。</p>')
                return
            spec = BuildSpec(module_id=self.module_choice.currentData())
            self.profile_requested.emit(entity_id, spec)

    def set_profile(self, profile):
        self.current_profile = profile
        if self.profile_navigation is not None:
            self.profile_navigation.set_profile(profile)
        else:
            self.details.setHtml(profile_html(profile))
        if self.kind == 'operators':
            current = self.module_choice.currentData()
            self.module_choice.blockSignals(True)
            self.module_choice.clear()
            self.module_choice.addItem('无模组 · 满级／满潜／满信赖', None)
            for module in value(profile, 'modules', []):
                module_id = module.get('equip_id', module.get('id'))
                if module_id:
                    self.module_choice.addItem(f'{module.get("name", module_id)} · 三级', module_id)
            index = self.module_choice.findData(current)
            self.module_choice.setCurrentIndex(max(index, 0))
            self.module_choice.blockSignals(False)

    def request_export(self, only_new):
        if only_new:
            ids = [str(row['id']) for row in self.all_rows if is_latest_addition(row)]
        else:
            ids = self.chosen_ids()
        if ids:
            self.export_requested.emit(ids, only_new)

    def request_preview(self):
        ids = self.chosen_ids()
        if ids:
            self.preview_requested.emit(ids)

    def chosen_ids(self):
        checked = self.checked_ids
        rows = self.all_rows if checked else selected_records(self.table)
        return [str(row['id']) for row in rows if row.get('status') != 'removed'
                and (not checked or str(row['id']) in checked)]
