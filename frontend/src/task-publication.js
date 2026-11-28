export function publicationLabel(task) {
  return task.published_version == null ? '未发布' : `v${task.published_version}`;
}
export function publicationSummary(task) {
  return `${publicationLabel(task)}${task.has_unpublished_changes ? ' · 有草稿待发布' : ' · 与发布一致'}`;
}
export function publicationPayload(task) {
  return {expected_version: task.version, expected_revision: task.revision};
}
