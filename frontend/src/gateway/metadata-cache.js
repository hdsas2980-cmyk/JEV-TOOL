// Metadata requests are scoped to one selected source. No eager whole-database crawl.
export function createMetadataCache(load, concurrency = 2) {
  const values = new Map(), pending = new Map(), queue = [];
  let active = 0, disposed = false;
  function pump() {
    while (!disposed && active < concurrency && queue.length) {
      const {key, resolve, reject} = queue.shift(); active++;
      Promise.resolve().then(() => load(key)).then(value => {
        if (!disposed) values.set(key, value);
        resolve(disposed ? [] : value);
      }, error => disposed ? resolve([]) : reject(error)).finally(() => { active--; pending.delete(key); pump(); });
    }
  }
  return {
    get(key) {
      if (disposed) return Promise.resolve([]);
      if (values.has(key)) return Promise.resolve(values.get(key));
      if (pending.has(key)) return pending.get(key);
      const promise = new Promise((resolve, reject) => queue.push({key, resolve, reject}));
      pending.set(key, promise); pump(); return promise;
    },
    dispose() { disposed = true; for (const task of queue.splice(0)) task.resolve([]); pending.clear(); values.clear(); },
  };
}
