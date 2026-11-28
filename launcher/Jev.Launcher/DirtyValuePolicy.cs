using System.Collections.Generic;
namespace Jev.Launcher;
public static class DirtyValuePolicy
{
 public static bool HasChanges(IReadOnlyDictionary<string,string> current,IReadOnlyDictionary<string,string> saved,ISet<string> secrets)
 {
  foreach(var pair in current)
  {
   if(secrets.Contains(pair.Key)){if(pair.Value.Length>0)return true;continue;}
   if(!saved.TryGetValue(pair.Key,out var value)||pair.Value!=value)return true;
  }
  return false;
 }
}
