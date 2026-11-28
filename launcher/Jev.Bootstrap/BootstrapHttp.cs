using System.Net;

namespace Jev.Bootstrap;

public static class BootstrapHttp
{
 public static HttpClient CreateClient()
 {
  var handler=new HttpClientHandler{AllowAutoRedirect=false};var proxy=ResolveExplicitProxy(Environment.GetEnvironmentVariable);
  if(proxy!=null){handler.UseProxy=true;handler.Proxy=new WebProxy(proxy){BypassProxyOnLocal=true};}
  var client=new HttpClient(handler){Timeout=TimeSpan.FromMinutes(20)};client.DefaultRequestHeaders.UserAgent.ParseAdd("JEV-Bootstrap/0.1.0");return client;
 }

 public static Uri? ResolveExplicitProxy(Func<string,string?> read)
 {
  foreach(var name in new[]{"HTTPS_PROXY","https_proxy","ALL_PROXY","all_proxy","HTTP_PROXY","http_proxy"})
  {
   var value=read(name);if(string.IsNullOrWhiteSpace(value))continue;
   if(Uri.TryCreate(value.Trim(),UriKind.Absolute,out var proxy)&&(proxy.Scheme==Uri.UriSchemeHttp||proxy.Scheme==Uri.UriSchemeHttps))return proxy;
  }
  return null;
 }
}
