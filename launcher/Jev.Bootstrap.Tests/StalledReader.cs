internal sealed class StalledReader : System.IO.TextReader
{
 public override async ValueTask<int> ReadAsync(Memory<char> buffer,CancellationToken token=default){await Task.Delay(Timeout.Infinite,token);return 0;}
}
