using System;
using System.Threading.Tasks;

namespace Jev.Launcher;

// Instance-scoped, memory-only cache. Never use for revealed credentials.
public sealed class NavigationReadCache<T>
{
 private readonly object _sync = new();
 private readonly Func<DateTimeOffset> _clock;
 private readonly TimeSpan _ttl;
 private Task<T>? _pending;
 private T? _value;
 private bool _hasValue;
 private DateTimeOffset _readAt;
 private long _generation;
 public NavigationReadCache(TimeSpan ttl, Func<DateTimeOffset>? clock = null)
 { _ttl = ttl; _clock = clock ?? (() => DateTimeOffset.UtcNow); }
 public bool TryGet(out T value)
 { lock (_sync) { value = _value!; return _hasValue; } }
 public void Invalidate()
 { lock (_sync) { _generation++; _pending = null; _value = default; _hasValue = false; } }
 public Task<T> ReadAsync(Func<Task<T>> read, bool force = false)
 {
  lock (_sync)
  {
   if (_pending != null) return _pending;
   if (!force && _hasValue && _clock() - _readAt < _ttl) return Task.FromResult(_value!);
   var completion = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
   _pending = completion.Task;
   _ = LoadAsync(read, completion, _generation);
   return completion.Task;
  }
 }
 private async Task LoadAsync(Func<Task<T>> read, TaskCompletionSource<T> completion, long generation)
 {
  try
  {
   var value = await read().ConfigureAwait(false);
   lock (_sync)
   {
    if (generation == _generation) { _value = value; _hasValue = true; _readAt = _clock(); _pending = null; }
   }
   completion.TrySetResult(value);
  }
  catch (Exception error)
  {
   lock (_sync) { if (generation == _generation) _pending = null; }
   completion.TrySetException(error);
  }
 }
}
