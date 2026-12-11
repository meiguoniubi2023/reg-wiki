<template>
  <div class="pipeline-wrap">
    <!-- Standard 4-step LLMWiki Pipeline Steps -->
    <el-card shadow="never" class="mb-16">
      <template #header>
        <div class="flex-between">
          <span class="card-title">法规知识入库流程（上传资料 → AI 生成百科 → 补齐语义搜索）</span>
          <div class="btn-row">
            <el-button size="small" type="primary" plain @click="changelogDrawerVisible = true">
              📢 前台更新日志管理
            </el-button>
            <el-button size="small" @click="rulesDrawerVisible = true">编译规则说明</el-button>
            <el-button size="small" @click="openSnapshotsDialog">历史编译回滚</el-button>
            <el-button size="small" @click="handleInit" :loading="initLoading">检查存储目录</el-button>
            <el-button
              :type="needsVectorSync ? 'warning' : 'default'"
              :plain="!needsVectorSync"
              size="small"
              @click="handleBuildIndex"
              :loading="indexLoading"
            >
              {{ indexButtonLabel }}
            </el-button>
          </div>
        </div>
      </template>

      <!-- High-Visibility 4-Step Pipeline Cards (Unmistakable Pending Highlight) -->
      <div class="pipeline-track">
        <div
          v-for="st in pipelineSteps"
          :key="st.step"
          class="step-card"
          :class="`is-${st.state}`"
        >
          <div class="step-card-top">
            <span class="step-num">
              <template v-if="st.state === 'done'">✓</template>
              <template v-else>{{ st.step }}</template>
            </span>
            <span class="step-title">{{ st.title }}</span>
            <span v-if="st.badge" class="step-badge" :class="`badge-${st.state}`">
              <span v-if="st.state === 'pending'" class="pulse-dot" />
              {{ st.badge }}
            </span>
          </div>
          <div class="step-desc">{{ st.desc }}</div>
        </div>
      </div>

      <!-- Dynamic Pending Todo Action Banner (Directly guides admin to finish remaining work) -->
      <div v-if="uncompiledCount > 0" class="todo-banner">
        <div class="todo-banner-left">
          <span class="pulse-dot" />
          <span>
            <strong>待办提醒：</strong>还有 <strong>{{ uncompiledCount }}</strong> 份原始资料尚未生成法规百科（未生成前无法被 AI 问答精准引用）。
          </span>
        </div>
        <el-button type="warning" size="small" @click="focusPendingFiles">
          立即筛选待生成文件 ↓
        </el-button>
      </div>
      <div v-else-if="needsVectorSync" class="todo-banner">
        <div class="todo-banner-left">
          <span class="pulse-dot" />
          <span>
            <strong>待办提醒：</strong>
            <template v-if="vectorPendingCount > 0">
              已有 <strong>{{ vectorPendingCount }}</strong> 篇新增或改动百科尚未同步语义向量，请刷新搜索索引以获得最佳口语召回效果。
            </template>
            <template v-else>
              百科索引尚未完全同步，请点击右侧按钮完成刷新。
            </template>
          </span>
        </div>
        <el-button type="warning" size="small" :loading="indexLoading" @click="handleBuildIndex">
          {{ indexButtonLabel }}
        </el-button>
      </div>
    </el-card>

    <el-row :gutter="16">
      <!-- Left: Step 2 Upload & Raw Sources Table -->
      <el-col :xs="24" :lg="15">
        <el-card shadow="never" class="mb-16">
          <template #header>
            <div class="flex-between">
              <span class="card-title">上传法规资料与附件</span>
              <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
                <el-tag
                  v-if="maxRawDocs > 0"
                  :type="quotaTagType"
                  size="small"
                  effect="dark"
                >
                  文档容量：{{ activeRawCount }} / {{ maxRawDocs }} 份
                </el-tag>
                <el-tag v-else type="info" size="small">
                  已收录 {{ activeRawCount }} 份（未设上限）
                </el-tag>
              </div>
            </div>
          </template>

          <!-- Mainstream High-Visibility Confidentiality Compliance Redline Banner -->
          <div class="confidential-alert" role="alert">
            <div class="confidential-icon">⚠</div>
            <div class="confidential-body">
              <div class="confidential-title">安全合规红线：严禁上传公司涉密及敏感资料</div>
              <div class="confidential-desc">
                本系统知识提炼与智能问答将调用外部 AI 模型接口。<strong>严禁上传</strong>公司机密/绝密文件、未公开商业合同、核心技术图纸、源代码及员工/客户个人敏感隐私数据；仅允许上传公开法规标准、脱敏合规台账及非涉密解读报告。
              </div>
            </div>
          </div>

          <el-alert
            v-if="isQuotaFull"
            type="warning"
            show-icon
            :closable="false"
            style="margin-bottom: 12px;"
            :title="`现行文档数量已达上限（${activeRawCount} / ${maxRawDocs} 份）。无法直接新增独立文件，但仍可上传「替代已有旧版」的修订文件，或清理旧文件 / 在配置页调大上限。`"
          />

          <el-upload
            drag
            multiple
            :auto-upload="false"
            :file-list="pendingFiles"
            :on-change="onFileChange"
            :on-remove="onFileRemove"
            accept=".xlsx,.docx,.pdf,.pptx,.md,.txt"
          >
            <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
            <div class="el-upload__text">
              将非涉密法规文件拖拽至此，或 <em>点击选择文件</em>
            </div>
            <template #tip>
              <div class="el-upload__tip">
                支持 .xlsx（任意列结构台账）、.docx（Word 解读报告）、.pdf、.pptx、.md、.txt
                <template v-if="maxUploadBatch > 0 || maxUploadFileMb > 0">
                  · 限额：{{ maxUploadBatch > 0 ? `单次最多 ${maxUploadBatch} 份` : '单次不限' }} / {{ maxUploadFileMb > 0 ? `单文件 ≤ ${maxUploadFileMb} MB` : '体积不限' }}
                </template>
              </div>
            </template>
          </el-upload>

          <!-- Automatic Version Detection & 1-Click Supersede Confirmation Panel (Strictly gated behind confidentiality confirm!) -->
          <div v-if="pendingFiles.length > 0" class="version-detect-box" v-loading="detectingVersion">
            <div class="version-detect-head">
              <span>版本关系识别（自动检测是否替代已有旧版 · 避免新旧混查）</span>
              <span v-if="!confidentialConfirmed" class="version-gate-pill">待确认非涉密 · 0 字节外传</span>
              <span v-else-if="hasAutoRecommendedVersion" class="version-hit-pill">已自动识别疑似旧版</span>
            </div>
            <div v-if="!confidentialConfirmed" class="version-gate-hint">
              为严守涉密红线，当前待传文件仅留存在本机浏览器中（未向服务器发送任何文件内容）。请先勾选下方非涉密确认框，系统再自动识别历史旧版与重复文件。
            </div>
            <div v-for="det in versionDetections" v-else :key="det.filename" class="version-row">
              <div class="version-file-line">
                <strong class="version-fname" :title="det.filename">{{ det.filename }}</strong>
                <el-tag v-if="det.duplicate_of" size="small" type="info">内容完全一致（自动去重）</el-tag>
                <el-tag v-else-if="det.recommended_replace" size="small" type="warning">
                  疑似旧版：{{ det.recommended_replace.original_filename }}
                </el-tag>
              </div>

              <div v-if="det.duplicate_of" class="version-reason">
                与已有文件「{{ det.duplicate_of.original_filename }}」内容完全一致，上传将自动去重。
              </div>
              <template v-else>
                <div v-if="det.match_reason" class="version-reason">
                  匹配依据：{{ det.match_reason }}（替代旧版后旧原件保留审计，问答仅查最新版并自动生成变更摘要）
                </div>
                <div class="version-select-row">
                  <span style="font-size: 12px; color: #606266; flex-shrink: 0;">入库方式：</span>
                  <el-select
                    v-model="replaceSelections[det.filename]"
                    size="small"
                    filterable
                    style="flex: 1; max-width: 440px;"
                    placeholder="作为独立新资料（与现有文件并存）"
                  >
                    <el-option label="作为独立新资料（与现有文件同时生效）" value="" />
                    <el-option
                      v-for="cand in getReplaceOptionsFor(det)"
                      :key="cand.raw_path"
                      :label="`更新替代：${cand.original_filename} (v${cand.version_no || 1} · ${formatLocalDate(cand.ingested_at)})`"
                      :value="cand.raw_path"
                    />
                  </el-select>
                </div>
              </template>
            </div>
          </div>

          <div class="upload-confirm-bar">
            <el-checkbox
              v-model="confidentialConfirmed"
              :disabled="pendingFiles.length === 0"
            >
              <span class="confirm-label">我已确认待上传文件<strong>不含公司涉密或敏感隐私信息</strong></span>
            </el-checkbox>
            <el-button
              type="primary"
              :disabled="pendingFiles.length === 0 || !confidentialConfirmed || detectingVersion || isUploadBlockedByQuota"
              :loading="ingestLoading"
              @click="handleIngest"
            >
              开始上传并解析 ({{ pendingFiles.length }})
            </el-button>
          </div>
        </el-card>

        <el-card ref="rawTableCardRef" shadow="never">
          <template #header>
            <div class="flex-between">
              <span class="card-title">
                已上传文件列表 ({{ filteredRawList.length }}<span v-if="filteredRawList.length !== rawList.length"> / 共 {{ rawList.length }}</span>)
              </span>
              <el-button size="small" @click="loadRaw">刷新列表</el-button>
            </div>
          </template>

          <div class="table-filter-bar">
            <el-input
              v-model="rawSearchKeyword"
              size="small"
              clearable
              placeholder="按文件名快速搜索..."
              style="flex: 1; min-width: 160px;"
            />
            <el-select v-model="rawStatusFilter" size="small" style="width: 112px;">
              <el-option label="全部状态" value="all" />
              <el-option :label="`待生成 (${uncompiledCount})`" value="pending" />
              <el-option label="已生成百科" value="compiled" />
            </el-select>
            <el-select v-model="rawTypeFilter" size="small" style="width: 108px;">
              <el-option label="全部格式" value="all" />
              <el-option label="Excel" value="xlsx" />
              <el-option label="Word" value="docx" />
              <el-option label="PDF" value="pdf" />
              <el-option label="PPT" value="pptx" />
              <el-option label="文本 / MD" value="text" />
            </el-select>
            <el-checkbox
              v-if="supersededRawCount > 0 || showSuperseded"
              v-model="showSuperseded"
              size="small"
              @change="loadRaw"
            >
              显示历史版本 ({{ supersededRawCount }})
            </el-checkbox>
          </div>

          <el-table :data="pagedRawList" stripe size="small" empty-text="暂无符合条件的原始文件">
            <el-table-column prop="title" label="文件名称" min-width="180" show-overflow-tooltip>
              <template #default="{ row }">
                <span>{{ row.title }}</span>
                <el-tag
                  v-if="row.version_status === 'superseded'"
                  size="small"
                  type="info"
                  effect="plain"
                  style="margin-left: 6px;"
                >历史版 v{{ row.version_no || 1 }}</el-tag>
                <el-tag
                  v-else-if="(row.version_no || 1) > 1"
                  size="small"
                  type="primary"
                  effect="plain"
                  style="margin-left: 6px;"
                >v{{ row.version_no }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="file_type" label="格式" width="76">
              <template #default="{ row }">
                <el-tag size="small">{{ row.file_type }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="处理状态" width="96">
              <template #default="{ row }">
                <el-tag v-if="row.version_status === 'superseded'" type="info" size="small">
                  已归档
                </el-tag>
                <el-tag v-else :type="row.compiled ? 'success' : 'warning'" size="small">
                  {{ row.compiled ? '已生成百科' : '待生成' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="ingested_at" label="上传时间" width="150">
              <template #default="{ row }">
                {{ formatLocalMinute(row.ingested_at) }}
              </template>
            </el-table-column>
            <el-table-column label="操作" width="350" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="previewRaw(row.raw_path)">查看解析</el-button>
                <a
                  v-if="row.external_path"
                  :href="api.rawDownloadUrl(row.external_path)"
                  target="_blank"
                  style="margin: 0 6px; color: #409eff; font-size: 12px; text-decoration: none;"
                >下载原件</a>
                <template v-if="row.version_status !== 'superseded'">
                  <el-button
                    type="primary"
                    size="small"
                    :loading="planningPath === row.raw_path || compilingPath === row.raw_path"
                    @click="openPlanDialog(row)"
                  >
                    {{ row.compiled ? '规划重生成' : '生成百科' }}
                  </el-button>
                  <el-button
                    link
                    type="primary"
                    size="small"
                    :disabled="Boolean(planningPath || compilingPath)"
                    style="margin-left: 4px;"
                    title="跳过预览弹窗，按默认规则一键直出并生成审计报告"
                    @click="handleCompileDirect(row.raw_path)"
                  >
                    一键直出
                  </el-button>
                </template>
                <el-tag v-else size="small" type="info" style="margin: 0 4px;">历史留档</el-tag>
                <el-button
                  link
                  type="danger"
                  size="small"
                  style="margin-left: 4px;"
                  @click="handleDeleteRaw(row)"
                >
                  删除
                </el-button>
              </template>
            </el-table-column>
          </el-table>

          <div v-if="filteredRawList.length > pageSize" class="table-pager">
            <el-pagination
              v-model:current-page="currentPage"
              v-model:page-size="pageSize"
              :page-sizes="[15, 30, 50]"
              :total="filteredRawList.length"
              layout="total, sizes, prev, pager, next"
              small
              background
            />
          </div>
        </el-card>
      </el-col>

      <!-- Right: Latest Compile & Index Result Feed (Sticky so always visible) -->
      <el-col :xs="24" :lg="9">
        <div class="right-sticky-col">
        <el-card shadow="never" class="mb-16">
          <template #header>
            <span class="card-title">最近处理结果</span>
          </template>

          <el-alert
            v-if="compileError"
            type="error"
            :closable="true"
            :title="`生成失败：${compileError}`"
            style="margin-bottom: 12px;"
            @close="compileError = ''"
          />
          <div v-if="lastCompile" class="result-panel">
            <el-alert
              type="success"
              :closable="false"
              :title="`百科生成完成：${lastCompile.compile_summary}`"
              style="margin-bottom: 10px;"
            />
            <div v-if="lastCompile.audit_report" class="audit-mini-bar">
              <el-tag size="small" type="success" effect="plain">
                板块覆盖 {{ Math.round(lastCompile.audit_report.coverage_ratio * 100) }}%
              </el-tag>
              <el-tag
                size="small"
                :type="lastCompile.audit_report.unverified_anchor_total > 0 ? 'warning' : 'success'"
                effect="plain"
              >
                待核对锚点 {{ lastCompile.audit_report.unverified_anchor_total }}
              </el-tag>
              <el-tag
                v-if="lastCompile.audit_report.shrink_warnings.length > 0"
                size="small"
                type="danger"
                effect="plain"
              >
                缩水预警 {{ lastCompile.audit_report.shrink_warnings.length }} 篇
              </el-tag>
            </div>
            <div class="audit-mini-actions">
              <el-button size="small" type="primary" plain @click="auditDialogVisible = true">
                查看质量审计与 Diff
              </el-button>
              <el-button
                v-if="lastCompile.compile_id"
                size="small"
                type="danger"
                plain
                :loading="rollingBackId === lastCompile.compile_id"
                @click="handleRollback(lastCompile.compile_id)"
              >
                回滚本次编译
              </el-button>
            </div>
            <div style="font-size: 12px; color: #606266; margin: 10px 0 8px;">
              本次生成/更新的百科页面（{{ lastCompile.written_pages.length }} 篇）：
            </div>
            <div
              v-for="p in lastCompile.written_pages"
              :key="p.path"
              class="written-row"
              @click="$emit('open-wiki', p.path)"
            >
              <el-tag size="small" :type="p.action === 'created' ? 'success' : 'primary'">
                {{ p.action === 'created' ? '新建' : '更新' }}
              </el-tag>
              <el-tag size="small" type="info">{{ formatCategory(p.category) }}</el-tag>
              <span class="written-title">{{ p.title }}</span>
            </div>
            <div style="margin-top: 10px; font-size: 12px; color: #606266; line-height: 1.7;">
              <div>
                自动结构校验发现 <strong>{{ lastCompile.lint_issue_count }}</strong> 项问题（可至「法规百科与质检」查看）。
              </div>
              <div style="color: #409eff; margin-top: 2px;">
                ✓ 关键词与法条检索已自动生效；若全部文件已生成完毕，点击上方「{{ indexButtonLabel }}」可补齐语义检索。
              </div>
            </div>
          </div>
          <el-empty v-else description="点击左侧「生成百科」后，此处将展示 AI 自动提炼生成的来源摘要、法规主体、合规概念与实操指南" :image-size="68" />
        </el-card>

        <el-card shadow="never">
          <template #header>
            <div class="flex-between">
              <span class="card-title">搜索索引实时状态</span>
              <el-tag
                size="small"
                :type="needsVectorSync ? 'warning' : 'success'"
              >
                {{ needsVectorSync ? `待补齐 ${vectorPendingCount} 篇语义向量` : '全部已最新' }}
              </el-tag>
            </div>
          </template>
          <div style="font-size: 13px; line-height: 1.95; color: #303133;">
            <div>
              <strong>关键词与关联索引：</strong>
              {{ status?.bm25_indexed_count ?? 0 }} / {{ status?.wiki_count ?? 0 }} 篇（{{ status?.graph_edges ?? 0 }} 条关联，编译/修改后自动同步）
            </div>
            <div>
              <strong>语义向量索引：</strong>
              <template v-if="status?.embedding_configured">
                {{ status?.vector_indexed_count ?? 0 }} / {{ status?.wiki_count ?? 0 }} 篇
                <span v-if="vectorPendingCount > 0" style="color: #e6a23c;">
                  （{{ vectorPendingCount }} 篇新增或改动待补齐）
                </span>
                <span v-else-if="(status?.wiki_count ?? 0) > 0" style="color: #67c23a;">
                  （已全部同步，无需重复刷新）
                </span>
              </template>
              <span v-else style="color: #909399;">未配置向量密钥（当前使用关键词 + 关联检索）</span>
            </div>
            <div v-if="lastIndex?.vector_note" style="color: #606266; font-size: 12px;">
              最近一次全量刷新：{{ lastIndex.vector_note }}（{{ formatLocalMinute(lastIndex.built_at) }}）
            </div>
            <div v-else-if="status?.vector_built_at" style="color: #909399; font-size: 12px;">
              语义向量最近同步时间：{{ formatLocalMinute(status.vector_built_at) }}
            </div>
          </div>
        </el-card>
        </div>
      </el-col>
    </el-row>

    <!-- Preview Raw Markdown Drawer -->
    <el-drawer
      v-model="rawDrawerVisible"
      :title="`解析内容预览：${rawDrawerPath}`"
      :size="rawDrawerWide ? 'min(1200px, 95vw)' : 'min(860px, 92vw)'"
    >
      <div style="margin-bottom: 10px; display: flex; justify-content: flex-end;">
        <el-button size="small" plain @click="rawDrawerWide = !rawDrawerWide">
          {{ rawDrawerWide ? '还原宽度' : '↔ 宽屏阅读' }}
        </el-button>
      </div>
      <div class="markdown-body" v-html="renderWikiMarkdown(rawDrawerContent)" />
    </el-drawer>

    <!-- White-box Compile Plan Preview & Edit Dialog -->
    <el-dialog
      v-model="planDialogVisible"
      title="百科生成规划预览与微调（白盒审阅）"
      width="960px"
      top="5vh"
      :close-on-click-modal="false"
    >
      <div
        class="plan-dialog-body"
        v-loading="planLoading"
        element-loading-text="正在分析文档结构与既有百科，生成白盒规划..."
        element-loading-background="rgba(255, 255, 255, 0.92)"
      >
        <div v-if="!planData && !planLoading" class="plan-empty-holder">
          暂无规划数据
        </div>
        <template v-else-if="planData">
          <div class="plan-meta-strip">
            <div class="plan-meta-top">
              <span class="plan-meta-file"><strong>待编译文件：</strong>{{ planData.original_filename }}</span>
              <el-tag size="small" type="info">
                {{ planData.outline_info.total_chars.toLocaleString() }} 字 · {{ planData.outline_info.total_sections }} 个主要板块
              </el-tag>
              <el-tag
                v-if="planData.outline_info.truncated"
                size="small"
                type="warning"
              >
                超长文档：写页将按每页主题自动定向抽取对应板块
              </el-tag>
              <el-tag
                v-if="planData.supersedes"
                size="small"
                type="primary"
              >
                修订模式 v{{ planData.version_no }}（替代 {{ planData.superseded_filename }}）
              </el-tag>
            </div>
            <div class="plan-meta-summary">
              <strong>AI 规划摘要：</strong>{{ planData.compile_summary }}
            </div>
          </div>

          <div class="plan-instruction-bar">
            <el-input
              v-model="planCustomInstruction"
              size="small"
              clearable
              placeholder="可选：补充本次提取重点提示（如：重点提炼 2026-2030 里程碑与研发部门义务），填完可点右侧重新规划"
            />
            <el-button
              size="small"
              :loading="planLoading"
              @click="reloadCompilePlan"
            >
              按提示重新规划
            </el-button>
          </div>

          <div class="flex-between" style="margin-bottom: 8px;">
            <span style="font-size: 13px; font-weight: 600; color: #1e293b;">
              拟写入百科页面清单（共 {{ editablePlanPages.length }} 篇，可直接增删、改名或指定合并目标）
            </span>
            <el-button size="small" type="primary" plain @click="addCustomPlanRow">
              + 新增自定义页面
            </el-button>
          </div>

          <div class="plan-rows-wrap">
            <div v-for="(item, idx) in editablePlanPages" :key="idx" class="plan-row-card">
              <div class="plan-row-top">
                <el-tag
                  size="small"
                  :type="item.merge_target_path ? 'warning' : 'success'"
                  effect="dark"
                >
                  {{ item.merge_target_path ? '合并更新既有页' : '新建独立页' }}
                </el-tag>
                <el-tag
                  v-if="item.match_mode === 'normalized' || item.match_mode === 'alias'"
                  size="small"
                  type="primary"
                  effect="plain"
                >
                  已自动防重归并
                </el-tag>
                <el-tag
                  v-else-if="item.match_mode === 'auto_guard'"
                  size="small"
                  type="info"
                  effect="plain"
                >
                  系统保底摘要锚点
                </el-tag>
                <el-select v-model="item.category" size="small" style="width: 132px;" :disabled="Boolean(item.merge_target_path)">
                  <el-option label="来源摘要" value="summaries" />
                  <el-option label="法规/主体" value="entities" />
                  <el-option label="核心概念" value="concepts" />
                  <el-option label="对比分析" value="comparisons" />
                  <el-option label="综合指南" value="syntheses" />
                </el-select>
                <el-input
                  v-model="item.title"
                  size="small"
                  placeholder="页面标准中文标题"
                  style="flex: 1; min-width: 220px;"
                  :disabled="Boolean(item.merge_target_path)"
                />
                <el-button
                  link
                  type="danger"
                  size="small"
                  :disabled="editablePlanPages.length <= 1"
                  @click="removePlanRow(idx)"
                >
                  移除
                </el-button>
              </div>
              <div class="plan-row-mid">
                <span class="plan-field-label">写入方式：</span>
                <el-select
                  v-model="item.merge_target_path"
                  size="small"
                  filterable
                  clearable
                  placeholder="作为全新页面创建"
                  style="flex: 1; min-width: 240px;"
                  @change="onMergeTargetChange(item)"
                >
                  <el-option label="作为全新独立页面创建" value="" />
                  <el-option
                    v-for="opt in planData.existing_wiki_options"
                    :key="opt.path"
                    :label="`合并更新：[${formatCategory(opt.category)}] ${opt.title}（现有 ${opt.char_count} 字）`"
                    :value="opt.path"
                  />
                </el-select>
                <span class="plan-field-label">口语别名：</span>
                <el-input
                  :model-value="item.aliases.join('、')"
                  size="small"
                  placeholder="英文简称、中文俗称（顿号或逗号分隔）"
                  style="flex: 1; min-width: 200px;"
                  @update:model-value="(v: string) => onAliasesInput(item, v)"
                />
              </div>
              <div class="plan-row-bot">
                <span class="plan-field-label">提取要点：</span>
                <el-input
                  v-model="item.focus"
                  size="small"
                  placeholder="说明本页重点提炼哪些条款、时间节点或合规义务"
                  style="flex: 1;"
                />
              </div>
            </div>
          </div>
        </template>
      </div>
      <template #footer>
        <div class="flex-between">
          <span style="font-size: 12px; color: #64748b;">
            写盘前系统会自动备份既有页面快照，若效果不理想可随时一键回滚。
          </span>
          <div>
            <el-button @click="planDialogVisible = false">取消</el-button>
            <el-button
              type="primary"
              :disabled="!planData || editablePlanPages.length === 0 || planLoading"
              :loading="Boolean(compilingPath)"
              @click="confirmCompileFromPlan"
            >
              确认并生成百科 ({{ editablePlanPages.length }} 篇)
            </el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- Post-Compile Quality Audit & Unified Diff Dialog -->
    <el-dialog
      v-model="auditDialogVisible"
      title="百科生成质量与覆盖审计报告"
      width="920px"
      top="5vh"
    >
      <template v-if="lastCompile && lastCompile.audit_report">
        <div class="audit-kpi-grid">
          <div class="audit-kpi-card">
            <div class="audit-kpi-label">成功写入页面</div>
            <div class="audit-kpi-val is-ok">{{ lastCompile.written_pages.length }} 篇</div>
            <div class="audit-kpi-sub">
              失败 {{ lastCompile.audit_report.failed_pages.length }} 篇 · 结构问题 {{ lastCompile.lint_issue_count }} 项
            </div>
          </div>
          <div class="audit-kpi-card">
            <div class="audit-kpi-label">原件板块覆盖率</div>
            <div class="audit-kpi-val" :class="lastCompile.audit_report.coverage_ratio >= 0.7 ? 'is-ok' : 'is-warn'">
              {{ Math.round(lastCompile.audit_report.coverage_ratio * 100) }}%
            </div>
            <div class="audit-kpi-sub">
              已覆盖 {{ lastCompile.audit_report.covered_sections.length }} / {{ lastCompile.audit_report.total_sections }} 个板块
            </div>
          </div>
          <div class="audit-kpi-card">
            <div class="audit-kpi-label">待核对事实锚点</div>
            <div class="audit-kpi-val" :class="lastCompile.audit_report.unverified_anchor_total > 0 ? 'is-warn' : 'is-ok'">
              {{ lastCompile.audit_report.unverified_anchor_total }} 项
            </div>
            <div class="audit-kpi-sub">核验文号 / 条款 / 年份 / 百分比</div>
          </div>
          <div class="audit-kpi-card">
            <div class="audit-kpi-label">正文缩水预警</div>
            <div class="audit-kpi-val" :class="lastCompile.audit_report.shrink_warnings.length > 0 ? 'is-danger' : 'is-ok'">
              {{ lastCompile.audit_report.shrink_warnings.length }} 篇
            </div>
            <div class="audit-kpi-sub">增量更新防误删既有内容</div>
          </div>
        </div>

        <el-alert
          v-if="lastCompile.audit_report.shrink_warnings.length > 0"
          type="error"
          :closable="false"
          style="margin-bottom: 12px;"
          title="检测到增量更新页面正文明显缩水，请务必点击下方「查看 Diff」核对或一键回滚"
        >
          <div v-for="sw in lastCompile.audit_report.shrink_warnings" :key="sw.path" style="font-size: 12px; margin-top: 4px;">
            • <strong>{{ sw.title }}</strong>：{{ sw.message }}
          </div>
        </el-alert>

        <el-alert
          v-if="lastCompile.audit_report.unverified_anchors.length > 0"
          type="warning"
          :closable="false"
          style="margin-bottom: 12px;"
          title="以下事实锚点（文号/条款/年份/百分比）未在当前原件直接字面匹配到，建议人工快速核对（也可能是合理换算或概括）"
        >
          <div v-for="ua in lastCompile.audit_report.unverified_anchors" :key="ua.path" style="font-size: 12px; margin-top: 4px;">
            • <strong>{{ ua.title }}</strong>：
            <el-tag
              v-for="(it, i) in ua.items"
              :key="i"
              size="small"
              type="warning"
              effect="plain"
              style="margin-right: 4px;"
            >
              {{ formatAnchorKind(it.kind) }}: {{ it.value }}
            </el-tag>
          </div>
        </el-alert>

        <el-alert
          v-if="lastCompile.audit_report.failed_pages.length > 0"
          type="warning"
          :closable="false"
          style="margin-bottom: 12px;"
          title="以下单页在自动重试后仍生成失败（其余成功页面已正常保存，未受影响）"
        >
          <div v-for="fp in lastCompile.audit_report.failed_pages" :key="fp.title" style="font-size: 12px; margin-top: 4px;">
            • <strong>{{ fp.title }}</strong>：{{ fp.error }}
          </div>
        </el-alert>

        <div v-if="lastCompile.audit_report.total_sections > 0" class="audit-section-box">
          <div class="audit-section-title">原件主要板块覆盖明细（未直接写进百科的长尾明细仍完整保留在原始文件库供精准下钻查询）</div>
          <div class="audit-tag-wrap">
            <el-tag
              v-for="s in lastCompile.audit_report.covered_sections"
              :key="'c-' + s"
              size="small"
              type="success"
              effect="plain"
            >✓ {{ s }}</el-tag>
            <el-tag
              v-for="s in lastCompile.audit_report.uncovered_sections"
              :key="'u-' + s"
              size="small"
              type="info"
              effect="plain"
            >仅留存原件：{{ s }}</el-tag>
          </div>
        </div>

        <el-table :data="lastCompile.audit_report.page_audits" size="small" border style="margin-top: 12px;">
          <el-table-column prop="title" label="百科页面" min-width="200" />
          <el-table-column label="分类" width="96">
            <template #default="{ row }">
              <el-tag size="small" type="info">{{ formatCategory(row.category) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="动作" width="76">
            <template #default="{ row }">
              <el-tag size="small" :type="row.action === 'created' ? 'success' : 'primary'">
                {{ row.action === 'created' ? '新建' : '更新' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="字数变化" width="150">
            <template #default="{ row }">
              <span v-if="row.action === 'created'">{{ row.new_chars }} 字</span>
              <span v-else :style="row.shrink_warning ? 'color:#dc2626;font-weight:600;' : ''">
                {{ row.old_chars }} → {{ row.new_chars }} 字
              </span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="190">
            <template #default="{ row }">
              <el-button
                v-if="row.diff && row.diff.lines.length > 0"
                link
                type="warning"
                size="small"
                @click="expandedDiffPath = expandedDiffPath === row.path ? '' : row.path"
              >
                {{ expandedDiffPath === row.path ? '收起 Diff' : `查看 Diff (+${row.diff.added_lines}/-${row.diff.removed_lines})` }}
              </el-button>
              <el-button link type="primary" size="small" @click="jumpToWikiFromAudit(row.path)">
                打开百科
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div v-if="activeDiffAudit && activeDiffAudit.diff" class="diff-viewer-box">
          <div class="diff-viewer-head">
            <span>变更对比：<strong>{{ activeDiffAudit.title }}</strong>（+{{ activeDiffAudit.diff.added_lines }} / -{{ activeDiffAudit.diff.removed_lines }} 行）</span>
            <el-button link size="small" @click="expandedDiffPath = ''">关闭对比</el-button>
          </div>
          <div class="diff-lines">
            <div
              v-for="(ln, i) in activeDiffAudit.diff.lines"
              :key="i"
              class="diff-line"
              :class="`diff-${ln.kind}`"
            >{{ ln.text }}</div>
          </div>
        </div>
      </template>
      <template #footer>
        <div class="flex-between">
          <span style="font-size: 12px; color: #64748b;">
            快照编号：{{ lastCompile?.compile_id || '-' }}
          </span>
          <div>
            <el-button
              v-if="lastCompile?.compile_id"
              type="danger"
              plain
              :loading="rollingBackId === lastCompile.compile_id"
              @click="handleRollback(lastCompile.compile_id)"
            >
              不满意？一键回滚本次编译
            </el-button>
            <el-button type="primary" @click="auditDialogVisible = false">确认并关闭</el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- Compile Snapshot Rollback History Dialog -->
    <el-dialog v-model="snapshotsDialogVisible" title="历史编译快照与一键回滚（保留最近 20 次）" width="800px">
      <el-table v-loading="snapshotsLoading" :data="compileSnapshots" size="small" empty-text="暂无可回滚的编译快照">
        <el-table-column prop="created_at" label="编译时间" width="160">
          <template #default="{ row }">
            {{ formatLocalDateTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column prop="original_filename" label="源文档" min-width="170" show-overflow-tooltip />
        <el-table-column label="改动页数" width="120">
          <template #default="{ row }">
            新建 {{ row.created_count }} / 更新 {{ row.updated_count }}
          </template>
        </el-table-column>
        <el-table-column label="状态" width="96">
          <template #default="{ row }">
            <el-tag size="small" :type="row.rolled_back ? 'info' : 'success'">
              {{ row.rolled_back ? '已回滚' : '可回滚' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <el-button
              v-if="!row.rolled_back"
              link
              type="danger"
              size="small"
              :loading="rollingBackId === row.compile_id"
              @click="handleRollback(row.compile_id)"
            >
              一键回滚
            </el-button>
            <span v-else style="font-size: 12px; color: #94a3b8;">已撤销</span>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>

    <!-- Compile Rules White-box Explanation Drawer -->
    <el-drawer v-model="rulesDrawerVisible" title="AI 百科生成规则与质量保障说明" size="500px">
      <div class="rules-drawer-body">
        <h4>一、一份文档如何拆解为 5 类标准百科？</h4>
        <ul>
          <li><strong>来源摘要（summaries）</strong>：每份原件<strong>系统强制保底 1 篇</strong>，作为原始文件与百科之间的溯源锚点。</li>
          <li><strong>法规/主体（entities）</strong>：具体某部法规（如欧盟 PPWR）、监管机构、内部部门或具体整改案例。</li>
          <li><strong>核心概念（concepts）</strong>：抽象合规义务、业务红线与高频口语场景（重点沉淀中英文别名以提升大白话搜索命中率）。</li>
          <li><strong>对比分析（comparisons）</strong>：新旧条款对比或多部关联法规的适用边界对比。</li>
          <li><strong>综合指南（syntheses）</strong>：跨多份材料提炼的实操清单与业务问答沉淀。</li>
        </ul>

        <h4>二、系统如何保障正确性与完整性？（4 道零成本护栏）</h4>
        <ol>
          <li><strong>事前白盒规划预览</strong>：点击「生成百科」默认先出目录规划，可先检查哪些新建、哪些合并到老页，并可补充「提取重点提示」。</li>
          <li><strong>防盲截断与防重复建页</strong>：规划期用本地相关度初筛 Top 35 既有百科并自动做标题/别名防重归并；超长文档写页时按每页主题定向抽取对应 Sheet/章节，不再全篇共用同一份截断头部。</li>
          <li><strong>事后零 Token 事实审计</strong>：自动核验生成正文中的法规文号、条款号、年份与百分比是否在原件出现；增量更新若正文缩水超 40% 自动标红预警，并提供红绿行级 Diff 对比。</li>
          <li><strong>自动快照与一键回滚</strong>：每次覆盖既有页前自动留档快照至 <code>.snapshots/</code>，不满意随时一键复原。</li>
        </ol>

        <h4>三、百科漏掉长尾明细怎么办？</h4>
        <p style="font-size: 13px; color: #475569; line-height: 1.7;">
          百科层负责“口语理解与全局归纳”，而原始文件（Layer 1）始终完整保留。员工查询具体条款编号（如 <code>Art.12</code>）或具体表格明细行时，检索引擎会沿百科来源<strong>实时下钻到原始 Excel 表格行和 PDF 具体页码</strong>，确保双层互补零遗漏。
        </p>

        <div style="margin-top: 18px;">
          <el-button type="primary" plain @click="openSchemaFile">
            查看 / 微调编译契约规范 (SCHEMA.md)
          </el-button>
        </div>
      </div>
    </el-drawer>

    <!-- Knowledge Base Scope & Changelog Curation Drawer -->
    <ChangelogManagerDrawer v-model="changelogDrawerVisible" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadFile } from 'element-plus'
import ChangelogManagerDrawer from '../components/ChangelogManagerDrawer.vue'
import { formatLocalDate, formatLocalDateTime, formatLocalMinute } from '../utils/time'
import {
  api,
  type CompilePlanResult,
  type CompileResult,
  type CompileSnapshotItem,
  type PlannedPageItem,
  type RawItem,
  type StatusInfo,
  type VersionDetectionItem,
} from '../api'
import { formatCategory } from '../utils/labels'
import { renderWikiMarkdown } from '../utils/markdown'

const props = defineProps<{ status: StatusInfo | null }>()
const emit = defineEmits<{
  (e: 'refresh-status'): void
  (e: 'open-wiki', path: string): void
}>()

const rawList = ref<RawItem[]>([])
const showSuperseded = ref(false)
const rawTableCardRef = ref<any>(null)
const rawSearchKeyword = ref('')
const rawStatusFilter = ref<'all' | 'pending' | 'compiled'>('all')
const rawTypeFilter = ref('all')
const currentPage = ref(1)
const pageSize = ref(15)

const pendingFiles = ref<UploadFile[]>([])
const detectingVersion = ref(false)
const versionDetections = ref<VersionDetectionItem[]>([])
const replaceSelections = ref<Record<string, string>>({})
const confidentialConfirmed = ref(false)
const initLoading = ref(false)
const ingestLoading = ref(false)
const indexLoading = ref(false)
const planningPath = ref<string | null>(null)
const compilingPath = ref<string | null>(null)
const lastCompile = ref<CompileResult | null>(null)
const compileError = ref('')
const lastIndex = ref<any>(null)

const planDialogVisible = ref(false)
const planLoading = ref(false)
const planTargetRawPath = ref('')
const planCustomInstruction = ref('')
const planData = ref<CompilePlanResult | null>(null)
const editablePlanPages = ref<PlannedPageItem[]>([])

const auditDialogVisible = ref(false)
const expandedDiffPath = ref('')

const snapshotsDialogVisible = ref(false)
const snapshotsLoading = ref(false)
const compileSnapshots = ref<CompileSnapshotItem[]>([])
const rollingBackId = ref<string | null>(null)

const rulesDrawerVisible = ref(false)
const changelogDrawerVisible = ref(false)

const activeDiffAudit = computed(() => {
  if (!expandedDiffPath.value || !lastCompile.value?.audit_report) return null
  return lastCompile.value.audit_report.page_audits.find((p) => p.path === expandedDiffPath.value) || null
})

const rawDrawerVisible = ref(false)
const rawDrawerWide = ref(false)
const rawDrawerPath = ref('')
const rawDrawerContent = ref('')

const filteredRawList = computed(() => {
  const kw = rawSearchKeyword.value.trim().toLowerCase()
  return rawList.value.filter((r) => {
    if (rawStatusFilter.value === 'pending' && r.compiled) return false
    if (rawStatusFilter.value === 'compiled' && !r.compiled) return false
    if (rawTypeFilter.value !== 'all') {
      if (rawTypeFilter.value === 'text') {
        if (!['md', 'txt'].includes(r.file_type)) return false
      } else if (r.file_type !== rawTypeFilter.value) {
        return false
      }
    }
    if (kw) {
      const hay = `${r.title} ${r.original_filename} ${r.raw_path}`.toLowerCase()
      if (!hay.includes(kw)) return false
    }
    return true
  })
})

const pagedRawList = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value
  return filteredRawList.value.slice(start, start + pageSize.value)
})

watch([rawSearchKeyword, rawStatusFilter, rawTypeFilter], () => {
  currentPage.value = 1
})

watch(filteredRawList, (list) => {
  const maxPage = Math.max(1, Math.ceil(list.length / pageSize.value))
  if (currentPage.value > maxPage) {
    currentPage.value = maxPage
  }
})

const activeRawList = computed(() => rawList.value.filter((r) => r.version_status !== 'superseded'))
const activeRawCount = computed(() => props.status?.raw_count ?? activeRawList.value.length)
const supersededRawCount = computed(() => props.status?.superseded_raw_count ?? 0)
const uncompiledCount = computed(() => activeRawList.value.filter((r) => !r.compiled).length)
const wikiCount = computed(() => props.status?.wiki_count ?? 0)
const maxRawDocs = computed(() => props.status?.max_raw_docs ?? 200)
const maxUploadBatch = computed(() => props.status?.max_upload_batch ?? 20)
const maxUploadFileMb = computed(() => props.status?.max_upload_file_mb ?? 50)
const isQuotaFull = computed(() => maxRawDocs.value > 0 && activeRawCount.value >= maxRawDocs.value)
const hasAutoRecommendedVersion = computed(() =>
  versionDetections.value.some((d) => Boolean(d.recommended_replace))
)
const isUploadBlockedByQuota = computed(() => {
  if (!isQuotaFull.value) return false
  if (pendingFiles.value.length === 0) return true
  // 若待传文件全部是“替代已有现行旧版”或“重复文件”，净增量为 0，允许继续更新！
  return pendingFiles.value.some((pf) => {
    const fname = pf.name
    const det = versionDetections.value.find((d) => d.filename === fname)
    if (det?.duplicate_of) return false
    return !replaceSelections.value[fname]
  })
})
const quotaTagType = computed(() => {
  if (maxRawDocs.value <= 0) return 'info'
  const ratio = activeRawCount.value / maxRawDocs.value
  if (ratio >= 1) return 'danger'
  if (ratio >= 0.8) return 'warning'
  return 'success'
})

const vectorPendingCount = computed(() => {
  if (!props.status?.embedding_configured || wikiCount.value === 0) return 0
  return props.status?.vector_pending_count ?? 0
})
const needsBm25Sync = computed(() => wikiCount.value > 0 && (props.status?.bm25_indexed_count ?? 0) < wikiCount.value)
const needsVectorSync = computed(() => vectorPendingCount.value > 0 || needsBm25Sync.value)

const step3Description = computed(() => {
  if (uncompiledCount.value > 0) {
    return `还有 ${uncompiledCount.value} 份文件待生成（已有 ${wikiCount.value} 篇百科）`
  }
  return wikiCount.value > 0 ? `已全部生成（共 ${wikiCount.value} 篇百科）` : '等待上传后生成百科'
})

const step4Description = computed(() => {
  if (wikiCount.value === 0) return '生成百科后自动同步'
  if (vectorPendingCount.value > 0) {
    return `关键词已就绪 · 还有 ${vectorPendingCount.value} 篇待补语义向量`
  }
  if (needsBm25Sync.value) {
    return '请点击上方按钮刷新搜索索引'
  }
  return `已全部同步（${props.status?.graph_edges ?? 0} 条关联，可直接搜索）`
})

const pipelineSteps = computed(() => {
  const hasRaw = rawList.value.length > 0
  const s2State = hasRaw ? 'done' : 'pending'
  const s3State = !hasRaw && wikiCount.value === 0
    ? 'wait'
    : uncompiledCount.value > 0
      ? 'pending'
      : wikiCount.value > 0
        ? 'done'
        : 'pending'
  const s4State = wikiCount.value === 0
    ? 'wait'
    : needsVectorSync.value
      ? 'pending'
      : 'done'

  return [
    {
      step: 1,
      title: '知识库就绪',
      state: 'done',
      badge: '正常',
      desc: '存储目录与整理规范正常',
    },
    {
      step: 2,
      title: '上传原始资料',
      state: s2State,
      badge: hasRaw ? `${rawList.value.length} 份` : '待上传',
      desc: hasRaw ? `已收录 ${rawList.value.length} 份文件` : '请先在下方上传法规文件',
    },
    {
      step: 3,
      title: 'AI 生成百科',
      state: s3State,
      badge: uncompiledCount.value > 0 ? `待处理 · ${uncompiledCount.value} 份` : wikiCount.value > 0 ? '已完成' : '',
      desc: step3Description.value,
    },
    {
      step: 4,
      title: '同步搜索索引',
      state: s4State,
      badge: vectorPendingCount.value > 0 ? `待补齐 · ${vectorPendingCount.value} 篇` : needsBm25Sync.value ? '待刷新' : wikiCount.value > 0 ? '已最新' : '',
      desc: step4Description.value,
    },
  ]
})

const indexButtonLabel = computed(() => {
  if (vectorPendingCount.value > 0) return `补齐语义索引 (${vectorPendingCount.value} 篇待更新)`
  if (needsBm25Sync.value) return '刷新搜索索引'
  return '刷新搜索索引（已最新）'
})

function focusPendingFiles() {
  rawStatusFilter.value = 'pending'
  rawSearchKeyword.value = ''
  rawTypeFilter.value = 'all'
  currentPage.value = 1
  const el = rawTableCardRef.value?.$el as HTMLElement | undefined
  el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

async function loadRaw() {
  rawList.value = await api.listRaw(showSuperseded.value)
}

function getReplaceOptionsFor(det: VersionDetectionItem) {
  // 合并自动识别候选 + 同格式所有现行文件（供极端改名时手动选择）
  const seen = new Set<string>()
  const out: Array<{ raw_path: string; original_filename: string; version_no?: number; ingested_at: string }> = []
  for (const c of det.candidates || []) {
    if (!seen.has(c.raw_path)) {
      seen.add(c.raw_path)
      out.push(c)
    }
  }
  for (const r of activeRawList.value) {
    if (r.file_type === det.file_type && !seen.has(r.raw_path)) {
      seen.add(r.raw_path)
      out.push(r)
    }
  }
  return out
}

let detectSeq = 0

async function runVersionDetection(list: UploadFile[]) {
  const files = list.map((f) => f.raw).filter(Boolean) as File[]
  if (!files.length || !confidentialConfirmed.value) {
    versionDetections.value = []
    replaceSelections.value = {}
    detectingVersion.value = false
    return
  }
  const seq = ++detectSeq
  detectingVersion.value = true
  try {
    const dets = await api.detectRawVersion(files)
    if (seq !== detectSeq || !confidentialConfirmed.value) return
    versionDetections.value = dets
    const nextSel: Record<string, string> = {}
    for (const d of dets) {
      if (Object.prototype.hasOwnProperty.call(replaceSelections.value, d.filename)) {
        nextSel[d.filename] = replaceSelections.value[d.filename]
      } else {
        // 自动识别到疑似旧版时默认预选替代，1 秒确认即可
        nextSel[d.filename] = d.recommended_replace ? d.recommended_replace.raw_path : ''
      }
    }
    replaceSelections.value = nextSel
  } catch {
    if (seq !== detectSeq || !confidentialConfirmed.value) return
    versionDetections.value = files.map((f) => ({
      filename: f.name,
      file_type: (f.name.split('.').pop() || '').toLowerCase(),
      duplicate_of: null,
      recommended_replace: null,
      candidates: [],
      match_reason: '',
    }))
  } finally {
    if (seq === detectSeq) {
      detectingVersion.value = false
    }
  }
}

watch(confidentialConfirmed, (checked) => {
  if (checked && pendingFiles.value.length > 0) {
    runVersionDetection(pendingFiles.value)
  } else {
    detectSeq++
    detectingVersion.value = false
    versionDetections.value = []
    replaceSelections.value = {}
  }
})

function onFileChange(_file: UploadFile, list: UploadFile[]) {
  pendingFiles.value = list
  // P1-2: 选文件/换文件必须先重置非涉密确认，确认前严禁向后端传输任何文件内容（0 传输）
  confidentialConfirmed.value = false
  detectSeq++
  detectingVersion.value = false
  versionDetections.value = []
  replaceSelections.value = {}
}

function onFileRemove(_file: UploadFile, list: UploadFile[]) {
  pendingFiles.value = list
  confidentialConfirmed.value = false
  detectSeq++
  detectingVersion.value = false
  versionDetections.value = []
  replaceSelections.value = {}
}

async function handleInit() {
  initLoading.value = true
  try {
    const res = await api.initVault(false)
    ElMessage.success(`知识库环境检查就绪（新建 ${res.created.length} 项）`)
    emit('refresh-status')
  } finally {
    initLoading.value = false
  }
}

async function handleIngest() {
  const files = pendingFiles.value.map((f) => f.raw).filter(Boolean) as File[]
  if (!files.length) return
  ingestLoading.value = true
  try {
    const activeReplaceMap: Record<string, string> = {}
    for (const f of files) {
      const target = (replaceSelections.value[f.name] || '').trim()
      if (target) activeReplaceMap[f.name] = target
    }
    const res = await api.ingestFiles(files, activeReplaceMap)
    const okItems = res.results.filter((x: any) => x.ok)
    const replacedCount = okItems.filter((x: any) => x.superseded_old_path).length
    const failItems = res.results.filter((x: any) => !x.ok)
    if (okItems.length > 0) {
      const extra = replacedCount > 0 ? `（其中 ${replacedCount} 份已替代归档旧版本，请点击「生成百科」更新变更记录）` : ''
      ElMessage.success(`成功上传并解析 ${okItems.length} 份原始资料${extra}`)
    }
    failItems.forEach((f: any) => ElMessage.error(`${f.filename}: ${f.error}`))
    pendingFiles.value = []
    versionDetections.value = []
    replaceSelections.value = {}
    confidentialConfirmed.value = false
    await loadRaw()
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err.message || '上传解析失败')
  } finally {
    ingestLoading.value = false
  }
}

async function openPlanDialog(row: RawItem) {
  planTargetRawPath.value = row.raw_path
  planCustomInstruction.value = ''
  planData.value = null
  editablePlanPages.value = []
  planDialogVisible.value = true
  await fetchCompilePlan(row.raw_path, '')
}

async function fetchCompilePlan(rawPath: string, instruction: string) {
  planningPath.value = rawPath
  planLoading.value = true
  compileError.value = ''
  try {
    const res = await api.planCompile(rawPath, instruction)
    planData.value = res
    editablePlanPages.value = res.planned_pages.map((p) => ({
      ...p,
      aliases: [...(p.aliases || [])],
      merge_target_path: p.merge_target_path || '',
    }))
  } catch (err: any) {
    const msg = err?.response?.data?.detail || err.message || '生成编译规划失败，请检查模型配置'
    compileError.value = msg
    ElMessage.error(msg)
    if (!planData.value) {
      planDialogVisible.value = false
    }
  } finally {
    planLoading.value = false
    planningPath.value = null
  }
}

async function reloadCompilePlan() {
  if (!planTargetRawPath.value) return
  await fetchCompilePlan(planTargetRawPath.value, planCustomInstruction.value)
}

function addCustomPlanRow() {
  editablePlanPages.value.push({
    category: 'concepts',
    filename: '',
    title: '',
    subtype: null,
    aliases: [],
    status: 'active',
    contested: false,
    focus: '提炼本文档中与该主题相关的核心合规义务与时间节点',
    merge_target_path: '',
    planned_action: 'create',
    match_mode: 'manual',
  })
}

function removePlanRow(idx: number) {
  if (editablePlanPages.value.length <= 1) return
  editablePlanPages.value.splice(idx, 1)
}

function onMergeTargetChange(item: PlannedPageItem) {
  if (!item.merge_target_path) {
    item.planned_action = 'create'
    item.match_mode = 'manual'
    return
  }
  const opt = planData.value?.existing_wiki_options.find((o) => o.path === item.merge_target_path)
  if (opt) {
    item.title = opt.title
    item.category = opt.category
    item.planned_action = 'update'
    item.match_mode = 'manual'
  }
}

function onAliasesInput(item: PlannedPageItem, rawVal: string) {
  item.aliases = rawVal
    .split(/[,，、;；]/)
    .map((s) => s.trim())
    .filter(Boolean)
}

async function confirmCompileFromPlan() {
  if (!planTargetRawPath.value) return
  const cleaned = editablePlanPages.value
    .map((p) => ({ ...p, title: p.title.trim() }))
    .filter((p) => p.title.length > 0)
  if (cleaned.length === 0) {
    ElMessage.warning('请至少保留 1 篇已填写标题的规划页面')
    return
  }
  compilingPath.value = planTargetRawPath.value
  compileError.value = ''
  try {
    const res = await api.compileSource(planTargetRawPath.value, {
      planned_pages: cleaned,
      custom_instruction: planCustomInstruction.value.trim() || undefined,
      compile_summary: planData.value?.compile_summary,
    })
    lastCompile.value = res
    expandedDiffPath.value = ''
    planDialogVisible.value = false
    auditDialogVisible.value = true
    ElMessage.success(`百科生成完成，共写入 ${res.written_pages.length} 篇法规百科`)
    await loadRaw()
    emit('refresh-status')
  } catch (err: any) {
    const msg = err?.response?.data?.detail || err.message || '百科生成失败，请检查模型接口配置'
    compileError.value = msg
    ElMessage.error(msg)
  } finally {
    compilingPath.value = null
  }
}

async function handleCompileDirect(rawPath: string) {
  compilingPath.value = rawPath
  compileError.value = ''
  try {
    const res = await api.compileSource(rawPath)
    lastCompile.value = res
    expandedDiffPath.value = ''
    auditDialogVisible.value = true
    ElMessage.success(`百科一键生成完成，共写入 ${res.written_pages.length} 篇法规百科`)
    await loadRaw()
    emit('refresh-status')
  } catch (err: any) {
    const msg = err?.response?.data?.detail || err.message || '百科生成失败，请检查模型接口配置'
    compileError.value = msg
    ElMessage.error(msg)
  } finally {
    compilingPath.value = null
  }
}

async function openSnapshotsDialog() {
  snapshotsDialogVisible.value = true
  snapshotsLoading.value = true
  try {
    compileSnapshots.value = await api.listCompileSnapshots()
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '获取编译快照失败')
  } finally {
    snapshotsLoading.value = false
  }
}

async function handleRollback(compileId: string) {
  try {
    await ElMessageBox.confirm(
      `确认回滚编译快照 ${compileId} 吗？\n系统将自动还原被覆盖的老页面正文、删除该次新建页面，并同步恢复目录与检索索引。`,
      '回滚编译确认',
      {
        confirmButtonText: '确认回滚',
        cancelButtonText: '取消',
        type: 'warning',
      }
    )
  } catch {
    return
  }

  rollingBackId.value = compileId
  try {
    const res = await api.rollbackCompile(compileId)
    ElMessage.success(
      `回滚成功：已还原 ${res.restored_pages.length} 篇老页面，移除 ${res.deleted_created_pages.length} 篇新建页面`
    )
    if (lastCompile.value?.compile_id === compileId) {
      lastCompile.value = null
      auditDialogVisible.value = false
    }
    if (snapshotsDialogVisible.value) {
      compileSnapshots.value = await api.listCompileSnapshots()
    }
    await loadRaw()
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err.message || '回滚失败')
  } finally {
    rollingBackId.value = null
  }
}

function formatAnchorKind(kind: string): string {
  const map: Record<string, string> = {
    reg_code: '文号',
    article: '条款',
    year: '年份',
    percent: '数值',
  }
  return map[kind] || kind
}

function jumpToWikiFromAudit(path: string) {
  auditDialogVisible.value = false
  emit('open-wiki', path)
}

function openSchemaFile() {
  rulesDrawerVisible.value = false
  emit('open-wiki', 'SCHEMA.md')
}

async function handleBuildIndex() {
  indexLoading.value = true
  try {
    const res = await api.buildIndex(true)
    lastIndex.value = res
    ElMessage.success(`搜索索引刷新完成：已索引 ${res.page_count} 篇百科，建立 ${res.edge_count} 条知识关联`)
    emit('refresh-status')
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || err.message || '刷新搜索索引失败')
  } finally {
    indexLoading.value = false
  }
}

async function previewRaw(path: string) {
  const data = await api.readFile(path)
  rawDrawerPath.value = path
  rawDrawerContent.value = data.content
  rawDrawerVisible.value = true
}

async function handleDeleteRaw(row: RawItem) {
  try {
    await ElMessageBox.confirm(
      `确认删除文件「${row.original_filename}」及对应原件吗？\n选择「删除并清理关联百科」将同时移除仅源自该文件的百科页面；选择「仅删原件」则保留已有百科。`,
      '删除文件确认',
      {
        distinguishCancelAndClose: true,
        confirmButtonText: '删除并清理关联百科',
        cancelButtonText: '仅删原件',
        type: 'warning',
      }
    )
    const res = await api.deleteRaw(row.raw_path, true)
    ElMessage.success(`已删除原件并清理 ${res.removed_wiki.length} 篇关联百科（建议点击「刷新搜索索引」）`)
    await loadRaw()
    emit('refresh-status')
  } catch (action: any) {
    if (action === 'cancel') {
      try {
        await api.deleteRaw(row.raw_path, false)
        ElMessage.success('已删除原始文件（保留既有法规百科）')
        await loadRaw()
        emit('refresh-status')
      } catch (err: any) {
        ElMessage.error(err?.response?.data?.detail || '删除失败')
      }
    }
  }
}

onMounted(loadRaw)
</script>

<style scoped>
.mb-16 { margin-bottom: 16px; }
.flex-between { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.card-title { font-size: 14px; font-weight: 600; }
.btn-row { display: flex; gap: 8px; }
.written-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  margin-bottom: 6px;
  border-radius: 6px;
  background: #f5f7fa;
  cursor: pointer;
  transition: background 0.15s;
}
.written-row:hover { background: #ecf5ff; }
.written-title { font-size: 13px; font-weight: 500; color: #303133; }
.table-filter-bar {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.table-pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
.right-sticky-col {
  position: sticky;
  top: 0;
}

/* High-Visibility 4-Step Pipeline Cards */
.pipeline-track {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.step-card {
  padding: 12px 14px;
  border-radius: 10px;
  border: 1px solid #e4e7ed;
  background: #fafafa;
  transition: all 0.2s;
}
.step-card.is-done {
  border-color: #c2e7b0;
  background: #f6ffed;
}
.step-card.is-pending {
  border: 2px solid #f59e0b;
  background: #fffbeb;
  box-shadow: 0 2px 10px rgba(245, 158, 11, 0.14);
}
.step-card.is-wait {
  border-color: #ebeef5;
  background: #fafafa;
  opacity: 0.78;
}
.step-card-top {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.step-num {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: #dcdfe6;
  color: #606266;
}
.step-card.is-done .step-num {
  background: #67c23a;
  color: #ffffff;
}
.step-card.is-pending .step-num {
  background: #f59e0b;
  color: #ffffff;
}
.step-title {
  font-size: 13.5px;
  font-weight: 700;
  color: #1f2937;
}
.step-badge {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
}
.step-badge.badge-done {
  background: #e1f3d8;
  color: #3f9c1f;
}
.step-badge.badge-pending {
  background: #fef0c7;
  color: #b45309;
  border: 1px solid #f59e0b;
}
.step-desc {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.5;
  color: #606266;
}
.step-card.is-pending .step-desc {
  color: #92400e;
  font-weight: 500;
}
.pulse-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #ea580c;
  display: inline-block;
  flex-shrink: 0;
  animation: pulse-ring 1.6s infinite;
}
@keyframes pulse-ring {
  0% { box-shadow: 0 0 0 0 rgba(234, 88, 12, 0.55); }
  70% { box-shadow: 0 0 0 7px rgba(234, 88, 12, 0); }
  100% { box-shadow: 0 0 0 0 rgba(234, 88, 12, 0); }
}

.todo-banner {
  margin-top: 12px;
  padding: 10px 14px;
  border-radius: 8px;
  border: 1px solid #fbbf24;
  border-left: 4px solid #ea580c;
  background: #fff7ed;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.todo-banner-left {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #9a3412;
}

/* Mainstream Confidentiality Redline Banner */
.confidential-alert {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 11px 14px;
  margin-bottom: 12px;
  border-radius: 8px;
  border: 1px solid #fecaca;
  border-left: 4px solid #dc2626;
  background: #fef2f2;
}
.confidential-icon {
  font-size: 18px;
  line-height: 1.2;
  color: #dc2626;
  flex-shrink: 0;
  margin-top: 1px;
}
.confidential-title {
  font-size: 13.5px;
  font-weight: 700;
  color: #991b1b;
  margin-bottom: 3px;
}
.confidential-desc {
  font-size: 12px;
  line-height: 1.6;
  color: #7f1d1d;
}
.upload-confirm-bar {
  margin-top: 12px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.confirm-label {
  font-size: 12.5px;
  color: #374151;
}
.confirm-label strong {
  color: #b91c1c;
}
.version-detect-box {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid #bfdbfe;
  background: #f8fbff;
}
.version-detect-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  font-weight: 600;
  color: #1e40af;
  margin-bottom: 8px;
}
.version-hit-pill {
  padding: 1px 8px;
  border-radius: 999px;
  background: #fef3c7;
  color: #b45309;
  font-size: 11.5px;
  border: 1px solid #f59e0b;
}
.version-gate-pill {
  padding: 1px 8px;
  border-radius: 999px;
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 11.5px;
  border: 1px solid #93c5fd;
}
.version-gate-hint {
  font-size: 12px;
  line-height: 1.6;
  color: #475569;
  background: #ffffff;
  border: 1px dashed #bfdbfe;
  border-radius: 6px;
  padding: 8px 10px;
}
.version-row {
  padding: 8px 10px;
  border-radius: 6px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  margin-bottom: 6px;
}
.version-row:last-child { margin-bottom: 0; }
.version-file-line {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.version-fname {
  font-size: 12.5px;
  color: #1f2937;
  max-width: 280px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.version-reason {
  font-size: 11.5px;
  color: #64748b;
  margin: 4px 0 6px;
}
.version-select-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}

.audit-mini-bar {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.audit-mini-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
.plan-dialog-body {
  position: relative;
  min-height: 240px;
  padding: 4px 2px;
}
.plan-empty-holder {
  min-height: 220px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #94a3b8;
  font-size: 13px;
}
.plan-meta-strip {
  padding: 12px 14px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-size: 13px;
  color: #1e293b;
  margin-bottom: 14px;
}
.plan-meta-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  line-height: 1.5;
}
.plan-meta-file {
  word-break: break-all;
}
.plan-meta-summary {
  margin-top: 8px;
  font-size: 12.5px;
  color: #475569;
  line-height: 1.6;
}
.plan-instruction-bar {
  display: flex;
  gap: 8px;
  margin-bottom: 14px;
}
.plan-rows-wrap {
  max-height: 46vh;
  overflow-y: auto;
  padding-right: 4px;
}
.plan-row-card {
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 10px;
  background: #ffffff;
}
.plan-row-top,
.plan-row-mid,
.plan-row-bot {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.plan-row-mid,
.plan-row-bot {
  margin-top: 8px;
}
.plan-field-label {
  font-size: 12px;
  color: #64748b;
  white-space: nowrap;
}
.audit-kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
.audit-kpi-card {
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
}
.audit-kpi-label {
  font-size: 12px;
  color: #64748b;
}
.audit-kpi-val {
  font-size: 20px;
  font-weight: 700;
  margin: 4px 0 2px;
}
.audit-kpi-val.is-ok { color: #16a34a; }
.audit-kpi-val.is-warn { color: #d97706; }
.audit-kpi-val.is-danger { color: #dc2626; }
.audit-kpi-sub {
  font-size: 11.5px;
  color: #64748b;
}
.audit-section-box {
  padding: 10px 12px;
  border-radius: 8px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}
.audit-section-title {
  font-size: 12px;
  color: #475569;
  font-weight: 600;
  margin-bottom: 8px;
}
.audit-tag-wrap {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
  max-height: 110px;
  overflow-y: auto;
}
.diff-viewer-box {
  margin-top: 12px;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  overflow: hidden;
}
.diff-viewer-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 12px;
  background: #f1f5f9;
  font-size: 12.5px;
  color: #334155;
  border-bottom: 1px solid #cbd5e1;
}
.diff-lines {
  max-height: 280px;
  overflow: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.55;
  background: #ffffff;
}
.diff-line {
  padding: 1px 10px;
  white-space: pre-wrap;
  word-break: break-all;
}
.diff-hunk {
  background: #eff6ff;
  color: #1d4ed8;
  font-weight: 600;
}
.diff-add {
  background: #ecfdf5;
  color: #166534;
}
.diff-del {
  background: #fef2f2;
  color: #991b1b;
}
.diff-ctx {
  color: #475569;
}
.rules-drawer-body h4 {
  margin: 14px 0 8px;
  font-size: 14px;
  color: #0f172a;
}
.rules-drawer-body h4:first-child {
  margin-top: 0;
}
.rules-drawer-body ul,
.rules-drawer-body ol {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.8;
  color: #334155;
}
.rules-drawer-body code {
  background: #f1f5f9;
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12px;
}

@media (max-width: 1280px) {
  .pipeline-track {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .audit-kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
@media (max-width: 640px) {
  .pipeline-track {
    grid-template-columns: 1fr;
  }
}
</style>
