using System.IO.Compression;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;

namespace Jev.Bootstrap;

public sealed class AssetDownloader(HttpClient http)
{
 public async Task<string> DownloadAsync(OnlineAsset asset,string folder,IProgress<(long Done,long Total)>? progress=null,CancellationToken cancellationToken=default)
 {
  Directory.CreateDirectory(folder);var final=Path.Combine(folder,asset.Sha256+".zip");
  if(File.Exists(final)){if(await MatchesAsync(final,asset,cancellationToken))return final;File.Delete(final);}
  var partial=final+".partial";var offset=File.Exists(partial)?new FileInfo(partial).Length:0;
  if(offset>asset.Bytes){File.Delete(partial);offset=0;}
  using var request=new HttpRequestMessage(HttpMethod.Get,asset.Url);
  if(offset>0)request.Headers.Range=new RangeHeaderValue(offset,null);
  using var response=await http.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,cancellationToken);
  if(offset>0&&response.StatusCode!=HttpStatusCode.PartialContent){File.Delete(partial);offset=0;return await DownloadAsync(asset,folder,progress,cancellationToken);}
  response.EnsureSuccessStatusCode();
  await using(var source=await response.Content.ReadAsStreamAsync(cancellationToken))
  await using(var target=new FileStream(partial,offset>0?FileMode.Append:FileMode.Create,FileAccess.Write,FileShare.None,1024*128,true))
  {
   var buffer=new byte[1024*128];long done=offset;int read;
   while((read=await source.ReadAsync(buffer,cancellationToken))>0){await target.WriteAsync(buffer.AsMemory(0,read),cancellationToken);done+=read;if(done>asset.Bytes)throw new InvalidOperationException("下载内容超过发布清单大小。");progress?.Report((done,asset.Bytes));}
   await target.FlushAsync(cancellationToken);
  }
  if(!await MatchesAsync(partial,asset,cancellationToken))throw new InvalidOperationException("下载资产SHA-256或大小校验失败。");
  File.Move(partial,final,true);return final;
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
