const states = {idle:'空闲', queued:'排队中', running:'采集中', completed:'已完成', failed:'失败', accepted:'已受理', success:'成功', error:'失败'};
export function attendanceStatusLabel(value) { return Object.hasOwn(states, value) ? states[value] : '未知'; }
export function attendanceResultMetrics(result = {}) {
  return Object.entries({collected:'采集', stored:'已入库', cached:'已缓存', skipped:'跳过'})
    .filter(([key]) => Number.isSafeInteger(result?.[key]) && result[key] >= 0)
    .map(([key, label]) => ({label, value:result[key]}));
}
