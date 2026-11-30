using System;
using System.Linq;
using System.Net;
namespace Jev.Launcher;

internal static class ExternalAccessPolicy
{
 public static bool IsExternal(string host)=>host!="localhost"&&(!IPAddress.TryParse(host,out var ip)||!IPAddress.IsLoopback(ip));
 public static string HostFor(bool enabled)=>enabled?"0.0.0.0":"127.0.0.1";
}
internal static class AccountPasswordPolicy
{
 public const string Description="密码须为8～256字符，包含大写字母、小写字母、数字和符号，不能包含控制字符。";
 public static bool IsValid(string password)=>password.Length>=8&&password.Length<=256&&!password.Any(c=>c<32||c==127)
  &&password.Any(c=>c>='A'&&c<='Z')&&password.Any(c=>c>='a'&&c<='z')&&password.Any(c=>c>='0'&&c<='9')
  &&password.Any(c=>(c>=33&&c<=47)||(c>=58&&c<=64)||(c>=91&&c<=96)||(c>=123&&c<=126));
}
