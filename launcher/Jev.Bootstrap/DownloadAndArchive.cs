using System.IO.Compression;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;

namespace Jev.Bootstrap;

public static class HttpRedirects
{
 public static async Task<HttpResponseMessage> SendAsync(HttpClient http,HttpRequestMessage initial,CancellationToken token)
 {
  var request=initial;
  for(var redirect=0;redirect<=5;redirect++)
  {
   var response=await http.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,token);
   if((int)response.StatusCode is not (301 or 302 or 303 or 307 or 308))return response;
   if(response.Headers.Location==null){response.Dispose();throw new InvalidOperationException("下载服务器返回了没有目标地址的重定向。");}
   var target=response.Headers.Location.IsAbsoluteUri?response.Headers.Location:new Uri(request.RequestUri!,response.Headers.Location);
   if(!string.IsNullOrEmpty(target.UserInfo)||(target.Scheme!=Uri.UriSchemeHttps&&!(target.IsLoopback&&target.Scheme==Uri.UriSchemeHttp))){response.Dispose();throw new InvalidOperationException("下载服务器重定向到不安全地址。");}
   var next=new HttpRequestMessage(HttpMethod.Get,target){Version=HttpVersion.Version11,VersionPolicy=HttpVersionPolicy.RequestVersionExact};
   if(request.Headers.Range!=null)next.Headers.Range=request.Headers.Range;
   response.Dispose();if(!ReferenceEquals(request,initial))request.Dispose();request=next;
  }
  if(!ReferenceEquals(request,initial))request.Dispose();throw new InvalidOperationException("下载服务器重定向次数过多。");
 }
 public static async Task<string> GetStringAsync(HttpClient http,Uri uri,CancellationToken token)
 {
  using var request=new HttpRequestMessage(HttpMethod.Get,uri){Version=HttpVersion.Version11,VersionPolicy=HttpVersionPolicy.RequestVersionExact};
  using var response=await SendAsync(http,request,token);response.EnsureSuccessStatusCode();return await response.Content.ReadAsStringAsync(token);
 }
}

public sealed class AssetDownloader(HttpClient http,TimeSpan? idleTimeout=null)
{
 private readonly TimeSpan _idleTimeout=idleTimeout??TimeSpan.FromSeconds(45);
 private const long ChunkBytes=4L*1024*1024;
 public async Task<string> DownloadAsync(OnlineAsset asset,string folder,IProgress<(long Done,long Total)>? progress=null,CancellationToken cancellationToken=default)
 {
  Directory.CreateDirectory(folder);var final=Path.Combine(folder,asset.Sha256+".zip");
  if(File.Exists(final)){if(await MatchesAsync(final,asset,cancellationToken))return final;File.Delete(final);}
  var partial=final+".partial";var offset=File.Exists(partial)?new FileInfo(partial).Length:0;
  if(offset>asset.Bytes){File.Delete(partial);offset=0;}
  while(offset<asset.Bytes)
  {
   var end=Math.Min(asset.Bytes-1,offset+ChunkBytes-1);using var request=new HttpRequestMessage(HttpMethod.Get,asset.Url){Version=HttpVersion.Version11,VersionPolicy=HttpVersionPolicy.RequestVersionExact};request.Headers.Range=new RangeHeaderValue(offset,end);
   using var response=await HttpRedirects.SendAsync(http,request,cancellationToken);
   if(offset>0&&response.StatusCode!=HttpStatusCode.PartialContent){File.Delete(partial);return await DownloadAsync(asset,folder,progress,cancellationToken);}
   response.EnsureSuccessStatusCode();var before=offset;
   await using(var source=await response.Content.ReadAsStreamAsync(cancellationToken))
   await using(var target=new FileStream(partial,offset>0?FileMode.Append:FileMode.Create,FileAccess.Write,FileShare.None,1024*128,true))
   {
    var buffer=new byte[1024*128];int read;
    while((read=await ReadAsync(source,buffer,cancellationToken))>0){await target.WriteAsync(buffer.AsMemory(0,read),cancellationToken);offset+=read;if(offset>asset.Bytes)throw new InvalidOperationException("下载内容超过发布清单大小。");progress?.Report((offset,asset.Bytes));}
    await target.FlushAsync(cancellationToken);
   }
   if(offset==before)throw new InvalidOperationException("下载服务器未返回资产数据。");
   if(response.StatusCode!=HttpStatusCode.PartialContent)break;
  }
  if(!await MatchesAsync(partial,asset,cancellationToken))throw new InvalidOperationException("下载资产SHA-256或大小校验失败。");
  File.Move(partial,final,true);return final;
 }
 private async Task<int> ReadAsync(Stream source,byte[] buffer,CancellationToken token)
 {
  using var idle=CancellationTokenSource.CreateLinkedTokenSource(token);idle.CancelAfter(_idleTimeout);
  try{return await source.ReadAsync(buffer,idle.Token);}catch(OperationCanceledException)when(!token.IsCancellationRequested){throw new InvalidOperationException($"下载连接连续{_idleTimeout.TotalSeconds:0}秒未收到数据，请检查当前更新服务器或使用 --update-server 切换下载源。");}
 }
 private static async Task<bool> MatchesAsync(string path,OnlineAsset asset,CancellationToken token)
 {
  var info=new FileInfo(path);if(info.Length!=asset.Bytes)return false;
  await using var stream=File.OpenRead(path);var hash=Convert.ToHexString(await SHA256.HashDataAsync(stream,token)).ToLowerInvariant();return hash==asset.Sha256;
 }
}

public static class SafeArchive
{
 public static void Extract(string archive,string destination,HashSet<string>? written=null)
 {
  destination=Path.GetFullPath(destination);Directory.CreateDirectory(destination);written??=new(StringComparer.OrdinalIgnoreCase);
  using var zip=ZipFile.OpenRead(archive);
  foreach(var entry in zip.Entries)
  {
   var name=entry.FullName.Replace('\\','/');var directory=name.EndsWith('/');var normalized=directory?name[..^1]:name;
   if(string.IsNullOrWhiteSpace(normalized)||normalized.StartsWith('/')||normalized.Contains(':')||normalized.Split('/').Any(p=>p is "" or "." or ".."))throw new InvalidOperationException("ZIP包含越界或不规范路径。");
   var unixMode=(entry.ExternalAttributes>>16)&0xF000;if(unixMode==0xA000)throw new InvalidOperationException("ZIP包含符号链接。");
   var target=Path.GetFullPath(Path.Combine(destination,name.Replace('/',Path.DirectorySeparatorChar)));
   if(!target.StartsWith(destination+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("ZIP路径越界。");
   if(directory){Directory.CreateDirectory(target);continue;}
   if(!written.Add(name))throw new InvalidOperationException("组件归档包含重复文件。");
   Directory.CreateDirectory(Path.GetDirectoryName(target)!);using var source=entry.Open();using var output=new FileStream(target,FileMode.CreateNew,FileAccess.Write,FileShare.None);source.CopyTo(output);
  }
 }
}
