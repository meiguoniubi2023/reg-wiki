<template>
  <div class="audit-wrap">
    <!-- Top Filter Toolbar -->
    <el-card shadow="never" class="mb-14">
      <div class="audit-toolbar">
        <div class="toolbar-left">
          <el-radio-group v-model="rangePreset" size="small" @change="onPresetChange">
            <el-radio-button label="1">今天</el-radio-button>
            <el-radio-button label="7">近 7 天</el-radio-button>
            <el-radio-button label="30">近 30 天</el-radio-button>
            <el-radio-button label="custom">自定义</el-radio-button>
          </el-radio-group>

          <el-date-picker
            v-if="rangePreset === 'custom'"
            v-model="customDates"
            type="daterange"
            size="small"
            value-format="YYYY-MM-DD"
            range-separator="至"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            style="width: 240px;"
            @change="reloadAll(1)"
          />

          <el-tag v-if="summary && !summary.audit_enabled" type="warning" size="small">
            审计记录已暂停（可在系统配置开启）
          </el-tag>
          <span v-else-if="summary" class="retention-hint">
            统计区间：{{ summary.date_range.start_date }} ~ {{ summary.date_range.end_date }}
            · 本地时区 {{ browserTzLabel }}
            · 自动保留 {{ summary.retention_days > 0 ? `${summary.retention_days} 天` : '永久' }}
          </span>
        </div>

        <div class="toolbar-right">
          <el-button size="small" :loading="loading" @click="reloadAll(page)">刷新数据</el-button>
          <el-button size="small" type="primary" plain :loading="exporting" @click="handleExportCsv">
            导出 CSV 报表
          </el-button>
        </div>
      </div>
    </el-card>

    <!-- 4 KPI Cards -->
    <div v-loading="loading" class="kpi-grid mb-14">
      <div class="kpi-card kpi-accent-blue">
        <div class="kpi-label">总搜索次数</div>
        <div class="kpi-value">{{ formatNum(kpis.total_queries) }}</div>
        <div class="kpi-sub">
          缓存命中 {{ kpis.cache_hit_rate }}% · 双语占比 {{ kpis.bilingual_rate }}%
        </div>
      </div>

      <div class="kpi-card kpi-accent-teal">
        <div class="kpi-label">活跃独立 IP 数</div>
        <div class="kpi-value">{{ formatNum(kpis.unique_ips) }}</div>
        <div class="kpi-sub">
          原件下载 {{ formatNum(kpis.total_downloads) }} 次 · 入口
          {{ formatSourceSummary(summary?.by_source || {}) }}
        </div>
      </div>

      <div
        class="kpi-card kpi-accent-amber is-clickable"
        :class="{ 'is-warn': kpis.empty_hit_queries > 0 }"
        title="点击立即筛选未命中知识库的盲区提问"
        @click="quickFilterEmptyHits"
      >
        <div class="kpi-label">知识库未命中（盲区）</div>
        <div class="kpi-value" :class="{ 'text-warn': kpis.empty_hit_queries > 0 }">
          {{ formatNum(kpis.empty_hit_queries) }}
        </div>
        <div class="kpi-sub">
          限流拦截 {{ formatNum(kpis.rate_limited_queries) }} · 异常 {{ formatNum(kpis.error_queries) }}
        </div>
      </div>

      <div class="kpi-card kpi-accent-indigo">
        <div class="kpi-label">平均耗时 / 预估消耗</div>
        <div class="kpi-value">{{ formatDuration(kpis.avg_total_ms) }}</div>
        <div class="kpi-sub">
          Token {{ formatNum(kpis.total_est_tokens) }}
          <button
            v-if="kpis.admin_login_fails > 0"
            type="button"
            class="login-fail-pill"
            title="点击立即查看后台登录失败明细与来源 IP"
            @click="quickFilterAdminLoginFails"
          >
            · 后台口令失败 {{ kpis.admin_login_fails }} 次 ↗
          </button>
        </div>
      </div>

      <div
        class="kpi-card kpi-accent-rose is-clickable"
        :class="{ 'is-warn': (kpis.feedback_down || 0) > 0 }"
        title="点击立即筛选用户提交的纠错反馈明细"
        @click="quickFilterFeedbackIssues"
      >
        <div class="kpi-label">回答满意度 / 待纠错</div>
        <div class="kpi-value" :class="{ 'text-warn': (kpis.feedback_down || 0) > 0 }">
          <template v-if="kpis.feedback_satisfaction_rate !== null && kpis.feedback_satisfaction_rate !== undefined">
            {{ kpis.feedback_satisfaction_rate }}%
          </template>
          <template v-else>暂无反馈</template>
        </div>
        <div class="kpi-sub">
          👍 {{ formatNum(kpis.feedback_up || 0) }} 有帮助 · 👎 {{ formatNum(kpis.feedback_down || 0) }} 需纠错
        </div>
      </div>
    </div>

    <!-- 3 Business Insight Cards -->
    <div class="insight-grid mb-14">
      <el-card shadow="never" class="insight-card">
        <template #header>
          <div class="card-head">
            <span>🔥 热门搜索 Top 10</span>
            <span class="card-sub">点击问题筛选明细</span>
          </div>
        </template>
        <div v-if="summary?.top_questions?.length" class="rank-list">
          <div
            v-for="(item, idx) in summary.top_questions"
            :key="`${idx}-${item.question}`"
            class="rank-row-wrap"
          >
            <button class="rank-row" @click="quickFilterKeyword(item.question)">
              <span class="rank-idx">{{ idx + 1 }}</span>
              <span class="rank-text" :title="item.question">{{ item.question }}</span>
              <span class="rank-meta">
                <strong>{{ item.count }}</strong> 次
                <span v-if="item.bilingual_count > 0" class="mini-tag tag-bi">双语 {{ item.bilingual_count }}</span>
              </span>
            </button>
            <div class="rank-ops">
              <button class="rank-op-btn" title="将该口语词零成本补充到既有百科别名" @click="openAliasDialog(item.question)">补别名</button>
              <button class="rank-op-btn op-primary" title="带入问答测试台并沉淀为专题百科" @click="emit('jump-query', item.question)">去沉淀</button>
            </div>
          </div>
        </div>
        <el-empty v-else description="暂无搜索数据" :image-size="48" />
      </el-card>

      <el-card shadow="never" class="insight-card">
        <template #header>
          <div class="card-head">
            <span>⚠️ 未命中知识库盲区 Top 10</span>
            <span class="card-sub">补别名或导入原件</span>
          </div>
        </template>
        <div v-if="summary?.empty_hit_questions?.length" class="rank-list">
          <div
            v-for="(item, idx) in summary.empty_hit_questions"
            :key="`${idx}-${item.question}`"
            class="rank-row-wrap"
          >
            <button class="rank-row" @click="quickFilterEmptyKeyword(item.question)">
              <span class="rank-idx is-warn">{{ idx + 1 }}</span>
              <span class="rank-text" :title="item.question">{{ item.question }}</span>
              <span class="rank-meta">
                <strong>{{ item.count }}</strong> 次 · {{ item.unique_ips }} IP
              </span>
            </button>
            <div class="rank-ops">
              <button class="rank-op-btn" title="若库内已有相关法规但叫法不同，一键补为口语别名" @click="openAliasDialog(item.question)">补别名</button>
              <button class="rank-op-btn op-warn" title="若企业库尚未收录该法规，前往导入原始文件" @click="emit('jump-pipeline')">去导入</button>
            </div>
          </div>
        </div>
        <el-empty v-else description="暂无未命中盲区问题" :image-size="48" />
      </el-card>

      <el-card shadow="never" class="insight-card">
        <template #header>
          <div class="card-head">
            <span>👥 活跃 IP 排行 Top 10</span>
            <span class="card-sub">点击 IP 查看记录</span>
          </div>
        </template>
        <div v-if="summary?.top_ips?.length" class="rank-list">
          <button
            v-for="(item, idx) in summary.top_ips"
            :key="item.client_ip"
            class="rank-row"
            @click="quickFilterIp(item.client_ip)"
          >
            <span class="rank-idx">{{ idx + 1 }}</span>
            <span class="rank-text" :title="`${item.client_ip} ${item.user_labels.join(', ')}`">
              <code>{{ item.client_ip }}</code>
              <span v-if="item.user_labels.length" class="ip-user-label">
                ({{ item.user_labels.join(' / ') }})
              </span>
            </span>
            <span class="rank-meta">
              <strong>{{ item.queries }}</strong> 搜
              <span v-if="item.downloads > 0">· {{ item.downloads }} 下</span>
              <span v-if="item.rate_limited > 0" class="mini-tag tag-warn">限流 {{ item.rate_limited }}</span>
            </span>
          </button>
        </div>
        <el-empty v-else description="暂无活跃 IP 数据" :image-size="48" />
      </el-card>
    </div>

    <!-- User Correction & Quality Gap Board -->
    <el-card shadow="never" class="mb-14 feedback-board-card">
      <template #header>
        <div class="feedback-board-head">
          <div class="feedback-head-left">
            <span class="card-title">👎 用户纠错与回答质量缺口看板</span>
            <el-tag size="small" type="success" effect="light">
              👍 {{ formatNum(kpis.feedback_up || 0) }} 有帮助
            </el-tag>
            <el-tag
              size="small"
              :type="(kpis.feedback_down || 0) > 0 ? 'warning' : 'info'"
              effect="light"
            >
              👎 {{ formatNum(kpis.feedback_down || 0) }} 条待核查纠错
            </el-tag>
          </div>
          <div class="feedback-reason-summary">
            <button
              v-for="(cnt, rtag) in (summary?.feedback_reason_counts || {})"
              :key="rtag"
              type="button"
              class="fb-stat-pill is-filterable"
              :class="{ 'is-active': fbReasonFilter === String(rtag) }"
              :title="fbReasonFilter === String(rtag) ? '点击取消筛选' : '点击仅看此类纠错'"
              @click="toggleFbReasonFilter(String(rtag))"
            >
              {{ feedbackReasonLabel(String(rtag)) }}：<strong>{{ cnt }}</strong>
            </button>
            <el-button
              v-if="fbReasonFilter"
              size="small"
              link
              type="info"
              @click="fbReasonFilter = ''; fbPage = 1"
            >
              清除筛选
            </el-button>
            <el-button
              v-if="(kpis.feedback_up || 0) + (kpis.feedback_down || 0) > 0"
              size="small"
              link
              type="primary"
              @click="quickFilterAllFeedback"
            >
              查看全部反馈明细 →
            </el-button>
          </div>
        </div>
      </template>

      <div v-if="pagedFeedbackIssues.length" class="fb-issue-list">
        <div
          v-for="item in pagedFeedbackIssues"
          :key="item.id || `${item.ts}-${item.question}`"
          class="fb-issue-row"
        >
          <div class="fb-issue-main">
            <div class="fb-issue-top">
              <span class="fb-issue-reason">{{ item.reason_label || '待核查' }}</span>
              <span class="fb-issue-q">{{ item.question }}</span>
              <el-tag v-if="item.bilingual" size="small" type="primary" effect="plain">双语</el-tag>
            </div>
            <div class="fb-issue-meta-bar">
              <button
                v-if="item.user_label"
                type="button"
                class="fb-user-pill"
                title="点击筛选该用户的全部访问与反馈记录"
                @click="quickFilterIp(item.user_label)"
              >
                提交人：{{ item.user_label }}
              </button>
              <span v-else class="fb-user-anon">提交人：未带姓名</span>
              <button
                type="button"
                class="fb-meta-ip"
                title="点击筛选该 IP 的访问与反馈记录"
                @click="quickFilterIp(item.client_ip)"
              >
                {{ item.client_ip }}
              </button>
              <span v-if="item.source" class="fb-meta-source">{{ sourceLabel(item.source) }}</span>
              <span class="fb-issue-time">{{ formatTime(item.ts) }}</span>
            </div>
            <div v-if="item.comment" class="fb-issue-comment">
              用户补充说明：{{ item.comment }}
            </div>
            <div v-if="item.cited_titles?.length" class="fb-issue-cites">
              <span class="fb-cite-label">当时引用：</span>
              <el-tag
                v-for="ct in item.cited_titles"
                :key="ct"
                size="small"
                effect="plain"
                style="margin-right: 4px;"
              >{{ ct }}</el-tag>
            </div>
          </div>
          <div class="fb-issue-ops">
            <button
              class="rank-op-btn op-primary"
              title="带入问答测试台复现问题并沉淀/修正百科"
              @click="emit('jump-query', item.question)"
            >
              去复现/沉淀
            </button>
            <button
              class="rank-op-btn"
              title="若为口语叫法未命中，一键补充别名"
              @click="openAliasDialog(item.question)"
            >
              补别名
            </button>
            <button
              class="rank-op-btn op-warn"
              title="若企业库缺少对应原件，前往上传导入"
              @click="emit('jump-pipeline')"
            >
              去导入
            </button>
          </div>
        </div>

        <div v-if="filteredFeedbackIssues.length > fbPageSize || hasMoreFeedbackBeyondBoard" class="fb-board-footer">
          <span v-if="hasMoreFeedbackBeyondBoard" class="fb-overflow-hint">
            当前看板展示最近 {{ summary?.feedback_issues?.length || 0 }} 条（本区间共 {{ kpis.feedback_down }} 条纠错）
            <el-button link type="primary" size="small" @click="quickFilterFeedbackIssues">
              在下方查看全部 {{ kpis.feedback_down }} 条明细 →
            </el-button>
          </span>
          <span v-else class="fb-overflow-hint">
            共 {{ filteredFeedbackIssues.length }} 条待改进记录
          </span>

          <el-pagination
            v-if="filteredFeedbackIssues.length > fbPageSize"
            v-model:current-page="fbPage"
            v-model:page-size="fbPageSize"
            :page-sizes="[5, 10, 20]"
            :total="filteredFeedbackIssues.length"
            layout="sizes, prev, pager, next"
            small
            background
          />
        </div>
      </div>
      <el-empty
        v-else
        :description="fbReasonFilter ? '该原因分类下暂无纠错记录' : '当前统计区间内暂无用户纠错反馈（员工在前台点 👎 提交后将实时汇总至此）'"
        :image-size="48"
      />
    </el-card>

    <!-- Detailed Audit Log Table -->
    <el-card shadow="never">
      <template #header>
        <div class="detail-head">
          <span class="card-title">访问与搜索明细（共 {{ total }} 条）</span>
          <div class="detail-filters">
            <el-select v-model="filters.event_type" size="small" style="width: 126px;" @change="loadEvents(1)">
              <el-option label="全部事件" value="all" />
              <el-option label="用户搜索" value="query" />
              <el-option label="用户反馈" value="feedback" />
              <el-option label="原件下载" value="raw_download" />
              <el-option label="后台操作" value="admin_action" />
            </el-select>

            <el-select v-model="filters.status" size="small" style="width: 118px;" @change="loadEvents(1)">
              <el-option label="全部状态" value="all" />
              <el-option label="正常 (ok)" value="ok" />
              <el-option label="有帮助 (👍)" value="helpful" />
              <el-option label="需纠错 (👎)" value="needs_fix" />
              <el-option label="未命中盲区" value="empty_hit" />
              <el-option label="触发限流" value="rate_limited" />
              <el-option label="校验拒绝" value="rejected" />
              <el-option label="中途取消" value="aborted" />
              <el-option label="异常/失败" value="error" />
            </el-select>

            <el-select v-model="filters.source" size="small" style="width: 126px;" @change="loadEvents(1)">
              <el-option label="全部入口" value="all" />
              <el-option label="主站前台" value="portal" />
              <el-option label="Vue2 嵌入页" value="vue2_embed" />
              <el-option label="后台测试台" value="admin_debug" />
              <el-option label="管理后台" value="admin" />
              <el-option label="直调 API" value="api" />
            </el-select>

            <el-input
              v-model="filters.client_ip"
              size="small"
              clearable
              placeholder="筛选 IP / 用户标识"
              style="width: 165px;"
              @keyup.enter="loadEvents(1)"
              @clear="loadEvents(1)"
            />

            <el-input
              v-model="filters.keyword"
              size="small"
              clearable
              placeholder="搜索提问 / 文件 / 法规"
              style="width: 210px;"
              @keyup.enter="loadEvents(1)"
              @clear="loadEvents(1)"
            />

            <el-button size="small" type="primary" @click="loadEvents(1)">查询</el-button>
            <el-button size="small" @click="resetFilters">重置</el-button>
          </div>
        </div>
      </template>

      <el-table
        v-loading="tableLoading"
        :data="events"
        size="small"
        stripe
        row-key="req_id"
        style="width: 100%;"
      >
        <el-table-column type="expand" width="36">
          <template #default="{ row }">
            <div class="expand-box">
              <div class="expand-row">
                <span class="exp-k">请求追踪：</span>
                <span>ID <code>{{ row.req_id }}</code> · 客户端 IP <code>{{ row.client_ip }}</code> · 直连 IP <code>{{ row.remote_ip }}</code><template v-if="row.user_label"> · 用户 <strong>{{ row.user_label }}</strong></template> · 终端 {{ row.client_agent || '-' }}</span>
              </div>
              <template v-if="row.event_type === 'query'">
                <div class="expand-row">
                  <span class="exp-k">完整提问：</span>
                  <span>{{ row.question }}</span>
                </div>
                <div v-if="row.cited_titles?.length" class="expand-row">
                  <span class="exp-k">命中百科：</span>
                  <el-tag
                    v-for="t in row.cited_titles"
                    :key="t"
                    size="small"
                    effect="plain"
                    style="margin-right: 6px; margin-bottom: 4px;"
                  >{{ t }}</el-tag>
                </div>
                <div v-if="row.answer_preview" class="expand-row">
                  <span class="exp-k">回答摘要：</span>
                  <span class="exp-muted">{{ row.answer_preview }}</span>
                </div>
              </template>
              <template v-else-if="row.event_type === 'feedback'">
                <div class="expand-row">
                  <span class="exp-k">反馈提问：</span>
                  <span>{{ row.question }}</span>
                </div>
                <div class="expand-row">
                  <span class="exp-k">评价结论：</span>
                  <span>{{ row.rating === 'up' ? '👍 有帮助' : `👎 需纠错（${feedbackReasonLabel(row.reason_tag || '')}）` }}</span>
                </div>
                <div v-if="row.comment" class="expand-row">
                  <span class="exp-k">纠错说明：</span>
                  <span>{{ row.comment }}</span>
                </div>
                <div v-if="row.answer_preview" class="expand-row">
                  <span class="exp-k">当时回答：</span>
                  <span class="exp-muted">{{ row.answer_preview }}</span>
                </div>
              </template>
              <template v-else-if="row.event_type === 'raw_download'">
                <div class="expand-row">
                  <span class="exp-k">文件路径：</span>
                  <code>{{ row.raw_path }}</code>
                </div>
              </template>
              <template v-else>
                <div class="expand-row">
                  <span class="exp-k">操作详情：</span>
                  <span>{{ row.action }} · {{ row.target || '-' }} · {{ row.detail || '-' }}</span>
                </div>
              </template>
              <div v-if="row.error_msg" class="expand-row exp-err">
                <span class="exp-k">错误信息：</span>
                <span>{{ row.error_msg }}</span>
              </div>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="时间" width="134">
          <template #default="{ row }">
            <span class="mono-cell">{{ formatTime(row.ts) }}</span>
          </template>
        </el-table-column>

        <el-table-column label="类型" width="76">
          <template #default="{ row }">
            <el-tag size="small" :type="eventTypeTag(row.event_type)" effect="light">
              {{ eventTypeLabel(row.event_type) }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="客户端 IP / 用户" min-width="136" width="148" show-overflow-tooltip>
          <template #default="{ row }">
            <div class="ip-cell">
              <code class="ip-link" @click="quickFilterIp(row.client_ip)">{{ row.client_ip }}</code>
              <span v-if="row.user_label" class="user-sub">{{ row.user_label }}</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="入口" width="84">
          <template #default="{ row }">
            <span class="source-pill">{{ sourceLabel(row.source) }}</span>
          </template>
        </el-table-column>

        <el-table-column label="搜索提问 / 操作内容" min-width="180">
          <template #default="{ row }">
            <div class="content-cell">
              <span v-if="row.event_type === 'query'">
                {{ row.question }}
                <el-tag v-if="row.bilingual" size="small" type="primary" effect="plain" style="margin-left: 6px;">双语</el-tag>
                <el-tag v-if="row.cached" size="small" type="success" effect="plain" style="margin-left: 4px;">缓存</el-tag>
              </span>
              <span v-else-if="row.event_type === 'feedback'">
                {{ row.rating === 'up' ? '👍' : '👎' }} {{ row.question }}
                <el-tag
                  v-if="row.reason_tag"
                  size="small"
                  type="warning"
                  effect="plain"
                  style="margin-left: 6px;"
                >{{ feedbackReasonLabel(row.reason_tag) }}</el-tag>
              </span>
              <span v-else-if="row.event_type === 'raw_download'">
                📄 下载原件：{{ row.filename || row.raw_path }}
              </span>
              <span v-else>
                🛡️ {{ adminActionLabel(row.action) }} {{ row.target ? `· ${row.target}` : '' }}
              </span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="78">
          <template #default="{ row }">
            <el-tag size="small" :type="statusTag(row.status)" effect="plain">
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>

        <el-table-column label="命中 / 耗时" width="108" align="right">
          <template #default="{ row }">
            <span v-if="row.event_type === 'query'" class="mono-cell">
              {{ row.cited_count || 0 }}引/{{ row.raw_hit_count || 0 }}原 · {{ formatDuration(row.total_ms || 0) }}
            </span>
            <span v-else class="exp-muted">-</span>
          </template>
        </el-table-column>
      </el-table>

      <div class="pager-wrap">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          small
          @current-change="loadEvents"
          @size-change="() => loadEvents(1)"
        />
      </div>
    </el-card>

    <!-- Channel B: Zero-Token Colloquial Alias Write-Back Dialog -->
    <el-dialog
      v-model="aliasDialogVisible"
      title="口语别名快捷回补（0 Token · BM25 3× 召回加权）"
      width="540px"
      :close-on-click-modal="false"
    >
      <p style="margin: 0 0 12px; font-size: 12.5px; color: #4b5563; line-height: 1.6;">
        将高频口语问法或内部简称追加到既有法规百科的 <code>aliases</code> 中，绝不修改正文、无幻觉风险，保存后立即刷新检索索引并自动备份回滚快照。
      </p>
      <el-form label-position="top" size="small">
        <el-form-item label="选择目标法规百科页面">
          <el-select
            v-model="aliasForm.pagePath"
            filterable
            placeholder="输入关键词搜索并选择目标百科页"
            style="width: 100%;"
            :loading="wikiPagesLoading"
          >
            <el-option
              v-for="p in wikiPages"
              :key="p.path"
              :label="`[${p.category}] ${p.title}`"
              :value="p.path"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="要补充的口语别名（支持逗号或顿号分隔多个）">
          <el-input
            v-model="aliasForm.aliasesText"
            placeholder="例如：欧包法, 包装回收标"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="aliasDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="aliasSaving" @click="submitAliasWriteback">
          确认补充并立即生效
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  api,
  type AuditEventItem,
  type AuditSummaryKpis,
  type AuditSummaryResponse,
  type WikiPageMeta,
} from '../api'
import { formatLocalDateTime, getBrowserTzLabel } from '../utils/time'

const browserTzLabel = getBrowserTzLabel()

const emit = defineEmits<{
  (e: 'jump-query', question: string): void
  (e: 'jump-pipeline'): void
  (e: 'refresh-status'): void
}>()

const aliasDialogVisible = ref(false)
const wikiPagesLoading = ref(false)
const aliasSaving = ref(false)
const wikiPages = ref<WikiPageMeta[]>([])
const aliasForm = reactive({
  pagePath: '',
  aliasesText: '',
})

async function openAliasDialog(seedTerm: string) {
  aliasForm.pagePath = ''
  aliasForm.aliasesText = (seedTerm || '').trim().slice(0, 60)
  aliasDialogVisible.value = true
  if (wikiPages.value.length === 0) {
    wikiPagesLoading.value = true
    try {
      wikiPages.value = await api.listWikiPages()
    } catch {
      ElMessage.error('读取百科页面列表失败')
    } finally {
      wikiPagesLoading.value = false
    }
  }
}

async function submitAliasWriteback() {
  if (!aliasForm.pagePath) {
    ElMessage.warning('请先选择目标法规百科页面')
    return
  }
  const list = aliasForm.aliasesText
    .split(/[,，、;\n]+/)
    .map((s) => s.trim())
    .filter(Boolean)
  if (!list.length) {
    ElMessage.warning('请输入至少一个口语别名')
    return
  }
  aliasSaving.value = true
  try {
    const res = await api.appendPageAliases(aliasForm.pagePath, list)
    if (res.saved) {
      ElMessage.success(`已为「${res.title}」补充别名：${res.added_aliases.join('、')}`)
      aliasDialogVisible.value = false
      emit('refresh-status')
      reloadAll(page.value)
    } else {
      ElMessage.info(res.message || '别名已存在，无需重复添加')
    }
  } catch (err: any) {
    ElMessage.error(err?.message || '别名回补失败')
  } finally {
    aliasSaving.value = false
  }
}

const rangePreset = ref<'1' | '7' | '30' | 'custom'>('7')
const customDates = ref<[string, string] | null>(null)
const loading = ref(false)
const tableLoading = ref(false)
const exporting = ref(false)

const summary = ref<AuditSummaryResponse | null>(null)
const events = ref<AuditEventItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)

const filters = reactive({
  event_type: 'query',
  status: 'all',
  source: 'all',
  client_ip: '',
  keyword: '',
})

const emptyKpis: AuditSummaryKpis = {
  total_events: 0,
  total_queries: 0,
  ok_queries: 0,
  empty_hit_queries: 0,
  rate_limited_queries: 0,
  rejected_queries: 0,
  error_queries: 0,
  aborted_queries: 0,
  cached_queries: 0,
  cache_hit_rate: 0,
  bilingual_queries: 0,
  bilingual_rate: 0,
  unique_ips: 0,
  avg_total_ms: 0,
  total_est_tokens: 0,
  total_downloads: 0,
  admin_actions: 0,
  admin_login_fails: 0,
}

const kpis = computed(() => summary.value?.kpis || emptyKpis)

const fbReasonFilter = ref('')
const fbPage = ref(1)
const fbPageSize = ref(5)

const filteredFeedbackIssues = computed(() => {
  const list = summary.value?.feedback_issues || []
  if (!fbReasonFilter.value) return list
  return list.filter((it) => (it.reason_tag || '') === fbReasonFilter.value)
})

const pagedFeedbackIssues = computed(() => {
  const start = (fbPage.value - 1) * fbPageSize.value
  return filteredFeedbackIssues.value.slice(start, start + fbPageSize.value)
})

const hasMoreFeedbackBeyondBoard = computed(
  () => (kpis.value.feedback_down || 0) > (summary.value?.feedback_issues?.length || 0)
)

function toggleFbReasonFilter(tag: string) {
  fbReasonFilter.value = fbReasonFilter.value === tag ? '' : tag
  fbPage.value = 1
}

function buildDateParams(): { days?: number; start_date?: string; end_date?: string } {
  if (rangePreset.value === 'custom' && customDates.value && customDates.value.length === 2) {
    return { start_date: customDates.value[0], end_date: customDates.value[1] }
  }
  return { days: Number(rangePreset.value === 'custom' ? 7 : rangePreset.value) }
}

function buildFilterParams(targetPage = page.value) {
  return {
    ...buildDateParams(),
    event_type: filters.event_type,
    status: filters.status,
    source: filters.source,
    client_ip: filters.client_ip.trim() || undefined,
    keyword: filters.keyword.trim() || undefined,
    page: targetPage,
    page_size: pageSize.value,
  }
}

async function loadSummary() {
  loading.value = true
  try {
    summary.value = await api.getAuditSummary(buildDateParams())
    fbPage.value = 1
  } catch (err: any) {
    ElMessage.error(err?.message || '读取使用监控汇总失败')
  } finally {
    loading.value = false
  }
}

async function loadEvents(targetPage = 1) {
  page.value = targetPage
  tableLoading.value = true
  try {
    const res = await api.getAuditEvents(buildFilterParams(targetPage))
    events.value = res.items || []
    total.value = res.total || 0
  } catch (err: any) {
    ElMessage.error(err?.message || '读取访问明细失败')
  } finally {
    tableLoading.value = false
  }
}

async function reloadAll(targetPage = 1) {
  await Promise.all([loadSummary(), loadEvents(targetPage)])
}

function onPresetChange() {
  if (rangePreset.value !== 'custom') {
    reloadAll(1)
  }
}

function resetFilters() {
  filters.event_type = 'query'
  filters.status = 'all'
  filters.source = 'all'
  filters.client_ip = ''
  filters.keyword = ''
  loadEvents(1)
}

function quickFilterEmptyHits() {
  filters.event_type = 'query'
  filters.status = 'empty_hit'
  filters.keyword = ''
  loadEvents(1)
}

function quickFilterKeyword(q: string) {
  filters.event_type = 'query'
  filters.status = 'all'
  filters.keyword = q
  loadEvents(1)
}

function quickFilterEmptyKeyword(q: string) {
  filters.event_type = 'query'
  filters.status = 'empty_hit'
  filters.keyword = q
  loadEvents(1)
}

function quickFilterIp(ip: string) {
  filters.event_type = 'all'
  filters.client_ip = ip
  loadEvents(1)
}

function quickFilterAdminLoginFails() {
  filters.event_type = 'admin_action'
  filters.status = 'error'
  filters.keyword = ''
  loadEvents(1)
}

function quickFilterFeedbackIssues() {
  filters.event_type = 'feedback'
  filters.status = 'needs_fix'
  filters.keyword = ''
  loadEvents(1)
}

function quickFilterAllFeedback() {
  filters.event_type = 'feedback'
  filters.status = 'all'
  filters.keyword = ''
  loadEvents(1)
}

function feedbackReasonLabel(tag: string): string {
  const map: Record<string, string> = {
    missing_clause: '遗漏条款/义务',
    inaccurate: '解读有偏差',
    outdated: '法规已过时',
    irrelevant: '答非所问',
    other: '其他问题',
  }
  return map[tag] || (tag ? tag : '待核查')
}

async function handleExportCsv() {
  exporting.value = true
  try {
    await api.exportAuditCsv(buildFilterParams(1))
    ElMessage.success('审计报表 CSV 已开始下载')
  } catch (err: any) {
    ElMessage.error(err?.message || '导出 CSV 失败')
  } finally {
    exporting.value = false
  }
}

function formatNum(n: number): string {
  return Number(n || 0).toLocaleString()
}

function formatDuration(ms: number): string {
  const v = Number(ms || 0)
  if (v <= 0) return '0ms'
  if (v >= 1000) return `${(v / 1000).toFixed(1)}s`
  return `${Math.round(v)}ms`
}

function formatTime(ts: string): string {
  return formatLocalDateTime(ts)
}

function eventTypeLabel(t: string): string {
  const map: Record<string, string> = {
    query: '搜索',
    feedback: '反馈',
    raw_download: '下载',
    admin_action: '后台',
  }
  return map[t] || t
}

function eventTypeTag(t: string): '' | 'success' | 'warning' | 'info' | 'danger' {
  if (t === 'query') return ''
  if (t === 'feedback') return 'danger'
  if (t === 'raw_download') return 'success'
  return 'warning'
}

function statusLabel(s: string): string {
  const map: Record<string, string> = {
    ok: '正常',
    helpful: '有帮助',
    needs_fix: '需纠错',
    empty_hit: '未命中',
    rate_limited: '限流',
    rejected: '拒绝',
    aborted: '已取消',
    error: '异常',
    failed: '失败',
  }
  return map[s] || s
}

function statusTag(s: string): '' | 'success' | 'warning' | 'info' | 'danger' {
  if (s === 'ok' || s === 'helpful') return 'success'
  if (s === 'empty_hit' || s === 'rate_limited' || s === 'needs_fix') return 'warning'
  if (s === 'aborted' || s === 'rejected') return 'info'
  return 'danger'
}

function sourceLabel(s: string): string {
  const map: Record<string, string> = {
    portal: '主站前台',
    vue2_embed: 'Vue2 嵌入',
    admin_debug: '后台测试',
    admin: '管理后台',
    api: 'API 直调',
  }
  return map[s] || s
}

function adminActionLabel(a?: string): string {
  const map: Record<string, string> = {
    admin_login: '管理员登录',
    admin_logout: '退出管理后台',
    changelog_update: '维护更新日志',
    config_update: '修改系统配置',
    config_rollback: '回退回答配置',
    config_reset: '复位回答配置',
    ingest: '上传原始文件',
    compile: '编译生成百科',
    rollback: '回滚编译快照',
    delete_raw: '删除原始文件',
    delete_wiki: '删除百科页面',
    writeback: '问答知识回补',
    writeback_alias: '口语别名回补',
  }
  return (a && map[a]) || a || '后台操作'
}

function formatSourceSummary(bySource: Record<string, number>): string {
  const entries = Object.entries(bySource).filter(([, v]) => v > 0)
  if (!entries.length) return '暂无'
  return entries.map(([k, v]) => `${sourceLabel(k)} ${v}`).join(' / ')
}

onMounted(() => {
  reloadAll(1)
})
</script>

<style scoped>
.audit-wrap {
  width: 100%;
  min-width: 0;
}
.mb-14 {
  margin-bottom: 14px;
}
.audit-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.retention-hint {
  font-size: 12px;
  color: #6b7280;
}
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
}
.kpi-accent-rose {
  border-top-color: #e11d48;
}
.feedback-board-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.feedback-head-left {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.feedback-reason-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.fb-stat-pill {
  font-size: 12px;
  color: #6b7280;
  background: #f3f4f6;
  border: 1px solid transparent;
  padding: 2px 9px;
  border-radius: 999px;
}
.fb-stat-pill.is-filterable {
  cursor: pointer;
  transition: all 0.14s ease;
}
.fb-stat-pill.is-filterable:hover {
  border-color: #93c5fd;
  background: #eff6ff;
  color: #1d4ed8;
}
.fb-stat-pill.is-active {
  border-color: #2563eb;
  background: #eff6ff;
  color: #1d4ed8;
}
.fb-stat-pill strong {
  color: #111827;
}
.fb-issue-meta-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 12px;
}
.fb-user-pill {
  border: 1px solid #bfdbfe;
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 11.5px;
  font-weight: 600;
  padding: 1px 8px;
  border-radius: 999px;
  cursor: pointer;
  transition: all 0.14s ease;
}
.fb-user-pill:hover {
  background: #dbeafe;
  border-color: #60a5fa;
}
.fb-user-anon {
  font-size: 11.5px;
  color: #9ca3af;
}
.fb-meta-ip {
  border: none;
  background: transparent;
  padding: 0;
  font-size: 11.5px;
  color: #4b5563;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  cursor: pointer;
}
.fb-meta-ip:hover {
  color: #2563eb;
  text-decoration: underline;
}
.fb-meta-source {
  font-size: 11px;
  color: #4b5563;
  background: #f3f4f6;
  padding: 1px 7px;
  border-radius: 999px;
}
.fb-board-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 6px;
  border-top: 1px dashed #fde68a;
}
.fb-overflow-hint {
  font-size: 12px;
  color: #6b7280;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.fb-issue-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.fb-issue-row {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding: 12px 14px;
  border-radius: 8px;
  border: 1px solid #fde68a;
  background: #fffdf5;
  flex-wrap: wrap;
}
.fb-issue-main {
  flex: 1;
  min-width: 260px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.fb-issue-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.fb-issue-reason {
  font-size: 11.5px;
  font-weight: 600;
  color: #b45309;
  background: #fef3c7;
  border: 1px solid #fcd34d;
  padding: 1px 8px;
  border-radius: 999px;
  flex-shrink: 0;
}
.fb-issue-q {
  font-size: 13.5px;
  font-weight: 600;
  color: #111827;
}
.fb-issue-time {
  font-size: 11.5px;
  color: #6b7280;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
.fb-issue-comment {
  font-size: 12.5px;
  color: #78350f;
  background: #fef9c3;
  padding: 6px 10px;
  border-radius: 6px;
  line-height: 1.5;
}
.fb-issue-cites {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.fb-cite-label {
  font-size: 12px;
  color: #6b7280;
}
.fb-issue-ops {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}
.kpi-card {
  background: #ffffff;
  border: 1px solid #e5e7eb;
  border-top-width: 3px;
  border-radius: 10px;
  padding: 15px 18px;
  transition: border-color 0.16s, box-shadow 0.16s, transform 0.16s;
}
.kpi-accent-blue { border-top-color: #2563eb; }
.kpi-accent-teal { border-top-color: #0d9488; }
.kpi-accent-amber { border-top-color: #d97706; }
.kpi-accent-indigo { border-top-color: #4f46e5; }
.kpi-card.is-clickable {
  cursor: pointer;
}
.kpi-card.is-clickable:hover {
  border-color: #93c5fd;
  border-top-color: #2563eb;
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.08);
}
.kpi-card.is-warn {
  border-color: #fcd34d;
  border-top-color: #d97706;
  background: #fffdf5;
}
.kpi-label {
  font-size: 12.5px;
  color: #6b7280;
  margin-bottom: 6px;
}
.kpi-value {
  font-size: 27px;
  font-weight: 700;
  color: #111827;
  line-height: 1.2;
  margin-bottom: 6px;
  font-variant-numeric: tabular-nums;
}
.kpi-value.text-warn {
  color: #d97706;
}
.kpi-sub {
  font-size: 12px;
  color: #6b7280;
  line-height: 1.45;
}
.login-fail-pill {
  color: #dc2626;
  font-weight: 600;
  border: none;
  background: transparent;
  padding: 0;
  font-size: inherit;
  cursor: pointer;
}
.login-fail-pill:hover {
  text-decoration: underline;
}
.insight-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  align-items: stretch;
}
.insight-card {
  display: flex;
  flex-direction: column;
  height: 100%;
}
.insight-card :deep(.el-card__body) {
  flex: 1;
  display: flex;
  flex-direction: column;
  justify-content: flex-start;
}
.insight-card :deep(.el-empty) {
  margin: auto 0;
  padding: 20px 0;
}
.card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 13.5px;
  font-weight: 600;
  color: #1f2937;
}
.card-sub {
  font-size: 11.5px;
  font-weight: 400;
  color: #9ca3af;
}
.rank-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-height: 280px;
  overflow-y: auto;
}
.rank-row-wrap {
  display: flex;
  align-items: center;
  gap: 4px;
}
.rank-row-wrap .rank-row {
  flex: 1;
  min-width: 0;
}
.rank-ops {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}
.rank-op-btn {
  border: 1px solid #d1d5db;
  background: #ffffff;
  color: #4b5563;
  border-radius: 4px;
  padding: 2px 6px;
  font-size: 11px;
  cursor: pointer;
  white-space: nowrap;
}
.rank-op-btn:hover {
  border-color: #93c5fd;
  color: #2563eb;
  background: #eff6ff;
}
.rank-op-btn.op-primary {
  border-color: #bfdbfe;
  color: #2563eb;
  background: #eff6ff;
}
.rank-op-btn.op-warn {
  border-color: #fde68a;
  color: #b45309;
  background: #fffbeb;
}
.rank-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 6px 8px;
  border: none;
  border-radius: 6px;
  background: transparent;
  cursor: pointer;
  text-align: left;
  font-size: 12.5px;
  color: #374151;
  transition: background 0.14s;
}
.rank-row:hover {
  background: #f3f6fb;
}
.rank-idx {
  width: 20px;
  height: 20px;
  border-radius: 999px;
  background: #eff6ff;
  color: #2563eb;
  font-size: 11px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.rank-idx.is-warn {
  background: #fef3c7;
  color: #d97706;
}
.rank-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ip-user-label {
  color: #6b7280;
  font-size: 11.5px;
  margin-left: 4px;
}
.rank-meta {
  flex-shrink: 0;
  font-size: 11.5px;
  color: #6b7280;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.mini-tag {
  font-size: 10.5px;
  padding: 1px 5px;
  border-radius: 4px;
}
.tag-bi {
  background: #eff6ff;
  color: #2563eb;
}
.tag-warn {
  background: #fef2f2;
  color: #dc2626;
}
.detail-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.card-title {
  font-size: 14px;
  font-weight: 600;
}
.detail-filters {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.mono-cell {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12px;
  color: #4b5563;
}
.ip-cell {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
}
.ip-link {
  cursor: pointer;
  color: #2563eb;
  font-size: 12px;
}
.ip-link:hover {
  text-decoration: underline;
}
.user-sub {
  font-size: 11.5px;
  color: #6b7280;
}
.source-pill {
  font-size: 11.5px;
  color: #4b5563;
  background: #f3f4f6;
  padding: 2px 7px;
  border-radius: 999px;
}
.content-cell {
  font-size: 12.5px;
  color: #1f2937;
  line-height: 1.5;
  word-break: break-word;
}
.expand-box {
  padding: 10px 18px;
  background: #f9fafb;
  border-radius: 6px;
  font-size: 12.5px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.expand-row {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 4px;
  line-height: 1.55;
}
.exp-k {
  color: #6b7280;
  font-weight: 600;
  flex-shrink: 0;
}
.exp-muted {
  color: #6b7280;
}
.exp-err {
  color: #dc2626;
}
.pager-wrap {
  margin-top: 14px;
  display: flex;
  justify-content: flex-end;
}
@media (max-width: 1180px) {
  .insight-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .insight-grid .insight-card:last-child {
    grid-column: 1 / -1;
  }
  .insight-grid .insight-card:last-child .rank-list {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 4px 14px;
  }
}
@media (max-width: 1140px) {
  .kpi-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 1024px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 760px) {
  .insight-grid {
    grid-template-columns: 1fr;
  }
  .insight-grid .insight-card:last-child {
    grid-column: auto;
  }
  .insight-grid .insight-card:last-child .rank-list {
    display: flex;
    flex-direction: column;
  }
}
@media (max-width: 520px) {
  .kpi-grid {
    grid-template-columns: 1fr;
  }
}
</style>
