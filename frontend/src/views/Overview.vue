<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import api from '../api'

import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import InventoryAuditDrawer from '../components/InventoryAuditDrawer.vue'
import InventoryCountDialog from '../components/InventoryCountDialog.vue'
import RestockDialog from '../components/RestockDialog.vue'
import OverviewGettingStarted from '../components/OverviewGettingStarted.vue'
import { useAlertsStore } from '../stores/alerts'
import { useUserStore } from '../stores/user'
import { businessToday } from '../utils/businessDate'

const POLL_INTERVAL_MS = 30000
const SEARCH_DEBOUNCE_MS = 300

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const alertsStore = useAlertsStore()

const activeRole = computed(() => userStore.activeRole ?? userStore.user?.role)
const isStudent = computed(() => activeRole.value === 'student')
const isAdmin = computed(() => userStore.hasPermission('inventory.manage'))
const canAudit = computed(() => userStore.hasPermission('inventory.manage'))
const canRestock = computed(() => userStore.hasPermission('restock.manage'))
const canManageAlerts = computed(() => userStore.hasPermission('inventory.manage'))

const ALERT_STATUS_META = {
  open: { label: '待处理', tagClass: 'status-tag--warning' },
  acknowledged: { label: '已确认', tagClass: 'status-tag--info' },
  completed: { label: '已完成', tagClass: 'status-tag--success' },
}

const summary = ref({ total_kinds: 0, low_stock_count: 0, today_requisitions: 0 })
const items = ref([])

const initialLoading = ref(true)
const loadError = ref(false)
const refreshing = ref(false)
const pollFailed = ref(false)
const lastUpdated = ref(null)

const searchInput = ref('')
const appliedSearch = ref('')
const statusFilter = ref('all')

const setup = reactive({
  loaded: false,
  failed: false,
  totalKinds: 0,
  enabledKinds: 0,
  enabledStudents: 0,
  disabledStudents: 0,
})

const audit = reactive({
  visible: false,
  consumableId: null,
  consumableName: '',
})

const receive = reactive({
  visible: false,
  row: null,
})

const inventoryCount = reactive({
  visible: false,
  consumableId: null,
  quantity: null,
})

const viewportWidth = ref(window.innerWidth)
const isMobile = computed(() => viewportWidth.value < 768)

let pollTimer = null
let searchTimer = null

const statusOptions = [
  { value: 'all', label: '全部' },
  { value: 'out', label: '缺货' },
  { value: 'low', label: '低于安全库存' },
  { value: 'uncovered', label: '未设安全库存' },
]

const hasFilters = computed(() => Boolean(appliedSearch.value.trim()) || statusFilter.value !== 'all')

const filteredItems = computed(() => {
  const keyword = appliedSearch.value.trim().toLowerCase()
  return items.value.filter((row) => {
    if (statusFilter.value === 'out' && !row.is_out) return false
    if (statusFilter.value === 'low' && !row.low_stock) return false
    if (statusFilter.value === 'uncovered' && row.safety_stock > 0) return false
    if (!keyword) return true
    return [row.name, row.spec, row.location].some((field) =>
      String(field ?? '')
        .toLowerCase()
        .includes(keyword),
    )
  })
})

const safetyCoverage = computed(() => {
  const total = items.value.length
  const covered = items.value.filter((row) => row.safety_stock > 0).length
  return { total, covered, missing: total - covered }
})

const hasItems = computed(() => items.value.length > 0)

const lowStockActive = computed(() => summaryReady.value && summary.value.low_stock_count > 0)

const currentStatusLabel = computed(
  () => statusOptions.find((item) => item.value === statusFilter.value)?.label ?? '全部',
)

const emptyState = computed(() => {
  if (filteredItems.value.length > 0) return null

  if (!hasItems.value) {
    if (isAdmin.value && !setup.loaded && !setup.failed) {
      return null
    }
    if (isAdmin.value && setup.loaded) {
      if (setup.totalKinds === 0) {
        return {
          title: '还没有耗材档案',
          description: '先建立耗材档案并填写期初数量。',
          actions: [{ label: '去建档', handler: goArchive }],
        }
      }
      if (setup.enabledKinds === 0) {
        return {
          title: '当前没有启用耗材',
          description: '启用后总览会重新显示库存。',
          actions: [{ label: '查看耗材档案', handler: goArchive }],
        }
      }
    }
    if (isAdmin.value) {
      return {
        title: '暂时无法读取耗材状态',
        description: '请检查网络连接后重试。',
        actions: [{ label: '重试', handler: retry }],
      }
    }
    return {
      title: '当前没有启用耗材',
      description: '',
      actions: [],
    }
  }

  if (appliedSearch.value.trim() && statusFilter.value !== 'all') {
    return {
      title: '没有符合条件的耗材',
      description: `关键词「${appliedSearch.value.trim()}」，状态「${currentStatusLabel.value}」。`,
      actions: [{ label: '清除筛选', handler: clearFilters }],
    }
  }

  if (appliedSearch.value.trim()) {
    return {
      title: '没有找到匹配的耗材',
      description: `关键词「${appliedSearch.value.trim()}」。`,
      actions: [{ label: '清除筛选', handler: clearFilters }],
    }
  }

  return {
    title: '当前没有符合该状态的耗材',
    description: '',
    actions: [{ label: '查看全部', handler: clearFilters }],
  }
})


const updatedLabel = computed(() => {
  if (!lastUpdated.value) return ''
  return formatClock(lastUpdated.value)
})

const summaryReady = computed(
  () => !initialLoading.value && (!loadError.value || Boolean(lastUpdated.value)),
)

let overviewSeq = 0
let active = true

async function fetchOverview({ silent = false } = {}) {
  const seq = ++overviewSeq
  if (!silent) {
    refreshing.value = true
  }
  try {
    const { data } = await api.get('/inventory/overview')
    if (seq !== overviewSeq || !active) return
    summary.value = {
      total_kinds: data.summary?.total_kinds ?? 0,
      low_stock_count: data.summary?.low_stock_count ?? 0,
      today_requisitions: data.summary?.today_requisitions ?? 0,
    }
    items.value = Array.isArray(data.items) ? data.items : []
    lastUpdated.value = new Date()
    loadError.value = false
    pollFailed.value = false
  } catch {
    if (seq !== overviewSeq || !active) return
    if (lastUpdated.value) {
      pollFailed.value = true
    } else {
      loadError.value = true
    }
  } finally {
    if (seq === overviewSeq) {
      initialLoading.value = false
      refreshing.value = false
    }
  }
}

async function fetchSetup() {
  if (!isAdmin.value) return
  setup.failed = false
  try {
    const [consumablesResponse, enabledStudentsResponse, disabledStudentsResponse] =
      await Promise.all([
        api.get('/consumables', { params: { status: 'all' } }),
        api.get('/users', { params: { role: 'student', status: 'enabled' } }),
        api.get('/users', { params: { role: 'student', status: 'disabled' } }),
      ])
    const consumablesList = Array.isArray(consumablesResponse.data) ? consumablesResponse.data : []
    const enabledStudentsList = Array.isArray(enabledStudentsResponse.data)
      ? enabledStudentsResponse.data
      : []
    const disabledStudentsList = Array.isArray(disabledStudentsResponse.data)
      ? disabledStudentsResponse.data
      : []
    setup.totalKinds = consumablesList.length
    setup.enabledKinds = consumablesList.filter((item) => item.status === 'enabled').length
    setup.enabledStudents = enabledStudentsList.length
    setup.disabledStudents = disabledStudentsList.length
    setup.loaded = true
  } catch {
    setup.loaded = false
    setup.failed = true
  }
}

function applySearch() {
  appliedSearch.value = searchInput.value
}

function handleSearchInput() {
  if (searchTimer) {
    clearTimeout(searchTimer)
  }
  searchTimer = setTimeout(applySearch, SEARCH_DEBOUNCE_MS)
}

function setStatus(value) {
  statusFilter.value = value
}

function clearFilters() {
  searchInput.value = ''
  appliedSearch.value = ''
  statusFilter.value = 'all'
}


function showLowStock() {
  searchInput.value = ''
  appliedSearch.value = ''
  statusFilter.value = 'low'
}

function goArchive() {
  router.push('/consumables')
}

function goSuggestion(row) {
  router.push({ path: '/restock', query: { consumable_id: String(row.id) } })
}

function goAlertRequisition(alert) {
  router.push({
    path: '/requisition',
    query: { consumable_id: String(alert.consumable_id) },
  })
}

function goAlertSuggestion(alert) {
  router.push({ path: '/restock', query: { consumable_id: String(alert.consumable_id) } })
}

function alertStatusMeta(alert) {
  return ALERT_STATUS_META[alert.status] ?? ALERT_STATUS_META.open
}

function formatAlertTime(value) {
  if (!value) return '—'
  return String(value).replace('T', ' ').slice(5, 16)
}

async function actOnAlert(alert, action) {
  try {
    await alertsStore.act(alert.consumable_id, action)
    const messages = {
      acknowledge: '已确认待办',
      complete: '待办已完成',
      retrigger: '已重新触发待办',
    }
    ElMessage.success(messages[action] || '操作完成')
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || '操作失败，请重试')
  }
}

function handleAlertCommand(alert, command) {
  if (command === 'suggestion') {
    goAlertSuggestion(alert)
    return
  }
  actOnAlert(alert, command)
}

function scrollToAlerts() {
  document
    .getElementById('stock-alerts')
    ?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function goArchiveItem(row) {
  router.push({ path: '/consumables', query: { consumable_id: String(row.id) } })
}

function showUncovered() {
  searchInput.value = ''
  appliedSearch.value = ''
  statusFilter.value = 'uncovered'
}

function goUsers(query) {
  router.push({ path: '/settings/accounts', query: query ?? {} })
}

function goRequisition(row) {
  const query = row?.id ? { consumable_id: String(row.id) } : {}
  router.push({ path: '/requisition', query })
}

function goTodayRecords() {
  const today = businessToday()
  router.push({
    path: '/records',
    query: { start_date: today, end_date: today, type: 'normal', status: 'active' },
  })
}

function openAudit(row) {
  audit.consumableId = row.id
  audit.consumableName = row.name
  audit.visible = true
}

function handleAuditSource(event) {
  if (!event) return
  audit.visible = false
  if (event.requisition_id) {
    router.push({
      path: '/records',
      query: { requisition_id: String(event.requisition_id) },
    })
    return
  }
  if (event.order_no) {
    router.push({ path: '/restock', query: { order_no: event.order_no } })
  }
}

function openReceive(row) {
  receive.row = row
  receive.visible = true
}

function handleReceived() {
  fetchOverview()
  alertsStore.fetch()
}

function formatClock(value) {
  const pad = (number) => String(number).padStart(2, '0')
  return `${pad(value.getHours())}:${pad(value.getMinutes())}`
}

function formatQuantity(value, unit) {
  const amount = value ?? 0
  return unit ? `${amount} ${unit}` : String(amount)
}

function gapOf(row) {
  const safety = Number(row.safety_stock ?? 0)
  if (!safety) return null
  return Math.max(0, safety - Number(row.current_stock ?? 0))
}

function statusClass(row) {
  if (row.is_out) return 'status-tag--out'
  if (row.low_stock) return 'status-tag--low'
  return 'status-tag--success'
}

function statusLabel(row) {
  if (row.is_out) return '缺货'
  if (row.low_stock) return '低库存'
  return '正常'
}

function safetyLabel(row) {
  if (row.safety_stock) return ''
  if (row.is_out) return '未设置安全库存，缺货时不会生成补货建议'
  return '未设置安全库存'
}

function handleResize() {
  viewportWidth.value = window.innerWidth
}

function retry() {
  loadError.value = false
  initialLoading.value = true
  fetchOverview()
  if (isAdmin.value) fetchSetup()
}

function openInventoryCount() {
  inventoryCount.consumableId = null
  inventoryCount.quantity = null
  inventoryCount.visible = true
}

function applyRouteQuery() {
  if (route.query.focus === 'alerts') {
    nextTick(() => setTimeout(scrollToAlerts, 200))
  }
  if (route.query.focus === 'inventory_count') {
    const consumableId = Number(route.query.consumable_id)
    const quantity = Number(route.query.quantity)
    inventoryCount.consumableId =
      Number.isInteger(consumableId) && consumableId > 0 ? consumableId : null
    inventoryCount.quantity =
      Number.isInteger(quantity) && quantity >= 0 ? quantity : null
    inventoryCount.visible = true
  }
}

watch(
  () => [route.query.focus, route.query.consumable_id],
  () => applyRouteQuery(),
)

onMounted(async () => {
  await fetchOverview()
  fetchSetup()
  if (canAudit.value) {
    alertsStore.fetch()
  }
  pollTimer = setInterval(() => fetchOverview({ silent: true }), POLL_INTERVAL_MS)
  window.addEventListener('resize', handleResize)
  applyRouteQuery()
})

onBeforeUnmount(() => {
  active = false
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
  if (searchTimer) {
    clearTimeout(searchTimer)
    searchTimer = null
  }
  window.removeEventListener('resize', handleResize)
})
</script>

<template>
  <div class="overview">
    <PageHeader title="库存概览">
      <template #actions>
        <el-button v-if="isStudent" @click="router.push('/records')">查看我的领用记录</el-button>
        <el-button :loading="refreshing" @click="fetchOverview()">
          <el-icon :size="16"><Refresh /></el-icon>
          <span class="overview__button-text">刷新</span>
        </el-button>
        <el-button v-if="isAdmin" @click="openInventoryCount()">库存盘点</el-button>
        <el-button type="primary" @click="goRequisition()">登记领用</el-button>
      </template>
    </PageHeader>

    <OverviewGettingStarted
      v-if="isAdmin"
      :loaded="setup.loaded"
      :total-kinds="setup.totalKinds"
      :enabled-kinds="setup.enabledKinds"
      :enabled-students="setup.enabledStudents"
      :disabled-students="setup.disabledStudents"
      @go-archive="goArchive"
      @go-users="goUsers"
    />

    <div
      v-if="!isStudent"
      class="panel overview__stats"
      aria-label="班级库存指标"
      :aria-busy="initialLoading"
    >
      <component
        :is="isAdmin ? 'button' : 'div'"
        :type="isAdmin ? 'button' : undefined"
        class="overview__stat"
        :class="{ 'overview__stat--action': isAdmin }"
        :aria-label="isAdmin ? '查看耗材档案' : undefined"
        @click="isAdmin && goArchive()"
      >
        <span class="overview__stat-label">耗材总类数</span>
        <span class="overview__stat-value">{{ summaryReady ? summary.total_kinds : '—' }}</span>
      </component>

      <button
        type="button"
        class="overview__stat overview__stat--action"
        aria-label="查看低于安全库存的耗材"
        @click="showLowStock"
      >
        <span class="overview__stat-label">
          <span v-if="lowStockActive" class="overview__stat-dot" aria-hidden="true" />
          低库存数量
        </span>
        <span
          class="overview__stat-value"
          :class="{ 'overview__stat-value--warn': lowStockActive }"
        >
          {{ summaryReady ? summary.low_stock_count : '—' }}
        </span>
      </button>

      <button
        type="button"
        class="overview__stat overview__stat--action"
        aria-label="查看未设安全库存的耗材"
        @click="showUncovered"
      >
        <span class="overview__stat-label">未设安全库存</span>
        <span class="overview__stat-value">
          {{ summaryReady ? safetyCoverage.missing : '—' }}
          <span v-if="summaryReady" class="overview__stat-unit">/ {{ safetyCoverage.total }}</span>
        </span>
      </button>

      <button
        type="button"
        class="overview__stat overview__stat--action"
        aria-label="查看今天的领用记录"
        @click="goTodayRecords"
      >
        <span class="overview__stat-label">今日领用笔数</span>
        <span class="overview__stat-value">{{ summaryReady ? summary.today_requisitions : '—' }}</span>
      </button>
    </div>

    <section
      v-if="canAudit"
      id="stock-alerts"
      class="panel overview__alerts"
      aria-label="库存提醒"
    >
      <div class="overview__section-head">
        <div class="overview__section-heading">
          <h2 class="overview__section-title">库存提醒</h2>
          <span class="status-tag status-tag--warning">待处理 {{ alertsStore.activeCount }}</span>
        </div>
        <label class="overview__switch">
          <el-switch
            :model-value="alertsStore.showCompleted"
            size="small"
            @change="alertsStore.setShowCompleted"
          />
          <span>显示已完成</span>
        </label>
      </div>

      <EmptyState v-if="!alertsStore.visibleItems.length" title="当前没有待处理提醒" />

      <ul v-else class="overview__alert-list">
        <li
          v-for="alert in alertsStore.visibleItems"
          :key="alert.consumable_id"
          class="overview__alert"
        >
          <div class="overview__alert-main">
            <div class="overview__alert-head">
              <span
                class="status-tag"
                :class="alert.risk_level === 'out' ? 'status-tag--out' : 'status-tag--low'"
              >
                {{ alert.risk_level === 'out' ? '缺货' : '低库存' }}
              </span>
              <span class="overview__alert-name">{{ alert.consumable_name }}</span>
              <span class="status-tag" :class="alertStatusMeta(alert).tagClass">
                {{ alertStatusMeta(alert).label }}
              </span>
            </div>
            <div class="overview__alert-foot">
              <span class="overview__alert-figures">
                当前 <b>{{ formatQuantity(alert.current_stock, alert.unit) }}</b>
                <span class="overview__alert-sep">/</span>
                安全线 <b>{{ formatQuantity(alert.safety_stock, alert.unit) }}</b>
                <span class="overview__alert-sep">/</span>
                缺口 <b class="overview__alert-gap">{{ formatQuantity(alert.gap, alert.unit) }}</b>
              </span>
              <span class="overview__alert-meta">
                已提醒 {{ alert.occurrence }} 次 · 已检查 {{ alert.detection_count }} 次 ·
                {{ formatAlertTime(alert.last_detected_at) }}
                <span v-if="alert.partial_arrival"> · 部分到货保留</span>
                <span v-if="alert.last_order_no"> · 入库单 {{ alert.last_order_no }}</span>
                <span v-if="alert.acknowledged_by_name"> · {{ alert.acknowledged_by_name }} 已确认</span>
              </span>
            </div>
          </div>
          <div class="overview__alert-actions">
            <el-button link type="primary" @click="goAlertRequisition(alert)">登记领用</el-button>
            <el-dropdown
              trigger="click"
              placement="bottom-end"
              @command="(command) => handleAlertCommand(alert, command)"
            >
              <el-button link class="overview__more" aria-label="更多操作">
                更多
                <el-icon :size="12" class="overview__more-icon"><ArrowDown /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="suggestion">补货建议</el-dropdown-item>
                  <el-dropdown-item
                    v-if="canManageAlerts && alert.status === 'open'"
                    command="acknowledge"
                  >
                    确认
                  </el-dropdown-item>
                  <el-dropdown-item
                    v-if="canManageAlerts && alert.status !== 'completed'"
                    command="complete"
                  >
                    完成
                  </el-dropdown-item>
                  <el-dropdown-item
                    v-if="canManageAlerts && alert.status === 'completed'"
                    command="retrigger"
                  >
                    重新触发
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </li>
      </ul>
    </section>

    <section class="panel overview__inventory">
      <div class="toolbar overview__filters">
        <el-input
          v-model="searchInput"
          class="overview__search"
          placeholder="搜索名称、规格或位置"
          clearable
          aria-label="搜索名称、规格或位置"
          @input="handleSearchInput"
          @keyup.enter="applySearch"
          @clear="applySearch"
        >
          <template #prefix>
            <el-icon :size="16"><Search /></el-icon>
          </template>
        </el-input>

        <div class="overview__segmented" role="group" aria-label="按库存状态筛选">
          <button
            v-for="option in statusOptions"
            :key="option.value"
            type="button"
            class="overview__segment"
            :class="{ 'overview__segment--active': statusFilter === option.value }"
            :aria-pressed="statusFilter === option.value"
            @click="setStatus(option.value)"
          >
            {{ option.label }}
          </button>
        </div>

        <el-button v-if="hasFilters" link type="primary" @click="clearFilters">清除筛选</el-button>
      </div>

      <div class="overview__meta">
        <span v-if="refreshing && lastUpdated" class="overview__meta-item">正在刷新…</span>
        <span v-if="updatedLabel" class="overview__meta-item">
          <span v-if="pollFailed" class="status-tag status-tag--warning">显示上次结果</span>
          <span>上次更新 {{ updatedLabel }}</span>
        </span>
        <span v-if="!lastUpdated && !loadError" class="overview__meta-item">正在加载库存…</span>
      </div>

      <div
        v-if="initialLoading || (isAdmin && !setup.loaded && !setup.failed)"
        class="overview__skeleton"
        aria-busy="true"
        aria-label="正在加载库存"
      >
        <el-skeleton :rows="6" animated />
      </div>

      <EmptyState
        v-else-if="loadError && !lastUpdated"
        title="暂时无法读取库存"
        description="请检查网络连接后重试。"
      >
        <template #action>
          <el-button type="primary" @click="retry">重试</el-button>
        </template>
      </EmptyState>

      <EmptyState
        v-else-if="emptyState"
        :title="emptyState.title"
        :description="emptyState.description"
      >
        <template v-if="emptyState.actions.length" #action>
          <el-button
            v-for="action in emptyState.actions"
            :key="action.label"
            type="primary"
            plain
            @click="action.handler"
          >
            {{ action.label }}
          </el-button>
        </template>
      </EmptyState>

      <div v-else-if="!isMobile" class="overview__table-wrap">
        <el-table :data="filteredItems" class="table-dense overview__table" row-key="id">
          <el-table-column label="状态" width="96">
            <template #default="{ row }">
              <span class="status-tag" :class="statusClass(row)">{{ statusLabel(row) }}</span>
            </template>
          </el-table-column>

          <el-table-column label="耗材 / 规格" min-width="180">
            <template #default="{ row }">
              <div class="overview__name">{{ row.name }}</div>
              <div class="overview__spec">{{ row.spec || '—' }}</div>
            </template>
          </el-table-column>

          <el-table-column label="存放位置" min-width="120">
            <template #default="{ row }">{{ row.location || '—' }}</template>
          </el-table-column>

          <el-table-column label="当前库存" width="120" align="right">
            <template #default="{ row }">{{ formatQuantity(row.current_stock, row.unit) }}</template>
          </el-table-column>

          <el-table-column label="安全库存" width="170" align="right">
            <template #default="{ row }">
              <div>{{ formatQuantity(row.safety_stock, row.unit) }}</div>
              <div v-if="safetyLabel(row)" class="overview__hint">{{ safetyLabel(row) }}</div>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="190" align="right">
            <template #default="{ row }">
              <div class="overview__row-actions">
                <el-button
                  link
                  type="primary"
                  :disabled="row.is_out"
                  @click="goRequisition(row)"
                >
                  登记领用
                </el-button>
                <el-dropdown
                  v-if="isAdmin || canAudit || canRestock"
                  trigger="click"
                  placement="bottom-end"
                >
                  <el-button link class="overview__more" :aria-label="`${row.name} 更多操作`">
                    更多
                    <el-icon :size="12" class="overview__more-icon"><ArrowDown /></el-icon>
                  </el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item v-if="canRestock" @click="openReceive(row)">收货</el-dropdown-item>
                      <el-dropdown-item
                        v-if="row.is_out && canAudit"
                        @click="goSuggestion(row)"
                      >
                        补货建议
                      </el-dropdown-item>
                      <el-dropdown-item
                        v-if="row.is_out && isAdmin"
                        @click="goArchiveItem(row)"
                      >
                        档案
                      </el-dropdown-item>
                      <el-dropdown-item v-if="canAudit" @click="openAudit(row)">
                        查库存变动
                      </el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <ul v-else class="overview__cards">
        <li v-for="row in filteredItems" :key="row.id" class="overview__card">
          <div class="overview__card-head">
            <span class="overview__card-name">{{ row.name }}</span>
            <span class="status-tag" :class="statusClass(row)">{{ statusLabel(row) }}</span>
          </div>
          <div class="overview__card-metrics">
            <div class="overview__card-metric">
              <span class="overview__card-metric-label">当前</span>
              <span class="overview__card-metric-value">
                {{ row.current_stock ?? 0 }}
                <span v-if="row.unit" class="overview__card-metric-unit">{{ row.unit }}</span>
              </span>
            </div>
            <div class="overview__card-metric">
              <span class="overview__card-metric-label">安全线</span>
              <span class="overview__card-metric-value">
                {{ row.safety_stock ?? 0 }}
                <span v-if="row.unit" class="overview__card-metric-unit">{{ row.unit }}</span>
              </span>
            </div>
            <div class="overview__card-metric">
              <span class="overview__card-metric-label">缺口</span>
              <span
                class="overview__card-metric-value"
                :class="{ 'overview__card-metric-value--warn': gapOf(row) }"
              >
                {{ gapOf(row) === null ? '—' : gapOf(row) }}
                <span v-if="row.unit && gapOf(row) !== null" class="overview__card-metric-unit">
                  {{ row.unit }}
                </span>
              </span>
            </div>
          </div>
          <p class="overview__card-meta">
            {{ row.spec || '—' }} · {{ row.location || '—' }}
            <span v-if="safetyLabel(row)"> · {{ safetyLabel(row) }}</span>
          </p>
          <div class="overview__card-actions">
            <el-button
              type="primary"
              size="small"
              :disabled="row.is_out"
              @click="goRequisition(row)"
            >
              登记领用
            </el-button>
            <el-dropdown v-if="isAdmin || canAudit || canRestock" trigger="click" placement="bottom-end">
              <el-button size="small" :aria-label="`${row.name} 更多操作`">更多</el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item v-if="canRestock" @click="openReceive(row)">收货</el-dropdown-item>
                  <el-dropdown-item v-if="row.is_out && canAudit" @click="goSuggestion(row)">
                    补货建议
                  </el-dropdown-item>
                  <el-dropdown-item v-if="row.is_out && isAdmin" @click="goArchiveItem(row)">
                    档案
                  </el-dropdown-item>
                  <el-dropdown-item v-if="canAudit" @click="openAudit(row)">
                    查库存变动
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </div>
        </li>
      </ul>
    </section>

    <InventoryAuditDrawer
      v-model="audit.visible"
      :consumable-id="audit.consumableId"
      :consumable-name="audit.consumableName"
      @view-source="handleAuditSource"
    />

    <RestockDialog
      v-model="receive.visible"
      :consumable="receive.row"
      @completed="handleReceived"
    />

    <InventoryCountDialog
      v-model="inventoryCount.visible"
      :consumables="items"
      :initial-consumable-id="inventoryCount.consumableId"
      :initial-quantity="inventoryCount.quantity"
      @completed="fetchOverview"
    />
  </div>
</template>

<style scoped>
.overview__button-text {
  margin-left: 4px;
}

/* ---------- 指标条 ---------- */
.overview__stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  margin-bottom: 24px;
  overflow: hidden;
}

.overview__stat {
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  min-height: 92px;
  padding: 20px 24px;
  border: 0;
  border-left: 1px solid var(--line-soft);
  background: transparent;
  color: inherit;
  font-family: inherit;
  text-align: left;
}

.overview__stat:first-child {
  border-left: 0;
}

.overview__stat--action {
  cursor: pointer;
  transition: background-color var(--duration-hover) var(--ease-out);
}

.overview__stat--action:hover {
  background: var(--primary-50);
}

.overview__stat--action:focus-visible {
  outline-offset: -2px;
}

.overview__stat-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  line-height: 18px;
  font-weight: 500;
  color: var(--text-muted);
}

.overview__stat-dot {
  flex: 0 0 auto;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--warning);
}

.overview__stat-value {
  font-size: 30px;
  line-height: 38px;
  font-weight: 650;
  letter-spacing: -0.02em;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}

.overview__stat-value--warn {
  color: var(--warning);
}

.overview__stat-unit {
  margin-left: 2px;
  font-size: 14px;
  font-weight: 500;
  color: var(--text-muted);
}

/* ---------- 区块标题 ---------- */
.overview__section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 8px;
}

.overview__section-heading {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.overview__section-title {
  font-size: 16px;
  line-height: 24px;
  font-weight: 600;
  color: var(--text);
}

.overview__switch {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-muted);
}

/* ---------- 站内待办 ---------- */
.overview__alerts {
  margin-bottom: 24px;
  padding: 20px 24px;
}

.overview__alert-list {
  margin: 0;
  padding: 0;
  border-top: 1px solid var(--line-soft);
  list-style: none;
}

.overview__alert {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--line-soft);
}

.overview__alert:last-child {
  border-bottom: 0;
}

.overview__alert-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.overview__alert-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.overview__alert-name {
  font-size: 14px;
  line-height: 22px;
  font-weight: 600;
  color: var(--text);
}

.overview__alert-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 12px;
}

.overview__alert-figures {
  font-size: 13px;
  line-height: 20px;
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}

.overview__alert-figures b {
  font-weight: 600;
  color: var(--text);
}

.overview__alert-sep {
  margin: 0 2px;
  color: var(--line-strong);
}

.overview__alert-gap {
  color: var(--warning);
}

.overview__alert-meta {
  font-size: 12px;
  line-height: 18px;
  color: var(--text-muted);
}

.overview__alert-actions {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 12px;
}

.overview__alert-actions :deep(.el-button + .el-button),
.overview__alert-actions :deep(.el-button + .el-dropdown) {
  margin-left: 0;
}

.overview__more {
  font-weight: 500;
  color: var(--text-muted);
}

.overview__more:hover,
.overview__more:focus-visible {
  color: var(--primary);
}

.overview__more-icon {
  margin-left: 2px;
}

/* ---------- 库存区 ---------- */
.overview__inventory {
  padding: 24px;
}

.overview__filters {
  align-items: center;
  gap: 12px;
}

.overview__search {
  width: 240px;
  max-width: 100%;
}

.overview__segmented {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 2px;
  padding: 2px;
  border-radius: var(--radius-control);
  background: var(--surface-muted);
}

.overview__segment {
  min-height: 32px;
  padding: 4px 12px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-family: inherit;
  font-size: 13px;
  line-height: 20px;
  font-weight: 500;
  cursor: pointer;
  transition:
    background-color var(--duration-hover) var(--ease-out),
    color var(--duration-hover) var(--ease-out);
}

.overview__segment:hover {
  color: var(--text);
}

.overview__segment--active {
  background: var(--surface);
  color: var(--primary);
  font-weight: 600;
  box-shadow: var(--shadow-xs);
}

.overview__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  min-height: 18px;
  margin: 12px 0;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-muted);
}

.overview__meta-item {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.overview__skeleton {
  padding: 8px 0;
}

.overview__table-wrap {
  width: 100%;
  overflow-x: auto;
}

.overview__name {
  font-size: 14px;
  line-height: 22px;
  font-weight: 500;
  color: var(--text);
}

.overview__spec {
  font-size: 12px;
  line-height: 18px;
  color: var(--text-muted);
}

.overview__hint {
  font-size: 12px;
  line-height: 18px;
  color: var(--text-muted);
}

.overview__row-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
}

.overview__row-actions :deep(.el-button + .el-dropdown) {
  margin-left: 0;
}

/* ---------- 移动端卡片 ---------- */
.overview__cards {
  display: flex;
  flex-direction: column;
  margin: 0;
  padding: 0;
  border-top: 1px solid var(--line-soft);
  list-style: none;
}

.overview__card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 0;
  border-bottom: 1px solid var(--line-soft);
}

.overview__card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.overview__card-name {
  min-width: 0;
  font-size: 15px;
  line-height: 22px;
  font-weight: 600;
  color: var(--text);
}

.overview__card-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.overview__card-metric {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.overview__card-metric-label {
  font-size: 12px;
  line-height: 18px;
  font-weight: 500;
  color: var(--text-muted);
}

.overview__card-metric-value {
  font-size: 18px;
  line-height: 26px;
  font-weight: 650;
  color: var(--text);
  font-variant-numeric: tabular-nums;
}

.overview__card-metric-value--warn {
  color: var(--warning);
}

.overview__card-metric-unit {
  font-size: 12px;
  font-weight: 500;
  color: var(--text-muted);
}

.overview__card-meta {
  margin: 0;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-muted);
}

.overview__card-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.overview__card-actions :deep(.el-button + .el-dropdown) {
  margin-left: 0;
}

@media (max-width: 1279px) {
  .overview__search {
    width: 220px;
  }

  .overview__alert {
    flex-wrap: wrap;
  }
}

@media (max-width: 767px) {
  .overview__stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .overview__stat {
    min-height: 84px;
    padding: 14px 16px;
    border-left: 0;
    border-top: 1px solid var(--line-soft);
  }

  .overview__stat:nth-child(-n + 2) {
    border-top: 0;
  }

  .overview__stat:nth-child(even) {
    border-left: 1px solid var(--line-soft);
  }

  .overview__stat-value {
    font-size: 26px;
    line-height: 34px;
  }

  .overview__stat-label,
  .overview__switch {
    font-size: 13px;
    line-height: 20px;
  }

  .overview__switch {
    min-height: 44px;
  }

  .overview__alerts {
    padding: 16px;
  }

  .overview__alert {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
    padding: 14px 0;
  }

  .overview__alert-actions {
    gap: 16px;
  }

  .overview__alert-actions :deep(.el-button) {
    min-height: 44px;
  }

  .overview__alerts .overview__alert-actions :deep(.el-button) {
    padding: 0;
  }

  .overview__inventory {
    padding: 16px;
  }

  .overview__filters {
    flex-direction: column;
    align-items: stretch;
  }

  .overview__search {
    width: 100%;
  }

  .overview__segmented {
    width: 100%;
  }

  .overview__segment {
    flex: 1;
    min-height: 44px;
  }
}
</style>