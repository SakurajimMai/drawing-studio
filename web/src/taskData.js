/**
 * Public frontend domain facade (`taskData.js`).
 * Re-exports modularized task formatters, model sync helpers, and the
 * data-driven workflow classifier + declarative `ui_schema` registry.
 */

export {
  validTasks,
  isRawTaskActive,
  normalizeTasksResponse,
  upsertTaskList,
  cleanModelName,
  taskModel,
  isVideoTask,
  taskTypeBadge,
  taskTitle,
  formatDuration,
  elapsedSeconds,
  elapsed,
  formatCu,
  taskCostDisplay,
  taskSpecLine,
} from './domain/taskFormatters.js';

export {
  SYNCING_MODEL_STAGES,
  resolveModelStage,
  isCatalogModelReady,
  formatRetainedSyncProgress,
  sortModelsReadyFirst,
} from './domain/modelSyncState.js';

export {
  STANDARD_WORKFLOW_MAPPING_KEYS,
  registerWorkflowCategoryRule,
  unregisterWorkflowCategoryRule,
  resetWorkflowCategoryRules,
  listWorkflowCategoryRules,
  listWorkflowPickerCategories,
  normalizeWorkflowUiSchema,
  coerceUiSchemaValue,
  extractDefaultCustomParams,
  mergeCustomParamsForSubmission,
  classifyWorkflow,
  workflowParams,
  workflowQuickSpec,
  workflowSupportsLora,
  h3VariantMeta,
  findH3Workflow,
  getH3Availability,
  inspectWorkflowModels,
  isWorkflowReadyForFilter,
  groupWorkflowsByBase,
  collectMissingWorkflowModels,
} from './domain/workflowRegistry.js';
